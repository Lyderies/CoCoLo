"""Leased private terminal copies: keep live launches; reap abandoned copies on next launch.

Only owner-only directories containing our marker and the closed binary-name set are removed.
No recursion, symlink following, process-name matching or import-time filesystem access.
"""
import fcntl
import os
from pathlib import Path
import stat
import tempfile

PREFIX = 'cocolo-terminal-'
MARKER = b'CoCoLo private terminal launch v1\n'
BINARIES = frozenset(PREFIX + target for target in ('darwin-amd64', 'darwin-arm64', 'linux-amd64', 'linux-arm64'))


def create(root):
    directory = Path(tempfile.mkdtemp(prefix=PREFIX, dir=root))
    lease = os.open(directory / '.lease', os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lease, fcntl.LOCK_SH | fcntl.LOCK_NB)
        os.write(lease, MARKER)
        os.fsync(lease)
    except BaseException:
        os.close(lease)
        raise
    return directory, lease


def sweep(root):
    """Best effort cleanup under descriptor-relative, no-follow opens and a live-launch lease."""
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in os.listdir(root_fd):
            if not name.startswith(PREFIX):
                continue
            folder = lease = None
            try:
                folder = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
                info = os.fstat(folder)
                if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                    continue
                lease = os.open('.lease', os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
                held = os.fstat(lease)
                if not stat.S_ISREG(held.st_mode) or held.st_uid != os.getuid() or stat.S_IMODE(held.st_mode) != 0o600:
                    continue
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if os.read(lease, len(MARKER) + 1) != MARKER:
                    continue
                names = set(os.listdir(folder))
                if not names <= BINARIES | {'.lease'}:
                    continue
                if any(not stat.S_ISREG(os.stat(item, dir_fd=folder, follow_symlinks=False).st_mode) for item in names):
                    continue
                for item in names - {'.lease'}:
                    os.unlink(item, dir_fd=folder)
                os.unlink('.lease', dir_fd=folder)
                current = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
                if (current.st_dev, current.st_ino) == (info.st_dev, info.st_ino):
                    os.rmdir(name, dir_fd=root_fd)
            except OSError:
                continue  # includes live locks, links, changed folders and interrupted old launches
            finally:
                if lease is not None:
                    os.close(lease)
                if folder is not None:
                    os.close(folder)
    finally:
        os.close(root_fd)
