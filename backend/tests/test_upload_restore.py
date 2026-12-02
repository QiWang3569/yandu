import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

from PIL import Image

from scripts.verify_upload_restore import PREFIXES, check_uploads


class UploadRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('''
            CREATE TABLE uploads(path TEXT PRIMARY KEY, user_id TEXT);
            CREATE TABLE items(seller_id TEXT, images TEXT);
            CREATE TABLE item_drafts(seller_id TEXT, images TEXT);
            CREATE TABLE chat_messages(id TEXT, sender_id TEXT);
            CREATE TABLE chat_attachments(path TEXT, message_id TEXT);
            CREATE TABLE feedbacks(id TEXT, user_id TEXT);
            CREATE TABLE feedback_attachments(path TEXT, user_id TEXT, feedback_id TEXT);
        ''')
        for directory in PREFIXES.values():
            (self.data / directory).mkdir()

    def upload(self, prefix, owner='owner'):
        filename = f'{uuid4()}.jpg'
        path = self.data / PREFIXES[prefix] / filename
        Image.new('RGB', (12, 12)).save(path)
        url = prefix + filename
        self.db.execute('INSERT INTO uploads VALUES (?, ?)', (url, owner))
        return url, path

    def test_matched_files_in_all_three_directories_and_pending_uploads(self):
        item, _ = self.upload('/uploads/')
        chat, _ = self.upload('/api/v1/chat-images/')
        feedback, _ = self.upload('/api/v1/feedback-images/')
        pending, _ = self.upload('/api/v1/feedback-images/')
        self.db.execute('INSERT INTO items VALUES (?, ?)', ('owner', json.dumps([item])))
        self.db.execute('INSERT INTO item_drafts VALUES (?, ?)', ('owner', json.dumps([item])))
        self.db.execute("INSERT INTO chat_messages VALUES ('message', 'owner')")
        self.db.execute("INSERT INTO chat_attachments VALUES (?, 'message')", (chat,))
        self.db.execute("INSERT INTO feedbacks VALUES ('ticket', 'owner')")
        self.db.executemany("INSERT INTO feedback_attachments VALUES (?, 'owner', ?)",
                            [(feedback, 'ticket'), (pending, None)])
        result = check_uploads(self.db, self.data)
        self.assertEqual(result['errors'], {})
        self.assertEqual(result['images']['feedback-uploads'],
                         {'registered': 2, 'decoded': 2, 'unbound': 1, 'unregistered_files': 0})
        self.assertEqual(result['images']['chat-uploads']['unbound'], 0)
        self.assertEqual(result['images']['uploads']['unbound'], 0)

    def test_missing_corrupt_and_wrong_owner(self):
        item, image_file = self.upload('/uploads/')
        image_file.unlink()
        self.db.execute('INSERT INTO items VALUES (?, ?)', ('another', json.dumps([item])))
        self.db.execute('INSERT INTO item_drafts VALUES (?, ?)', ('owner', json.dumps(['/uploads/absent.jpg'])))
        _, image_file = self.upload('/api/v1/chat-images/')
        image_file.write_bytes(b'bad JPEG')
        self.assertEqual(check_uploads(self.db, self.data)['errors'],
                         {'missing_or_unsafe_file': 1, 'owner_mismatch': 1, 'unreadable_image': 1,
                          'unregistered_reference': 1})

    def test_orphan_and_foreign_ticket(self):
        url, image_file = self.upload('/api/v1/feedback-images/')
        (image_file.parent / 'old.jpg').write_bytes(b'old file')
        self.db.execute("INSERT INTO feedbacks VALUES ('ticket', 'another')")
        self.db.execute("INSERT INTO feedback_attachments VALUES (?, 'owner', 'ticket')", (url,))
        result = check_uploads(self.db, self.data)
        self.assertEqual(result['errors'], {'feedback_owner_mismatch': 1})
        self.assertEqual(result['images']['feedback-uploads']['unregistered_files'], 1)

    def test_sqlite_cli_reports_exit_status_without_updating_snapshot(self):
        _, restored_image = self.upload('/uploads/')
        snapshot = self.data / 'snapshot.db'
        self.db.commit()
        target = sqlite3.connect(snapshot)
        self.db.backup(target)
        target.close()
        before = snapshot.read_bytes()
        script = Path(__file__).resolve().parents[2] / 'scripts' / 'verify_upload_restore.py'
        command = [sys.executable, str(script), '--sqlite', str(snapshot), '--data-dir', str(self.data)]
        success = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(success.stdout)['images']['uploads']['decoded'], 1)
        restored_image.unlink()
        failure = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(failure.returncode, 1)
        self.assertEqual(json.loads(failure.stdout)['errors'], {'missing_or_unsafe_file': 1})
        self.assertEqual(snapshot.read_bytes(), before)

    def test_cli_input_failures_are_distinct_from_backup_mismatches(self):
        script = Path(__file__).resolve().parents[2] / 'scripts' / 'verify_upload_restore.py'
        snapshot = self.data / 'private-snapshot-name.db'
        command = [sys.executable, str(script), '--sqlite', str(snapshot), '--data-dir', str(self.data)]

        def fails_with_input_error():
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, '')
            self.assertNotIn('Traceback', result.stderr)
            self.assertNotIn(str(snapshot), result.stderr)
            self.assertTrue(result.stderr.strip())

        fails_with_input_error()  # Missing snapshot.
        self.assertFalse(snapshot.exists())
        snapshot.touch()
        fails_with_input_error()  # SQLite file with an incompatible schema.
        target = sqlite3.connect(snapshot)
        self.db.backup(target)
        target.close()
        (self.data / 'chat-uploads').rmdir()
        fails_with_input_error()  # Incomplete extracted volume.

    def test_invalid_prefix_traversal_and_broken_image_list(self):
        self.db.executemany("INSERT INTO uploads VALUES (?, 'owner')",
                            [('/uploads/../escape.jpg',), ('/elsewhere/photo.jpg',)])
        self.db.execute("INSERT INTO items VALUES ('owner', 'broken JSON')")
        self.assertEqual(check_uploads(self.db, self.data)['errors'],
                         {'invalid_image_list': 1, 'invalid_upload_path': 1, 'unknown_upload_prefix': 1})


if __name__ == '__main__':
    unittest.main()
