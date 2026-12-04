"""S21: committed-tree staging for a future write box; no child launch permission.

Owner Git is read through hardened plumbing only. Child Git objects and its index are
written from raw bytes without invoking Git in that repository (even during cleanup).
Staging is input to a capped in-container memory folder, not a host disk quota.
All file creation/removal goes through pinned no-follow directory descriptors.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import math
import os
import re
import stat
import struct
import subprocess
import time
import unicodedata
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import hardened_git as hg, health_workspaces as hw, host_paths

MAX_FILE_BYTES = 4 * 1_048_576
MAX_WORKSPACE_BYTES = 16 * 1_048_576
MAX_WORKSPACE_FILES = 2000
MAX_LISTING_BYTES = 4 * 1_048_576
MAX_HISTORY_BYTES = 16_384
MAX_HISTORY_INPUT_BYTES = 65_536
PREPARATION_SECONDS = 30
MEMORY_BYTES = 64 * 1_048_576
MAX_STAGING_WORKSPACES = 8
MAX_STAGING_BYTES = 256 * 1_048_576
_CHILD = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}')
_OID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0)


@dataclass(frozen=True)
class ManifestEntry:
    path: str
    mode: str
    size: int
    sha256: str


@dataclass(frozen=True)
class HistoryContext:
    """An approved, recorded summary. Only history_context should create this value."""
    text: bytes
    _seal: object

    @property
    def ok(self):
        return True


_HISTORY_SEAL = object()
_WORKSPACE_SEAL = object()


@dataclass(frozen=True)
class PreparedWorkspace:
    path: Path
    repo: Path
    manifest: tuple[ManifestEntry, ...]
    memory_tmpfs: str
    state_root: Path
    identity: tuple[int, int]
    marker: bytes
    _issuer: tuple[object, int]

    @property
    def ok(self):
        return True


@dataclass(frozen=True)
class Removed:
    @property
    def ok(self):
        return True


class _Stop(Exception):
    def __init__(self, reason, message):
        self.refusal = hg.Refusal(reason, message)


def _deadline(deadline):
    if time.monotonic() >= deadline:
        raise _Stop('workspace_deadline', 'Preparing the workspace took too long; try again.')


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def _history_input_size(value, limit):
    """Bound traversal and individual encoder tokens, then count JSON UTF-8 as it streams.

    iterencode alone can allocate an arbitrarily large string token or sorted key
    list. The first pass bounds those allocations by the same input budget. It
    counts a lower bound, without copying text or containers, and stops immediately.
    """
    remaining = limit

    def visit(item):
        nonlocal remaining
        if isinstance(item, str):
            remaining -= max(2, len(item))
        elif type(item) is int:
            remaining -= max(1, item.bit_length() // 4)
        else:
            remaining -= 1
        if remaining < 0:
            raise _Stop('history_too_large', 'History context is larger than the allowed byte limit.')
        if type(item) is dict:
            for key, child in item.items():
                if type(key) is not str:
                    raise ValueError
                visit(key)
                visit(child)
        elif type(item) is list:
            for child in item:
                visit(child)
        elif not isinstance(item, (str, int, float, bool, type(None))):
            raise ValueError

    visit(value)
    size = 0
    encoder = json.JSONEncoder(sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    for chunk in encoder.iterencode(value):
        size += len(chunk.encode('utf-8'))
        if size > limit:
            raise _Stop('history_too_large', 'History context is larger than the allowed byte limit.')
    return size


def history_context(rows, *, approved=False, record=None, max_bytes=MAX_HISTORY_BYTES,
                    max_input_bytes=MAX_HISTORY_INPUT_BYTES):
    """Sanitize an explicitly selected text summary, record its digest, then expose bytes.

    This never reads Git history. Approval and recording come from the trusted caller;
    arbitrary author/ref/remote fields are never copied. No context is the default.
    """
    if approved is not True:
        return hg.Refusal('history_approval_required', 'History context needs your approval before it can be shared.')
    if not callable(record):
        return hg.Refusal('history_record_required', 'History context needs a saved approval record before it can be shared.')
    if (type(max_bytes) is not int or not 0 <= max_bytes <= MAX_HISTORY_BYTES
            or type(max_input_bytes) is not int or not 0 <= max_input_bytes <= MAX_HISTORY_INPUT_BYTES):
        return hg.Refusal('history_too_large', 'History context is larger than the allowed byte limit.')
    try:
        _history_input_size(rows, max_input_bytes)
        if type(rows) is not list:
            raise ValueError
        lines = []
        for row in rows:
            if type(row) is not dict or type(row.get('subject')) is not str:
                raise ValueError
            for key in ('subject', 'body'):
                value = row.get(key, '')
                if type(value) is not str or any(unicodedata.category(c).startswith('C') and c != '\n' for c in value):
                    raise ValueError
                for line in value.splitlines():
                    if re.search(r'(?i)^\s*(author|committer|date|commit|tree|parent|ref|remote|signature|merge|signed-off-by)\s*[: ]', line):
                        continue
                    line = re.sub(r'\b[0-9a-fA-F]{40,64}\b|\S+@\S+|(?:https?|ssh|file)://\S+', '', line).strip()
                    if line:
                        lines.append(line)
        text = ('\n'.join(lines) + '\n').encode('utf-8')
    except _Stop as stopped:
        return stopped.refusal
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return hg.Refusal('history_unsafe', 'History context must contain plain selected summary text.')
    if len(text) > max_bytes:
        return hg.Refusal('history_too_large', 'History context is larger than the allowed byte limit.')
    try:
        recorded = record({'sha256': hashlib.sha256(text).hexdigest(), 'bytes': len(text)})
    except Exception:
        recorded = False
    if recorded is not True:
        return hg.Refusal('history_record_required', 'History context could not be recorded, so it was not shared.')
    return HistoryContext(text, _HISTORY_SEAL)


def _listing(executable, project, base, max_files, max_listing_bytes, deadline):
    completed = hg.run_hardened_git(executable, project, 'ls-tree', '-r', '-z', '--full-tree', base,
                                   max_output_bytes=max_listing_bytes, deadline=deadline)
    if completed.returncode:
        raise _Stop('workspace_tree_unsafe', 'The committed project tree could not be read safely.')
    entries, paths, spellings = [], set(), {}
    for record in completed.stdout.split(b'\0'):
        _deadline(deadline)
        if not record:
            continue
        try:
            header, raw_path = record.split(b'\t', 1)
            mode, kind, oid = header.decode('ascii').split(' ')
            path = raw_path.decode('utf-8')
            parts = path.split('/')
            folded = [unicodedata.normalize('NFC', part).casefold() for part in parts]
            if '.git' in folded or any(folded[i:i + 2] == ['.cocolo', 'staging'] for i in range(len(parts))):
                continue
            if (mode not in ('100644', '100755') or kind != 'blob' or _OID.fullmatch(oid) is None
                    or any(part in ('', '.', '..') or '\\' in part or ':' in part
                           or any(unicodedata.category(c).startswith('C') for c in part) for part in parts)
                    or path in paths or len(parts) > 48):
                raise ValueError
            # Detect prefix as well as full-path collisions on case-insensitive/normalizing filesystems.
            for i in range(1, len(parts) + 1):
                key, spelling = '/'.join(folded[:i]), '/'.join(parts[:i])
                if key in spellings and spellings[key] != spelling:
                    raise ValueError
                spellings[key] = spelling
            paths.add(path)
            entries.append((path, mode, oid))
        except (ValueError, UnicodeError):
            raise _Stop('workspace_tree_unsafe', 'The committed project tree contains a path or file type that cannot be exported safely.') from None
        if len(entries) > max_files:
            raise _Stop('workspace_too_large', 'The committed project tree has too many files for this workspace.')
    if any('/'.join(path.split('/')[:i]) in paths for path in paths for i in range(1, len(path.split('/')))):
        raise _Stop('workspace_tree_unsafe', 'The committed project tree contains conflicting file paths.')
    return sorted(entries, key=lambda e: e[0].encode())


def _snapshot(executable, project, listing, max_bytes, deadline):
    blobs, total = [], 0
    for path, mode, oid in listing:
        _deadline(deadline)
        size_call = hg.run_hardened_git(executable, project, 'cat-file', '-s', oid,
                                       max_output_bytes=128, deadline=deadline)
        try:
            size = int(size_call.stdout)
        except ValueError:
            size = -1
        if size_call.returncode or size < 0:
            raise _Stop('workspace_tree_unsafe', 'A committed project file could not be read safely.')
        total += size
        if size > MAX_FILE_BYTES or total > max_bytes:
            raise _Stop('workspace_too_large', 'The committed project files exceed the workspace byte limit.')
        blob = hg.run_hardened_git(executable, project, 'cat-file', 'blob', oid,
                                  max_output_bytes=max(1, size), deadline=deadline)
        data = blob.stdout
        algorithm = 'sha1' if len(oid) == 40 else 'sha256'
        digest = hashlib.new(algorithm, b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        if blob.returncode or len(data) != size or digest != oid:
            raise _Stop('workspace_tree_unsafe', 'A committed project file did not match its recorded bytes.')
        blobs.append((ManifestEntry(path, mode, size, hashlib.sha256(data).hexdigest()), data))
    return blobs


def _open_directory(parent, name, *, create=False):
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    descriptor = os.open(name, _DIRECTORY, dir_fd=parent)
    info = os.fstat(descriptor)
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        os.close(descriptor)
        raise OSError('unsafe directory')
    return descriptor


def _file(parent, name, data, mode=0o600):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=parent)
    with os.fdopen(fd, 'wb') as handle:
        os.fchmod(handle.fileno(), mode)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _object(objects, kind, data):
    raw = kind.encode() + b' ' + str(len(data)).encode() + b'\0' + data
    oid = hashlib.sha1(raw).digest()
    shard = _open_directory(objects, oid.hex()[:2], create=True)
    try:
        try:
            _file(shard, oid.hex()[2:], zlib.compress(raw))
        except FileExistsError:
            pass  # identical content within this newly created private object store
    finally:
        os.close(shard)
    return oid


def _tree(objects, node):
    raw = bytearray()
    for name, value in sorted(node.items(), key=lambda e: e[0] + (b'/' if type(e[1]) is dict else b'')):
        mode, oid = (b'40000', _tree(objects, value)) if type(value) is dict else value
        raw.extend(mode + b' ' + name + b'\0' + oid)
    return _object(objects, 'tree', bytes(raw))


def _materialize(folder, blobs, deadline):
    with contextlib.ExitStack() as stack:
        def directory(parent, name):
            fd = _open_directory(parent, name, create=True)
            stack.callback(os.close, fd)
            return fd

        repo = directory(folder, 'repo')
        git = directory(repo, '.git')
        objects = directory(git, 'objects')
        info = directory(git, 'info')
        # Child-local conversions would otherwise make a raw committed CRLF blob appear dirty
        # immediately, and stash/restore would change it. Keep local operations on raw bytes too.
        _file(info, 'attributes', b'* -text -filter -ident -working-tree-encoding\n')
        refs = directory(git, 'refs')
        heads = directory(refs, 'heads')
        _file(git, 'config', b'[core]\nrepositoryformatversion = 0\nbare = false\nfilemode = true\nhooksPath = /dev/null\n'
              b'[protocol]\nallow = never\n[credential]\nhelper =\n[commit]\ngpgSign = false\n')
        tree, index = {}, bytearray(b'DIRC' + struct.pack('!II', 2, len(blobs)))
        for entry, data in blobs:
            _deadline(deadline)
            parts = entry.path.split('/')
            # At most one path's levels stay open; the file count cannot exhaust process descriptors.
            with contextlib.ExitStack() as levels:
                parent = repo
                for part in parts[:-1]:
                    parent = _open_directory(parent, part, create=True)
                    levels.callback(os.close, parent)
                _file(parent, parts[-1], data, 0o755 if entry.mode == '100755' else 0o644)
                info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            oid = _object(objects, 'blob', data)
            node = tree
            for part in parts[:-1]:
                node = node.setdefault(part.encode(), {})
            node[parts[-1].encode()] = (entry.mode.encode(), oid)
            # Index v2 with the exact raw blob ID; no filters, attributes or ignores are consulted.
            fields = [int(info.st_ctime), info.st_ctime_ns % 1_000_000_000,
                      int(info.st_mtime), info.st_mtime_ns % 1_000_000_000,
                      info.st_dev, info.st_ino, int(entry.mode, 8), info.st_uid, info.st_gid, entry.size]
            name = entry.path.encode()
            record = struct.pack('!10I', *(n & 0xffffffff for n in fields)) + oid + struct.pack('!H', min(len(name), 0xfff)) + name + b'\0'
            index.extend(record + b'\0' * (-len(record) % 8))
        root = _tree(objects, tree)
        commit = _object(objects, 'commit', b'tree ' + root.hex().encode() + b'\n'
                         b'author CoCoLo <workspace@invalid> 0 +0000\n'
                         b'committer CoCoLo <workspace@invalid> 0 +0000\n\nWorkspace snapshot\n')
        _file(heads, 'workspace', commit.hex().encode() + b'\n')
        _file(git, 'HEAD', b'ref: refs/heads/workspace\n')
        _file(git, 'index', bytes(index) + hashlib.sha1(index).digest())


_IGNORE = b'*\n'


def _ignore_staging(parent):
    """AUDA1-R4: never replace or edit an existing ignore file. An absent one is published complete through a hard
    link, which fails if the name exists; an existing one is used only when it is exactly CoCoLo's rule. Anything
    else (other rules, a link, not a regular file) refuses before any reservation and stays byte-identical."""
    if _control_matches(parent, '.gitignore', _IGNORE):
        return
    temporary = '.gitignore-' + os.urandom(12).hex()
    try:
        _file(parent, temporary, _IGNORE)
        try:
            os.link(temporary, '.gitignore', src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        except FileExistsError:
            if not _control_matches(parent, '.gitignore', _IGNORE):
                raise _Stop('workspace_ignore_conflict',
                            "The project's .cocolo/staging/.gitignore has content CoCoLo did not write, so it was "
                            "left unchanged. Make it contain only the line '*' (or remove it), then try again.") from None
        os.fsync(parent)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=parent)


def _staging_admission(parent, reserve, deadline, additional=1):
    """Count all retained wrappers and bytes through pinned no-follow descriptors.

    Called under the container flock through completion, so simultaneous builders
    cannot both spend the same capacity. Unknown leftovers consume capacity too.
    Child edits are measured on each admission; runtime quotas belong to S28.
    """
    count, total = additional, reserve

    def full():
        raise _Stop('workspace_staging_full', 'Project staging is full; remove stopped workspaces before trying again.')

    def walk(fd):
        nonlocal total
        with os.scandir(fd) as listing:
            for entry in listing:
                _deadline(deadline)
                info = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                if info.st_dev != os.fstat(parent).st_dev or info.st_uid != os.geteuid():
                    raise OSError('unsafe staging entry')
                if stat.S_ISREG(info.st_mode):  # logical bytes: a directory's st_size is filesystem-dependent
                    total += max(0, info.st_size)
                if total > MAX_STAGING_BYTES:
                    full()
                if stat.S_ISDIR(info.st_mode):
                    child = _open_directory(fd, entry.name)
                    try:
                        opened = os.fstat(child)
                        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                            raise OSError('staging changed')
                        walk(child)
                    finally:
                        os.close(child)
                elif not stat.S_ISREG(info.st_mode):
                    raise OSError('unsafe staging entry')

    with os.scandir(parent) as listing:
        for entry in listing:
            _deadline(deadline)
            if entry.name != '.gitignore':
                count += 1
                if count > MAX_STAGING_WORKSPACES:
                    full()
    if count > MAX_STAGING_WORKSPACES or total > MAX_STAGING_BYTES:
        full()
    walk(parent)


def _control_matches(folder, name, data):
    try:
        fd = os.open(name, hw._MARKER_READ, dir_fd=folder)
        try:
            info = os.fstat(fd)
            return (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                    and info.st_size == len(data) and os.read(fd, len(data) + 1) == data)
        finally:
            os.close(fd)
    except OSError:
        return False


def _cleanup_failed_build(parent, child_id, ident, marker):
    """A fresh bounded cleanup share; retain both owner and retry proof if unfinished."""
    from .health_monitor import CheckContext
    budget = hw._Budget(CheckContext(time.monotonic() + PREPARATION_SECONDS, int(time.time() * 1000), None))
    if ident[0] != os.fstat(parent).st_dev:
        return
    if hw._remove_tree(parent, child_id, ident, os.geteuid(), budget):
        return
    folder = hw._look_folder(parent, child_id, ident, os.geteuid())
    if folder is not None:
        try:
            if _control_matches(folder, hw.MARKER, marker):
                with contextlib.suppress(FileExistsError):
                    _file(folder, '.building', b'1\n')
        finally:
            os.close(folder)


def _bound_marker(folder, parent, child_id, ident, expected):
    """AUDA1-R3: the folder's own marker bytes when it is a version 2 write marker of this owner (state root,
    project, instance) bound to exactly this child id, staging container and wrapper (device + inode); else None.
    A copied, relocated or version 1 marker is never ownership proof."""
    try:
        fd = os.open(hw.MARKER, hw._MARKER_READ, dir_fd=folder)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_size > hw.MAX_MARKER_BYTES:
            return None
        data = os.read(fd, hw.MAX_MARKER_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        value = json.loads(data)
    except (ValueError, RecursionError):
        return None
    container = os.fstat(parent)
    if (not hw.write_marker_bound(value, (container.st_dev, container.st_ino), child_id, ident, exact=True)
            or any(value[key] != expected[key] for key in ('instance', 'kind', 'project_id', 'state_root'))):
        return None
    return data


def _retry_failed_build(parent, child_id, expected):
    """Only an unfinished, never-returned build can be reclaimed by preparation.

    The exclusive staging flock excludes any active builder. Successful preparation
    removes .building before returning; duplicate completed ids stay unavailable.
    AUDA1-R3: its marker must be bound to this very wrapper, container and child id.
    """
    try:
        info = os.stat(child_id, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    if hw._entry_problem(info, os.geteuid()) or info.st_dev != os.fstat(parent).st_dev:
        raise OSError('unsafe existing workspace')
    folder = _open_directory(parent, child_id)
    try:
        pinned = os.fstat(folder)
        marker = _bound_marker(folder, parent, child_id, (info.st_dev, info.st_ino), expected)
        if ((pinned.st_dev, pinned.st_ino) != (info.st_dev, info.st_ino) or marker is None
                or not _control_matches(folder, '.building', b'1\n')):
            raise FileExistsError('workspace already reserved')
    finally:
        os.close(folder)
    _cleanup_failed_build(parent, child_id, (info.st_dev, info.st_ino), marker)
    try:
        os.stat(child_id, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise OSError('failed build cleanup still pending')


def _open_pinned(path):
    """AUDA1-R1: a directory descriptor reached one path part at a time from '/', each opened O_NOFOLLOW, so no
    link anywhere in the path (not only its last part) can redirect it."""
    descriptor = os.open('/', _DIRECTORY)
    try:
        for part in Path(path).parts[1:]:
            child = os.open(part, _DIRECTORY, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _still_named(path, descriptor):
    try:
        named, pinned = os.stat(path), os.fstat(descriptor)
    except OSError:
        return False
    return (named.st_dev, named.st_ino) == (pinned.st_dev, pinned.st_ino) and os.path.realpath(path) == str(path)


def _reserve(parent, child_id):
    """AUDA1-R1b: the folder just reserved, opened O_NOFOLLOW, proven empty, owner-only, ours, on the staging
    device and still named by the same identity, before anything is written into it. Raises otherwise; whatever
    stands at the name is then never written into or removed here."""
    folder = _open_directory(parent, child_id)
    try:
        info, named = os.fstat(folder), os.stat(child_id, dir_fd=parent, follow_symlinks=False)
        if ((named.st_dev, named.st_ino) != (info.st_dev, info.st_ino) or info.st_dev != os.fstat(parent).st_dev
                or stat.S_IMODE(info.st_mode) & 0o077 or os.listdir(folder)):
            raise OSError('reservation is not the folder just made')
    except BaseException:
        os.close(folder)
        raise
    return folder, info


def prepare_workspace(*, project_root, base_commit, child_id, state_root, project_id, instance,
                      executable=None, max_bytes=MAX_WORKSPACE_BYTES, max_files=MAX_WORKSPACE_FILES,
                      max_listing_bytes=MAX_LISTING_BYTES, memory_bytes=MEMORY_BYTES, deadline=None, history=None):
    """Prepare a private recorded `.cocolo/staging/<id>/repo`; failures never launch a child.

    A crash leaves its wrapper and owner proof for HM-2b. Handled build failures
    attempt bounded cleanup; preflight refusals create no wrapper. A successful value is cleanup evidence for
    this process; restart cleanup uses the marker plus launch-journal lock proof.
    """
    project = Path(project_root)
    ceiling = time.monotonic() + PREPARATION_SECONDS
    deadline = ceiling if deadline is None else deadline
    if (not project.is_absolute() or str(project) != os.path.realpath(project)
            or type(child_id) is not str or _CHILD.fullmatch(child_id) is None
            or type(base_commit) is not str or _OID.fullmatch(base_commit) is None
            or type(deadline) not in (int, float) or not math.isfinite(deadline)
            or type(max_bytes) is not int or not 0 <= max_bytes <= MAX_WORKSPACE_BYTES
            or type(max_files) is not int or not 0 <= max_files <= MAX_WORKSPACE_FILES
            or type(max_listing_bytes) is not int or not 1 <= max_listing_bytes <= MAX_LISTING_BYTES
            or type(memory_bytes) is not int or not 1_048_576 <= memory_bytes <= MEMORY_BYTES):
        return hg.Refusal('workspace_arguments', 'The workspace location, identity or limits are not safe to use.')
    deadline = min(deadline, ceiling)
    if history is not None and (type(history) is not HistoryContext or history._seal is not _HISTORY_SEAL):
        return hg.Refusal('history_record_required', 'History context needs approval and a saved record before it can be shared.')
    pinned_root = None
    try:
        marker_value = json.loads(host_paths.preparation_owner_marker(state_root, project_id, instance))
        marker_value['kind'] = hw.WriteWorkspaceCheck.owner_kind
        marker_value['state_root'] = 'sha256:' + hashlib.sha256(os.fsencode(marker_value['state_root'])).hexdigest()
        _deadline(deadline)
        executable = hg.git_executable() if executable is None else executable
        problem = hg.git_version_problem(executable, deadline=deadline)
        if problem is not None:
            return problem
        # AUDA1-R1: pin the project before any read; every write goes through this descriptor only.
        pinned_root = _open_pinned(project)
        owner = hg._owner_repository(executable, project, deadline)
        if isinstance(owner, hg.Refusal):
            return owner
        commit_type = hg.run_hardened_git(executable, project, 'cat-file', '-t', base_commit,
                                          max_output_bytes=128, deadline=deadline)
        if commit_type.returncode or commit_type.stdout != b'commit\n':
            return hg.Refusal('workspace_tree_unsafe', 'A workspace must start from a committed project tree.')
        listing = _listing(executable, project, base_commit, max_files, max_listing_bytes, deadline)
        blobs = _snapshot(executable, project, listing, max_bytes, deadline)
        # Conservative room for both raw files and independent objects, plus index/tree/control overhead.
        if sum(e.size for e, _ in blobs) * 3 + len(blobs) * 4096 + 65_536 > memory_bytes:
            return hg.Refusal('workspace_too_large', 'The workspace does not fit the selected memory folder size.')
        _deadline(deadline)
        if not _still_named(project, pinned_root):
            return hg.Refusal('workspace_moved', 'The project folder moved or changed while the workspace was '
                              'prepared, so nothing was written. Try again.')
        with contextlib.ExitStack() as stack:
            parent = pinned_root
            for name in ('.cocolo', 'staging'):
                parent = _open_directory(parent, name, create=True)
                stack.callback(os.close, parent)
            # One preparation per project at a time; the descriptor is already pinned.
            fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _ignore_staging(parent)
            _retry_failed_build(parent, child_id, marker_value)
            reserve = sum(e.size for e, _ in blobs) * 3 + len(blobs) * 4096 + 65_536
            if history is not None:
                reserve += len(history.text)
            _staging_admission(parent, reserve, deadline)
            # Exclusive reservation: an existing record is never overwritten.
            os.mkdir(child_id, 0o700, dir_fd=parent)
            folder = None
            marker_written = False
            try:
                folder, info = _reserve(parent, child_id)
                staging = os.fstat(parent)
                # AUDA1-R3: bound to this child id, allocation, staging container and wrapper identity.
                marker = _json(marker_value | {
                    'version': 2, 'child_id': child_id, 'allocation': os.urandom(16).hex(),
                    'container': [staging.st_dev, staging.st_ino], 'wrapper': [info.st_dev, info.st_ino]})
                _file(folder, hw.MARKER, marker)
                marker_written = True
                _file(folder, '.building', b'1\n')
                manifest = tuple(entry for entry, _ in blobs)
                _file(folder, 'manifest.json', _json([vars(e) for e in manifest]))
                if history is not None:
                    _file(folder, 'history.txt', history.text)
                _materialize(folder, blobs, deadline)
                _staging_admission(parent, 0, deadline, additional=0)
                _deadline(deadline)
                path = project / '.cocolo' / 'staging' / child_id
                named = os.lstat(path)
                if ((named.st_dev, named.st_ino) != (info.st_dev, info.st_ino)
                        or os.path.realpath(path) != str(path)):
                    raise OSError('staging changed')
                os.unlink('.building', dir_fd=folder)
                return PreparedWorkspace(path, path / 'repo', manifest,
                                         f'/workspace:rw,size={memory_bytes},mode=0700', Path(state_root),
                                         (info.st_dev, info.st_ino), marker, (_WORKSPACE_SEAL, os.getpid()))
            except BaseException as error:
                if marker_written and isinstance(error, (OSError, ValueError, _Stop, subprocess.SubprocessError)):
                    with contextlib.suppress(OSError):
                        _cleanup_failed_build(parent, child_id, (info.st_dev, info.st_ino), marker)
                elif not marker_written and folder is not None:
                    # Nothing but a possibly partial marker can precede publication. AUDA1-R1b: only the verified
                    # reservation is touched, by identity; an unverified folder at the name is left as it is, and
                    # an rmdir error never hides the original one.
                    with contextlib.suppress(OSError):
                        os.unlink(hw.MARKER, dir_fd=folder)
                    with contextlib.suppress(OSError):
                        named = os.stat(child_id, dir_fd=parent, follow_symlinks=False)
                        if (named.st_dev, named.st_ino) == (info.st_dev, info.st_ino):
                            os.rmdir(child_id, dir_fd=parent)
                raise
            finally:
                if folder is not None:
                    os.close(folder)
    except _Stop as stopped:
        return stopped.refusal
    except hg.GitOutputLimitError:
        return hg.Refusal('workspace_too_large', 'The committed tree listing exceeds the workspace byte limit.')
    except subprocess.TimeoutExpired:
        return hg.Refusal('workspace_deadline', 'Preparing the workspace took too long; try again.')
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        return hg.Refusal('workspace_unavailable', 'The workspace could not be prepared safely; any recorded leftover was kept for cleanup.')
    finally:
        if pinned_root is not None:
            os.close(pinned_root)


def remove_workspace(workspace, *, stopped=False, deadline=None, owner_journal=None):
    """Checked, bounded cleanup; no Git reads of child metadata, no deletion of a live run."""
    if (type(workspace) is not PreparedWorkspace or stopped is not True
            or workspace._issuer != (_WORKSPACE_SEAL, os.getpid())):
        return hg.Refusal('workspace_live', 'The workspace stays until its run and service have stopped.')
    path = workspace.path
    try:
        if os.path.realpath(path.parent) != str(path.parent):
            raise OSError('unsafe staging')
        parent = os.open(path.parent, _DIRECTORY)
        try:
            pinned, named = os.fstat(parent), os.lstat(path.parent)
            if (not stat.S_ISDIR(pinned.st_mode) or pinned.st_uid != os.geteuid()
                    or (named.st_dev, named.st_ino) != (pinned.st_dev, pinned.st_ino)
                    or os.path.realpath(path.parent) != str(path.parent)):
                raise OSError('staging parent changed')
            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if hw._entry_problem(info, os.geteuid()) or (info.st_dev, info.st_ino) != workspace.identity:
                raise OSError('workspace changed')
            check = hw.WriteWorkspaceCheck(container=path.parent, state_root=workspace.state_root)
            owner, _ = check._owner(parent, path.name, workspace.identity,
                                    owner_journal=owner_journal, expected_marker=workspace.marker)
            if owner != 'stopped':
                return hg.Refusal('workspace_live', 'The workspace stays until its run and service have stopped.')
            from .health_monitor import CheckContext
            end = time.monotonic() + PREPARATION_SECONDS if deadline is None else deadline
            budget = hw._Budget(CheckContext(end, int(time.time() * 1000), None))
            hw._remove_tree(parent, path.name, workspace.identity, os.geteuid(), budget)
            try:
                os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return Removed()
        finally:
            os.close(parent)
    except (OSError, ValueError):
        pass
    return hg.Refusal('workspace_removal_failed', 'The workspace could not be proven removed; its record stays for another cleanup attempt.')
