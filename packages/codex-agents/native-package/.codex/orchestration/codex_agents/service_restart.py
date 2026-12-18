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

Trust boundary (FIX-R2 P1; owner decision 2026-11-13, the 0.3.0 enrollment boundary): a caller able to read the
owner-only state root is a trusted caller; a sandboxed review child cannot read it. The stop is sent only under the
owner enrollment, whose key exists only in that state root (the project's host key, a 0600 file of this user in an
owner-only folder, issued by the live service): a caller that cannot read the state root as its owner is refused
`owner_state_unavailable` before any record is read, and the stop is never sent unenrolled. Residual, by design: an
unsandboxed process of the same user that opens a terminal of its own and carries no marker IS a trusted caller
(it could read the key itself); the markers and the terminal check are a consistency check, not an identity.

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
# FIX-R2 P2: the deadline sent with the stop (`decide_by_ms`): the service decides by then or refuses, so it never acts
# on a stop after this command has given up on its answer. Shorter than the request, so its answer can still arrive.
STOP_DECISION_SECONDS = 15.0
RECORD_NAME = 'service-restarts.json'
MAX_RECORDED_USES = 10
MAX_RECORD_BYTES = 8192
MAX_HELD_RUNS = 64
OUTCOMES = frozenset({'stopped', 'not_running', 'refused'})
# FIX-R1 LOW, FIX-R2 P3: refusals of the caller's host class are counted apart from the uses (a count and the latest),
# so a child calling again and again never pushes a use out or replaces a record it cannot read.
HOST_REFUSALS = frozenset({'restart_child_refused', 'host_client_unknown'})
MAX_REFUSAL_COUNT = 1_000_000_000

_NOTHING = ' Nothing was changed.'
REASONS = {
    'restart_child_refused': 'A review child cannot restart the project service; only the primary session or the owner '
                             'can.' + _NOTHING,
    'host_client_unknown': 'The session running this command is neither one primary host nor the owner\'s own '
                           'terminal (its host markers are missing, mixed or disagree with --host-client, or it has '
                           'none and is not at a terminal of its own).' + _NOTHING,
    'owner_state_unavailable': "This session cannot read CoCoLo's owner-only state as its owner (where the key the "
                               "service's stop needs is kept), so it is not a trusted caller; a sandboxed review child "
                               "never can." + _NOTHING,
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
    'service_stop_unanswered': 'The service did not answer the stop request and did not stop in time. It never '
                               'acts on the request after the deadline this command gave it, and a stop it had '
                               'accepted is withdrawn by itself unless it had begun stopping, so it serves on as '
                               'before; run learning-status, then try again.',
    'service_stopped_for_update': 'The service stopped for a CoCoLo update hand-over that was due at the same time, '
                                  "not through this command's own stop (an update's stop goes first), so this command "
                                  'did not stop it itself. The next CoCoLo request starts the updated service.',
    'service_update_stop_unconfirmed': 'A CoCoLo update hand-over that was due at the same time took over the stop '
                                       "(an update's stop goes first), so this command did not stop the service "
                                       "itself. The old service's shutdown was not yet confirmed when this command "
                                       'stopped waiting: its lock was still held (it may still be finishing, or the '
                                       'updated service may already hold it) or could not be checked.',
    'service_stop_cause_unknown': "This project's service has stopped, but CoCoLo could not confirm whether this "
                                  "command's own stop or a CoCoLo update hand-over's stop ended it (the service's note "
                                  'of which stop it acted on was missing or unreadable). The next CoCoLo request '
                                  'starts a fresh service.',
    'restart_check_failed': 'CoCoLo hit an unexpected error while checking whether the service could be restarted, '
                            'so it did not stop it.' + _NOTHING,
}


# How each stop that did not end in this command's own stop is reported (`_stop`'s answers).
# BATCH-0888-3 (final review R1, R2): 'stopped' only when the service recorded that it began this request's own stop;
# 'superseded' when it recorded that an update's stop won AND its lock was then seen released; 'superseded_unconfirmed'
# when it recorded that but its lock was never seen released; 'unattributed' when the lock was released and neither
# record names this request (a record that could not be written or read: the cause is not known either way).
STOP_REFUSALS = {'refused': 'proof_changed', 'incomplete': 'service_stop_incomplete',
                 'unanswered': 'service_stop_unanswered', 'superseded': 'service_stopped_for_update',
                 'superseded_unconfirmed': 'service_update_stop_unconfirmed',
                 'unattributed': 'service_stop_cause_unknown'}
# In the service's runtime folder, beside its host lock, each naming one restart request (its proof digest and
# deadline): BATCH-0888-2 (merge review C3) the request whose accepted stop the service withdrew because an update's stop
# won at its act point; BATCH-0888-3 (final review R1) the request whose own stop the service began. Each is written by
# the service before it releases its host lock and is at most MAX_SUPERSEDED_BYTES.
RESTART_SUPERSEDED = 'restart-superseded.json'
RESTART_COMMITTED = 'restart-committed.json'
MAX_SUPERSEDED_BYTES = 512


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


def _owner_state(state_root):
    """FIX-R2 P1: the trust boundary, before any record is read: the state root opens as an owner-only folder of this
    user (`CollectorPaths`: 0700, this uid, no link) and so does its `client-runtimes` folder, where the owner
    enrollment's key is kept (not there yet on a state no service has used: nothing holds a key, nothing to stop).
    A caller that cannot (a sandboxed review child, another user) is refused `owner_state_unavailable`."""
    from .collector_paths import CollectorPaths, _check_owner_mode
    try:
        paths = CollectorPaths(None if state_root is None else Path(state_root))
        try:
            _check_owner_mode(paths.root / 'client-runtimes', directory=True)
        except FileNotFoundError:
            return
        os.listdir(paths.root / 'client-runtimes')
    except Exception:
        raise RestartRefused('owner_state_unavailable') from None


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
        names = sorted(name for name in os.listdir(directory) if _entry_name(name))
    except OSError:
        raise RestartRefused('journal_unreadable') from None
    from . import launch_journal
    if len(names) > launch_journal.MAX_ENTRIES:
        raise RestartRefused('journal_unreadable')  # FIX-R2 P4: never read past the journal's own bound
    return names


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

    'refused' when it refused (nothing changed). Once its host lock is seen free or gone (BATCH-0888-3, final review
    R1: who stopped it is said only from the service's own record, never assumed): 'stopped' when the service recorded
    that it began this request's own stop; 'superseded' when it recorded that an update's stop won over this accepted
    stop (BATCH-0888-2: it stopped, but not through this stop); 'unattributed' when neither record names this request.
    When the lock is not seen released in time: 'superseded_unconfirmed' (R2) when the service recorded that an
    update's stop won (its shutdown is not confirmed: the old service may still hold the lock, or the updated one
    already); else 'incomplete' when it accepted, 'unanswered' when the request failed on the way (no answer). A lock
    that cannot be checked is never read as released (FIX-R1 L-M). Enrollment errors raise (nothing was asked yet);
    nothing after the request raises."""
    from .client_runtime import enroll_clients
    from .history_api import HistoryClient
    from .history_contracts import HistoryError
    from .hosts import OWNER_CLIENT
    from .service_enrollment import EnrollmentError, read_capability
    from .takeover_preflight import client_paths
    # The client paths type, not the owner's LearningState: the host key is read only through it (capability_path).
    paths = client_paths(state)
    try:
        # FIX-R2 P1: the owner enrollment is this key, read only from the owner-only state root (a 0600 file of this
        # user in an owner-only folder); without it nothing is asked (never an unenrolled stop).
        read_capability(paths, root, 'host')
    except EnrollmentError:
        raise RestartRefused('owner_state_unavailable') from None
    enroll_clients(paths, root, scope, (endpoint,), host_client=OWNER_CLIENT)
    answered = True
    # FIX-R2 P2: the service decides by this time or refuses; this command waits for the answer longer than that.
    decide_by_ms = time.time_ns() // 1_000_000 + int(STOP_DECISION_SECONDS * 1000)
    try:
        reply = HistoryClient(endpoint, scope.project_id, scope.runtime_digest, timeout=STOP_REQUEST_SECONDS)._call(
            'service.stop_for_restart', 'restart-stop', {'proof_digest': digest, 'decide_by_ms': decide_by_ms})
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
            # Each record is written by the service before it releases its lock (BATCH-0888-2, -3).
            if _committed(directory, digest, decide_by_ms):
                return 'stopped'
            if _superseded(directory, digest, decide_by_ms):
                return 'superseded'
            return 'unattributed'
        if time.monotonic() >= deadline:
            # R2: the update took over, but the old service was never seen leaving (the updated one may hold the lock
            # already, or the old one is still finishing): not reported as stopped.
            committed = _committed(directory, digest, decide_by_ms)  # its own stop begun, not finished: incomplete
            if not committed and _superseded(directory, digest, decide_by_ms):
                return 'superseded_unconfirmed'
            return 'incomplete' if answered else 'unanswered'
        time.sleep(0.05)


def note_superseded(directory, digest, decide_by_ms):
    """BATCH-0888-2: written by the service (under its stop gate) when an update's stop won over the restart stop it
    had accepted, before it releases its host lock: the command that then sees the lock released reads it
    (`_superseded`). Owner-only, replaced atomically; it names exactly one request (digest and deadline)."""
    _note(directory, RESTART_SUPERSEDED, digest, decide_by_ms)


def note_restart_committed(directory, digest, decide_by_ms):
    """BATCH-0888-3 (final review R1): written by the service (its owner thread, under its stop gate) when it begins
    the restart stop it accepted for exactly this request, before it releases its host lock: the command reports
    'stopped' only when it reads this (`_committed`). As `note_superseded`."""
    _note(directory, RESTART_COMMITTED, digest, decide_by_ms)


def _note(directory, name, digest, decide_by_ms):
    directory = Path(directory)
    body = json.dumps({'proof_digest': digest, 'decide_by_ms': decide_by_ms}, sort_keys=True).encode('ascii')
    temporary = directory / ('.' + name + '.' + secrets.token_hex(8))
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        try:
            os.write(descriptor, body)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(temporary, directory / name)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _superseded(directory, proof_digest, decide_by_ms):
    """BATCH-0888-2: whether the service recorded that an update's stop, not this request's, stopped it."""
    return _stop_record(directory, RESTART_SUPERSEDED, proof_digest, decide_by_ms)


def _committed(directory, proof_digest, decide_by_ms):
    """BATCH-0888-3: whether the service recorded that it began this request's own stop."""
    return _stop_record(directory, RESTART_COMMITTED, proof_digest, decide_by_ms)


def _stop_record(directory, name, proof_digest, decide_by_ms):
    """Whether the record `name` names exactly this request. Never raises: anything unreadable or foreign is not such a
    record. Final review R1: the answer is the validation alone; a record that names this request is then removed as
    best effort (a removal that fails changes nothing: the next record of either kind replaces it)."""
    path = Path(directory) / name
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        try:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
                    or info.st_size > MAX_SUPERSEDED_BYTES):
                return False
            raw = os.read(descriptor, MAX_SUPERSEDED_BYTES + 1)
        finally:
            os.close(descriptor)
        value = json.loads(raw)
        if (type(value) is not dict or value != {'proof_digest': proof_digest, 'decide_by_ms': decide_by_ms}
                or type(value['decide_by_ms']) is not int):
            return False
    except Exception:
        return False
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass
    return True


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


def _checked_refusals(value):
    """FIX-R2 P3: the refused callers' tally: {'count', 'last'}, `last` the latest such refusal (None only at 0)."""
    return (type(value) is dict and set(value) == {'count', 'last'} and type(value['count']) is int
            and 0 <= value['count'] <= MAX_REFUSAL_COUNT and (value['last'] is None) == (value['count'] == 0)
            and (value['last'] is None or (_checked_use(value['last']) and value['last']['reason_code'] in HOST_REFUSALS)))


def read_uses(state_root, project_id):
    """The recorded uses, oldest first; [] when none; None when the record cannot be read."""
    record = _read_record(state_root, project_id)
    return None if record is None else record[0]


def _read_record(state_root, project_id):
    """(uses, refused callers' tally); ([], none) when there is no record; None when it cannot be read."""
    from .collector_paths import CollectorPaths
    try:
        path = _record_path(CollectorPaths(state_root), project_id)
        if path is None:
            return None
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return [], {'count': 0, 'last': None}
        try:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
                    or info.st_size > MAX_RECORD_BYTES):
                return None
            raw = os.read(descriptor, MAX_RECORD_BYTES + 1)
        finally:
            os.close(descriptor)
        document = json.loads(raw)
        if type(document) is not dict or document.get('version') not in (1, 2):
            return None
        fields = {'version', 'uses'} | ({'refused_callers'} if document['version'] == 2 else set())
        if (set(document) != fields or type(document['uses']) is not list
                or len(document['uses']) > MAX_RECORDED_USES
                or not all(_checked_use(use) for use in document['uses'])):
            return None
        refused = document.get('refused_callers', {'count': 0, 'last': None})
        if not _checked_refusals(refused):
            return None
        return document['uses'], refused
    except Exception:
        return None


def _record(state, project_id, use, *, caller_refused=False):
    """Append this use (bounded to the last MAX_RECORDED_USES) beside the project's store; whether it was kept.

    FIX-R2 P3: a caller refused for its host class is only counted, apart from the uses (it never pushes one out),
    and never replaces a record that cannot be read; a use of a trusted caller starts a new record in its place.
    Only into the project's existing owner-only folder: nothing is created above it."""
    path = _record_path(state, project_id)
    if path is None:
        return False
    try:
        info = os.lstat(path.parent)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            return False
        record = _read_record(state.root, project_id)
        if record is None:
            if caller_refused:
                return False
            record = [], {'count': 0, 'last': None}
        uses, refused = record
        if caller_refused:
            refused = {'count': min(refused['count'] + 1, MAX_REFUSAL_COUNT), 'last': use}
        else:
            uses = uses[-(MAX_RECORDED_USES - 1):] + [use]
        temporary = path.with_name('.' + RECORD_NAME + '-' + secrets.token_hex(8))
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(json.dumps({'version': 2, 'uses': uses, 'refused_callers': refused},
                                        sort_keys=True).encode('ascii'))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _remaining_after_stop(state, project_id):
    """Read durable project counts without starting the fresh service."""
    import sqlite3
    from contextlib import closing
    from .collector_paths import _check_owner_mode
    from .project_history import RESULT_RESERVATION_CHARGED
    from .recovery_report import pending_settlement_runs

    path = _record_path(state, project_id)
    if path is None:
        return None, None
    directory = path.parent
    database = directory / 'history.sqlite3'
    try:
        for folder in (directory.parent, directory):
            _check_owner_mode(folder, directory=True)
        _check_owner_mode(database, directory=False)
        for suffix in ('-journal', '-wal', '-shm'):
            try:
                _check_owner_mode(database.with_name(database.name + suffix), directory=False)
            except FileNotFoundError:
                pass
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            pending = len(pending_settlement_runs(db, project_id))
            in_flight = db.execute(
                f"SELECT (SELECT COUNT(*) FROM result_reservations WHERE project_id=? AND {RESULT_RESERVATION_CHARGED})"
                " + (SELECT COUNT(*) FROM result_leases WHERE project_id=? AND state IN ('reserved','claim_pending'))",
                (project_id, project_id)).fetchone()[0]
            return pending, in_flight
    except Exception:
        return None, None  # A reporting failure must not recast an already completed stop as a refusal.


def _message(outcome, reason_code, held, released, pending, in_flight):
    if outcome == 'refused':
        return 'Refused (' + reason_code + '): ' + REASONS[reason_code]
    if outcome == 'not_running':
        return ("This project's service is not running, so there was nothing to stop; the next CoCoLo request starts "
                'a fresh one.')
    held_words = ('it held no run' if held == 0 else
                  f"no child of the {held} run{'s' if held != 1 else ''} it held was alive")
    released_words = (f' {released} of them {"was" if released == 1 else "were"} released as it stopped.'
                      if released else '')
    settlement_words = ''
    if pending or in_flight or (held and (released is None or released < held)):
        settlement_words = ' Any remaining reservation stays charged until the fresh service completes settlement.'
    return (f"This project's service was stopped through its own stop after CoCoLo proved {held_words}."
            + released_words + ' The next CoCoLo request starts a fresh service.' + settlement_words)


def restart_service(state_root, project_root, *, environ=None, explicit_host=None, now_ms=None):
    """UNF-1..UNF-5: the command's reply (a plain dict); never raises for a refusal."""
    from .collector_paths import _canonical_project_root
    from .learning_store import LearningState
    environ = os.environ if environ is None else environ
    now_ms = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    state, project_id, held = None, None, None
    outcome, reason, released, caller_refused = 'refused', None, None, False
    try:
        # FIX-R1 LOW: the caller's host class first, before any record is read: a refused child learns nothing of
        # the account's records (whether this project is registered); the project is looked up only to count it.
        refusal = _host_refusal(environ, explicit_host)
        if refusal is not None:
            caller_refused = True
            try:
                state = LearningState(None if state_root is None else Path(state_root), create=False)
                project_id, _ = _held_runs(state, _canonical_project_root(Path(project_root)))
            except Exception:
                project_id = None
            raise RestartRefused(refusal)
        # FIX-R2 P1: the trust boundary next, still before any record: a caller that cannot read the owner-only
        # state root as its owner (a sandboxed review child) is refused, and nothing of it is recorded.
        try:
            _owner_state(state_root)
        except RestartRefused:
            caller_refused = True
            raise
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
                raise RestartRefused(STOP_REFUSALS[stopped])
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
    recorded = state is not None and project_id is not None and _record(state, project_id, use,
                                                                        caller_refused=caller_refused)
    if caller_refused:
        recorded = None  # FIX-R2 P3: a refused caller's reply never says what the records hold (or whether they exist)
    pending, in_flight = _remaining_after_stop(state, project_id) if outcome == 'stopped' else (None, None)
    reply = {'ready': outcome != 'refused', 'outcome': outcome, 'reason_code': reason, 'held_slots': held,
             'released_at_stop': released, 'recorded': recorded,
             'message': _message(outcome, reason, held, released, pending, in_flight)}
    if outcome == 'stopped':
        reply.update(needs_settlement=pending, results_in_flight=in_flight)
    if outcome == 'refused':
        reply['error'] = REASONS[reason]
    return reply


def restart_status(state_root, project_id):
    """learning-status: the recorded uses of learning-restart-service with one plain line; None when none or
    unreadable (a diagnostic: it never stops learning-status)."""
    record = _read_record(state_root, project_id)
    if record is None:
        return None
    uses, refused = record
    if not uses and not refused['count']:
        return None
    # FIX-R2 P3: the uses and the refused callers' count are kept apart; `uses` counts both, `last` is the latest.
    last = uses[-1] if uses else refused['last']
    if refused['last'] is not None and refused['last']['at_ms'] > last['at_ms']:
        last = refused['last']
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
    total = len(uses) + refused['count']
    summary = (f"learning-restart-service was used {total} time(s) recently; the last use{when} {what}."
               + (f" {refused['count']} of them came from a session that may not restart the service (a review child "
                  "or an unknown host) and were refused; they are counted apart." if refused['count'] else ''))
    return {'uses': total, 'last': dict(last), 'summary': summary, 'refused_callers': refused['count']}
