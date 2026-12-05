"""S24: run a verified patch envelope's tests in an offline container and keep a sealed receipt.

PLAN-0.4.0-v2 step S24 (W6, GA-9, choices 14 and 18); requirements are in docs/requirements/s24.md.

The flow, in order, and nothing earlier depends on anything later:

1. `verify_envelope` re-derives every digest of S23's `PatchEnvelope` from its canonical bytes.
2. The trusted base (`BaseSnapshot`, read by the caller from the owner's committed tree) must be the
   envelope's base, or the change is refused as `base_changed` and must be extracted again.
3. The candidate is REBUILT from that base and the verified patch (never read from the child) and
   must match the sealed manifest entry by entry.
4. A receipt for the same inputs that is still sealed is reused; otherwise a runner runs the tests.
   `ContainerTestRunner` is the container runner: the S20 start builder with no network, read back.
5. The result is sealed with a per-store HMAC key and stored durably under a lifetime cap.

Choices 14 and 18 are still open or only partly settled, so the fail-closed readings live behind the
single `POLICY` (recorded in every receipt, interim): committed tools only, retest on a changed base.
Nothing here enables containers: `container_launch` keeps its switch off and S28 supplies the caller
that proves the writers stopped, chooses the order of the checks and gives the runner its durable
journal. Standard library only.

Round 2 (Codex review): the candidate is the COMPLETE base with the patch applied (S24-2a), folded
name collisions refuse and the staged tree is re-read (S24-2b; empty folders are not represented), the
image run is the image bound (S24-1a), both output streams are captured completely or there is no
receipt (S24-4a/4b), weakening reaches collection and execution files (S24-5a), the base test count is
part of the identity (S24-6a) and the store serialises its pruning (S24-7a).
"""
from __future__ import annotations

import ast
import base64
import binascii
import configparser
import contextlib
import dataclasses
import errno
import fcntl
import fnmatch
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
import time
import tomllib
import zlib
from pathlib import Path

from . import container_runtime as cr, gate_policy, hardened_git as hg, patch_out as po, workspace as ws

FORMAT = 1
# Lifetime caps. A store keeps at most MAX_RECEIPTS receipts: writing one past the cap removes the oldest,
# so a run past the cap still gets its receipt. What a receipt keeps of the output is bounded.
MAX_RECEIPTS = 256
MAX_RECEIPT_BYTES = 65_536
MAX_OUTPUT_BYTES = 1_048_576  # the stdout window `output_bytes` reports; the digests cover every byte
MAX_CAPTURE_BYTES = 16_777_216  # per stream: more than this is not captured completely, so no receipt
MAX_TAIL_BYTES = 4096
MAX_COMMAND_ARGS = 64
MAX_FLAGS = 50
MAX_HELPER_DEPTH = 16   # S24-5b: import levels followed from the test files
MAX_HELPER_FILES = 4096  # S24-5b: files parsed for imports in one weakness check
MAX_ARGUMENT_BYTES = 4096
MAX_LEFTOVERS_SWEPT = 64  # A3-RECEIPT-LEFTOVERS: crash leftovers removed per save
_LEFTOVER = re.compile(r'\.tmp-[0-9a-f]{16}')
# A3X4-1: a stored receipt whose load was refused (tampered or unsafe) is kept aside as evidence, never overwritten;
# at most this many are kept, beyond that the save is refused.
MAX_UNSOUND_KEPT = 8
_UNSOUND = re.compile(r'[0-9a-f]{64}\.unsound-[0-9a-f]{16}')
# Batch 0.8.87 merge: at most this many receipts kept outside the store (`<store parent>/kept-receipts/<dated>/`) are
# named one by one by `cli.py kept-receipts`; the rest are counted. Nothing is kept or removed by listing them.
MAX_KEPT_LISTED = 256
# A3X5-1: the runner refusal reasons a receipt refusal may name; any other is shown as `other`. No runner text is copied.
RUNNER_REFUSAL_CODES = frozenset({
    'journal_missing', 'dependencies_not_allowed', 'image_mismatch', 'candidate_unrepresentable', 'invalid_spec',
    'stage_mismatch', 'test_run_failed', 'test_output_unavailable', 'test_container_not_gone',
    'create_failed', 'image_missing', 'machine_below_minimum', 'machine_memory', 'machine_missing', 'machine_mounts',
    'machine_not_cocolo', 'machine_not_set', 'machine_setting_unreadable', 'machine_spec', 'machine_start_failed',
    'machine_stopped', 'machine_unreadable', 'name_in_use', 'network_missing', 'network_not_internal',
    'network_not_this_run', 'not_owned', 'output_too_large', 'podman_cleanup_failed', 'podman_failed',
    'podman_missing', 'podman_timeout', 'podman_unavailable', 'record_failed', 'seccomp_unreadable',
    'start_check_failed', 'start_failed',
})
TEST_SECONDS = 600
COUNT_WINDOW = 65_536
_HEX64 = re.compile(r'[0-9a-f]{64}')
_IMAGE = re.compile(r'[^@\s]{1,400}@sha256:[0-9a-f]{64}')
_MODES = ('100644', '100755')
_WORKSPACE_COMMAND = ('/bin/sh', '-c', 'cd /workspace && exec "$@"', 'cocolo-test')


@dataclasses.dataclass(frozen=True)
class Policy:
    """The one configuration point for the interim readings of choices 14 and 18."""
    # Choice 14 (OPEN): the test sees the candidate's committed files and the reviewed image, nothing else.
    dependencies: str = 'committed_tools_only'
    # Choice 18 (CHANGED, residual pick): a new base never reuses an old receipt.
    on_base_change: str = 'retest'
    interim: bool = True


POLICY = Policy()
_SUPPORTED_DEPENDENCIES = ('committed_tools_only',)
_SUPPORTED_BASE_CHANGE = ('retest', 'refuse')


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def _refused(reason, message):
    return hg.Refusal(reason, message)


def _unverified():
    return _refused('envelope_unverified', 'The patch envelope did not verify, so nothing was run.')


# -- 1. the envelope ---------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class VerifiedEnvelope:
    base_commit: str
    base_manifest_digest: str
    manifest: tuple
    manifest_digest: str
    patch: bytes
    patch_digest: str
    envelope_digest: str
    verifier_inputs_digest: str = ''

    @property
    def ok(self):
        return True


_ENVELOPE_KEYS = frozenset(('format', 'child_id', 'workspace_identity', 'verifier_inputs_digest', 'allowlist_digest',
                            'base_commit', 'base_manifest_digest', 'manifest', 'manifest_digest', 'patch',
                            'patch_digest'))


def _hex(value, length=64):
    return type(value) is str and re.fullmatch('[0-9a-f]{%d}' % length, value) is not None


def verify_envelope(envelope):
    """The envelope's own bytes are the only source: every digest is recomputed, the object's fields must agree."""
    if type(envelope) is not po.PatchEnvelope:
        return _unverified()
    try:
        raw = envelope.envelope
        if type(raw) is not bytes or not 0 < len(raw) <= po.MAX_ENVELOPE_BYTES:
            return _unverified()
        document = json.loads(raw)
        if type(document) is not dict or _json(document) != raw or set(document) != _ENVELOPE_KEYS:
            return _unverified()
        commit = document['base_commit']
        if (document['format'] != 1 or type(document['child_id']) is not str
                or not (_hex(commit, 40) or _hex(commit, 64))
                or any(not _hex(document[name]) for name in ('base_manifest_digest', 'manifest_digest',
                                                             'patch_digest', 'verifier_inputs_digest',
                                                             'allowlist_digest'))
                or type(document['workspace_identity']) is not list or len(document['workspace_identity']) != 2
                or any(type(n) is not int for n in document['workspace_identity'])):
            return _unverified()
        manifest, total = [], 0
        rows = document['manifest']
        if type(rows) is not list or len(rows) > po.MAX_FILES:
            return _unverified()
        for row in rows:
            if (type(row) is not dict or set(row) != {'path', 'mode', 'size', 'sha256'}
                    or row['mode'] not in _MODES or type(row['size']) is not int
                    or not 0 <= row['size'] <= po.MAX_FILE_BYTES or not _hex(row['sha256'])):
                return _unverified()
            po._parts(row['path'])
            total += row['size']
            manifest.append(ws.ManifestEntry(row['path'], row['mode'], row['size'], row['sha256']))
        paths = [entry.path.encode() for entry in manifest]
        if paths != sorted(set(paths)) or total > po.MAX_TOTAL_BYTES:
            return _unverified()
        text = document['patch']
        patch = base64.b64decode(text, validate=True) if type(text) is str else None
        if patch is None or base64.b64encode(patch).decode('ascii') != text or len(patch) > po.MAX_PATCH_BYTES:
            return _unverified()
        manifest = tuple(manifest)
        if (po._manifest_digest(manifest) != document['manifest_digest']
                or hashlib.sha256(patch).hexdigest() != document['patch_digest']
                or envelope.patch != patch or envelope.patch_digest != document['patch_digest']
                or envelope.base_commit != commit or envelope.base_manifest_digest != document['base_manifest_digest']
                or envelope.manifest != manifest or envelope.manifest_digest != document['manifest_digest']):
            return _unverified()
        return VerifiedEnvelope(commit, document['base_manifest_digest'], manifest, document['manifest_digest'],
                                patch, document['patch_digest'], hashlib.sha256(raw).hexdigest(),
                                document['verifier_inputs_digest'])
    except (ValueError, TypeError, KeyError, AttributeError, binascii.Error, RecursionError, UnicodeError, po._Stop):
        return _unverified()


# -- 2. the trusted base -----------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class BaseSnapshot:
    """The owner's committed tree at one commit: path -> (mode, bytes), and the digest S23 binds."""
    commit: str
    manifest_digest: str
    files: dict

    @property
    def ok(self):
        return True

    @classmethod
    def from_files(cls, commit, files):
        entries = tuple(ws.ManifestEntry(path, mode, len(data), hashlib.sha256(data).hexdigest())
                        for path, (mode, data) in sorted(files.items(), key=lambda item: item[0].encode()))
        return cls(commit, po._manifest_digest(entries), dict(files))


def load_base_snapshot(project_root, base_commit, *, executable=None):
    """Read the committed base through S23's hardened path (private metadata, read-only owner objects)."""
    if type(base_commit) is not str or ws._OID.fullmatch(base_commit) is None:
        return _refused('base_unreadable', 'A pinned full base commit id is needed.')
    end = time.monotonic() + po.EXTRACTION_SECONDS
    try:
        project = Path(project_root)
        if not project.is_absolute() or os.path.realpath(project) != str(project):
            return _refused('base_unreadable', 'The project path must be a plain absolute path.')
        executable = executable or hg.git_executable()
        problem = hg.git_version_problem(executable, deadline=end)
        if problem:
            return problem
        project_fd = os.open(str(project), po._DIRECTORY)
        try:
            with po._base_repository(project, project_fd, base_commit) as private:
                found = po._base(executable, private, base_commit, po.MAX_FILES, po.MAX_FILE_BYTES,
                                 po.MAX_TOTAL_BYTES, end)
        finally:
            os.close(project_fd)
    except Exception:  # Any Git, path or limit fault: the base is not trusted, so nothing is tested.
        return _refused('base_unreadable', 'The committed base could not be read safely.')
    return BaseSnapshot.from_files(base_commit, {path: (entry.mode, data) for path, (entry, data) in found.items()})


# -- 3. the patch, decoded, and the candidate rebuilt from it ----------------------------------------------

@dataclasses.dataclass(frozen=True)
class Change:
    path: str
    kind: str          # add | delete | modify
    old_mode: str | None
    new_mode: str | None
    old_oid: str
    new_oid: str
    data: bytes | None  # the new bytes; None when only the mode changed


_B85 = {character: index for index, character in enumerate(po._BASE85)}
_QUOTED = rb'"(?:[\x21\x23-\x5b\x5d-\x7e]|\\[0-7]{3})*"'
_DIFF = re.compile(rb'diff --git (' + _QUOTED + rb') (' + _QUOTED + rb')')
_INDEX = re.compile(rb'index ([0-9a-f]{40}|[0-9a-f]{64})\.\.([0-9a-f]{40}|[0-9a-f]{64})(?: (100644|100755))?')


def _unquote(token):
    body, out, index = token[1:-1], bytearray(), 0
    while index < len(body):
        if body[index] == 0x5c:
            out.append(int(body[index + 1:index + 4], 8))
            index += 4
        else:
            out.append(body[index])
            index += 1
    return bytes(out).decode('utf-8')


def _literal_bytes(lines, index):
    header = re.fullmatch(rb'literal ([0-9]{1,9})', lines[index])
    if header is None:
        raise ValueError('literal')
    size, compressed = int(header.group(1)), bytearray()
    if size > po.MAX_FILE_BYTES:  # A3-LITERAL-CAP: refused before any decompression or allocation
        raise ValueError('literal size')
    index += 1
    while lines[index] != b'':
        line = lines[index]
        code = line[0]
        length = code - 64 if 65 <= code <= 90 else code - 70 if 97 <= code <= 122 else 0
        groups = line[1:]
        if length < 1 or len(groups) != 5 * ((length + 3) // 4):
            raise ValueError('literal line')
        chunk = bytearray()
        for start in range(0, len(groups), 5):
            number = 0
            for character in groups[start:start + 5]:
                number = number * 85 + _B85[character]
            chunk.extend(number.to_bytes(4, 'big'))
        compressed.extend(chunk[:length])
        index += 1
    inflater = zlib.decompressobj()
    data = inflater.decompress(bytes(compressed), size + 1)
    if not inflater.eof or inflater.unused_data or len(data) != size or size > po.MAX_FILE_BYTES:
        raise ValueError('literal size')
    return data, index + 1


def decode_patch(patch):
    """Inverse of S23's patch writer: path -> Change. Anything not exactly that format raises ValueError."""
    lines, index, changes = patch.split(b'\n'), 0, {}
    while index < len(lines) and not (lines[index] == b'' and index == len(lines) - 1):
        match = _DIFF.fullmatch(lines[index])
        if match is None:
            raise ValueError('diff header')
        left, right = _unquote(match.group(1)), _unquote(match.group(2))
        if not left.startswith('a/') or not right.startswith('b/') or left[2:] != right[2:]:
            raise ValueError('paths')
        path = right[2:]
        po._parts(path)
        index += 1
        kind, old_mode, new_mode = 'modify', None, None
        line = lines[index]
        if line.startswith(b'new file mode '):
            kind, new_mode = 'add', line[14:].decode('ascii')
            index += 1
        elif line.startswith(b'deleted file mode '):
            kind, old_mode = 'delete', line[18:].decode('ascii')
            index += 1
        elif line.startswith(b'old mode '):
            old_mode = line[9:].decode('ascii')
            if not lines[index + 1].startswith(b'new mode '):
                raise ValueError('mode')
            new_mode = lines[index + 1][9:].decode('ascii')
            index += 2
        found = _INDEX.fullmatch(lines[index])
        if found is None or any(mode not in (None, *_MODES) for mode in (old_mode, new_mode)):
            raise ValueError('index')
        index += 1
        data = None
        if lines[index] == b'GIT binary patch':
            data, index = _literal_bytes(lines, index + 1)
        if path in changes:
            raise ValueError('duplicate')
        changes[path] = Change(path, kind, old_mode, new_mode, found.group(1).decode(), found.group(2).decode(), data)
    return changes


def _algorithm(commit):
    return 'sha1' if len(commit) == 40 else 'sha256'


def _mismatch():
    return _refused('candidate_mismatch', 'The committed base and the patch do not rebuild the sealed candidate.')


def _verifier_prefixes(verified, verifier_inputs):
    """S24-2a: the host's verifier-input paths, normalised as S23 does, or a Refusal when they are not the set
    the envelope was cut with (its `verifier_inputs_digest`)."""
    refusal = _refused('verifier_inputs_mismatch', "The host's verifier inputs are not the ones this envelope was "
                       'extracted with, so the candidate cannot be rebuilt.')
    if type(verifier_inputs) is not tuple or len(verifier_inputs) > po.MAX_FILES:
        return refusal
    try:
        excluded = po._verifier_keys(verifier_inputs)
    except (po._Stop, TypeError, AttributeError):
        return refusal
    if po._verifier_digest(excluded) != verified.verifier_inputs_digest:  # S24-2c: per-component arrays
        return refusal
    return excluded


def representable(paths):
    """S24-2b: True when no two paths (or a file and a folder) fold to the same name under case and Unicode
    compatibility folding, so every filesystem holds the candidate exactly."""
    seen = {}
    for path in paths:
        parts = path.split('/')
        for depth in range(1, len(parts) + 1):
            key = tuple(po._key(part) for part in parts[:depth])
            entry = ('/'.join(parts[:depth]), depth == len(parts))
            if seen.setdefault(key, entry) != entry:
                return False
    return True


def _rebuild(verified, base, excluded=()):
    """(files, changes, patch_base) or a Refusal. S24-2a: the patch is applied to the COMPLETE trusted base (less
    only the verifier-input paths the envelope was cut without), then the result and the sealed manifest are
    compared both ways, so a base file can only leave the candidate through a deletion in the patch."""
    try:
        changes = decode_patch(verified.patch)
        algorithm = _algorithm(verified.base_commit)
        patch_base = {path: value for path, value in base.files.items()
                      if not po._excluded(po._parts(path), excluded)}
        files = dict(patch_base)
        for path, change in changes.items():
            if po._excluded(po._parts(path), excluded):
                return _mismatch()
            old = files.get(path)
            if change.kind == 'add':
                if old is not None or change.data is None or change.new_mode is None:
                    return _mismatch()
            elif (old is None or po._blob_oid(old[1], algorithm) != change.old_oid
                    or (change.old_mode or old[0]) != old[0]):
                return _mismatch()
            if change.kind == 'delete':
                if change.new_oid != '0' * len(change.new_oid):
                    return _mismatch()
                del files[path]
                continue
            data = old[1] if change.data is None else change.data
            if po._blob_oid(data, algorithm) != change.new_oid:
                return _mismatch()
            files[path] = (change.new_mode or old[0], data)
        manifest = {entry.path: entry for entry in verified.manifest}
        if set(files) != set(manifest):
            return _mismatch()
        for path, entry in manifest.items():
            mode, data = files[path]
            if (mode, len(data), hashlib.sha256(data).hexdigest()) != (entry.mode, entry.size, entry.sha256):
                return _mismatch()
        if not representable(files):
            return _refused('candidate_unrepresentable', 'Two candidate paths fold to the same name (case or '
                            'Unicode), so no filesystem can hold the candidate exactly; nothing was run.')
        return {path: files[path] for path in sorted(files, key=lambda s: s.encode())}, changes, patch_base
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, UnicodeError, zlib.error, po._Stop):
        return _mismatch()


def rebuild_candidate(verified, base, verifier_inputs=()):
    """The exact tested tree: path -> (mode, bytes), or a Refusal. Never read from the child's workspace."""
    excluded = _verifier_prefixes(verified, verifier_inputs)
    if isinstance(excluded, hg.Refusal):
        return excluded
    found = _rebuild(verified, base, excluded)
    return found if isinstance(found, hg.Refusal) else found[0]


# -- 4. weakened tests ---------------------------------------------------------------------------------------

_TEST_DIRECTORIES = frozenset(('test', 'tests', '__tests__', 'spec', 'specs', 'testing'))
_TEST_NAME = re.compile(r'(?:test_.*\.py|.*_test\.(?:py|go)|conftest\.py|.*\.(?:test|spec)\.[cm]?[jt]sx?|'
                        r'.*Tests?\.(?:java|kt|cs))')
_SKIPS = re.compile(rb'@unittest\.skip|\bskipTest\(|\bSkipTest\b|@pytest\.mark\.(?:skip|xfail)|'
                    rb'\bpytest\.(?:skip|xfail)\(|\bxfail\b|\bx(?:it|describe)\(|\b(?:it|test|describe)\.skip\(|'
                    rb'\bt\.Skip(?:Now)?\(|@Ignore|@Disabled')
_ASSERTIONS = re.compile(rb'\bassert\w*|\bexpect\(|\bt\.(?:Error|Fatal|Fail)\w*')
_DEFINITIONS = re.compile(rb'^[ \t]*(?:async[ \t]+)?def[ \t]+test\w*|^[ \t]*func[ \t]+Test\w+|'
                          rb'\b(?:it|test)[ \t]*\([ \t]*[\'"`]|@Test\b', re.MULTILINE)
# S24-5a: files that decide what is collected or how the tests run, wherever they sit: every file the gate's
# runs-code-later rule names (conftest.py, pytest.ini, tox.ini, noxfile.py, sitecustomize/usercustomize, .pth,
# jest/vitest/mocha/karma configuration, Makefiles, ...; S23 imports one only when the owner allow-lists it),
# plus these test-runner settings the gate has no reason to name.
_CONTROL_NAMES = frozenset(('nose2.cfg', 'unittest.cfg', 'pytest.toml', '.pytest.toml'))
_SECTIONED = frozenset(('setup.cfg', 'pyproject.toml', 'package.json'))
_TEST_WORDS = ('test', 'pytest', 'tox', 'nox', 'hatch', 'nose', 'ward', 'coverage')
_PACKAGE_KEYS = ('scripts', 'jest', 'mocha', 'ava', 'vitest', 'c8', 'nyc', 'tap')
# Code in a test or helper that reaches past its own tests: collection hooks, runner patching, early exits.
_HOOKS = re.compile(rb'\bload_tests\b|\bpytest_plugins\b|\bcollect_ignore\w*|^[ \t]*def[ \t]+pytest_\w+|'
                    rb'\bsys\.modules\b|\bsys\.exit\(|\bos\._exit\(|\batexit\b|\b__builtins__\b|\bbuiltins\.|'
                    rb'\bsetattr\([ \t]*(?:unittest|pytest|sys|builtins|os)\b|'
                    rb'\b(?:TestCase|TestResult|TextTestRunner|TextTestResult|TestLoader|TestProgram|TestSuite)'
                    rb'\.\w+[ \t]*=(?!=)', re.MULTILINE)


def is_test_path(path):
    parts = path.split('/')
    return any(part.lower() in _TEST_DIRECTORIES for part in parts[:-1]) or _TEST_NAME.fullmatch(parts[-1]) is not None


def _count(pattern, data):
    return len(pattern.findall(data or b''))


@dataclasses.dataclass(frozen=True)
class _Scope:
    """What the trusted test command points at: files it names, folders it runs, unittest discovery patterns."""
    named: frozenset
    folders: tuple
    patterns: tuple  # (start folder, '' for the root, fnmatch pattern)


def _command_path(argument):
    value = argument.split('=', 1)[1] if argument.startswith('--') and '=' in argument else argument
    for prefix in ('/workspace/', './'):
        while value.startswith(prefix):
            value = value[len(prefix):]
    return '' if value in ('.', '/workspace') else value.rstrip('/')


def _command_scope(command, paths):
    named, folders, patterns = set(), set(), []
    for argument in command:
        value = _command_path(argument)
        if value in paths:
            named.add(value)
        elif value and any(path.startswith(value + '/') for path in paths):
            folders.add(value)
    arguments = list(command)
    if 'discover' in arguments and 'unittest' in arguments[:arguments.index('discover')]:
        rest, options, positional = arguments[arguments.index('discover') + 1:], {}, []
        index = 0
        while index < len(rest):
            argument = rest[index]
            long = {'-s': '--start-directory', '-p': '--pattern', '-t': '--top-level-directory'}.get(argument)
            if long and index + 1 < len(rest):
                options[long] = rest[index + 1]
                index += 2
                continue
            if argument.startswith('--') and '=' in argument:
                options[argument.split('=', 1)[0]] = argument.split('=', 1)[1]
            elif not argument.startswith('-'):
                positional.append(argument)
            index += 1
        start = options.get('--start-directory', positional[0] if positional else '.')
        pattern = options.get('--pattern', positional[1] if len(positional) > 1 else 'test*.py')
        patterns.append((_command_path(start), pattern))
    return _Scope(frozenset(named), tuple(sorted(folder for folder in folders if folder)), tuple(patterns))


def _under(path, folder):
    return folder == '' or path.startswith(folder + '/')


def _is_test_file(path, scope):
    """A file the runner collects as tests (by its name or the command's discovery pattern)."""
    name = path.rsplit('/', 1)[-1]
    return (_TEST_NAME.fullmatch(name) is not None
            or any(_under(path, start) and fnmatch.fnmatchcase(name, pattern) for start, pattern in scope.patterns))


def _is_test(path, scope):
    """A path whose change can weaken the tests: a test folder or file, or what the command runs."""
    return (is_test_path(path) or _is_test_file(path, scope)
            or any(_under(path, folder) for folder in scope.folders)
            or any(start and _under(path, start) for start, _ in scope.patterns))


def _test_sections(path, data):
    """The parts of a shared config file that steer tests, as comparable bytes; None when it cannot be read."""
    if data is None:
        return _json({})
    name = path.rsplit('/', 1)[-1]
    try:
        text = data.decode('utf-8')
        if name == 'setup.cfg':
            parser = configparser.ConfigParser(interpolation=None, strict=True)
            parser.read_string(text)
            found = {section: dict(parser[section]) for section in parser.sections()
                     if any(word in section.lower() for word in _TEST_WORDS)}
            options = {key: value for key, value in (dict(parser['options']) if parser.has_section('options')
                                                     else {}).items() if 'test' in key.lower()}
            if options:
                found['options'] = options
        elif name == 'pyproject.toml':
            document = tomllib.loads(text)
            tool = document.get('tool', {})
            found = {key: value for key, value in tool.items() if any(word in key.lower() for word in _TEST_WORDS)}
            points = document.get('project', {}).get('entry-points', {})
            plugins = {key: value for key, value in points.items() if 'pytest' in key.lower()}
            if plugins:
                found['entry-points'] = plugins
        else:  # package.json
            document = json.loads(text) if text.strip() else {}
            if not isinstance(document, dict):
                return None
            found = {key: document[key] for key in _PACKAGE_KEYS if key in document}
        return json.dumps(found, sort_keys=True, default=repr).encode('utf-8')
    except (UnicodeError, ValueError, TypeError, AttributeError, KeyError, RecursionError, configparser.Error):
        return None


def _imports(path, data):
    """The dotted module names a Python file imports (relative ones resolved from its own package). Parsed with
    `ast`, never imported or run; a file that does not parse imports nothing."""
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    package, names = path.split('/')[:-1], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level - 1 > len(package):
                    continue
                prefix = '.'.join(package[:len(package) - (node.level - 1)] + ([node.module] if node.module else []))
            else:
                prefix = node.module or ''
            names.append(prefix)
            names.extend(prefix + '.' + alias.name if prefix else alias.name for alias in node.names)
    return names


def _helpers(sources, trees, paths):
    """(helper paths, complete). S24-5b: the Python modules the test files import, followed RECURSIVELY through
    the helpers' own imports (both the base and the candidate version), each file once, so cycles end. The walk
    is bounded by MAX_HELPER_DEPTH levels and MAX_HELPER_FILES parsed files; hitting a bound returns
    complete=False, which the caller flags (fail closed). Absolute imports match on any folder suffix."""
    index = {}
    for path in paths:
        if path.endswith('.py'):
            parts = path[:-3].split('/')
            if parts[-1] == '__init__':
                parts = parts[:-1]
            for start in range(len(parts)):
                index.setdefault('.'.join(parts[start:]), set()).add(path)
    found, visited, parsed, frontier, depth = set(), {path for path, _ in sources}, 0, list(sources), 0
    while frontier:
        if depth >= MAX_HELPER_DEPTH:
            return found, False
        reached = set()
        for path, data in frontier:
            parsed += 1
            if parsed > MAX_HELPER_FILES:
                return found, False
            for name in _imports(path, data):
                pieces = [piece for piece in name.split('.') if piece]
                for size in range(1, len(pieces) + 1):
                    reached |= index.get('.'.join(pieces[:size]), set())
        new = sorted(reached - visited, key=lambda s: s.encode())
        visited.update(new)
        found.update(new)
        frontier = [(path, tree[path][1]) for path in new for tree in trees if path in tree]
        depth += 1
    return found, True


def _controls(path, kind, old, new, scope, relevant):
    """True when this change can change what is collected or how the tests run (S24-5a)."""
    name = path.rsplit('/', 1)[-1]
    if po._key(name) in _CONTROL_NAMES or gate_policy._conditional(po._parts(path)):
        return True
    if name == '__init__.py' and relevant:
        return True
    if path in scope.named and not _is_test_file(path, scope):
        return True  # the runner itself, or a file the command hands it
    if name in _SECTIONED:
        sections = _test_sections(path, new)
        return sections is None or sections != _test_sections(path, old)
    if relevant and new is not None and _count(_HOOKS, new) > _count(_HOOKS, old):
        return True
    stem = name[:-3] if name.endswith('.py') else None
    return kind == 'add' and stem is not None and (stem in sys.stdlib_module_names)  # shadows the standard library


def weakness_flags(changes, base, *, tests_run, base_test_count, candidate=None, command=()):
    """[{code, path}] with fixed codes; nothing in a flag echoes file content.

    `base` is the patch base (path -> (mode, bytes), or a BaseSnapshot); `candidate` the rebuilt tree; `command`
    the trusted test command, whose named files, folders and discovery pattern are test paths too."""
    base_files = base.files if isinstance(base, BaseSnapshot) else dict(base)
    candidate = {} if candidate is None else candidate
    paths = set(base_files) | set(candidate)
    scope = _command_scope(command, paths)
    sources = [(path, value[1]) for tree in (base_files, candidate) for path, value in tree.items()
               if path.endswith('.py') and _is_test(path, scope)]
    helpers, complete = _helpers(sources, (base_files, candidate), paths)
    found = []

    def flag(code, path):
        if {'code': code, 'path': path} not in found:
            found.append({'code': code, 'path': path})

    for path in sorted(changes, key=lambda s: s.encode()):
        change = changes[path]
        old = base_files[path][1] if path in base_files else None
        new = candidate[path][1] if path in candidate else None
        relevant = _is_test(path, scope)
        control = _controls(path, change.kind, old, new, scope, relevant or path in helpers)
        if control:
            flag('test_control_changed', path)
        if change.kind == 'delete':
            if relevant or path in helpers:
                flag('test_file_deleted', path)
            continue
        if change.kind == 'add':
            plain = _is_test_file(path, scope) and _count(_DEFINITIONS, new) > 0
            if relevant and not plain and not control:
                flag('test_support_added', path)  # an unknown file under a test path is flagged, not ignored
            continue
        if relevant:
            flag('test_file_changed', path)
        if relevant or path in helpers:
            if _count(_SKIPS, new) > _count(_SKIPS, old):
                flag('test_skipped', path)
            if _count(_ASSERTIONS, new) < _count(_ASSERTIONS, old):
                flag('assertions_removed', path)
            if _count(_DEFINITIONS, new) < _count(_DEFINITIONS, old):
                flag('test_count_lower', path)
    if not complete:
        found.append({'code': 'helper_scan_incomplete', 'path': ''})
    if tests_run == 0:
        found.append({'code': 'no_tests_run', 'path': ''})
    if tests_run is None:
        found.append({'code': 'test_count_unknown', 'path': ''})
    elif base_test_count is not None and tests_run < base_test_count:
        found.append({'code': 'total_test_count_lower', 'path': ''})
    return found


def _count_in(output):
    tail = output[-COUNT_WINDOW:].decode('utf-8', 'replace')
    ran = re.findall(r'^Ran (\d+) tests? in ', tail, re.MULTILINE)
    if ran:
        return int(ran[-1])
    summary = re.findall(r'^=+ (.*?) in [0-9.]+s', tail, re.MULTILINE)
    if summary:
        counts = re.findall(r'(\d+) (passed|failed|errors?|xfailed|xpassed)', summary[-1])
        return sum(int(number) for number, _ in counts) if counts else None
    return None


def count_tests(output, stderr=b''):
    """The number of tests a unittest (summary on stderr) or pytest (stdout) run reports at the end of its
    output, else None. Two streams that report different counts are unknown (S24-4b)."""
    counts = {count for count in (_count_in(output), _count_in(stderr)) if count is not None}
    return counts.pop() if len(counts) == 1 else None


# -- 5. the runner -------------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class RunRequest:
    """What a runner is asked to run: the rebuilt candidate files, the command and the one image (S24-1a).
    No network, no mounts."""
    command: tuple
    files: dict
    key: str
    image: str
    seconds: int = TEST_SECONDS
    dependencies: tuple = ()


@dataclasses.dataclass(frozen=True)
class RunOutcome:
    exit_code: int
    output: bytes   # the container's complete stdout
    inspect: dict   # the container's own description, read after it started
    stderr: bytes   # the container's complete stderr (S24-4b)
    image: str      # the image the container reports it runs (S24-1a)

    @property
    def ok(self):
        return True


def offline_readback_problems(info):
    """Problems with what podman reports of the test container (no observed value is echoed)."""
    if not isinstance(info, dict):
        return ['the container could not be read back']
    host, network = info.get('HostConfig'), info.get('NetworkSettings')
    problems = []
    if not isinstance(host, dict) or not isinstance(network, dict):
        return ['the container could not be read back']
    if host.get('NetworkMode') != 'none':
        problems.append('the network mode is not none')
    networks = network.get('Networks')
    if not isinstance(networks, dict) or sorted(networks) not in ([], ['none']):
        problems.append('the container is attached to a network')
    if host.get('Init') is not True:
        problems.append('the container init is not enabled')
    if host.get('ReadonlyRootfs') is not True:
        problems.append('the container root is not read-only')
    return problems


def staged_tree_problems(stage, files):
    """S24-2b: differences between the staged folder and the candidate, read back from disk (no observed name or
    content is echoed). Only regular files and folders may be there, exactly the candidate's files with their
    modes, sizes and digests, and no empty folder (empty folders are not represented)."""
    problems, seen = [], {}
    try:
        for directory, folders, names in os.walk(stage):
            relative = os.path.relpath(directory, stage)
            prefix = '' if relative == '.' else relative.replace(os.sep, '/') + '/'
            if relative != '.' and not folders and not names:
                problems.append('the staged tree has an empty folder')
            for folder in folders:
                if not stat.S_ISDIR(os.lstat(os.path.join(directory, folder)).st_mode):
                    problems.append('the staged tree has a link')
            for name in names:
                full = os.path.join(directory, name)
                info = os.lstat(full)
                permissions = stat.S_IMODE(info.st_mode)
                if not stat.S_ISREG(info.st_mode) or permissions not in (0o644, 0o755):
                    problems.append('the staged tree has an entry that is not a plain file')
                    continue
                descriptor = os.open(full, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(descriptor, 'rb') as stream:
                    data = stream.read(po.MAX_FILE_BYTES + 1)
                seen[prefix + name] = ('100755' if permissions == 0o755 else '100644', len(data),
                                       hashlib.sha256(data).hexdigest())
    except OSError:
        return ['the staged tree could not be read back']
    wanted = {path: (mode, len(data), hashlib.sha256(data).hexdigest()) for path, (mode, data) in files.items()}
    if seen != wanted:
        problems.append('the staged tree differs from the candidate')
    return problems


class ContainerTestRunner:
    """Run the command in a fresh container built by the S20 start builder: pinned reviewed image, bundled seccomp,
    init, environment read-back, `--network=none`, the candidate mounted read-only at /workspace.

    `runtime` offers the supported lifecycle interface of `ContainerRuntime` (S24-1b): `launch`,
    `inspect_container`, `wait_container`, `container_logs`, `identity`, `stop` and `workspace_base`. `config` is a
    `container_launch.ContainerLaunchConfig`. `journal` is the caller's DURABLE record of the container identity,
    called before the container is created (S28 supplies it); there is no default: without one nothing runs.
    Nothing registers this with the container switch."""

    def __init__(self, runtime, config, *, journal=None, seconds=TEST_SECONDS):
        if journal is not None and not callable(journal):
            raise TypeError('journal must be a callable that durably records the container identity')
        self.runtime, self.config, self.journal, self.seconds = runtime, config, journal, seconds

    def run(self, request):
        if self.journal is None:
            return cr.Refusal('journal_missing', 'No durable journal was given, so no test container is started.')
        if request.dependencies:
            return cr.Refusal('dependencies_not_allowed', 'The test container takes no dependency mounts or network.')
        if request.image != self.config.image:
            return cr.Refusal('image_mismatch', 'The requested test image is not the configured one; nothing ran.')
        if not representable(request.files):
            return cr.Refusal('candidate_unrepresentable', 'Two candidate paths fold to the same name; nothing ran.')
        base = self.runtime.workspace_base
        if not isinstance(base, str):
            return cr.Refusal('invalid_spec', 'No workspace base is configured for the test container.')
        stage = tempfile.mkdtemp(prefix='cocolo-test-', dir=base)
        try:
            try:
                self._write(stage, request.files)
                problems = staged_tree_problems(stage, request.files)
            except OSError:
                problems = ['the candidate could not be staged']
            if problems:
                return cr.Refusal('stage_mismatch', 'The staged candidate did not read back exactly (' + '; '.join(
                    problems) + '), so no container was started.')
            spec = cr.ContainerSpec(
                run_id='test:' + request.key, image=request.image,
                command=(*_WORKSPACE_COMMAND, *request.command), workspace=os.path.realpath(stage),
                seccomp_profile=self.config.seccomp_profile, workspace_writable=False, network=None,
                limits=self.config.limits, seccomp_sha256=self.config.seccomp_sha256,
                timeout_seconds=max(1, math.ceil(request.seconds)))
            launched = self.runtime.launch(spec, self.journal)
            if isinstance(launched, cr.Refusal):
                return launched
            return self._finish(spec, launched, request)
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    @staticmethod
    def _write(stage, files):
        for path, (mode, data) in files.items():
            target = Path(stage, *path.split('/'))
            target.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(data)
            os.chmod(target, 0o755 if mode == '100755' else 0o644)
        for directory, names, _ in os.walk(stage):
            os.chmod(directory, 0o755)

    def _observe(self, name, request, labels):
        """The run's outcome, or a Refusal: the container must carry this run's labels (S24-1c), report the
        requested image, an exit status and both complete raw output streams; anything less is not a result."""
        info = self.runtime.inspect_container(name, labels=labels)
        if not isinstance(info, dict):
            return cr.Refusal('test_run_failed', 'podman could not read the test container back.')
        image = info.get('ImageName')
        if image != request.image:
            return cr.Refusal('image_mismatch', 'The test container does not report the requested image.')
        code = self.runtime.wait_container(name, timeout=request.seconds + 30, labels=labels)
        if type(code) is not int:
            return cr.Refusal('test_run_failed', 'podman could not report the test exit status.')
        streams = self.runtime.container_logs(name, timeout=60, limit=MAX_CAPTURE_BYTES, labels=labels)
        if (not isinstance(streams, tuple) or len(streams) != 2
                or any(type(stream) is not bytes for stream in streams)):
            return cr.Refusal('test_output_unavailable', 'The test output could not be captured completely, '
                              'so the run gives no result.')
        return RunOutcome(code, streams[0], info, streams[1], image)

    def _finish(self, spec, launched, request):
        name, labels = launched.identity.name, self.runtime.identity(spec.run_id).labels
        try:
            outcome = self._observe(name, request, labels)
        except Exception:  # Any runtime fault: the run is not a result.
            outcome = cr.Refusal('test_run_failed', 'podman could not run or read the test container.')
        stopped = self.runtime.stop(name, grace_seconds=0, cgroup_path=launched.cgroup_path or None,
                                    labels=labels)
        if not stopped.gone:
            return cr.Refusal('test_container_not_gone', 'The test container was not proven gone; hold it.')
        return outcome


# -- 6. the receipt and its store ---------------------------------------------------------------------------

_EMPTY_SHA256 = hashlib.sha256(b'').hexdigest()


def result_digest(exit_code, output_sha256, output_bytes, tests_run, *, output_size=None,
                  stderr_sha256=_EMPTY_SHA256, stderr_size=0):
    """S24-4a: the digest of the complete result: exit code, the full SHA-256 and size of stdout and of stderr,
    the stdout window size and the test count. The defaults describe an stdout no longer than its window and an
    empty stderr (the four-argument form of round 1)."""
    return hashlib.sha256(_json({'exit_code': exit_code, 'output_sha256': output_sha256,
                                 'output_bytes': output_bytes,
                                 'output_size': output_bytes if output_size is None else output_size,
                                 'stderr_sha256': stderr_sha256, 'stderr_size': stderr_size,
                                 'tests_run': tests_run})).hexdigest()


def binding_key(verified, command, image, base_test_count=None):
    """The identity of one test run: every input the receipt binds (the key names the stored file). S24-6a: the
    base test count the weakening flags are judged against is one of them."""
    return hashlib.sha256(_json({'format': FORMAT, 'base_commit': verified.base_commit,
                                 'base_manifest_digest': verified.base_manifest_digest,
                                 'manifest_digest': verified.manifest_digest, 'patch_digest': verified.patch_digest,
                                 'envelope_digest': verified.envelope_digest, 'command': list(command),
                                 'image': image, 'policy': dataclasses.asdict(POLICY),
                                 'base_test_count': base_test_count})).hexdigest()


# A3-RECEIPT-PRIVACY: receipts written since the audit carry `redaction` (1): their `output_tail` is the bounded,
# fixed-shape summary excerpt and their `command` has credential-shaped text and the home folder redacted. Receipts
# without it (0.8.85 and earlier) still read; the store rewrites them redacted (shrinking-vocabulary rule).
REDACTION = 1
_OPTIONAL_BODY_KEYS = frozenset(('redaction',))
_BODY_KEYS = frozenset(('format', 'kind', 'key', 'base_commit', 'base_manifest_digest', 'manifest_digest',
                        'patch_digest', 'envelope_digest', 'command', 'image', 'network', 'init', 'read_only_root',
                        'policy', 'exit_code', 'output_sha256', 'output_bytes', 'output_size', 'output_truncated',
                        'output_tail', 'stderr_sha256', 'stderr_size', 'tests_run', 'base_test_count', 'flags',
                        'weakened', 'result_digest', 'finished_at'))


@dataclasses.dataclass(frozen=True)
class Receipt:
    body: dict
    seal: str
    reused: bool = False
    # A3X4-1: the refusal reason of a stored receipt this one replaced (kept aside as evidence); not sealed.
    replaced_unsound: str | None = None

    @property
    def ok(self):
        return True

    @property
    def passed(self):
        """S24-4b: exit 0 AND at least one counted test; an unknown count is never a pass."""
        tests_run = self.body['tests_run']
        return self.body['exit_code'] == 0 and type(tests_run) is int and tests_run > 0

    @property
    def weakened(self):
        return self.body['weakened']

    def to_bytes(self):
        return _json({**self.body, 'seal': self.seal})


def _tampered():
    return _refused('receipt_tampered', 'The stored receipt is not the one that was sealed.')


class KeptReceiptsFull(ValueError):
    """A3X4-1/A3X4-2: the store already keeps MAX_UNSOUND_KEPT unsound receipts, so a further one is not set aside."""


# A3X4-2: the owner's command that lists the kept receipts and moves them out of the store (cli.py).
KEPT_RECEIPTS_COMMAND = 'kept-receipts'
# b0886r1: the owner-only folder beside the store that receipts are moved into, whole, in dated subfolders.
KEPT_FOLDER = 'kept-receipts'


def _sync_directory(folder):
    """fsync one directory (its entries: a new or removed name in it survives a crash)."""
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class KeptAsideError(OSError):
    """An unusable older receipt could not be moved aside; it stays in the store and the move is retried."""


class ReceiptStore:
    """Sealed receipts in an owner-only folder (0700, owned, no symlinks) beside the HMAC key that seals them.

    Constructing one does nothing; each operation checks the folder again. Writes are atomic (temporary file,
    fsync, rename, fsync of the folder). At most MAX_RECEIPTS well-named files are kept: the oldest goes first.
    S24-7a: pruning and writing hold an exclusive lock on the private `receipt.lock`, so concurrent saves (threads
    or processes) never keep more than the cap."""

    def __init__(self, root):
        self.root = Path(root)

    def _directory(self, create):
        root = self.root
        if not root.is_absolute() or any(c in str(root) for c in '\n\0') or os.path.realpath(root) != str(root):
            raise ValueError('the receipt folder must be a plain absolute path without symlinks')
        if create:
            try:
                os.mkdir(root, 0o700)
            except FileExistsError:
                pass
        try:
            info = os.lstat(root)
        except FileNotFoundError:
            return False
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('the receipt folder must be owned by this user, mode 0700, and not a link')
        return True

    def _secret(self, create):
        if not self._directory(create):
            return None
        path = self.root / 'receipt.key'
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            if not create:
                return None
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(secrets.token_bytes(32))
                stream.flush()
                os.fsync(stream.fileno())
            info = os.lstat(path)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size != 32):
            raise ValueError('the receipt key must be a private regular file of 32 bytes')
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, 'rb') as stream:
            key = stream.read(33)
        if len(key) != 32:
            raise ValueError('the receipt key must be a private regular file of 32 bytes')
        return key

    @staticmethod
    def _mac(secret, body):
        return hmac.new(secret, _json(body), hashlib.sha256).hexdigest()

    def sign(self, body):
        secret = self._secret(True)
        return Receipt(dict(body), self._mac(secret, body))

    def parse(self, raw):
        """A sealed receipt from stored bytes, or `receipt_tampered`."""
        try:
            secret = self._secret(False)
            if secret is None or type(raw) is not bytes or not 0 < len(raw) <= MAX_RECEIPT_BYTES:
                return _tampered()
            document = json.loads(raw)
            if type(document) is not dict or _json(document) != raw:
                return _tampered()
            seal = document.pop('seal', None)
            if (type(seal) is not str or not _BODY_KEYS <= set(document) <= _BODY_KEYS | _OPTIONAL_BODY_KEYS
                    or document.get('redaction', REDACTION) != REDACTION or document['format'] != FORMAT
                    or not hmac.compare_digest(seal, self._mac(secret, document))):
                return _tampered()
            return Receipt(document, seal)
        except (ValueError, TypeError, RecursionError, UnicodeError):
            return _tampered()

    def verify(self, receipt, verified, command, image, *, base_test_count=None):
        """The receipt must be sealed here and bind exactly this envelope, command, image, baseline and policy."""
        sealed = self.parse(receipt.to_bytes()) if isinstance(receipt, Receipt) else _tampered()
        if not sealed.ok:
            return sealed
        body = sealed.body
        wanted = {'base_commit': verified.base_commit, 'base_manifest_digest': verified.base_manifest_digest,
                  'manifest_digest': verified.manifest_digest, 'patch_digest': verified.patch_digest,
                  'envelope_digest': verified.envelope_digest, 'image': image,
                  'policy': dataclasses.asdict(POLICY), 'network': 'none', 'base_test_count': base_test_count,
                  'key': binding_key(verified, command, image, base_test_count)}
        if body.get('redaction') != REDACTION:  # A3-RECEIPT-PRIVACY: never used or exported unredacted
            return _refused('receipt_not_redacted', 'The receipt was written before redaction; load it from the '
                            'store again, which rewrites it redacted.')
        # The key binds the exact command; the stored copy is the redacted one.
        if _command(command) is None or body.get('command') != redact_command(command):
            return _refused('receipt_mismatch', 'The receipt is for another candidate, base, command or image.')
        if any(body.get(name) != value for name, value in wanted.items()):
            return _refused('receipt_mismatch', 'The receipt is for another candidate, base, command or image.')
        return dataclasses.replace(sealed, reused=receipt.reused)

    def _entries(self):
        names = []
        with os.scandir(self.root) as entries:
            for entry in entries:
                if (_HEX64.fullmatch(entry.name[:-5]) and entry.name.endswith('.json')
                        and entry.is_file(follow_symlinks=False)):
                    names.append((entry.stat(follow_symlinks=False).st_mtime_ns, entry.name))
        return sorted(names)

    def _sweep_leftovers(self):
        """A3-RECEIPT-LEFTOVERS: under the store lock no write is in flight, so every `.tmp-<16 hex>` regular file is a
        crash leftover (it may hold a whole receipt). At most MAX_LEFTOVERS_SWEPT go per save; more left over than
        that refuses the save (capacity), and the next save continues the cleanup."""
        removed, remaining = 0, 0
        with os.scandir(self.root) as entries:
            for entry in entries:
                if _LEFTOVER.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                    if removed < MAX_LEFTOVERS_SWEPT:
                        (self.root / entry.name).unlink(missing_ok=True)
                        removed += 1
                    else:
                        remaining += 1
        if remaining:
            raise ValueError('the receipt store holds more crash leftovers than one save removes')
        return removed

    def _redact_legacy_locked(self):
        """A3-RECEIPT-PRIVACY upgrade: once per store, every receipt written before the audit is rewritten redacted
        (bounded by MAX_RECEIPTS; a receipt that fails its seal or can never be loaded is moved whole to the owner's
        kept folder, never deleted; the marker is written only once every move is confirmed)."""
        marker = self.root / 'receipt.redacted'
        if marker.exists():
            return
        complete = True
        for _, name in self._entries()[-MAX_RECEIPTS:]:
            try:
                self._migrate_locked(name)
            except KeptAsideError:
                complete = False  # still in the store, unusable: moved on a later save, never deleted
        if complete:
            descriptor = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            os.close(descriptor)

    def _migrate_locked(self, name):
        path = self.root / name
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            unusable = (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > MAX_RECEIPT_BYTES)
            raw = None if unusable else stream.read(MAX_RECEIPT_BYTES + 1)
        if unusable:
            # V2 (b0886r1): a receipt that can never be loaded (not a private regular file, or oversized) may hold raw
            # output from before redaction: it is moved whole out of the store into the owner's kept folder (never
            # deleted, never left in the store). A failed move raises KeptAsideError: no marker, retried next save.
            self._keep_aside(path, info)
            return None
        found = self.parse(raw)
        if not found.ok:
            self._keep_aside(path, info)  # b0886r1 (lose nothing): fails its seal, moved whole, never deleted
            return None
        if found.body.get('redaction') == REDACTION:
            return found
        migrated = self.sign(redacted_body(found.body))
        self._write_locked(name, migrated.to_bytes(), info.st_mtime_ns)
        return migrated

    def _kept_folder(self):
        """The dated, owner-only folder for receipts moved aside: kept-receipts/YYYYMMDD/ beside the store (0700)."""
        return private_kept_folder(self.root.parent, time.strftime('%Y%m%d', time.gmtime()))

    def moved_aside(self):
        """Batch 0.8.87 merge: ([(path, plain reason)], how many more) of the files kept whole outside the store in
        `<store parent>/kept-receipts/<dated>/` (the b0886r1 upgrade's moves, and the owner command's when the
        owner state holds the store). Reads names only, never follows a link, changes nothing; at most
        MAX_KEPT_LISTED are named, the rest are counted. A kept-receipts folder that is a link, or not a private
        folder of this user, raises ValueError (nothing in it is trusted)."""
        folder = self.root.parent / KEPT_FOLDER
        try:
            info = os.lstat(folder)
        except FileNotFoundError:
            return [], 0
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError(f'{folder} is not a private folder of this user (mode 0700, not a link)')
        found, more = [], 0
        why = 'moved out of the store, whole and unchanged (it could not be rewritten, verified or trusted there)'
        with os.scandir(folder) as dated_entries:
            dated = sorted(entry.name for entry in dated_entries if entry.is_dir(follow_symlinks=False))
        for name in dated:
            with os.scandir(folder / name) as entries:
                for item in sorted(entry.name for entry in entries):
                    if len(found) >= MAX_KEPT_LISTED:
                        more += 1
                    else:
                        found.append((folder / name / item, why))
        return found, more

    def _keep_aside(self, path, info):
        """Move one unusable older receipt whole into the kept folder (0600, never overwriting a name), one log line."""
        try:
            if info.st_uid != os.geteuid() or not stat.S_ISREG(info.st_mode):
                raise KeptAsideError('the receipt is not a regular file owned by this user')
            dated = self._kept_folder()
            for number in range(MAX_RECEIPTS + 1):
                target = dated / (path.name if number == 0 else '%s.%d' % (path.name, number))
                try:
                    os.link(path, target, follow_symlinks=False)  # never replaces an existing name
                    break
                except FileExistsError:
                    if os.path.samefile(path, target):
                        break  # an earlier attempt linked it already (its sync failed): no second copy
                    continue
            else:
                raise KeptAsideError('no free name in the kept-receipts folder')
            # B0886R2-N1: every directory entry on the kept path is durable before the source goes: the dated folder's
            # new link, the dated folder in kept-receipts, kept-receipts beside the store. Then the removal itself.
            for folder in (dated, dated.parent, self.root.parent):
                _sync_directory(folder)
            os.unlink(path)  # the kept copy is durable: only now does it leave the store
            _sync_directory(self.root)
            # Only now 0600: the link shares the store file's inode, so an earlier chmod would have changed the store's
            # copy too (inside the 0700 kept folder it is private either way).
            descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fchmod(descriptor, 0o600)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except KeptAsideError:
            raise
        except OSError as error:
            raise KeptAsideError('the older receipt could not be moved aside') from error
        from .host_paths import redact_home
        print(redact_home('CoCoLo moved an older test receipt it could not rewrite or verify (it may hold raw test output) out of '
                          'the receipt store, unchanged, to ' + str(target)), file=sys.stderr)

    def count(self):
        return len(self._entries()) if self._directory(False) else 0

    @contextlib.contextmanager
    def _locked(self):
        """S24-7a: the store's exclusive lock (a private regular file, never a link), held while pruning and writing."""
        path = self.root / 'receipt.lock'
        try:
            descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0), 0o600)
        except OSError as error:
            raise ValueError('the receipt store lock is a link or cannot be opened safely') from error
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
                raise ValueError('the receipt store lock must be a private regular file')
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)  # closing releases the lock

    def save(self, receipt, *, set_aside=False):
        """Store a sealed receipt. `set_aside`: the stored one under this key did not load soundly; it is renamed
        to `<key>.unsound-<16 hex>` first (A3X4-1), so it is kept as evidence rather than overwritten."""
        body = receipt.body
        raw = receipt.to_bytes()
        if type(body.get('key')) is not str or not _HEX64.fullmatch(body['key']) or len(raw) > MAX_RECEIPT_BYTES:
            raise ValueError('the receipt is not storable')
        self._directory(True)
        with self._locked():
            if set_aside:
                self._set_aside_locked(body['key'] + '.json')
            self._save_locked(body['key'] + '.json', raw)

    def _set_aside_locked(self, name):
        if not os.path.lexists(self.root / name):
            return
        with os.scandir(self.root) as entries:
            kept = sum(1 for entry in entries if _UNSOUND.fullmatch(entry.name))
        if kept >= MAX_UNSOUND_KEPT:
            raise KeptReceiptsFull('the receipt store already keeps as many unsound receipts as it may')
        os.rename(self.root / name, self.root / (name[:-len('.json')] + '.unsound-' + secrets.token_hex(8)))

    def _kept_names(self):
        with os.scandir(self.root) as entries:
            return sorted(entry.name for entry in entries if _UNSOUND.fullmatch(entry.name))

    def _why_kept(self, name):
        """A3X4-2: (kind, plain reason) a kept receipt did not load soundly, checked again now without following
        links: 'unsafe' (a link, or not a private regular file), 'tampered' (not what was sealed here)."""
        path = self.root / name
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return 'gone', 'it is no longer in the store'
        if stat.S_ISLNK(info.st_mode):
            return 'unsafe', 'it is a link, which a stored receipt may never be'
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size > MAX_RECEIPT_BYTES):
            return 'unsafe', 'it is not a private regular file of this user (mode 0600, at most 64 KiB)'
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            return 'unsafe', 'it cannot be opened safely'
        with os.fdopen(descriptor, 'rb') as stream:
            raw = stream.read(MAX_RECEIPT_BYTES + 1)
        found = self.parse(raw)
        if not found.ok:
            return 'tampered', 'its contents are not the receipt that was sealed here'
        if found.body.get('key') != name[:64]:
            return 'tampered', 'it is a sealed receipt stored under another receipt\'s name'
        return 'sound now', 'it checks as sound now, but it did not load soundly when it was set aside'

    def kept_aside(self):
        """A3X4-2: [(file name, kind, plain reason)] of every receipt kept aside as unsound (A3X4-1), by name. Reads
        only; nothing is changed."""
        if not self._directory(False):
            return []
        return [(name, *self._why_kept(name)) for name in self._kept_names()]

    def move_kept_aside(self, destination):
        """A3X4-2: move every kept unsound receipt into `destination` (an absolute folder outside the store, created
        0700 when missing). Nothing is deleted and nothing is overwritten: each file is hard-linked under its name
        (which fails on any existing name, even one created during the move), the folder is synced, and only then
        does the store's name go; a name the destination already has stays in the store. A destination on another
        disk (EXDEV) refuses with a plain ValueError before anything moves. Returns (moved names, names left)."""
        destination = Path(destination)
        if not destination.is_absolute():
            raise ValueError('the folder to move them to must be an absolute path')
        if not self._directory(False):
            return [], []
        inside = os.path.realpath(destination)
        store = os.path.realpath(self.root)
        if os.path.commonpath([store, inside]) == store:
            raise ValueError('the folder to move them to must be outside the receipt store')
        os.makedirs(destination, mode=0o700, exist_ok=True)
        if not destination.is_dir() or os.path.realpath(destination) != inside:
            raise ValueError('the folder to move them to is not a plain folder')
        moved, left = [], []
        with self._locked():
            try:
                for name in self._kept_names():
                    source, target = self.root / name, Path(inside) / name
                    try:
                        # Part B review: a no-replace move. link() fails when the name exists, even one created a
                        # moment ago (rename would replace it); the source goes only once the new name is durable.
                        os.link(source, target, follow_symlinks=False)
                    except FileExistsError:
                        left.append(name)
                        continue
                    except OSError as error:
                        if error.errno == errno.EXDEV:
                            raise ValueError('the folder to move them to is on another disk than the receipt store; '
                                             'choose a folder on the same disk with --to') from error
                        raise
                    _sync_directory(inside)
                    os.unlink(source)
                    moved.append(name)
            finally:
                _sync_directory(self.root)
        return moved, left

    def _save_locked(self, name, raw):
        self._sweep_leftovers()
        self._redact_legacy_locked()
        others = [item for item in self._entries() if item[1] != name]
        newest = others[-1][0] if others else 0
        for _, old in others[:max(0, len(others) - (MAX_RECEIPTS - 1))]:
            (self.root / old).unlink(missing_ok=True)
        self._write_locked(name, raw, max(time.time_ns(), newest + 1))

    def _write_locked(self, name, raw, stamp):
        temporary = self.root / ('.tmp-' + secrets.token_hex(8))
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.utime(temporary, ns=(stamp, stamp))
            os.replace(temporary, self.root / name)
        except BaseException:
            if temporary.exists():
                temporary.unlink()
            raise
        directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def load(self, key):
        """The sealed receipt stored under `key`; None when there is none; a Refusal when it is not sound."""
        if type(key) is not str or not _HEX64.fullmatch(key):
            return _tampered()
        if not self._directory(False):
            return None
        path = self.root / (key + '.json')
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError:
            return _refused('receipt_unsafe', 'The stored receipt is a link or cannot be opened safely.')
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > MAX_RECEIPT_BYTES):
                return _refused('receipt_unsafe', 'The stored receipt is not a private regular file.')
            raw = stream.read(MAX_RECEIPT_BYTES + 1)
        found = self.parse(raw)
        if found.ok and found.body['key'] != key:
            return _tampered()
        if found.ok and found.body.get('redaction') != REDACTION:
            # A3-RECEIPT-PRIVACY: a pre-audit receipt is rewritten redacted before anything uses or exports it.
            with self._locked():
                migrated = self._migrate_locked(key + '.json')
            return migrated if migrated is not None else _tampered()
        return found


def receipt_current(receipt, base):
    """The receipt, when it was made for this very base; else `base_changed`."""
    if (not isinstance(receipt, Receipt) or receipt.body.get('base_commit') != base.commit
            or receipt.body.get('base_manifest_digest') != base.manifest_digest):
        return _base_changed()
    return receipt


def _base_changed():
    if POLICY.on_base_change == 'retest':
        return _refused('base_changed', "The owner's base changed since this change was extracted; extract it again "
                        'against the new base and its tests will run again.')
    return _refused('base_changed', "The owner's base changed since this change was extracted, so it is refused.")


def _command(command):
    if (not isinstance(command, (tuple, list)) or not 1 <= len(command) <= MAX_COMMAND_ARGS
            or any(type(part) is not str or not part or '\0' in part or len(part.encode()) > MAX_ARGUMENT_BYTES
                   for part in command)):
        return None
    return tuple(command)


# A3-RECEIPT-PRIVACY: the only output lines a receipt keeps are the runners' fixed-shape summary lines (digits and
# a few fixed words), never raw output: test output can echo file contents, secrets, paths or environment values.
_SUMMARY_LINE = re.compile(
    r'Ran [0-9]{1,9} tests? in [0-9.]{1,16}s'
    r'|OK(?: \([a-z_]{1,24}=[0-9]{1,9}(?:, [a-z_]{1,24}=[0-9]{1,9}){0,5}\))?'
    r'|FAILED \([a-z_]{1,24}=[0-9]{1,9}(?:, [a-z_]{1,24}=[0-9]{1,9}){0,5}\)'
    r'|=+ [0-9]{1,9} [a-z]{1,12}(?:, [0-9]{1,9} [a-z]{1,12}){0,7} in [0-9.]{1,16}s(?: \([0-9:.]{1,16}\))? =+')
MAX_SUMMARY_LINES = 16


def summary_excerpt(text):
    """The bounded, redacted excerpt of output text: its fixed-shape summary lines only, the last MAX_SUMMARY_LINES."""
    kept = [line.strip() for line in text[-MAX_TAIL_BYTES:].splitlines()
            if len(line) <= 200 and _SUMMARY_LINE.fullmatch(line.strip())]
    return '\n'.join(kept[-MAX_SUMMARY_LINES:]).encode('utf-8')[:MAX_TAIL_BYTES].decode('utf-8', 'ignore')


def _tail(stdout, stderr):
    """The bounded display excerpt: the summary lines at the end of stdout, then of stderr (where unittest reports)."""
    parts = [summary_excerpt(stream[-MAX_TAIL_BYTES:].decode('utf-8', 'replace')) for stream in (stdout, stderr)]
    return summary_excerpt('\n'.join(part for part in parts if part))


def _redact_argument(argument):
    from .bridge import scrub_child_answer  # the shared credential scrubber (child answers use it too)
    text, _ = scrub_child_answer(argument, {})
    home = os.path.expanduser('~')
    if len(home) > 1 and home != os.sep:
        text = text.replace(home, '~')
    return text


def redact_command(command):
    """A3-RECEIPT-PRIVACY: the command as a receipt stores it: credential-shaped text and the home folder redacted.
    The binding key still covers the exact command, so a different command never matches."""
    return [_redact_argument(part) for part in command]


def redacted_body(body):
    """A pre-audit receipt body as it is kept and shown now (output_tail and command redacted, marked)."""
    out = dict(body)
    tail = body.get('output_tail')
    out['output_tail'] = summary_excerpt(tail) if type(tail) is str else ''
    command = body.get('command')
    out['command'] = redact_command(command) if type(command) is list and all(
        type(part) is str for part in command) else []
    out['redaction'] = REDACTION
    return out


def ensure_receipt(envelope, *, base, command, runner, store, image, base_test_count=None, verifier_inputs=(),
                   now=time.time, seconds=TEST_SECONDS):
    """Verify, rebuild, run (or reuse), seal and store. A Receipt, or a Refusal that has run nothing it names.

    `base` is the owner's trusted committed tree for the envelope's base, read by the caller just now: if it is
    not the envelope's base the change is refused (choice 18, interim). `base_test_count` is the number of tests
    the base itself ran, when known, for the lower-count flag; it is part of the receipt's identity.
    `verifier_inputs` are the host-owned paths the envelope was extracted without (S23), as the same tuple."""
    verified = verify_envelope(envelope)
    if not verified.ok:
        return verified
    if (POLICY.dependencies not in _SUPPORTED_DEPENDENCIES or POLICY.on_base_change not in _SUPPORTED_BASE_CHANGE):
        return _refused('policy_unsupported', 'This test policy is not implemented, so nothing was run.')
    command = _command(command)
    if command is None:
        return _refused('command_invalid', 'The test command must be 1 to 64 plain, non-empty arguments.')
    if type(image) is not str or _IMAGE.fullmatch(image) is None:
        return _refused('image_invalid', 'The test image must be a digest-pinned image reference.')
    if base_test_count is not None and (type(base_test_count) is not int or base_test_count < 0):
        return _refused('base_test_count_invalid', 'The base test count must be a whole number or unknown.')
    if (not isinstance(base, BaseSnapshot) or base.commit != verified.base_commit
            or base.manifest_digest != verified.base_manifest_digest):
        return _base_changed()
    excluded = _verifier_prefixes(verified, verifier_inputs)
    if isinstance(excluded, hg.Refusal):
        return excluded
    rebuilt = _rebuild(verified, base, excluded)
    if isinstance(rebuilt, hg.Refusal):
        return rebuilt
    files, changes, patch_base = rebuilt
    key = binding_key(verified, command, image, base_test_count)
    try:
        kept = store.load(key)
    except (ValueError, OSError):
        return _refused('store_unsafe', 'The receipt store is not safe to use, so nothing was run.')
    if kept is not None and kept.ok:
        sealed = store.verify(kept, verified, command, image, base_test_count=base_test_count)
        if sealed.ok and sealed.passed:
            return dataclasses.replace(sealed, reused=True)
    # A3X4-1: a stored receipt that did not load soundly is retested, then kept aside and reported, never overwritten.
    unsound = kept.reason if kept is not None and not kept.ok else None
    try:
        outcome = runner.run(RunRequest(command, files, key, image, seconds))
    except Exception:
        return _refused('test_run_failed', 'The test run failed before it gave a result.')
    if not getattr(outcome, 'ok', False):
        reason = getattr(outcome, 'reason', None)
        shown = reason if type(reason) is str and reason in RUNNER_REFUSAL_CODES else 'other'
        return _refused('test_run_refused', f'The test run was refused ({shown}); no receipt was issued.')
    if type(getattr(outcome, 'exit_code', None)) is not int:
        return _refused('test_run_failed', 'The test run gave no usable result.')
    stdout, stderr = getattr(outcome, 'output', None), getattr(outcome, 'stderr', None)
    if (type(stdout) is not bytes or type(stderr) is not bytes
            or len(stdout) > MAX_CAPTURE_BYTES or len(stderr) > MAX_CAPTURE_BYTES):
        return _refused('test_output_unavailable', 'The test output was not captured completely, so no receipt '
                        'was issued.')
    problems = offline_readback_problems(outcome.inspect)
    if problems:
        return _refused('test_not_offline', 'The test container was not offline and sandboxed as required: '
                        + '; '.join(problems) + '. No receipt was issued.')
    if getattr(outcome, 'image', None) != image:
        return _refused('image_mismatch', 'The test container did not run the requested image; no receipt was '
                        'issued.')
    tests_run = count_tests(stdout, stderr)
    flags = weakness_flags(changes, patch_base, tests_run=tests_run, base_test_count=base_test_count,
                           candidate=files, command=command)
    if len(flags) > MAX_FLAGS:  # Bounded record; the receipt is still marked weakened.
        flags = flags[:MAX_FLAGS - 1] + [{'code': 'more_flags', 'path': ''}]
    output_sha256, stderr_sha256 = hashlib.sha256(stdout).hexdigest(), hashlib.sha256(stderr).hexdigest()
    window = min(len(stdout), MAX_OUTPUT_BYTES)
    body = {'format': FORMAT, 'kind': 'cocolo.test_receipt', 'key': key, 'base_commit': verified.base_commit,
            'base_manifest_digest': verified.base_manifest_digest, 'manifest_digest': verified.manifest_digest,
            'patch_digest': verified.patch_digest, 'envelope_digest': verified.envelope_digest,
            'command': redact_command(command), 'image': outcome.image, 'network': 'none', 'init': True,
            'read_only_root': True, 'policy': dataclasses.asdict(POLICY), 'exit_code': outcome.exit_code,
            'output_sha256': output_sha256, 'output_bytes': window, 'output_size': len(stdout),
            'output_truncated': len(stdout) > MAX_OUTPUT_BYTES, 'output_tail': _tail(stdout, stderr),
            'stderr_sha256': stderr_sha256, 'stderr_size': len(stderr), 'tests_run': tests_run,
            'base_test_count': base_test_count, 'flags': flags, 'weakened': bool(flags),
            'result_digest': result_digest(outcome.exit_code, output_sha256, window, tests_run,
                                           output_size=len(stdout), stderr_sha256=stderr_sha256,
                                           stderr_size=len(stderr)),
            'finished_at': int(now()), 'redaction': REDACTION}
    try:
        receipt = store.sign(body)
        store.save(receipt, set_aside=unsound is not None)
    except KeptReceiptsFull:
        return _refused('receipt_not_stored', (
            f'The receipt store already keeps {MAX_UNSOUND_KEPT} receipts set aside as tampered or unsafe, so this '
            f'receipt was not stored and nothing was overwritten. To see them, with why each was kept, run '
            f'`cli.py {KEPT_RECEIPTS_COMMAND} --store <the receipt folder>`; add --move to move them out of the '
            f'store after you confirm (nothing is deleted).'))
    except (ValueError, OSError):
        return _refused('receipt_not_stored', 'The receipt could not be stored safely, so none was issued.')
    return receipt if unsound is None else dataclasses.replace(receipt, replaced_unsound=unsound)


def private_kept_folder(parent, dated):
    """`<parent>/kept-receipts/<dated>/`, both folders created 0700 when missing and checked to be private folders of
    this user, never links (b0886r1). The one layout for receipts kept outside the store; KeptAsideError otherwise."""
    folder = Path(parent) / KEPT_FOLDER
    for part in (folder, folder / dated):
        try:
            os.mkdir(part, 0o700)
        except FileExistsError:
            pass
        info = os.lstat(part)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise KeptAsideError('the kept-receipts folder must be owned by this user, mode 0700, and not a link')
    return folder / dated


def kept_receipts_command(store_root, *, move=False, to=None, state_root=None, yes=False, ask=None, out=print,
                          now=time.time):
    """A3X4-2: the owner's `cli.py kept-receipts`. Lists the receipts kept aside as unsound with why each was kept,
    and (batch 0.8.87 merge) the receipts already kept outside the store in `<store parent>/kept-receipts/<dated>/`
    (b0886r1's upgrade moves them there whole). With `move`, moves the ones in the store (never deletes) into `to`
    or the same private dated layout `<state_root>/kept-receipts/<date-time>/` (0700) after the owner confirms (typing
    yes, or `yes=True`); the ones already outside the store stay where they are. Nothing is ever removed. Returns the
    exit code."""
    store = ReceiptStore(Path(os.path.abspath(store_root)))
    try:
        kept = store.kept_aside()
    except (ValueError, OSError) as error:
        out(f'The receipt folder {store.root} cannot be read safely ({error}), so nothing was listed or moved.')
        return 1
    if kept:
        out(f'The receipt store {store.root} keeps {len(kept)} receipt(s) set aside (at most {MAX_UNSOUND_KEPT}); '
            f'each did not load soundly, so it was kept as evidence instead of being overwritten:')
        for name, kind, why in kept:
            out(f'  - {name}: {kind}: {why}')
    else:
        out(f'The receipt store {store.root} keeps no receipts set aside. Nothing to do.')
    try:
        outside, more = store.moved_aside()
    except (ValueError, OSError) as error:
        out(f'The kept-receipts folder beside the store cannot be read safely ({error}), so it was not listed.')
    else:
        if outside:
            out(f'{len(outside) + more} file(s) are kept outside the store in {store.root.parent / KEPT_FOLDER}; nothing '
                f'deletes them, and --move leaves them where they are:')
            for path, why in outside:
                out(f'  - {path}: {why}')
            if more:
                out(f'  ... and {more} more there, not listed')
    if not kept:
        return 0
    if not move:
        out(f'Nothing was changed. While {MAX_UNSOUND_KEPT} are kept, a further tampered or unsafe receipt is not '
            f'stored. To move them out of the store (nothing is deleted), run this command again with --move '
            f'(optionally --to FOLDER; the default is a dated folder under the CoCoLo state).')
        return 0
    dated = None
    if to is not None:
        destination = Path(os.path.abspath(to))
    elif state_root is not None:
        dated = time.strftime('%Y-%m-%d-%H%M%S', time.localtime(now()))
        destination = Path(state_root) / KEPT_FOLDER / dated
    else:
        out('No folder to move them to was given (--to FOLDER), so nothing was moved.')
        return 1
    out(f'They will be moved to {destination} (nothing is deleted).')
    if not yes:
        try:
            answer = (ask or input)('Move them now? Type yes to move: ')
        except EOFError:
            answer = ''
        if answer.strip().lower() not in ('y', 'yes'):
            out('Nothing was moved (not confirmed).')
            return 1
    try:
        if dated is not None:
            os.makedirs(state_root, mode=0o700, exist_ok=True)  # as before: a missing owner state is created 0700
            private_kept_folder(state_root, dated)  # the same private dated layout as b0886r1's moves
        moved, left = store.move_kept_aside(destination)
    except (ValueError, OSError) as error:
        out(f'Stopped: {error}. Nothing was deleted or overwritten; anything already moved is in {destination}.')
        return 1
    out(f'Moved {len(moved)} file(s) to {destination}.')
    if left:
        out(f'{len(left)} file(s) stayed in the store because {destination} already has a file with that name '
            f'(nothing was overwritten): ' + ', '.join(left))
        return 1
    return 0
