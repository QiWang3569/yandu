"""Check a restored database against its extracted app-data volume without changing either."""

import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

from PIL import Image


PREFIXES = {
    '/uploads/': 'uploads',
    '/api/v1/chat-images/': 'chat-uploads',
    '/api/v1/feedback-images/': 'feedback-uploads',
}
# The upload endpoint assigns UUID filenames and always encodes a JPEG.
FILENAME = re.compile(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\.jpg')


def check_uploads(db, data_dir):
    owners = dict(db.execute('SELECT path, user_id FROM uploads'))
    bound = set()
    errors = Counter()
    summary = {}

    def reference(path, owner, prefix, *, linked=True):
        if not isinstance(path, str) or not path.startswith(prefix):
            errors['invalid_reference'] += 1
        elif path not in owners:
            errors['unregistered_reference'] += 1
        else:
            if linked:
                bound.add(path)
            if owners[path] != owner:
                errors['owner_mismatch'] += 1

    for table in ('items', 'item_drafts'):
        for owner, images in db.execute(f'SELECT seller_id, images FROM {table}'):
            if isinstance(images, str):  # SQLite returns JSON as text.
                try:
                    images = json.loads(images)
                except ValueError:
                    images = None
            if not isinstance(images, list):
                errors['invalid_image_list'] += 1
                continue
            for path in images:
                reference(path, owner, '/uploads/')

    for path, sender in db.execute('SELECT a.path, m.sender_id FROM chat_attachments a '
                                   'LEFT JOIN chat_messages m ON m.id = a.message_id'):
        reference(path, sender, '/api/v1/chat-images/')

    for path, owner, ticket_id, submitter in db.execute(
        'SELECT a.path, a.user_id, a.feedback_id, f.user_id FROM feedback_attachments a '
        'LEFT JOIN feedbacks f ON f.id = a.feedback_id'
    ):
        reference(path, owner, '/api/v1/feedback-images/', linked=ticket_id is not None)
        if ticket_id is not None and submitter != owner:
            errors['feedback_owner_mismatch'] += 1

    recognized = set()
    for prefix, directory in PREFIXES.items():
        folder = data_dir / directory
        paths = {path for path in owners if isinstance(path, str) and path.startswith(prefix)}
        recognized.update(paths)
        counts = {'registered': len(paths), 'decoded': 0, 'unbound': len(paths - bound),
                  'unregistered_files': 0}
        summary[directory] = counts
        if folder.is_symlink() or not folder.is_dir():
            raise NotADirectoryError('Expected an extracted image directory.')
        filenames = set()
        for path in paths:
            name = path[len(prefix):]
            if not FILENAME.fullmatch(name):
                errors['invalid_upload_path'] += 1
                continue
            filenames.add(name)
            image_path = folder / name
            if image_path.is_symlink() or not image_path.is_file():
                errors['missing_or_unsafe_file'] += 1
                continue
            try:
                with Image.open(image_path) as image:
                    if image.format != 'JPEG' or image.width * image.height > 20_000_000:
                        raise ValueError('invalid stored image')
                    image.load()
                counts['decoded'] += 1
            except PermissionError:
                raise
            except (OSError, ValueError, Image.DecompressionBombError):
                errors['unreadable_image'] += 1
        counts['unregistered_files'] = sum(entry.name not in filenames for entry in folder.iterdir()
                                            if entry.is_symlink() or entry.is_file())

    unknown_paths = len(owners) - len(recognized)
    if unknown_paths:
        errors['unknown_upload_prefix'] = unknown_paths
    return {'images': summary, 'errors': dict(sorted(errors.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--sqlite', type=Path, help='isolated SQLite snapshot')
    source.add_argument('--postgres-db', help='isolated restored database name (connection via PG* environment)')
    parser.add_argument('--data-dir', type=Path, required=True, help='root of the extracted app-data volume')
    args = parser.parse_args()
    database_errors = (sqlite3.Error,)
    try:
        if args.sqlite is not None:
            if not args.sqlite.is_file():
                print('SQLite snapshot missing or unreadable.', file=sys.stderr)
                return 2
            with closing(sqlite3.connect(args.sqlite.resolve().as_uri() + '?mode=ro', uri=True)) as db:
                db.execute('BEGIN')
                result = check_uploads(db, args.data_dir)
        else:
            import psycopg

            database_errors += (psycopg.Error,)
            with psycopg.connect(dbname=args.postgres_db) as db:
                db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                result = check_uploads(db, args.data_dir)
    except ImportError:
        print('Install the project PostgreSQL driver to verify a PostgreSQL snapshot.', file=sys.stderr)
        return 2
    except database_errors:
        print('Cannot read the restored database. Check the connection, snapshot and schema.', file=sys.stderr)
        return 2
    except OSError:
        print('Cannot read the snapshot or extracted image directories. Check layout and permissions.', file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return int(bool(result['errors']))


if __name__ == '__main__':
    raise SystemExit(main())
