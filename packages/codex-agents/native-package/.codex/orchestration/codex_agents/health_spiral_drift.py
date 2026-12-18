"""HM-S6 (S34): priority drift, one of the spiral signals (the 0.4.0 plan, HM-SPIRAL).

"The share of agent time off the top priority while it is unmerged is reported", and the plan's rule that no launch
goes without a step ID. This is a health monitor check (no model use, no ledger lock): it reads two durable
per-project records from a directory the caller names, so no plan path is built into the code and the plan
documents are never read:

- ``launches.jsonl``: one object per line,
  ``{"v":1,"launch_id":str,"step_id":str|null,"started_ms":int,"ended_ms":int|null}``.
  ``ended_ms`` null is a launch still running (counted up to now). A missing, null or empty ``step_id`` is a launch
  without a step ID.
- ``priority.json``: ``{"v":1,"steps":[{"id":str,"merged":bool}, ...]}`` in priority order, highest first. The top
  priority is the first step not yet merged.

Findings (all ``reported``): ``priority_drift`` (most of the window's agent time was off the top unmerged step),
``launch_without_step`` (how many launches in the window had no step ID) and ``drift_input_invalid`` (a record that
exists but cannot be trusted; never a guess). A missing record, an empty history, a merged top step or too little
agent time give nothing.

Reading is bounded (the newest 1 MiB of the history, 5000 rows, 256 KiB and 4096 steps for the priority record),
never follows a symlink and never raises. Nothing is read or written at import; the check reads when a pass runs it.
"""

from __future__ import annotations

from .immutable_import import snapshot, parse_json
import os
import re
from collections.abc import Sequence
from pathlib import Path

from .health_monitor import PROJECT_ID, Check, CheckContext, Finding

CHECK_NAME = 'priority_drift'
LAUNCHES_FILE = 'launches.jsonl'
PRIORITY_FILE = 'priority.json'

DEFAULT_WINDOW_MS = 24 * 3_600_000
DEFAULT_SHARE_LIMIT = 0.5  # "most": strictly more than half of the window's agent time is off the top step
DEFAULT_MIN_TOTAL_MS = 10 * 60_000  # less agent time than this cannot be drift

MAX_HISTORY_BYTES = 1 << 20
MAX_HISTORY_ROWS = 5000
MAX_ROW_BYTES = 2048
MAX_PRIORITY_BYTES = 256 * 1024
MAX_STEPS = 4096
MAX_MS = 4_000_000_000_000  # about the year 2096; anything later is not a clock reading
READ_CHUNK = 64 * 1024

LAUNCH_ID = re.compile(r'[A-Za-z0-9_.:-]{1,64}')
STEP_ID = re.compile(r'[A-Za-z][A-Za-z0-9._-]{0,31}')


class InputInvalid(Exception):
    """A record exists but is not a safe regular file or not valid; the reason is never shown."""


def _is_ms(value) -> bool:
    return type(value) is int and 0 <= value <= MAX_MS


class RecordsDirectory(int):
    """A pinned descriptor with its original absolute name for chain verification."""


def open_records_dir(path):
    """A descriptor for the records directory itself: opened without following a symlink as its last component, and
    owned by this user and not writable by anyone else. None when it does not exist. Records are then opened relative to
    this descriptor, so a directory swapped for a symlink (or another project's folder) after this point is not read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0))
    except FileNotFoundError:
        return None
    except OSError:
        raise InputInvalid from None
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise InputInvalid
    except BaseException:
        os.close(fd)
        raise
    pinned = RecordsDirectory(fd)
    pinned.path = Path(os.path.abspath(path))
    return pinned


def _read_bounded(dir_fd: RecordsDirectory, name: str, limit: int, *, tail: bool):
    """(bytes, cut): at most `limit` bytes of a regular file in the pinned directory, opened without following a
    symlink; `tail` keeps the end. A missing file is None."""
    try:
        data, info = snapshot(dir_fd.path / name, limit, tail=tail, with_info=True,
                              parent_fd=dir_fd, trim_tail=False)
        return data, info.st_size > limit
    except FileNotFoundError:
        # Only a missing leaf is optional. The pinned directory must still have
        # its original name, including when capture failed before opening it.
        try:
            named = os.stat(dir_fd.path, follow_symlinks=False)
            pinned = os.fstat(dir_fd)
        except OSError:
            raise InputInvalid from None
        if (named.st_dev, named.st_ino) != (pinned.st_dev, pinned.st_ino):
            raise InputInvalid
        return None
    except OSError:
        raise InputInvalid from None


def _launch_row(line: bytes):
    """One validated launch row, or None for anything malformed (skipped, never counted)."""
    if len(line) > MAX_ROW_BYTES:
        return None
    try:
        row = parse_json(line)
    except (ValueError, RecursionError):
        return None
    if type(row) is not dict or type(row.get('v')) is not int or row['v'] != 1 or 'ended_ms' not in row:
        return None
    launch_id, step, started, ended = row.get('launch_id'), row.get('step_id'), row.get('started_ms'), row.get('ended_ms')
    if type(launch_id) is not str or not LAUNCH_ID.fullmatch(launch_id):
        return None
    if step is not None and (type(step) is not str or (step != '' and not STEP_ID.fullmatch(step))):
        return None
    if not _is_ms(started) or (ended is not None and (not _is_ms(ended) or ended < started)):
        return None
    return {'launch_id': launch_id, 'step_id': step or None, 'started_ms': started, 'ended_ms': ended}


def _in_directory(path, dir_fd, reader):
    """Run reader(dir_fd, name) with the records directory pinned: the given descriptor, or the path's parent."""
    if dir_fd is not None:
        return reader(dir_fd, Path(path).name)
    parent = open_records_dir(Path(path).parent)
    if parent is None:
        return reader(None, None)
    try:
        return reader(parent, Path(path).name)
    finally:
        os.close(parent)


def read_launches(path, now_ms: int | None = None, *, dir_fd: int | None = None) -> list[dict]:
    """The valid launch rows in file order, from the newest bytes of the history. Missing file: []. Raises
    InputInvalid for a symlink, a non-regular file or an unreadable one. `now_ms` is accepted for symmetry."""
    got = _in_directory(path, dir_fd, lambda fd, name: None if fd is None else
                        _read_bounded(fd, name, MAX_HISTORY_BYTES, tail=True))
    if got is None:
        return []
    data, cut = got
    lines = data.split(b'\n')
    if cut:
        lines = lines[1:]  # the first line is probably cut in half: dropped, not guessed
    rows, seen = [], set()
    for line in lines[-MAX_HISTORY_ROWS:]:
        if not line.strip():
            continue
        row = _launch_row(line)
        if row is None or row['launch_id'] in seen:
            continue
        seen.add(row['launch_id'])
        rows.append(row)
    return rows


def read_priority(path, *, dir_fd: int | None = None):
    """The step list [(id, merged), ...] in priority order, or None when there is no record. Raises InputInvalid."""
    got = _in_directory(path, dir_fd, lambda fd, name: None if fd is None else
                        _read_bounded(fd, name, MAX_PRIORITY_BYTES, tail=False))
    if got is None:
        return None
    data, over = got
    if over:
        raise InputInvalid
    try:
        record = parse_json(data)
    except (ValueError, RecursionError):
        raise InputInvalid from None
    steps = record.get('steps') if type(record) is dict else None
    if type(record) is not dict or type(record.get('v')) is not int or record['v'] != 1 or type(steps) is not list or len(steps) > MAX_STEPS:
        raise InputInvalid
    result, seen = [], set()
    for item in steps:
        if type(item) is not dict:
            raise InputInvalid
        step, merged = item.get('id'), item.get('merged')
        if type(step) is not str or not STEP_ID.fullmatch(step) or type(merged) is not bool or step in seen:
            raise InputInvalid
        seen.add(step)
        result.append((step, merged))
    return result


def top_step(steps) -> str | None:
    """The highest-priority step not yet merged, or None (no record, or everything merged)."""
    return next((step for step, merged in steps or () if not merged), None)


def agent_time(rows, now_ms: int, window_ms: int):
    """[(row, ms)] for the launches with time inside [now - window, now]; a running launch counts up to now."""
    floor = now_ms - window_ms
    timed = []
    for row in rows:
        end = now_ms if row['ended_ms'] is None else min(row['ended_ms'], now_ms)
        ms = end - max(row['started_ms'], floor)
        if ms > 0:
            timed.append((row, ms))
    return timed


class PriorityDriftCheck(Check):
    """One per project: the name carries the project's id (priority_drift_<32 hex>) so a monitor can hold one for
    each project; with no project it is plain `priority_drift` (machine scope)."""

    def __init__(self, records_dir, project_id: str | None = None, *, window_ms: int = DEFAULT_WINDOW_MS,
                 share_limit: float = DEFAULT_SHARE_LIMIT, min_total_ms: int = DEFAULT_MIN_TOTAL_MS) -> None:
        if project_id is not None and not (type(project_id) is str and PROJECT_ID.fullmatch(project_id)):
            raise ValueError('project id')
        if not (type(window_ms) is int and window_ms > 0 and 0 <= share_limit < 1 and type(min_total_ms) is int
                and min_total_ms >= 0):
            raise ValueError('drift limits')
        self.name = CHECK_NAME if project_id is None else CHECK_NAME + '_' + project_id[len('prj_'):]
        self.dir = Path(records_dir)
        self.project_id = project_id
        self.window_ms, self.share_limit, self.min_total_ms = window_ms, share_limit, min_total_ms

    def _finding(self, subject: str, reason: str, text: str) -> Finding:
        return Finding(self.name, 'machine' if self.project_id is None else 'project', subject, 'reported', reason,
                       text, self.project_id)

    def run(self, context: CheckContext) -> Sequence[Finding]:
        found: list[Finding] = []
        rows, steps = [], None
        try:
            dir_fd = open_records_dir(self.dir)
        except InputInvalid:
            dir_fd = None
            found.append(self._finding('records', 'drift_input_invalid',
                                       'The records folder could not be read safely, so priority drift is not checked.'))
        if dir_fd is not None:
            try:
                try:
                    rows = read_launches(self.dir / LAUNCHES_FILE, dir_fd=dir_fd)
                except InputInvalid:
                    found.append(self._finding('launches', 'drift_input_invalid',
                                               'The launch history could not be read safely, so priority drift is not checked.'))
                try:
                    steps = read_priority(self.dir / PRIORITY_FILE, dir_fd=dir_fd)
                except InputInvalid:
                    found.append(self._finding('priority', 'drift_input_invalid',
                                               'The priority record could not be read safely, so priority drift is not checked.'))
            finally:
                os.close(dir_fd)
        timed = agent_time(rows, context.now_ms, self.window_ms)
        hours = self.window_ms / 3_600_000
        window = f'{hours:g} h'
        blank = sum(1 for row, _ in timed if row['step_id'] is None)
        if blank:
            found.append(self._finding(
                'launches', 'launch_without_step',
                f'{blank} launch{"" if blank == 1 else "es"} in the last {window} started without a step ID.'))
        top = top_step(steps)
        total = sum(ms for _, ms in timed)
        if top is not None and total >= max(self.min_total_ms, 1):
            off = sum(ms for row, ms in timed if row['step_id'] != top)
            if off > total * self.share_limit:
                found.append(self._finding(
                    top, 'priority_drift',
                    f'{round(100 * off / total)}% of the agent time in the last {window} was off {top}, '
                    f'the top step that is not merged yet.'))
        return found


def register(monitor, records_dir, project_id: str | None = None, **options) -> PriorityDriftCheck:
    """Wiring: health_spiral_drift.register(monitor, <the project's records directory>[, project id]). Registering
    reads nothing. Raises ValueError if the check is already registered."""
    check = PriorityDriftCheck(records_dir, project_id, **options)
    monitor.register(check)
    return check
