"""S23: bounded raw-file extraction from a stopped S21 workspace.

Only the trusted owner's committed tree is read with host Git, through hardened_git.
Child Git metadata is never opened. This grants no launch, check or landing authority.
The caller must establish writer quiescence before asserting stopped=True (S28).
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import dataclasses
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import time
import unicodedata
import zlib
from collections import Counter
from pathlib import Path

from . import gate_policy, hardened_git as hg, workspace as ws

MAX_FILES = 2000
MAX_FILE_BYTES = ws.MAX_FILE_BYTES
MAX_TOTAL_BYTES = 16 * 1_048_576
MAX_PATCH_BYTES = hg.MAX_PATCH_BYTES
# Worst-case JSON path escaping is six bytes per input byte. The remaining
# 256 bytes per file plus 4 KiB cover manifest fields and fixed custody fields.
MAX_MANIFEST_BYTES = MAX_FILES * (6 * 4096 + 256) + 4096
MAX_ENVELOPE_BYTES = 4 * ((MAX_PATCH_BYTES + 2) // 3) + MAX_MANIFEST_BYTES
MAX_ENTRIES = 10_000
MAX_DEPTH = 48
MAX_PATH_BYTES = 4096
EXTRACTION_SECONDS = 30
# Decision 456: the ONLY executable grant configuration point. Starts empty;
# final owner policy/approval and downstream landing permission are still pending.
OWNER_EXECUTABLE_ALLOWLIST: frozenset[str] = frozenset()
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0)
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0)
_BASE85 = b'0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!#$%&()*+-;<=>?@^_`{|}~'


@dataclasses.dataclass(frozen=True)
class PatchEnvelope:
    base_commit: str
    base_manifest_digest: str
    manifest: tuple[ws.ManifestEntry, ...]
    manifest_digest: str
    patch: bytes
    patch_digest: str
    envelope: bytes

    @property
    def ok(self):
        return True


class _Stop(Exception):
    def __init__(self, reason, message):
        self.refusal = hg.Refusal(reason, message)


def _unsafe():
    raise _Stop('patch_unsafe', 'The workspace contains an unsafe entry or changed during extraction.')


def _large():
    raise _Stop('patch_too_large', 'The extracted change exceeds a file, count or byte limit.')


def _check(deadline):
    if time.monotonic() >= deadline:
        raise _Stop('patch_deadline', 'Extracting the change took too long; try again after stopping its writers.')


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def _manifest_digest(manifest):
    return hashlib.sha256(_json([dataclasses.asdict(entry) for entry in manifest])).hexdigest()


def _key(part):
    return unicodedata.normalize('NFKC', part).casefold()


def _verifier_keys(verifier_inputs):
    """The normalised verifier-input prefixes: sorted, de-duplicated tuples of folded components."""
    return tuple(sorted({tuple(_key(p) for p in _parts(path)) for path in verifier_inputs}))


def _verifier_digest(excluded):
    """S24-2c: one JSON array of components per prefix, never a joined string: a component that folds to
    contain '/' (U+FF0F) must not hash like a real separator."""
    return hashlib.sha256(_json([list(prefix) for prefix in excluded])).hexdigest()


def verifier_inputs_digest(verifier_inputs):
    """The envelope's `verifier_inputs_digest` for these host-owned verifier inputs."""
    return _verifier_digest(_verifier_keys(verifier_inputs))


def _parts(path):
    if type(path) is not str:
        _unsafe()
    parts = tuple(path.split('/'))
    if (len(parts) > MAX_DEPTH or len(path.encode('utf-8')) > MAX_PATH_BYTES
            or any(part in ('', '.', '..') or part.rstrip(' .') != part or '\\' in part or ':' in part
                   or any(unicodedata.category(c).startswith('C') for c in part) for part in parts)):
        _unsafe()
    return parts


def _excluded(parts, verifier_inputs):
    keys = tuple(_key(part) for part in parts)
    return ('.git' in keys or any(keys[i:i + 2] == ('.cocolo', 'staging') for i in range(len(keys)))
            or any(keys[:len(prefix)] == prefix for prefix in verifier_inputs))


def _signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns, info.st_uid, info.st_gid)


def _same(before, after):
    if _signature(before) != _signature(after):
        _unsafe()


def _regular(info, device):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_dev != device
            or info.st_uid != os.geteuid()):
        _unsafe()


def _read_file(parent, name, info, max_file_bytes, remaining, deadline):
    _regular(info, os.fstat(parent).st_dev)
    if info.st_size > max_file_bytes or info.st_size > remaining:
        _large()
    fd = os.open(name, _READ, dir_fd=parent)
    try:
        _same(info, os.fstat(fd))
        data = bytearray()
        while True:
            _check(deadline)
            chunk = os.read(fd, min(65_536, info.st_size + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > info.st_size:
                _unsafe()
        if len(data) != info.st_size:
            _unsafe()
        _same(info, os.fstat(fd))
        _same(info, os.stat(name, dir_fd=parent, follow_symlinks=False))
        return bytes(data)
    finally:
        os.close(fd)


def _scan_tree(root, verifier_inputs, max_files, max_file_bytes, max_total_bytes, deadline):
    files, spellings = {}, {}
    total = visited = excluded_count = 0
    device = os.fstat(root).st_dev

    def walk(fd, prefix):
        nonlocal total, visited, excluded_count
        before = os.fstat(fd)
        if before.st_dev != device or not stat.S_ISDIR(before.st_mode) or before.st_uid != os.geteuid():
            _unsafe()
        with os.scandir(fd) as entries:
            for entry in entries:
                _check(deadline)
                parts = prefix + (entry.name,)
                # Recognize metadata before any open/stat: even poisoned gitfiles are ignored.
                if _excluded(parts, verifier_inputs):
                    excluded_count += 1
                    if excluded_count > MAX_ENTRIES:
                        _large()
                    continue
                path = '/'.join(parts)
                _parts(path)
                visited += 1
                if visited > MAX_ENTRIES:
                    _large()
                key = '/'.join(_key(part) for part in parts)
                if key in spellings and spellings[key] != path:
                    _unsafe()
                spellings[key] = path
                info = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                if info.st_dev != device:
                    _unsafe()
                if stat.S_ISDIR(info.st_mode):
                    child = os.open(entry.name, _DIRECTORY, dir_fd=fd)
                    try:
                        _same(info, os.fstat(child))
                        walk(child, parts)
                        _same(info, os.stat(entry.name, dir_fd=fd, follow_symlinks=False))
                    finally:
                        os.close(child)
                else:
                    _regular(info, device)
                    if len(files) >= max_files:
                        _large()
                    data = _read_file(fd, entry.name, info, max_file_bytes, max_total_bytes - total, deadline)
                    total += len(data)
                    mode = '100755' if info.st_mode & 0o111 else '100644'
                    files[path] = (ws.ManifestEntry(path, mode, len(data), hashlib.sha256(data).hexdigest()), data)
        _same(before, os.fstat(fd))

    walk(root, ())
    return files


def _inside_project(store, project, project_fd):
    """AUDA1-M3: whether `store` is the project folder or inside it, by device + inode of it and every parent, or by
    case-folded spelling (a case-insensitive disk names one folder many ways). Unsure means inside."""
    def folded(path):
        return unicodedata.normalize('NFC', str(path)).casefold()

    if store.is_relative_to(project) or folded(store) == folded(project) or folded(store).startswith(folded(project) + '/'):
        return True
    try:
        pinned = os.fstat(project_fd)
        for path in (store, *store.parents):
            info = os.stat(path)
            if (info.st_dev, info.st_ino) == (pinned.st_dev, pinned.st_ino):
                return True
    except OSError:
        return True
    return False


@contextlib.contextmanager
def _base_repository(project, project_fd, base_commit):
    """Never open owner config either: an include there could name child config.

    Support a normal S21 owner repository only. Linked-worktree metadata, alternates
    and unusual layouts fail closed here rather than following a metadata pointer.
    Reading through alternates is safe only for this verified owner object directory;
    no object-writing plumbing is invoked, so Git cannot freshen owner objects.
    """
    with contextlib.ExitStack() as stack:
        git = os.open('.git', _DIRECTORY, dir_fd=project_fd)
        stack.callback(os.close, git)
        objects = os.open('objects', _DIRECTORY, dir_fd=git)
        stack.callback(os.close, objects)
        before = os.fstat(objects)
        location = project / '.git' / 'objects'
        if os.path.realpath(location) != str(location):
            _unsafe()
        _same(before, os.lstat(location))
        try:
            info = os.open('info', _DIRECTORY, dir_fd=objects)
        except FileNotFoundError:
            info = None
        if info is not None:
            stack.callback(os.close, info)
            try:
                os.stat('alternates', dir_fd=info, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                _unsafe()
        temporary = stack.enter_context(tempfile.TemporaryDirectory(prefix='cocolo-patch-'))
        store = Path(os.path.realpath(temporary))
        if _inside_project(store, project, project_fd):
            _unsafe()
        for name in ('objects', 'refs'):
            (store / name).mkdir(mode=0o700)
        hg._write_new(store / 'HEAD', b'ref: refs/heads/unused\n')
        hg._write_new(store / 'config', hg._store_config('sha1' if len(base_commit) == 40 else 'sha256').encode())
        yield hg.PrivateRepository(store, None, (location,))
        _same(before, os.fstat(objects))
        _same(before, os.lstat(location))


def _base(executable, private, base_commit, max_files, max_file_bytes, max_total_bytes, deadline):
    """All base Git calls use host-created metadata and a read-only owner alternate."""
    def git(*args, max_output_bytes):
        return hg.run_hardened_git(executable, private.git_dir, *args, private=private,
                                   max_output_bytes=max_output_bytes, deadline=deadline)

    kind = git('cat-file', '-t', base_commit, max_output_bytes=128)
    if kind.returncode or kind.stdout != b'commit\n':
        raise _Stop('patch_base_mismatch', 'The pinned committed base is unavailable or does not match the workspace.')
    tree = git('ls-tree', '-r', '-z', '--full-tree', base_commit, max_output_bytes=ws.MAX_LISTING_BYTES)
    if tree.returncode:
        _unsafe()
    listing = []
    for record in tree.stdout.split(b'\0'):
        if not record:
            continue
        header, raw_path = record.split(b'\t', 1)
        mode, kind, oid = header.decode('ascii').split(' ')
        path = raw_path.decode('utf-8')
        folded = tuple(unicodedata.normalize('NFC', p).casefold() for p in path.split('/'))
        # Match S21's baseline manifest before applying stronger import exclusions.
        if ('.git' in folded
                or any(folded[i:i + 2] == ('.cocolo', 'staging') for i in range(len(folded)))):
            continue
        _parts(path)
        if mode not in ('100644', '100755') or kind != 'blob' or ws._OID.fullmatch(oid) is None:
            _unsafe()
        listing.append((path, mode, oid))
        if len(listing) > max_files:
            _large()
    files, total = {}, 0
    for path, mode, oid in listing:
        _check(deadline)
        _parts(path)
        size_call = git('cat-file', '-s', oid, max_output_bytes=128)
        size = int(size_call.stdout)
        if size_call.returncode or size < 0:
            _unsafe()
        total += size
        if size > max_file_bytes or total > max_total_bytes:
            _large()
        blob = git('cat-file', 'blob', oid, max_output_bytes=max(1, size))
        data = blob.stdout
        algorithm = 'sha1' if len(oid) == 40 else 'sha256'
        if blob.returncode or len(data) != size or _blob_oid(data, algorithm) != oid:
            _unsafe()
        files[path] = (ws.ManifestEntry(path, mode, size, hashlib.sha256(data).hexdigest()), data)
    return files


def _blob_oid(data, algorithm):
    return hashlib.new(algorithm, b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


# Decode one layer of bounded quoted literals, never recursive decompression.
_ENCODED_LITERAL = re.compile(rb"([\"'])([A-Za-z0-9+/_=-]{32,65536})\1")


def _secret_matches(data):
    # Reuse runtime credential patterns and host-value rules. Assignment matches
    # are narrowed to complete literal values to avoid treating calls/prose as keys.
    from . import bridge
    views = Counter()
    for text in {data.decode('utf-8', 'replace'), data.decode('latin1')}:
        found = Counter()
        for name, value in os.environ.items():
            if len(value) >= 8 and bridge._SECRET_NAME.search(name):
                for form in {value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]}:
                    if form:
                        found[('host', form)] += text.count(form)
        for pattern in bridge._SECRET_PATTERNS:
            found.update(('pattern', match.group()) for match in pattern.finditer(text))
        for match in bridge._SECRET_ASSIGNMENT.finditer(text):
            prefix = match.group(1)
            value = match.group()[len(prefix):]
            tail = text[match.end():]
            if prefix.endswith(('"', "'")):
                complete = tail.startswith(prefix[-1])
            else:
                complete = not tail or tail.startswith(('\n', '\r', ',', ';', '}', ' #'))
            if complete and re.fullmatch(r'[A-Za-z0-9_+/=.-]{6,}', value):
                found[('assignment', value)] += 1
        views |= found  # Alternate text decodings must not double-count a match.
    return views


def _secret_inventory(data):
    found = _secret_matches(data)
    for match in _ENCODED_LITERAL.finditer(data):
        literal = match.group(2)
        decoded = set()
        if len(literal) % 2 == 0 and re.fullmatch(rb'[0-9a-fA-F]+', literal):
            decoded.add(bytes.fromhex(literal.decode('ascii')))
        try:
            decoded.add(base64.b64decode(literal, altchars=b'-_', validate=True))
        except (ValueError, binascii.Error):
            pass
        for value in decoded:
            found.update(_secret_matches(value))
    return found


def _scan_secret(path, old, new, *, added_path=False):
    if (_secret_inventory(new) - _secret_inventory(old)
            or (added_path and _secret_matches(path.encode('utf-8')))):
        raise _Stop('patch_secret', 'The extracted change contains a credential; remove it before trying again.')


def _policy(path, old, new, allowlist):
    parts = _parts(path)
    denied = gate_policy._deny_class(parts)
    # .cocolo is project configuration here; client configuration stays denied.
    if denied == 'write_agent_config':
        raise _Stop('patch_agent_config', 'Protected client settings cannot be imported from a child workspace.')
    if denied == 'write_env':
        raise _Stop('patch_unsafe', 'Environment files (.env*) cannot be imported from a child workspace.')
    if denied == 'write_git':
        raise _Stop('patch_unsafe', 'Git settings (.gitmodules) cannot be imported from a child workspace.')
    if any(_key(part).startswith('.cocolo-merge-') for part in parts):
        raise _Stop('patch_unsafe', 'Reserved .cocolo-merge-* temporary names cannot be imported.')
    executable = (gate_policy._conditional(parts) or gate_policy._is_dependency(parts)
                  or any(value and (value[0].mode == '100755' or value[1].startswith(b'#!'))
                         for value in (old, new)))
    if executable and path not in allowlist:
        raise _Stop('patch_owner_list', 'This file can run code later and is absent from the owner executable allow-list.')


def _literal(data, max_bytes):
    """Git's literal binary patch encoding (zlib plus length-prefixed base85)."""
    compressed = zlib.compress(data)
    output = bytearray(b'literal ' + str(len(data)).encode() + b'\n')
    if len(output) + 1 > max_bytes:
        _large()
    for offset in range(0, len(compressed), 52):
        chunk = compressed[offset:offset + 52]
        size = len(chunk)
        if len(output) + 5 * ((size + 3) // 4) + 3 > max_bytes:
            _large()
        output.append(ord('A') + size - 1 if size <= 26 else ord('a') + size - 27)
        chunk += b'\0' * (-size % 4)
        for start in range(0, len(chunk), 4):
            number = int.from_bytes(chunk[start:start + 4], 'big')
            digits = bytearray(5)
            for i in range(4, -1, -1):
                number, digit = divmod(number, 85)
                digits[i] = _BASE85[digit]
            output.extend(digits)
        output.extend(b'\n')
    return bytes(output) + b'\n'


def _quote(path):
    # Always C-quote UTF-8 bytes, avoiding locale, whitespace and quoting ambiguity.
    return b'"' + b''.join(bytes([c]) if 33 <= c <= 126 and c not in (34, 92)
                           else ('\\%03o' % c).encode() for c in path.encode('utf-8')) + b'"'


def _patch(base, candidate, algorithm, max_patch_bytes, deadline, allowlist):
    output = bytearray()
    zeros = b'0' * (40 if algorithm == 'sha1' else 64)
    for path in sorted(base.keys() | candidate.keys(), key=lambda s: s.encode()):
        _check(deadline)
        old, new = base.get(path), candidate.get(path)
        if old == new:
            continue
        _policy(path, old, new, allowlist)
        old_data, new_data = old[1] if old else b'', new[1] if new else b''
        _scan_secret(path, old_data, new_data, added_path=old is None)
        output.extend(b'diff --git ' + _quote('a/' + path) + b' ' + _quote('b/' + path) + b'\n')
        if old is None:
            output.extend(b'new file mode ' + new[0].mode.encode() + b'\n')
        elif new is None:
            output.extend(b'deleted file mode ' + old[0].mode.encode() + b'\n')
        elif old[0].mode != new[0].mode:
            output.extend(b'old mode ' + old[0].mode.encode() + b'\nnew mode ' + new[0].mode.encode() + b'\n')
        old_oid = _blob_oid(old_data, algorithm).encode() if old else zeros
        new_oid = _blob_oid(new_data, algorithm).encode() if new else zeros
        output.extend(b'index ' + old_oid + b'..' + new_oid)
        if old and new and old[0].mode == new[0].mode:
            output.extend(b' ' + old[0].mode.encode())
        output.extend(b'\n')
        if old_data != new_data or old is None or new is None:
            header = b'GIT binary patch\n'
            output.extend(header)
            output.extend(_literal(new_data, max_patch_bytes - len(output)))
        if len(output) > max_patch_bytes:
            _large()
    return bytes(output)


def extract_patch(workspace, *, project_root, base_commit, stopped=False, verifier_inputs=(), executable=None,
                  max_files=MAX_FILES, max_file_bytes=MAX_FILE_BYTES, max_total_bytes=MAX_TOTAL_BYTES,
                  max_patch_bytes=MAX_PATCH_BYTES, max_envelope_bytes=MAX_ENVELOPE_BYTES, deadline=None):
    """Read a stopped, original S21 workspace into an immutable digest-bound envelope.

    verifier_inputs are host-owned mounted paths, relative to the workspace, never
    child-selected exclusions. No host Git invocation uses child metadata or files.
    Returned bytes are the captured candidate; later consumers must bind these digests.
    """
    if (type(workspace) is not ws.PreparedWorkspace or stopped is not True
            or workspace._issuer != (ws._WORKSPACE_SEAL, os.getpid())):
        return hg.Refusal('patch_workspace_unproven', 'Extraction needs the original workspace and proof its writers stopped.')
    if type(base_commit) is not str or ws._OID.fullmatch(base_commit) is None:
        return hg.Refusal('patch_base_mismatch', 'Extraction needs the pinned full base commit id.')
    limits = ((max_files, MAX_FILES), (max_file_bytes, MAX_FILE_BYTES), (max_total_bytes, MAX_TOTAL_BYTES),
              (max_patch_bytes, MAX_PATCH_BYTES), (max_envelope_bytes, MAX_ENVELOPE_BYTES))
    if any(type(value) is not int or not 0 <= value <= ceiling for value, ceiling in limits):
        return hg.Refusal('patch_too_large', 'Extraction limits must fit the configured count and byte ceilings.')
    end = time.monotonic() + EXTRACTION_SECONDS
    try:
        if deadline is not None:
            end = min(end, deadline)
        _check(end)
        project = Path(project_root)
        expected = project / '.cocolo' / 'staging' / workspace.path.name
        if (not project.is_absolute() or os.path.realpath(project) != str(project)
                or workspace.path != expected or workspace.repo != expected / 'repo'):
            return hg.Refusal('patch_workspace_unproven', 'The workspace does not belong to the trusted project.')
        if type(verifier_inputs) is not tuple or len(verifier_inputs) > MAX_FILES:
            _unsafe()
        excluded = _verifier_keys(verifier_inputs)
        allowlist = OWNER_EXECUTABLE_ALLOWLIST
        # Pin every ancestor, then retain descriptors through the whole extraction.
        with contextlib.ExitStack() as stack:
            def directory(parent, name):
                fd = os.open(name, _DIRECTORY, dir_fd=parent)
                stack.callback(os.close, fd)
                return fd

            project_fd = parent = directory(None, str(project))
            for component in ('.cocolo', 'staging', workspace.path.name):
                parent = directory(parent, component)
            wrapper = os.fstat(parent)
            if (wrapper.st_dev, wrapper.st_ino) != workspace.identity:
                _unsafe()
            if not ws._control_matches(parent, ws.hw.MARKER, workspace.marker):
                _unsafe()
            repo = directory(parent, 'repo')
            repo_before = os.fstat(repo)
            executable = executable or hg.git_executable()
            with _base_repository(project, project_fd, base_commit) as private:
                problem = hg.git_version_problem(executable, deadline=end)
                if problem:
                    return problem
                base = _base(executable, private, base_commit, max_files, max_file_bytes, max_total_bytes, end)
            original = tuple(base[path][0] for path in sorted(base, key=lambda s: s.encode()))
            if original != workspace.manifest:
                raise _Stop('patch_base_mismatch', 'The committed base manifest does not match the original workspace.')
            base = {path: value for path, value in base.items() if not _excluded(_parts(path), excluded)}
            candidate = _scan_tree(repo, excluded, max_files, max_file_bytes, max_total_bytes, end)
            _same(repo_before, os.stat('repo', dir_fd=parent, follow_symlinks=False))
            # Prove names still refer to the pinned path, including ancestors.
            if ((os.lstat(workspace.path).st_dev, os.lstat(workspace.path).st_ino) != workspace.identity
                    or os.path.realpath(workspace.repo) != str(workspace.repo)):
                _unsafe()
            _same(repo_before, os.lstat(workspace.repo))
        patch = _patch(base, candidate, 'sha1' if len(base_commit) == 40 else 'sha256', max_patch_bytes, end, allowlist)
        manifest = tuple(candidate[path][0] for path in sorted(candidate, key=lambda s: s.encode()))
        del base, candidate  # Raw file snapshots need not coexist with serialized copies.
        digest, patch_digest = _manifest_digest(manifest), hashlib.sha256(patch).hexdigest()
        base_digest = _manifest_digest(original)
        envelope = _json({'format': 1, 'child_id': workspace.path.name,
                          'workspace_identity': workspace.identity,
                          'verifier_inputs_digest': _verifier_digest(excluded),
                          'allowlist_digest': hashlib.sha256(_json(sorted(allowlist))).hexdigest(), 'base_commit': base_commit, 'base_manifest_digest': base_digest,
                          'manifest': [dataclasses.asdict(entry) for entry in manifest], 'manifest_digest': digest,
                          'patch': base64.b64encode(patch).decode('ascii'), 'patch_digest': patch_digest})
        if len(envelope) > max_envelope_bytes:
            _large()
        _check(end)
        return PatchEnvelope(base_commit, base_digest, manifest, digest, patch, patch_digest, envelope)
    except _Stop as stopped:
        return stopped.refusal
    except ws._Stop as stopped:
        if stopped.refusal.reason == 'workspace_too_large':
            return hg.Refusal('patch_too_large', 'The committed base exceeds the extraction limits.')
        return hg.Refusal('patch_base_mismatch', 'The committed base could not be read safely.')
    except hg.GitOutputLimitError:
        return hg.Refusal('patch_too_large', 'A Git read exceeds the extraction byte limit.')
    except subprocess.TimeoutExpired:
        return hg.Refusal('patch_deadline', 'Extracting the change took too long; try again.')
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError, subprocess.SubprocessError):
        return hg.Refusal('patch_unsafe', 'The workspace or committed base could not be read safely.')
