"""S35/S34b durable project evidence and owner settings, read only on explicit calls.

project.json is the owner/primary's versioned project record (priority order,
review history, run progress/results and plan usage). No plan filename is assumed.
The `orch record project` command publishes it and its priority.json projection.
`orch record settings` publishes per-project limits; omitted keys use defaults.
All writers share a pinned-directory lock and publish via fsync and rename.
"""
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import stat

from . import health_spiral_drift as drift

MAX_PROJECT_BYTES = 256 * 1024
MAX_SETTINGS_BYTES = 16 * 1024
MAX_REVIEWS = 256
MAX_RUNS = 256
DEFAULTS = dict(no_merge_ms=5_400_000, stall_ms=600_000, review_rounds=3,
                usage_warn_pct=70, usage_stop_pct=90, usage_max_age_ms=600_000,
                scope_growth_ratio=1.0, drift_window_ms=drift.DEFAULT_WINDOW_MS,
                drift_share_limit=drift.DEFAULT_SHARE_LIMIT,
                drift_min_total_ms=drift.DEFAULT_MIN_TOTAL_MS)


def _version(record):
    return type(record) is dict and type(record.get('v')) is int and record['v'] == 1


def _identifier(value):
    return type(value) is str and drift.LAUNCH_ID.fullmatch(value) is not None


def _number(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


def settings(overrides):
    if type(overrides) is not dict or overrides.keys() - DEFAULTS.keys():
        raise ValueError('spiral settings')
    result = dict(DEFAULTS, **overrides)
    for key in ('no_merge_ms', 'stall_ms', 'review_rounds', 'usage_max_age_ms', 'drift_window_ms'):
        if type(result[key]) is not int or not 0 < result[key] <= drift.MAX_MS:
            raise ValueError('spiral positive limit')
    if (not all(_number(result[k]) for k in ('usage_warn_pct', 'usage_stop_pct',
                                             'scope_growth_ratio', 'drift_share_limit'))
            or not 0 <= result['usage_warn_pct'] < result['usage_stop_pct'] <= 100
            or result['scope_growth_ratio'] < 1 or not 0 <= result['drift_share_limit'] < 1
            or type(result['drift_min_total_ms']) is not int or result['drift_min_total_ms'] < 0):
        raise ValueError('spiral numeric limit')
    return result


def validate_project(record):
    if (not _version(record) or set(record) != {'v', 'steps', 'reviews', 'runs', 'last_merge_ms', 'usage'}
            or type(record['steps']) is not list or len(record['steps']) > drift.MAX_STEPS
            or type(record['reviews']) is not list or len(record['reviews']) > MAX_REVIEWS
            or type(record['runs']) is not list or len(record['runs']) > MAX_RUNS
            or record['last_merge_ms'] is not None and not drift._is_ms(record['last_merge_ms'])):
        raise ValueError('spiral project')
    seen = set()
    for step in record['steps']:
        if (type(step) is not dict or set(step) != {'id', 'merged'} or type(step['id']) is not str
                or not drift.STEP_ID.fullmatch(step['id']) or type(step['merged']) is not bool or step['id'] in seen):
            raise ValueError('spiral priority step')
        seen.add(step['id'])
    rounds = {}
    for row in record['reviews']:
        if (type(row) is not dict
                or set(row) != {'branch', 'round', 'severity', 'requirements', 'diff_lines', 'fix_round', 'merged'}
                or not _identifier(row['branch']) or not drift._is_ms(row['round']) or row['round'] < 1
                or type(row['severity']) is not int or not 0 <= row['severity'] <= 4
                or any(not drift._is_ms(row[k]) for k in ('requirements', 'diff_lines'))
                or any(type(row[k]) is not bool for k in ('fix_round', 'merged'))
                or row['round'] <= rounds.get(row['branch'], 0)):
            raise ValueError('spiral review')
        rounds[row['branch']] = row['round']
    seen = set()
    for row in record['runs']:
        if (type(row) is not dict or set(row) != {'id', 'last_step', 'last_step_ms', 'closed', 'worker_result',
                                                  'verifier_result', 'refusal', 'waiting_queue'}
                or not _identifier(row['id']) or not _identifier(row['last_step'])
                or not drift._is_ms(row['last_step_ms']) or row['id'] in seen
                or any(type(row[k]) is not bool for k in ('closed', 'worker_result', 'verifier_result'))
                or any(row[k] is not None and not _identifier(row[k]) for k in ('refusal', 'waiting_queue'))):
            raise ValueError('spiral run')
        seen.add(row['id'])
    usage = record['usage']
    if usage is not None and (type(usage) is not dict or set(usage) != {'used_pct', 'checked_ms', 'handoff_planned'}
                              or not _number(usage['used_pct']) or not 0 <= usage['used_pct'] <= 100
                              or not drift._is_ms(usage['checked_ms']) or type(usage['handoff_planned']) is not bool):
        raise ValueError('spiral usage')
    return record


def _read(fd, name, limit):
    got = drift._read_bounded(fd, name, limit, tail=False)
    if got is None:
        return None
    data, over = got
    if over:
        raise ValueError('spiral record size')
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise ValueError('spiral record JSON') from None


def _from_directory(directory, reader):
    fd = drift.open_records_dir(directory)
    if fd is None:
        return None
    try:
        return reader(fd)
    finally:
        os.close(fd)


def read_project(directory, *, dir_fd=None):
    def read(fd):
        record = _read(fd, 'project.json', MAX_PROJECT_BYTES)
        return None if record is None else validate_project(record)
    return read(dir_fd) if dir_fd is not None else _from_directory(directory, read)


def read_settings(directory, *, dir_fd=None):
    def read(fd):
        record = _read(fd, 'spiral-settings.json', MAX_SETTINGS_BYTES)
        if record is None:
            return settings({})
        if not _version(record) or set(record) != {'v', 'limits'}:
            raise ValueError('spiral settings version')
        return settings(record['limits'])
    return (read(dir_fd) if dir_fd is not None else _from_directory(directory, read)) or settings({})


def read_launches(directory, *, dir_fd=None):
    """Keep the closed S34 shape, adding only the explicit usage-check flag."""
    def read(fd):
        got = drift._read_bounded(fd, 'launches.jsonl', drift.MAX_HISTORY_BYTES, tail=True)
        if got is None:
            return []
        data, cut = got
        lines = data.splitlines()
        if cut:
            lines = lines[1:]
        rows, seen = [], set()
        for line in lines[-drift.MAX_HISTORY_ROWS:]:
            row = drift._launch_row(line)
            if row is None or row['launch_id'] in seen:
                continue
            raw = json.loads(line)
            row['usage_checked'] = raw.get('usage_checked') is True
            rows.append(row)
            seen.add(row['launch_id'])
        return rows
    return (read(dir_fd) if dir_fd is not None else _from_directory(directory, read)) or []


@contextmanager
def _writer(directory):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = drift.open_records_dir(directory)
    if fd is None:
        raise drift.InputInvalid
    lock = None
    try:
        lock = os.open('.spiral.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                       0o600, dir_fd=fd)
        info = os.fstat(lock)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError('spiral record lock')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        if lock is not None:
            os.close(lock)
        os.close(fd)


def _publish(fd, name, data, limit):
    payload = (data if type(data) is str else json.dumps(data, allow_nan=False)).encode()
    if len(payload) > limit:
        raise ValueError('spiral record size')
    # Refuse an unsafe destination even though rename itself would not follow it.
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError('spiral record target')
    temp = '.spiral-' + os.urandom(12).hex() + '.tmp'
    out = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(out, 'wb') as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temp, dir_fd=fd)
        except FileNotFoundError:
            pass


def write_project(directory, record):
    validate_project(record)
    with _writer(directory) as fd:
        _publish(fd, 'project.json', record, MAX_PROJECT_BYTES)
        _publish(fd, 'priority.json', dict(v=1, steps=record['steps']), drift.MAX_PRIORITY_BYTES)


def sync_priority(directory):
    """Repair a projection after a crash between the two durable publications."""
    with _writer(directory) as fd:
        record = read_project(directory, dir_fd=fd)
        if record is not None:
            expected = [(s['id'], s['merged']) for s in record['steps']]
            if drift.read_priority(Path(directory) / 'priority.json', dir_fd=fd) != expected:
                _publish(fd, 'priority.json', dict(v=1, steps=record['steps']), drift.MAX_PRIORITY_BYTES)


def write_settings(directory, overrides):
    limits = settings(overrides)
    with _writer(directory) as fd:
        _publish(fd, 'spiral-settings.json', dict(v=1, limits=limits), MAX_SETTINGS_BYTES)


def write_launch(directory, *, launch_id, step_id, started_ms, ended_ms=None, usage_checked=False):
    record = dict(v=1, launch_id=launch_id, step_id=step_id, started_ms=started_ms,
                  ended_ms=ended_ms, usage_checked=usage_checked)
    if drift._launch_row(json.dumps(record).encode()) is None or type(usage_checked) is not bool:
        raise ValueError('spiral launch')
    with _writer(directory) as fd:
        rows = read_launches(directory, dir_fd=fd)
        prior = next((r for r in rows if r['launch_id'] == launch_id), None)
        if prior is not None:
            if any(prior[k] != record[k] for k in ('step_id', 'started_ms', 'usage_checked')):
                raise ValueError('spiral launch identity')
            if prior['ended_ms'] is not None and prior['ended_ms'] != ended_ms:
                raise ValueError('spiral launch already ended')
            rows[rows.index(prior)] = record
        else:
            rows.append(record)
        def encoded():
            return ''.join(json.dumps(dict(r, v=1)) + '\n' for r in rows)
        text = encoded()
        # Retire the oldest completed intervals first. Live intervals are never silently lost.
        while len(rows) > drift.MAX_HISTORY_ROWS or len(text.encode()) > drift.MAX_HISTORY_BYTES:
            closed = next((r for r in rows if r['ended_ms'] is not None), None)
            if closed is None:
                raise ValueError('spiral live launch capacity')
            rows.remove(closed)
            text = encoded()
        _publish(fd, 'launches.jsonl', text, drift.MAX_HISTORY_BYTES)


def note_usage(directory, reading, now_ms):
    """Project the runner's normalized plan reading; missing usage remains unknown."""
    usage = None
    if type(reading) is dict:
        values = []
        for key in ('primary', 'secondary'):
            window = reading.get(key)
            if type(window) is not dict:
                continue
            value, reset = window.get('used_percent'), window.get('resets_at')
            if (_number(value) and 0 <= value <= 100
                    and (not _number(reset) or reset * 1000 > now_ms)):
                values.append(value)
        observed = reading.get('observed')
        if values and _number(observed) and 0 <= observed <= drift.MAX_MS / 1000:
            usage = dict(used_pct=max(values), checked_ms=int(observed * 1000), handoff_planned=False)
    with _writer(directory) as fd:
        project = read_project(directory, dir_fd=fd) or dict(v=1, steps=[], reviews=[], runs=[],
                                                            last_merge_ms=None, usage=None)
        if usage and project['usage']:
            usage['handoff_planned'] = project['usage']['handoff_planned']
        project['usage'] = usage
        validate_project(project)
        _publish(fd, 'project.json', project, MAX_PROJECT_BYTES)


def usage_checked(record, limits, now_ms):
    usage = record and record['usage']
    return bool(usage and 0 <= now_ms - usage['checked_ms'] <= limits['usage_max_age_ms'])


def launch_block(directory, now_ms):
    """A bad settings/source record fails closed; absent usage is recorded as unchecked."""
    try:
        record, limits = read_project(directory), read_settings(directory)
        if record and record['usage'] and record['usage']['used_pct'] >= limits['usage_stop_pct']:
            return 'USAGE LIMIT'
    except (OSError, ValueError, drift.InputInvalid):
        return 'USAGE LIMIT: project settings or usage could not be read safely'
    return None
