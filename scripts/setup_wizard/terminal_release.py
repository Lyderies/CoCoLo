"""TERM-39/SW-12: offline terminal catalogue and verified, atomic binary installation."""
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

import terminal_supervisor

from . import terminal_launch_cleanup as cleanup

# Reviewed package pins: update these and catalogue.json together in a reviewed commit.
SOURCE_REPOSITORY = 'Lyderies/CoCoLo//packages/terminal/src'
SOURCE_COMMIT = '601207c0e0ee1e3e07caca9b166a38ced90e8f07'
GO_VERSION = '1.27.4'
# CATALOGUE_PATH (S33d, TERM-39.MED-1) is resolved on first use, not at import, preserving import-time I/O
# isolation (S33E-CLEANUP, decision 603 TERM-11.R2.PATH); a value set on the module (a test patch) takes precedence.


def __getattr__(name):
    if name == 'CATALOGUE_PATH':
        return Path(__file__).resolve().parents[2] / 'packages/terminal/catalogue.json'
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')

TARGETS = ('darwin-amd64', 'darwin-arm64', 'linux-amd64', 'linux-arm64')


def catalogue(directory, source_commit):
    if not re.fullmatch(r'[0-9a-f]{40}', source_commit):
        raise ValueError('terminal source must be pinned to a full commit')
    binaries = {}
    for target in TARGETS:
        name = 'cocolo-terminal-' + target
        binaries[target] = {'file': name, 'sha256': hashlib.sha256((Path(directory) / name).read_bytes()).hexdigest()}
    return {'schema': 1, 'source_repository': SOURCE_REPOSITORY, 'source_commit': source_commit, 'go_version': GO_VERSION, 'binaries': binaries}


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
    # Open the directory too: a renamed parent cannot redirect the binary open.
    binary = Path(binary)
    directory = os.open(binary.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        folder = os.fstat(directory)
        if folder.st_uid != os.getuid():
            raise ValueError('terminal release folder belongs to another user')
        if folder.st_mode & 0o022:
            raise ValueError('terminal release folder can be changed by other users')
        fd = os.open(binary.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('terminal binary must be a regular file')
        data = stream.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('terminal binary digest does not match the release catalogue')
    return data


def install(binary, destination, target):
    release = read_catalogue()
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
        folder = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_catalogue():
    """Trust only the catalogue shipped inside the installed reviewed package tree."""
    path = globals().get('CATALOGUE_PATH') or __getattr__('CATALOGUE_PATH')
    with path.open(encoding='utf-8') as stream:
        release = json.load(stream)
    if (release.get('schema') != 1
            or release.get('source_repository') != SOURCE_REPOSITORY
            or release.get('source_commit') != SOURCE_COMMIT
            or release.get('go_version') != GO_VERSION):
        raise ValueError('terminal catalogue does not name the reviewed package source')
    return release


def execute(binary, release, target, arguments):
    # Keep a small supervisor: execve would discard TemporaryDirectory's finally block.
    # It never reads/writes the child's terminal streams; the verified binary inherits them.
    root = Path(tempfile.gettempdir())
    cleanup.sweep(root)
    data = verified_bytes(binary, release, target)
    directory, lease = cleanup.create(root)
    try:
        destination = directory / ('cocolo-terminal-' + target)
        fd = os.open(destination, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o700)
        with os.fdopen(fd, 'w+b') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.seek(0)
            if hashlib.sha256(stream.read()).hexdigest() != release['binaries'][target]['sha256']:
                raise ValueError('private terminal copy digest mismatch')
        # Passing the lease keeps a child alive after a supervisor crash protected from reaping.
        return terminal_supervisor.run(destination, arguments, lease)
    finally:
        os.close(lease)
        cleanup.sweep(root)
