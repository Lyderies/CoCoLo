"""Private, bounded snapshots of stopped runner records; legacy upgrade never loses intake.

Project SQLite records remain covered by the existing project-store backup. This
archive adds the runner cursor and file records; it excludes process ids and locks.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile

from .runner_records import atomic_write
from .immutable_import import snapshot, parse_json

MAX_FILES = 2048
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ENVELOPE_BYTES = 128 * 1024 * 1024
SKIP = {'runner.pid', 'runner.lock', '.records.lock', '.spiral.lock', 'custody.json'}  # A4T-2: live custody


@contextmanager
def stopped(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(directory / 'runner.lock', os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _files(directory):
    if Path(directory).is_symlink():
        raise ValueError('runner archive refuses symlinks')
    result, total = {}, 0
    for path in sorted(Path(directory).rglob('*')):
        if path.is_symlink():
            raise ValueError('runner archive refuses symlinks')
        if path.is_dir() or path.name in SKIP or path.name.endswith('.tmp'):
            continue
        if not path.is_file():
            raise ValueError('runner archive requires regular files')
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError('runner archive exceeds its bound')
        try:
            data = snapshot(path, MAX_FILE_BYTES)
        except OSError as exc:
            raise ValueError('runner archive input is unsafe or exceeds its bound') from exc
        total += len(data)
        if len(data) > MAX_FILE_BYTES or total > MAX_ARCHIVE_BYTES or len(result) >= MAX_FILES:
            raise ValueError('runner archive exceeds its bound')
        result[path.relative_to(directory).as_posix()] = data.decode('utf-8')
    return result


def _write_backup(directory, target):
    files = _files(directory)
    body = json.dumps(files, sort_keys=True, ensure_ascii=False).encode()
    envelope = json.dumps({'format': 'cocolo-runner', 'version': 1, 'files': files,
                           'sha256': hashlib.sha256(body).hexdigest()}, ensure_ascii=False)
    if len(envelope.encode()) > MAX_ENVELOPE_BYTES:
        raise ValueError('runner archive envelope exceeds its bound')
    atomic_write(target, envelope, durable=True)


def backup(directory, target):
    if Path(target).exists():
        raise FileExistsError(target)
    with stopped(directory):
        _write_backup(Path(directory), Path(target))


def _upgrade_runner_state(directory):
    path = directory / 'state.json'
    if not path.exists():
        return
    state = parse_json(snapshot(path, MAX_FILE_BYTES))
    version = state.get('runner_schema_version', 0)
    if type(version) is not int or version not in (0, 1):
        raise ValueError('unsupported runner record version')
    if version == 1:
        return
    from .runner_intake import CommandLedger
    ledger = CommandLedger(directory / 'records/commands.jsonl')
    ledger.load(state.get('commands'), legacy=state)
    state['commands'], state['runner_schema_version'] = ledger.to_dict(), 1
    atomic_write(path, state, durable=True)


def _upgrade(directory):
    # Goal records travel in the same bounded recursive archive. Validate future
    # versions and recover a committed journal before publishing a restore.
    from .orch_goal import GoalStore
    for root in (directory / 'goal', directory / 'records/goal'):
        if root.is_dir():
            GoalStore(root).upgrade()
    _upgrade_runner_state(directory)


def upgrade(directory):
    directory = Path(directory)
    with stopped(directory):
        path = directory / 'state.json'
        if path.exists():
            version = parse_json(snapshot(path, MAX_FILE_BYTES)).get('runner_schema_version', 0)
            if type(version) is not int or version not in (0, 1):
                raise ValueError('unsupported runner record version')
            if version == 0:
                target = directory.parent / (directory.name + '-before-s32.json')
                if not target.exists():
                    _write_backup(directory, target)
        _upgrade(directory)


def restore(source, destination):
    source, destination = Path(source), Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    if source.stat().st_size > MAX_ENVELOPE_BYTES:
        raise ValueError('runner archive exceeds its bound')
    data = parse_json(snapshot(source, MAX_ENVELOPE_BYTES))
    if (not isinstance(data, dict) or set(data) != {'format', 'version', 'files', 'sha256'}
            or data['format'] != 'cocolo-runner' or type(data['version']) is not int or data['version'] != 1
            or not isinstance(data['files'], dict) or len(data['files']) > MAX_FILES):
        raise ValueError('unsupported runner archive')
    files = data['files']
    if hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode()).hexdigest() != data['sha256']:
        raise ValueError('runner archive digest differs')
    total = 0
    for name, text in files.items():
        p = PurePosixPath(name)
        if (not isinstance(text, str) or p.is_absolute() or '..' in p.parts or str(p) != name
                or p.name in SKIP or not p.parts):
            raise ValueError('invalid runner archive entry')
        total += len(text.encode())
        if len(text.encode()) > MAX_FILE_BYTES or total > MAX_ARCHIVE_BYTES:
            raise ValueError('runner archive exceeds its bound')
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = Path(tempfile.mkdtemp(prefix='.runner-restore-', dir=destination.parent))
    try:
        for name, text in files.items():
            atomic_write(temp / name, text, durable=True)
        _upgrade(temp)
        state_path, inbox = temp / 'state.json', temp / 'inbox.jsonl'
        if state_path.exists() and inbox.exists():
            state = parse_json(snapshot(state_path, MAX_FILE_BYTES))
            if 'inbox_stream' in state:
                info = inbox.stat()
                state['inbox_stream'] = {'dev': info.st_dev, 'ino': info.st_ino}
                atomic_write(state_path, state, durable=True)
        from .atomic_rename import rename_noreplace
        directory = os.open(destination.parent, os.O_RDONLY)
        try:
            rename_noreplace(directory, temp.name, directory, destination.name)
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
