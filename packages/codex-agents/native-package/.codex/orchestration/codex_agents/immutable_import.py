"""GL-STORE-11: snapshot untrusted files before interpreting any of their bytes.

Directory descriptors pin every component; rechecking the chain detects replacement.
No file I/O at import time. Returned bytes have no live connection to the source.
"""
import errno
import json
import os
from pathlib import Path
import stat

JSON_DEPTH_MAX = 64


class UnsafeImport(OSError):
    """The input could not be captured as one stable regular file."""


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _capture(path, regions, *, parent_fd=None):
    """One pinned open and identity check for all bounded regions, before any consumer runs."""
    path = Path(os.path.abspath(path))
    if os.uname().sysname == 'Darwin' and path.parts[1:2] in (('tmp',), ('var',), ('etc',)):
        path = Path('/private').joinpath(*path.parts[1:])
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    opened, chain = [], []
    try:
        parent = os.open('/', flags | os.O_DIRECTORY)
        opened.append(parent)
        for name in path.parts[1:-1]:
            fd = os.open(name, flags | os.O_DIRECTORY, dir_fd=parent)
            opened.append(fd)
            info = os.fstat(fd)
            chain.append((parent, name, info.st_dev, info.st_ino))
            parent = fd
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=parent)
        opened.append(fd)
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise UnsafeImport('import requires a single-link regular file')
        if parent_fd is not None:
            expected, actual = os.fstat(parent_fd), os.fstat(parent)
            if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
                raise UnsafeImport('import parent was replaced')
        captured = []
        for start, length in regions(before):
            if type(start) is not int or type(length) is not int or start < 0 or length < 0:
                raise ValueError('invalid import region')
            os.lseek(fd, start, os.SEEK_SET)
            wanted = min(length, max(0, before.st_size - start))
            chunks, total = [], 0
            while total < wanted:
                chunk = os.read(fd, min(65536, wanted - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            if total != wanted:
                raise UnsafeImport('import size changed during snapshot')
            captured.append(b''.join(chunks))
        after = os.fstat(fd)
        # Once opened and read, a name that is gone is a changed import, never absence (U14 decision 2, D1324): only a file
        # that was never there gives the caller's FileNotFoundError.
        try:
            named = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            raise UnsafeImport('import vanished during snapshot') from None
        if _identity(before) != _identity(after) or _identity(after) != _identity(named):
            raise UnsafeImport('import changed during snapshot')
        for directory, name, device, inode in chain:
            try:
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                raise UnsafeImport('import parent vanished during snapshot') from None
            if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != (device, inode):
                raise UnsafeImport('import parent was replaced')
        return captured, before
    except (FileNotFoundError, UnsafeImport):
        raise
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise UnsafeImport('import path must not be a symlink or non-directory component') from exc
        raise UnsafeImport('import could not be captured') from exc
    finally:
        for fd in reversed(opened):
            os.close(fd)


def snapshot(path, max_bytes, *, tail=False, with_info=False, parent_fd=None, trim_tail=True):
    """Capture one whole file or its bounded tail; optionally return its verified stat."""
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError('invalid import byte bound')

    def regions(info):
        if not tail and info.st_size > max_bytes:
            raise UnsafeImport('import exceeds its byte bound')
        return [(max(0, info.st_size - max_bytes) if tail else 0, max_bytes)]

    captured, info = _capture(path, regions, parent_fd=parent_fd)
    data = captured[0]
    if tail and trim_tail and info.st_size > max_bytes:
        newline = data.find(b'\n')
        data = data[newline + 1:] if newline >= 0 else b''
    return (data, info) if with_info else data


def snapshot_region(path, offset, max_bytes):
    """Capture a bounded incremental window with the same identity and parent checks."""
    if type(offset) is not int or offset < 0 or type(max_bytes) is not int or max_bytes < 0:
        raise ValueError('invalid import region')
    captured, _ = _capture(path, lambda _: [(offset, max_bytes)])
    return captured[0]


class CapturedStream:
    """A sparse, immutable view of the initial and current command-stream windows."""
    def __init__(self, regions, data):
        self.regions, self.data, self.position = regions, data, 0

    def seek(self, position):
        self.position = position

    def read(self, size):
        for (start, length), data in zip(self.regions, self.data):
            if start <= self.position and self.position + size <= start + length:
                offset = self.position - start
                result = data[offset:offset + size]
                self.position += len(result)
                return result
        raise UnsafeImport('read outside captured command windows')


def command_snapshot(path, offset, read_max, head_max, tail_max):
    start = 0 if offset <= head_max else offset - tail_max
    regions = [(0, read_max), (start, offset - start + read_max)]
    data, info = _capture(path, lambda _: regions)
    return CapturedStream(regions, data), info


def parse_json(raw, **options):
    """Parse captured bytes only, rejecting nesting before the recursive decoder."""
    text = raw.decode('utf-8') if isinstance(raw, bytes) else raw
    depth, quoted, escaped = 0, False, False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in '[{':
            depth += 1
            if depth > JSON_DEPTH_MAX:
                raise ValueError('import JSON exceeds nesting bound')
        elif char in ']}':
            depth -= 1
    def reject_constant(value):
        raise ValueError('invalid JSON constant: ' + value)

    options.setdefault('parse_constant', reject_constant)
    return json.loads(text, **options)
