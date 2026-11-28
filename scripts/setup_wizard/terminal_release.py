"""TERM-39/SW-12: offline terminal catalogue and verified, atomic binary installation."""
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

TARGETS = ('darwin-amd64', 'darwin-arm64', 'linux-amd64', 'linux-arm64')


def catalogue(directory, source_commit):
    if not re.fullmatch(r'[0-9a-f]{40}', source_commit):
        raise ValueError('terminal source must be pinned to a full commit')
    binaries = {}
    for target in TARGETS:
        name = 'cocolo-terminal-' + target
        binaries[target] = {'file': name, 'sha256': hashlib.sha256((Path(directory) / name).read_bytes()).hexdigest()}
    return {'schema': 1, 'source_commit': source_commit, 'binaries': binaries}


def verified_bytes(binary, release, target):
    if (release.get('schema') != 1 or target not in TARGETS
            or not re.fullmatch(r'[0-9a-f]{40}', release.get('source_commit', ''))):
        raise ValueError('invalid terminal release catalogue')
    row = release.get('binaries', {}).get(target)
    if not isinstance(row, dict) or row.get('file') != 'cocolo-terminal-' + target:
        raise ValueError('terminal binary is not in the release catalogue')
    expected = row.get('sha256', '')
    if not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
        raise ValueError('terminal digest is not in the release catalogue')
    fd = os.open(binary, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('terminal binary must be a regular file')
        data = stream.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('terminal binary digest does not match the release catalogue')
    return data


def install(binary, destination, release, target):
    # Verify before making even a destination directory; copy the very bytes checked.
    data = verified_bytes(binary, release, target)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.terminal-', dir=destination.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), 0o755)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_catalogue(path):
    with open(path, encoding='utf-8') as stream:
        return json.load(stream)
