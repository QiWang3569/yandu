"""Exercise backup publication and privacy boundaries with an isolated dump stand-in."""
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

import pytest

from scripts.verify_upload_restore import PREFIXES


pytestmark = pytest.mark.skipif(os.name != 'posix', reason='POSIX shell and filesystem permissions')

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'backup_postgres.sh'


@pytest.fixture
def backup_env(tmp_path):
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    for name, contents in {
        'pg_dump': '#!/bin/sh\nfor arg do case "$arg" in --file=*) printf demo > "${arg#--file=}" ;; esac; done\n',
        'pg_restore': '#!/bin/sh\n[ "$1" = --list ] && [ -s "$2" ]\n',
    }.items():
        executable = bin_dir / name
        executable.write_text(contents)
        executable.chmod(0o700)
    data = tmp_path / 'data'
    for folder in PREFIXES.values():
        (data / folder).mkdir(parents=True)
        (data / folder / 'sample.jpg').write_bytes(folder.encode())
    (data / 'private-setting').write_text('placeholder')
    return {**os.environ, 'PATH': os.pathsep.join([str(bin_dir), os.environ['PATH']]),
            'PGHOST': 'fixture', 'PGUSER': 'fixture', 'PGDATABASE': 'fixture', 'PGPASSWORD': 'fixture',
            'BACKUP_DIR': str(tmp_path / 'backups'), 'APP_DATA_DIR': str(data)}


@pytest.mark.skipif(not shutil.which('sha256sum') or not shutil.which('sh'), reason='Linux backup tools')
def test_pair_checksums_and_upload_scope(backup_env):
    folder = Path(backup_env['BACKUP_DIR'])
    subprocess.run(['sh', str(SCRIPT), '--once'], env=backup_env, check=True)
    manifest, = folder.glob('*.sha256')
    dump, = folder.glob('*.dump')
    files, = folder.glob('*.tar.gz')
    assert all(p.stat().st_mode & 0o077 == 0 for p in [manifest, dump, files])
    assert {line.split(maxsplit=1)[1] for line in manifest.read_text().splitlines()} == {dump.name, files.name}
    subprocess.run(['sha256sum', '-c', manifest.name], cwd=folder, check=True)
    with tarfile.open(files) as bundle:
        assert {p.name for p in bundle if p.isfile()} == {f'{name}/sample.jpg' for name in PREFIXES.values()}
    files.write_bytes(b'changed')
    assert subprocess.run(['sha256sum', '-c', manifest.name], cwd=folder).returncode != 0


@pytest.mark.skipif(not shutil.which('sh'), reason='Linux backup tools')
def test_incomplete_volume_is_not_published(backup_env):
    shutil.rmtree(Path(backup_env['APP_DATA_DIR']) / 'chat-uploads')
    result = subprocess.run(['sh', str(SCRIPT), '--once'], env=backup_env, capture_output=True)
    assert result.returncode != 0
    assert not list(Path(backup_env['BACKUP_DIR']).iterdir())
