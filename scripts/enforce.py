#!/usr/bin/env python3
# ruff: noqa: E402 -- source-only import-path setup precedes application imports.
"""CoCoLo orchestration enforcement (S53g, owner decision 1019): the guard's files and the owner's exceptions.

    enforce.py status
    enforce.py install            (not offered in 0.8.86: refuses, D1067)
    enforce.py exception-add      (not offered in 0.8.86: refuses, D1067)
               --reason TEXT --end-condition TEXT [--kinds K,K] [--hours N] [--uses N] [--folder PATH] [--owner NAME]
    enforce.py exception-revoke ID

In 0.8.86 S53g is switched off (D1067): setup installs nothing, `install` and `exception-add` refuse with one plain
line, `status` still reports. When offered, setup (scripts/install.py) installs the guard: a read-only copy of codex_agents/enforce_guard.py in the owner's state
folder (`<state>/enforce/guard-<digest>.py`), the install record, an empty exceptions policy when there is none, and
the managed-policy fragments the owner installs with admin rights (Claude managed settings, Codex requirements).
Nothing here writes outside the owner's state folder.

Exceptions are owner-made, in the owner's own terminal (a terminal is required; the guard also refuses an agent that
runs `exception-add`). Each prints a grant once; only its digest is stored. Run isolated:
``python3 -I -B -S -X pycache_prefix=/dev/null scripts/enforce.py ...``.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import secrets
import stat
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATION = ROOT / 'packages' / 'codex-agents' / 'native-package' / '.codex' / 'orchestration'
GUARD_SOURCE = ORCHESTRATION / 'codex_agents' / 'enforce_guard.py'
_ATTEST_SPEC = importlib.util.spec_from_file_location('agent_orchestration_attest_enforce', ROOT / 'scripts' / 'attest.py')
attest = importlib.util.module_from_spec(_ATTEST_SPEC)
_ATTEST_SPEC.loader.exec_module(attest)
_GUARD_SPEC = importlib.util.spec_from_file_location('cocolo_enforce_guard', GUARD_SOURCE)
guard = importlib.util.module_from_spec(_GUARD_SPEC)
_GUARD_SPEC.loader.exec_module(guard)

FOLDER = 'enforce'
MANAGED_FOLDER = 'managed'
INSTALL_FIELDS = frozenset({'format', 'guard', 'sha256', 'interpreter', 'installed_at_ms'})
# Where each host reads its managed (administrator) policy. The owner installs the rendered fragment there.
CLAUDE_MANAGED = (Path('/Library/Application Support/ClaudeCode/managed-settings.json') if sys.platform == 'darwin'
                  else Path('/etc/claude-code/managed-settings.json'))
CODEX_MANAGED = Path('/etc/codex/requirements.toml')
MAX_MANAGED_BYTES = 1 << 20
DEFAULT_KINDS = ('agent-tool', 'codex-launch', 'claude-launch')
# A recorded live probe of the installed Codex with the managed requirement (written by the owner's probe step). Until a
# probe matching this guard and this requirements file exists, Codex is reported 'managed-unprobed', never 'managed'.
PROBE_NAME = 'codex-probe.json'
PROBE_FIELDS = frozenset({'format', 'guard_sha256', 'managed_sha256', 'codex_path', 'codex_version', 'result',
                          'probed_at_ms'})
PROBE_RESULT = 'refused-before-run'
CODEX_VERSION_SECONDS = 5
# Interpreters a version manager keeps under a versioned folder: an upgrade or cleanup removes them, and every guarded
# call would then refuse.
VERSIONED_INTERPRETERS = re.compile(r'/(\.pyenv/versions|uv/python|\.asdf/installs|mise/installs|\.rye/py|'
                                    r'\.local/share/rtx/installs)/')
# Environment variables an agent session sets in the shells it runs.
AGENT_ENVIRONMENT = ('CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CODEX_THREAD_ID', 'CODEX_SANDBOX',
                     'CODEX_SANDBOX_NETWORK_DISABLED', 'CODEX_MANAGED_BY_NPM')


class EnforceError(RuntimeError):
    """The enforcement files cannot be used safely."""


def _private_dir(path: Path, create: bool) -> Path | None:
    if create:
        try:
            path.mkdir(mode=0o700, parents=False, exist_ok=True)
        except OSError as exc:
            raise EnforceError(f'the enforcement folder cannot be made: {exc.strerror}') from None
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise EnforceError('the enforcement folder is not an owner-private folder')
    return path


def state_path() -> Path:
    """Where the enforcement folder is (it may not exist yet)."""
    try:
        return attest.default_state_root() / FOLDER
    except attest.AttestError as exc:
        raise EnforceError(str(exc)) from None


def state_dir(*, create: bool = False) -> Path | None:
    try:
        base = attest.default_state_root()
    except attest.AttestError as exc:
        raise EnforceError(str(exc)) from None
    if create:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
    elif not base.is_dir():
        return None
    return _private_dir(base / FOLDER, create)


def _write_atomic(folder: Path, name: str, content: bytes, mode: int = 0o600) -> None:
    temporary = folder / f'.{name}.{secrets.token_hex(8)}.tmp'
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        view = memoryview(content)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        os.replace(temporary, folder / name)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _read(path: Path, limit: int) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise EnforceError(f'{path.name} cannot be read: {exc.strerror}') from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise EnforceError(f'{path.name} is not a regular file')
        data = os.read(fd, limit + 1)
    finally:
        os.close(fd)
    if len(data) > limit:
        raise EnforceError(f'{path.name} is too large')
    return data


def stable_interpreter(executable: str) -> str:
    """The interpreter path the hooks name: never a versioned Homebrew Cellar path, which a `brew upgrade` removes
    (every guarded call would then refuse). A Cellar path becomes its `opt` alias when that alias resolves to the same
    file; without one, the guard cannot be installed safely. A minor-version file such as Linux's /usr/bin/python3.14,
    which a distribution upgrade removes, becomes the `python3` beside it when that resolves to the same file (CI0886-1)."""
    real = os.path.realpath(executable)
    manager = VERSIONED_INTERPRETERS.search(real)
    if manager is not None:
        raise EnforceError('the Python setup runs on is a versioned interpreter of a version manager '
                           f'({manager.group(1).lstrip(".").split("/")[0]}); an upgrade or cleanup removes it and the '
                           'guard would then stop every agent call. Run setup with a Python whose path survives '
                           'upgrades (Homebrew or python.org)')
    match = re.match(r'^(?P<prefix>.*)/Cellar/(?P<formula>[^/]+)/(?P<version>[^/]+)/(?P<rest>.+)$', real)
    if match is None:
        sibling = os.path.join(os.path.dirname(real), 'python3')
        if (re.fullmatch(r'python3\.\d+', os.path.basename(real)) and os.path.isfile(sibling)
                and os.path.realpath(sibling) == real):
            return sibling
        return real
    alias = f"{match['prefix']}/opt/{match['formula']}/{match['rest']}"
    if os.path.isfile(alias) and os.path.realpath(alias) == real:
        return alias
    raise EnforceError('the Python setup runs on is a versioned Homebrew path with no stable alias; the guard would stop '
                       'every agent call after an upgrade. Run setup with a Python whose path survives upgrades')


def agent_session_reason(ancestry=None) -> str | None:
    """Why this process runs inside an agent session (an exception may not be made or revoked there), else None."""
    for name in AGENT_ENVIRONMENT:
        if os.environ.get(name):
            return f'it runs inside an agent session ({name} is set)'
    chain = (ancestry or guard.default_ancestry)()
    if not chain:
        return ('its parent processes cannot be read (/bin/ps gave nothing), so an agent session cannot be ruled out. '
                'Owner: open a new Terminal window (not one an agent started) and run it there; if it still '
                'refuses, check that /bin/ps works')
    for _pid, args in chain:
        if guard.AGENT_PROCESS.search(args.split(' --', 1)[0]):
            return 'it runs inside an agent session (a Claude or Codex process started it)'
    return None


def owner_terminal(ancestry=None) -> None:
    """Refuse unless the owner runs this in their own terminal, outside any agent session."""
    if not (os.isatty(0) and os.isatty(1)):
        raise EnforceError('exceptions are made by the owner in their own terminal, not by an agent or a script')
    reason = agent_session_reason(ancestry)
    if reason:
        raise EnforceError('exceptions are made and revoked only by the owner, outside any agent session: ' + reason)


def guard_bytes() -> bytes:
    return GUARD_SOURCE.read_bytes()


def guard_name(data: bytes) -> str:
    return 'guard-' + hashlib.sha256(data).hexdigest()[:16] + '.py'


def planned_guard(folder: Path) -> Path:
    """The guard file this release installs, by its content digest (it may not exist yet)."""
    return folder / guard_name(guard_bytes())


def read_install(folder: Path | None) -> dict | None:
    if folder is None:
        return None
    raw = _read(folder / guard.INSTALL_NAME, 65536)
    if raw is None:
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        raise EnforceError('the enforcement install record is not JSON') from None
    if not isinstance(record, dict) or set(record) != INSTALL_FIELDS or record['format'] != guard.FORMAT:
        raise EnforceError('the enforcement install record has an unknown shape')
    return record


def install_guard(interpreter: str, *, now_ms: int | None = None) -> dict:
    """Write the guard (new file by digest; an earlier one stays until nothing names it), the install record, an empty
    policy when there is none, and the managed fragments. Returns what was written."""
    folder = state_dir(create=True)
    data = guard_bytes()
    name = guard_name(data)
    target = folder / name
    existing = _read(target, len(data) + 1)
    if existing != data:
        if existing is not None:
            os.chmod(target, 0o600)
        _write_atomic(folder, name, data, 0o400)
    record = {'format': guard.FORMAT, 'guard': name, 'sha256': hashlib.sha256(data).hexdigest(),
              'interpreter': str(interpreter), 'installed_at_ms': int(time.time() * 1000) if now_ms is None else now_ms}
    previous = read_install(folder)
    if previous is None or {k: v for k, v in previous.items() if k != 'installed_at_ms'} != {
            k: v for k, v in record.items() if k != 'installed_at_ms'}:
        _write_atomic(folder, guard.INSTALL_NAME, (json.dumps(record, indent=2, sort_keys=True) + '\n').encode())
    if _read(folder / guard.POLICY_NAME, guard.MAX_POLICY_BYTES) is None:
        _write_atomic(folder, guard.POLICY_NAME, (json.dumps({'format': guard.FORMAT, 'exceptions': []}, indent=2)
                                                  + '\n').encode())
    seq = guard.read_seq(str(folder))
    if seq is None or seq.get('rebuilt'):
        # A fresh log record (R2-M2); a rebuilt one is acknowledged by the owner running setup again.
        lines, head = guard._file_chain(str(folder / guard.LOG_NAME))
        old_lines, old_head = guard._file_chain(str(folder / guard.OLD_LOG_NAME))
        guard.write_seq(str(folder), {'log': lines, 'old': old_lines, 'head': head, 'old_head': old_head,
                                      'rebuilt': False})
    marker = folder.parent / guard.INSTALLED_MARKER
    if _read(marker, 4096) is None:
        _write_atomic(folder.parent, guard.INSTALLED_MARKER, b'the CoCoLo orchestration guard was installed here\n')
    digest = hashlib.sha256(data).hexdigest()
    managed = _private_dir(folder / MANAGED_FOLDER, True)
    try:
        existing = _read(CLAUDE_MANAGED, MAX_MANAGED_BYTES)
    except EnforceError:
        existing = None
    try:
        claude_fragment = guard.render_claude_managed(interpreter, target, folder, digest, existing)
    except ValueError:
        claude_fragment = guard.render_claude_managed(interpreter, target, folder, digest)
    fragments = {
        'claude-managed-settings.json': claude_fragment,
        'codex-requirements.toml': guard.render_codex_requirements(interpreter, target, folder, digest),
    }
    for fragment, content in fragments.items():
        if _read(managed / fragment, MAX_MANAGED_BYTES) != content:
            _write_atomic(managed, fragment, content, 0o644)
    return {'state': str(folder), 'guard': str(target), 'managed': {key: str(managed / key) for key in fragments}}


def claude_hooks(interpreter: str, folder: Path) -> dict:
    """The Claude hook groups the project settings get for this release's guard."""
    return guard.hook_groups(interpreter, planned_guard(folder), folder, 'claude', hashlib.sha256(guard_bytes()).hexdigest())


def _managed_policy(host: str, raw: bytes) -> dict | None:
    try:
        text = raw.decode('utf-8')
        data = json.loads(text) if host == 'claude' else tomllib.loads(text)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def managed_policy_holds(host: str, raw: bytes, command: str) -> bool:
    """True when an administrator policy, read structurally, runs `command` as the synchronous PreToolUse handler for
    every tool, with only managed hooks allowed and hooks not turned off."""
    data = _managed_policy(host, raw)
    if data is None:
        return False
    if host == 'claude':
        if data.get('allowManagedHooksOnly') is not True or data.get('disableAllHooks') is True:
            return False
    else:
        features = data.get('features')
        if data.get('allow_managed_hooks_only') is not True or not isinstance(features, dict) \
                or features.get('hooks') is not True:
            return False
    return guard.blocking_handler_present(data.get('hooks'), command)


def read_probe(folder: Path) -> dict | None:
    raw = _read(folder / PROBE_NAME, 65536)
    if raw is None:
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(record, dict) or set(record) != PROBE_FIELDS or record['format'] != guard.FORMAT:
        return None
    return record


def managed_level(host: str, folder: Path | None, install: dict | None) -> str | None:
    """'managed' when the host's administrator policy holds this guard's blocking hook (for Codex: and a recorded live
    probe of that policy with this guard exists), 'managed-unprobed' for Codex without that probe, else None."""
    if folder is None or install is None:
        return None
    path = CLAUDE_MANAGED if host == 'claude' else CODEX_MANAGED
    try:
        raw = _read(path, MAX_MANAGED_BYTES)
    except EnforceError:
        return None
    if raw is None:
        return None
    command = guard.hook_command(install['interpreter'], folder / install['guard'], folder, host, 'pre-tool-use',
                                 install['sha256'])
    if not managed_policy_holds(host, raw, command):
        return None
    if host == 'claude':
        return 'managed'
    return 'managed' if probe_problem(folder, install, raw) is None else 'managed-unprobed'


def codex_host() -> tuple[str, str] | None:
    """(resolved path, reported version) of the `codex` the owner's PATH finds now, or None."""
    import shutil
    import subprocess
    found = shutil.which('codex')
    if not found:
        return None
    path = os.path.realpath(found)
    try:
        result = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=CODEX_VERSION_SECONDS,
                                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    version = result.stdout.strip() if result.returncode == 0 else ''
    return (path, version) if version else None


def probe_problem(folder: Path, install: dict, raw: bytes) -> str | None:
    """Why the recorded Codex probe does not show that this Codex runs this guard from this requirements file, or
    None. The probe is bound to the host as it is now: its executable path and the version it reports (R2-H6)."""
    try:
        probe = read_probe(folder)
    except EnforceError:
        probe = None
    if probe is None:
        return 'no live probe of this Codex is recorded'
    if (probe['result'] != PROBE_RESULT or probe['guard_sha256'] != install['sha256']
            or probe['managed_sha256'] != hashlib.sha256(raw).hexdigest()):
        return 'the recorded probe was made with another guard or requirements file'
    if not isinstance(probe['codex_version'], str) or not probe['codex_version'].strip() \
            or not isinstance(probe['codex_path'], str) or type(probe['probed_at_ms']) is not int \
            or probe['probed_at_ms'] <= 0:
        return 'the recorded probe names no Codex executable, version or time'
    host = codex_host()
    if host is None:
        return 'the installed Codex cannot be found or does not report its version'
    if host[0] != probe['codex_path']:
        return 'the recorded probe was made with another Codex executable'
    if host[1] != probe['codex_version']:
        return 'the recorded probe was made with another Codex version (the host was upgraded); probe again'
    return None


def host_status(host: str, *, project_level: str | None, project_reason: str | None = None) -> dict:
    """{'level': managed|project|not_enforced, 'reason'} for one host; never claims what it cannot see."""
    try:
        folder = state_dir()
        install = read_install(folder)
    except EnforceError as exc:
        return {'level': 'not_enforced', 'reason': str(exc)}
    if install is None:
        return {'level': 'not_enforced', 'reason': 'the guard is not installed; run setup (Update the install)'}
    if not (folder / install['guard']).is_file():
        return {'level': 'not_enforced', 'reason': 'the guard file is missing; run setup again'}
    if not os.path.isfile(install['interpreter']):
        return {'level': 'not_enforced', 'reason': 'the interpreter the guard runs on is gone; run setup again'}
    level = managed_level(host, folder, install)
    if level == 'managed':
        return {'level': 'managed', 'reason': (
            'the managed policy holds the guard; workspace trust and project settings cannot turn it off'
            + (' (managed-only hooks also turn project and user hooks off; keep the hooks you need in the managed '
               'file)' if host == 'claude' else
               ' (a live probe of this Codex executable and version is recorded; a hook the host kills at its timeout '
               'still runs the call)'))}
    if level == 'managed-unprobed':
        try:
            raw = _read(CODEX_MANAGED, MAX_MANAGED_BYTES) or b''
        except EnforceError:
            raw = b''
        why = probe_problem(folder, install, raw) or 'no live probe of this Codex is recorded'
        return {'level': 'managed-unprobed',
                'reason': ('the managed requirement names the guard, but ' + why + ': nothing shows that this Codex '
                           'runs the hook and refuses before a call runs (and a hook the host kills at its timeout '
                           'is not refused); record the probe before relying on it')}
    managed_path = CLAUDE_MANAGED if host == 'claude' else CODEX_MANAGED
    fragment = folder / MANAGED_FOLDER / ('claude-managed-settings.json' if host == 'claude'
                                          else 'codex-requirements.toml')
    advice = (f'for trust-independent enforcement the owner installs {fragment} as {managed_path} with admin rights'
              + (' (Codex: live-probe the managed requirement first)' if host == 'codex' else ''))
    if project_level == 'project':
        return {'level': 'project', 'reason': 'the project settings hold the guard; ' + advice}
    return {'level': 'not_enforced', 'reason': (project_reason + '; ' if project_reason else '') + advice}


# --- exceptions ----------------------------------------------------------------------------------------------------

def _policy(folder: Path) -> dict:
    raw = _read(folder / guard.POLICY_NAME, guard.MAX_POLICY_BYTES)
    if raw is None:
        return {'format': guard.FORMAT, 'exceptions': []}
    try:
        exceptions = guard.parse_policy(raw)
    except guard.GuardError as exc:
        raise EnforceError(f'the exceptions policy is unusable: {exc}') from None
    return {'format': guard.FORMAT, 'exceptions': exceptions}


def _locked(folder: Path):
    import fcntl
    fd = os.open(folder / 'policy.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def exception_add(*, reason: str, end_condition: str, kinds=DEFAULT_KINDS, hours: float = 24, uses: int = 1,
                  folder_scope: str | None = None, owner: str | None = None, now_ms: int | None = None,
                  require_terminal: bool = True) -> dict:
    """Add one owner exception and return it with its grant (shown once; only its digest is stored)."""
    if require_terminal:
        owner_terminal()
    kinds = tuple(kinds)
    if not kinds or any(kind not in guard.KINDS for kind in kinds):
        raise EnforceError('kinds must be some of: ' + ', '.join(guard.KINDS))
    if not reason.strip() or not end_condition.strip():
        raise EnforceError('an exception needs a reason and an end condition')
    if not (0 < hours <= 24 * 30) or not (1 <= uses <= 100):
        raise EnforceError('hours must be 1 minute to 30 days and uses 1 to 100')
    if folder_scope is not None:
        folder_scope = os.path.realpath(folder_scope)
    now = int(time.time() * 1000) if now_ms is None else now_ms
    import pwd
    owner = owner or pwd.getpwuid(os.getuid()).pw_name
    folder = state_dir(create=True)
    lock = _locked(folder)
    try:
        policy = _policy(folder)
        known = {item['id'] for item in policy['exceptions']}
        while True:
            exception_id = secrets.token_hex(6)
            if exception_id not in known:
                break
        secret = secrets.token_hex(16)
        item = {'id': exception_id, 'secret_sha256': hashlib.sha256(secret.encode()).hexdigest(), 'kinds': list(kinds),
                'reason': reason.strip(), 'owner': owner, 'created_at_ms': now,
                'expires_at_ms': now + int(hours * 3600 * 1000), 'end_condition': end_condition.strip(),
                'max_uses': uses, 'folder': folder_scope, 'revoked_at_ms': None}
        policy['exceptions'].append(item)
        guard.parse_policy(json.dumps(policy))
        _write_atomic(folder, guard.POLICY_NAME, (json.dumps(policy, indent=2, sort_keys=True) + '\n').encode())
    finally:
        os.close(lock)
    return {**{k: v for k, v in item.items() if k != 'secret_sha256'}, 'grant': f'COCOLO-GRANT:{exception_id}.{secret}'}


def exception_revoke(exception_id: str, *, now_ms: int | None = None) -> dict:
    folder = state_dir()
    if folder is None:
        raise EnforceError('there are no exceptions')
    lock = _locked(folder)
    try:
        policy = _policy(folder)
        for item in policy['exceptions']:
            if item['id'] == exception_id:
                if item['revoked_at_ms'] is None:
                    item['revoked_at_ms'] = int(time.time() * 1000) if now_ms is None else now_ms
                    _write_atomic(folder, guard.POLICY_NAME,
                                  (json.dumps(policy, indent=2, sort_keys=True) + '\n').encode())
                return {k: v for k, v in item.items() if k != 'secret_sha256'}
    finally:
        os.close(lock)
    raise EnforceError('no exception has that id')


def uses_by_exception(folder: Path) -> dict:
    raw = _read(folder / guard.USES_NAME, 16 << 20) or b''
    counts: dict = {}
    for line in raw.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get('exception'), str):
            counts.setdefault(record['exception'], []).append(record.get('at_ms'))
    return counts


def status(*, now_ms: int | None = None) -> dict:
    """Exceptions (never their secrets) with their uses, recent decisions and each host's enforcement level."""
    now = int(time.time() * 1000) if now_ms is None else now_ms
    folder = state_dir()
    report: dict = {'state': str(folder) if folder else None, 'offered': guard.ENFORCEMENT_OFFERED,
                    'hosts': {host: host_status(host, project_level=None) for host in guard.HOSTS}}
    if not guard.ENFORCEMENT_OFFERED:
        report['note'] = guard.NOT_OFFERED
    if folder is None:
        report['exceptions'] = []
        return report
    used = uses_by_exception(folder)
    report['exceptions'] = [
        {**{k: v for k, v in item.items() if k != 'secret_sha256'}, 'uses': len(used.get(item['id'], [])),
         'state': ('revoked' if item['revoked_at_ms'] is not None else 'expired' if now >= item['expires_at_ms']
                   else 'used up' if len(used.get(item['id'], [])) >= item['max_uses'] else 'active')}
        for item in _policy(folder)['exceptions']]
    counts: dict = {}
    raw = _read(folder / guard.LOG_NAME, 4 << 20) or b''
    for line in raw.splitlines():
        record = guard.parse_log_line(line)
        key = record['code'] if record else 'unreadable'
        counts[key] = counts.get(key, 0) + 1
    report['log'] = counts
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status', help='enforcement level per host, exceptions and recent decisions')
    commands.add_parser('install', help='install the guard files (not offered in 0.8.86)')
    add = commands.add_parser('exception-add', help='owner only: allow named launches (prints the grant once)')
    add.add_argument('--reason', required=True)
    add.add_argument('--end-condition', required=True)
    add.add_argument('--kinds', default=','.join(DEFAULT_KINDS))
    add.add_argument('--hours', type=float, default=24)
    add.add_argument('--uses', type=int, default=1)
    add.add_argument('--folder')
    add.add_argument('--owner')
    revoke = commands.add_parser('exception-revoke', help='owner only: end an exception now')
    revoke.add_argument('id')
    args = parser.parse_args(argv)
    try:
        if args.command == 'status':
            result = status()
        elif not guard.ENFORCEMENT_OFFERED and args.command in ('install', 'exception-add'):
            if args.command == 'exception-add':
                owner_terminal()  # an agent is still told it is the owner's tool
            print(guard.NOT_OFFERED, file=sys.stderr)  # D1067: one plain line, nothing written
            return 2
        elif args.command == 'install':
            result = install_guard(stable_interpreter(sys.executable))
        elif args.command == 'exception-add':
            result = exception_add(reason=args.reason, end_condition=args.end_condition,
                                   kinds=[kind for kind in args.kinds.split(',') if kind], hours=args.hours,
                                   uses=args.uses, folder_scope=args.folder, owner=args.owner)
        else:
            owner_terminal()
            result = exception_revoke(args.id)
    except EnforceError as exc:
        print(json.dumps({'refused': str(exc)}, indent=2))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
