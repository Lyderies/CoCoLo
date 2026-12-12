"""S35/S34b durable project evidence, read only on explicit calls (decision 641).

Files in a project's `.orch/records` (all owner-only, published via fsync and rename under one lock):
- project.json: the owner/primary's versioned snapshot (priority order, published reviews, runs and merge time,
  an optional release branch). It is one input, never the only one: the check also reads CoCoLo's own records.
- usage.json: plan usage per provider, written by the runner from its readings and merged from snapshots, the
  newer reading always winning. An unknown reading never clears a known value (HIGH-2).
- launches.jsonl: S34's launch intervals, with the provider, the runner's pid and the launch's usage check.
- reviews.jsonl: one row per review round the CoCoLo review command ran (step, time, highest severity).
Limits are not stored here: they are the user's, in the shared user-settings.json (`user_settings`).
No plan filename is assumed and nothing is read or written at import.

A3-USAGE-SEAL (audit A3 HIGH): usage.json lives in the editable project tree, so when the caller names the account
state folder (`seal_root`, the runner's --state-root) the record is sealed: an HMAC under a key kept in
`<seal_root>/usage-seal/` (outside the project), bound to this records folder, with a generation number that is
also retained there. A sealed reader refuses (ValueError, so `launch_block` answers 'stop') an edited record, a
record from another project, an older generation put back, a removed record, or an unsealed record once one was
sealed. A 0.8.85 record (no seal) still reads until the first sealed write. Repair after a lost key: remove
usage.json and the project's generation file together (every provider is then 'unknown', the cautious rule).
B0886R1-SEAL (crash safety): a sealed write first retains the new record as pending in the generation file, then
publishes usage.json, then commits the generation. While a pending record is retained it is the current record,
whatever the project tree holds (an interruption at any point never lets an older, removed or unsealed record
authorise a launch), and the next sealed writer completes the publication.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import time

from . import health_spiral_drift as drift
from . import user_settings

MAX_PROJECT_BYTES = 256 * 1024
MAX_USAGE_BYTES = 16 * 1024
MAX_REVIEWS = 256
MAX_RUNS = 256
MAX_PROVIDERS = 16
MAX_REVIEW_ROWS = 512
MAX_REVIEW_BYTES = 128 * 1024
MAX_STATE_BYTES = 64 * 1024
MAX_SWEPT = 64
MAX_SEVERITY_TEXT = 64 * 1024
# MED-1: a writer waits this long for the lock (in short steps), then gives up with LockBusy.
LOCK_WAIT_SECONDS = 2.0
LOCK_STEP_SECONDS = 0.01
# SW-14 (decision 641 HIGH-2): a provider whose usage is unknown runs at most this many launches at once.
UNKNOWN_USAGE_MAX_LIVE = 2
# A3X3-1: a usage reading dated more than this after the caller's clock is refused; a stored one never outranks a
# genuine reading and reads as unknown (stop at the stop percentage).
USAGE_CLOCK_SKEW_MS = 60_000
PROVIDER = re.compile(r'[a-z][a-z0-9_-]{0,31}')
BRANCH = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,127}')
SEVERITY_WORDS = re.compile(r'\b(CRITICAL|HIGH|MEDIUM|MED|LOW)\b')
SEVERITY_LEVELS = {'LOW': 1, 'MED': 2, 'MEDIUM': 2, 'HIGH': 3, 'CRITICAL': 4}
TEMPORARY = re.compile(r'\.spiral-[0-9a-f]{24}\.tmp')
SEAL_FOLDER = 'usage-seal'
SEAL_KEY = 'usage.key'
MAX_GENERATION = 2 ** 53
_HEX64 = re.compile(r'[0-9a-f]{64}')


class LockBusy(BlockingIOError):
    """The records lock stayed held for the whole bounded wait; nothing was written."""


def limits(settings=None):
    """The limits in force, from the shared user settings (defaults when none are given)."""
    s = settings if settings is not None else user_settings.UserSettings()
    return dict(no_merge_ms=s.no_merge_warning_ms, stall_ms=s.run_stall_ms, review_rounds=s.review_round_limit,
                usage_warn_pct=s.usage_warning_percent, usage_stop_pct=s.usage_stop_percent,
                usage_max_age_ms=s.usage_check_max_age_ms, scope_growth_ratio=s.scope_growth_percent / 100,
                drift_window_ms=s.drift_window_ms, drift_share_limit=s.drift_share_percent / 100,
                drift_min_total_ms=s.drift_min_total_ms)


DEFAULTS = limits()


def _version(record):
    return type(record) is dict and type(record.get('v')) is int and record['v'] == 1


def _identifier(value):
    return type(value) is str and drift.LAUNCH_ID.fullmatch(value) is not None


def _provider(value):
    return type(value) is str and PROVIDER.fullmatch(value) is not None


def _number(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


def _percent(value):
    return _number(value) and 0 <= value <= 100


def branch_name(value):
    return (type(value) is str and BRANCH.fullmatch(value) is not None and '..' not in value
            and '//' not in value and not value.endswith(('/', '.lock', '.')) and '/.' not in value)


def validate_project(record):
    keys = {'v', 'steps', 'reviews', 'runs', 'last_merge_ms', 'usage'}
    if (not _version(record) or not keys <= set(record) <= keys | {'release_branch'}
            or 'release_branch' in record and not branch_name(record['release_branch'])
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
    if usage is not None and (type(usage) is not dict or len(usage) > MAX_PROVIDERS or any(
            not _provider(name) or type(entry) is not dict
            or set(entry) != {'used_pct', 'checked_ms', 'handoff_planned'} or not _percent(entry['used_pct'])
            or not drift._is_ms(entry['checked_ms']) or type(entry['handoff_planned']) is not bool
            for name, entry in usage.items())):
        raise ValueError('spiral usage')
    return record


def _future(checked_ms, now_ms):
    """A3X3-1: whether a reading's time is beyond the caller's clock plus the allowed skew."""
    return checked_ms is not None and checked_ms > now_ms + USAGE_CLOCK_SKEW_MS


def _usage_entry(entry):
    return (type(entry) is dict and set(entry) == {'used_pct', 'checked_ms', 'handoff_planned', 'resets_ms',
                                                   'unknown_ms'}
            and (entry['used_pct'] is None and entry['checked_ms'] is None
                 or _percent(entry['used_pct']) and drift._is_ms(entry['checked_ms']))
            and type(entry['handoff_planned']) is bool
            and all(entry[k] is None or drift._is_ms(entry[k]) for k in ('resets_ms', 'unknown_ms')))


def _read(fd, name, limit):
    got = drift._read_bounded(fd, name, limit, tail=False)
    if got is None:
        return None
    data, over = got
    if over:
        raise ValueError('spiral record size')
    try:
        return drift.parse_json(data)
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


def _reading(directory, dir_fd, reader):
    return reader(dir_fd) if dir_fd is not None else _from_directory(directory, reader)


def read_project(directory, *, dir_fd=None):
    def read(fd):
        record = _read(fd, 'project.json', MAX_PROJECT_BYTES)
        return None if record is None else validate_project(record)
    return _reading(directory, dir_fd, read)


def _usage_record(fd):
    """(providers, seal) from usage.json; (None, None) when there is none. The seal is optional (A3-USAGE-SEAL)."""
    record = _read(fd, 'usage.json', MAX_USAGE_BYTES)
    if record is None:
        return None, None
    keys = set(record) if type(record) is dict else set()
    providers = record.get('providers') if _version(record) and keys in ({'v', 'providers'},
                                                                         {'v', 'providers', 'seal'}) else None
    return _checked_providers(providers), record.get('seal')


def _checked_providers(providers):
    if (type(providers) is not dict or len(providers) > MAX_PROVIDERS
            or any(not _provider(k) or not _usage_entry(v) for k, v in providers.items())):
        raise ValueError('spiral usage record')
    return providers


def _seal_folder(seal_root, create):
    folder = Path(seal_root) / SEAL_FOLDER
    if create:
        Path(seal_root).mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.mkdir(folder, 0o700)
        except FileExistsError:
            pass
    try:
        info = os.lstat(folder)
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError('usage seal folder')
    return folder


def _private_bytes(path, limit):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError:
        raise ValueError('usage seal file') from None
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077
                or info.st_size > limit):
            raise ValueError('usage seal file')
        return stream.read(limit + 1)


def _seal_key(folder, create):
    path = folder / SEAL_KEY
    if create:
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(secrets.token_bytes(32))
                stream.flush()
                os.fsync(stream.fileno())
    key = _private_bytes(path, 32)
    if key is not None and len(key) != 32:
        raise ValueError('usage seal key')
    return key


def _project_tag(directory):
    return hashlib.sha256(os.path.realpath(directory).encode('utf-8', 'surrogateescape')).hexdigest()


def _generation_name(tag):
    return 'gen-' + tag + '.json'


def _retained(folder, tag):
    """(committed generation or None, pending record or None) kept outside the project (B0886R1-SEAL)."""
    if folder is None:
        return None, None
    raw = _private_bytes(folder / _generation_name(tag), MAX_USAGE_BYTES + 512)
    if raw is None:
        return None, None
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError('usage seal generation') from None
    keys = set(value) if type(value) is dict else set()
    generation = value.get('g') if keys else None
    pending = keys == {'v', 'g', 'pending'}
    # One range check; with a pending record the committed generation leaves room for its + 1.
    if type(generation) is not int or not 0 <= generation <= MAX_GENERATION - (1 if pending else 0):
        raise ValueError('usage seal generation')
    if keys == {'v', 'g'} and value['v'] in (1, 2) and generation > 0:
        return generation, None  # committed (v1: a write finished before B0886R1-SEAL)
    if pending and value['v'] == 2:
        return generation, value['pending']
    raise ValueError('usage seal generation')


def _write_generation(folder, tag, value):
    """Durably replace the project's generation file (fsync of the file and of the seal folder)."""
    temp = folder / ('.gen-' + secrets.token_hex(8) + '.tmp')
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, folder / _generation_name(tag))
        directory = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


def _mac(key, providers, generation, tag):
    """Over every launch-authorising field; the hand-off plan (a health note only, the snapshot's own fact) is not."""
    authorising = {name: {k: v for k, v in entry.items() if k != 'handoff_planned'}
                   for name, entry in providers.items()}
    body = json.dumps(dict(v=1, providers=authorising, g=generation, project=tag), sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def _check_seal(key, providers, seal, tag):
    if (key is None or type(seal) is not dict or set(seal) != {'g', 'project', 'mac'}
            or type(seal['g']) is not int or not 0 < seal['g'] <= MAX_GENERATION
            or type(seal['project']) is not str or seal['project'] != tag
            or type(seal['mac']) is not str or _HEX64.fullmatch(seal['mac']) is None
            or not hmac.compare_digest(seal['mac'], _mac(key, providers, seal['g'], tag))):
        raise ValueError('spiral usage record seal')


def _verified(directory, providers, seal, seal_root):
    """(providers, generation) of the current record when the seal holds (generation 0: no sealed record yet), else
    ValueError (fail closed). A retained pending record (an interrupted sealed write) is the current record."""
    folder = _seal_folder(seal_root, False)
    tag = _project_tag(directory)
    committed, pending = _retained(folder, tag)
    if pending is not None:
        if type(pending) is not dict or set(pending) != {'v', 'providers', 'seal'} or pending['v'] != 1:
            raise ValueError('usage seal pending record')
        retained_providers = _checked_providers(pending['providers'])
        _check_seal(_seal_key(folder, False), retained_providers, pending['seal'], tag)
        if pending['seal']['g'] != committed + 1:
            raise ValueError('usage seal pending record')
        return retained_providers, committed + 1
    if committed is None:
        if seal is not None:
            raise ValueError('spiral usage record sealed without its retained generation')
        return providers or {}, 0  # none yet, or a 0.8.85 record: read until the first sealed write
    if providers is None:
        raise ValueError('spiral usage record removed after it was sealed')
    if seal is None:
        raise ValueError('spiral usage record is no longer sealed')
    _check_seal(_seal_key(folder, False), providers, seal, tag)
    if seal['g'] != committed:
        raise ValueError('spiral usage record replayed')
    return providers, committed


def read_usage(directory, *, dir_fd=None, seal_root=None):
    """{provider: {used_pct, checked_ms, handoff_planned, resets_ms, unknown_ms}}; {} when none is recorded.
    With `seal_root` the record must carry a valid, current seal (A3-USAGE-SEAL), else ValueError."""
    def read(fd):
        providers, seal = _usage_record(fd)
        if seal_root is not None:
            providers = _verified(directory, providers, seal, seal_root)[0]
        return providers or {}
    return _reading(directory, dir_fd, read) or {}


def _sealed_usage(directory, fd, seal_root):
    """For a writer under the lock: (providers, generation, seal) of the current record."""
    providers, seal = _usage_record(fd)
    if seal_root is None:
        return providers or {}, 0, seal
    providers, generation = _verified(directory, providers, seal, seal_root)
    return dict(providers), generation, seal


def _rows(fd, name, limit, row_limit, parse):
    got = drift._read_bounded(fd, name, limit, tail=True)
    if got is None:
        return []
    data, cut = got
    lines = data.splitlines()
    if cut:
        lines = lines[1:]
    rows = []
    for line in lines[-row_limit:]:
        row = parse(line)
        if row is not None:
            rows.append(row)
    return rows


def read_launches(directory, *, dir_fd=None):
    """The closed S34 shape, plus the launch's usage check, provider and runner pid.

    A3X4-1: a retained row that is malformed, carries an invalid optional field or repeats a launch id is
    corruption: the whole history is refused (as the review reader), so the spiral health check reports it and
    write_launch / close_orphans never rewrite it away. Rows before the optional fields read with their defaults;
    the bounded tail (a cut first line, the oldest rows past the row cap) is intentional truncation."""
    def read(fd):
        seen = set()

        def parse(line):
            row = drift._launch_row(line)
            if row is None or row['launch_id'] in seen:
                raise ValueError('spiral launch history corrupt')
            raw = json.loads(line)
            checked, provider, pid = raw.get('usage_checked', False), raw.get('provider'), raw.get('runner_pid')
            if (type(checked) is not bool or provider is not None and not _provider(provider)
                    or pid is not None and (type(pid) is not int or not 0 < pid < 1 << 31)):
                raise ValueError('spiral launch history corrupt')
            row.update(usage_checked=checked, provider=provider, runner_pid=pid)
            seen.add(row['launch_id'])
            return row
        return _rows(fd, 'launches.jsonl', drift.MAX_HISTORY_BYTES, drift.MAX_HISTORY_ROWS, parse)
    return _reading(directory, dir_fd, read) or []


def _review_row(line):
    if len(line) > drift.MAX_ROW_BYTES:
        return None
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if (not _version(row) or set(row) != {'v', 'review_id', 'step_id', 'ended_ms', 'severity'}
            or not _identifier(row['review_id']) or not drift._is_ms(row['ended_ms'])
            or row['step_id'] is not None and (type(row['step_id']) is not str
                                               or not drift.STEP_ID.fullmatch(row['step_id']))
            or type(row['severity']) is not int or not 0 <= row['severity'] <= 4):
        return None
    return {k: row[k] for k in ('review_id', 'step_id', 'ended_ms', 'severity')}


def _strict_review_row(line):
    """A3-REVIEW-CORRUPT: a retained review row that is malformed or of an unknown version is corruption: the whole
    history is refused (the health check reports it as spiral_input_invalid) and write_review never rewrites it."""
    row = _review_row(line)
    if row is None:
        raise ValueError('spiral review history corrupt')
    return row


def read_reviews(directory, *, dir_fd=None):
    def read(fd):
        return _rows(fd, 'reviews.jsonl', MAX_REVIEW_BYTES, MAX_REVIEW_ROWS, _strict_review_row)
    return _reading(directory, dir_fd, read) or []


def read_runner_state(directory, *, dir_fd=None):
    """(updated_ms, step) of the runner records' state.json (the primary's recorded steps); None only when there is
    none. A3X4-1: a corrupt state.json (unreadable JSON, not an object, no usable `updated` time) raises."""
    from datetime import datetime

    def read(fd):
        record = _read(fd, 'state.json', MAX_STATE_BYTES)
        if record is None:
            return None
        if type(record) is not dict or type(record.get('updated')) is not str:
            raise ValueError('spiral runner state corrupt')
        try:
            updated = int(datetime.fromisoformat(record['updated'][:32]).timestamp() * 1000)
        except (ValueError, OverflowError, OSError):
            raise ValueError('spiral runner state corrupt') from None
        step = record.get('step')
        return updated, step if type(step) is str and drift.STEP_ID.fullmatch(step) else None
    return _reading(directory, dir_fd, read)


def _sweep(fd):
    """LOW-4: remove what a crashed writer left (only this module's own temporary names, under the lock)."""
    removed = 0
    for name in os.listdir(fd):
        if removed >= MAX_SWEPT:
            break
        if TEMPORARY.fullmatch(name):
            try:
                os.unlink(name, dir_fd=fd)
                removed += 1
            except FileNotFoundError:
                pass


@contextmanager
def _writer(directory, wait_s=LOCK_WAIT_SECONDS):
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
        give_up = time.monotonic() + max(0.0, wait_s)
        while True:  # MED-1: a bounded wait in short steps, never a failure on the first contention
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= give_up:
                    raise LockBusy('spiral records lock is busy') from None
                time.sleep(LOCK_STEP_SECONDS)
        _sweep(fd)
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


def _publish_usage(fd, providers, directory=None, seal_root=None, generation=0):
    if seal_root is None:
        _publish(fd, 'usage.json', dict(v=1, providers=providers), MAX_USAGE_BYTES)
        return
    folder = _seal_folder(seal_root, True)
    key = _seal_key(folder, True)
    tag, new = _project_tag(directory), generation + 1
    record = dict(v=1, providers=providers, seal=dict(g=new, project=tag, mac=_mac(key, providers, new, tag)))
    if len(json.dumps(record, allow_nan=False).encode()) > MAX_USAGE_BYTES:
        raise ValueError('spiral record size')
    # B0886R1-SEAL: retained as pending outside the project first, so an interruption at any later point leaves
    # this record current; then published; then the generation is committed.
    _write_generation(folder, tag, dict(v=2, g=generation, pending=record))
    _publish(fd, 'usage.json', record, MAX_USAGE_BYTES)
    _write_generation(folder, tag, dict(v=2, g=new))


def _room(providers, name):
    """A new provider entry past MAX_PROVIDERS retires the entry read longest ago (never a lifetime cap)."""
    while name not in providers and len(providers) >= MAX_PROVIDERS:
        oldest = min(providers, key=lambda k: max(providers[k]['checked_ms'] or 0, providers[k]['unknown_ms'] or 0))
        del providers[oldest]


def _empty_usage():
    return dict(used_pct=None, checked_ms=None, handoff_planned=False, resets_ms=None, unknown_ms=None)


def write_project(directory, record, *, seal_root=None, now_ms=None):
    """Publish a snapshot. Its usage entries merge into usage.json: a reading older than the one recorded
    never replaces it (HIGH-2); the hand-off plan is the snapshot's own fact and is always taken.
    A3-USAGE-SEAL: a sealed usage record takes a snapshot's readings only with the seal (`seal_root`), and then a
    snapshot can raise a provider's usage but never lower it; without the seal only the hand-off plan is taken.
    A3X3-1: with the caller's clock (`now_ms`; the runner's `record project`, the only product writer, passes the
    real clock) a reading dated beyond now + USAGE_CLOCK_SKEW_MS is refused, and a recorded one that is never
    outranks a current reading. Without `now_ms` (library fixtures with a fixed clock) no reading is refused here;
    usage_state and note_usage still keep such an entry from freezing later readings."""
    validate_project(record)
    with _writer(directory) as fd:
        _publish(fd, 'project.json', record, MAX_PROJECT_BYTES)
        _publish(fd, 'priority.json', dict(v=1, steps=record['steps']), drift.MAX_PRIORITY_BYTES)
        if record['usage']:
            providers, generation, seal = _sealed_usage(directory, fd, seal_root)
            if seal_root is not None and generation == 0:
                # V4 (b0886r1): a snapshot never starts the seal. Only the runner seals, with its own --state-root,
                # so a snapshot naming another state root cannot seal under a key the runner does not hold (which
                # would stop every launch); once sealed, another root fails verification here and nothing is written.
                seal_root = None
            if seal is not None and seal_root is None:
                # Without the seal only the hand-off plan of providers already recorded changes (it is not sealed).
                for name, given in record['usage'].items():
                    if name in providers:
                        providers[name]['handoff_planned'] = given['handoff_planned']
                _publish(fd, 'usage.json', dict(v=1, providers=providers, seal=seal), MAX_USAGE_BYTES)
                return
            for name, given in record['usage'].items():
                _room(providers, name)
                entry = providers.get(name) or _empty_usage()
                entry['handoff_planned'] = given['handoff_planned']
                if now_ms is not None and _future(given['checked_ms'], now_ms):
                    providers[name] = entry
                    continue
                stale = now_ms is not None and _future(entry['checked_ms'], now_ms)
                if entry['checked_ms'] is None or (given['checked_ms'] > entry['checked_ms'] or stale) and (
                        seal_root is None or given['used_pct'] >= entry['used_pct']):
                    entry.update(used_pct=given['used_pct'], checked_ms=given['checked_ms'], resets_ms=None)
                providers[name] = entry
            _publish_usage(fd, providers, directory, seal_root, generation)


def sync_priority(directory, wait_s=LOCK_WAIT_SECONDS):
    """Repair a projection after a crash between the two durable publications (False: the lock stayed busy)."""
    try:
        with _writer(directory, wait_s) as fd:
            record = read_project(directory, dir_fd=fd)
            if record is not None:
                expected = [(s['id'], s['merged']) for s in record['steps']]
                if drift.read_priority(Path(directory) / 'priority.json', dir_fd=fd) != expected:
                    _publish(fd, 'priority.json', dict(v=1, steps=record['steps']), drift.MAX_PRIORITY_BYTES)
    except LockBusy:
        return False
    return True


def write_launch(directory, *, launch_id, step_id, started_ms, ended_ms=None, usage_checked=False, provider=None,
                 runner_pid=None):
    record = dict(v=1, launch_id=launch_id, step_id=step_id, started_ms=started_ms,
                  ended_ms=ended_ms, usage_checked=usage_checked, provider=provider, runner_pid=runner_pid)
    if (drift._launch_row(json.dumps(record).encode()) is None or type(usage_checked) is not bool
            or provider is not None and not _provider(provider)
            or runner_pid is not None and (type(runner_pid) is not int or not 0 < runner_pid < 1 << 31)):
        raise ValueError('spiral launch')
    with _writer(directory) as fd:
        rows = read_launches(directory, dir_fd=fd)
        prior = next((r for r in rows if r['launch_id'] == launch_id), None)
        if prior is not None:
            if any(prior[k] != record[k] for k in ('step_id', 'started_ms', 'usage_checked', 'provider', 'runner_pid')):
                raise ValueError('spiral launch identity')
            if prior['ended_ms'] is not None and prior['ended_ms'] != ended_ms:
                raise ValueError('spiral launch already ended')
            rows[rows.index(prior)] = record
        else:
            rows.append(record)
        _publish_launches(fd, rows)


def _publish_launches(fd, rows):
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


def close_orphans(directory, live_pid, end_ms):
    """MED-2: the runner that now holds the project's runner lock closes every open interval another runner
    process left (it crashed: one runner per project). Each ends at `end_ms` (the crashed runner's last
    recorded state), never before its own start. Rows with no runner pid are not the runner's and stay."""
    with _writer(directory) as fd:
        rows = read_launches(directory, dir_fd=fd)
        closed = 0
        for row in rows:
            if row['ended_ms'] is None and row['runner_pid'] is not None and row['runner_pid'] != live_pid:
                row['ended_ms'] = max(row['started_ms'], min(end_ms, drift.MAX_MS))
                closed += 1
        if closed:
            _publish_launches(fd, rows)
        return closed


def runner_alive(pid):
    """Whether a launch's runner process still exists (a row without a pid is taken as live)."""
    if pid is None:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def note_usage(directory, provider, reading, now_ms, *, seal_root=None):
    """Record one provider's plan reading. A missing or unusable reading keeps the last known value and its
    time and only notes when the reading was unknown (HIGH-2); an older reading never replaces a newer one."""
    if not _provider(provider):
        raise ValueError('spiral usage provider')
    found = None
    if type(reading) is dict:
        values = []
        for key in ('primary', 'secondary'):
            window = reading.get(key)
            if type(window) is not dict:
                continue
            value, reset = window.get('used_percent'), window.get('resets_at')
            reset_ms = int(reset * 1000) if _number(reset) and 0 <= reset <= drift.MAX_MS / 1000 else None
            if _percent(value) and (reset_ms is None or reset_ms > now_ms):
                values.append((value, reset_ms))
        observed = reading.get('observed')
        if (values and _number(observed) and 0 <= observed <= drift.MAX_MS / 1000
                and not _future(int(observed * 1000), now_ms)):  # A3X3-1: a future reading is unusable
            used, reset_ms = max(values, key=lambda item: item[0])
            found = dict(used_pct=used, checked_ms=int(observed * 1000), resets_ms=reset_ms)
    with _writer(directory) as fd:
        providers, generation, seal = _sealed_usage(directory, fd, seal_root)
        if seal is not None and seal_root is None:
            raise ValueError('spiral usage record is sealed: only the sealing runner records readings')
        _room(providers, provider)
        entry = providers.get(provider) or _empty_usage()
        if found is None:
            entry['unknown_ms'] = max(0, min(now_ms, drift.MAX_MS))
        elif (entry['checked_ms'] is None or found['checked_ms'] >= entry['checked_ms']
              or _future(entry['checked_ms'], now_ms)):  # A3X3-1: a future-dated record never outranks it
            entry.update(found)
        providers[provider] = entry
        _publish_usage(fd, providers, directory, seal_root, generation)


def usage_state(entry, limits, now_ms):
    """'stop' (a known value at the stop percentage whose window has not reset), 'known' (a current value
    below it) or 'unknown'. A value is current until its window resets, or for usage_check_max_age_ms when
    its reset time is not known. A stop with no known reset holds until a newer reading (fail closed).
    A3X3-1: a value dated beyond now + USAGE_CLOCK_SKEW_MS is not current whatever its reset time (a stop still
    stops)."""
    if entry is None or entry['checked_ms'] is None:
        return 'unknown'
    if _future(entry['checked_ms'], now_ms):
        # A3X3-1 (fix round r1): checked before the reset, so a passed reset never turns a future stop into unknown.
        return 'stop' if entry['used_pct'] >= limits['usage_stop_pct'] else 'unknown'
    if entry['resets_ms'] is not None and now_ms >= entry['resets_ms']:
        return 'unknown'
    if entry['used_pct'] >= limits['usage_stop_pct']:
        return 'stop'
    if entry['resets_ms'] is None and not 0 <= now_ms - entry['checked_ms'] <= limits['usage_max_age_ms']:
        return 'unknown'
    return 'known'


def launch_block(directory, now_ms, provider, limits=None, live_on_provider=0, *, seal_root=None):
    """The reason a new launch on `provider` may not start, or None. Only that provider's own usage counts.
    With `seal_root` an edited, replayed or removed sealed record stops the launch (A3-USAGE-SEAL)."""
    limits = DEFAULTS if limits is None else limits
    try:
        entry = read_usage(directory, seal_root=seal_root).get(provider)
    except (OSError, ValueError, drift.InputInvalid):
        return 'USAGE LIMIT: the plan usage record could not be read safely, so no launch starts'
    state = usage_state(entry, limits, now_ms)
    if state == 'stop':
        return ('USAGE LIMIT: %s plan usage is %g%%; new %s launches stop at %d%% (usage_stop_percent in '
                'user-settings.json); other providers continue.' % (provider, entry['used_pct'], provider,
                                                                     limits['usage_stop_pct']))
    if state == 'unknown' and live_on_provider >= UNKNOWN_USAGE_MAX_LIVE:
        return ('USAGE UNKNOWN: %s plan usage is unknown, so at most %d of its launches run at once.'
                % (provider, UNKNOWN_USAGE_MAX_LIVE))
    return None


def result_severity(*results):
    """The highest finding severity a review's results state (0 none, 1 LOW .. 4 CRITICAL), from the
    upper-case severity words in their evidence details. Only the level is kept, never the text."""
    level = 0
    for result in results:
        evidence = result.get('evidence') if type(result) is dict else None
        if type(evidence) is not list:
            continue
        for item in evidence[:MAX_REVIEWS]:
            details = item.get('details') if type(item) is dict else None
            if type(details) is str:
                for word in SEVERITY_WORDS.findall(details[:MAX_SEVERITY_TEXT]):
                    level = max(level, SEVERITY_LEVELS[word])
    return level


def write_review(directory, *, review_id, step_id, ended_ms, severity):
    """One review round as the CoCoLo review command saw it; a rerun of the same review replaces its row."""
    row = dict(v=1, review_id=review_id, step_id=step_id, ended_ms=ended_ms, severity=severity)
    if _review_row(json.dumps(row).encode()) is None:
        raise ValueError('spiral review record')
    with _writer(directory) as fd:
        rows = [r for r in read_reviews(directory, dir_fd=fd) if r['review_id'] != review_id] + [row]
        rows = rows[-MAX_REVIEW_ROWS:]

        def encoded():
            return ''.join(json.dumps(dict(r, v=1)) + '\n' for r in rows)
        text = encoded()
        while len(text.encode()) > MAX_REVIEW_BYTES:  # the oldest rounds go first; at most MAX_REVIEW_ROWS passes
            rows.pop(0)
            text = encoded()
        _publish(fd, 'reviews.jsonl', text, MAX_REVIEW_BYTES)


def git_merge_ms(project_root, branch, deadline=None):
    """HM-S3: when the release branch last received a merge, from git (read-only, hardened, bounded): the
    committer time of the branch's tip commit. None when there is no such branch or git cannot be used."""
    from .git_plumbing import git_executable
    from .hardened_git import run_hardened_git
    if not branch_name(branch):
        return None
    executable = git_executable((Path(project_root),))
    if executable is None:
        return None
    found = run_hardened_git(executable, Path(project_root), 'rev-parse', '--verify', '--quiet',
                             'refs/heads/' + branch + '^{commit}', text=True, timeout=5,
                             max_output_bytes=256, deadline=deadline)
    oid = found.stdout.strip()
    if found.returncode != 0 or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', oid):
        return None
    commit = run_hardened_git(executable, Path(project_root), 'cat-file', 'commit', oid, text=True, timeout=5,
                              max_output_bytes=MAX_STATE_BYTES, deadline=deadline)
    if commit.returncode != 0:
        return None
    for line in commit.stdout.split('\n\n', 1)[0].splitlines():
        if line.startswith('committer '):
            parts = line.rsplit(' ', 2)
            if len(parts) == 3 and parts[1].isdigit() and drift._is_ms(int(parts[1]) * 1000):
                return int(parts[1]) * 1000
    return None
