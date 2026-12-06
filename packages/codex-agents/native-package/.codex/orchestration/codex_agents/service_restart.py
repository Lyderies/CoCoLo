"""UNFREEZE (owner decision 1065): a proof-gated restart of this project's frozen service.

`learning-restart-service` stops this project's service through its own authenticated stop operation
(`service.stop_for_restart`, owner enrollment as for the update hand-over's stop), never by a signal, an install or
the collector, and only once CoCoLo has proven that no child of any run the project holds is alive:

- every unsettled launch journal entry (whatever service instance wrote it) has `launch_journal.tree_state` 'gone'
  (a claimed run never spawned; a watched one passes the two-sample kernel proof with its watchdog's confirmation);
  a container entry is proven only once the OS reported its container gone (an intent not yet admitted has none);
- every run the account still counts for the project has such an entry (an earlier version's slot never does).

Who may run it (UNF-1b, FIX-R1 M3): a primary session (the existing host-class check) or the owner's own terminal
(no host marker, and the existing owner-terminal check: a controlling terminal of this user); a review child (its
child or run marker) or anything else is refused, before any record is read.

The service must be this account's service for exactly this project: its hint names the registered project, its
private folder is this user's and owner-only, its socket peer is this user's, and its launch line names this state
and project folder (`takeover_process.same_project_service`). "Not running" is said only when no live service holds
the project's host lock; anything missing or uncertain refuses with a fixed reason and changes nothing.

The final decision is the service's own (UNF-2b, FIX-R1 M1): it stops only if its launch journal is still exactly as
proven AND none of its entries has a child starting or alive or a container that may exist; it then closes its launch
gate and begins stopping at its next pass. If it has not begun within its window (launch_journal.RESTART_COMMIT_SECONDS)
it withdraws the stop and serves on as before (FIX-R1 H1). After the stop the next CoCoLo request starts a fresh
service, which settles what the old one held by the existing rules. Each use is recorded beside the project's store
and shown by learning-status; every failure has a named reason.
"""
from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

# How long the command waits for the service's host lock to be released once it asked for the stop: longer than the
# service's own commit window (launch_journal.RESTART_COMMIT_SECONDS), so a stop it withdrew is withdrawn by then.
STOP_WAIT_SECONDS = 30.0
# The stop request itself: the service checks its journal (and any watched child) before it answers.
STOP_REQUEST_SECONDS = 20.0
RECORD_NAME = 'service-restarts.json'
MAX_RECORDED_USES = 10
MAX_RECORD_BYTES = 8192
MAX_HELD_RUNS = 64
OUTCOMES = frozenset({'stopped', 'not_running', 'refused'})
# FIX-R1 LOW: refusals of the caller's host class; the record keeps only the latest of them, so a child calling again
# and again never pushes the other uses out.
HOST_REFUSALS = frozenset({'restart_child_refused', 'host_client_unknown'})

_NOTHING = ' Nothing was changed.'
REASONS = {
    'restart_child_refused': 'A review child cannot restart the project service; only the primary session or the owner '
                             'can.' + _NOTHING,
    'host_client_unknown': 'The session running this command is neither one primary host nor the owner\'s own '
                           'terminal (its host markers are missing, mixed or disagree with --host-client, or it has '
                           'none and is not at a terminal of its own).' + _NOTHING,
    'restart_project_unknown': 'This project is not registered with CoCoLo.' + _NOTHING,
    'restart_records_unreadable': "CoCoLo's account records could not be read to list the runs this project holds." + _NOTHING,
    'service_unreadable': "This project's service details could not be read just now; try again in a moment."
                          + _NOTHING,
    'service_unproven': "The running service could not be proven to be your own service for this project (its private "
                        "folder or connection did not check out)." + _NOTHING,
    'service_not_this_project': "The running service is not this project's own service." + _NOTHING,
    'process_check_failed': "The running service's process could not be checked." + _NOTHING,
    'journal_unreadable': "The launch journal of this project's runs could not be read completely, so CoCoLo cannot "
                          "prove that no child is running." + _NOTHING,
    'child_alive': 'A child run is still running, so the service was not stopped and the child keeps running. Try '
                   'again when it has finished.',
    'child_unproven': "CoCoLo could not prove that every child of the runs this project holds has ended (a process "
                      "check failed or a run's end is not confirmed)." + _NOTHING,
    'run_unproven': 'A run this project holds has no launch record that proves its child ended.' + _NOTHING,
    'container_unproven': 'A run this project holds is in a container that CoCoLo has not proven stopped (it may '
                          'still be starting or running), so the service was not stopped.' + _NOTHING,
    'proof_changed': "The service's own final check found a run claimed, starting or running, or its launch records "
                     'changed after CoCoLo checked them, so the service did not stop; try again.' + _NOTHING,
    'service_stop_incomplete': 'The service accepted the stop but did not stop in time. A service that had not begun '
                               'stopping within its short window withdrew the stop by itself and serves on exactly as '
                               'before, launches included; one that had begun finishes stopping by itself. Run '
                               'learning-status to see which; running this command again is safe.',
    'service_stop_unanswered': 'The service did not answer the stop request and did not stop in time. Had it '
                               'accepted the stop, it withdraws it by itself unless it had begun stopping, so it '
                               'serves on as before; run learning-status, then try again.',
    'restart_check_failed': 'CoCoLo hit an unexpected error while checking whether the service could be restarted, '
                            'so it did not stop it.' + _NOTHING,
}


class RestartRefused(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _host_refusal(environ, explicit_host):
    """UNF-1b: the reason this caller may not restart the service, or None.

    The existing host-class check decides (`hosts.resolve_host_client`, as for every primary learning-* command): a
    primary session (Claude Code or Codex) may. With no host marker and no explicit host, only the owner's own
    terminal may, proven by the existing owner-terminal check (`core_api._owner_terminal`: stdin and stdout are one
    terminal of this user and the process's controlling terminal); FIX-R1 M3: a process launched as a child is (pipes,
    no terminal) with no marker at all is refused like any unknown host class. A review child never may: the child
    session marker every Codex child carries (A2M2-1) or the per-run custody marker every bridged or contained child
    carries (`process_tree.RUN_TAG_VARIABLE`), whatever host it claims. Anything the check cannot read refuses."""
    try:
        from .child_launch import CHILD_SESSION_MARKER
        from .hosts import (CLAUDE_MARKER, CLAUDE_SESSION_MARKER, CODEX_THREAD_MARKERS, HostClientUnknown,
                            resolve_host_client)
        from .process_tree import RUN_TAG_VARIABLE
        if CHILD_SESSION_MARKER in environ or RUN_TAG_VARIABLE in environ:
            return 'restart_child_refused'
        try:
            resolve_host_client(environ, explicit_host)
            return None
        except HostClientUnknown:
            markers = (CLAUDE_MARKER, CLAUDE_SESSION_MARKER, *CODEX_THREAD_MARKERS)
            if explicit_host is None and not any(environ.get(name) for name in markers):
                from . import core_api
                if core_api._owner_terminal() is True:
                    return None  # the owner's own terminal
            return 'host_client_unknown'
    except Exception:
        return 'host_client_unknown'


def _held_runs(state, root):
    """(project_id, [(bridge_run_id, kind)]): the runs the account still counts for this project, read only."""
    import sqlite3
    from contextlib import closing
    from .active_run_capacity import crashed_claim
    from .learning_contracts import keyed_digest
    from .legacy_slots import register_legacy_functions
    try:
        root_digest = keyed_digest(state.digest_key(), str(root))
        database = state.root / 'learning.sqlite3'
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=3)) as db:
            db.execute('PRAGMA query_only=ON')
            row = db.execute("SELECT project_id FROM projects WHERE root_digest=? AND status='active' LIMIT 2",
                             (root_digest,)).fetchall()
            if len(row) != 1:
                if not row:
                    raise RestartRefused('restart_project_unknown')
                raise RestartRefused('restart_records_unreadable')
            project_id = row[0][0]
            held = []
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='active_run_capacity'").fetchone():
                register_legacy_functions(db)
                crashed, parameters = crashed_claim('a', time.time_ns() // 1_000_000, time.monotonic_ns())
                held = db.execute(
                    'SELECT bridge_run_id, kind FROM active_run_capacity a WHERE project_id=? AND released_at_ms IS '
                    'NULL AND NOT ' + crashed + ' LIMIT ?', (project_id, *parameters, MAX_HELD_RUNS + 1)).fetchall()
            if len(held) > MAX_HELD_RUNS:
                raise RestartRefused('restart_records_unreadable')
            return project_id, [(bridge, kind) for bridge, kind in held]
    except RestartRefused:
        raise
    except Exception:
        raise RestartRefused('restart_records_unreadable') from None


def _entry_names(directory):
    """Every journal entry file name, sorted, from an owner-only folder of this user; None when it does not exist."""
    from .launch_journal import _entry_name
    try:
        info = os.lstat(directory)
    except FileNotFoundError:
        return None
    except OSError:
        raise RestartRefused('journal_unreadable') from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise RestartRefused('journal_unreadable')
    try:
        return sorted(name for name in os.listdir(directory) if _entry_name(name))
    except OSError:
        raise RestartRefused('journal_unreadable') from None


def _snapshot(directory):
    """{entry file name: checked entry} for every entry file; any entry that cannot be read refuses."""
    from .launch_journal import JournalError, _read_entry
    names = _entry_names(directory)
    if names is None:
        return None
    entries = {}
    for name in names:
        try:
            value = _read_entry(Path(directory) / name)
        except JournalError:
            raise RestartRefused('journal_unreadable') from None
        if value is None:
            if not (Path(directory) / name).exists():
                continue  # removed since it was listed (a normal release)
            raise RestartRefused('journal_unreadable')
        entries[name] = value
    return entries


def prove_no_child(directory, held):
    """UNF-2: the bridge run ids proven to have no live child; refuses unless every unsettled entry and every held run
    is proven. `held` is the account's [(bridge_run_id, kind)] for this project."""
    from .launch_journal import tree_state
    directory = Path(directory)
    entries = _snapshot(directory)
    proven, settled = set(), set()
    for name, value in (entries or {}).items():
        version, bridge_run_id = value.get('version'), value.get('bridge_run_id')
        if value.get('state') == 'settled':
            if version in (1, 2) and bridge_run_id is not None:
                settled.add(bridge_run_id)
            continue
        if version == 2:
            # FIX-R1 M2: a container run is proven only by its container's recorded end (the OS said it is gone). An
            # intent not yet admitted has no container (one is created only from an admitted intent, read back under
            # the service's open launch gate); anything else may exist: refused with its own reason.
            if value.get('state') == 'gone':
                if bridge_run_id is not None:
                    proven.add(bridge_run_id)
                continue
            if value.get('state') == 'intent' and bridge_run_id is None:
                continue
            raise RestartRefused('container_unproven')
        entry = dict(value)
        if value.get('version') == 1:
            entry['marker_path'] = str(directory / (value['bridge_run_id'] + '.done'))
        state = tree_state(entry)
        if state == 'alive':
            raise RestartRefused('child_alive')
        if state != 'gone':
            raise RestartRefused('child_unproven')
        if value.get('version') == 1:
            proven.add(value['bridge_run_id'])
    for bridge_run_id, kind in held:
        if kind != 'claimed' or bridge_run_id not in proven | settled:
            raise RestartRefused('run_unproven')
    return proven


def _host_lock(directory):
    """This project's host lock (`project_host_client.HOST_LOCK`, held by a live service for its whole life; the
    kernel drops it when the service ends): 'held', 'free', 'absent' (no lock file), or 'unknown' when it could not
    be checked (FIX-R1 L-M: never read as free). A probe that wins the lock releases it at once."""
    from .project_host_client import HOST_LOCK
    try:
        descriptor = os.open(Path(directory) / HOST_LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return 'absent'
    except OSError:
        return 'unknown'
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return 'held'
        except OSError:
            return 'unknown'
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        return 'free'
    except OSError:
        return 'unknown'
    finally:
        os.close(descriptor)


def _service(state, root, project_id):
    """(scope, endpoint, directory) of this project's own live service, None when none runs; refuses otherwise.

    FIX-R1 L-M: "none runs" only when no live service holds the project's host lock (positive evidence: the kernel
    drops it when a service ends); a held lock whose service details cannot be read is `service_unreadable`."""
    from .client_runtime import runtime_directory
    from .project_host_client import _hinted_host
    from .takeover_preflight import _peer, client_paths
    from .takeover_process import Kernel, same_project_service
    from .update_takeover import TakeoverError
    paths = client_paths(state)
    directory = runtime_directory(state, root)
    lock = _host_lock(directory)
    if lock in ('free', 'absent'):
        return None
    if lock != 'held':
        raise RestartRefused('service_unreadable')
    hinted = _hinted_host(paths, root, any_runtime=True)
    if hinted is None:
        raise RestartRefused('service_unreadable')  # a live service whose details could not be read now
    scope, endpoints, alive = hinted
    if alive is False:
        return None  # it ended since the lock was checked (the kernel released its lock)
    if alive is not True:
        raise RestartRefused('service_unproven')  # endpoints not published by a product host
    if scope.project_id != project_id:
        raise RestartRefused('service_not_this_project')
    endpoint = endpoints[1]
    try:
        info = directory.lstat()
    except OSError:
        raise RestartRefused('service_unproven') from None
    if (endpoint.parent != directory or info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise RestartRefused('service_unproven')
    try:
        pid = _peer(endpoint)
    except (OSError, TakeoverError):
        raise RestartRefused('service_unproven') from None
    try:
        process = Kernel().identity(pid)
    except Exception:
        raise RestartRefused('process_check_failed') from None
    if not same_project_service(process, state.root, root):
        raise RestartRefused('service_not_this_project')
    return scope, endpoint, directory


def _stop(state, root, scope, endpoint, directory, digest):
    """Ask the service to stop through its own `service.stop_for_restart`, which it accepts only if its launch journal
    is still exactly as proven (`digest`) and no child of it may be starting or alive (UNF-2b, FIX-R1 M1).

    'refused' when it refused (nothing changed); 'stopped' once its host lock is seen free or gone; 'incomplete'
    when it accepted but did not stop in time; 'unanswered' when the request failed on the way (no answer) and it
    did not stop in time. A lock that cannot be checked is never read as released (FIX-R1 L-M). Enrollment errors
    raise (nothing was asked yet); nothing after the request raises."""
    from .client_runtime import enroll_clients
    from .history_api import HistoryClient
    from .history_contracts import HistoryError
    from .hosts import OWNER_CLIENT
    from .takeover_preflight import client_paths
    # The client paths type, not the owner's LearningState: the host key is read only through it (capability_path).
    enroll_clients(client_paths(state), root, scope, (endpoint,), host_client=OWNER_CLIENT)
    answered = True
    try:
        reply = HistoryClient(endpoint, scope.project_id, scope.runtime_digest, timeout=STOP_REQUEST_SECONDS)._call(
            'service.stop_for_restart', 'restart-stop', {'proof_digest': digest})
        if reply.get('stopping') is not True:
            return 'refused'
    except HistoryError:
        answered = False  # A closing service can race its acknowledgement; only its released lock proves the stop.
    except Exception:
        answered = False
    deadline = time.monotonic() + STOP_WAIT_SECONDS
    while True:
        try:
            lock = _host_lock(directory)
        except Exception:
            lock = 'unknown'
        if lock in ('free', 'absent'):
            return 'stopped'
        if time.monotonic() >= deadline:
            return 'incomplete' if answered else 'unanswered'
        time.sleep(0.05)


def _record_path(state, project_id):
    if type(project_id) is not str or re.fullmatch(r'prj_[0-9a-f]{32}', project_id) is None:
        return None
    return Path(state.root) / 'projects' / project_id / RECORD_NAME


def _checked_use(value):
    return (type(value) is dict and set(value) == {'at_ms', 'outcome', 'reason_code', 'held_slots', 'released_at_stop'}
            and type(value['at_ms']) is int and value['outcome'] in OUTCOMES
            and (value['reason_code'] is None or value['reason_code'] in REASONS)
            and (value['outcome'] == 'refused') == (value['reason_code'] is not None)
            and all(value[name] is None or (type(value[name]) is int and 0 <= value[name] <= MAX_HELD_RUNS)
                    for name in ('held_slots', 'released_at_stop')))


def read_uses(state_root, project_id):
    """The recorded uses, oldest first; [] when none; None when the record cannot be read."""
    from .collector_paths import CollectorPaths
    try:
        path = _record_path(CollectorPaths(state_root), project_id)
        if path is None:
            return None
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return []
        try:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
                    or info.st_size > MAX_RECORD_BYTES):
                return None
            raw = os.read(descriptor, MAX_RECORD_BYTES + 1)
        finally:
            os.close(descriptor)
        document = json.loads(raw)
        if (type(document) is not dict or set(document) != {'version', 'uses'} or document['version'] != 1
                or type(document['uses']) is not list or len(document['uses']) > MAX_RECORDED_USES
                or not all(_checked_use(use) for use in document['uses'])):
            return None
        return document['uses']
    except Exception:
        return None


def _record(state, project_id, use):
    """Append this use (bounded to the last MAX_RECORDED_USES) beside the project's store; whether it was kept.

    Only into the project's existing owner-only folder: nothing is created above it."""
    path = _record_path(state, project_id)
    if path is None:
        return False
    try:
        info = os.lstat(path.parent)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            return False
        uses = read_uses(state.root, project_id) or []
        if use['reason_code'] in HOST_REFUSALS:
            # FIX-R1 LOW: only the latest refusal of a caller's host class is kept, so a child calling again and
            # again never pushes the other uses out of the bounded record.
            uses = [kept for kept in uses if kept['reason_code'] not in HOST_REFUSALS]
        uses = uses[-(MAX_RECORDED_USES - 1):] + [use]
        temporary = path.with_name('.' + RECORD_NAME + '-' + secrets.token_hex(8))
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(json.dumps({'version': 1, 'uses': uses}, sort_keys=True).encode('ascii'))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _message(outcome, reason_code, held, released):
    if outcome == 'refused':
        return 'Refused (' + reason_code + '): ' + REASONS[reason_code]
    if outcome == 'not_running':
        return ("This project's service is not running, so there was nothing to stop; the next CoCoLo request starts "
                'a fresh one.')
    held_words = ('it held no run' if held == 0 else
                  f"no child of the {held} run{'s' if held != 1 else ''} it held was alive")
    released_words = '' if not held else (
        f' {released} of them {"was" if released == 1 else "were"} released as it stopped; the next CoCoLo request '
        'starts a fresh service, which releases the rest.' if released else
        ' The next CoCoLo request starts a fresh service, which releases them.')
    return (f"This project's service was stopped through its own stop after CoCoLo proved {held_words}."
            + (released_words or ' The next CoCoLo request starts a fresh one.'))


def restart_service(state_root, project_root, *, environ=None, explicit_host=None, now_ms=None):
    """UNF-1..UNF-5: the command's reply (a plain dict); never raises for a refusal."""
    from .collector_paths import _canonical_project_root
    from .learning_store import LearningState
    environ = os.environ if environ is None else environ
    now_ms = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    state, project_id, held = None, None, None
    outcome, reason, released = 'refused', None, None
    try:
        # FIX-R1 LOW: the caller's host class first, before any record is read: a refused child learns nothing of
        # the account's records (whether this project is registered); the project is looked up only to record it.
        refusal = _host_refusal(environ, explicit_host)
        if refusal is not None:
            try:
                state = LearningState(None if state_root is None else Path(state_root), create=False)
                project_id, _ = _held_runs(state, _canonical_project_root(Path(project_root)))
            except Exception:
                project_id = None
            raise RestartRefused(refusal)
        try:
            state = LearningState(None if state_root is None else Path(state_root), create=False)
            root = _canonical_project_root(Path(project_root))
        except Exception:
            raise RestartRefused('restart_records_unreadable') from None
        project_id, counted = _held_runs(state, root)
        service = _service(state, root, project_id)
        if service is None:
            outcome = 'not_running'
        else:
            from .launch_journal import proof_digest
            directory = state.root / 'projects' / project_id / 'launches'
            # What is proven is at least this: the service stops only if its journal still has this digest at stop
            # time, so a claim or a spawn after this read (even during the proof) refuses the stop (UNF-2b).
            digest = proof_digest(directory)
            if digest is None:
                raise RestartRefused('journal_unreadable')
            proven = prove_no_child(directory, counted)
            held = len({bridge for bridge, _ in counted} | proven)
            stopped = _stop(state, root, *service, digest)
            if stopped != 'stopped':
                raise RestartRefused({'refused': 'proof_changed', 'incomplete': 'service_stop_incomplete',
                                      'unanswered': 'service_stop_unanswered'}[stopped])
            outcome = 'stopped'
            try:
                _, after = _held_runs(state, root)
                released = len({bridge for bridge, _ in counted} - {bridge for bridge, _ in after})
            except Exception:
                released = None
    except RestartRefused as refusal:
        outcome, reason = 'refused', refusal.code
    except Exception:
        # FIX-R1 L-M: every failure has a named outcome and a use record. Nothing raises once the stop was asked
        # for (`_stop`), so this is always before it: nothing was changed.
        outcome, reason = 'refused', 'restart_check_failed'
    use = {'at_ms': now_ms, 'outcome': outcome, 'reason_code': reason, 'held_slots': held,
           'released_at_stop': released}
    recorded = state is not None and project_id is not None and _record(state, project_id, use)
    reply = {'ready': outcome != 'refused', 'outcome': outcome, 'reason_code': reason, 'held_slots': held,
             'released_at_stop': released, 'recorded': recorded, 'message': _message(outcome, reason, held, released)}
    if outcome == 'refused':
        reply['error'] = REASONS[reason]
    return reply


def restart_status(state_root, project_id):
    """learning-status: the recorded uses of learning-restart-service with one plain line; None when none or
    unreadable (a diagnostic: it never stops learning-status)."""
    uses = read_uses(state_root, project_id)
    if not uses:
        return None
    last = uses[-1]
    minutes = None
    try:
        minutes = max(0, (time.time_ns() // 1_000_000 - last['at_ms']) // 60_000)
    except Exception:
        pass
    when = '' if minutes is None else f' {minutes} min ago'
    if last['outcome'] == 'refused':
        what = f"refused ({last['reason_code']})"
    elif last['outcome'] == 'stopped':
        what = f"stopped the service ({last['held_slots'] or 0} held run(s) proven to have no live child)"
    else:
        what = 'found no service running'
    summary = (f"learning-restart-service was used {len(uses)} time(s) recently; the last use{when} {what}.")
    return {'uses': len(uses), 'last': dict(last), 'summary': summary}
