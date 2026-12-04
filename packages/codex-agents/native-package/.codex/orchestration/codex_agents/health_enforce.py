"""S53g EN-7: the health monitor's bypass alarm, from the orchestration guard's own records.

The guard (enforce_guard.py, installed by setup in `<state>/enforce/`) appends one line per refused launch, exception
use, sub-agent start and session start to `log.jsonl` (codes and digests only). This check reads the newest part of that
log and the old log beside it, and reports:

- an actual bypass: a sub-agent start (`bypass_subagent_start`), or a session that started inside another agent session
  and not from CoCoLo's runtime (`bypass_nested_session`, a shell-launched `claude -p` / `codex exec`), with no exception
  use within RECONCILE_MS before it (for a sub-agent: in the same session). One finding per session;
- refused attempts in the last LOOKBACK_MS (`bypass_attempt_refused`, one finding with the count);
- degraded, never "no bypass": the guard is not installed (`enforcement_not_installed`), the interpreter its hooks name is
  gone (`enforcement_interpreter_missing`), or the log has lines it cannot read or cannot be read
  (`enforcement_log_unreadable`).

The log file is the store, so findings survive a collector restart. Reads only; standard library only; nothing at import.
"""
from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

from .enforce_guard import INSTALL_NAME, LOG_NAME, OLD_LOG_NAME, parse_log_line
from .health_monitor import Check, Finding

CHECK_NAME = 'enforcement'
FOLDER = 'enforce'
RECONCILE_MS = 120_000
LOOKBACK_MS = 24 * 3600 * 1000
MAX_READ_BYTES = 512 * 1024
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
    uses = [(record['at_ms'], record['session']) for record in records if record['code'] == 'exception_used']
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
        same_session = code == 'subagent_start'
        excused = any(0 <= record['at_ms'] - at <= RECONCILE_MS and (not same_session or session == record['session'])
                      for at, session in uses)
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
        records, unreadable = [], 0
        for name in (OLD_LOG_NAME, LOG_NAME):
            data = _tail(self.folder / name)
            if data is None:
                unreadable += 1
                continue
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
        return findings + bypass_findings(records, now_ms=now)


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
