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
that dies with its caller, and admitted launches require podman's `--timeout`, verified from effective engine and conmon state
before the task gate opens (GL-CUS-2); unsupported or unverifiable enforcement refuses admission.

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
from threading import local as _thread_state
import time
from types import SimpleNamespace
import weakref

from . import user_settings
from .container_runtime import (BUNDLED_SECCOMP_SHA256, DEADLINE_STARTUP_ALLOWANCE_SECONDS, DEFAULT_GRACE_SECONDS, DEFAULT_NAME_PREFIX, MAX_TIMEOUT_SECONDS, PODMAN_ENVIRONMENT,
                                PROJECT_LABEL, RUN_LABEL, ContainerLimits, ContainerRuntime, ContainerSpec, MachineSpec,
                                Refusal, StopResult, SubprocessPodman, bind_to_machine, machine_disk_usage,
                                machine_workspace_root, overlaps_protected)
from .child_launch import (CHILD_SESSION_MARKER, register_runner_session,
                           runner_session_identity, retire_runner_session, runner_session_lock)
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


# S26 go-live U9 (GL-LAUNCH-1): the two S26 profiles. `runner-write` is the read-only profile with a writable
# workspace and nothing else changed; it is reached only through ContainerLauncher.start_runner. Every read-only
# dispatch guard (read_only_config and its callers) is unchanged.
PROFILE_READ_ONLY = 'read_only'
PROFILE_RUNNER_WRITE = 'runner_write'
PROFILES = (PROFILE_READ_ONLY, PROFILE_RUNNER_WRITE)
# The contained orchestrator runs the reviewed image's own client, never a host path.
IN_IMAGE_CLIENTS = {'codex': '/usr/local/bin/codex', 'claude': '/usr/local/bin/claude'}


def runner_write_config(config):
    """GL-LAUNCH-1: the runner-write profile, derived from a read-only configuration (a writable base is refused)."""
    return replace(read_only_config(config), workspace_writable=True)


@dataclass(frozen=True)
class RunnerWriteMountPlan:
    """H-N09 (GL-LAUNCH-1, GL-CON-1, GL-STORE-1b): the separately reviewed runner-write mount plan. It is built only
    from a read-only launch's own plan (never by widening it) and is that plan with exactly one change: /workspace is
    writable. Each mount is (source, target, writable)."""

    workspace: str
    read_only: tuple[tuple[str, str, bool], ...]
    mounts: tuple[tuple[str, str, bool], ...]


def _read_only_mounts(runtime, spec):
    """The read-only plan's mounts, exactly as the runtime builds and later checks them (container_runtime
    create_arguments and the effective read-back): workspace, containment marker, read-only git view and masks."""
    from .child_launch import CHILD_CONTAINMENT_FILE
    from .container_runtime import WORKSPACE_TARGET
    if spec.workspace_writable is not False:
        raise ValueError('a runner-write plan is built only from a read-only launch')
    binds, masks, _hidden, _environment = runtime._repository_view(spec)
    return tuple([(spec.workspace, WORKSPACE_TARGET, False), ('/dev/null', CHILD_CONTAINMENT_FILE, False)]
                 + [(source, target, False) for source, target in binds]
                 + [('/dev/null', target, False) for target in masks])


def runner_write_mount_plan(runtime, read_only_spec):
    """The runner-write plan of a read-only spec: the same mounts, /workspace writable, nothing added or removed."""
    from .container_runtime import WORKSPACE_TARGET
    read_only = _read_only_mounts(runtime, read_only_spec)
    mounts = tuple((source, target, target == WORKSPACE_TARGET) for source, target, _ in read_only)
    return RunnerWriteMountPlan(read_only_spec.workspace, read_only, mounts)


def validate_runner_write_plan(plan, runtime, spec):
    """H-N09: required before any write launch (ContainerLauncher.start, runner-write profile). The plan must be the
    fresh read-only plan of this very launch with only /workspace writable, and every mount must keep out of CoCoLo's
    state root (store, launch journal, network authority, logins, writer markers), the bridge's private scratch
    (control.parent and its siblings) and every folder above them, by canonical path and identity; on a machine each
    bind must also lie inside a workspace or bridge input folder of the shared root. ValueError when refused."""
    from .container_runtime import WORKSPACE_TARGET, engine_mount_refusal, protected_roots, share_layout
    if type(plan) is not RunnerWriteMountPlan or spec.workspace_writable is not True or plan.workspace != spec.workspace:
        raise ValueError('the runner-write mount plan is not the plan of this launch')
    fresh = runner_write_mount_plan(runtime, replace(spec, workspace_writable=False))
    if fresh != plan:
        raise ValueError('the runner-write mount plan changed')
    changed = [(old, new) for old, new in zip(plan.read_only, plan.mounts) if old != new]
    if (len(plan.read_only) != len(plan.mounts)
            or changed != [((spec.workspace, WORKSPACE_TARGET, False), (spec.workspace, WORKSPACE_TARGET, True))]):
        raise ValueError('the runner-write plan differs from the read-only plan in more than the workspace mode')
    layout = None
    if runtime.machine_spec is not None:
        root = machine_workspace_root(runtime.machine_spec)
        if isinstance(root, Refusal):
            raise ValueError("the shared root of CoCoLo's machine is not usable")
        layout = share_layout(root)
    table = [{'Type': 'bind', 'Source': source, 'Destination': target, 'RW': writable}
             for source, target, writable in plan.mounts]
    if engine_mount_refusal(layout, table, protected_roots(runtime.state_root), writable=(WORKSPACE_TARGET,),
                            intended=plan.mounts):
        raise ValueError('the runner-write mount plan reaches a protected folder or leaves the shared layout')
    return plan


class SealedLaunch:
    """GL-LAUNCH-2: one contained provider start. Made only by `_seal_launch` in this module, opened only by
    ContainerLauncher.start, and used at most once; it cannot be copied, pickled or changed. Its profile decides the
    workspace mode, so a read-only start can never become a writable one."""

    __slots__ = ('profile', 'provider', '_command', '_login', '_stdin_data', '_state', '__weakref__')

    def __init__(self, key, *, profile, provider, command, login, stdin_data):
        if key is not _LAUNCH_SEAL:
            raise TypeError('a sealed launch is made only by container_launch')
        if profile not in PROFILES:
            raise ValueError('unknown S26 launch profile')
        command = tuple(command)
        if not command or not all(isinstance(part, str) and '\0' not in part for part in command):
            raise ValueError('a sealed launch needs a command')
        for name, value in (('profile', profile), ('provider', provider), ('_command', command), ('_login', login),
                            ('_stdin_data', stdin_data), ('_state', object())):
            object.__setattr__(self, name, value)

    def __setattr__(self, name, value):
        raise AttributeError('a sealed launch cannot be changed')

    def __delattr__(self, name):
        raise AttributeError('a sealed launch cannot be changed')

    def __reduce_ex__(self, protocol):
        raise TypeError('a sealed launch cannot be copied')

    def __copy__(self):
        raise TypeError('a sealed launch cannot be copied')

    def __deepcopy__(self, memo):
        raise TypeError('a sealed launch cannot be copied')

    def __repr__(self):
        return f'SealedLaunch(profile={self.profile!r}, provider={self.provider!r})'


_LAUNCH_SEAL = object()
_SEAL_LOCK = threading.Lock()
_ISSUED_SEALS = weakref.WeakKeyDictionary()
_CONSUMED_SEALS = weakref.WeakSet()
_RUNNER_AUTHORIZATIONS = weakref.WeakKeyDictionary()


def _seal_values(sealed):
    return sealed.profile, sealed.provider, sealed._command, sealed._login, sealed._stdin_data, sealed._state


def _seal_launch(profile, command, *, provider=None, login=None, stdin_data=None):
    sealed = SealedLaunch(_LAUNCH_SEAL, profile=profile, provider=provider, command=command, login=login,
                          stdin_data=stdin_data)
    with _SEAL_LOCK:
        _ISSUED_SEALS[sealed] = (os.getpid(), _seal_values(sealed))
    return sealed


def _open_sealed(sealed):
    """Only process-issued, unmodified identities can be consumed, once."""
    if type(sealed) is not SealedLaunch:
        raise ContainerLaunchRefused('invalid_spec', 'This sealed launch was not issued here; no child was started.')
    with _SEAL_LOCK:
        issued = _ISSUED_SEALS.get(sealed)
        if issued is None or issued[0] != os.getpid():
            raise ContainerLaunchRefused('invalid_spec', 'This sealed launch was not issued here; no child was started.')
        if sealed in _CONSUMED_SEALS:
            raise ContainerLaunchRefused('invalid_spec', 'This sealed launch was already used; no child was started.')
        try:
            unchanged = all(a is b for a, b in zip(issued[1], _seal_values(sealed)))
        except AttributeError:
            unchanged = False
        if not unchanged:
            raise ContainerLaunchRefused('invalid_spec', 'This sealed launch was changed; no child was started.')
        _CONSUMED_SEALS.add(sealed)
        profile, provider, command, login, stdin_data, _state = issued[1]
        return profile, command, provider, login, stdin_data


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
# `launcher_for` refuses while any gate is open whatever settings it is given. A test or the isolated fake-client probe
# that needs a launcher constructs `ContainerLauncher` itself (its own launch paths check the gates again).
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
    # S26 go-live U1 (GL-ACT-1): the runner gates. They also hold the S32 runner off (GL-ACT-3, `runner.runner_refused`);
    # each closes only in the reviewed change that carries its evidence (docs/requirements/s26/GO-LIVE-REQUIREMENTS.md).
    ('runner_write_profile', 'the runner-write profile and sealed contained launch (GL-LAUNCH-1/2, GL-SCOPE-1) '
                             'have not been reviewed'),
    ('runner_store', "the runner store out of the child's reach (GL-STORE-1..13) has not been verified"),
    ('independent_deadline', 'a verified independent container deadline before task delivery (GL-CUS-2, GL-CUS-4) '
                             'has not been proven'),
    ('runner_transport', 'the per-turn runner transport and session rotation (GL-LAUNCH-3/4) have not been proven'),
    ('login_confidentiality', "login confidentiality from the child's tools (GL-CON-11) has not been proven live"),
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
    seconds (default NETWORK_POLICY_WAIT_SECONDS, read at each call); NetworkPolicyBusy when the lock stays held.

    UAB4 canonical order: _network_lock (the shared reentrant NETWORK_LOCK) ->
    network_policy OS flock -> owner record read/publication -> launch journal
    and its gate. Owner records have no separate lock. Journal methods and custody
    callbacks must not acquire policy or an earlier lock; never nest OS flocks.
    Reentrant local acquisition lets start's preparation failure call
    _release_network while _network_lock is held, after the policy flock exits.
    """
    # Lock order for registration/preparation/release/recovery: policy lock ->
    # owner record -> launch journal. Owner records have no independent lock;
    # this policy flock serializes their reads/writes across processes. Never
    # hold the launch journal gate while acquiring policy. NETWORK_LOCK is the
    # reentrant local part of policy; never nest the non-reentrant OS flock.
    limit = max(0.0, NETWORK_POLICY_WAIT_SECONDS if wait is None else float(wait))
    deadline = time.monotonic() + limit
    if not NETWORK_LOCK.acquire(timeout=limit):
        raise NetworkPolicyBusy('the network policy lock is held by another thread of this process')
    try:
        # H-N09: the lock lives in the protected authority folder beside the runner store, never in the records
        # folder the proxy container mounts (a proxy could otherwise hold, replace or swap it).
        root = Path(manager.authority_dir)
        missing = []
        for folder in (root, *root.parents):  # owner-only, each missing folder made in turn (never a link followed)
            if os.path.lexists(folder):
                break
            missing.append(folder)
        for folder in reversed(missing):
            try:
                folder.mkdir(mode=0o700)
            except FileExistsError:
                pass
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
    settings cannot be read (or the state folder is unknown), a Refusal. A Mac also refuses a missing or stopped
    stored machine; off a Mac with none stored, None (podman
    runs children directly). Never podman's default machine. Read at each use, so a setting setup stores while a
    service runs is used from its next use."""
    if settings is None:
        if state_root is None:
            return MACHINE_SETTING_UNREADABLE
        settings = user_settings.load(state_root)
    if settings.warning is not None:
        return MACHINE_SETTING_UNREADABLE
    if settings.machine is not None:
        spec = settings.machine.spec()
        if (sys.platform if system is None else system) == 'darwin':
            from .container_runtime import inspect_machine, machine_refusal
            state = inspect_machine(SubprocessPodman(), spec)
            if isinstance(state, Refusal):
                return state
            if not state.running:
                return machine_refusal(spec, state)
        return spec
    return MACHINE_NOT_SET if (sys.platform if system is None else system) == 'darwin' else None


def journal_state_root(journal):
    """The state folder of a project's launch journal (`<state>/projects/<id>/launches`), or None."""
    directory = getattr(journal, 'directory', None)
    if not isinstance(directory, Path) or directory.name != 'launches' or directory.parent.parent.name != 'projects':
        return None
    return directory.parent.parent.parent


@contextmanager
def _custody_budget(runtime, deadline=None):
    state = runtime._custody_context
    previous = getattr(state, 'deadline', None)
    state.deadline = previous if previous is not None else (
        time.monotonic() + NETWORK_RELEASE_WAIT_SECONDS if deadline is None else deadline)
    try:
        yield
    finally:
        state.deadline = previous


class TrustedContainerRuntime(ContainerRuntime):
    """The login launch's exact public-certificate row uses normal mount read-back."""
    def _launch_reviewed(self, spec, record, profile):
        from .container_runtime import private_seccomp
        from .run_network import private_engine_profile_root
        with private_seccomp(profile, private_engine_profile_root()) as engine_profile:
            return super()._launch_reviewed(spec, record, engine_profile)

    @contextmanager
    def _owner_budget(self):
        with _custody_budget(self):
            yield

    def _retire_trusted_owner(self, ref, *, proof=None):
        try:
            with self._owner_budget():
                # The runtime's stop/recovery paths also enter here (HM-1 and C4 may
                # prove death without calling ContainerLauncher.complete_custody).
                folder = Path(self.state_root) / 'projects' / self.project_id / 'egress' / 'owners'
                launcher = getattr(self, '_custody_launcher', None)
                if launcher is None:
                    return not folder.exists()
                deadline = self._custody_context.deadline
                manager = launcher.networks_for(self)
                tokens = []
                from .login_store import _read_private
                with network_policy(manager, wait=max(0, deadline - time.monotonic())):
                    if not folder.exists():
                        return True
                    for path in folder.glob('*.json'):
                        text = _read_private(path, 65536)
                        if text is None:
                            return False
                        data = json.loads(text)
                        if self.identity(data['token']).name == ref and data['phase'] != 'released':
                            tokens.append(data['token'])
                # Do not nest OS flocks. Each release reacquires policy and reloads
                # the owner, so a preparation between scan and release is seen.
                for token in tokens:
                    if not (proof if proof is not None else self.gone(ref)).gone:
                        return False
                    if not launcher._release_network(token, self, deadline=deadline):
                        return False
                return True
        except Exception:
            return False

    def _login_custody_closed(self, ref, labels=None):
        try:
            # stop records death first; complete_custody reconciles skipped markers
            # before it may finish the held writer.
            folder = Path(self.state_root) / 'projects' / self.project_id / 'egress' / 'owners'
            if folder.exists():
                from .login_store import _read_private
                for path in folder.glob('*.json'):
                    text = _read_private(path, 65536)
                    if text is None:
                        return False
                    data = json.loads(text)
                    if self.identity(data['token']).name == ref and data['phase'] != 'released':
                        return False
            return super()._login_custody_closed(ref, labels)
        except Exception:
            return False

    def finish_login_lease(self, ref, *, cgroup_path=None, labels=None):
        with self._owner_budget():
            if ref not in self._login_leases or not super()._login_custody_closed(ref, labels):
                return False
            proof = self.gone(ref, cgroup_path=cgroup_path)
            if not proof.gone or not self._retire_trusted_owner(ref, proof=proof):
                return False
            if self.recover_login(ref):
                return False
            lease = self._login_leases.get(ref)
            if lease is None:
                return False
            lease.finish(gone=True)
            self._forget_lease(ref, lease)
            return True

    def recover_login(self, ref):
        with self._owner_budget():
            if not self._retire_trusted_owner(ref):
                return ('trusted-network',)
            return super().recover_login(ref)

    def gone(self, ref, *, cgroup_path=None):
        deadline = getattr(self._custody_context, 'deadline', None)
        if deadline is None:
            return super().gone(ref, cgroup_path=cgroup_path)
        from .container_runtime import GoneState, _Budget, _DeadlineHit, _Refused
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return GoneState('unknown', 'the custody cleanup deadline expired')
        try:
            return self._gone_state(ref, cgroup_path, _Budget(self.monotonic() + remaining, self.monotonic))
        except (_DeadlineHit, _Refused):
            return GoneState('unknown', 'the custody cleanup deadline expired or proof was refused')

    def _repository_view(self, spec):
        binds, masks, hidden, environment = super()._repository_view(spec)
        owner = getattr(self, '_trusted_runs', {}).get(spec.run_id)
        if owner is not None:
            owner.check_public_certificate()
            binds = [*binds, (str(owner.public_path), '/run/cocolo-trust/ca.pem')]
            environment = {**environment, 'SSL_CERT_FILE': '/run/cocolo-trust/ca.pem',
                           'NODE_EXTRA_CA_CERTS': '/run/cocolo-trust/ca.pem'}
        return binds, masks, hidden, environment

    def _effective_mount_refusal(self, spec, identity):
        refusal = super()._effective_mount_refusal(spec, identity)
        owner = getattr(self, '_trusted_runs', {}).get(spec.run_id)
        if refusal is None and owner is not None:
            try:
                owner.bind_workload(self.inspect_container(identity.name, labels=identity.labels))
            except Exception:
                return Refusal('start_check_failed', 'The trusted listener could not bind the inspected workload peer.')
        return refusal


class TrustedRunOwner:
    """Durable owner of one run's listener, network and public trust publication.

    The separate journal deliberately does not extend LaunchJournal's closed schema.
    It contains identities/phases only; credentials and keys never enter it.
    """
    def __init__(self, launcher, runtime, manager, token, *, spec=None):
        from . import login_proxy
        from .login_store import LoginStore, _private_directory
        self.launcher, self.runtime, self.manager, self.token = launcher, runtime, manager, token
        self.folder = Path(manager.authority_dir) / 'owners'
        state = Path(runtime.state_root)
        for directory in (state, state / 'projects', state / 'projects' / runtime.project_id,
                          Path(manager.authority_dir), self.folder):
            _private_directory(directory, create=True)
        self.path = self.folder / (token + '.json')
        self.transport = self.process = self.network = None
        self.gateway = None
        self.roots = ()
        self.deadline = None
        from .egress_proxy import RecordLog
        self.record_log = RecordLog.shared(manager.records_dir, manager.max_record_bytes)
        self.audit_required = False
        self.public_path = Path(runtime.workspace_base) / 'workspaces' / ('trust-' + token) / 'ca.pem'
        if spec is not None:
            binding = launcher.journal.entry(token).get('identity_binding')
            if not isinstance(binding, dict):
                raise ValueError('no trusted login binding')
            import secrets
            self.data = {'version': 1, 'project': runtime.project_id, 'token': token,
                         'owner_id': secrets.token_hex(16),
                         'binding': binding, 'phase': 'registered', 'network_owned': False,
                         'process': None, 'process_possible': False}
            if self.path.exists():
                previous = self.read_record()
                if (previous.get('phase') != 'released' or previous.get('project') != runtime.project_id
                        or previous.get('token') != token):
                    raise ValueError('existing owner must be recovered')
                self.path.unlink()
            self.phase('registered')  # before preparation can create any resource
            selected = spec.login
        else:
            self.data = self.read_record()
            if self.data.get('project') != runtime.project_id or self.data.get('token') != token:
                raise ValueError('foreign owner record')
            selected = None  # recovery never obtains credentials or resumes requests
        binding = self.data['binding']
        proxy_binding = login_proxy.ProxyBinding(runtime.project_id, token, token, selected, binding['fingerprint'])
        self.transport = login_proxy.ProxyTransport(LoginStore(runtime.state_root), proxy_binding, self,
            Path(manager.authority_dir) / 'tls', record=self.record_attempt)
        self.process = login_proxy.ListenerProcess(self)

    def read_record(self):
        from .login_store import _read_private
        value = _read_private(self.path, 65536)
        if value is None:
            raise ValueError('unreadable owner journal')
        data = json.loads(value)
        if not isinstance(data, dict) or data.get('version') != 1:
            raise ValueError('invalid owner journal')
        return data

    def phase(self, phase, **changes):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise TimeoutError('the owner cleanup deadline expired')
        from .login_store import _write_private
        data = {**self.data, **changes, 'phase': phase}
        _write_private(self.path, json.dumps(data, sort_keys=True))
        self.data = data

    def record_attempt(self, peer, host, decision, reason, *, completion_id=None):
        from . import egress_proxy
        record = {
            'time': egress_proxy._now(), 'run': self.token, 'client': egress_proxy._printable(peer, 64),
            'host': egress_proxy._printable(host), 'port': 443, 'decision': decision, 'reason': reason}
        if completion_id is not None:
            record['completion_id'] = completion_id
        try:
            self.record_log.write(record, completed=reason == 'provider request completed')
        except OSError as exc:
            self.audit_required = True
            # RecordLog may already have retained a timeout fallback. Do not
            # duplicate it; only durable evidence closes the completion attempt.
            if not getattr(exc, 'refusal_attempted', False) and not getattr(exc, 'completion_recorded', False):
                try:
                    self.record_log.write_refusal(record, completed=reason == 'provider request completed')
                except OSError:
                    pass  # exact audit evidence went to stderr; caller may retry
                else:
                    exc.completion_recorded = reason == 'provider request completed'
            raise

    def prepare(self, spec, provider):
        from .login_store import _private_directory
        # Validate every prospective source, including the not-yet-published CA,
        # before issuing any private trust material.
        binds, _masks, _hidden, _environment = ContainerRuntime._repository_view(self.runtime, spec)
        self.roots = tuple(dict.fromkeys([spec.workspace, *(source for source, _target in binds), str(self.public_path)]))
        self.transport.required_roots = self.roots
        self.transport._check_roots(self.roots, prospective=(str(self.public_path),))
        self.phase('network-preparing')
        # Pre-existing or refused foreign networks are NEVER owned by this run.
        if self.manager._inspect_network(self.manager.network_name(self.token)) is not None:
            raise ValueError('run network already exists')
        self.network = self.manager.prepare_run(self.token, provider, owner_id=self.data['owner_id'])
        if isinstance(self.network, Refusal):
            raise ContainerLaunchRefused(self.network.reason, self.network.message, self.network)
        self.phase('network-prepared', network_owned=True)
        info = self.manager._inspect_network(self.network.name)
        subnets = info.get('subnets', [])
        self.gateway = subnets[0].get('gateway') if len(subnets) == 1 else None
        import ipaddress
        subnet = ipaddress.ip_network(self.network.subnet)
        if (self.gateway != str(subnet.network_address + 1)
                or self.gateway == self.network.proxy_address):
            raise ValueError('gateway read-back refused')
        self.phase('tls-preparing')
        self.transport._lock()
        if self.transport.tls_path.exists():
            raise ValueError('stale TLS ownership')
        self.transport._certificates()
        self.phase('trust-publishing')
        root = self.public_path.parent.parent
        _private_directory(root, create=True)
        _private_directory(self.public_path.parent, create=True)
        certificate = (self.transport.tls_path / 'ca.pem').read_bytes()
        fd = os.open(self.public_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
        try:
            os.write(fd, certificate)
            os.fsync(fd)
        finally:
            os.close(fd)
        self.check_public_certificate()
        self.transport._check_roots(self.roots)
        self.transport._active = True
        self.transport._network_started = True
        self.phase('process-starting')
        self.process.start()
        self.phase('prepared')
        runs = getattr(self.runtime, '_trusted_runs', None)
        if runs is None:
            self.runtime._trusted_runs = runs = {}
        runs[self.token] = self
        return self.transport.launch_plan(workload_roots=self.roots)

    def check_public_certificate(self):
        info = self.public_path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o222 or self.public_path.resolve() != self.public_path
                or self.public_path.read_bytes() != (self.transport.tls_path / 'ca.pem').read_bytes()):
            raise ValueError('public certificate changed')

    def bind_workload(self, info):
        from .login_proxy import NetworkPeer
        import ipaddress
        if (not self.process.ready or not isinstance(info, dict)
                or info.get('Config', {}).get('Labels', {}).get(RUN_LABEL) != self.token):
            raise ValueError('workload not owned')
        networks = info.get('NetworkSettings', {}).get('Networks', {})
        if set(networks) != {self.network.name}:
            raise ValueError('workload network mismatch')
        peer = networks[self.network.name].get('IPAddress')
        if (ipaddress.ip_address(peer) not in ipaddress.ip_network(self.network.subnet)
                or peer in (self.gateway, self.network.proxy_address)):
            raise ValueError('workload peer not distinct')
        self.transport.peer = NetworkPeer(self.token, peer, self.gateway)

    def stop(self, binding):
        """ProxyTransport adapter: called only after its forwards have joined."""
        self.phase('network-releasing')
        # A create may have succeeded before its reply/journal update. The nonce
        # was durable before preparation and is stamped by that exact create.
        info = self.manager._inspect_network(self.manager.network_name(self.token))
        if info is not None:
            if info.get('labels', {}).get('cocolo.network-owner') != self.data['owner_id']:
                if self.data.get('network_owned'):
                    return False  # our owned network was replaced: unknown, preserve custody
            else:
                released = self.manager.release_run(self.token)
                if released.outcome not in ('removed', 'absent'):
                    return False
                if self.manager._inspect_network(self.manager.network_name(self.token)) is not None:
                    return False
        self.phase('project-releasing')
        released = self.manager.release_project_if_unused()
        if released.outcome not in ('removed', 'absent'):
            return False
        self.phase('trust-removing')
        if self.public_path.exists():
            self.public_path.unlink()
        if self.public_path.parent.exists():
            self.public_path.parent.rmdir()
        self.phase('tls-removing')
        return True

    def before_unlock(self):
        self.phase('unlocking')

    def recover(self, binding):
        return self.stop(binding)

    def release(self, deadline):
        # Refuse forwarding immediately, even if the lock, reload or journal fails.
        self.transport._retirement.set()
        self.transport._active = False
        self.deadline = deadline
        self.manager.deadline = deadline
        try:
            if self.data['phase'] == 'released':
                return True
            self.phase('listener-retiring')
            if self.process.stop(deadline, join=False) is not True:
                return False
            self.phase('forwards-cancelling')
            operation = self.transport._operation
            if operation is not None and not operation.cancel(deadline=deadline):
                return False
            if self.process.thread is not None:
                self.process.thread.join(max(0, deadline - time.monotonic()))
                if self.process.thread.is_alive():
                    return False
            # A failed start may own a network before the transport acquired its lock.
            if self.transport._lock_file is None:
                if self.transport.recover(deadline=deadline) is not True:
                    return False
            else:
                self.transport._network_started = True
                if self.transport.stop(deadline=deadline) is not True:
                    return False
            self.phase('released')
            getattr(self.runtime, '_trusted_runs', {}).pop(self.token, None)
            return True
        except Exception:
            return False
        finally:
            self.manager.deadline = None


def runtime_for(project_id, machine, **options):
    """S19b-2a: a ContainerRuntime for the resolver's answer: bound to the machine, unbound (off a Mac, none set),
    or refusing every launch before podman."""
    if isinstance(machine, Refusal):
        return TrustedContainerRuntime(project_id, unavailable=machine, **options)
    if isinstance(machine, MachineSpec):
        return TrustedContainerRuntime(project_id, machine_spec=machine, **options)
    return TrustedContainerRuntime(project_id, **options)


def egress_share_root(runtime, config=None):
    """H-N09: the one folder this runtime's containers can see from the host: the machine's shared root on a Mac (its
    stored setting, resolved again for a runtime bound only by name), else the workspace base (Linux, no machine): the
    configuration's, else the runtime's, else the host scratch base, exactly as `launcher_for` chooses it, so the
    launcher and HM-1's sweep (a runtime made without a base) name the same records folder."""
    from .container_runtime import Refusal as _Refusal, machine_workspace_root
    spec = runtime.machine_spec
    if spec is None and runtime.machine is not None:
        spec = machine_for(runtime.state_root)
        if not isinstance(spec, MachineSpec) or spec.name != runtime.machine:
            raise ValueError("the shared root of CoCoLo's machine is not known")
    if spec is not None:
        root = machine_workspace_root(spec)
        if isinstance(root, _Refusal):
            raise ValueError("the shared root of CoCoLo's machine is not usable")
        return root
    from .host_paths import host_scratch_base
    base = getattr(config, 'workspace_base', None) or runtime.workspace_base or host_scratch_base()
    if base is None:
        raise ValueError('no workspace base is known for the egress records')
    return os.path.realpath(base)


def egress_paths(runtime, config=None):
    """H-N09 (GL-CON-10, RQ:85; GL-STORE-1a, RQ:91): (authority, records). `authority` is the protected folder beside
    the runner store (<state>/projects/<id>/egress: the policy lock; never mounted). `records` is the proxy-facing
    folder the egress proxy writes, in the shared root's egress folder (<shared root>/egress/<id>): the state root is
    never shared, so it is never inside it, equal to it or above it (refused)."""
    from .container_runtime import protected_roots, share_layout
    authority = Path(runtime.state_root) / 'projects' / runtime.project_id / 'egress'
    records = Path(share_layout(egress_share_root(runtime, config)).egress) / runtime.project_id
    if overlaps_protected(str(records), protected_roots(runtime.state_root)):
        raise ValueError('the egress records folder would be inside CoCoLo state or private scratch')
    return authority, records


def _require_private_folder(folder):
    """ValueError unless `folder` is a real folder (no link), owned by this user, mode 0700 (nothing for others)."""
    info = os.lstat(folder)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700
            or os.path.realpath(folder) != str(folder)):
        raise ValueError('an egress folder is not a private folder of this user (owner, mode 0700, no link)')


def networks_for_runtime(runtime, config):
    """One project's network manager, on exactly the runtime's bound runner and state root."""
    from .run_network import RunNetworks
    # GL-STORE-1(a): the protected sibling of the runner store (runner_store.SIBLING_RECORDS 'egress').
    authority = Path(runtime.state_root) / 'projects' / runtime.project_id / 'egress'
    checked, records = egress_paths(runtime, config)
    if checked != authority:
        raise ValueError('the egress authority folder is not the protected sibling of the runner store')
    for folder in (authority, records):
        if os.path.realpath(folder) != str(folder):
            raise ValueError('the egress records path must not contain symlinks')
    authority.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not records.parent.parent.is_dir():
        raise ValueError('the shared root for the egress records does not exist')
    for folder in (records.parent, records):  # owner-only, made one by one (never the shared root itself)
        folder.mkdir(mode=0o700, exist_ok=True)
    # Fix round 1 (A2): a folder that already existed is used only when it is still a real folder (not a link), owned
    # by this user and closed to everyone else; the records folder is mounted into the proxy, the authority never.
    for folder in (authority, records.parent, records):
        _require_private_folder(folder)
    return RunNetworks(runtime.project_id, str(records), config.image, authority_dir=str(authority),
        name_prefix=config.name_prefix, runner=runtime.runner, state_root=str(runtime.state_root))


def launcher_for(project_id, journal, settings=None, *, machine=None, runtime_options=None):
    """The project service's launcher, or None while the switch is off. S19b-2a/2c: every new launch goes to the
    machine the journal's state folder has set AT THAT LAUNCH (`machine_for`, resolved again each time), never to
    podman's default machine; a started container keeps the machine it was started on. `machine` fixes the answer
    and `runtime_options` are extra ContainerRuntime options (tests: a fake podman)."""
    config = SETTINGS if settings is None else settings
    if config is None:
        return None
    if ACTIVATION_BLOCKERS:  # every caller, explicit settings included: no argument opens a gate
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
               **(runtime_options or {}), 'launch_config': config}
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


# S26 go-live U2 (GL-ID-1): the selected CoCoLo login is not (or no longer) bound to the admitted account identity.
IDENTITY_MISMATCH = 'cocolo_login_identity_mismatch'
IDENTITY_LOCK_BUSY = 'cocolo_login_identity_lock_busy'
_HEX = frozenset('0123456789abcdef')


def _fingerprint(value):
    """An account fingerprint: a lowercase SHA-256 hex digest."""
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX


def _not_bound(selected, taken):
    return (f'The selected CoCoLo login {selected.provider}/{selected.name} is not bound to the admitted account (it '
            f'has no trusted sign-in identity, is held after an identity mismatch, or was signed in as another '
            f'account); {taken}; no child was started.')


@dataclass
class _Admission:
    """A run's reserved login writer and, once bound, the account of its before observation."""
    store: object
    selected: object
    account_fingerprint: str
    observed: str | None = None


@dataclass(frozen=True)
class IdentityObservation:
    """The after observation's decision: `admitted` (settle against account_fingerprint) or `identity_mismatch`
    (account_fingerprint None: never counted against the admitted account)."""
    outcome: str
    account_fingerprint: str | None


@dataclass
class _Stop:
    """One container's stops: serialized by `lock`; the first reason; proven gone or when to try again."""
    started: StartedContainer
    reason: str
    lock: threading.Lock = field(default_factory=threading.Lock)
    attempts: int = 0
    gone: bool = False
    _retry_at: float | None = None
    _retry_lock: object = field(default_factory=threading.Lock, repr=False)
    listeners: list = field(default_factory=list)
    generation: object = None

    @property
    def retry_at(self):
        with self._retry_lock:
            return self._retry_at

    @retry_at.setter
    def retry_at(self, value):
        with self._retry_lock:
            self._retry_at = value

    def retry_due(self, now):
        with self._retry_lock:
            return self._retry_at is not None and now >= self._retry_at

    def queue_retry(self, when):
        with self._retry_lock:
            if self._retry_at is None:
                self._retry_at = when


def bind_preparation_launcher(launcher, runtime):
    """Validate an existing launch owner without exposing its construction seam."""
    from .codex_preparation import PreparationError
    if (not isinstance(runtime, ContainerRuntime) or launcher is None
            or getattr(runtime, '_custody_launcher', None) is not launcher or runtime is not launcher.runtime):
        raise PreparationError('preparation_not_authorized')
    launcher.bind_preparation_runtime(runtime)


# The preparation lane retains the objects; this index retains only identity snapshots.
# Its lock is the lane registry lock, so pending lane claims and launcher claims are
# checked atomically. No filesystem object is opened at import time.
_PREPARATION_TREES = {}
RUN_LOCK_WAIT_SECONDS = 5.0


@dataclass(frozen=True)
class _Tree:
    path: str
    inode: tuple | None
    ancestors: tuple
    spelling: str
    entry_inode: tuple | None

    @staticmethod
    def entry_at(source):
        try:
            entry = os.lstat(source)
        except OSError:
            return None
        return entry.st_dev, entry.st_ino

    @staticmethod
    def at(source):
        from .container_runtime import _canonical, _identity
        spelling = os.path.abspath(os.fspath(source))
        path = _canonical(spelling)
        ancestors = []
        parent = os.path.dirname(path)
        while parent != path:
            identity = _identity(parent)
            if identity is not None:
                ancestors.append(identity)
            path_parent = os.path.dirname(parent)
            if path_parent == parent:
                break
            parent = path_parent
        return _Tree(path, _identity(path), tuple(ancestors), spelling, _Tree.entry_at(spelling))

    def same(self, other):
        return (self.spelling == other.spelling or self.path == other.path
                or self.inode is not None and self.inode == other.inode
                or self.entry_inode is not None and self.entry_inode == other.entry_inode)

    def overlaps(self, other):
        return (self.same(other) or os.path.commonpath((self.path, other.path)) in (self.path, other.path)
                or self.inode is not None and self.inode in other.ancestors
                or other.inode is not None and other.inode in self.ancestors)

    def unchanged(self):
        current = _Tree.at(self.spelling)
        return current.path == self.path and current.inode == self.inode


def _preparation_trees():
    """Snapshot pending lane claims without filesystem work under the map lock."""
    from .codex_preparation import _PREPARATION_OWNERS, _PREPARATION_OWNERS_LOCK
    while True:
        with _PREPARATION_OWNERS_LOCK:
            for key, (ref, _) in tuple(_PREPARATION_TREES.items()):
                if ref() is None:
                    del _PREPARATION_TREES[key]
            pending = {id(value): value for value in _PREPARATION_OWNERS.values()
                       if id(value) not in _PREPARATION_TREES}
            if not pending:
                return [(ref(), trees) for ref, trees in _PREPARATION_TREES.values() if ref() is not None]
        snapshots = {key: tuple(_Tree.at(path) for path in (value.workspace, value.export) if path is not None)
                     for key, value in pending.items()}
        with _PREPARATION_OWNERS_LOCK:
            live = {id(value) for value in _PREPARATION_OWNERS.values()}
            for key, value in pending.items():
                if key in live:
                    _PREPARATION_TREES.setdefault(key, (weakref.ref(value), snapshots[key]))


def _preparation_at(tree):
    from .codex_preparation import PreparationError
    found = [prepared for prepared, roots in _preparation_trees()
             if any(root.overlaps(tree) for root in roots)]
    if len(found) > 1:
        raise PreparationError('preparation_not_authorized')
    return found[0] if found else None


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
        runtime.launch_config = config
        runtime._custody_launcher = self
        self._resolve, self._runtime_options = resolve, dict(runtime_options or {'name_prefix': runtime.name_prefix})
        self._runtime_options['launch_config'] = config
        self._preparation_runtime = None
        self._preparation_runtimes = set()
        self._child_deaths = {}  # generation-specific primitive proof, never composite stop success
        self._preparations = {}
        self._lock_context = _thread_state()
        self._run_locks = {}  # preparation row -> per-token creation -> stop record; bounded acquisition
        self._create_attempts = {}  # engine invocation may have happened; not proof of successful create
        self._generation_metadata = {}  # full descriptor, independent of stop arrival
        self._generations = {}
        self._runtimes, self._machine_runtimes = {}, {}  # token -> the run's runtime; machine -> a stop runtime
        # Tests only: the local command that stands in for the attached container output.
        self._attach = attach
        self._clock = clock
        self._stops, self._stops_lock = {}, threading.RLock()  # token -> _Stop
        self._executor, self._closed = None, False
        # UAB4: keep the SAME reentrant lock as network_policy/HM-1. start's
        # failed preparation releases its owner while still holding this lock.
        self._network_lock = NETWORK_LOCK
        self._networks = {}  # machine -> network manager; shared proxy policy changes are serialized
        self._network_runs = {}  # active/uncertain provider runs; HM-1 owns any failed release after OS death
        self._admissions = {}  # run handle -> _Admission (reserved writer); bounded by the driver's registered runs
        # GL-ID-1: launch token -> (store, login, admitted fingerprint, container name) of each contained dispatch, for
        # its after observation; removed on the first decision. Unknown/decided tokens are refused.
        self._bound = {}
        self._runner_starting = set()
        self._runner_admissions = {}  # one pending writer per session; transferred at start

    @contextmanager
    def _admission_for(self, key):
        # Reservations and identity decisions can perform I/O; only the same
        # dispatch/session waits for them, and every such wait has a deadline.
        with self._creation_for(('admission', key)) as acquired:
            if not acquired:
                raise ContainerLaunchRefused('invalid_spec', 'An admission operation is still in progress; retry.')
            yield

    def _publish_admission(self, mapping, key, value, writer):
        with self._stops_lock:
            closed = self._closed
            if not closed:
                mapping[key] = value
        if closed:
            writer.finish(gone=True)
            raise ContainerLaunchRefused('invalid_spec', 'The launcher is closing; no child was started.')

    def admit_dispatch(self, run_handle, provider, account_fingerprint=None):
        """GL-ID-1/S20-6: compare the account's stored identity before reserving a writer or registering a run.

        New admissions require a fingerprint; start_dispatch may reuse an existing admission without repeating it.
        """
        from .login_store import LoginStore, LoginBusy, IdentityLockBusy
        with self._admission_for(('dispatch', run_handle)):
            with self._stops_lock:
                closed = self._closed
                admission = self._admissions.get(run_handle)
            if closed:
                raise ContainerLaunchRefused('invalid_spec', 'The container launcher is closing; no child was started.')
            if admission is not None:
                if (admission.selected.provider != provider or (account_fingerprint is not None
                        and account_fingerprint != admission.account_fingerprint)):
                    raise ContainerLaunchRefused(IDENTITY_MISMATCH,
                        _not_bound(admission.selected, 'no dispatch slot was taken'))
                return
            name = dict(self.config.login_names).get(provider)
            try:
                store = LoginStore(self.current_runtime().state_root)
                selected = store.login(provider, name)
                # A missing, held or different trusted identity refuses before its writer is even asked for
                # (so the owner is told to sign in, not to wait), and before any slot is taken.
                bound = store.bound_identity(selected.provider, selected.name)
                matches = _fingerprint(account_fingerprint) and bound == account_fingerprint
                if matches:
                    selected = self._reserve_writer(store, provider, name)
            except (LoginBusy, IdentityLockBusy, ValueError, OSError) as error:
                busy = isinstance(error, LoginBusy)
                locked = isinstance(error, IdentityLockBusy)
                reason = ('The trusted CoCoLo login identity is being updated; retry shortly; '
                          'no dispatch slot was taken; no child was started.' if locked else
                          'CoCoLo login already has a writer; retry when it finishes; no child was started.' if busy
                          else 'The selected CoCoLo login is unavailable; no dispatch slot was taken; no child was started.')
                code = IDENTITY_LOCK_BUSY if locked else 'cocolo_login_busy' if busy else 'cocolo_login_unavailable'
                raise ContainerLaunchRefused(code, reason) from None
            if not matches:
                raise ContainerLaunchRefused(IDENTITY_MISMATCH, _not_bound(selected, 'no dispatch slot was taken'))
            self._publish_admission(self._admissions, run_handle,
                                    _Admission(store, selected, account_fingerprint), selected.writer)

    @staticmethod
    def _reserve_writer(store, provider, name):
        """GL-ID-3: one nonblocking writer path; an admitted route never changes provider."""
        from .login_store import LoginBusy
        try:
            return store.reserve(provider, name)
        except LoginBusy:
            raise ContainerLaunchRefused('cocolo_login_busy',
                'CoCoLo login already has a writer; busy, retry later; '
                'no capacity was taken and no child was started.') from None

    def reserve_runner_writer(self, session_id, provider):
        """Host/proxy credential-refresh ownership, without mounting credentials in the runner."""
        from .login_store import LoginStore
        if ACTIVATION_BLOCKERS:
            raise ContainerLaunchRefused('invalid_spec', 'The runner gates are closed; no child was started.')
        with self._admission_for(('runner', session_id)):
            with self._stops_lock:
                closed = self._closed
                starting = session_id in self._runner_starting
                selected = self._runner_admissions.get(session_id)
            if closed:
                raise ContainerLaunchRefused('invalid_spec', 'The launcher is closing; no child was started.')
            if starting:
                raise ContainerLaunchRefused('invalid_spec',
                    'The runner session is already active; no child was started.')
            if selected is not None:
                if selected.provider != provider:
                    raise ContainerLaunchRefused('invalid_spec', 'The reserved provider cannot be substituted.')
                return selected
            try:
                store = LoginStore(self.current_runtime().state_root)
                selected = self._reserve_writer(store, provider, dict(self.config.login_names).get(provider))
            except (ValueError, OSError):
                raise ContainerLaunchRefused('cocolo_login_unavailable',
                    'The selected CoCoLo login is unavailable; no capacity was taken and no child was started.') from None
            self._publish_admission(self._runner_admissions, session_id, selected, selected.writer)
            return selected

    def reserve_runner_successor(self, session_id, provider, predecessor):
        """Reserve the old writer continuously; custody still fences successor create."""
        with self._admission_for(('runner', session_id)):
            with self._stops_lock:
                closed = self._closed or session_id in self._runner_starting
                reserved = session_id in self._runner_admissions
                bound = self._bound.get(predecessor.token)
            if closed or ACTIVATION_BLOCKERS:
                raise ContainerLaunchRefused('invalid_spec', 'The successor cannot be reserved; no capacity was taken.')
            if reserved:
                return self.reserve_runner_writer(session_id, provider)
            runtime = self.runtime_of(predecessor)
            writer = runtime._login_leases.get(predecessor.name)
            if writer is None or self.journal.custody_closed(predecessor.token):
                return self.reserve_runner_writer(session_id, provider)
            from .login_store import LoginStore
            try:
                if bound is None:
                    raise ValueError('the predecessor login binding is unavailable')
                selected = bound[1]
                if (selected.provider != provider or selected.writer is not writer
                        or bound[3] != predecessor.name or selected.state_root != runtime.state_root):
                    raise ValueError('the predecessor login binding does not match its custody')
                store = LoginStore(selected.state_root)
                # Revalidate availability, but never replace the bound selection
                # with a login named by configuration changed during the run.
                if store.login(provider, selected.name).path != selected.path:
                    raise ValueError('the predecessor login path changed')
                successor = writer.reserve_successor()
            except (ValueError, OSError) as error:
                raise ContainerLaunchRefused('cocolo_login_busy', 'Writer busy, retry later; ' + str(error)) from None
            self._publish_admission(self._runner_admissions, session_id,
                                    replace(selected, writer=successor), successor)

    def release_runner_writer(self, session_id):
        with self._admission_for(('runner', session_id)), self._stops_lock:
            selected = self._runner_admissions.pop(session_id, None)
        if selected is not None:
            selected.writer.finish(gone=True)  # only an unused admission; started writers belong to runtime custody

    def bind_observation(self, run_handle, fingerprint):
        """GL-ID-1: bind the run's before observation (the account fingerprint the account admits the run against at
        its claim) to its reserved login. It must be the login's trusted identity: otherwise the reservation is given
        back and IDENTITY_MISMATCH is raised, before any lease or claim of the run."""
        from .login_store import IdentityLockBusy
        locked = False
        with self._admission_for(('dispatch', run_handle)):
            with self._stops_lock:
                admission = self._admissions.get(run_handle)
            try:
                matches = (admission is not None and _fingerprint(fingerprint)
                           and admission.account_fingerprint == fingerprint
                           and admission.store.bound_identity(admission.selected.provider, admission.selected.name)
                           == fingerprint)
            except IdentityLockBusy:
                locked = True
                matches = False
            with self._stops_lock:
                if matches and self._admissions.get(run_handle) is admission:
                    admission.observed = fingerprint
                    return
                if self._admissions.get(run_handle) is admission:
                    self._admissions.pop(run_handle, None)

        if admission is not None:
            admission.selected.writer.finish(gone=True)
            if locked:
                raise ContainerLaunchRefused(IDENTITY_LOCK_BUSY,
                    'The trusted CoCoLo login identity is being updated; retry shortly; no claim was sent.') from None
            raise ContainerLaunchRefused(IDENTITY_MISMATCH, _not_bound(admission.selected, 'no claim was sent'))
        raise ContainerLaunchRefused(IDENTITY_MISMATCH, 'The run holds no CoCoLo login admission; no claim was sent.')

    def restore_observation(self, token):
        """Recovery only: restore this run's durable before binding after complete death proof."""
        from .login_store import LoginStore
        with self._admission_for(('observation', token)):
            entry = self.journal.entry(token)
            if (entry is None or entry['instance'] != self.journal.instance
                    or entry.get('container_id') is None or not self.journal.custody_closed(token)
                    or entry.get('identity_outcome') is not None
                    or entry.get('identity_pending') != 'unresolved'):
                return None
            binding = entry.get('identity_binding')
            if binding is None:
                return None  # Older records require trusted owner reconciliation.
            selected = SimpleNamespace(provider=binding['provider'], name=binding['login'])
            store = LoginStore(self.runtime.state_root)
            with self._stops_lock:
                self._bound[token] = (store, selected, binding['fingerprint'], entry['container_name'])
            return binding['provider']

    def observe_after(self, started, fingerprint):
        """GL-ID-1: the login's identity observed again (from the trusted side) after the run. The admitted account:
        the run settles against it. Another account: the run settles as `identity_mismatch` (account_fingerprint None:
        never counted against the admitted account), the login is held (no admission until the owner signs it in
        again) and status alerts the owner (`launch_journal.container_holds`). ValueError for an unknown/decided run
        or a malformed observation (they decide nothing). A failed hold write leaves settlement uncertain and the
        token consumed, never eligible for a later admitted decision."""
        if not _fingerprint(fingerprint):
            raise ValueError('an after observation is a lowercase account fingerprint')
        token = getattr(started, 'token', None)
        with self._admission_for(('observation', token)):
            with self._stops_lock:
                bound = self._bound.get(token)
            if bound is None or bound[3] != started.name:
                raise ValueError('no undecided contained run of this launcher has that container')
            store, selected, observed, container = bound
            # Serialize consumers while journal I/O runs outside the map lock.
            # A failed durable consume retains the binding for recovery.
            self.journal.consume_identity_observation(token)
            with self._stops_lock:
                if self._bound.get(token) is bound:
                    del self._bound[token]
        # Later store/hold failures leave the durable decision consumed.
        from .login_store import IdentityLockBusy
        def pending(decision):
            try:
                self.journal.identity_pending(token, decision)
            except (JournalError, OSError):
                # This independent refusal is never cleared by sign-in, including a
                # concurrent sign-in. No journal decision was durably established.
                store.hold_identity_uncertain(selected.provider, selected.name,
                                              container=container, reconciliation=True)
                raise

        decision = 'uncertain'
        deadline = time.monotonic() + 0.5
        while True:
            try:
                if fingerprint == observed and store.bound_identity(selected.provider, selected.name) == observed:
                    self.journal.identity_admitted(token)
                    return IdentityObservation('admitted', observed)
                decision = 'mismatch'
                pending(decision)
                store.hold_identity_mismatch(selected.provider, selected.name, container=container)
                break
            except IdentityLockBusy:
                if time.monotonic() >= deadline:
                    pending(decision)
                    store.hold_identity_uncertain(selected.provider, selected.name, container=container)
                    raise ContainerLaunchRefused(IDENTITY_LOCK_BUSY,
                        'The identity status is busy, retry; the run settlement remains uncertain and the login '
                        'is held until the owner signs in again.') from None
        self.journal.identity_mismatch(token)
        return IdentityObservation('identity_mismatch', None)

    def release_admission(self, run_handle):
        with self._admission_for(('dispatch', run_handle)), self._stops_lock:
            admission = self._admissions.pop(run_handle, None)
        if admission is not None:
            admission.selected.writer.finish(gone=True)  # reserved only: dispatch transfers it out of this map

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
        if found is not None:
            return found
        # Construction resolves filesystem paths; unrelated stops must not wait
        # for it. Concurrent constructors publish only one cached runtime.
        if machine is not None:
            candidate = TrustedContainerRuntime(self.runtime.project_id, machine=machine, **self._runtime_options)
        elif sys.platform == 'darwin':
            candidate = TrustedContainerRuntime(self.runtime.project_id, unavailable=MACHINE_NOT_SET,
                                                **self._runtime_options)
        else:
            candidate = TrustedContainerRuntime(self.runtime.project_id, **self._runtime_options)
        candidate._custody_launcher = self
        with self._stops_lock:
            return self._machine_runtimes.setdefault(machine, candidate)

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
        """PP-2: the installed adapter owns command/stdin; the selected login remains on the trusted proxy side."""
        from .login_store import IdentityLockBusy
        selected = None
        try:
            read_only_config(self.config)
            entry = self.journal.container_entry(bridge_run_id)
            if entry is None or entry['state'] != 'intent':
                raise ContainerLaunchRefused('no_intent', 'No admitted container intent; no child was started.')
            self.admit_dispatch(entry['run_handle'], adapter.provider_id)
            with self._admission_for(('dispatch', entry['run_handle'])), self._stops_lock:
                admission = self._admissions.pop(entry['run_handle'])
            store, selected, observed = admission.store, admission.selected, admission.observed
            # GL-ID-1: the login must still be bound to the account of the run's before observation (the one its claim
            # was admitted against); checked again here, before any create.
            if observed is None or store.bound_identity(selected.provider, selected.name) != observed:
                selected.writer.finish(gone=True)
                raise ContainerLaunchRefused(IDENTITY_MISMATCH, _not_bound(selected, 'the run was not started'))
        except ContainerLaunchRefused:
            raise
        except IdentityLockBusy:
            if selected is not None:
                selected.writer.finish(gone=True)
            raise ContainerLaunchRefused(IDENTITY_LOCK_BUSY,
                'The trusted CoCoLo login identity is being updated; retry shortly; no child was started.') from None
        except Exception:
            raise ContainerLaunchRefused('invalid_spec', 'The CoCoLo login could not be prepared; no child was started.') from None
        try:
            self.journal.bind_identity_observation(entry['token'], selected.provider, selected.name, observed)
        except Exception:
            selected.writer.finish(gone=True)
            raise ContainerLaunchRefused('invalid_spec', 'The checked login binding could not be recorded; no child was started.') from None
        try:
            started = self.start_provider(bridge_run_id, adapter, store, selected.name, request=request,
                workspace=workspace, run_tag=run_tag, deadline_ns=deadline_ns, networked=True, _selected=selected).handle
            with self._stops_lock:
                self._bound[started.token] = (store, selected, observed, started.name)
            return started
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

    def monitor_dispatch(self, started, adapter, request, *, workspace, deadline_ns, cancel=None):
        """F5: admit prompt-only Claude init before returning its running handle.

        No output from this route is published. The shared bounded bridge reader
        validates framing, and the adapter's host policy admits init before any
        later frame. Successful admission ends only the local log follower, not
        the container: the runner must keep handling control requests. This runs
        after start_dispatch has released its admission,
        journal and policy locks; stopping must never re-enter network_policy
        from a journal method or callback.
        """
        from . import bridge
        reason = 'monitor_unavailable'
        try:
            fence = adapter.container_init_fence(request)
            def admit(frame):
                if fence.feed(frame):
                    # The bridge confirms follower/watchdog cleanup before this
                    # host-only sentinel can count as successful admission.
                    raise bridge._Abort('contained_init_admitted')
            outcome = bridge.run_child(self.attach_arguments(started),
                environment=self.attach_environment(started, {}), cwd=Path(workspace),
                deadline_seconds=max(0, (deadline_ns - time.monotonic_ns()) / 1_000_000_000),
                on_frame=admit, cancel=cancel)
            if outcome['abort'] == 'contained_init_admitted' and fence.initialized:
                if cancel is None or not cancel():
                    return
                outcome['abort'] = 'cancelled'
            if outcome['abort'] is None:
                fence.finish()
            abort = outcome['abort']
            reason = (abort if abort in CONTAINER_STOP_REASONS else
                      'absolute_deadline' if abort == 'timed_out' else
                      'cancel_requested' if abort == 'cancelled' else
                      'monitor_unavailable' if abort == 'watchdog_unavailable' else
                      'launch_refused')
        except bridge._Abort as error:
            reason = error.reason if error.reason in CONTAINER_STOP_REASONS else 'monitor_unavailable'
        except Exception:
            # Neither child text nor local exception details cross the runner's
            # alert boundary. The container still requires the normal stop proof.
            reason = 'monitor_unavailable'
        try:
            gone = self.stop(started, reason)
        except Exception:
            gone = False
        raise ContainerLaunchRefused(reason, 'The contained Claude output was refused; ' +
            ('the container is stopped.' if gone else 'cleanup still needs OS death proof.'), may_exist=not gone) from None

    def result_scrubber(self, provider, bridge_run_id=None, *, session_id=None):
        """Only host-selected login roots supply secrets; nothing is sent to the engine."""
        from .result_scrubbing import REFUSAL, ResultScrubber
        entry = self.journal.container_entry(bridge_run_id) if bridge_run_id is not None else None
        with self._stops_lock:
            admission = self._admissions.get(entry['run_handle']) if entry is not None else None
            bound = self._bound.get(entry['token']) if entry is not None else None
            selected = admission.selected if admission is not None else bound[1] if bound is not None else None
            if session_id is not None and entry is not None and entry['state'] == 'intent':
                # A runner's pending session owns its exact selected Login. Never
                # borrow another session's or a dispatch admission's selection.
                selected = self._runner_admissions.get(session_id)
            # C2 (D1246) refuses a provider run with no selected login instead of falling back to configuration. A
            # generic contained helper (provider None) has no login at all: it gets no login folders, exactly as before
            # C2, and a helper that somehow holds a selected login is refused (D1259).
            if provider is None:
                if selected is not None:
                    raise ValueError(REFUSAL)
                folders = []
            elif selected is None or selected.provider != provider:
                raise ValueError(REFUSAL)
            else:
                folders = [selected.path]
        return ResultScrubber(folders)

    def start_provider(self, bridge_run_id, adapter, login_store, login_name, *, request=None,
                       login=False, workspace, run_tag, deadline_ns, networked=False, _selected=None):
        """S26: adapter-owned in-image command, CoCoLo login and fail-closed per-run network."""
        if login:
            raise ContainerLaunchRefused('invalid_spec', 'CoCoLo sign-in happens in the VM controller; '
                                         'no child was started.')
        if networked:
            read_only_config(self.config)
        entered = False
        def run(plan):
            nonlocal entered
            entered = True
            try:
                return self.start(bridge_run_id, plan.command, workspace=workspace, run_tag=run_tag,
                    deadline_ns=deadline_ns, login=plan.login, stdin_data=plan.stdin_data,
                    provider=adapter.provider_id if networked else None)
            except BaseException:
                entry = self.journal.container_entry(bridge_run_id)
                owner = self._network_runs.get(entry['token']) if entry else None
                if owner is not None and plan.login.writer._container is None:
                    plan.login.writer.claim(entry['container_name'])
                    owner.runtime._login_leases[entry['container_name']] = plan.login.writer
                    owner.runtime._login_kinds[entry['container_name']] = entry['labels']['cocolo.kind']
                    self._runtimes[entry['token']] = owner.runtime
                raise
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

    def bind_preparation_runtime(self, runtime):
        """Trusted startup only; the reviewed activation switch controls this path."""
        from .runner import runner_refused
        from .codex_preparation import PreparationError
        if runner_refused() or runtime is not self.runtime or runtime.launch_config is not self.config:
            raise PreparationError('preparation_not_authorized')
        with self._stops_lock:
            if self._preparation_runtime is not None:
                raise PreparationError('preparation_not_authorized')
            self._preparation_runtime = runtime
            self._preparation_runtimes.add(runtime)

    def preparation_runtime(self):
        """Trusted fresh preparation only; old jobs and children keep their runtime."""
        from .codex_preparation import require_contained_owner
        require_contained_owner(self._preparation_runtime, self)
        runtime = self.current_runtime()
        if runtime.unavailable is not None:
            refusal = runtime.unavailable
            raise ContainerLaunchRefused(refusal.reason, refusal.message, refusal)
        with self._stops_lock:
            for approved in self._preparation_runtimes:
                if (approved.unavailable is None and approved.machine == runtime.machine
                        and approved.machine_spec == runtime.machine_spec
                        and approved.launch_config is self.config):
                    require_contained_owner(approved, self)
                    return approved
            runtime._custody_launcher = self
            self._preparation_runtimes.add(runtime)
            require_contained_owner(runtime, self)
            return runtime

    def register_preparation(self, prepared, runtime):
        from .codex_preparation import (PreparationError, require_contained_owner,
                                       _PREPARATION_OWNERS, _PREPARATION_OWNERS_LOCK)
        require_contained_owner(runtime, self)
        if prepared.export is None:
            raise PreparationError('preparation_not_authorized')
        trees = tuple(_Tree.at(path) for path in (prepared.workspace, prepared.export))
        workspace, export = trees
        if os.fspath(prepared.export) != export.path:
            raise PreparationError('preparation_not_authorized')
        # Claim the already-inspected sources atomically with overlap validation.
        # codex_preparation.claim_preparation resolves paths itself; repeating that
        # filesystem work under this outer registry lock would block unrelated runs.
        while True:
            _preparation_trees()
            with _PREPARATION_OWNERS_LOCK:
                if any(id(value) not in _PREPARATION_TREES for value in _PREPARATION_OWNERS.values()):
                    continue
                for ref, roots in _PREPARATION_TREES.values():
                    previous = ref()
                    if previous is not None and previous is not prepared and any(
                            a.overlaps(b) for a in trees for b in roots):
                        raise PreparationError('preparation_not_authorized')
                existing = _PREPARATION_TREES.get(id(prepared))
                if (existing is not None and existing[1] != trees or prepared._retired
                        or prepared._owner is not None and prepared._owner is not self):
                    raise PreparationError('preparation_not_authorized')
                object.__setattr__(prepared, '_owner', self)
                for root in trees:
                    _PREPARATION_OWNERS[root.path] = prepared
                _PREPARATION_TREES[id(prepared)] = (weakref.ref(prepared), trees)
                with self._stops_lock:
                    previous = self._preparations.get(export.path)
                    if previous is not None:
                        if previous['prepared'] is not prepared or previous['closed']:
                            raise PreparationError('preparation_not_authorized')
                        return
                    self._preparations[export.path] = {'prepared': prepared, 'runtime': runtime,
                        'lock': threading.RLock(), 'tokens': {}, 'closed': False, 'source': export.path,
                        'workspace': workspace, 'export': export}
                return

    def stop_preparation(self, workspace):
        """Normalize once, select the exact custody row, then prove its children gone."""
        from .codex_preparation import PreparationError
        tree = _Tree.at(workspace)
        try:
            prepared = _preparation_at(tree)
        except PreparationError:
            return False
        if prepared is not None and prepared._owner is not self:
            return False
        with self._stops_lock:
            registered = list(self._preparations.items())
        # A replacement symlink changes the target inode and canonical path.
        # Compare the directory entry too, so supported case aliases still select
        # the original custody row, whose registered target identity is retained.
        rows = [(key, row) for key, row in registered
                if row['workspace'].same(tree) or tree.entry_inode is not None
                and _Tree.entry_at(row['workspace'].spelling) == tree.entry_inode]
        if prepared is not None and not rows:
            # A retired row has already proved all children gone. A lane claim
            # without a registered row has never admitted a child.
            return _Tree.at(prepared.workspace).same(tree)
        for key, row in rows:
            if not row['lock'].acquire(timeout=RUN_LOCK_WAIT_SECONDS):
                return False
            self._lock_context.depth = getattr(self._lock_context, 'depth', 0) + 1
            try:
                if not row['workspace'].unchanged() or not row['export'].unchanged():
                    return False
                row['closed'] = True
                object.__setattr__(row['prepared'], '_retired', True)
                for token, generation in tuple(row['tokens'].items()):
                    with self._stops_lock:
                        if self._child_deaths.get(token) is generation:
                            continue
                        stopped = self._stops.get(token)
                        started = self._generation_metadata.get(token)
                    if stopped is not None:
                        if not stopped.lock.acquire(timeout=RUN_LOCK_WAIT_SECONDS):
                            return False
                        try:
                            if stopped.gone and stopped.generation is generation:
                                continue
                        finally:
                            stopped.lock.release()
                    if started is None or not self.stop(started, now=True):
                        return False
                with self._stops_lock:
                    self._preparations.pop(key, None)
            finally:
                row['lock'].release()
                self._leave_creation_context()
        return True

    @contextmanager
    def _preparation_start(self, supplied, source, runtime):
        """Admission, registration and cleanup share canonical path AND filesystem identity."""
        from .codex_preparation import PreparationError, require_contained_owner
        from .container_runtime import contained_share_root, share_layout
        tree = _Tree.at(source)
        with self._stops_lock:
            rows = [row for row in self._preparations.values() if row['export'].same(tree)]
        row = rows[0] if len(rows) == 1 else None
        prepared = _preparation_at(tree)
        if prepared is not None and prepared._owner is not self:
            raise PreparationError('preparation_not_authorized')
        try:
            root = _Tree.at(share_layout(contained_share_root(runtime)).workspace)
            contained = root.overlaps(tree)
        except (ValueError, OSError):
            raise PreparationError('preparation_not_authorized') from None
        if not (contained or row is not None or prepared is not None or self._preparation_runtime is not None):
            yield None
            return
        if row is None or supplied != source or source != row['source']:
            raise PreparationError('preparation_not_authorized')
        require_contained_owner(row['runtime'], self)
        if not row['lock'].acquire(timeout=RUN_LOCK_WAIT_SECONDS):
            raise PreparationError('preparation_not_authorized')
        self._lock_context.depth = getattr(self._lock_context, 'depth', 0) + 1
        try:
            require_contained_owner(row['runtime'], self)
            if (row['closed'] or row['prepared']._owner is not self
                    or not row['workspace'].unchanged() or not row['export'].unchanged()):
                raise PreparationError('preparation_not_authorized')
            yield row
        finally:
            row['lock'].release()
            self._leave_creation_context()

    @contextmanager
    def _creation_for(self, token):
        """Short map access, then bounded wait for only this run. Never call listeners here."""
        with self._stops_lock:
            slot = self._run_locks.setdefault(token, [threading.RLock(), 0])
            slot[1] += 1
            lock = slot[0]
        acquired = lock.acquire(timeout=RUN_LOCK_WAIT_SECONDS)
        if acquired:
            self._lock_context.depth = getattr(self._lock_context, 'depth', 0) + 1
        try:
            yield acquired
        finally:
            if acquired:
                lock.release()
            with self._stops_lock:
                slot[1] -= 1
                if slot[1] == 0:
                    self._run_locks.pop(token, None)
            if acquired:
                self._leave_creation_context()

    def _leave_creation_context(self):
        self._lock_context.depth -= 1
        if self._lock_context.depth == 0:
            pending = getattr(self._lock_context, 'notifications', [])
            self._lock_context.notifications = []
            for record in pending:
                self._proven_gone(record)

    def start(self, bridge_run_id, arguments, *, workspace, run_tag, deadline_ns, login=None, stdin_data=None,
              provider=None, _attempt=None):
        """Launch the admitted run's container; `started` is on disk when this returns.

        The child's command runs inside, in the workspace (mounted at /workspace), with only the run's
        marker in its environment. The deadline (monotonic ns) is set on the container in whole
        seconds, rounded down within the persisted admission deadline. Raises ContainerLaunchRefused; a container it created is removed first
        and the journal says whether it is gone.

        S26 go-live U9 (GL-LAUNCH-2): every start opens exactly one sealed launch. `arguments` is either a
        SealedLaunch (which carries its own login, input and provider) or a plain command, sealed here with the
        read-only profile. The profile alone decides the workspace mode (GL-LAUNCH-1); a writable launcher
        configuration is refused. A runner-write start also carries the child marker (GL-STORE-6).
        """
        if isinstance(arguments, SealedLaunch) and ACTIVATION_BLOCKERS:
            with _SEAL_LOCK:
                authorization = _RUNNER_AUTHORIZATIONS.get(arguments)
            if authorization is not None:
                raise ContainerLaunchRefused('invalid_spec', 'The runner launch is not authorized; no child was started.')
        supplied = os.fspath(workspace)
        source = _Tree.at(supplied).path
        runtime = self.current_runtime()
        if runtime.unavailable is not None:
            refusal = runtime.unavailable
            raise ContainerLaunchRefused(refusal.reason, refusal.message, refusal)
        entry_for_lock = self.journal.container_entry(bridge_run_id)
        lock_token = entry_for_lock['token'] if entry_for_lock else bridge_run_id
        with self._preparation_start(supplied, source, runtime) as preparation, self._creation_for(lock_token) as acquired:
            if not acquired:
                raise ContainerLaunchRefused('invalid_spec', 'A launch or stop is still in progress; custody is held.',
                                             may_exist=True)
            if preparation is not None:
                from .codex_preparation import require_contained_owner
                require_contained_owner(preparation['runtime'], self)
            if isinstance(arguments, SealedLaunch):
                if login is not None or stdin_data is not None or provider is not None:
                    raise ContainerLaunchRefused('invalid_spec', 'A sealed launch carries its own login, input and '
                                                 'provider; no child was started.')
                sealed = arguments
            else:
                sealed = _seal_launch(PROFILE_READ_ONLY, arguments, provider=provider, login=login, stdin_data=stdin_data)
            try:
                read_only_config(self.config)
            except ValueError:
                raise ContainerLaunchRefused('invalid_spec', 'The container launch configuration is not the reviewed '
                                             'read-only profile; no child was started.') from None
            launch_profile, arguments, provider, login, stdin_data = _open_sealed(sealed)
            interactive = False
            if launch_profile == PROFILE_RUNNER_WRITE:
                with _SEAL_LOCK:
                    authorization = _RUNNER_AUTHORIZATIONS.pop(sealed, None)
                if ACTIVATION_BLOCKERS or authorization is None:
                    raise ContainerLaunchRefused('invalid_spec', 'The runner launch is not authorized; no child was started.')
                owner, run, session_id, identity, client_provider, interactive, writer = authorization
                try:
                    with runner_session_lock():
                        valid = (owner is self and run == bridge_run_id
                                 and identity == runner_session_identity(session_id)
                                 and arguments[0] == IN_IMAGE_CLIENTS[client_provider])
                except (OSError, ValueError, KeyError):
                    valid = False
                if not valid:
                    raise ContainerLaunchRefused('invalid_spec', 'The runner session authorization changed; no child was started.')
            profile = runner_write_config(self.config) if launch_profile == PROFILE_RUNNER_WRITE else self.config
            environment = {RUN_TAG_VARIABLE: run_tag}
            if launch_profile == PROFILE_RUNNER_WRITE:
                environment[CHILD_SESSION_MARKER] = '1'  # GL-STORE-6: the contained orchestrator is an untrusted child
            entry = self.journal.container_entry(bridge_run_id)
            if entry is None or entry['state'] != 'intent' or entry['token'] != lock_token:
                raise ContainerLaunchRefused('no_intent', 'the run has no admitted container intent; nothing was started')
            token = entry['token']
            if launch_profile == PROFILE_RUNNER_WRITE:
                self.journal.runner_custody(token)
                entry = self.journal.entry(token)
            # S19b-2c: the machine is resolved again for this launch. None usable now, or another machine than the
            # intent recorded: refused before any podman command (never the default machine, never a moved run).
            if self._resolve is not None and runtime.unavailable is None and runtime.machine != entry.get('machine'):
                raise ContainerLaunchRefused('machine_changed', "the machine set for CoCoLo changed after this run was "
                                             'prepared, so its container was not started')
            if preparation is not None:
                approved = preparation['runtime']
                if (runtime.unavailable is not None or runtime.machine != approved.machine
                        or runtime.machine_spec != approved.machine_spec
                        or approved.launch_config is not self.config):
                    from .codex_preparation import PreparationError
                    raise PreparationError('preparation_not_authorized')
                runtime = approved
            wall_ms = time.time_ns() / 1_000_000
            remaining = min((deadline_ns - time.monotonic_ns()) / 1e9,
                            (entry['deadline_at_ms'] - wall_ms) / 1000)
            if remaining < 1:
                raise ContainerLaunchRefused('deadline_passed', 'the run\'s deadline passed before its container started')
            startup_allowance = min(DEADLINE_STARTUP_ALLOWANCE_SECONDS, remaining / 2)
            engine_timeout = math.floor(remaining - startup_allowance)
            if engine_timeout < 1:
                raise ContainerLaunchRefused('deadline_passed', 'too little time remains to start within the deadline')
            spec = ContainerSpec(run_id=token, image=self.config.image, command=tuple(arguments),
                                 kind=entry['labels']['cocolo.kind'],
                                 workspace=source, seccomp_profile=self.config.seccomp_profile,
                                 workspace_writable=profile.workspace_writable,
                                 seccomp_sha256=self.config.seccomp_sha256, login=login, stdin_data=stdin_data, interactive=interactive,
                                 environment=environment, limits=self.config.limits,
                                 timeout_seconds=min(MAX_TIMEOUT_SECONDS, engine_timeout),
                                 deadline_at_ms=min(entry['deadline_at_ms'], math.floor(wall_ms + remaining * 1000)))

            if launch_profile == PROFILE_RUNNER_WRITE:
                # H-N09: the separate runner-write mount plan is validated before any write launch (the read-only plan
                # and its dispatch guards are unchanged; the runtime later reads the effective mounts back against it).
                try:
                    validate_runner_write_plan(runner_write_mount_plan(runtime, replace(spec, workspace_writable=False)),
                                               runtime, spec)
                except (ValueError, OSError, TypeError):
                    raise ContainerLaunchRefused('invalid_spec', 'The runner-write mount plan was refused; no runner '
                                                 'child was started.') from None
            create_possible = False
            def record(identity):
                if identity.name != entry['container_name'] or identity.labels != entry['labels']:
                    raise JournalError('the container is not the one the intent names')
                self.journal.check_intent(token, identity.name)
                if launch_profile == PROFILE_RUNNER_WRITE:
                    if _attempt is not None:
                        _attempt.update(runtime=runtime, token=token)
                    writer.claim(identity.name)
                    runtime._login_leases[identity.name] = writer
            def creating(identity):
                nonlocal create_possible
                create_possible = True
                if _attempt is not None:
                    _attempt['possible'] = True
                with self._stops_lock:
                    attempt = self._create_attempts[token] = StartedContainer(
                        token, identity.name, '', '', machine=runtime.machine)
                    self._generation_metadata[token] = attempt
                if preparation is not None:
                    preparation['tokens'][token] = attempt

            def created(identity, container_id):
                generation = StartedContainer(token, identity.name, container_id, '', machine=runtime.machine)
                with self._stops_lock:
                    self._generations[token] = generation
                    self._generation_metadata[token] = generation
                    stopped = self._stops.get(token)
                    if stopped is not None:
                        stopped.gone, stopped.generation = False, generation
                        stopped.started = generation
                if preparation is not None:
                    preparation['tokens'][token] = generation

            def observed(container_id, cgroup):
                from .container_runtime import _Refused
                with self._stops_lock:
                    known = self._generation_metadata[token]
                    if (container_id and known.container_id and container_id != known.container_id):
                        raise _Refused(Refusal('start_check_failed', 'the inspected container identity changed'))
                    descriptor = replace(known, container_id=container_id or known.container_id,
                                         cgroup_path=cgroup or known.cgroup_path)
                    self._generation_metadata[token] = descriptor
                    stopped = self._stops.get(token)
                    if stopped is not None:
                        stopped.started = descriptor

            def recorded(container_id, cgroup):
                observed(container_id, cgroup)
                self.journal.started(token, container_id, cgroup)
            record.creating, record.created, record.observed = creating, created, observed
            record.started = recorded
            if preparation is not None:
                def before_start(identity):
                    from . import codex_preparation
                    def remove_created():
                        result = runtime.stop(identity.name, grace_seconds=0, labels=identity.labels)
                        self._record_stop(token, 'launch_refused', result.gone, result.detail)
                        if not result.gone:
                            raise codex_preparation.PreparationError('preparation_not_authorized')
                    try:
                        try:
                            codex_preparation.require_contained_owner(preparation['runtime'], self)
                        except codex_preparation.PreparationError:
                            remove_created()
                            raise
                        codex_preparation.verify_contained_mount(preparation['prepared'], remove_created=remove_created)
                        # Recheck after verification, immediately before the engine start.
                        try:
                            codex_preparation.require_contained_owner(preparation['runtime'], self)
                        except codex_preparation.PreparationError:
                            remove_created()
                            raise
                    except Exception:
                        raise codex_preparation.PreparationError('preparation_not_authorized') from None
                record.before_start = before_start
            runtime._custody_launcher = self
            runtime.custody_guard = self._custody_release_allowed
            if provider is not None:
                if runtime.unavailable is not None:
                    refusal = runtime.unavailable
                    raise ContainerLaunchRefused(refusal.reason, refusal.message, refusal)
                from .run_network import client_spec
                with self._network_lock:
                    try:
                        manager = self.networks_for(runtime)
                    except (ValueError, OSError):
                        # H-N09 fix round 2 (B1): an unknown protected folder (protected_roots), an unsafe or unknown
                        # egress folder: a plain refusal before any network or container exists, never a crash.
                        raise ContainerLaunchRefused('invalid_spec', 'The run network could not be prepared (its egress '
                                                     'folders could not be checked); no child was started.') from None
                    # A read-only availability check precedes registering any effects.
                    # Missing engines keep their precise refusal and proven no-create.
                    from .run_network import _Refused
                    try:
                        manager._inspect_network(manager.network_name(token))
                    except _Refused as error:
                        refusal = error.refusal
                        raise ContainerLaunchRefused(refusal.reason, refusal.message, refusal) from None
                    try:
                        with network_policy(manager):
                            owner = TrustedRunOwner(self, runtime, manager, token, spec=spec)
                            self._network_runs[token] = owner
                            trust = owner.prepare(spec, provider)
                        spec = client_spec(spec, owner.network, trust=trust)
                    except Exception:
                        released = self._release_network(token, runtime)
                        if not released:
                            with self._stops_lock:
                                self._runtimes[token] = runtime
                        raise ContainerLaunchRefused('invalid_spec', 'The trusted run network could not be prepared; '
                                                     'no child was started.', may_exist=not released) from None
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
                self._generation_metadata[token] = started
                stopped = self._stops.get(token)
                if stopped is not None:
                    stopped.started = started
            try:
                if self.journal.entry(token)['state'] == 'intent':
                    self.journal.started(token, result.container_id, result.cgroup_path)
            except JournalError as error:
                gone = self.stop(started, 'record_failed')
                raise ContainerLaunchRefused('record_failed', 'the started container could not be recorded; a stop '
                                             'was requested', may_exist=not gone) from error
            return started

    def start_runner(self, bridge_run_id, session_id, *, provider, command, workspace, run_tag, deadline_ns,
                     login=None, stdin_data=None, networked=True, interactive=False):
        try:
            with self._admission_for(('runner', session_id)):
                selected = self.reserve_runner_writer(session_id, provider)
                if selected.writer.predecessor_active():
                    raise ContainerLaunchRefused('cocolo_login_busy',
                        'The predecessor still holds custody; busy, retry later; no child was started.')
                with self._stops_lock:
                    self._runner_starting.add(session_id)
                    self._runner_admissions.pop(session_id)
        except ContainerLaunchRefused as error:
            if error.reason == 'cocolo_login_busy':
                # A duplicate must retain U9's refusal even after the first start has
                # consumed its admission. Inspect only; never share or retire its record.
                try:
                    with runner_session_lock():
                        runner_session_identity(session_id)
                except (OSError, ValueError):
                    pass
                else:
                    raise ContainerLaunchRefused('invalid_spec',
                        'The runner session is already active; no child was started.') from None
            raise
        writer = selected.writer
        attempt = {'possible': False, 'runtime': None, 'token': None}
        recorded = None
        entry = None
        try:
            """S26 go-live U9 (GL-LAUNCH-1/2, GL-SCOPE-1, GL-STORE-6): start the contained orchestrator of runner session
            `session_id` in the runner-write profile, the only writable route. Refused while any activation gate is open
            (the runner stays off until go-live, GL-ACT-3). The session is recorded BEFORE its container is created, so
            from then on no provider child starts on this computer; a refused first start that left no possible container
            removes that record again. The per-turn transport and rotation around this start are U10's."""
            if ACTIVATION_BLOCKERS:
                raise ContainerLaunchRefused('invalid_spec', 'The runner-write profile stays closed until every go-live '
                                             'gate is closed; no runner child was started.')
            try:
                runner_write_config(self.config)
            except ValueError:
                raise ContainerLaunchRefused('invalid_spec', 'The runner-write profile needs the reviewed read-only '
                                             'configuration as its base; no runner child was started.') from None
            if type(interactive) is not bool or (interactive and (login is not None or stdin_data is not None)):
                raise ContainerLaunchRefused('invalid_spec', 'Interactive runner transport cannot mount authentication '
                                             'material or use file-fed stdin; no child was started.')
            command = tuple(command)
            if provider not in IN_IMAGE_CLIENTS or not command or command[0] != IN_IMAGE_CLIENTS[provider]:
                raise ContainerLaunchRefused('invalid_spec', "The contained orchestrator runs only the image's own "
                                             'provider client; no runner child was started.')
            sealed = _seal_launch(PROFILE_RUNNER_WRITE, command, provider=provider if networked else None, login=login,
                           stdin_data=stdin_data)
            recorded = None
            try:
                with runner_session_lock():
                    recorded = register_runner_session(session_id, self.runtime.project_id)
                    if not recorded:
                        raise ContainerLaunchRefused('invalid_spec', 'The runner session is already active; no child was started.')
                    identity = runner_session_identity(session_id)
                    with _SEAL_LOCK:
                        _RUNNER_AUTHORIZATIONS[sealed] = (self, bridge_run_id, session_id, identity, provider, interactive, writer)
            except BaseException as error:
                with _SEAL_LOCK:
                    _RUNNER_AUTHORIZATIONS.pop(sealed, None)
                if recorded:
                    retire_runner_session(session_id, recorded)
                if isinstance(error, (OSError, ValueError)):
                    raise ContainerLaunchRefused('invalid_spec', 'The runner session could not be recorded; no runner child '
                                                 'was started.') from None
                raise
            entry = None
            try:
                # Publish before create so uncertain custody retains its selection;
                # a concurrent stop can remove it without a late start resurrecting it.
                from .login_store import LoginStore
                entry = self.journal.container_entry(bridge_run_id)
                if entry is not None and entry['state'] == 'intent':
                    store = LoginStore(selected.state_root)
                    with self._stops_lock:
                        self._bound[entry['token']] = (store, selected, None, entry['container_name'])
                return self.start(bridge_run_id, sealed, workspace=workspace, run_tag=run_tag,
                                  deadline_ns=deadline_ns, _attempt=attempt)
            finally:
                # Other failures may follow a create: keep the session and the original error.
                with _SEAL_LOCK:
                    _RUNNER_AUTHORIZATIONS.pop(sealed, None)

        except BaseException as error:
            # Never release a writer after an uncertain create; recovery owns its durable marker.
            precreate = not attempt['possible']
            if (precreate or isinstance(error, ContainerLaunchRefused) and not error.may_exist):
                if recorded:
                    try:
                        retire_runner_session(session_id, recorded)
                    except Exception as cleanup_error:
                        error.add_note(f'Runner session cleanup failed: {cleanup_error!r}')
                token = attempt['token'] or (entry['token'] if entry is not None else None)
                with self._stops_lock:
                    bound = self._bound.get(token)
                    if bound is not None and bound[1] is selected:
                        del self._bound[token]
                runtime = attempt['runtime']
                try:
                    writer.finish(gone=True)
                    if runtime is not None:
                        for ref, lease in tuple(runtime._login_leases.items()):
                            if lease is writer:
                                runtime._forget_lease(ref, writer)
                except Exception as cleanup_error:
                    error.add_note(f'Runner writer cleanup failed: {cleanup_error!r}')
            raise
        finally:
            with self._stops_lock:
                self._runner_starting.discard(session_id)

    def _custody_release_allowed(self, ref):
        for entry in self.journal.entries():
            if entry.get('container_name') == ref or entry.get('container_id') == ref:
                return 'helpers' not in entry or self.journal.custody_closed(entry['token'])
        return False

    def release_runner_binding(self, token):
        """Drop only runner references after durable composite death proof.

        Dispatch bindings still belong to their after-observation decision.
        """
        closed = self.journal.custody_closed(token)
        with self._stops_lock:
            bound = self._bound.get(token)
            if bound is not None and bound[2] is None and closed:
                del self._bound[token]

    def complete_custody(self, started):
        """Release held runtime resources only after the durable composite death proof."""
        if not self.journal.custody_closed(started.token):
            return False
        self.release_runner_binding(started.token)
        runtime = self.runtime_of(started)
        runtime._custody_launcher = self
        runtime.custody_guard = self._custody_release_allowed
        deadline = time.monotonic() + NETWORK_RELEASE_WAIT_SECONDS
        if not self._release_network(started.token, runtime, deadline=deadline):
            return False
        try:
            with _custody_budget(runtime, deadline):
                # Reconcile while the selected writer is still held. Skipped/unknown
                # files must not free that writer or discard the retained runtime.
                if time.monotonic() >= deadline or runtime.recover_login(started.name):
                    return False
                held = started.name in runtime._login_leases
                finished = runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path or None)
                if held and finished is not True:
                    return False
        except Exception:
            return False
        with self._stops_lock:
            self._runtimes.pop(started.token, None)
            self._create_attempts.pop(started.token, None)
            self._generation_metadata.pop(started.token, None)
        return True

    def _release_network(self, token, runtime=None, *, deadline=None):
        deadline = time.monotonic() + NETWORK_RELEASE_WAIT_SECONDS if deadline is None else deadline
        if not self._network_lock.acquire(timeout=max(0, deadline - time.monotonic())):
            return False
        try:
            owner = self._network_runs.get(token)
            if owner is not None:
                owner.transport._retirement.set()
                owner.transport._active = False
            if owner is None and runtime is None:
                return True  # no owner registered: preparation never began
            manager = owner.manager if owner is not None else self.networks_for(runtime)
            with network_policy(manager, wait=max(0, deadline - time.monotonic())):
                if owner is None:
                    path = Path(manager.authority_dir) / 'owners' / (token + '.json')
                    if not path.exists():
                        entry = self.journal.entry(token)
                        return not (entry is not None and 'helpers' in entry
                                    and not self.journal.custody_closed(token))
                    owner = TrustedRunOwner(self, runtime, manager, token)
                    self._network_runs[token] = owner
                # Never trust the phase/process flags captured before acquiring
                # the cross-process policy lock used by registration/preparation.
                current = owner.read_record()
                if (current.get('project') != owner.runtime.project_id or current.get('token') != token
                        or current.get('owner_id') != owner.data.get('owner_id')):
                    return False
                owner.data = current
                entry = self.journal.entry(token)
                if entry is not None and 'helpers' in entry and not self.journal.custody_closed(token):
                    return False
                if current['phase'] == 'registered':
                    owner.deadline = deadline
                    owner.phase('released')
                    released = True
                else:
                    released = owner.release(deadline)
            if released:
                self._network_runs.pop(token, None)
            return released
        except Exception:
            # An unknown reconstruction or lock timeout refuses release;
            # existing owners and runtime/login custody remain retryable.
            return False
        finally:
            self._network_lock.release()

    def attach_arguments(self, started):
        if self._attach is not None:
            return list(self._attach(started))
        return self.runtime_of(started).attach_arguments(started.name)

    def interactive_attach_arguments(self, started):
        if self._attach is not None:
            return list(self._attach(started))
        return self.runtime_of(started).interactive_attach_arguments(started.container_id)

    def client_environment(self, started):
        """D1673: the Podman environment of this run's podman client (a copy), or None when the runtime has no
        `SubprocessPodman` (an injected engine): the attach child and the watchdog get exactly these names."""
        runner = self.runtime_of(started).runner
        return runner.client_environment() if isinstance(runner, SubprocessPodman) else None

    def attach_environment(self, started, base):
        """D1673: `base` (the attach child's environment) with every Podman name removed and exactly the client's
        snapshot added, as for every other podman command of this runtime; unchanged without a podman client."""
        client = self.client_environment(started)
        if client is None:
            return dict(base)
        return {**{name: value for name, value in base.items() if name not in PODMAN_ENVIRONMENT}, **client}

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
        environment = runner.client_environment()
        return {'argument': json.dumps(argument, sort_keys=True, separators=(',', ':')), 'environment': environment}

    # -- the one stop action (C3)
    def _stop_record(self, started, reason, on_gone):
        if reason not in CONTAINER_STOP_REASONS:
            raise ValueError('unknown stop reason')
        with self._stops_lock:
            record = self._stops.get(started.token)
            if record is None:
                record = self._stops[started.token] = _Stop(started, reason,
                    generation=self._generations.get(started.token, self._create_attempts.get(started.token)))
            descriptor = self._generation_metadata.get(started.token)
            if descriptor is not None:
                record.started = replace(descriptor,
                    container_id=descriptor.container_id or started.container_id or record.started.container_id,
                    cgroup_path=descriptor.cgroup_path or started.cgroup_path or record.started.cgroup_path,
                    timeout_backstop=descriptor.timeout_backstop or started.timeout_backstop,
                    machine=descriptor.machine if descriptor.machine is not None else started.machine)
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
        gone = False
        record = self._stop_record(started, reason, on_gone)
        with self._creation_for(started.token) as acquired:
            if not acquired:
                record.queue_retry(self._clock())
                return False
            record = self._stop_record(started, reason, on_gone)
            if not record.lock.acquire(timeout=RUN_LOCK_WAIT_SECONDS):
                record.queue_retry(self._clock())
                return False
            try:
                generation = self._generations.get(started.token, self._create_attempts.get(started.token))
                if record.generation is not generation:
                    record.gone, record.retry_at, record.attempts = False, None, 0
                    record.generation = generation
                if record.gone:
                    if now and record.retry_at is not None or record.retry_due(self._clock()):
                        self._cleanup_stopped(record)
                    gone = True
                elif not record.attempts or now or record.retry_due(self._clock()):
                    gone = self._attempt(record)
            finally:
                record.lock.release()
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
            due = [record for record in self._stops.values() if record.retry_due(self._clock())]
        made = 0
        for record in due:
            with self._creation_for(record.started.token) as acquired:
                if not acquired:
                    continue
                if not record.lock.acquire(timeout=RUN_LOCK_WAIT_SECONDS):
                    continue
                try:
                    if not record.retry_due(self._clock()):
                        continue
                    made += 1
                    if record.gone:
                        self._cleanup_stopped(record)
                        gone = True
                    else:
                        gone = self._attempt(record)
                finally:
                    record.lock.release()
            if gone:
                self._proven_gone(record)
        return made

    def _attempt(self, record):
        """One stop (under the record's lock): `stopping`, the primitive's stop, then its answer."""
        token = record.started.token
        owner = self._network_runs.get(token)
        if owner is not None:
            owner.transport._retirement.set()
            owner.transport._active = False
        entry = self.journal.entry(token)
        if entry is not None and 'helpers' in entry:
            self.runtime_of(record.started).custody_guard = self._custody_release_allowed
        if entry is not None and entry.get('container_gone'):
            if self.journal.custody_closed(token):
                record.gone = True
                self._cleanup_stopped(record)
                return True
            return False
        record.attempts += 1
        # Book a retry before a journal call can block; the record lock prevents
        # another stop from racing it while custody stays held.
        record.retry_at = self._clock() + stop_retry_delay(record.attempts)
        try:
            self.journal.stopping(token, record.reason)
        except (JournalError, OSError):
            return False  # no durable stop intent: keep all custody and retry
        try:
            # C4: only a container that carries this run's own labels is stopped under its name.
            result = self.runtime_of(record.started).stop(
                record.started.name, grace_seconds=self.config.grace_seconds,
                cgroup_path=record.started.cgroup_path or None,
                labels=(entry['labels'] if entry is not None else
                        {PROJECT_LABEL: self.runtime.project_id, RUN_LABEL: record.started.token}))
            gone, detail = result.gone, result.detail
            if gone and record.generation is not None:
                self._child_deaths[token] = record.generation
        except Exception as error:  # A primitive fault is never "gone".
            gone, detail = False, f'the stop failed: {type(error).__name__}; hold its slot and tell the owner'
        if gone:
            owner = self._network_runs.get(token)
            if owner is not None:
                owner.transport._retirement.set()
                owner.transport._active = False
        try:
            self.journal.stopped(token, gone, detail)
            entry = self.journal.entry(token)
            if 'helpers' in entry:
                gone = self.journal.custody_closed(token)
        except JournalError:
            entry = self.journal.entry(token)
            if entry is None or 'helpers' in entry:
                gone = False
            pass  # The OS's answer stands; the entry keeps its last recorded state.
        if gone:
            self.release_runner_binding(token)
            # Review r1: the death proof is booked before the (bounded) network release, never after it.
            record.gone, record.retry_at = True, None
            self._cleanup_stopped(record)
        else:
            record.retry_at = self._clock() + stop_retry_delay(record.attempts)
        return gone

    def _cleanup_stopped(self, record):
        """OS death remains true; unsuccessful custody cleanup has its own retry."""
        owner = self._network_runs.get(record.started.token)
        if owner is not None:
            owner.transport._retirement.set()
            owner.transport._active = False
        try:
            complete = self.complete_custody(record.started)
        except Exception:
            complete = False
        record.retry_at = None if complete else self._clock() + stop_retry_delay(max(1, record.attempts))

    def _proven_gone(self, record):
        if getattr(self._lock_context, 'depth', 0):
            pending = getattr(self._lock_context, 'notifications', [])
            pending.append(record)
            self._lock_context.notifications = pending
            return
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
            runner_admissions = list(self._runner_admissions)
        errors = []
        if executor is not None:
            try:
                executor.shutdown(wait=False)
            except Exception as error:
                errors.append(error)
        for release, pending in ((self.release_admission, admissions), (self.release_runner_writer, runner_admissions)):
            for key in pending:
                try:
                    release(key)
                except Exception as error:
                    error.add_note(f'Pending admission: {key}')
                    errors.append(error)
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise ExceptionGroup('Container launcher cleanup failed', errors)

    def _record_stop(self, token, reason, gone, detail):
        """A stop the primitive already made (a refused launch's cleanup): its reason and answer."""
        owner = self._network_runs.get(token)
        if owner is not None:
            owner.transport._retirement.set()
            owner.transport._active = False
        generation = self._generations.get(token, self._create_attempts.get(token))
        if generation is not None:
            if gone:
                self._child_deaths[token] = generation
            record = self._stop_record(generation, reason, None)
            reason = record.reason
            record.queue_retry(self._clock())
            if not record.lock.acquire(timeout=RUN_LOCK_WAIT_SECONDS):
                return False
            try:
                record.retry_at = self._clock()
            finally:
                record.lock.release()
        try:
            self.journal.stopping(token, reason)
            self.journal.stopped(token, gone, detail)
            self.release_runner_binding(token)
        except JournalError:
            return False
        return True
