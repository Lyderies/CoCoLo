"""GL-STORE-9: display-only HEAD reader, with no git executable or config parser.

Only normal .git directories and direct loose/packed branch refs are understood.
Linked worktrees, submodules, reftables and symbolic ref chains are unavailable,
never an excuse to run host git. OIDs are untrusted display labels, not authority;
seven characters are a display prefix, not a uniqueness claim. No objects,
alternates, config, includes, attributes, hooks or environment variables are read.
"""
import contextlib
import os
from pathlib import Path
import re
import stat

MAX_REF_BYTES = 65536
_OID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
_REF = re.compile(r'refs/[A-Za-z0-9_./-]+')


def _directory(stack, name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


def _read(parent, name, *, strip=True):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=parent)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > MAX_REF_BYTES:
            raise ValueError('unsafe git reference')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            data = stream.read(MAX_REF_BYTES + 1)
        after = os.fstat(fd)
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        def identity(info):
            return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)
        if len(data) > MAX_REF_BYTES or identity(before) != identity(after) or identity(after) != identity(current):
            raise ValueError('git reference changed during read')
        text = data.decode('ascii')
        return text.strip() if strip else text
    finally:
        os.close(fd)


def _valid_ref(ref):
    return (_REF.fullmatch(ref) is not None and '..' not in ref and '@{' not in ref
            and all(part and not part.startswith('.') and not part.endswith(('.', '.lock'))
                    for part in ref.split('/')))


def _packed_oid(contents, wanted):
    width, previous, found = None, False, None
    seen = set()
    for index, line in enumerate(contents.splitlines()):
        if line.startswith('#'):
            if index != 0 or not line.startswith('# pack-refs with: '):
                raise ValueError('invalid packed refs header')
            traits = line[len('# pack-refs with: '):].split()
            if not traits or len(traits) != len(set(traits)) or set(traits) - {'peeled', 'fully-peeled', 'sorted'}:
                raise ValueError('invalid packed refs traits')
            previous = False
            continue
        if line.startswith('^'):
            oid = line[1:]
            if not previous or _OID.fullmatch(oid) is None or len(oid) != width:
                raise ValueError('invalid peeled ref')
            previous = False
            continue
        fields = line.split(' ')
        if len(fields) != 2 or _OID.fullmatch(fields[0]) is None or not _valid_ref(fields[1]):
            raise ValueError('invalid packed ref')
        oid, ref = fields
        if ref in seen or (width is not None and len(oid) != width):
            raise ValueError('duplicate or mixed-width packed ref')
        seen.add(ref)
        width, previous = len(oid), True
        if ref == wanted:
            found = oid
    return found


def snapshot(cwd):
    """Return (branch, display HEAD), or raise OSError/ValueError on unavailable evidence.

    Directory descriptors prevent a replacement from redirecting subsequent opens.
    No symlink component, redirected .git file, or ancestor repository is followed.
    """
    with contextlib.ExitStack() as stack:
        parts = Path(os.path.abspath(cwd)).parts
        folder = _directory(stack, parts[0])
        for part in parts[1:]:
            folder = _directory(stack, part, folder)
        gitdir = _directory(stack, '.git', folder)
        head = _read(gitdir, 'HEAD')
        if _OID.fullmatch(head):
            return 'HEAD', head[:7]
        if not head.startswith('ref: '):
            raise ValueError('invalid HEAD')
        ref = head[5:]
        if not ref.startswith('refs/heads/') or not _valid_ref(ref):
            raise ValueError('invalid branch ref')
        refdir = gitdir
        try:
            for part in ref.split('/')[:-1]:
                refdir = _directory(stack, part, refdir)
            oid = _read(refdir, ref.rsplit('/', 1)[1])
        except FileNotFoundError:
            oid = _packed_oid(_read(gitdir, 'packed-refs', strip=False), ref)
        if oid is None or _OID.fullmatch(oid) is None or _read(gitdir, 'HEAD') != head:
            raise ValueError('unavailable or changing HEAD')
        return ref[len('refs/heads/'):], oid[:7]
