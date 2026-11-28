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
that proves the writers stopped and chooses the order of the checks. Standard library only.
"""
from __future__ import annotations

import base64
import binascii
import dataclasses
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import shutil
import stat
import tempfile
import time
import zlib
from pathlib import Path

from . import container_runtime as cr, hardened_git as hg, patch_out as po, workspace as ws

FORMAT = 1
# Lifetime caps. A store keeps at most MAX_RECEIPTS receipts: writing one past the cap removes the oldest,
# so a run past the cap still gets its receipt. What a receipt keeps of the output is bounded.
MAX_RECEIPTS = 256
MAX_RECEIPT_BYTES = 65_536
MAX_OUTPUT_BYTES = 1_048_576
MAX_TAIL_BYTES = 4096
MAX_COMMAND_ARGS = 64
MAX_FLAGS = 50
MAX_ARGUMENT_BYTES = 4096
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
                                patch, document['patch_digest'], hashlib.sha256(raw).hexdigest())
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


def _rebuild(verified, base):
    """(files, changes): files is path -> (mode, bytes) for exactly the sealed manifest, or a Refusal."""
    try:
        changes = decode_patch(verified.patch)
        algorithm = _algorithm(verified.base_commit)
        manifest = {entry.path: entry for entry in verified.manifest}
        files = {}
        for path, change in changes.items():
            old = base.files.get(path)
            if change.kind == 'add':
                if old is not None or change.data is None or change.new_mode is None:
                    return _mismatch()
            else:
                if (old is None or po._blob_oid(old[1], algorithm) != change.old_oid
                        or (change.old_mode or old[0]) != old[0]):
                    return _mismatch()
            if change.kind == 'delete':
                if path in manifest or change.new_oid != '0' * len(change.new_oid):
                    return _mismatch()
                continue
            if path not in manifest:
                return _mismatch()
            data = old[1] if change.data is None else change.data
            if po._blob_oid(data, algorithm) != change.new_oid:
                return _mismatch()
            files[path] = (change.new_mode or old[0], data)
        for path, entry in manifest.items():
            if path not in files:
                if path in changes:
                    return _mismatch()
                old = base.files.get(path)
                if old is None:
                    return _mismatch()
                files[path] = old
            mode, data = files[path]
            if (mode, len(data), hashlib.sha256(data).hexdigest()) != (entry.mode, entry.size, entry.sha256):
                return _mismatch()
        if set(files) != set(manifest):
            return _mismatch()
        return {path: files[path] for path in sorted(files, key=lambda s: s.encode())}, changes
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, UnicodeError, zlib.error, po._Stop):
        return _mismatch()


def rebuild_candidate(verified, base):
    """The exact tested tree: path -> (mode, bytes), or a Refusal. Never read from the child's workspace."""
    found = _rebuild(verified, base)
    return found if isinstance(found, hg.Refusal) else found[0]


# -- 4. weakened tests ---------------------------------------------------------------------------------------

_TEST_DIRECTORIES = frozenset(('test', 'tests', '__tests__', 'spec', 'specs'))
_TEST_NAME = re.compile(r'(?:test_.*\.py|.*_test\.(?:py|go)|conftest\.py|.*\.(?:test|spec)\.[cm]?[jt]sx?|'
                        r'.*Tests?\.(?:java|kt|cs))')
_SKIPS = re.compile(rb'@unittest\.skip|\bskipTest\(|@pytest\.mark\.(?:skip|xfail)|\bpytest\.(?:skip|xfail)\(|'
                    rb'\bxfail\b|\bx(?:it|describe)\(|\b(?:it|test|describe)\.skip\(|\bt\.Skip(?:Now)?\(|@Ignore|'
                    rb'@Disabled')
_ASSERTIONS = re.compile(rb'\bassert\w*|\bexpect\(|\bt\.(?:Error|Fatal|Fail)\w*')
_DEFINITIONS = re.compile(rb'^[ \t]*(?:async[ \t]+)?def[ \t]+test\w*|^[ \t]*func[ \t]+Test\w+|'
                          rb'\b(?:it|test)[ \t]*\([ \t]*[\'"`]|@Test\b', re.MULTILINE)


def is_test_path(path):
    parts = path.split('/')
    return any(part.lower() in _TEST_DIRECTORIES for part in parts[:-1]) or _TEST_NAME.fullmatch(parts[-1]) is not None


def _count(pattern, data):
    return len(pattern.findall(data))


def weakness_flags(changes, base, *, tests_run, base_test_count):
    """[{code, path}] with fixed codes; nothing in a flag echoes file content."""
    found = []
    for path in sorted(changes, key=lambda s: s.encode()):
        change = changes[path]
        if not is_test_path(path) or change.kind == 'add':
            continue
        old = base.files[path][1]
        if change.kind == 'delete':
            found.append({'code': 'test_file_deleted', 'path': path})
            continue
        new = old if change.data is None else change.data
        found.append({'code': 'test_file_changed', 'path': path})
        if _count(_SKIPS, new) > _count(_SKIPS, old):
            found.append({'code': 'test_skipped', 'path': path})
        if _count(_ASSERTIONS, new) < _count(_ASSERTIONS, old):
            found.append({'code': 'assertions_removed', 'path': path})
        if _count(_DEFINITIONS, new) < _count(_DEFINITIONS, old):
            found.append({'code': 'test_count_lower', 'path': path})
    if tests_run == 0:
        found.append({'code': 'no_tests_run', 'path': ''})
    if base_test_count is not None:
        if tests_run is None:
            found.append({'code': 'test_count_unknown', 'path': ''})
        elif tests_run < base_test_count:
            found.append({'code': 'total_test_count_lower', 'path': ''})
    return found


def count_tests(output):
    """The number of tests a unittest or pytest run reports in the end of its output, else None."""
    tail = output[-COUNT_WINDOW:].decode('utf-8', 'replace')
    ran = re.findall(r'^Ran (\d+) tests? in ', tail, re.MULTILINE)
    if ran:
        return int(ran[-1])
    summary = re.findall(r'^=+ (.*?) in [0-9.]+s', tail, re.MULTILINE)
    if summary:
        counts = re.findall(r'(\d+) (passed|failed|errors?|xfailed|xpassed)', summary[-1])
        return sum(int(number) for number, _ in counts) if counts else None
    return None


# -- 5. the runner -------------------------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class RunRequest:
    """What a runner is asked to run: the rebuilt candidate files and the command. No network, no mounts."""
    command: tuple
    files: dict
    key: str
    seconds: int = TEST_SECONDS
    dependencies: tuple = ()


@dataclasses.dataclass(frozen=True)
class RunOutcome:
    exit_code: int
    output: bytes
    inspect: dict  # the container's own description, read after it started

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


class ContainerTestRunner:
    """Run the command in a fresh container built by the S20 start builder: pinned reviewed image, bundled seccomp,
    init, environment read-back, `--network=none`, the candidate mounted read-only at /workspace.

    `runtime` is a `ContainerRuntime`; `config` a `container_launch.ContainerLaunchConfig`. Nothing registers this
    with the container switch: S28 supplies the call site, the journal record and the sign-in-free image."""

    def __init__(self, runtime, config, *, seconds=TEST_SECONDS):
        self.runtime, self.config, self.seconds = runtime, config, seconds

    def run(self, request):
        if request.dependencies:
            return cr.Refusal('dependencies_not_allowed', 'The test container takes no dependency mounts or network.')
        base = self.runtime.workspace_base
        if not isinstance(base, str):
            return cr.Refusal('invalid_spec', 'No workspace base is configured for the test container.')
        stage = tempfile.mkdtemp(prefix='cocolo-test-', dir=base)
        try:
            self._write(stage, request.files)
            spec = cr.ContainerSpec(
                run_id='test:' + request.key, image=self.config.image,
                command=(*_WORKSPACE_COMMAND, *request.command), workspace=os.path.realpath(stage),
                seccomp_profile=self.config.seccomp_profile, workspace_writable=False, network=None,
                limits=self.config.limits, seccomp_sha256=self.config.seccomp_sha256,
                timeout_seconds=max(1, math.ceil(request.seconds)))
            launched = self.runtime.launch(spec, lambda identity: None)
            if isinstance(launched, cr.Refusal):
                return launched
            return self._finish(spec, launched, request.seconds)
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

    def _finish(self, spec, launched, seconds):
        name, outcome = launched.identity.name, None
        try:
            info = self.runtime._inspect(name)
            waited = self.runtime._podman(['wait', name], timeout=seconds + 30)
            logs = self.runtime._podman(['logs', name], timeout=60)
            if waited.returncode != 0 or not re.fullmatch(r'-?[0-9]{1,5}\s*', waited.stdout or ''):
                outcome = cr.Refusal('test_run_failed', 'podman could not report the test exit status.')
            else:
                outcome = RunOutcome(int(waited.stdout), logs.stdout.encode('utf-8', 'replace'), info or {})
        except Exception:  # Any podman fault: the run is not a result.
            outcome = cr.Refusal('test_run_failed', 'podman could not run or read the test container.')
        stopped = self.runtime.stop(name, grace_seconds=0, cgroup_path=launched.cgroup_path or None,
                                    labels=self.runtime.identity(spec.run_id).labels)
        if not stopped.gone:
            return cr.Refusal('test_container_not_gone', 'The test container was not proven gone; hold it.')
        return outcome


# -- 6. the receipt and its store ---------------------------------------------------------------------------

def result_digest(exit_code, output_sha256, output_bytes, tests_run):
    return hashlib.sha256(_json({'exit_code': exit_code, 'output_sha256': output_sha256,
                                 'output_bytes': output_bytes, 'tests_run': tests_run})).hexdigest()


def binding_key(verified, command, image):
    """The identity of one test run: every input the receipt binds (the key names the stored file)."""
    return hashlib.sha256(_json({'format': FORMAT, 'base_commit': verified.base_commit,
                                 'base_manifest_digest': verified.base_manifest_digest,
                                 'manifest_digest': verified.manifest_digest, 'patch_digest': verified.patch_digest,
                                 'envelope_digest': verified.envelope_digest, 'command': list(command),
                                 'image': image, 'policy': dataclasses.asdict(POLICY)})).hexdigest()


_BODY_KEYS = frozenset(('format', 'kind', 'key', 'base_commit', 'base_manifest_digest', 'manifest_digest',
                        'patch_digest', 'envelope_digest', 'command', 'image', 'network', 'init', 'read_only_root',
                        'policy', 'exit_code', 'output_sha256', 'output_bytes', 'output_truncated', 'output_tail',
                        'tests_run', 'base_test_count', 'flags', 'weakened', 'result_digest', 'finished_at'))


@dataclasses.dataclass(frozen=True)
class Receipt:
    body: dict
    seal: str
    reused: bool = False

    @property
    def ok(self):
        return True

    @property
    def passed(self):
        return self.body['exit_code'] == 0

    @property
    def weakened(self):
        return self.body['weakened']

    def to_bytes(self):
        return _json({**self.body, 'seal': self.seal})


def _tampered():
    return _refused('receipt_tampered', 'The stored receipt is not the one that was sealed.')


class ReceiptStore:
    """Sealed receipts in an owner-only folder (0700, owned, no symlinks) beside the HMAC key that seals them.

    Constructing one does nothing; each operation checks the folder again. Writes are atomic (temporary file,
    fsync, rename, fsync of the folder). At most MAX_RECEIPTS well-named files are kept: the oldest goes first."""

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
            if (type(seal) is not str or set(document) != _BODY_KEYS or document['format'] != FORMAT
                    or not hmac.compare_digest(seal, self._mac(secret, document))):
                return _tampered()
            return Receipt(document, seal)
        except (ValueError, TypeError, RecursionError, UnicodeError):
            return _tampered()

    def verify(self, receipt, verified, command, image):
        """The receipt must be sealed here and bind exactly this envelope, command, image and policy."""
        sealed = self.parse(receipt.to_bytes()) if isinstance(receipt, Receipt) else _tampered()
        if not sealed.ok:
            return sealed
        body = sealed.body
        wanted = {'base_commit': verified.base_commit, 'base_manifest_digest': verified.base_manifest_digest,
                  'manifest_digest': verified.manifest_digest, 'patch_digest': verified.patch_digest,
                  'envelope_digest': verified.envelope_digest, 'command': list(command), 'image': image,
                  'policy': dataclasses.asdict(POLICY), 'network': 'none',
                  'key': binding_key(verified, command, image)}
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

    def count(self):
        return len(self._entries()) if self._directory(False) else 0

    def save(self, receipt):
        body = receipt.body
        raw = receipt.to_bytes()
        if type(body.get('key')) is not str or not _HEX64.fullmatch(body['key']) or len(raw) > MAX_RECEIPT_BYTES:
            raise ValueError('the receipt is not storable')
        self._directory(True)
        name = body['key'] + '.json'
        others = [item for item in self._entries() if item[1] != name]
        newest = others[-1][0] if others else 0
        for _, old in others[:max(0, len(others) - (MAX_RECEIPTS - 1))]:
            os.unlink(self.root / old)
        temporary = self.root / ('.tmp-' + secrets.token_hex(8))
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            stamp = max(time.time_ns(), newest + 1)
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
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_size > MAX_RECEIPT_BYTES:
                return _refused('receipt_unsafe', 'The stored receipt is not a private regular file.')
            raw = stream.read(MAX_RECEIPT_BYTES + 1)
        found = self.parse(raw)
        if found.ok and found.body['key'] != key:
            return _tampered()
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


def ensure_receipt(envelope, *, base, command, runner, store, image, base_test_count=None, now=time.time,
                   seconds=TEST_SECONDS):
    """Verify, rebuild, run (or reuse), seal and store. A Receipt, or a Refusal that has run nothing it names.

    `base` is the owner's trusted committed tree for the envelope's base, read by the caller just now: if it is
    not the envelope's base the change is refused (choice 18, interim). `base_test_count` is the number of tests
    the base itself ran, when known, for the lower-count flag."""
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
    if (not isinstance(base, BaseSnapshot) or base.commit != verified.base_commit
            or base.manifest_digest != verified.base_manifest_digest):
        return _base_changed()
    rebuilt = _rebuild(verified, base)
    if isinstance(rebuilt, hg.Refusal):
        return rebuilt
    files, changes = rebuilt
    key = binding_key(verified, command, image)
    try:
        kept = store.load(key)
    except (ValueError, OSError):
        return _refused('store_unsafe', 'The receipt store is not safe to use, so nothing was run.')
    if kept is not None and kept.ok:
        sealed = store.verify(kept, verified, command, image)
        if sealed.ok and sealed.passed:
            return dataclasses.replace(sealed, reused=True)
    try:
        outcome = runner.run(RunRequest(command, files, key, seconds))
    except Exception:
        return _refused('test_run_failed', 'The test run failed before it gave a result.')
    if not getattr(outcome, 'ok', False):
        return _refused('test_run_refused', str(getattr(outcome, 'message', 'The test run was refused.'))[:400])
    if type(outcome.exit_code) is not int or type(outcome.output) is not bytes:
        return _refused('test_run_failed', 'The test run gave no usable result.')
    problems = offline_readback_problems(outcome.inspect)
    if problems:
        return _refused('test_not_offline', 'The test container was not offline and sandboxed as required: '
                        + '; '.join(problems) + '. No receipt was issued.')
    kept_output = outcome.output[:MAX_OUTPUT_BYTES]
    tests_run = count_tests(outcome.output)
    flags = weakness_flags(changes, base, tests_run=tests_run, base_test_count=base_test_count)
    if len(flags) > MAX_FLAGS:  # Bounded record; the receipt is still marked weakened.
        flags = flags[:MAX_FLAGS - 1] + [{'code': 'more_flags', 'path': ''}]
    output_sha256 = hashlib.sha256(kept_output).hexdigest()
    tail = kept_output[-MAX_TAIL_BYTES:].decode('utf-8', 'replace')
    while len(tail.encode('utf-8')) > MAX_TAIL_BYTES:
        tail = tail[1:]
    body = {'format': FORMAT, 'kind': 'cocolo.test_receipt', 'key': key, 'base_commit': verified.base_commit,
            'base_manifest_digest': verified.base_manifest_digest, 'manifest_digest': verified.manifest_digest,
            'patch_digest': verified.patch_digest, 'envelope_digest': verified.envelope_digest,
            'command': list(command), 'image': image, 'network': 'none', 'init': True, 'read_only_root': True,
            'policy': dataclasses.asdict(POLICY), 'exit_code': outcome.exit_code, 'output_sha256': output_sha256,
            'output_bytes': len(kept_output), 'output_truncated': len(outcome.output) > MAX_OUTPUT_BYTES,
            'output_tail': tail, 'tests_run': tests_run, 'base_test_count': base_test_count, 'flags': flags,
            'weakened': bool(flags),
            'result_digest': result_digest(outcome.exit_code, output_sha256, len(kept_output), tests_run),
            'finished_at': int(now())}
    try:
        receipt = store.sign(body)
        store.save(receipt)
    except (ValueError, OSError):
        return _refused('receipt_not_stored', 'The receipt could not be stored safely, so none was issued.')
    return receipt
