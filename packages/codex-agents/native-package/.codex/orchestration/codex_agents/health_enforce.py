"""S53g EN-7: the health monitor's bypass alarm, from the orchestration guard's own records.

The guard (enforce_guard.py, installed by setup in `<state>/enforce/`) appends one line per refused launch, exception
use, sub-agent start and session start to `log.jsonl` (codes and digests only). This check reads the newest part of that
log and the old log beside it, and reports:

- an actual bypass: a sub-agent start (`bypass_subagent_start`), or a session that started inside another agent session
  and not from CoCoLo's runtime (`bypass_nested_session`, a shell-launched `claude -p` / `codex exec`), with no exception
  use within RECONCILE_MS before it that matches it: for a sub-agent, a use in the same session for an agent tool; for a
  nested session, a use by the same parent agent process for a launch of that host. Each use excuses one start. One
  finding per session;
- refused attempts in the last LOOKBACK_MS (`bypass_attempt_refused`, one finding with the count);
- degraded, never "no bypass": the guard is not installed (`enforcement_not_installed`), the interpreter its hooks name is
  gone (`enforcement_interpreter_missing`), the guard file is gone (`enforcement_guard_missing`) or not the one installed
  (`enforcement_guard_changed`), a project's guard hook was taken out of its settings (`enforcement_hooks_missing`) or
  hooks were turned off (`enforcement_hooks_disabled`), the log has lines it cannot read or cannot be read
  (`enforcement_log_unreadable`), or it holds fewer lines than the guard wrote (`enforcement_log_truncated`).

The log file is the store, so findings survive a collector restart. Reads only; standard library only; nothing at import.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path

from .enforce_guard import (INSTALL_NAME, LOG_NAME, NESTED_KINDS, OLD_LOG_NAME, SUBAGENT_KINDS, blocking_handler_present,
                            parse_log_line, read_seq)
from .health_monitor import Check, Finding

CHECK_NAME = 'enforcement'
FOLDER = 'enforce'
RECONCILE_MS = 120_000
LOOKBACK_MS = 24 * 3600 * 1000
MAX_READ_BYTES = 512 * 1024
MAX_GUARD_BYTES = 1 << 20
HOOK_RECORDS = 'hooks-*.json'
LOCAL_SETTINGS = ('.claude', 'settings.local.json')
GUARD_PRE = re.compile(r"/(guard-[0-9a-f]{16}\.py)' --host claude --event pre-tool-use --state '")
REFUSED = frozenset({'launch_refused', 'grant_invalid', 'input_invalid', 'guard_error', 'protected_path',
                     'owner_tool'})


def _tail(path: Path) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return b''
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None
        start = max(0, info.st_size - MAX_READ_BYTES)
        os.lseek(fd, start, os.SEEK_SET)
        data = os.read(fd, MAX_READ_BYTES)
    finally:
        os.close(fd)
    if start:
        data = data.split(b'\n', 1)[1] if b'\n' in data else b''
    return data


def _finding(subject, code, text):
    return Finding(CHECK_NAME, 'machine', subject, 'reported', code, text)


def bypass_findings(records, *, now_ms):
    """Findings for parsed log records (oldest first)."""
    findings, seen = [], set()
    uses = [record for record in records if record['code'] == 'exception_used']
    spent = set()
    attempts = 0
    for record in records:
        if now_ms - record['at_ms'] > LOOKBACK_MS:
            continue
        code = record['code']
        if code in REFUSED:
            attempts += 1
            continue
        if code not in ('subagent_start', 'nested_session'):
            continue
        excused = False
        for index, use in enumerate(uses):
            if index in spent or not 0 <= record['at_ms'] - use['at_ms'] <= RECONCILE_MS:
                continue
            if code == 'subagent_start':
                matches = use['session'] == record['session'] and use.get('kind') in SUBAGENT_KINDS | {None}
            else:
                matches = (use.get('parent') is not None and use.get('parent') == record.get('parent')
                           and use.get('kind') in NESTED_KINDS.get(record['host'], ()))
            if matches:
                spent.add(index)
                excused = True
                break
        key = (code, record['session'])
        if excused or key in seen:
            continue
        seen.add(key)
        if code == 'subagent_start':
            findings.append(_finding('session-' + record['session'], 'bypass_subagent_start',
                                     f'A {record["host"]} session started a sub-agent outside CoCoLo with no owner '
                                     'exception: read-only agent work must run through CoCoLo.'))
        else:
            findings.append(_finding('session-' + record['session'], 'bypass_nested_session',
                                     f'A {record["host"]} session was started inside another agent session, not by '
                                     'CoCoLo, with no owner exception: work is bypassing CoCoLo.'))
    if attempts:
        findings.append(_finding('guard', 'bypass_attempt_refused',
                                 f'The orchestration guard refused {attempts} agent launch(es) outside CoCoLo in the '
                                 'last 24 hours.'))
    return findings


class EnforcementCheck(Check):
    name = CHECK_NAME

    def __init__(self, state_root, *, clock=None):
        self.folder = Path(state_root) / FOLDER
        self.clock = clock or (lambda: int(time.time() * 1000))

    def run(self, context):
        now = self.clock() if context is None else context.now_ms
        install = _tail(self.folder / INSTALL_NAME)
        record = None
        if install:
            try:
                record = json.loads(install)
            except (ValueError, RecursionError):
                record = None
        if not isinstance(record, dict) or not isinstance(record.get('interpreter'), str) \
                or not isinstance(record.get('guard'), str):
            return [_finding('guard', 'enforcement_not_installed',
                             'The orchestration guard is not installed, so agent launches outside CoCoLo are not '
                             'refused or seen; run setup (Update the install).')]
        findings = []
        if not os.path.isfile(record['interpreter']):
            findings.append(_finding('guard', 'enforcement_interpreter_missing',
                                     'The Python the orchestration guard runs on is gone (an upgrade?), so every '
                                     'guarded call is refused; run setup again.'))
        findings += self._guard_file(record)
        findings += self._hooks(record)
        records, unreadable = [], 0
        lines = {}
        for name in (OLD_LOG_NAME, LOG_NAME):
            data = _tail(self.folder / name)
            if data is None:
                unreadable += 1
                continue
            lines[name] = _line_count(self.folder / name)
            for line in data.splitlines():
                if not line.strip():
                    continue
                parsed = parse_log_line(line)
                if parsed is None:
                    unreadable += 1
                else:
                    records.append(parsed)
        records.sort(key=lambda item: item['at_ms'])
        if unreadable:
            findings.append(_finding('guard', 'enforcement_log_unreadable',
                                     f'{unreadable} part(s) of the orchestration guard log could not be read, so a '
                                     'bypass may be hidden; the guard keeps refusing.'))
        seq = read_seq(str(self.folder))
        if seq == {} or (seq and (lines.get(LOG_NAME, 0) < seq['log']
                                  or lines.get(OLD_LOG_NAME, 0) < seq['old'])):
            findings.append(_finding('guard', 'enforcement_log_truncated',
                                     'The orchestration guard log holds fewer records than the guard wrote: it was '
                                     'truncated or edited, so a bypass may be hidden.'))
        return findings + bypass_findings(records, now_ms=now)

    def _guard_file(self, record):
        path = self.folder / os.path.basename(record['guard'])
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return [_finding('guard', 'enforcement_guard_missing',
                             'The orchestration guard file the hooks run is gone, so every guarded call is refused '
                             '(or, if hooks were changed too, nothing is guarded); run setup again.')]
        except OSError:
            data = None
        else:
            try:
                data = os.read(fd, MAX_GUARD_BYTES + 1) if stat.S_ISREG(os.fstat(fd).st_mode) else None
            finally:
                os.close(fd)
        if data is None or hashlib.sha256(data).hexdigest() != record.get('sha256'):
            return [_finding('guard', 'enforcement_guard_changed',
                             'The orchestration guard file is not the one setup installed, so its decisions cannot be '
                             'trusted; run setup again.')]
        return []

    def _hooks(self, record):
        """Each project setup put the guard in: its local Claude settings still hold the blocking hook, and no
        project or user setting turns hooks off."""
        findings = []
        user = _settings(Path(os.environ.get('HOME') or os.path.expanduser('~')) / '.claude' / 'settings.json')
        if isinstance(user, dict) and user.get('disableAllHooks') is True:
            findings.append(_finding('guard', 'enforcement_hooks_disabled',
                                     'Your user Claude settings turn all hooks off (disableAllHooks), so the '
                                     'orchestration guard does not run in any project.'))
        for path in sorted(self.folder.glob(HOOK_RECORDS)):
            owned = _settings(path)
            if not isinstance(owned, dict) or not isinstance(owned.get('project'), str) \
                    or not isinstance(owned.get('commands'), list):
                continue
            project = Path(owned['project'])
            if not project.is_dir():
                continue  # the project is gone: nothing runs there
            subject = 'project-' + hashlib.sha256(str(project).encode('utf-8', 'surrogateescape')).hexdigest()[:12]
            local = _settings(project.joinpath(*LOCAL_SETTINGS))
            commands = [command for command in owned['commands'] if isinstance(command, str)
                        and GUARD_PRE.search(command) and (self.folder / GUARD_PRE.search(command)[1]).is_file()]
            hooks = local.get('hooks') if isinstance(local, dict) else None
            if not commands or not any(blocking_handler_present(hooks, command) for command in commands):
                findings.append(_finding(subject, 'enforcement_hooks_missing',
                                         "A project's local Claude settings no longer hold the orchestration guard "
                                         'as a blocking hook for every tool; run setup for that project again.'))
                continue
            for name in ('settings.json', 'settings.local.json'):
                data = _settings(project / '.claude' / name)
                if isinstance(data, dict) and data.get('disableAllHooks') is True:
                    findings.append(_finding(subject, 'enforcement_hooks_disabled',
                                             f"A project's .claude/{name} turns all hooks off (disableAllHooks), so "
                                             'the orchestration guard does not run there.'))
                    break
        return findings


def _settings(path):
    """A small JSON file's value, None when absent or unreadable."""
    data = _tail(path)
    if not data:
        return None
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        return None


def _line_count(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return 0
    try:
        count = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                return count
            count += chunk.count(b'\n')
    finally:
        os.close(fd)


def register(monitor, state_root, **options):
    """Register the check; reads nothing until a pass runs it."""
    monitor.register(EnforcementCheck(state_root, **options))


def register_if_installed(monitor, state_root, **options):
    """The collector's wiring: registered when setup has made the guard's folder (one directory test, no read).

    Proposal for the owner (docs/requirements/s53g/assertions.md): register always, so a machine whose guard folder
    was deleted reports `enforcement_not_installed`; two existing tests pin the collector's exact check list."""
    if os.path.isdir(Path(state_root) / FOLDER):
        register(monitor, state_root, **options)
        return True
    return False
