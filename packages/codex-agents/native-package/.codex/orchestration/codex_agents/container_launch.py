"""C2: a run's container is recorded before its launch, and its deadline is set on the container.

PLAN-0.4.0-supervisor-slices.md, slice C2 (closes RS-C-1 and RS-C-2 reduced, RS-12, D7, gap C7);
owner decision PLAN-0.4.0.md "Containment decided". It wires the container primitive
(`container_runtime`, CS-1..6) into the project service's launch path:

- Before the claim is handed to the account, the driver writes the run's `intent`
  (`LaunchJournal.intent`): a fresh launch token, the container's name derived from it and its
  labels (`cocolo.project`, `cocolo.run` = the token, `cocolo.kind=run`), and what a fence needs.
  No intent, no claim. The admitted claim is then recorded on that intent.
- At spawn (`OwnedExecutionRegistry.spawn`) the container is launched through
  `ContainerRuntime.launch`, whose `record` reads the admitted intent back before the container is
  created; its id is written as `started` once podman returns. The run's absolute deadline is set
  on the container itself (podman's `--timeout`, enforced by conmon), so it fires even when the
  service has been killed. The bridge reads the container's output through a local attach command
  (`ContainerRuntime.attach_arguments`).
- At cleanup the container is stopped (`stopping`, then `gone` or `stop_failed`); a run whose
  container is not proven gone is never confirmed clean, so it keeps its slot.

C3 (one stop action, PLAN-0.4.0-supervisor-slices.md): every reason a run is stopped for (the
liveness clock's startup and work silence, absolute deadline, cancel and monitor unavailable; the
run's own end; the service closing; a refused launch) goes through `ContainerLauncher.stop`, which
asks `ContainerRuntime.stop` (SIGTERM, the grace, SIGKILL to every process in the container,
removal, then "gone" asked of the OS) and records the first reason. Stops of one container are
serialized: a request while one is under way joins it, and a container proven gone is never
stopped again. A stop whose answer is not "gone" is `stop_failed`: the run is not confirmed clean
(its slot stays held, status names it and alerts the owner) and the stop is tried again by
`retry_stops`, STOP_RETRY_SECONDS doubling to STOP_RETRY_MAX_SECONDS, while the service runs; the
proof of "gone" is handed to whoever asked (`on_gone`). The detached watchdog is given the
container (`watchdog_config`) and, once its service has died, calls the same stop ONCE under one hard time limit
(decision 49: a thin dead man's switch; it writes its result and exits with a status that says what happened,
and the restarted service finishes whatever is left). Every podman command of the stop tool runs under a guard
that dies with its caller, and the run's own deadline is also podman's `--timeout` when its version supports it
(`StartedContainer.timeout_backstop` says which).

THE SWITCH: `SETTINGS` below. While it is None (as shipped) nothing here is used and every child is
launched as a process, exactly as before. It is flipped by setting it to a `ContainerLaunchConfig`
(the reviewed image, seccomp profile, login selections and optional workspace base) only after IP-C:
S29a, the COCOLO machine, reviewed image and owner's sign-in tests. S26 now routes read-only bridge
commands through the installed adapters and per-run proxy networks; it never enables contained writes.
An earlier instance's container entry is never settled by the process rule: C4's
recovery (`container_recovery`) finds its container by name and label, stops it through the same
stop action (reason `service_lost`) and settles the run (a live service settles its own, see
`project_driver`).

Standard library only.
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import fcntl
import json
import math
import os
from pathlib import Path
import stat
import sys
import threading
import time

from . import user_settings
from .container_runtime import (BUNDLED_SECCOMP_SHA256, DEFAULT_GRACE_SECONDS, DEFAULT_NAME_PREFIX, MAX_TIMEOUT_SECONDS, PODMAN_ENVIRONMENT,
                                PROJECT_LABEL, RUN_LABEL, ContainerLimits, ContainerRuntime, ContainerSpec, MachineSpec,
                                Refusal, StopResult, SubprocessPodman, bind_to_machine, machine_disk_usage)
from .launch_journal import CONTAINER_STOP_REASONS, JournalError, new_token
from .process_tree import RUN_TAG_VARIABLE


@dataclass(frozen=True)
class ContainerLaunchConfig:
    image: str
    seccomp_profile: str
    limits: ContainerLimits = field(default_factory=ContainerLimits)
    workspace_writable: bool = False
    grace_seconds: int = DEFAULT_GRACE_SECONDS
    name_prefix: str = DEFAULT_NAME_PREFIX
    seccomp_sha256: str = BUNDLED_SECCOMP_SHA256
    # Reviewed provider -> CoCoLo login selections, never a child environment setting.
    login_names: tuple[tuple[str, str], ...] = ()
    workspace_base: str | None = None


def read_only_config(config):
    """S26 never enables the separate contained-write path."""
    if config.workspace_writable:
        raise ValueError('S26 container dispatch requires a read-only workspace')
    return config


# C3: a stop whose answer was not "gone" is tried again after this long, doubling up to the cap.
STOP_RETRY_SECONDS = 1.0
STOP_RETRY_MAX_SECONDS = 300.0
# Stops of different containers run at once on at most this many helper threads.
STOP_THREADS = 4


def stop_retry_delay(failures):
    """The wait before the next stop of a container whose last `failures` stops were not "gone"."""
    return min(STOP_RETRY_MAX_SECONDS, STOP_RETRY_SECONDS * 2 ** max(0, min(failures, 64) - 1))


# The switch. None: today's process launch (the default). A ContainerLaunchConfig: every run of a
# project service is launched in a container, recorded before its claim (see the module notes).
SETTINGS: ContainerLaunchConfig | None = None

# S26 activation blockers. Closing each requires reviewed production/native evidence, not a config flag.
# The isolated fake-client probe constructs a launcher directly; production always uses launcher_for.
ACTIVATION_BLOCKERS = (
    ('vm_share_layout', 'VM share layout for bridge scratch, logins and egress has not been verified'),
    ('identity_login_binding', 'admitted identity to login binding has not been verified'),
    ('s20_low_d', 'S20 LOW-D environment read-back and ordinary workspace handling remain open'),
    # S26 review r1 (verifier): every remaining go-live gate is refused in code, not only by SETTINGS staying None.
    ('s20_low_b', 'S20 LOW-B bind-mounted state and secret descendants are not proven unreadable to the child'),
    ('s20_low_c', 'S20 LOW-C complete proxy read-back and reuse trust has not been verified'),
    ('choice6_seccomp_review', 'the Choice 6 seccomp profile security review has not been completed'),
    ('reviewed_image', 'the reviewed child image digest has not been approved for production'),
    ('s29a', 'S29a container limits enforcement evidence has not been accepted'),
)
# HM-1 and every launcher serialize shared proxy policy edits with the SAME process lock.
NETWORK_LOCK = threading.RLock()
# S26 review r1: the policy lock is never waited for without a bound. A launch or HM-1 pass waits at most
# NETWORK_POLICY_WAIT_SECONDS; a release after proven death waits at most NETWORK_RELEASE_WAIT_SECONDS and then
# leaves the durable egress records for HM-1 to sweep (death bookkeeping is never held up by the lock).
NETWORK_POLICY_WAIT_SECONDS = 30.0
NETWORK_RELEASE_WAIT_SECONDS = 2.0
NETWORK_POLICY_POLL_SECONDS = 0.05


class NetworkPolicyBusy(RuntimeError):
    """The shared network policy lock was not free within its bound; nothing was changed."""


@contextmanager
def network_policy(manager, *, wait=None):
    """Serialize S26 proxy edits across the project host AND the collector's HM-1 process, waiting at most `wait`
    seconds (default NETWORK_POLICY_WAIT_SECONDS, read at each call); NetworkPolicyBusy when the lock stays held."""
    limit = max(0.0, NETWORK_POLICY_WAIT_SECONDS if wait is None else float(wait))
    deadline = time.monotonic() + limit
    if not NETWORK_LOCK.acquire(timeout=limit):
        raise NetworkPolicyBusy('the network policy lock is held by another thread of this process')
    try:
        root = Path(manager.records_dir)
        info = root.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or root.resolve() != root):
            raise ValueError('the network records folder is not private')
        fd = os.open(root / 'policy.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077):
                raise ValueError('the network policy lock is not private')
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise NetworkPolicyBusy('the network policy lock is held by another process') from None
                    time.sleep(min(NETWORK_POLICY_POLL_SECONDS, remaining))
            yield
        finally:
            os.close(fd)
    finally:
        NETWORK_LOCK.release()


# S19b-2: why no machine can be used. A container path given one of these issues no podman command at all.
MACHINE_NOT_SET = Refusal('machine_not_set', "No machine is set for CoCoLo in user-settings.json, so no container "
                          "was started. Run setup to create CoCoLo's own machine; your own podman machine is never "
                          'used.')
MACHINE_SETTING_UNREADABLE = Refusal('machine_setting_unreadable', 'user-settings.json could not be read, so '
                                     "CoCoLo's machine is not known and no container was started. Fix the file (see "
                                     'docs/configuration.md).')


def machine_for(state_root, *, settings=None, system=None):
    """S19b-2: the machine every container path uses. The stored MachineSpec; on a Mac with none stored, or when the
    settings cannot be read (or the state folder is unknown), a Refusal; off a Mac with none stored, None (podman
    runs children directly). Never podman's default machine. Read at each use, so a setting setup stores while a
    service runs is used from its next use."""
    if settings is None:
        if state_root is None:
            return MACHINE_SETTING_UNREADABLE
        settings = user_settings.load(state_root)
    if settings.warning is not None:
        return MACHINE_SETTING_UNREADABLE
    if settings.machine is not None:
        return settings.machine.spec()
    return MACHINE_NOT_SET if (sys.platform if system is None else system) == 'darwin' else None


def journal_state_root(journal):
    """The state folder of a project's launch journal (`<state>/projects/<id>/launches`), or None."""
    directory = getattr(journal, 'directory', None)
    if not isinstance(directory, Path) or directory.name != 'launches' or directory.parent.parent.name != 'projects':
        return None
    return directory.parent.parent.parent


def runtime_for(project_id, machine, **options):
    """S19b-2a: a ContainerRuntime for the resolver's answer: bound to the machine, unbound (off a Mac, none set),
    or refusing every launch before podman."""
    if isinstance(machine, Refusal):
        return ContainerRuntime(project_id, unavailable=machine, **options)
    if isinstance(machine, MachineSpec):
        return ContainerRuntime(project_id, machine_spec=machine, **options)
    return ContainerRuntime(project_id, **options)


def networks_for_runtime(runtime, config):
    """One project's network manager, on exactly the runtime's bound runner and state root."""
    from .run_network import RunNetworks
    root = Path(runtime.state_root) / 'projects' / runtime.project_id / 'egress'
    if os.path.realpath(root) != str(root):
        raise ValueError('the egress records path must not contain symlinks')
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return RunNetworks(runtime.project_id, str(root), config.image,
        name_prefix=config.name_prefix, runner=runtime.runner, state_root=str(runtime.state_root))


def launcher_for(project_id, journal, settings=None, *, machine=None, runtime_options=None):
    """The project service's launcher, or None while the switch is off. S19b-2a/2c: every new launch goes to the
    machine the journal's state folder has set AT THAT LAUNCH (`machine_for`, resolved again each time), never to
    podman's default machine; a started container keeps the machine it was started on. `machine` fixes the answer
    and `runtime_options` are extra ContainerRuntime options (tests: a fake podman)."""
    config = SETTINGS if settings is None else settings
    if config is None:
        return None
    if settings is None and ACTIVATION_BLOCKERS:
        raise ContainerLaunchRefused('invalid_spec', 'S26 activation refused: ' +
                                     '; '.join(reason for _, reason in ACTIVATION_BLOCKERS))
    if machine is None:
        state_root = journal_state_root(journal)

        def resolve():
            return machine_for(state_root)
    else:
        def resolve():
            return machine
    read_only_config(config)
    from .host_paths import host_scratch_base
    workspace_base = config.workspace_base or host_scratch_base()
    options = {'name_prefix': config.name_prefix, 'state_root': journal_state_root(journal),
               **(runtime_options or {})}
    if workspace_base is not None:
        options.setdefault('workspace_base', workspace_base)
    return ContainerLauncher(runtime_for(project_id, resolve(), **options), journal, config, resolve=resolve,
                             runtime_options=options)


def vm_spec(state_root, *, switch=None):
    """S19b-3: the machine HM-5 checks: the stored one while the container switch is on, else None (no podman)."""
    if (SETTINGS if switch is None else switch()) is None:
        return None
    machine = machine_for(state_root)
    return machine if isinstance(machine, MachineSpec) else None


def vm_disk(state_root, *, switch=None, runner=None):
    """S19b-3a: the VM row of the Q1 disk rule, (machine name, probe), while the switch is on and a machine is stored;
    else None. The probe reads the named machine's own `df` (bound by name); it raises when unreadable."""
    spec = vm_spec(state_root, switch=switch)
    if spec is None:
        return None
    bound = bind_to_machine(runner if runner is not None else SubprocessPodman(), spec.name)
    return spec.name, lambda: machine_disk_usage(bound, spec.name)


class ContainerLaunchRefused(RuntimeError):
    """Launch refused; `may_exist` means cleanup still lacks OS death proof."""

    def __init__(self, reason, message, refusal=None, *, may_exist=False):
        super().__init__(message)
        self.reason, self.refusal = reason, refusal
        self.may_exist = may_exist


@dataclass(frozen=True)
class StartedContainer:
    token: str
    name: str
    container_id: str
    cgroup_path: str
    # Decision 49: whether podman's own run time limit backs the deadline up ("applied (...)"), or why it was
    # skipped ("skipped: ..."); "" when the run had no deadline.
    timeout_backstop: str = ''
    # S19b-2c: the machine it was started on (its launch record's `machine`); its stops and watchdog go there.
    machine: str | None = None


@dataclass
class _Stop:
    """One container's stops: serialized by `lock`; the first reason; proven gone or when to try again."""
    started: StartedContainer
    reason: str
    lock: threading.Lock = field(default_factory=threading.Lock)
    attempts: int = 0
    gone: bool = False
    retry_at: float | None = None
    listeners: list = field(default_factory=list)


class ContainerLauncher:
    """`runtime` is the launcher's runtime as made (its project and names). S19b-2c: with `resolve` (the project
    service's, `launcher_for`), each new run's runtime is made from the machine set at its intent and checked again
    at its start; each started container's stops, attach and watchdog use the machine it was started on. Without
    `resolve` (a fixed runtime), `runtime` is used for everything, as before."""

    def __init__(self, runtime, journal, config, *, attach=None, clock=time.monotonic, resolve=None,
                 runtime_options=None):
        if not isinstance(runtime, ContainerRuntime) or not isinstance(config, ContainerLaunchConfig):
            raise ValueError('a container launcher needs a ContainerRuntime and a ContainerLaunchConfig')
        self.runtime, self.journal, self.config = runtime, journal, config
        self._resolve, self._runtime_options = resolve, dict(runtime_options or {'name_prefix': runtime.name_prefix})
        self._runtimes, self._machine_runtimes = {}, {}  # token -> the run's runtime; machine -> a stop runtime
        # Tests only: the local command that stands in for the attached container output.
        self._attach = attach
        self._clock = clock
        self._stops, self._stops_lock = {}, threading.Lock()  # token -> _Stop
        self._executor, self._closed = None, False
        self._network_lock = NETWORK_LOCK
        self._networks = {}  # machine -> network manager; shared proxy policy changes are serialized
        self._network_runs = {}  # active/uncertain provider runs; HM-1 owns any failed release after OS death
        self._admissions = {}  # run handle -> reserved writer; bounded by the driver's registered runs

    def admit_dispatch(self, run_handle, provider):
        """S20-6: refuse a second writer BEFORE registration/preparation/account slots are taken."""
        from .login_store import LoginStore, LoginBusy
        with self._stops_lock:
            if self._closed:
                raise ContainerLaunchRefused('invalid_spec', 'The container launcher is closing; no child was started.')
            if run_handle in self._admissions:
                return
            name = dict(self.config.login_names).get(provider)
            try:
                store = LoginStore(self.current_runtime().state_root)
                selected = store.reserve(provider, name)
            except (LoginBusy, ValueError, OSError) as error:
                busy = isinstance(error, LoginBusy)
                reason = ('CoCoLo login already has a writer; retry when it finishes; no child was started.' if busy
                          else 'The selected CoCoLo login is unavailable; no dispatch slot was taken; no child was started.')
                raise ContainerLaunchRefused('cocolo_login_busy' if busy else 'cocolo_login_unavailable', reason) from None
            self._admissions[run_handle] = (store, selected)

    def release_admission(self, run_handle):
        with self._stops_lock:
            selected = self._admissions.pop(run_handle, None)
        if selected is not None:
            selected[1].writer.finish(gone=True)  # reserved only: dispatch transfers it out of this map

    # -- S19b-2c: which runtime (and so which machine) each run uses
    def current_runtime(self):
        """A runtime for the machine set now (resolved again on every call), or the fixed runtime."""
        if self._resolve is None:
            return self.runtime
        return runtime_for(self.runtime.project_id, self._resolve(), **self._runtime_options)

    def runtime_on(self, machine):
        """The runtime for containers started on `machine` (a CoCoLo machine name, or None: started unbound). An
        unbound one on a Mac is refused: nothing there is ever asked of podman's default machine."""
        if self._resolve is None:
            return self.runtime
        with self._stops_lock:
            found = self._machine_runtimes.get(machine)
            if found is None:
                if machine is not None:
                    found = ContainerRuntime(self.runtime.project_id, machine=machine, **self._runtime_options)
                elif sys.platform == 'darwin':
                    found = ContainerRuntime(self.runtime.project_id, unavailable=MACHINE_NOT_SET,
                                             **self._runtime_options)
                else:
                    found = ContainerRuntime(self.runtime.project_id, **self._runtime_options)
                self._machine_runtimes[machine] = found
            return found

    def runtime_of(self, started):
        """The runtime of a started container: the one it was launched with, else one on its recorded machine."""
        with self._stops_lock:
            found = self._runtimes.get(started.token)
        return found if found is not None else self.runtime_on(started.machine)

    def intent(self, *, run_handle, attempt, host_client, lease, identity_digest, claim_request_id,
               storage_evidence, workspace):
        """Write the run's intent before its claim is sent; the launch token, or JournalError. S19b-2c: the machine
        set now is recorded on it (`machine`, only when bound)."""
        token = new_token()
        runtime = self.current_runtime()
        identity = runtime.identity(token)
        bound = {} if runtime.machine is None else {'machine': runtime.machine}
        self.journal.intent(token, project_id=self.runtime.project_id, container_name=identity.name,
                            labels=identity.labels, run_handle=run_handle, attempt=attempt,
                            host_client=host_client, lease=lease, identity_digest=identity_digest,
                            claim_request_id=claim_request_id, storage_evidence=storage_evidence,
                            workspace=workspace, **bound)
        return token

    def networks_for(self, runtime):
        """Use the container's exact runner/machine and state root, never podman's default machine."""
        with self._network_lock:
            manager = self._networks.get(runtime.machine)
            if manager is None:
                manager = networks_for_runtime(runtime, self.config)
                self._networks[runtime.machine] = manager
            return manager

    def start_dispatch(self, bridge_run_id, adapter, request, *, workspace, run_tag, deadline_ns):
        """PP-2: the installed adapter owns command/stdin; only CoCoLo's selected login is mounted."""
        try:
            read_only_config(self.config)
            entry = self.journal.container_entry(bridge_run_id)
            if entry is None or entry['state'] != 'intent':
                raise ContainerLaunchRefused('no_intent', 'No admitted container intent; no child was started.')
            self.admit_dispatch(entry['run_handle'], adapter.provider_id)
            with self._stops_lock:
                store, selected = self._admissions.pop(entry['run_handle'])
        except ContainerLaunchRefused:
            raise
        except Exception:
            raise ContainerLaunchRefused('invalid_spec', 'The CoCoLo login could not be prepared; no child was started.') from None
        try:
            return self.start_provider(bridge_run_id, adapter, store, selected.name, request=request,
                workspace=workspace, run_tag=run_tag, deadline_ns=deadline_ns, networked=True, _selected=selected).handle
        except ContainerLaunchRefused:
            raise
        except Exception as error:
            # LoginStore attaches custody only once runtime.claim crossed the create boundary.
            with self._stops_lock:
                may_exist = getattr(error, 'login_lease', None) is not None or entry['token'] in self._runtimes
            if not may_exist:
                self._release_network(entry['token'])
            raise ContainerLaunchRefused('invalid_spec', 'The contained provider launch failed; ' +
                ('cleanup still needs OS death proof.' if may_exist else 'no child was started.'), may_exist=may_exist) from None

    def start_provider(self, bridge_run_id, adapter, login_store, login_name, *, request=None,
                       login=False, workspace, run_tag, deadline_ns, networked=False, _selected=None):
        """S26: adapter-owned in-image command, CoCoLo login and fail-closed per-run network."""
        if networked:
            read_only_config(self.config)
        entered = False
        def run(plan):
            nonlocal entered
            entered = True
            return self.start(bridge_run_id, plan.command, workspace=workspace, run_tag=run_tag,
                deadline_ns=deadline_ns, login=plan.login, stdin_data=plan.stdin_data,
                provider=adapter.provider_id if networked else None)
        try:
            return login_store.start(adapter, login_name, request=request, login=login, run=run,
                                     **({} if _selected is None else {'reserved': _selected}))
        except Exception:
            if networked and not entered:
                if _selected is not None:
                    _selected.writer.finish(gone=True)
                raise ContainerLaunchRefused('invalid_spec', 'The CoCoLo login or provider input was refused; '
                                             'no child was started.') from None
            raise

    def start(self, bridge_run_id, arguments, *, workspace, run_tag, deadline_ns, login=None, stdin_data=None,
              provider=None):
        """Launch the admitted run's container; `started` is on disk when this returns.

        The child's command runs inside, in the workspace (mounted at /workspace), with only the run's
        marker in its environment. The deadline (monotonic ns) is set on the container in whole
        seconds, rounded up. Raises ContainerLaunchRefused; a container it created is removed first
        and the journal says whether it is gone.
        """
        entry = self.journal.container_entry(bridge_run_id)
        if entry is None or entry['state'] != 'intent':
            raise ContainerLaunchRefused('no_intent', 'the run has no admitted container intent; nothing was started')
        token = entry['token']
        # S19b-2c: the machine is resolved again for this launch. None usable now, or another machine than the
        # intent recorded: refused before any podman command (never the default machine, never a moved run).
        runtime = self.current_runtime()
        if self._resolve is not None and runtime.unavailable is None and runtime.machine != entry.get('machine'):
            raise ContainerLaunchRefused('machine_changed', "the machine set for CoCoLo changed after this run was "
                                         'prepared, so its container was not started')
        remaining = (deadline_ns - time.monotonic_ns()) / 1e9
        if remaining <= 0:
            raise ContainerLaunchRefused('deadline_passed', 'the run\'s deadline passed before its container started')
        spec = ContainerSpec(run_id=token, image=self.config.image, command=tuple(arguments),
                             workspace=os.path.realpath(str(workspace)), seccomp_profile=self.config.seccomp_profile,
                             workspace_writable=self.config.workspace_writable,
                             seccomp_sha256=self.config.seccomp_sha256, login=login, stdin_data=stdin_data,
                             environment={RUN_TAG_VARIABLE: run_tag}, limits=self.config.limits,
                             timeout_seconds=min(MAX_TIMEOUT_SECONDS, max(1, math.ceil(remaining))))

        create_possible = False
        def record(identity):
            nonlocal create_possible
            if identity.name != entry['container_name'] or identity.labels != entry['labels']:
                raise JournalError('the container is not the one the intent names')
            self.journal.check_intent(token, identity.name)
            create_possible = True

        if provider is not None:
            if runtime.unavailable is not None:
                refusal = runtime.unavailable
                raise ContainerLaunchRefused(refusal.reason, refusal.message, refusal)
            from .run_network import client_spec
            with self._network_lock:
                manager = self.networks_for(runtime)
                self._network_runs[token] = manager
                try:
                    with network_policy(manager):
                        network = manager.prepare_run(token, provider)
                except NetworkPolicyBusy:
                    self._network_runs.pop(token, None)  # nothing was prepared: the lock was never taken
                    raise ContainerLaunchRefused('invalid_spec', 'The CoCoLo network policy stayed busy; retry '
                                                 'shortly; no child was started.') from None
                if isinstance(network, Refusal):
                    self._release_network(token)
                    raise ContainerLaunchRefused(network.reason, network.message, network)
                spec = client_spec(spec, network)
        # Unknown launch effects keep their runtime/login lease for journal/recovery custody.
        try:
            result = runtime.launch(spec, record)
        except BaseException:
            if create_possible:
                with self._stops_lock:
                    self._runtimes[token] = runtime
            else:
                self._release_network(token)
            raise
        if isinstance(result, Refusal):
            if provider is not None and create_possible and result.cleanup is None:
                # A transport refusal after record/create is not proof that no child exists.
                # Use the same labelled stop action; a failed stop retains login/network custody.
                try:
                    cleanup = runtime.stop(entry['container_name'], grace_seconds=0, labels=entry['labels'])
                except Exception:
                    cleanup = StopResult('stop_failed', 'the launch effect is unknown; hold its slot')
                result = replace(result, cleanup=cleanup)
            may_exist = create_possible and (result.cleanup is None or not result.cleanup.gone)
            if not may_exist:
                self._release_network(token)
            else:
                with self._stops_lock:
                    self._runtimes[token] = runtime
            if result.cleanup is not None:
                self._record_stop(token, 'launch_refused', result.cleanup.gone, result.cleanup.detail)
            raise ContainerLaunchRefused(result.reason, result.message, result, may_exist=may_exist)
        started = StartedContainer(token, result.identity.name, result.container_id, result.cgroup_path,
                                   dict(result.checks).get('timeout backstop', ''), runtime.machine)
        with self._stops_lock:
            self._runtimes[token] = runtime
        try:
            self.journal.started(token, result.container_id, result.cgroup_path)
        except JournalError as error:
            gone = self.stop(started, 'record_failed')
            raise ContainerLaunchRefused('record_failed', 'the started container could not be recorded; a stop '
                                         'was requested', may_exist=not gone) from error
        return started

    def _release_network(self, token, runtime=None):
        wait = NETWORK_RELEASE_WAIT_SECONDS
        if not self._network_lock.acquire(timeout=wait):
            self._network_runs.pop(token, None)
            return None  # Bounded: HM-1 sweeps the durable egress records later.
        try:
            manager = self._network_runs.pop(token, None)
            try:
                if manager is None and runtime is not None:
                    records = Path(runtime.state_root) / 'projects' / runtime.project_id / 'egress'
                    if records.is_dir():
                        manager = self.networks_for(runtime)  # C4: reconstructed run, no in-memory map
                if manager is None:
                    return None
                with network_policy(manager, wait=wait):
                    return manager.release_run(token)
            except Exception:
                return None  # HM-1 retries leftovers; network trouble cannot erase OS death proof.
        finally:
            self._network_lock.release()

    def attach_arguments(self, started):
        if self._attach is not None:
            return list(self._attach(started))
        return self.runtime_of(started).attach_arguments(started.name)

    def watchdog_config(self, started):
        """C3: what the detached watchdog needs to stop this container through `ContainerRuntime.stop`
        once the service that launched it has died: {'argument': JSON, 'environment': the podman client's
        variables}. None when the runtime has no podman client at a fixed path to hand over.

        Decision 49: the argument also names the run (`run`: the token, whose labels the stop checks before
        it stops anything) and where the watchdog writes its result (`record`: beside the run's journal entry,
        owner-only, removed with the entry; None when the journal has no such place)."""
        runtime = self.runtime_of(started)
        runner = runtime.runner
        if not isinstance(runner, SubprocessPodman):
            return None
        machine = getattr(runner, 'machine', None)  # S19 round 3: a runtime bound to CoCoLo's machine
        if machine is not None:
            runner = runner.unbound  # the watchdog rebinds from the client's own options and `machine`
        try:
            podman = runner.path()
        except OSError:
            return None
        record = getattr(self.journal, 'watchdog_result_path', None)
        argument = {'project': runtime.project_id, 'prefix': runtime.name_prefix, 'podman': podman,
                    'global': list(runner.global_args), 'name': started.name, 'grace': self.config.grace_seconds,
                    'cgroup': started.cgroup_path or None, 'parent': os.getpid(), 'run': started.token,
                    'record': str(record(started.token)) if record is not None else None}
        if machine is not None:
            argument['machine'] = machine  # every podman command and host read of its stop goes to this machine
        environment = {name: os.environ[name] for name in PODMAN_ENVIRONMENT if name in os.environ}
        return {'argument': json.dumps(argument, sort_keys=True, separators=(',', ':')), 'environment': environment}

    # -- the one stop action (C3)
    def _stop_record(self, started, reason, on_gone):
        if reason not in CONTAINER_STOP_REASONS:
            raise ValueError('unknown stop reason')
        with self._stops_lock:
            record = self._stops.get(started.token)
            if record is None:
                record = self._stops[started.token] = _Stop(started, reason)
            if on_gone is not None and on_gone not in record.listeners:
                record.listeners.append(on_gone)
            return record

    def stop(self, started, reason='run_ended', *, on_gone=None, now=False):
        """Stop and remove the container; True only when the OS says it is gone.

        One attempt at most, serialized with every other stop of this container: a stop under way
        is waited for; a container proven gone is not stopped again; after a failed stop the next
        attempt waits for its back-off (`retry_stops`) unless `now`. Each attempt writes `stopping`
        (with the first reason) before it, and `gone` or `stop_failed` after it. `on_gone` is
        called once the container is proven gone, now or by a later retry.
        """
        record = self._stop_record(started, reason, on_gone)
        with record.lock:
            if record.gone:
                return True
            if record.attempts and not now and (record.retry_at is None or self._clock() < record.retry_at):
                return False
            gone = self._attempt(record)
        if gone:
            self._proven_gone(record)
        return gone

    def request_stop(self, started, reason, *, on_gone=None):
        """The same stop on a helper thread, for a caller that must not wait (the liveness clock's
        request, made under the execution registry's lock); a Future of its answer."""
        self._stop_record(started, reason, on_gone)
        with self._stops_lock:
            if self._closed:
                future = Future()
                future.set_result(False)
                return future
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=STOP_THREADS, thread_name_prefix='container-stop')
            return self._executor.submit(self.stop, started, reason, on_gone=on_gone)

    def retry_stops(self):
        """Try again every stop whose back-off is over; the number of attempts made."""
        with self._stops_lock:
            due = [record for record in self._stops.values() if not record.gone and record.retry_at is not None
                   and self._clock() >= record.retry_at]
        made = 0
        for record in due:
            with record.lock:
                if record.gone or record.retry_at is None or self._clock() < record.retry_at:
                    continue
                made += 1
                gone = self._attempt(record)
            if gone:
                self._proven_gone(record)
        return made

    def _attempt(self, record):
        """One stop (under the record's lock): `stopping`, the primitive's stop, then its answer."""
        token = record.started.token
        try:
            self.journal.stopping(token, record.reason)
        except JournalError:
            pass  # Stopped all the same; whether it is gone is recorded below if it can be.
        try:
            # C4: only a container that carries this run's own labels is stopped under its name.
            result = self.runtime_of(record.started).stop(
                record.started.name, grace_seconds=self.config.grace_seconds,
                cgroup_path=record.started.cgroup_path or None,
                labels={PROJECT_LABEL: self.runtime.project_id, RUN_LABEL: record.started.token})
            gone, detail = result.gone, result.detail
        except Exception as error:  # A primitive fault is never "gone".
            gone, detail = False, f'the stop failed: {type(error).__name__}; hold its slot and tell the owner'
        record.attempts += 1
        try:
            self.journal.stopped(token, gone, detail)
        except JournalError:
            pass  # The OS's answer stands; the entry keeps its last recorded state.
        if gone:
            runtime = self.runtime_of(record.started)
            # Review r1: the death proof is booked before the (bounded) network release, never after it.
            record.gone, record.retry_at = True, None
            with self._stops_lock:
                self._runtimes.pop(token, None)  # proven gone: its runtime is no longer needed
            self._release_network(token, runtime)
        else:
            record.retry_at = self._clock() + stop_retry_delay(record.attempts)
        return gone

    def _proven_gone(self, record):
        with self._stops_lock:
            listeners, record.listeners = list(record.listeners), []
        for listener in listeners:
            try:
                listener()
            except Exception:
                pass  # One caller's failure never hides the proof from the others.

    def close(self):
        """No new helper stops; those under way finish on their own."""
        with self._stops_lock:
            self._closed = True
            executor, self._executor = self._executor, None
            admissions = list(self._admissions)
        if executor is not None:
            executor.shutdown(wait=False)
        for handle in admissions:
            self.release_admission(handle)

    def _record_stop(self, token, reason, gone, detail):
        """A stop the primitive already made (a refused launch's cleanup): its reason and answer."""
        try:
            self.journal.stopping(token, reason)
            self.journal.stopped(token, gone, detail)
        except JournalError:
            return False
        return True
