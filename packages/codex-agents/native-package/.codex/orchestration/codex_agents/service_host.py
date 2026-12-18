"""Host process frontends for local services.

Owns the listeners, the enrollment step and the owner loop that a service
runtime itself never creates. A connection reaches a service only after its
first line verifies against this host start's capability; the service then sees
an opaque token, and the role, host class and request digest stay here.

Authority follows 0.2.x: only a process that can write the owner-only state
root can enroll, because each request needs a fresh proof file there. On top of
that a frontend binds role, host class, generation, freshness and, on project
endpoints, the exact request. It does not identify a process. Hints stay hints.
"""
from dataclasses import dataclass
import base64
import fcntl
import hashlib
import os
from pathlib import Path
import socket
import stat
import struct
import sys
import threading
import time

from .client_runtime import runtime_directory
from .collector_client import COLLECTOR_RUNTIME_DIGEST, CollectorClient
from .collector_paths import CollectorPaths, StateError, _assert_no_symlink_components, _canonical_project_root, _check_owner_mode
from .history_contracts import AttemptBinding, HistoryError, valid_integer
from .hosts import OWNER_CLIENT
from .learning_contracts import canonical_json, content_digest, keyed_digest
from .orchestration_api import ORCHESTRATION_OPERATIONS, OrchestrationScope, orchestration_request_digest
from .orchestration_service import OrchestrationAuthorization
from .control_api import ControlScope, encode_control_request
from .service_transport import refusal_frame
from .control_service import ControlAuthorization
from .service_protocol import service_request_digest
from .history_api import history_request_digest
from .history_service import HistoryAuthorization
from .host_result_contracts import OperationalCheckContext, OperationalQAContext, decode_host_result_reference
from .result_read_api import result_read_request_digest
from .result_read_service import ResultReadAuthorization
from .learning_contracts import parse_bounded_json
from .open_scope_contracts import OpenScopeContext
from .service_enrollment import MAX_CONTEXT_BYTES
from .project_runtime import ProjectRuntime, ProjectRuntimeLimits
from .result_persistence import ResultPersistenceLane
from .service_enrollment import (
    MAX_NONCES, MAX_PREAMBLE_BYTES, MAX_WINDOW_MS, Enrolled, EnrollmentError, EnrollmentVerifier,
    account_endpoint_path, issue_capability, prepare_proof_directory, proof_directory, prune_proofs, revoke_capability,
)

FAST_PASS_SECONDS = 0.002
QUIET_PASS_SECONDS = 0.05  # S13d-1: wait between serve passes once nothing has been held for QUIET_AFTER_PASSES passes
QUIET_AFTER_PASSES = 400  # about 1 s of fast passes after the last client or work, so follow-up requests stay prompt


class PassPacer:
    """S13d-1: the wait between host passes. A pass every 2 ms was measured as a busy-poll when nothing is held;
    the wait stays fast while engaged and for QUIET_AFTER_PASSES passes after, then grows to QUIET_PASS_SECONDS.
    Counted in passes, not time, so load never shortens the fast stretch. A new client waits at most one quiet
    interval to be accepted and a stop at most one to be seen."""

    def __init__(self, fast=FAST_PASS_SECONDS, quiet=QUIET_PASS_SECONDS, after=QUIET_AFTER_PASSES):
        self._fast, self._quiet, self._after, self._idle = fast, quiet, after, 0

    def wait_seconds(self, engaged):
        self._idle = 0 if engaged else min(self._idle + 1, self._after + 1)
        return self._quiet if self._idle > self._after else self._fast


MAX_SOCKET_PATH_BYTES = 100  # Below the smallest supported sun_path, including its terminator.
_KINDS = ('control', 'project', 'driver')
# What the owner's terminal label may ask of a project's service.
OWNER_HISTORY_OPERATIONS = frozenset({'history.learning_cycle', 'history.learning_report',
                                      'history.learning_feedback', 'history.learning_review_case', 'history.learning_evaluation', 'history.learning_routing',
                                      'history.orchestration_report', 'history.capacity_report', 'history.holds_report',
                                      'history.capacity_diagnostics',
                                      'history.orchestration_counts', 'history.run_usage',
                                      'history.takeover_report'})
DRIVER_ENDPOINT = 'run.sock'  # Beside the control socket; client_runtime uses the same name.
# D1: refusals of the stored record context a caller is told as they are; any other failure is "not authorized".
_PLAIN_CONTEXT_REFUSALS = frozenset({'history_worker_context_unavailable', 'history_result_expired',
                                     'history_result_not_ready'})
# O0d R1: what the record command's lookup of a published attempt also names plainly: no such dispatch, and
# original inputs that differ from the stored ones (a conflict of input, not a refusal of the caller).
_PLAIN_REFERENCE_REFUSALS = _PLAIN_CONTEXT_REFUSALS | {'history_not_found', 'history_conflict'}


def _own_lineage(host, binding, runtime_digest):
    """RS-B-B4t-2.1 (review MED-1): an attempt bound to an earlier runtime is answered only when this store adopted
    that runtime along its own takeover chain (store-local, on the writer thread); this runtime's own attempts need
    nothing more. `runtime_digest` is the runtime the request was authenticated for (the service's own)."""
    return (binding.runtime_digest == runtime_digest
            or host._stored(lambda lane: lane.predecessor_custody(binding.runtime_digest)) is True)


@dataclass(frozen=True)
class ServiceHostLimits:
    """Trusted startup budgets for work done before a connection is enrolled."""
    pending_connections: int
    enrollment_timeout_ns: int
    contexts: int
    context_lifetime_ns: int
    enrollment_window_ms: int
    max_nonces: int

    def __post_init__(self):
        if (not valid_integer(self.pending_connections, minimum=1, maximum=256)
                or not valid_integer(self.enrollment_timeout_ns, minimum=1_000_000, maximum=60_000_000_000)
                or not valid_integer(self.contexts, minimum=1, maximum=4_096)
                or not valid_integer(self.context_lifetime_ns, minimum=1_000_000, maximum=3_600_000_000_000)
                or not valid_integer(self.enrollment_window_ms, minimum=1, maximum=MAX_WINDOW_MS)
                or not valid_integer(self.max_nonces, minimum=1, maximum=MAX_NONCES)):
            raise HistoryError('history_invalid_input')


@dataclass
class _Pending:
    connection: socket.socket
    kind: str
    deadline_ns: int
    refusal: str | None = None  # R7b: the fixed reason sent before the close, if any


@dataclass(frozen=True)
class EnrolledContext:
    """Server-side facts for one enrolled connection; never sent or decoded."""
    enrolled: Enrolled
    kind: str
    deadline_ns: int
    connection: socket.socket


def _peer_is_owner(connection):
    """Supporting check only; the owner-only socket directory is the boundary."""
    if not hasattr(os, 'getuid'):
        return True
    try:
        if sys.platform.startswith('linux'):
            _, uid, _ = struct.unpack('3i', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        elif sys.platform == 'darwin':
            # struct xucred from LOCAL_PEERCRED: version, then the effective uid.
            _, uid = struct.unpack_from('II', connection.getsockopt(0, 1, 76))
        else:
            return True
    except (OSError, struct.error):
        return False
    return uid == os.getuid()


def _refuse(pending):
    """Best effort, never blocking: the refusal line, if any, before the close (R7b). Only a peer of
    this account reached this point (checked at accept); a write that does not fit is simply dropped."""
    if pending.refusal is None:
        return
    try:
        pending.connection.send(refusal_frame(pending.refusal))
    except OSError:
        pass


def _exclusive_hint_lock(directory):
    """The project's hint lock (`project_host_client.HINT_LOCK`), held exclusively: its descriptor,
    which the caller closes to release it. Its holders keep it briefly, so a few seconds' retries."""
    descriptor = os.open(directory / 'hint.lock', os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        for attempt in range(500):
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return descriptor
            except BlockingIOError:
                if attempt == 499:
                    raise HistoryError('history_writer_busy') from None
                time.sleep(0.01)
    except BaseException:
        os.close(descriptor)
        raise


def write_owner_file(path, body):
    """Replace one owner-only state file atomically; the parent is already checked."""
    staged = path.with_name(path.name + '.' + str(os.getpid()) + '.new')
    try:
        staged.unlink()  # Only a dead process with this PID could have left it.
    except FileNotFoundError:
        pass
    descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        if os.write(descriptor, body) != len(body):
            raise OSError()
        os.fsync(descriptor)
        os.replace(staged, path)
    except BaseException:
        try:
            staged.unlink()
        except OSError:
            pass
        raise
    finally:
        os.close(descriptor)


class EnrolledFrontend:
    """Listeners and the enrollment step shared by every service host.

    ``attach(kind, connection, token)`` hands a verified connection to its
    service and raises to refuse it. Tokens are plain objects; ``context(token)``
    is the only way back to what the preamble established.
    """

    def __init__(self, verifier, limits, attach, proofs, *, clock_ns=time.monotonic_ns):
        if (type(verifier) is not EnrollmentVerifier or type(limits) is not ServiceHostLimits
                or not callable(attach) or not callable(clock_ns) or not isinstance(proofs, Path)):
            raise HistoryError('history_invalid_input')
        limits.__post_init__()
        self._verifier, self._limits, self._attach, self._clock_ns = verifier, limits, attach, clock_ns
        self._proofs, self._next_prune_ns = proofs, 0
        self.last_enrolled_ns = clock_ns()
        self._lock = threading.Lock()
        self._contexts, self._pending, self._listeners = {}, [], []
        self._closed = False

    def listen(self, path, kind):
        if len(os.fsencode(path)) > MAX_SOCKET_PATH_BYTES:
            raise HistoryError('history_invalid_input')
        # O10 UP-1: no umask change here; the umask is process-wide, so another thread's mkdir(0o700)
        # during this bind came out 0o600 and its owner-only check refused it. Nobody else can reach
        # the socket before the chmod below: its directory must be the owner's alone.
        _assert_no_symlink_components(path.parent)
        _check_owner_mode(path.parent, directory=True)
        try:
            if stat.S_ISSOCK(path.lstat().st_mode):
                path.unlink()  # Left by an earlier start; the caller holds the owner lock now.
        except FileNotFoundError:
            pass
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            listener.bind(str(path))
        except BaseException:
            listener.close()
            raise
        self._listeners.append((listener, kind, path))
        path.chmod(0o600)
        listener.listen(min(64, self._limits.pending_connections))
        listener.setblocking(False)

    def context(self, token):
        with self._lock:
            entry = self._contexts.get(token)
            if self._closed or entry is None or self._clock_ns() >= entry.deadline_ns:
                return None
            return entry

    def _accept(self):
        # Each listener has its own unenrolled budget, and the first to be
        # served rotates, so a flood on one endpoint cannot starve another.
        if self._listeners:
            self._listeners.append(self._listeners.pop(0))
        for listener, kind, _ in self._listeners:
            waiting = sum(1 for pending in self._pending if pending.kind == kind)
            while waiting < self._limits.pending_connections:
                try:
                    connection, _ = listener.accept()
                except OSError:  # Includes nothing waiting.
                    break
                connection.setblocking(False)
                if not _peer_is_owner(connection):
                    connection.close()
                    continue
                self._pending.append(_Pending(connection, kind, self._clock_ns() + self._limits.enrollment_timeout_ns))
                waiting += 1

    def _enroll(self, pending):
        """Return True once this connection has been attached or must be closed."""
        connection = pending.connection
        if self._clock_ns() >= pending.deadline_ns:
            pending.refusal = 'service_refused_late'
            return True  # Absolute: a line that completes late is still late.
        try:
            seen = connection.recv(MAX_PREAMBLE_BYTES, socket.MSG_PEEK)
        except (BlockingIOError, InterruptedError):
            return False
        except OSError:
            return True
        newline = seen.find(b'\n')
        if newline < 0:
            # Bytes without a line end never extend the absolute deadline.
            if seen and len(seen) >= MAX_PREAMBLE_BYTES:
                pending.refusal = 'service_refused_enrollment'
            return not seen or len(seen) >= MAX_PREAMBLE_BYTES
        try:
            # Consume exactly the preamble; the request frame stays queued for the service.
            line = connection.recv(newline + 1)
            if line != seen[:newline + 1]:
                return True
            enrolled = self._verifier.verify(line[:-1])
        except EnrollmentError:
            pending.refusal = 'service_refused_enrollment'  # never why: the reason is fixed
            return True
        except OSError:
            return True
        token = object()
        now = self._clock_ns()
        with self._lock:
            self._release_locked(now)
            if self._closed or len(self._contexts) >= self._limits.contexts:
                pending.refusal = 'service_refused_unavailable' if self._closed else 'service_refused_busy'
                return True
            self._contexts[token] = EnrolledContext(enrolled, pending.kind, now + self._limits.context_lifetime_ns,
                                                    connection)
        try:
            self._attach(pending.kind, connection, token)
        except Exception as error:
            with self._lock:
                self._contexts.pop(token, None)
            pending.refusal = ('service_refused_busy' if getattr(error, 'reason_code', None) == 'account_busy'
                               else 'service_refused_unavailable')
            return True
        pending.connection = None  # Custody moved to the service.
        self.last_enrolled_ns = now
        return True

    def _release_locked(self, now):
        # A service closes the socket when its one exchange ends; that frees
        # the context at once instead of holding a slot until its deadline.
        for token in [key for key, entry in self._contexts.items()
                      if now >= entry.deadline_ns or entry.connection.fileno() < 0]:
            del self._contexts[token]

    def step(self):
        now = self._clock_ns()
        with self._lock:
            self._release_locked(now)
        if now >= self._next_prune_ns:
            self._next_prune_ns = now + 10_000_000_000
            prune_proofs(self._proofs, older_than_seconds=4 * self._limits.enrollment_window_ms / 1000)
        self._accept()
        remaining = []
        for pending in self._pending:
            if self._enroll(pending):
                if pending.connection is not None:
                    _refuse(pending)
                    pending.connection.close()
            else:
                remaining.append(pending)
        self._pending = remaining

    def engaged(self):
        """S13d-1: whether any connection is being enrolled or is attached; no client means nothing to poll fast for."""
        with self._lock:
            return bool(self._pending or self._contexts)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._contexts.clear()
        for pending in self._pending:
            if pending.connection is not None:
                pending.refusal = 'service_refused_unavailable'
                _refuse(pending)
                pending.connection.close()
        self._pending = []
        for listener, _, path in self._listeners:
            listener.close()
            try:
                path.unlink()
            except OSError:
                pass
        self._listeners = []


def _admitting(host):
    """UPD-0888-13: a host's request (a run's control or driver connection, an orchestration, result or history
    request) is about to be admitted. A waiting idle-only stop is cancelled (nothing is ended: the service stays and,
    withdrawn, stops by itself once idle). False once an idle-only stop is committed: nothing more is admitted."""
    gate = getattr(host, '_stop_gate', None)
    if gate is None:
        return True
    with gate:
        state = getattr(host, '_update_stop_requested', False)
        if state == 'if_idle':
            host._update_stop_requested = state = False
        return state != 'idle'


class ProjectServiceHost:
    def __init__(self, state, project_root, scope, open_history, runtime_limits, limits, *, clock_ns=time.monotonic_ns,
                 bundle_root=None):
        if (type(state) is not CollectorPaths or type(scope) is not OrchestrationScope
                or type(runtime_limits) is not ProjectRuntimeLimits or type(limits) is not ServiceHostLimits
                or scope.runtime_digest != COLLECTOR_RUNTIME_DIGEST or not callable(open_history) or not callable(clock_ns)):
            raise HistoryError('history_invalid_input')
        limits.__post_init__()
        self._state, self._clock_ns = state, clock_ns
        self._scope = OrchestrationScope(**scope.as_data())
        self._pid, self._thread = os.getpid(), threading.current_thread()
        self._closed = self._published = self._issued = False
        self._runtime = self._frontend = self._lock_fd = self._driver = None
        # UPD-0888-8: an update's bare stop is granted (on the writer thread, which authorizes requests) only while the
        # last finished owner pass held no work; the owner thread rechecks after every pass and withdraws a granted
        # idle-only stop if work was admitted meanwhile. Until a first pass has finished, work counts as held.
        # UPD-0888-13: the grant ('if_idle') is a request only. It is acted on at `update_stop_due` (the owner thread,
        # under this gate), which rechecks held work and commits ('idle') or cancels it; every request admitted for a
        # host while it waits cancels it, and once committed nothing more is admitted. True: the consented
        # lose_running stop.
        self._stop_gate = threading.Lock()
        self._work_seen, self._update_stop_requested = True, False
        try:
            self._project_root = _canonical_project_root(Path(project_root))
            directory = runtime_directory(state, self._project_root)
            self._endpoints = {kind: directory / {'control': 'c.sock', 'project': 'p.sock', 'driver': DRIVER_ENDPOINT}[kind]
                               for kind in _KINDS}
            self._hint = state.root / 'client-runtimes' / (keyed_digest(state.digest_key(), str(self._project_root)) + '.json')
            if any(len(os.fsencode(path)) > MAX_SOCKET_PATH_BYTES for path in self._endpoints.values()):
                raise HistoryError('history_invalid_input')
            # The runtime takes the project's exclusive writer lock first, so a
            # second host refuses here, before it can touch another host's files.
            self._runtime = ProjectRuntime(self._scope, open_history, runtime_limits,
                orchestration_authorizer=self._authorize_orchestration, ingress_authorizer=self._authorize_ingress,
                history_authorizer=self._authorize_history, control_authorizer=self._authorize_control,
                result_authorizer=self._authorize_result,
                clock_ns=clock_ns)
            for path in (directory.parent, directory, self._hint.parent):
                path.mkdir(mode=0o700, exist_ok=True)
                _assert_no_symlink_components(path)
                _check_owner_mode(path, directory=True)
            # Sockets, hint and capability are keyed by the project root, the
            # writer lock by its history. This lock makes the root exclusive
            # too, whatever history a second host was handed.
            # CI2: from before it takes the host lock until a dead host's hint is withdrawn, this host
            # holds the hint lock, which a client reading the hint with its host's liveness shares:
            # no client sees the dead host's hint with this host's lock and takes them for a service.
            hint_lock = _exclusive_hint_lock(directory)
            try:
                descriptor = os.open(directory / 'host.lock', os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
                os.fchmod(descriptor, 0o600)
                self._lock_fd = descriptor
                # A client's liveness probe holds a shared lock for an instant; a
                # live host holds this one for good. Retry briefly to tell them apart.
                for attempt in range(20):
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if attempt == 19:
                            raise HistoryError('history_writer_busy') from None
                        time.sleep(0.01)
                # A dead host's hint would make this one look served before it listens.
                try:
                    self._hint.unlink()
                except FileNotFoundError:
                    pass
            finally:
                os.close(hint_lock)
            proofs = proof_directory(self._endpoints['project'])
            prepare_proof_directory(proofs)
            key = issue_capability(state, self._project_root, 'host')
            self._issued = True
            self._frontend = EnrolledFrontend(
                EnrollmentVerifier(key, 'host', self._scope.supervisor_generation, proofs,
                                   window_ms=limits.enrollment_window_ms, max_nonces=limits.max_nonces),
                limits, self._attach, proofs, clock_ns=clock_ns)
            if bundle_root is not None:
                from .project_driver import RunDriver
                self._driver = RunDriver(state, self._project_root, bundle_root, self._scope, self._runtime,
                                         history_endpoint=self._endpoints['project'])
                self._driver._enrolled = self._enrolled_control
            for kind in _KINDS:
                self._frontend.listen(self._endpoints[kind], kind)
            self._publish()
        except BaseException as error:
            try:
                self.close()
                # No serve_project caller receives a failed constructor to
                # drain it. Finish the same bounded drain here, retaining the
                # host acknowledgement lock while the writer still owns its store.
                end = time.monotonic() + 10
                while not self.threads_stopped() and time.monotonic() < end:
                    time.sleep(0.01)
                self.settle_lost_runs_later()
            except BaseException:
                pass  # Preserve the original startup failure.
            if isinstance(error, (StateError, EnrollmentError, OSError, ValueError)):
                raise HistoryError('history_service_unavailable') from None
            raise

    def _owner(self):
        if self._pid != os.getpid() or self._thread is not threading.current_thread():
            raise HistoryError('history_wrong_owner')

    def _attach(self, kind, connection, token):
        if kind != 'project' and self._frontend.context(token).enrolled.host_client == OWNER_CLIENT:
            # The owner's terminal has learning commands only; it controls and drives no run.
            raise HistoryError('history_not_authorized')
        if kind != 'project' and not _admitting(self):
            raise HistoryError('history_service_unavailable')  # UPD-0888-13: committed to an idle-only stop
        if kind == 'control':
            self._runtime.attach_control(connection, token)
        elif kind == 'project':
            self._runtime.attach_project(connection, token)
        elif self._driver is not None:
            self._driver.handle(connection, self._frontend.context(token).enrolled)
        else:
            raise HistoryError('history_service_unavailable')

    def _enrolled_control(self, token):
        entry = self._frontend.context(token) if self._frontend is not None else None
        if entry is None or entry.kind != 'control' or entry.enrolled.role != 'host':
            return None
        return entry.enrolled

    def _authorize_control(self, request, token):
        """Status and cancellation of a run, only for the host class that owns it."""
        enrolled = self._enrolled_control(token)
        if (enrolled is None or self._driver is None or request.operation not in {'project.status', 'project.cancel'}
                or hashlib.sha256(encode_control_request(request)).hexdigest() != enrolled.request_digest
                or not self._driver.owns(request.target, enrolled.host_client) or not _admitting(self)):
            return None
        return ControlAuthorization(ControlScope(**self._scope.as_data()), request.target, service_request_digest(request),
                                    frozenset({'project.status', 'project.cancel'}))

    def _publish(self):
        value = {'schema_version': 1,
            'project_root_digest': keyed_digest(self._state.digest_key(), str(self._project_root)),
            'scope': self._scope.as_data(), 'dispatch_endpoint': str(self._endpoints['control']),
            'result_endpoint': str(self._endpoints['project'])}
        earlier = self._stored(lambda lane: lane.earlier_runtimes())
        if earlier:
            value['earlier_runtime_digests'] = earlier
        account = account_endpoint_path(self._state)
        try:
            # Name the account endpoint only while one exists; it is a hint either way.
            if stat.S_ISSOCK(account.lstat().st_mode):
                value.update(schema_version=2, account_endpoint=str(account))
        except OSError:
            pass
        # Publication and a client's withdrawal of another version's hint take this
        # lock in turn, so a hint published here is never the one being withdrawn.
        descriptor = _exclusive_hint_lock(self._endpoints['control'].parent)
        try:
            write_owner_file(self._hint, canonical_json(value))
        finally:
            os.close(descriptor)
        self._published = True

    def _authorize_ingress(self, raw, token, phase):
        # Runs on the ingress thread for the request and again before each send.
        entry = self._frontend.context(token) if self._frontend is not None else None
        return (entry is not None and entry.kind == 'project' and phase in {'request', 'publication'}
                and type(raw) is bytes and hashlib.sha256(raw).hexdigest() == entry.enrolled.request_digest)

    def _authorize_orchestration(self, request, token):
        entry = self._frontend.context(token) if self._frontend is not None else None
        if (entry is None or entry.kind != 'project' or entry.enrolled.role != 'host'
                or entry.enrolled.host_client == OWNER_CLIENT):
            return None
        scope = self._scope
        operations = ORCHESTRATION_OPERATIONS
        if request.scope != scope:
            if (request.operation == 'orchestration.open' or not self._stored(lambda lane:
                    lane.adopted_orchestration_scope(request.scope, request.payload.get('orchestration_handle'),
                                                    entry.enrolled.host_client))):
                return None
            scope = request.scope
            from .project_takeover import ADOPTED_ORCHESTRATION_OPERATIONS
            operations = ADOPTED_ORCHESTRATION_OPERATIONS
        if not _admitting(self):
            return None
        return OrchestrationAuthorization(scope, orchestration_request_digest(request),
                                          entry.enrolled.host_client, operations)

    def _stored(self, read, *, plain=False):
        """D1 (RS-D-2): a run's record context, read from the project store on the writer thread (where every
        authorizer of this host's project services runs), never from the driver's memory. None when it is not this
        host class's or does not verify; with `plain`, a refusal worth naming is raised as it is."""
        if self._driver is None or self._runtime is None:
            return None
        lane = self._runtime.persistence
        try:
            # S37-R8b-8a: on the writer thread, also when asked from the owner thread (the hint's publication).
            return lane.read_on_writer(read) if type(lane) is ResultPersistenceLane else read(lane)
        except HistoryError as error:
            if plain and error.reason_code in (_PLAIN_CONTEXT_REFUSALS if plain is True else plain):
                raise
            return None
        except Exception:
            return None

    def _authorize_result(self, request, token):
        """A run's own result, read by the host class that dispatched it (its stored context names that class)."""
        entry = self._frontend.context(token) if self._frontend is not None else None
        if (entry is None or entry.kind != 'project' or entry.enrolled.role != 'host'
                or entry.enrolled.host_client == OWNER_CLIENT
                or self._stored(lambda lane: lane.stored_result_context(request.binding,
                                                                        entry.enrolled.host_client)) is None
                or not _admitting(self)):
            return None
        # RS-B-B4t-2.1: an earlier runtime's attempt only along this store's own takeover chain.
        adopted = (request.binding.runtime_digest != self._scope.runtime_digest
                   and _own_lineage(self, request.binding, self._scope.runtime_digest))
        return ResultReadAuthorization(request.binding, request.result_digest, result_read_request_digest(request),
                                       predecessor_custody=adopted)

    def _authorize_history(self, request, token):
        """Open scope from the originals sent with the request; a run's records and result admission."""
        entry = self._frontend.context(token) if self._frontend is not None else None
        if entry is None or entry.kind != 'project' or entry.enrolled.role != 'host':
            return None
        if request.operation == 'service.stop_for_update':
            if (entry.enrolled.host_client != OWNER_CLIENT
                    or entry.enrolled.request_digest != history_request_digest(request)):
                return None
            if request.payload.get('lose_running') is True:
                # The busy plan the owner accepted: setup's warning said this project's running child ends as lost
                # (docs/troubleshooting.md, 'Update hand-over'), so the stop does not wait for held work.
                with self._stop_gate:
                    self._update_stop_requested = True
            else:
                # UPD-0888-8: otherwise the final no-child decision is this service's own: it refuses while it holds a
                # run (a child starting or running, a claim in flight, unfinished work for one), as its withdrawn hint
                # already waits for. The hand-over then waits for it to stop by itself. UPD-0888-13: a grant is only a
                # request; `update_stop_due` decides it where it is acted on. A stop already committed is kept.
                with self._stop_gate:
                    if getattr(self, '_update_stop_requested', False) in (False, 'if_idle'):
                        if self._work_seen:
                            raise HistoryError('history_orchestration_pending')
                        self._update_stop_requested = 'if_idle'
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request),
                                        'host', frozenset({request.operation}))
        if request.operation == 'service.stop_for_restart':
            # UNF-2b: the final no-child decision is this service's own, at stop time: its journal closes its launch
            # gate (no claim intent, spawn or container creation after it) only if nothing moved on since the proof.
            if (entry.enrolled.host_client != OWNER_CLIENT
                    or entry.enrolled.request_digest != history_request_digest(request)):
                return None
            # FIX-R1 M1: the journal refuses while any child may be starting or alive, whatever the digest; H1: the
            # stop is only requested here and begins at the next serve pass (`service_stop_due` -> `stopping_for_update`)
            # while its window is open, else it is withdrawn and the gate reopens.
            # FIX-R2 P2: decided by the command's own deadline (its wall-clock `decide_by_ms`, turned into this
            # process's monotonic time now), and never later than the journal's own cap: a decision the command has
            # given up on is refused, so a late decision never stops this service.
            try:
                remaining = (request.payload['decide_by_ms'] - time.time_ns() // 1_000_000) / 1000
                deadline = time.monotonic() + remaining
                stopping = (remaining > 0 and self._driver is not None
                            and self._driver.close_for_restart(request.payload['proof_digest'], deadline))
            except Exception:
                stopping = False
            if stopping:
                # Merge review C3: set under the stop gate, as the act point withdraws it under the gate (the flag
                # race inherited from UNFREEZE: a new request's flag could be cleared by a pass withdrawing an expired
                # one); kept with the request it is for, so the command can be told if an update's stop won.
                # Final review R3 (BATCH-0888-3): the journal closed its gate above, outside this gate, so the owner
                # thread may already have acted on an update's stop in between, without this request: then the
                # service is already leaving for the update, and this request is recorded as superseded here.
                with self._stop_gate:
                    self._restart_request = (request.payload['proof_digest'], request.payload['decide_by_ms'])
                    if getattr(self, '_stop_acted', None) == 'update':
                        self._note_restart_stop('superseded')
                    else:
                        self._restart_stop_requested = True
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request),
                                        'host', frozenset({request.operation}), restart_stop=stopping is True)
        if entry.enrolled.host_client == OWNER_CLIENT and request.operation not in OWNER_HISTORY_OPERATIONS:
            return None
        if entry.enrolled.host_client != OWNER_CLIENT and not _admitting(self):
            return None
        if request.operation == 'history.read_record':
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                        frozenset({'history.read_record'}))
        if request.operation == 'history.admit_host_result':
            try:
                binding = decode_host_result_reference(request.payload).binding
            except Exception:
                return None
            original = self._stored(lambda lane: lane.stored_result_context(binding, entry.enrolled.host_client),
                                    plain=True)
            if original is None:
                return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                        frozenset({'history.admit_host_result', 'history.read_record'}),
                                        host_result_context=original)
        if request.operation == 'history.learning_evaluation' and request.payload['action'] == 'calibrate':
            record = request.payload['arguments']['record']
            try:
                valid = CollectorClient(self._state.socket, timeout=10).verify_owner_record(
                    self._project_root, record,
                    base64.b64decode(request.payload['arguments']['signature_b64'], validate=True))
            except Exception:
                return None
            if valid is not True:
                return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request),
                'host', frozenset({request.operation}), learning_grant_digest=content_digest(record))
        if request.operation == 'history.learning_evaluation' and request.payload['action'] in {'start_canary', 'promote'}:
            # The account owner checks its current public key; no key access in this service.
            grant = request.payload['arguments']['grant']
            try:
                valid = CollectorClient(self._state.socket, timeout=10).verify_owner_record(
                    self._project_root, grant, base64.b64decode(grant['signature_b64'], validate=True))
            except Exception:
                return None
            if valid is not True:
                return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request),
                'host', frozenset({request.operation}), learning_grant_digest=content_digest(grant))
        if request.operation in {'history.learning_cycle', 'history.learning_report', 'history.learning_review_case',
                                 'history.learning_evaluation', 'history.learning_routing',
                                 'history.orchestration_report', 'history.capacity_report', 'history.holds_report',
                                 'history.capacity_diagnostics',
                                 'history.orchestration_counts', 'history.run_usage',
                                 'history.takeover_report'}:
            # The project's own learning: any enrolled primary of this project may run and
            # read it. Reviewing a case is the owner's command, by the same convention as
            # every earlier version (the installed deny rules keep it from model sessions).
            # O0c M1, M3: the capacity report also says which run slots this host can no longer free.
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                        frozenset({request.operation}),
                                        run_slots=self.stuck_run_slots()
                                        if request.operation == 'history.capacity_report' else None,
                                        warm_up=None if self._driver is None or request.operation != 'history.capacity_report'
                                        else self._driver.warm_up(),
                                        preparation_cleanup_pending=None
                                        if self._driver is None or request.operation != 'history.capacity_report'
                                        else self._driver.pending_cleanup(),
                                        preparation_cleanup_unlocated=None
                                        if self._driver is None or request.operation != 'history.capacity_report'
                                        else self._driver.unlocated_cleanup(),
                                        dispatch_failure=None
                                        if self._driver is None or request.operation != 'history.capacity_report'
                                        else self._driver.dispatch_failure())
        if request.operation == 'history.learning_feedback':
            # The authority is the owner's signature over this record, checked by the
            # account owner that holds the owner key; this process never reads that key.
            try:
                valid = CollectorClient(self._state.socket, timeout=10).verify_owner_record(
                    self._project_root, request.payload['record'],
                    base64.b64decode(request.payload['signature_b64'], validate=True))
            except Exception:
                return None
            if valid is not True:
                return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                        frozenset({request.operation}))
        if request.operation == 'history.result_reference':
            # D1: a published attempt of this host class, named by its run handle, attempt and open inputs.
            payload = request.payload
            original = self._stored(lambda lane: lane.stored_attempt_context(
                payload['run_handle'], payload['attempt'], entry.enrolled.host_client, payload['inputs_digest']),
                plain=_PLAIN_REFERENCE_REFUSALS)
            if original is None or not _own_lineage(self, original.binding, request.runtime_digest):
                return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                        frozenset({request.operation}), host_result_context=original)
        if request.operation == 'history.stored_route':
            # RS-B-B4t-2.1: a published attempt of this host class, named by its run handle and attempt alone; only
            # its stored route is returned, and the record that follows names and checks the inputs.
            payload = request.payload
            original = self._stored(lambda lane: lane.stored_attempt_route(
                payload['run_handle'], payload['attempt'], entry.enrolled.host_client),
                plain=_PLAIN_REFERENCE_REFUSALS | {'history_unrecordable_host_class'})
            if original is None or not _own_lineage(self, original.binding, request.runtime_digest):
                return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                        frozenset({request.operation}), host_result_context=original)
        if request.operation in {'history.worker_input', 'history.routing_evidence'}:
            # About a run this host class recorded: its originals are the ones the store keeps for it.
            worker = self._stored(lambda lane: lane.stored_worker_context(
                request.payload.get('host_outcome_digest'), entry.enrolled.host_client))
            if worker is None:
                return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                        frozenset({request.operation}), host_result_context=worker)
        if request.operation in {'history.qa_scope', 'history.issue_qa_checks', 'history.commit_qa', 'history.qa_details'}:
            # QA of a worker and its verifier, both recorded by this host class: the
            # originals are the ones the store keeps for them, never request JSON.
            try:
                bindings = [AttemptBinding(**request.payload[name + '_binding']) for name in ('worker', 'verifier')]
            except Exception:
                return None
            pair = [self._stored(lambda lane, binding=binding: lane.stored_result_context(
                binding, entry.enrolled.host_client, recorded=True)) for binding in bindings]
            if None in pair:
                return None
            qa = OperationalQAContext(*pair)
            check = None
            if request.operation == 'history.issue_qa_checks':
                try:
                    supplied = parse_bounded_json(entry.enrolled.context or b'', max_bytes=MAX_CONTEXT_BYTES)
                    if supplied.keys() != {'purpose', 'report'} or supplied['purpose'] != 'checks':
                        return None
                    check = OperationalCheckContext(qa, supplied['report'])
                    check.snapshot()
                except Exception:
                    return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                        frozenset({request.operation}), operational_qa_context=qa,
                                        operational_check_context=check)
        if request.operation != 'history.open_scope' or entry.enrolled.context is None:
            return None
        try:
            original = parse_bounded_json(entry.enrolled.context, max_bytes=MAX_CONTEXT_BYTES)
            if (original.keys() != {'purpose', 'orchestration_handle', 'assignment', 'task', 'route', 'parent_grant'}
                    or original['purpose'] != 'open'
                    or original['orchestration_handle'] != request.payload.get('orchestration_handle')):
                return None
            # A verifier binds the worker this host recorded for that outcome; none, no open.
            digest = original['task'].get('verification_for_outcome') if type(original['task']) is dict else None
            worker = None
            if digest is not None:
                worker = self._stored(lambda lane: lane.stored_worker_context(
                    digest, entry.enrolled.host_client, orchestration_handle=original['orchestration_handle']))
                if worker is None:
                    return None
            prospective = OpenScopeContext(self._scope, original['orchestration_handle'], original['assignment'],
                                           original['task'], original['route'], original['parent_grant'], worker)
            prospective.snapshot()
        except Exception:
            return None
        return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request), 'host',
                                    frozenset({'history.open_scope'}), open_scope_context=prospective)

    def serve_once(self):
        self._owner()
        if self._closed:
            raise HistoryError('history_service_unavailable')
        try:
            self._frontend.step()
            self._runtime.run_once()
            if self._driver is not None:
                self._driver.step()
        except BaseException:
            with self._stop_gate:
                self._work_seen = True
                if self._update_stop_requested == 'if_idle':
                    self._update_stop_requested = False  # UPD-0888-13: a failed pass withdraws a waiting idle-only stop
            raise
        held = self.work_held()
        with self._stop_gate:
            self._work_seen = held
            if held and self._update_stop_requested == 'if_idle':
                # UPD-0888-8: work admitted after an idle-only stop was granted keeps this service; nothing is ended.
                self._update_stop_requested = False

    def serve(self, stopped, *, idle_seconds=FAST_PASS_SECONDS, pacer=None):
        """Serve until stopped, pausing between passes as `PassPacer` decides (S13d-1)."""
        pacer = PassPacer(idle_seconds) if pacer is None else pacer
        while not stopped():
            self.serve_once()
            time.sleep(pacer.wait_seconds(self.engaged()))

    def engaged(self):
        """Whether a client is connecting or attached, or a run or folder removal is held here."""
        self._owner()
        return self._frontend.engaged() or self.holding()

    def endpoints(self):
        return {kind: str(path) for kind, path in self._endpoints.items()}

    def withdrawn(self):
        """True once this host's lock file or hint has been removed from under it."""
        self._owner()
        try:
            return os.fstat(self._lock_fd).st_nlink == 0 or not self._hint.exists()
        except (OSError, TypeError):
            return True

    def stopping_for_update(self):
        """Not a read: it ACTS on learning-restart-service's accepted stop. For an update's stop it only reads whether
        one was granted (waiting, committed or the consented lose_running stop) and decides nothing. Otherwise, for
        the restart's accepted stop (FIX-R1 H1), this is where that stop begins: committed only while its launch gate's
        window is open; once that has ended it is withdrawn (the gate is open again) and this service serves on.
        BATCH-0888 merge: call it only from `service_stop_due`, under the stop gate after the update's stop was
        decided (the update wins); any other caller would act on the restart without that decision."""
        if getattr(self, '_update_stop_requested', False):
            return True
        if getattr(self, '_restart_stop_requested', False):
            try:
                committed = self._driver is not None and self._driver.commit_restart_stop()
            except Exception:
                committed = False
            if committed:
                if getattr(self, '_stop_acted', None) is None:
                    # BATCH-0888-3 (final review R1): recorded once, before this service leaves (its host lock is
                    # released only then), so the command reports 'stopped' only from this positive record.
                    self._stop_acted = 'restart'
                    self._note_restart_stop('committed')
                return True
            self._restart_stop_requested = False
        return False

    def update_stop_due(self):
        """UPD-0888-13: where an update's stop is acted on (the owner thread, which also starts runs). A waiting
        idle-only stop is decided here, under the stop gate every admission takes: held work cancels it (nothing is
        ended), otherwise it is committed and nothing more is admitted. The lose_running stop is acted on as granted."""
        self._owner()
        with self._stop_gate:
            return self._update_stop_due_locked()

    def _update_stop_due_locked(self):
        if self._update_stop_requested == 'if_idle':
            self._update_stop_requested = False if self.work_held() else 'idle'
        return bool(self._update_stop_requested)

    def service_stop_due(self):
        """BATCH-0888 merge: the serve loop's one act point for both stop kinds, each with its own checks. Under the
        stop gate (every update grant and every admission takes it), the update's stop is decided first exactly as
        `update_stop_due` does; only when no update stop is due is the restart's accepted stop acted on, through
        `stopping_for_update` (its own window and launch gate). Holding the gate across both, no idle-only update grant
        can arrive between the two and be acted on undecided; a restart request neither cancels nor commits an update
        grant (it admits no work), and an update grant neither opens nor closes the restart's launch gate.

        Merge review C3: when the update's stop wins, an accepted restart stop is never begun: it is withdrawn here
        (its gate stays closed until this service has left, then the journal goes with it) and the service records,
        before its host lock is released, that this request's stop was not its own. Final review R1-R3
        (BATCH-0888-3): the first stop acted on is kept (`_stop_acted`), and the restart's own stop is recorded too
        when it begins; learning-restart-service reports `stopped` only from that record, `service_stopped_for_update`
        only from the superseded record once the lock is released, and an unknown cause when neither could be
        written or read."""
        self._owner()
        with self._stop_gate:
            if self._update_stop_due_locked():
                if getattr(self, '_stop_acted', None) is None:
                    self._stop_acted = 'update'
                if getattr(self, '_restart_stop_requested', False):
                    self._restart_stop_requested = False
                    if self._stop_acted == 'update':
                        self._note_restart_stop('superseded')
                return True
            return self.stopping_for_update()

    def _note_restart_stop(self, kind):
        """Under the stop gate: record for the restart request (`_restart_request`) which stop this service acted on.
        Best effort: a record that cannot be written (or no request) is reported by the command as an unknown cause,
        never as its own stop (final review R1)."""
        request = getattr(self, '_restart_request', None)
        if request is None:
            return
        try:
            from . import service_restart
            note = service_restart.note_restart_committed if kind == 'committed' else service_restart.note_superseded
            note(self._endpoints['project'].parent, *request)
        except Exception:
            pass

    def exhausted(self):
        self._owner()
        return self._driver is not None and self._driver.exhausted()

    def replacing(self):
        """O0c M3: this host holds slots it will never free and no run is under way; it stops once idle."""
        self._owner()
        return self._driver is not None and self._driver.replace_when_idle()

    def client_idle_ns(self):
        """Time since the last enrolled connection, whatever this host holds."""
        return max(0, self._clock_ns() - self._frontend.last_enrolled_ns)

    def stuck_run_slots(self):
        """O0c M1, M3: (slots held that nothing here will free, the run slots there are), for status."""
        from .project_driver import PREPARATION_SLOTS
        return (0 if self._driver is None else self._driver.stuck_slots(), PREPARATION_SLOTS)

    def work_held(self):
        """Whether any run or unfinished work for one is held here (never a folder removal still owed)."""
        self._owner()
        runtime = self._runtime
        return bool(len(runtime.pool._jobs) or len(runtime.persistence._jobs)
                    or (self._driver is not None and self._driver.busy()))

    def holding(self):
        """Whether this host must keep serving: work held, or a folder removal it still owes.

        An update or uninstall that withdrew this host does not wait for the removal (`work_held`): it is
        recorded durably and the next service carries it on (PREPCLEAN-4, decisions 309 and 129.2)."""
        self._owner()
        return self.work_held() or (self._driver is not None and self._driver.pending_cleanup() > 0)

    def faulted(self):
        """O10 D13: whether this host's result writer faulted; it then stops and settles nothing itself."""
        self._owner()
        persistence = self._runtime.persistence
        return persistence is not None and persistence.faulted()

    def settle_lost_runs_later(self):
        """O10 D13: once closed with every thread stopped, free the journal lock and settle nothing here:
        the next host settles this one's runs as those of a stopped instance."""
        if self.threads_stopped():
            if self._driver is not None:
                self._driver.settle_on_exit(settle=False)
            self._release_host_lock()

    def idle_ns(self):
        """Time since the last enrolled connection, or 0 while any run is held."""
        if self.holding():
            return 0
        return max(0, self._clock_ns() - self._frontend.last_enrolled_ns)

    def close(self):
        """Withdraw the hint and capability first, then stop intake and the runtime."""
        self._owner()
        if self._closed:
            return
        self._closed = True
        if self._published:
            try:
                self._hint.unlink()
            except OSError:
                pass
        if self._issued:
            revoke_capability(self._state, self._project_root, 'host')
        if self._frontend is not None:
            self._frontend.close()
        if self._driver is not None:
            self._driver.close()
        if self._runtime is not None:
            self._runtime.request_close()

    def _release_host_lock(self):
        # S13d-3: stop_project_host treats this lock's release as the stopped
        # acknowledgement. Keep it through writer drain and final settlement.
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    def threads_stopped(self):
        self._owner()
        return self._closed and (self._runtime is None or self._runtime.threads_stopped())

    def settle_lost_runs(self):
        """Once closed with every thread stopped: settle this host's own lost runs, then free its journal lock.

        A host whose threads did not stop keeps the lock until its process
        ends, so no later host settles a run one of them may still launch.
        """
        if not self.threads_stopped():
            return False
        # RS-E E2a-8: True only once every thread stopped and final settlement ran to its end.
        try:
            return self._driver is None or self._driver.settle_on_exit() is True
        finally:
            # S13d-3: the lock was held through the writer drain and this one final settlement attempt. Every
            # thread has stopped, so nothing of this host's is left to disturb; a run it could not settle is the
            # next host's to settle (as before this step), and that host must not find this one still holding it.
            self._release_host_lock()
