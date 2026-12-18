"""One child run in a hardened podman container: launch, check, stop, and "gone" asked of the OS.

Owner decisions 2026-11-21 (PLAN-0.4.0.md, "Containment decided" and "Health monitor"): every
child runs in a podman container with a hardened profile checked at each start; "gone" is asked
of the OS; a deterministic health monitor whose first check is "every COCOLO container belongs to
a live run". Evidence: RESEARCH-0.4.0-podman-spike.md (the tested profile, PC-1..7) and
RESEARCH-0.4.0-supervision.md (SIGTERM, grace, kill the group; ask the OS; "stop failed" holds
the slot).

Requirements:
- CS-1 Launch: a run's container is identified (its name, derived from the run id, and the labels
  `cocolo.run=<run id>` and `cocolo.project=<project id>`) and that identity is handed to the
  caller's `record` before the container is created, so the caller records it first. The container
  uses the spike's hardened profile: read-only root, capped tmpfs for /tmp and the home folder,
  cap-drop ALL, no-new-privileges, a seccomp profile denying nested user namespaces, keep-id user
  1000:1000, pids/memory/cpu limits, only the given workspace mounted (read-only unless asked), and
  network none unless a per-run internal network is given (one that is not internal is refused).
  The image is never pulled.
- CS-2 Check at start: after start, the effective limits are read back from the container's cgroup
  on the podman host (pids.max, memory.max, memory.swap.max, cpu.max: the tightest value from the
  container's cgroup down to the one its first process sits in, so neither podman's report nor the
  image is trusted for them), with the capability sets, no-new-privileges and seccomp mode of its
  first process (/proc/<pid>/status there), and
  `unshare -Ur` must fail inside with "Operation not permitted". The configured read-only root,
  mounts and network are compared too. Any mismatch, or a check that cannot run, stops and removes
  the container and refuses plainly (fail closed). The command itself waits behind a gate (the
  entrypoint waits for GATE_FILE, then execs the command) that is opened only after every check
  passed, so a refused container never ran the command.
- CS-3 Stop: SIGTERM to the container's first process, a grace (default 10 s), then SIGKILL to
  every process in it (`podman stop --time`), then removal (`podman rm --force`, repeated while
  waiting for "gone").
- CS-4 Gone: the container no longer exists, or it has exited; and its cgroup, when known (recorded
  at launch or read while it ran), is gone or reports `populated 0`. A cgroup still populated, a
  container still running, or anything unreadable after the kill and a timeout is "stop_failed"
  (the caller must hold the slot and tell the owner), never "gone".
- CS-5 Health monitor check 1 (`sweep_orphans`): list containers carrying this project's label;
  any whose run id is not in the caller's set of live runs is stopped and removed through CS-3/CS-4
  and reported. A row without this project's label (another project, or no COCOLO label at all) is
  never touched; a row with the label but a name that is not that run's identity is reported
  "skipped" and left alone.
- CS-6 Unavailable podman: every operation answers a plain Refusal (reason and one-line message),
  never an exception trace, when podman is missing, hangs, or its machine or service is stopped.
- C2 (PLAN-0.4.0-supervisor-slices.md): every run's container also carries `cocolo.kind=run`; a spec
  may set the run's absolute deadline on the container itself (`timeout_seconds`: podman's
  `--timeout`, enforced by conmon, so it fires with the service gone), and the start check compares
  the timeout podman reports with it (fail closed). `attach_arguments` names the local command that
  streams the container's output and exits with its exit code.

- C4 (PLAN-0.4.0-supervisor-slices.md): a per-run network must carry the run's own `cocolo.run` and
  `cocolo.project` labels, or the launch is refused before anything exists (`network_not_this_run`).
  `stop` may be given the labels the container must carry: a container under that name whose labels
  differ is not the run's and is left alone (`stop_failed`, never "gone"). The project's listing
  (`list_project`) and the orphan stop (`stop_orphans`) are separate steps, so a caller can read its
  live set after the listing (an identity recorded before its container was created is then never
  swept).

- HM-1 (PLAN-0.4.0-supervisor-slices.md): `list_runs` lists every run container on this podman
  (`cocolo.kind=run`), whatever its project, for the collector's health check (`health_containers`),
  which then stops each project's orphans through `stop_orphans` with that project's own live set.

- S26 go-live U4, GL-CUS-3 (docs/requirements/s26/GO-LIVE-REQUIREMENTS.md; table in D-U0.md "orphans"): a runner
  session's container is kind `runner` (RUNNER_KIND), with the same project and run labels and the same name rule
  as a run's. `orphan_outcome` is the ONE orphan state table for both kinds, three outcomes: a live intent (its run
  in the live set) is left running; an incomplete listing, an unreadable live set or an ambiguous identity (no
  known kind, not named as its run's container, not one name, a malformed id or run label) is held and reported;
  a complete listing and a positively matched container with no live intent gets the common labelled stop
  (`stop`, which keeps custody until the OS proves it gone), whatever its engine state (created, exited, paused,
  stopping, unknown: never "gone" while it is listed). The runner label never creates a cleanup exemption:
  `stop_orphans` (C4 and HM-1) decides every row through the table. HM-1 lists both kinds (`list_containers`).
  GL-CUS-8 (BLK-12): `finish_login_lease` finishes a login lease this runtime holds for a container another
  runtime (HM-1's) stopped, only once the OS proves it gone.
- U4 fix round 1 M1 (D-U0 orphans, verifier correction (a)): what proves an intent live. HM-1 grades each journal
  entry (`launch_journal.container_intents`): INTENT_LIVE only when the recording runner's identity (pid, start time,
  boot identity) is verified alive, its admitted deadline has not passed and no stop is pending; INTENT_ENDED when
  one of those is positively false (a dead, reused-pid or other-boot runner, a passed deadline, a pending stop): a
  positively matched orphan, the common labelled stop; INTENT_UNCERTAIN when the evidence cannot be read or checked:
  hold and alert (`stop_orphans` reports it `held`), never "leave running", never a stop. C4 passes its journal's
  plain token set (every entry live): its own recovery adopts, stops and settles each entry of a stopped instance.

- Decision 49 (ANALYSIS-0.4.0-container-stop.md, CS-1..CS-6 of that analysis): `stop` is the ONE stop tool, used
  by the supervisor (C3's stop action, C4's recovery, HM-1's health check) and by the detached watchdog. Nothing
  it starts survives it: every podman command runs in a process group of its own, under a small guard that kills
  the group when the stop tool's process dies (a pipe that closes with it: SIGKILL included) and the stop tool
  kills the group when the command ends, even a command that exited and left a child, and reaps it (CS-1, CS-2).
  One absolute deadline (`deadline`, on the runtime's clock; one is made when none is given) bounds every command,
  wait and reap of the stop: a command is given only the time left less the reap's, and a stop that runs out of
  time answers "deadline" (CS-3). The grace is the smaller of the configured one and the time left at the moment
  of the stop, less STOP_GRACE_MARGIN_SECONDS (CS-4). A group that cannot be killed or reaped, or a removal that
  fails, is reported in the answer and ends the stop, never swallowed (CS-5). Gone is only the OS's word: an
  unreadable state is never gone (CS-6). The run's own time limit (`podman create --timeout`) is a backstop that
  fires with the service gone; it is set only when `podman version` shows a client and server of at least
  MIN_TIMEOUT_PODMAN_VERSION. Admitted tasks always require verified engine enforcement (GL-CUS-2);
  only low-level, unadmitted probes may skip it and record why in their "timeout backstop" checks.

- C-VM / HM-5 / M3-32 (S19, docs/requirements/s19.md): on a Mac CoCoLo has a podman machine of its own (`cocolo`, or
  `cocolo-` and a suffix; the owner's default machine is never used or touched). `machine_init_args` only BUILDS the init
  command (the setup step asks the owner first; nothing here creates, stops, resets or removes a machine): exactly one
  volume, the workspace root, and the chosen memory, CPUs and disk, none below the minimum. `inspect_machine` reads
  the machine (`podman machine inspect`; its shares from `/proc/mounts` inside it) and `machine_refusal` turns what it
  found into a plain refusal: not CoCoLo's, stopped, below the minimum, memory not as set, shares not exactly the root.
  A runtime given a `machine_spec` makes that check before it creates anything. `machine_start` and `machine_disk_usage`
  are the only other machine commands (start; a read-only `df`).
  Round 2: the workspace root is resolved (symlinks, `~`, letter case on macOS) and must be strictly inside the set
  workspace base, never the home, above it or `/` (`machine_workspace_root`); the shares are compared by host source
  (podman's virtiofs tag of the host folder) and guest target over every mount line, of any type, so a foreign source
  at the root, any other share and any nested mount refuse; and a runtime with a `machine_spec` is bound to that
  machine (`bind_to_machine`: container commands carry `--connection <name>`, machine commands must name it, the
  shares are read by `podman machine ssh <name>`), never the default machine.
  Round 3: `machine=` alone binds the same way (the watchdog's and the HM-1 sweep's runtime), and folders are
  compared by their identity on disk, never by folding letter case.
  H-N09 (GL-CON-10, GL-CON-1, GL-STORE-1 b/c): `guest_layout_refusal` is the production VM guest adapter used before
  every create on a machine and by HM-5: the guest's own mount table must show exactly the one shared root and the
  root must not be, hold or lie inside a protected folder (`protected_roots`: the state root and the host's private
  scratch), by canonical path or identity; an incomplete inspection refuses. `share_layout` names the proposed
  folders of that root (docs/requirements/n09/LAYOUT.md) and `engine_mount_refusal` checks a mount table against it.

The caller's duties (not done here): include every run whose identity it recorded in the live set
it gives the sweep (a launch between its snapshot and the listing would otherwise be swept), keep
the slot of any run whose stop is not "gone", and keep the seccomp profile file owner-only.

Standard library only.
"""

from __future__ import annotations

import contextlib
import copy
from datetime import datetime
from dataclasses import dataclass, field, replace
import hashlib
import json
import os
import pwd
from pathlib import Path
import stat
import re
import select
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from typing import Callable, Iterable, Mapping, Protocol, Sequence

RUN_LABEL = "cocolo.run"
PROJECT_LABEL = "cocolo.project"
KIND_LABEL = "cocolo.kind"
RUN_KIND = "run"
# GL-CUS-3 (S26 go-live U4): a runner session's container; every kind the orphan table, HM-1 and the sweeps cover.
RUNNER_KIND = "runner"
CONTAINER_KINDS = (RUN_KIND, RUNNER_KIND)
# GL-CUS-3: the orphan table's three outcomes (`orphan_outcome`).
ORPHAN_LEAVE_RUNNING = "leave_running"
ORPHAN_HOLD = "hold"
ORPHAN_STOP = "stop"
# U4 fix round 1 M1: a journal entry's intent, graded (`launch_journal.intent_verdict`).
INTENT_LIVE = "live"
INTENT_ENDED = "ended"
INTENT_UNCERTAIN = "uncertain"
# Longest deadline a container is given (podman's --timeout, in seconds): a week.
MAX_TIMEOUT_SECONDS = 7 * 24 * 3600
# Reserve launch latency inside the immutable admission deadline, never beyond it.
DEADLINE_STARTUP_ALLOWANCE_SECONDS = 10
ENGINE_CLOCK_SKEW_ALLOWANCE_SECONDS = 2

DEFAULT_NAME_PREFIX = "cocolo-run-"
WORKSPACE_TARGET = "/workspace"
CONTAINER_HOME = "/var/cocolo-home"
CONTAINER_USER = (1000, 1000)
GATE_FILE = "/tmp/.cocolo-start"
# GL-CON-3c: where a workspace's outside git folders appear in the child (read-only), and the size of the empty
# read-only tmpfs that hides other worktrees' folders.
GIT_COMMON_TARGET = "/var/cocolo-git/common"
GIT_DIR_TARGET = "/var/cocolo-git/dir"
MASK_TMPFS_BYTES = 4096
# GL-CON-3a: values the engine itself adds; the reviewed recipe lists which of these names a start may show.
_HOSTNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,62}")
ENGINE_ENVIRONMENT_RULES = {
    'container': lambda value, info: value == 'podman',
    'HOSTNAME': lambda value, info: (bool(_HOSTNAME.fullmatch(value))
                                     and value == (info.get('Config') or {}).get('Hostname')),
    'HOME': lambda value, info: value == '/',  # podman's HOME for a user with no passwd entry (the egress proxy)
}
DEFAULT_GRACE_SECONDS = 10
DEFAULT_GONE_TIMEOUT_SECONDS = 10.0
DEFAULT_COMMAND_TIMEOUT_SECONDS = 30.0
# Decision 49: what a stop keeps back from the time it has left for the kill, the removal and asking the OS "gone"
# (the grace is cut to what remains after it), and the longest the end of a command's process group may take.
STOP_GRACE_MARGIN_SECONDS = 4.0
REAP_SECONDS = 1.0
# The oldest podman (client and server) whose `create --timeout` the backstop relies on. Not verified against a
# release list: a podman older than this runs without the backstop, and says so (see the module notes).
MIN_TIMEOUT_PODMAN_VERSION = (4, 0)
# The command guard is started like the watchdog itself (host_paths.PYTHON_ISOLATION_FLAGS, repeated here: the
# watchdog loads this file from its own folder).
GUARD_FLAGS = ("-I", "-B", "-S", "-X", "pycache_prefix=/dev/null")
CPU_PERIOD_US = 100_000
CLONE_NEWUSER = 0x10000000
# Review source: S20 Choice 6 interim profile (S20-3b: default deny plus signalfd and signalfd4, which podman --init
# (catatonit) needs), then the S26 U20 security review (D1294) and its re-check (D1306): socket and socketpair allowed
# only for AF_UNIX, AF_INET, AF_INET6 and route-only netlink (socketpair AF_UNIX only), and the machine-wide sync removed.
# Record: docs/requirements/s26/REVIEW-choice6-seccomp.md.
BUNDLED_SECCOMP_SHA256 = "4aa882768c60cb000c59389a0e229944f65345602dbf5ca48c35951cbd118893"
BUNDLED_SECCOMP_PATH = str(Path(__file__).with_name("child-seccomp.json"))
DEFAULT_SECCOMP_PATH = "/usr/share/containers/seccomp.json"
# Fixed paths, never a search path (the same rule as process_tree's ps).
PODMAN_PATHS = ("/opt/podman/bin/podman", "/opt/homebrew/bin/podman", "/usr/local/bin/podman", "/usr/bin/podman")
# C3: what the podman client reads from its environment to find its machine or service (a process
# started with a bare environment, such as the detached watchdog, is given these and nothing else).
PODMAN_ENVIRONMENT = ("HOME", "USER", "LOGNAME", "TMPDIR", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                      "CONTAINER_HOST", "CONTAINER_CONNECTION", "CONTAINER_SSHKEY", "CONTAINERS_CONF",
                      "CONTAINERS_REGISTRIES_CONF", "CONTAINERS_STORAGE_CONF")
_ZERO_CAPS = "0000000000000000"

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,127}")
_PREFIX = re.compile(r"[a-z][a-z0-9-]{0,30}-")
_IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,511}")
_NETWORK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
_HOST_PATH = re.compile(r"/[A-Za-z0-9@._:/-]{1,1023}")
_CONTAINER_ID = re.compile(r"[0-9a-f]{12,64}")
_GATE_SCRIPT = (f'while [ ! -e {GATE_FILE} ]; do sleep 0.1; done; rm -f {GATE_FILE}; exec "$@"')
_STDIN_FILE = '/tmp/cocolo-task-stdin'
_STDIN_GATE_SCRIPT = _GATE_SCRIPT + f' < {_STDIN_FILE}'
_WRITE_STDIN = (
    "import os,sys\n"
    "raw=sys.stdin.buffer.read(1048577)\n"
    "if len(raw)>1048576: sys.exit(1)\n"
    f"fd=os.open({_STDIN_FILE!r},os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)\n"
    "with os.fdopen(fd,'wb') as stream: stream.write(raw)\n"
)
# $1 the podman client, $2 the container, then podman's global options.
_ATTACH_SCRIPT = ('p=$1; n=$2; shift 2; "$p" "$@" logs --follow "$n" || exit 125; '
                  'c=$("$p" "$@" wait "$n") || exit 125; '
                  'case $c in ""|*[!0-9]*) exit 125;; esac; [ "$c" -le 255 ] || exit 125; exit "$c"')
TMPFS_PROBE = r"""import json, os, re
mounts = {}
with open('/proc/self/mountinfo') as stream:
 for line in stream:
  left, right = line.split(' - ', 1)
  point = re.sub(r'\\(040|011|012|134)', lambda match: chr(int(match[1], 8)), left.split()[4])
  mounts[point] = right.split()[0]
answer = {}
readonly_paths = ()
for path in ('/tmp', '/var/cocolo-home'):
 stat = os.statvfs(path)
 answer[path] = [mounts.get(path), stat.f_frsize * stat.f_blocks]
 if path in readonly_paths:
  answer[path].append(bool(stat.f_flag & os.ST_RDONLY))
print(json.dumps(answer))
"""
_UNREACHABLE_MARKS = ("cannot connect to podman", "unable to connect to podman")
_NO_SUCH_CONTAINER = ("no such container", "no container with name or id")
_RUNNING_STATES = ("running", "paused", "stopping", "removing", "restarting", "unknown")


# ------------------------------------------------------------------------------------------------
# Values
# ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ContainerLimits:
    pids: int = 128
    memory_bytes: int = 512 * 1024 * 1024
    cpu_millicores: int = 1000
    tmpfs_bytes: int = 64 * 1024 * 1024

    def problems(self) -> list[str]:
        return [f"{name} must be a positive whole number" for name, value in (
            ("pids", self.pids), ("memory_bytes", self.memory_bytes), ("cpu_millicores", self.cpu_millicores),
            ("tmpfs_bytes", self.tmpfs_bytes)) if type(value) is not int or value <= 0]

    @property
    def cpu_quota_us(self) -> int:
        return self.cpu_millicores * CPU_PERIOD_US // 1000


def reviewed_recipe():
    """Installed review authority, loaded only at a start; never caller configuration."""
    return json.loads(Path(__file__).with_name('child-image-recipe.json').read_bytes())


def reviewed_image_problems(image):
    try:
        recipe = reviewed_recipe()
        reviewed = recipe['output_image']
        if reviewed is None:
            return ['image not reviewed yet']
        if not isinstance(reviewed, str) or not re.fullmatch(r'[^@]+@sha256:[0-9a-f]{64}', reviewed):
            return ['the reviewed image digest is invalid']
        if image != reviewed:
            return ['the image differs from the reviewed recipe output digest']
        environment = recipe['environment']
        if not isinstance(environment, dict) or any(
                not isinstance(k, str) or not _ENV_NAME.fullmatch(k)
                or not isinstance(v, str) or '\0' in v for k, v in environment.items()):
            return ['the reviewed image environment is invalid']
        if any(name.upper().startswith(('COCOLO_', 'MCP_', 'DOCKER_', 'CONTAINER_'))
               or name.upper() == 'SSH_AUTH_SOCK' for name in environment):
            return ['the reviewed image environment contains an owner channel']
        if _engine_names(recipe) is None:
            return ['the reviewed image environment is invalid']
    except (OSError, ValueError, TypeError, KeyError):
        return ['the reviewed image recipe is unavailable']
    return []


def _engine_names(recipe):
    """GL-CON-3a: the engine-added variable names the reviewed recipe allows; None when the list is invalid.
    A recipe without the list allows none (the exact comparison)."""
    names = recipe.get('engine_environment', [])
    if (not isinstance(names, list) or len(set(map(str, names))) != len(names)
            or any(not isinstance(name, str) or name not in ENGINE_ENVIRONMENT_RULES for name in names)):
        return None
    return frozenset(names)


def profile_bytes(profile, digest=BUNDLED_SECCOMP_SHA256):
    if digest != BUNDLED_SECCOMP_SHA256:
        raise ValueError('seccomp_sha256 must equal the bundled profile digest')
    if os.path.realpath(profile) != profile:
        raise ValueError('the seccomp profile must not be a symlink')
    fd = os.open(profile, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('the seccomp profile must be a regular file')
        content = stream.read(1024 * 1024 + 1)
    if hashlib.sha256(content).hexdigest() != BUNDLED_SECCOMP_SHA256:
        raise ValueError('the seccomp profile digest differs from the bundled sha256')
    return content


@contextlib.contextmanager
def private_seccomp(profile, state_root):
    """Copy the bytes just hashed; the engine never reads the mutable source path."""
    from .login_store import _private_directory, _plain_path
    content = profile_bytes(profile)
    root = _plain_path(state_root)
    _private_directory(root, create=True)
    directory = root / 'container-profiles'
    _private_directory(directory, create=True)
    with tempfile.TemporaryDirectory(prefix='start-', dir=directory) as temporary:
        target = Path(temporary) / 'seccomp.json'
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        # Verify after copy, and retain the private directory until checks finish.
        profile_bytes(str(target))
        yield str(target)


def reviewed_start_arguments(image, profile, digest=BUNDLED_SECCOMP_SHA256):
    """One policy builder for every product container create, child and proxy."""
    problems = reviewed_image_problems(image)
    if problems:
        raise ValueError('; '.join(problems))
    profile_bytes(profile, digest)
    return ['--pull=never', '--read-only', '--init', '--http-proxy=false',
            '--cap-drop=ALL', '--security-opt=no-new-privileges',
            f'--security-opt=seccomp={profile}']


def effective_start_problems(info, environment):
    """Do not echo observed values: an injected proxy URL may contain a secret."""
    problems = []
    host = info.get('HostConfig')
    if not isinstance(host, dict) or host.get('Init') is not True:
        problems.append('the effective container init is missing or disabled')
    config = info.get('Config')
    entries = config.get('Env') if isinstance(config, dict) else None
    if not isinstance(entries, list):
        return problems + ['the effective container environment is unreadable']
    observed = {}
    for entry in entries:
        if not isinstance(entry, str) or '=' not in entry or '\0' in entry:
            return problems + ['the effective container environment is malformed']
        key, value = entry.split('=', 1)
        if key in observed or not _ENV_NAME.fullmatch(key):
            return problems + ['the effective container environment has duplicate or malformed names']
        observed[key] = value
    try:
        recipe = reviewed_recipe()
        expected = {**recipe['environment'], **environment}
        engine = _engine_names(recipe)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return problems + ['the reviewed image environment is unavailable']
    if engine is None:
        return problems + ['the reviewed image environment is invalid']
    if any(observed.get(key) != value for key, value in expected.items()):
        problems.append('the effective container environment differs from the reviewed environment')
    # GL-CON-3a: a variable the engine added is read back: its name is reviewed and its value passes the rule.
    for key in sorted(observed.keys() - expected.keys()):
        if key not in engine or not ENGINE_ENVIRONMENT_RULES[key](observed[key], info):
            problems.append('the effective container environment has a variable that is neither intended nor an '
                            f'allowlisted engine variable: {key}')
    return problems


@dataclass(frozen=True)
class ContainerSpec:
    run_id: str
    image: str
    command: tuple[str, ...]
    workspace: str
    seccomp_profile: str
    workspace_writable: bool = False
    network: str | None = None
    environment: Mapping[str, str] = field(default_factory=dict)
    limits: ContainerLimits = field(default_factory=ContainerLimits)
    # C2: the run's deadline, set on the container (podman --timeout); None sets none.
    timeout_seconds: int | None = None
    # Launcher admissions always supply the persisted wall-clock bound. Low-level probes without an
    # admission retain their explicit timeout contract; they cannot authorize a runner task.
    deadline_at_ms: int | None = None
    seccomp_sha256: str = BUNDLED_SECCOMP_SHA256
    login: object | None = None
    stdin_data: bytes | None = field(default=None, repr=False)
    kind: str = RUN_KIND
    interactive: bool = False  # U10: credential-free, long-lived stdin attachment


@dataclass(frozen=True)
class ContainerIdentity:
    name: str
    run_id: str
    project_id: str
    kind: str = RUN_KIND  # GL-CUS-3: RUN_KIND or RUNNER_KIND; the name rule is the same for both

    @property
    def labels(self) -> dict[str, str]:
        return {RUN_LABEL: self.run_id, PROJECT_LABEL: self.project_id, KIND_LABEL: self.kind}


@dataclass(frozen=True)
class StopResult:
    """outcome: "gone"; "stop_failed" (not proven gone: hold the slot); "refused" (podman unusable, or a podman
    command's process group could not be ended); "deadline" (the stop's time ran out before the container was
    proven gone: hold the slot)."""

    outcome: str
    detail: str
    exit_code: int | None = None
    refusal: "Refusal | None" = None

    @property
    def gone(self) -> bool:
        return self.outcome == "gone"


@dataclass(frozen=True)
class Refusal:
    reason: str
    message: str
    cleanup: StopResult | None = None

    @property
    def ok(self) -> bool:
        return False


@dataclass(frozen=True)
class Launched:
    identity: ContainerIdentity
    container_id: str
    cgroup_path: str
    checks: tuple[tuple[str, str], ...]

    @property
    def ok(self) -> bool:
        return True


@dataclass(frozen=True)
class GoneState:
    """state: "gone", "present" or "unknown" (never treat unknown as gone)."""

    state: str
    detail: str
    refusal: Refusal | None = None

    @property
    def gone(self) -> bool:
        return self.state == "gone"


@dataclass(frozen=True)
class SweepEntry:
    run_id: str
    name: str
    container_id: str
    outcome: str  # "removed", "stop_failed", "refused", "skipped" or "held" (an intent graded uncertain)
    detail: str


@dataclass(frozen=True)
class SweepReport:
    entries: tuple[SweepEntry, ...] = ()
    kept: int = 0
    refusal: Refusal | None = None


@dataclass(frozen=True)
class OrphanDecision:
    """GL-CUS-3: the orphan table's answer for one listed container of the project."""

    outcome: str  # ORPHAN_LEAVE_RUNNING, ORPHAN_HOLD or ORPHAN_STOP
    run_id: str
    name: str
    container_id: str
    kind: str
    detail: str
    uncertain_intent: bool = False  # ORPHAN_HOLD because the run's intent is graded INTENT_UNCERTAIN


def orphan_outcome(row: object, live: Iterable[str] | Mapping[str, tuple[str, str]] | None, *, project_id: str,
                   expected_name: Callable[[str], str | None], inventory_complete: bool = True
                   ) -> OrphanDecision | None:
    """GL-CUS-3: the ONE orphan state table, for run and runner containers alike (D-U0 "orphans").

    `row` is one `podman ps` row; `live` the project's live set, None when it could not be read completely: either
    graded (HM-1: {run id: (verdict, reason)} for every journal entry, `launch_journal.container_intents`) or a plain
    set of run ids, each a live intent (C4's, whose own recovery owns every entry of a stopped instance); `expected_name(run_id)` the container name of that run (None: not a run id);
    `inventory_complete` False when the listing was refused or partial. None: not this project's container (another
    project's, or none): outside the table, never touched. Otherwise, in this order:
    - an incomplete listing or an unreadable live set: ORPHAN_HOLD (nothing is decided from a part of the facts);
    - an ambiguous identity (not exactly one name, not named as its run's container, a malformed id or run label,
      a kind that is not one of CONTAINER_KINDS or none): ORPHAN_HOLD, reported, left alone;
    - a live intent (INTENT_LIVE, or its run in a plain set): ORPHAN_LEAVE_RUNNING;
    - an intent whose evidence cannot be read or checked (INTENT_UNCERTAIN, or any other answer): ORPHAN_HOLD,
      `uncertain_intent`, reported, left alone (never "leave running", never a stop);
    - otherwise a positively matched container with no live intent (no entry, or INTENT_ENDED: a dead, reused-pid
      or other-boot runner, a passed deadline, a pending stop): ORPHAN_STOP, the common labelled stop, whatever
      its engine state (a created, exited, paused or unknown container is still an owned object, never "gone").
    The kind never changes the outcome: the runner label creates no cleanup exemption."""
    labels = row.get("Labels") if isinstance(row, Mapping) else None
    if not isinstance(labels, Mapping) or labels.get(PROJECT_LABEL) != project_id:
        return None
    run_id, kind = labels.get(RUN_LABEL), labels.get(KIND_LABEL)
    names = row.get("Names") or []
    name = names[0] if isinstance(names, list) and len(names) == 1 and type(names[0]) is str else ""
    container_id = row.get("Id") if type(row.get("Id")) is str else ""

    def decision(outcome: str, detail: str, uncertain_intent: bool = False) -> OrphanDecision:
        return OrphanDecision(outcome, str(run_id), name, container_id, str(kind), detail, uncertain_intent)

    if not inventory_complete:
        return decision(ORPHAN_HOLD, "the container listing was incomplete, so nothing was decided; held")
    if live is None:
        return decision(ORPHAN_HOLD, "the project's live set could not be read, so nothing was decided; held")
    expected = expected_name(run_id) if type(run_id) is str else None
    if expected is None or name != expected or not _CONTAINER_ID.fullmatch(container_id):
        return decision(ORPHAN_HOLD, "carries this project's label but is not a COCOLO run's container; left alone")
    if kind not in CONTAINER_KINDS:
        return decision(ORPHAN_HOLD, "carries this project's labels but no known CoCoLo container kind; left alone")
    if not isinstance(live, Mapping):
        if run_id in live:
            return decision(ORPHAN_LEAVE_RUNNING, f"run {run_id} has a live intent; left running")
        return decision(ORPHAN_STOP, f"no live run {run_id}")
    if run_id not in live:
        return decision(ORPHAN_STOP, f"no live run {run_id}")
    graded = live[run_id]
    verdict, reason = graded if isinstance(graded, tuple) and len(graded) == 2 else (None, "no verdict")
    if verdict == INTENT_LIVE:
        return decision(ORPHAN_LEAVE_RUNNING, f"run {run_id} has a live intent; left running")
    if verdict == INTENT_ENDED:
        return decision(ORPHAN_STOP, f"run {run_id} has no live intent ({reason})")
    return decision(ORPHAN_HOLD, f"its run was not proven live or ended ({reason}): neither stopped nor counted live",
                    True)


@dataclass(frozen=True)
class PodmanResult:
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class PodmanCapture:
    """S24-4c: a command's raw output bytes, each stream read up to a limit plus one byte (never more);
    `truncated` when either stream was longer than the limit."""
    returncode: int
    stdout: bytes
    stderr: bytes
    truncated: bool


CAPTURE_CHUNK_BYTES = 65_536


def _read_bounded(stream, limit: int) -> bytes:
    """At most `limit` + 1 bytes, read in chunks, so a longer stream is never held in memory."""
    data = bytearray()
    while len(data) <= limit:
        chunk = stream.read(min(CAPTURE_CHUNK_BYTES, limit + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


class PodmanRunner(Protocol):
    def __call__(self, args: Sequence[str], timeout: float) -> PodmanResult: ...


class HostFiles(Protocol):
    def time_ms(self) -> float: ...

    def read(self, paths: Sequence[str]) -> dict[str, str | None]: ...


class DeadlineUnverifiable(str):
    """A delivery refusal that is uncertainty, not positive evidence authorizing an HM-1 stop."""


class HostUnreadable(Exception):
    """The podman host's files could not be read (not the same as a file being absent)."""


class _Refused(Exception):
    def __init__(self, refusal: Refusal):
        super().__init__(refusal.message)
        self.refusal = refusal


class ProcessCleanupError(Exception):
    """A podman command's process group could not be killed or reaped: something it started may still run."""


class _DeadlineHit(Exception):
    """The stop's one deadline ran out (the answer is "deadline")."""


class _Budget:
    """One absolute deadline on the runtime's clock, charged by every command of one stop."""

    def __init__(self, deadline: float, monotonic: Callable[[], float]):
        self.deadline, self._monotonic = deadline, monotonic

    def left(self) -> float:
        return self.deadline - self._monotonic()


# ------------------------------------------------------------------------------------------------
# Running podman and reading the podman host's files
# ------------------------------------------------------------------------------------------------

# Runs one podman command (argv follows the lifeline's and the status pipe's descriptor numbers) as the leader of
# a process group of its own, and keeps it there: when the stop tool's process dies, the pipe it holds the write
# end of closes, the guard reads the end of file and kills the whole group (itself, podman and everything podman
# started), so a SIGKILLed watchdog or service leaves nothing running (decision 49, CS-1). The guard does not
# leave when podman does: it reports podman's exit status on the status pipe and keeps watching the lifeline, so
# what podman left behind is covered until the stop tool ends the group itself (`_end_group`), with the leader
# still unreaped, so the group id is still its own (r4 G1, G2).
_GUARD = (
    "import os, select, signal, subprocess, sys\n"
    "fd, status = int(sys.argv[1]), int(sys.argv[2])\n"
    "try:\n"
    "    child = subprocess.Popen(sys.argv[3:], close_fds=True, pass_fds=())\n"
    "except OSError as error:\n"
    "    sys.stderr.write(str(error) + chr(10))\n"
    "    sys.exit(126 if isinstance(error, PermissionError) else 127)\n"
    "def end():\n"
    "    os.killpg(os.getpgrp(), signal.SIGKILL)\n"
    "while child.poll() is None:\n"
    "    if select.select([fd], [], [], 0.02)[0] and not os.read(fd, 1):\n"
    "        end()\n"
    "try:\n"
    "    os.write(status, b'%d\\n' % (child.returncode if child.returncode >= 0 else 128 - child.returncode))\n"
    "    os.close(status)\n"
    "except OSError:\n"
    "    pass\n"
    "while os.read(fd, 1):\n"
    "    pass\n"
    "end()\n")


def _reap(process: subprocess.Popen, seconds: float) -> bool:
    """Wait for the (killed) leader; False when it is still not reapable after `seconds`."""
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        return False
    return True


def _end_group(process: subprocess.Popen) -> None:
    """Kill every process left in the command's group and reap the leader, or raise ProcessCleanupError.

    The group id is the leader's pid, and the leader is still unreaped here (a zombie keeps the id), so the id
    cannot belong to another group (r4 G2); a group already empty (ESRCH) is the usual, good answer. Anything
    else is reported (CS-5)."""
    problem = None
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:  # an empty group: nothing left but, at most, the leader itself
        with contextlib.suppress(OSError):
            process.kill()
    except OSError as error:
        problem = f"its process group could not be killed ({error.strerror or type(error).__name__})"
        with contextlib.suppress(OSError):
            process.kill()
    if process.returncode is None and not _reap(process, REAP_SECONDS):
        problem = (problem + "; " if problem else "") + f"its leader was not reaped within {REAP_SECONDS:g} s"
    if problem is not None:
        raise ProcessCleanupError(f"a podman command's processes may still be running: {problem}")


def _await_status(status_read: int, end: float) -> int | None:
    """The command's exit status from the guard; None when the guard ended without one (it could not start the
    command); subprocess.TimeoutExpired once `end` (monotonic) passed."""
    data = b""
    while b"\n" not in data:
        left = end - time.monotonic()
        if left <= 0:
            raise subprocess.TimeoutExpired("podman", 0)
        if select.select([status_read], [], [], left)[0]:
            chunk = os.read(status_read, 64)
            if not chunk:
                break
            data += chunk
    try:
        return int(data.strip())
    except ValueError:
        return None


def run_guarded(argv: Sequence[str], timeout: float, *, capture_limit: int | None = None, stdin_data: bytes | None = None,
                environment: Mapping[str, str] | None = None) -> "PodmanResult | PodmanCapture":
    """Run one command to the end under the guard: its result, subprocess.TimeoutExpired once `timeout` passed
    (counted from this call, setting up and starting included), or ProcessCleanupError. When this returns or
    raises, nothing the command started is left running, and the kill and the reap are inside `timeout` plus
    at most REAP_SECONDS. With `capture_limit` (S24-4c) the answer is a PodmanCapture of the raw bytes, each
    stream read in chunks up to the limit plus one byte, never decoded. With `environment` (D1659) the command's
    Podman variables (PODMAN_ENVIRONMENT) are exactly those given, whatever this process holds now."""
    end = time.monotonic() + timeout
    process_environment = None
    if environment is not None:
        process_environment = {name: value for name, value in os.environ.items() if name not in PODMAN_ENVIRONMENT}
        process_environment.update(environment)
    open_fds: set[int] = set()

    def close(descriptor: int) -> None:
        if descriptor in open_fds:
            open_fds.discard(descriptor)
            os.close(descriptor)

    try:
        read_end, write_end = os.pipe()
        open_fds.update((read_end, write_end))
        status_read, status_write = os.pipe()
        open_fds.update((status_read, status_write))
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err, contextlib.ExitStack() as stack:
            stdin = subprocess.DEVNULL
            if stdin_data is not None:
                from .bridge import MAX_STDIN_BYTES
                if type(stdin_data) is not bytes or len(stdin_data) > MAX_STDIN_BYTES:
                    raise ValueError('invalid container stdin')
                stdin = stack.enter_context(tempfile.TemporaryFile())
                stdin.write(stdin_data)
                stdin.seek(0)
            try:
                process = subprocess.Popen([sys.executable, *GUARD_FLAGS, "-c", _GUARD, str(read_end),
                                            str(status_write), *argv],
                                           stdin=stdin, stdout=out, stderr=err, env=process_environment,
                                           pass_fds=(read_end, status_write), start_new_session=True, cwd="/")
            finally:
                close(read_end)
                close(status_write)
            timed_out, code = False, None
            try:
                code = _await_status(status_read, end)
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                _end_group(process)
            if timed_out:
                raise subprocess.TimeoutExpired(list(argv), timeout)
            out.seek(0)
            err.seek(0)
            if capture_limit is not None:
                stdout, stderr = _read_bounded(out, capture_limit), _read_bounded(err, capture_limit)
                return PodmanCapture(process.returncode if code is None else code, stdout, stderr,
                                     len(stdout) > capture_limit or len(stderr) > capture_limit)
            return PodmanResult(process.returncode if code is None else code, out.read().decode("utf-8", "replace"),
                                err.read().decode("utf-8", "replace"))
    finally:
        for descriptor in tuple(open_fds):
            close(descriptor)


class SubprocessPodman:
    """Runs the podman client at a fixed path, each command under `run_guarded` (nothing it starts outlives
    the call); FileNotFoundError when there is none."""

    def __init__(self, podman_path: str | None = None, *, global_args: Sequence[str] = ()):
        self.podman_path = podman_path
        self.global_args = tuple(global_args)
        # D1659: podman finds its machine and API socket from HOME, TMPDIR and the other PODMAN_ENVIRONMENT names. A
        # client reads them once, here, so every command it runs (the version query of the deadline check as much
        # as create or inspect) sees the same ones even if this process's environment changes between commands
        # (real Podman 6.1: `version` alone failed to dial a socket under the changed TMPDIR).
        self._environment = {name: os.environ[name] for name in PODMAN_ENVIRONMENT if name in os.environ}

    def client_environment(self) -> dict:
        """D1673: a copy of the Podman environment this client captured at construction (the one every command of
        it runs under; the attach child and the watchdog are given the same)."""
        return dict(self._environment)

    def _options(self) -> dict:
        """run_guarded's `environment` option, only when the process no longer holds the client's environment."""
        current = {name: os.environ[name] for name in PODMAN_ENVIRONMENT if name in os.environ}
        return {} if current == self._environment else {"environment": self._environment}

    def path(self) -> str:
        from .installed_helpers import checked_engine
        if self.podman_path is not None:
            return checked_engine(self.podman_path, PODMAN_PATHS)
        for candidate in PODMAN_PATHS:
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return checked_engine(candidate, PODMAN_PATHS)
        raise FileNotFoundError("podman")

    def __call__(self, args: Sequence[str], timeout: float) -> PodmanResult:
        path = self.path()
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            raise FileNotFoundError(path)
        return run_guarded([path, *self.global_args, *args], timeout, **self._options())

    def capture(self, args: Sequence[str], timeout: float, limit: int) -> PodmanCapture:
        """S24-4c: the same command with its raw output bytes, bounded while read (see run_guarded)."""
        path = self.path()
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            raise FileNotFoundError(path)
        return run_guarded([path, *self.global_args, *args], timeout, capture_limit=limit, **self._options())

    def write_input(self, args: Sequence[str], timeout: float, raw: bytes) -> PodmanResult:
        """Owner 927: the guarded podman exec receives task bytes through stdin only."""
        path = self.path()
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            raise FileNotFoundError(path)
        return run_guarded([path, *self.global_args, *args], timeout, stdin_data=raw, **self._options())


def _check_host_paths(paths: Sequence[str]) -> None:
    for path in paths:
        if not _HOST_PATH.fullmatch(path) or "/../" in path + "/" or "//" in path:
            raise HostUnreadable(f"refusing to read an unexpected path on the podman host: {path!r}")


class LocalHostFiles:
    """Linux: podman runs on this machine, so its cgroup and /proc files are local."""

    def __init__(self, root: str = "/"):
        self.root = root

    def time_ms(self):
        """Linux engine and host share the same wall clock."""
        return time.time_ns() / 1_000_000

    def read(self, paths: Sequence[str]) -> dict[str, str | None]:
        _check_host_paths(paths)
        found: dict[str, str | None] = {}
        for path in paths:
            try:
                with open(os.path.join(self.root, path.lstrip("/")), encoding="utf-8") as handle:
                    found[path] = handle.read()
            except FileNotFoundError:
                found[path] = None
            except OSError as error:
                raise HostUnreadable(f"could not read {path} on the podman host: {error.strerror}") from None
        return found


_RECORD = "\x1e"
_ABSENT = "\x18"
_FAILED = "\x15"


class MachineHostFiles:
    """macOS: the files live in podman's Linux VM, read with `podman machine ssh` (read only)."""

    def __init__(self, runner: PodmanRunner, machine: str | None = None, timeout: float = 30.0):
        self.runner = runner
        self.machine = machine
        self.timeout = timeout

    def time_ms(self):
        """Read the VM clock through the same bound, trusted engine-host transport as /proc."""
        args = ["machine", "ssh", *([self.machine] if self.machine else []), "date +%s.%N"]
        try:
            result = self.runner(args, self.timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise HostUnreadable(f"podman clock read failed: {type(error).__name__}") from None
        value = result.stdout.strip()
        if result.returncode != 0 or not re.fullmatch(r"[0-9]{1,12}\.[0-9]{1,9}", value):
            raise HostUnreadable("the engine clock could not be read")
        return float(value) * 1000

    def read(self, paths: Sequence[str], timeout: float | None = None) -> dict[str, str | None]:
        _check_host_paths(paths)
        if not paths:
            return {}
        script = ("for p in " + " ".join(shlex.quote(p) for p in paths) + "; do printf '\\036%s\\n' \"$p\"; "
                  "if [ -e \"$p\" ]; then cat \"$p\" || printf '\\025'; else printf '\\030'; fi; done")
        args = ["machine", "ssh", *([self.machine] if self.machine else []), script]
        try:
            result = self.runner(args, self.timeout if timeout is None else min(self.timeout, timeout))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise HostUnreadable(f"podman machine ssh failed: {type(error).__name__}") from None
        if result.returncode != 0:
            raise HostUnreadable("podman machine ssh failed: " + _first_line(result.stderr))
        found: dict[str, str | None] = {}
        for record in result.stdout.split(_RECORD)[1:]:
            path, _, content = record.partition("\n")
            if content.endswith(_FAILED):
                raise HostUnreadable(f"could not read {path} on the podman host")
            found[path] = None if content == _ABSENT else content
        if set(found) != set(paths):
            raise HostUnreadable("the podman host's answer did not cover every file asked for")
        return found


def default_host_files(runner: PodmanRunner, machine: str | None = None) -> HostFiles:
    return MachineHostFiles(runner, machine) if sys.platform == "darwin" else LocalHostFiles()


# ------------------------------------------------------------------------------------------------
# The seccomp profile: the podman host's default with nested user namespaces denied
# ------------------------------------------------------------------------------------------------

def derive_seccomp_profile(default_profile: Mapping) -> dict:
    """Spike PC-2 gap 1: the default allows `unshare -Ur` (fake root). Remove unconditional clone,
    clone3 and unshare; allow clone/unshare only without CLONE_NEWUSER; deny them with it (EPERM);
    clone3 answers ENOSYS so libc falls back to clone, whose flags seccomp can see."""
    profile = copy.deepcopy(dict(default_profile))
    removed = False
    for rule in profile.get("syscalls", []):
        if rule.get("action") == "SCMP_ACT_ALLOW" and not rule.get("args") and not rule.get("includes"):
            names = rule.get("names", [])
            kept = [name for name in names if name not in ("clone", "clone3", "unshare")]
            if len(kept) != len(names):
                removed = removed or "clone" in names
                rule["names"] = kept
    if not removed:
        raise ValueError("the default seccomp profile has no unconditional allow rule for clone to restrict")

    def masked(value: int) -> list[dict]:
        # The flags are argument 0 of clone and unshare on x86_64 and arm64 (s390x differs: not supported).
        return [{"index": 0, "value": CLONE_NEWUSER, "valueTwo": value, "op": "SCMP_CMP_MASKED_EQ"}]

    profile["syscalls"] = [rule for rule in profile["syscalls"] if rule.get("names")] + [
        {"names": ["clone", "unshare"], "action": "SCMP_ACT_ALLOW", "args": masked(0)},
        {"names": ["clone", "unshare"], "action": "SCMP_ACT_ERRNO", "errnoRet": 1, "args": masked(CLONE_NEWUSER)},
        {"names": ["clone3"], "action": "SCMP_ACT_ERRNO", "errnoRet": 38},
    ]
    return profile


def read_default_seccomp_profile(host_files: HostFiles) -> dict | Refusal:
    try:
        text = host_files.read([DEFAULT_SECCOMP_PATH])[DEFAULT_SECCOMP_PATH]
    except HostUnreadable as error:
        return Refusal("seccomp_unreadable", str(error))
    if text is None:
        return Refusal("seccomp_unreadable", f"the podman host has no {DEFAULT_SECCOMP_PATH}")
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return Refusal("seccomp_unreadable", f"{DEFAULT_SECCOMP_PATH} on the podman host is not JSON")


# ------------------------------------------------------------------------------------------------
# The runtime
# ------------------------------------------------------------------------------------------------

def _tightest(values: Sequence[str | None], *, cpu: bool = False) -> str | None:
    """The effective cgroup v2 limit along a path: the smallest value ("max" is no limit); for
    cpu.max the smallest quota/period share. None when a level's file is missing or unreadable."""
    best: tuple[float, str] | None = None
    for raw in values:
        text = (raw or "").strip()
        if not text:
            return None
        try:
            if cpu:
                quota, period = text.split()
                key = float("inf") if quota == "max" else int(quota) / int(period)
            else:
                key = float("inf") if text == "max" else int(text)
        except ValueError:
            return None
        if best is None or key < best[0]:
            best = (key, text)
    return None if best is None else best[1]


def _stable_version(text: str) -> tuple[int, int, int, int]:
    """A podman version as a sortable key: (major, minor, patch, 0 for a pre-release or 1 for a release);
    ValueError for anything that is not exactly `[v]X.Y.Z[-pre-release]` (r4 V1)."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?", text)
    if found is None:
        raise ValueError(f"not a version: {text!r}")
    return int(found[1]), int(found[2]), int(found[3]), 0 if found[4] else 1


def _call_podman(runner: PodmanRunner, args: Sequence[str], timeout: float) -> PodmanResult:
    """One podman command; a podman that is missing, hangs or cannot reach its machine is a _Refused."""
    try:
        result = runner(list(args), timeout)
    except (FileNotFoundError, PermissionError, NotADirectoryError):
        raise _Refused(Refusal("podman_missing", "podman is not installed (looked in "
                               + ", ".join(PODMAN_PATHS) + "); containers cannot run")) from None
    except subprocess.TimeoutExpired:
        raise _Refused(Refusal("podman_timeout", f"podman did not answer `{args[0]}` within "
                               f"{timeout:g} s; its machine may be stuck")) from None
    except ProcessCleanupError as error:
        raise _Refused(Refusal("podman_cleanup_failed", str(error))) from None
    except OSError as error:
        raise _Refused(Refusal("podman_unavailable", f"podman could not be run: {error.strerror}")) from None
    if result.returncode == 125 and any(mark in result.stderr.lower() for mark in _UNREACHABLE_MARKS):
        raise _Refused(Refusal("podman_unavailable", "podman is installed but not reachable: its machine or "
                               "service is stopped (start it with `podman machine start`)"))
    return result


def _call_podman_capture(runner: PodmanRunner, args: Sequence[str], timeout: float, limit: int
                         ) -> PodmanCapture | Refusal:
    """S24-4c: one podman command's raw output (a runner without `capture` is refused, never decoded)."""
    capture = getattr(runner, "capture", None)
    if capture is None:
        return Refusal("podman_failed", "this podman runner cannot capture raw output")
    try:
        result = capture(list(args), timeout, limit)
    except (FileNotFoundError, PermissionError, NotADirectoryError):
        return Refusal("podman_missing", "podman is not installed; containers cannot run")
    except subprocess.TimeoutExpired:
        return Refusal("podman_timeout", f"podman did not answer `{args[0]}` within {timeout:g} s")
    except ProcessCleanupError as error:
        return Refusal("podman_cleanup_failed", str(error))
    except OSError as error:
        return Refusal("podman_unavailable", f"podman could not be run: {error.strerror or error}")
    if not isinstance(result, PodmanCapture):
        return Refusal("podman_failed", "podman's raw output could not be read")
    return result


def _listing(runner: PodmanRunner, label: str, timeout: float) -> list[dict] | Refusal:
    """`podman ps --all` filtered on one label (`key=value`): its rows with a labels map, or a Refusal."""
    try:
        listing = _call_podman(runner, ["ps", "--all", f"--filter=label={label}", "--format=json"], timeout)
    except _Refused as refused:
        return refused.refusal
    if listing.returncode != 0:
        return Refusal("podman_failed", "podman could not list containers: " + _first_line(listing.stderr))
    try:
        rows = json.loads(listing.stdout or "[]")
    except (ValueError, RecursionError):
        rows = None
    if not isinstance(rows, list):
        return Refusal("podman_failed", "podman's container list was not readable")
    # S19b-2e: every row is checked strictly; one of the wrong shape makes the whole listing unreadable (that
    # machine's refusal), so nothing is decided from a part of it.
    for row in rows:
        if _row_problem(row) is not None:
            return Refusal("podman_failed", "podman's container list was not readable: " + _row_problem(row))
    return rows


def _row_problem(row: object) -> str | None:
    """Why a `podman ps --format=json` row is not of podman's shape (labels, names and id are text), or None."""
    if not isinstance(row, dict):
        return "a row is not an object"
    labels = row.get("Labels")
    if not isinstance(labels, dict) or not all(type(k) is str and type(v) is str for k, v in labels.items()):
        return "a row's labels are not text"
    names = row.get("Names", [])
    if names is not None and (not isinstance(names, list) or not all(type(n) is str for n in names)):
        return "a row's names are not text"
    if "Id" in row and type(row["Id"]) is not str:
        return "a row's id is not text"
    return None


def list_runs(runner: PodmanRunner, *, command_timeout: float = DEFAULT_COMMAND_TIMEOUT_SECONDS) -> list[dict] | Refusal:
    """HM-1: every run container on this podman, whatever its project (`cocolo.kind=run`), or a Refusal.

    A listing only: nothing is started, stopped or changed, and no machine is started (a stopped one is
    the `podman_unavailable` refusal)."""
    rows = _listing(runner, f"{KIND_LABEL}={RUN_KIND}", command_timeout)
    if isinstance(rows, Refusal):
        return rows
    return [row for row in rows if row["Labels"].get(KIND_LABEL) == RUN_KIND]


def list_containers(runner: PodmanRunner, *, command_timeout: float = DEFAULT_COMMAND_TIMEOUT_SECONDS
                    ) -> list[dict] | Refusal:
    """GL-CUS-3, HM-1: every CoCoLo container of every kind on this podman (CONTAINER_KINDS, run first), whatever its
    project, or a Refusal. One listing per kind (podman ANDs label filters); any refused listing refuses the whole
    inventory, so the caller holds everything rather than deciding from a part of it. A listing only."""
    found: list[dict] = []
    for kind in CONTAINER_KINDS:
        rows = _listing(runner, f"{KIND_LABEL}={kind}", command_timeout)
        if isinstance(rows, Refusal):
            return rows
        found.extend(row for row in rows if row["Labels"].get(KIND_LABEL) == kind)
    return found


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:300]
    return "no message"


# ------------------------------------------------------------------------------------------------
# S19: CoCoLo's own podman machine (macOS)
# ------------------------------------------------------------------------------------------------

# The "smallest working" tier of RESEARCH-0.4.0-vm-sizing.md. ESTIMATES until measured on a second VM (needs the
# owner's OK); this is the one place to correct them.
MIN_MACHINE_MEMORY_MIB = 3072
MIN_MACHINE_CPUS = 2
MIN_MACHINE_DISK_GIB = 20
MACHINE_TIMEOUT_SECONDS = 30.0
MACHINE_START_TIMEOUT_SECONDS = 180.0
_MACHINE_NAME = re.compile(r"cocolo(-[a-z0-9]{1,24})?")
# S19-1b: the filesystems a Fedora CoreOS machine has of its own (its disk, kernel and memory filesystems). A mount of
# any other type is a share from outside the machine (virtiofs, 9p, NFS, CIFS/SMB, FUSE, or a type not known here),
# and only the one share of the workspace root is allowed.
_LOCAL_FS_TYPES = frozenset(("autofs", "binfmt_misc", "bpf", "btrfs", "cgroup", "cgroup2", "composefs", "configfs",
                             "debugfs", "devpts", "devtmpfs", "efivarfs", "erofs", "ext2", "ext3", "ext4", "fusectl",
                             "hugetlbfs", "mqueue", "nsfs", "overlay", "proc", "pstore", "ramfs", "rpc_pipefs",
                             "securityfs", "selinuxfs", "squashfs", "sysfs", "tmpfs", "tracefs", "vfat", "xfs"))
_SHARE_TYPE = "virtiofs"
_TAG_DIGITS = 36
_DF_FIELDS = 6
# S19-3a: global options that would pick another podman service than the checked machine's connection.
_CONNECTION_OPTIONS = ("--connection", "-c", "--url", "--remote", "-r", "--identity", "--host", "-H")


@dataclass(frozen=True)
class MachineSpec:
    """The machine setting. `workspace_base` is the folder the workspace root must be strictly inside (S19-1a);
    none set refuses the setting."""

    name: str
    workspace_root: str
    memory_mib: int
    cpus: int
    disk_gib: int
    workspace_base: str | None = None


@dataclass(frozen=True)
class MachineState:
    """What `podman machine inspect` said; `shares` is None while the machine is stopped (they cannot be read).
    `mounts` is (source, target, type) of every share and of every mount at or under the workspace root (S19-1b);
    `shares` their guest targets."""

    name: str
    running: bool
    memory_mib: int
    cpus: int
    disk_gib: int
    shares: tuple[str, ...] | None
    mounts: tuple[tuple[str, str, str], ...] | None = None


def podman_mount_tag(host_path: str) -> str:
    """podman 6's virtiofs tag of a host folder (the first 36 hex digits of the SHA-256 of its path): the source a
    share shows inside the machine, so the guest's /proc/mounts proves which host folder it is."""
    return hashlib.sha256(host_path.encode("utf-8")).hexdigest()[:_TAG_DIGITS]


def _darwin_path(path: str) -> str | None:
    """The folder's own path as macOS names it (letter case and symlinks resolved), or None when it cannot be opened."""
    try:
        import fcntl
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0))
    except (ImportError, OSError):
        return None
    try:
        raw = fcntl.fcntl(descriptor, fcntl.F_GETPATH, bytes(1024))
    except (AttributeError, OSError):
        return None
    finally:
        os.close(descriptor)
    found = raw.split(b"\0", 1)[0].decode("utf-8", "surrogateescape")
    return found if found.startswith("/") else None


def _canonical(path: str) -> str:
    """The real path: symlinks followed, `..` and a trailing slash removed and, on macOS, the letter case its folders
    really have (the part that does not exist yet is kept as given)."""
    resolved = os.path.realpath(path)
    if sys.platform != "darwin":
        return resolved
    head, tail = resolved, []
    while True:
        found = _darwin_path(head)
        if found is not None:
            return os.path.join(found, *reversed(tail)) if tail else found
        parent = os.path.dirname(head)
        if parent == head:
            return resolved
        tail.append(os.path.basename(head))
        head = parent


def _identity(path: str) -> tuple[int, int] | None:
    """The folder's identity on disk (device, inode), or None when it is not there (a test fakes a volume here)."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_dev, info.st_ino


def _same_folder(first: str, second: str) -> bool:
    """The same folder: the same (canonical) path, or both there with one identity on disk. Letter case is never
    folded by name (S19 round 3): on a case-insensitive volume the two names have one identity, on a case-sensitive
    one they are two folders (or one is missing)."""
    if first == second:
        return True
    one = _identity(first)
    return one is not None and one == _identity(second)


def _home_and_above() -> list[str]:
    """The owner's home (from $HOME and the password database), each resolved, and every folder above it up to /."""
    homes = {os.path.expanduser("~")}
    try:
        import pwd
        homes.add(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, OSError):
        pass
    chain: list[str] = []
    for home in homes:
        if not isinstance(home, str) or not home.startswith("/"):
            continue
        for path in {home, _canonical(home)}:
            while True:
                chain.append(path)
                parent = os.path.dirname(path)
                if parent == path:
                    break
                path = parent
    return chain or ["/"]


def _plain_folder(value: object) -> str | None:
    """An absolute folder path of the allowed characters, `~` expanded, or None."""
    if type(value) is not str or not value:
        return None
    if value == "~" or value.startswith("~/"):
        value = os.path.expanduser("~") + value[1:]
    trimmed = value.rstrip("/") or "/"
    if trimmed != "/" and (not _HOST_PATH.fullmatch(trimmed) or "//" in trimmed):
        return None
    if ".." in trimmed.split("/"):
        return None
    return trimmed


def machine_workspace_root(spec: MachineSpec) -> str | Refusal:
    """S19-1a: the resolved workspace root of this setting, or why it cannot be shared. Nothing is written or run."""
    base, root = _plain_folder(spec.workspace_base), _plain_folder(spec.workspace_root)
    if base is None:
        return Refusal("machine_spec", "no workspace base is set for the machine, so no folder can be shared with it")
    if root is None:
        return Refusal("machine_spec", "the workspace root for the machine must be an absolute path of plain letters, "
                       "digits and . _ - @ : with no .. in it")
    above = _home_and_above()
    resolved_base, resolved = _canonical(base), _canonical(root)
    if any(_same_folder(resolved, folder) for folder in above):
        return Refusal("machine_spec", "the workspace root for the machine is your home folder or a folder above it; "
                       "only one folder of its own, inside the workspace base, is shared")
    if any(_same_folder(resolved_base, folder) for folder in above):
        return Refusal("machine_spec", "the workspace base for the machine is your home folder or a folder above it; "
                       "it must be a folder of its own")
    parent, inside = os.path.dirname(resolved), False
    while parent != os.path.dirname(parent):
        if _same_folder(parent, resolved_base):
            inside = True
            break
        parent = os.path.dirname(parent)
    if not inside:
        return Refusal("machine_spec", "the workspace root for the machine is not inside the workspace base (after "
                       "following its links), so it is not shared")
    if not _HOST_PATH.fullmatch(resolved) or "//" in resolved:
        return Refusal("machine_spec", "the workspace root for the machine resolves to a path with characters that "
                       "cannot be shared")
    return resolved


def _too_small(memory: object, cpus: object, disk: object) -> list[str]:
    floors = (("memory", memory, MIN_MACHINE_MEMORY_MIB, " MiB"), ("CPUs", cpus, MIN_MACHINE_CPUS, ""),
              ("disk", disk, MIN_MACHINE_DISK_GIB, " GiB"))
    return [f"{word} {value}{unit} is below the minimum {floor}{unit}" for word, value, floor, unit in floors
            if type(value) is not int or value < floor]


def machine_spec_refusal(spec: MachineSpec) -> Refusal | None:
    """Why this machine setting cannot be used, in plain words, or None. Nothing is written or run."""
    if type(spec.name) is not str or _MACHINE_NAME.fullmatch(spec.name) is None:
        return Refusal("machine_not_cocolo", "CoCoLo only uses its own machine (named cocolo); your own machine is "
                       "never used, started or changed by it")
    root = machine_workspace_root(spec)
    if isinstance(root, Refusal):
        return root
    low = _too_small(spec.memory_mib, spec.cpus, spec.disk_gib)
    if low:
        return Refusal("machine_below_minimum", "the machine is too small to run children: " + "; ".join(low))
    return None


def machine_init_args(spec: MachineSpec) -> list[str] | Refusal:
    """The command that would create CoCoLo's machine, only built (the setup step runs it after the owner agrees):
    one volume, the resolved workspace root, and the chosen size. Created stopped; starting is the health check's job.
    S19b-5: an explicit `--volume` replaces podman 6.1's default list (/Users, /private, /var/folders and
    ~/.config/containers:/etc/containers), so only the root is shared; `--update-connection=false` keeps the owner's
    default podman connection where it is."""
    refusal = machine_spec_refusal(spec)
    if refusal is not None:
        return refusal
    root = machine_workspace_root(spec)
    return ["machine", "init", "--cpus", str(spec.cpus), "--memory", str(spec.memory_mib), "--disk-size",
            str(spec.disk_gib), "--volume", f"{root}:{root}", "--update-connection=false", spec.name]


def _unescape(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda found: chr(int(found[1], 8)), field)


def _mounts(text: str, root: str) -> tuple[tuple[str, str, str], ...]:
    """S19-1b: every share (a type the machine has not of its own) and every mount at or under the root, as
    (source, target, type); ValueError for a line that is not a mount line."""
    found = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) < 4:
            raise ValueError("not a mount line")
        source, target, kind = _unescape(fields[0]), _unescape(fields[1]), fields[2]
        if kind not in _LOCAL_FS_TYPES or target == root or target.startswith(root + "/"):
            found.append((source, target, kind))
    return tuple(sorted(found))


class MachineBoundPodman(SubprocessPodman):
    """S19-3a: the podman client bound to CoCoLo's machine: every container command carries `--connection <name>`
    (podman's connection of that machine, so a detached watchdog and the attach command are bound too), and a
    machine command is let through only when it names this machine. The flag wins over CONTAINER_HOST and
    CONTAINER_CONNECTION in the environment."""

    def __init__(self, podman: SubprocessPodman, machine: str):
        _refuse_connection_options(podman.global_args)
        super().__init__(podman.podman_path, global_args=(*podman.global_args, "--connection", machine))
        self._environment = podman._environment  # the one environment of the client it binds
        self.machine = machine
        self._plain = podman

    @property
    def unbound(self) -> SubprocessPodman:
        """The client before binding (its own global options): what a detached watchdog rebinds from."""
        return self._plain

    def __call__(self, args: Sequence[str], timeout: float) -> PodmanResult:
        args = list(args)
        if args[:1] == ["machine"]:
            _check_machine_args(args, self.machine)
            return self._plain(args, timeout)
        return super().__call__(args, timeout)


class _MachineBoundRunner:
    """S19-3a for any other podman runner (a test's fake): the same binding as MachineBoundPodman."""

    def __init__(self, runner: PodmanRunner, machine: str):
        self.runner = runner
        self.machine = machine

    def __call__(self, args: Sequence[str], timeout: float) -> PodmanResult:
        args = list(args)
        if args[:1] == ["machine"]:
            _check_machine_args(args, self.machine)
            return self.runner(args, timeout)
        return self.runner(["--connection", self.machine, *args], timeout)

    def capture(self, args: Sequence[str], timeout: float, limit: int) -> PodmanCapture:
        capture = getattr(self.runner, "capture", None)
        if capture is None or list(args)[:1] == ["machine"]:
            raise OSError("this podman runner cannot capture raw output")
        return capture(["--connection", self.machine, *args], timeout, limit)

    def write_input(self, args: Sequence[str], timeout: float, raw: bytes) -> PodmanResult:
        writer = getattr(self.runner, 'write_input', None)
        if writer is None or list(args)[:1] != ['exec']:
            raise OSError('this podman runner cannot deliver stdin')
        return writer(['--connection', self.machine, *args], timeout, raw)


def _refuse_connection_options(global_args: Sequence[str]) -> None:
    for option in global_args:
        if any(option == name or option.startswith(name + "=") for name in _CONNECTION_OPTIONS):
            raise ValueError("the podman client already picks a connection; CoCoLo's machine binds its own")


def _check_machine_args(args: list[str], machine: str) -> None:
    if len(args) < 3 or args[2] != machine:
        raise OSError("a machine command that does not name CoCoLo's machine was not run")


def bind_to_machine(runner: PodmanRunner, machine: str) -> PodmanRunner:
    """S19-3a: `runner` with every command bound to `machine` (see MachineBoundPodman); ValueError for a name that is
    not CoCoLo's machine."""
    if type(machine) is not str or _MACHINE_NAME.fullmatch(machine) is None:
        raise ValueError("the machine is not CoCoLo's own machine")
    if isinstance(runner, (MachineBoundPodman, _MachineBoundRunner)):
        if runner.machine != machine:
            raise ValueError("the podman client is bound to another machine")
        return runner
    if isinstance(runner, SubprocessPodman):
        return MachineBoundPodman(runner, machine)
    return _MachineBoundRunner(runner, machine)


def _refusing_runner(args: Sequence[str], timeout: float) -> PodmanResult:
    raise OSError("the machine setting is not CoCoLo's own machine, so podman is not used")


class _RefusingHostFiles:
    """S19b-2a: the host reader of a runtime with no usable machine: nothing is read, nothing is proven."""

    def time_ms(self):
        raise HostUnreadable("no machine is set for CoCoLo, so its clock cannot be read")

    def read(self, paths: Sequence[str]) -> dict[str, str | None]:
        raise HostUnreadable("no machine is set for CoCoLo, so nothing is read")


def inspect_machine(runner: PodmanRunner, spec: MachineSpec, host_files: HostFiles | None = None,
                    timeout: float = MACHINE_TIMEOUT_SECONDS) -> MachineState | Refusal:
    """Read CoCoLo's machine (a listing only). A Refusal when the setting is unusable, podman does not answer, or the
    machine is missing or unreadable; podman's own words are never repeated.

    S19-3a/S19-1c: the shares are read only inside the named machine (`podman machine ssh <name>`, framed): the given
    reader is used only when it is a MachineHostFiles of this machine, any other (a local reader, an unnamed or
    another machine's one) is not."""
    refusal = machine_spec_refusal(spec)
    if refusal is not None:
        return refusal
    root = machine_workspace_root(spec)
    try:
        result = _call_podman(runner, ["machine", "inspect", spec.name], timeout)
    except _Refused as refused:
        return refused.refusal
    if result.returncode != 0 and "does not exist" in result.stderr.lower():
        return Refusal("machine_missing", "CoCoLo's machine does not exist yet; run setup to create it (it asks first)")
    try:
        rows = json.loads(result.stdout or "[]") if result.returncode == 0 else None
        row = rows[0]
        resources = row["Resources"]
        name, state = row["Name"], row["State"]
        memory, cpus, disk = resources["Memory"], resources["CPUs"], resources["DiskSize"]
        if (type(name) is not str or type(state) is not str
                or any(type(value) is not int for value in (memory, cpus, disk))):
            raise ValueError("shape")
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return Refusal("machine_unreadable", "podman's answer about CoCoLo's machine could not be read")
    if name != spec.name:
        return Refusal("machine_not_cocolo", "podman answered for a machine that is not CoCoLo's own; nothing was used")
    running = state == "running"
    shares = mounts = None
    if running:
        bound = isinstance(host_files, MachineHostFiles) and host_files.machine == spec.name
        reader = host_files if bound else MachineHostFiles(runner, spec.name, timeout)
        try:
            text = reader.read(["/proc/mounts"])["/proc/mounts"]
            if text is None:
                raise ValueError("no mount table")
            mounts = _mounts(text, root)
        except (HostUnreadable, ValueError):
            return Refusal("machine_unreadable", "the shares of CoCoLo's machine could not be read")
        shares = tuple(sorted(target for _, target, _ in mounts))
    return MachineState(name, running, memory, cpus, disk, shares, mounts)


def machine_refusal(spec: MachineSpec, state: MachineState) -> Refusal | None:
    """The plain reason new runs are refused on this machine, or None when it is as set and safe to use."""
    refusal = machine_spec_refusal(spec)
    if refusal is not None:
        return refusal
    if not state.running:
        return Refusal("machine_stopped", "CoCoLo's machine is not running; it is started when no run is live")
    low = _too_small(state.memory_mib, state.cpus, state.disk_gib)
    if low:
        return Refusal("machine_below_minimum", "CoCoLo's machine is too small to run children: " + "; ".join(low))
    if state.memory_mib != spec.memory_mib:
        return Refusal("machine_memory", f"CoCoLo's machine has {state.memory_mib} MiB of memory, not the "
                       f"{spec.memory_mib} MiB it was set to")
    root = machine_workspace_root(spec)
    expected = ((podman_mount_tag(root), root, _SHARE_TYPE),)
    if state.mounts != expected:
        mounts = state.mounts or ()
        at_root = [mount for mount in mounts if mount[1] == root]
        if any(mount[1].startswith(root + "/") for mount in mounts):
            why = "something is mounted inside the workspace root"
        elif at_root and at_root[0] not in expected:
            why = "the folder shared at the workspace root is not the workspace root"
        elif not at_root:
            why = "the workspace root is not shared"
        else:
            why = "it shares another folder too"
        return Refusal("machine_mounts", "CoCoLo's machine mounts something other than only the workspace root ("
                       + why + "), so no run is started on it")
    return None


# H-N09 (GL-CON-10, GL-CON-1, GL-STORE-1 b/c): the proposed single Mac root and the production VM guest adapter.
# The one folder the machine shares (MachineSpec.workspace_root) holds distinct, owner-only subfolders: workspaces,
# per-run bridge inputs (credential-free, never the bridge's private control.parent), the egress proxy's records and an
# optional trusted login staging folder. A child is only ever given a workspace or a bridge input leaf; egress records
# go only to the proxy and login staging to no container. The CoCoLo state root (the runner store, its launch journal
# and network authority, logins, writer markers), the host's private scratch and the owner's home are never inside,
# equal to or above the shared root, by canonical path or by identity on disk (docs/requirements/n09/LAYOUT.md).
SHARE_FOLDERS = (("workspace", "workspaces"), ("bridge_scratch", "bridge-inputs"), ("egress", "egress"),
                 ("login_staging", "login-staging"))
CHILD_SHARE_ROLES = ("workspace", "bridge_scratch")
MAX_ENGINE_MOUNTS = 64
GUEST_INCOMPLETE = ("guest_mounts_incomplete", "CoCoLo's machine or container engine could not be inspected "
                    "completely, so CoCoLo cannot prove what the child can reach; nothing was started.")


@dataclass(frozen=True)
class ShareLayout:
    """The proposed layout of the one shared root (resolved paths). Nothing here creates a folder or a machine."""

    root: str
    workspace: str
    bridge_scratch: str
    egress: str
    login_staging: str

    def folder(self, role: str) -> str:
        return getattr(self, role)


def share_layout(root: str) -> ShareLayout:
    """The layout of a resolved shared root (ValueError when it is not an absolute plain path)."""
    plain = _plain_folder(root)
    if plain is None or plain == "/":
        raise ValueError("the shared root must be an absolute folder of its own")
    return ShareLayout(plain, *(os.path.join(plain, name) for _, name in SHARE_FOLDERS))


def _chain(path: str) -> list[str]:
    """`path` and every folder above it, up to /."""
    chain = [path]
    while os.path.dirname(chain[-1]) != chain[-1]:
        chain.append(os.path.dirname(chain[-1]))
    return chain


def overlaps_protected(path: str, protected: Sequence[str]) -> bool:
    """True when `path` is, contains or lies inside a protected folder: by canonical path (letter case and links
    resolved) OR by identity on disk (hard-linked folders, case aliases, macOS firmlinks) of either one or any folder
    above it. A protected folder that does not exist yet is still compared by its canonical path."""
    canonical = _canonical(path)
    mine = _chain(canonical)
    mine_ids = {found for found in map(_identity, mine) if found is not None}
    for item in protected:
        if type(item) is not str or not item.startswith("/"):
            return True  # an unknown protected location is never assumed to be elsewhere
        other = _canonical(item)
        theirs = _chain(other)
        if other in mine or canonical in theirs:
            return True
        other_id = _identity(other)
        if other_id is not None and other_id in mine_ids:
            return True  # the protected folder is (an alias of) the path or a folder above it
        here = _identity(canonical)
        if here is not None and here in {found for found in map(_identity, theirs) if found is not None}:
            return True  # the path is (an alias of) the protected folder or a folder above it
    return False


def protected_roots(state_root: str | os.PathLike | None) -> tuple[str, ...]:
    """What no share or child mount may reach: the CoCoLo state root (the runner store, launch journals, network
    authority records, logins, writer markers and secrets all live below it), the host's private scratch containers
    (the bridge's control.parent with raw answers, claims and other runs; the owner tools' scratch). The owner's home
    and every folder above it are refused separately (`machine_workspace_root`). The state root is required."""
    if state_root is None:
        raise ValueError("the CoCoLo state root is required")
    from .host_paths import BRIDGE_SCRATCH_CONTAINER, OWNER_SCRATCH_CONTAINER, host_scratch_base
    base = host_scratch_base()
    if base is None:
        # Fix round 1 (A3): fail closed. Without the scratch base the private scratch roots cannot be named, and a
        # smaller protected set would silently let a share or mount reach control.parent or the owner tools' scratch.
        raise ValueError("the host's private scratch folder could not be found, so what must stay unshared is unknown")
    return (str(state_root), os.path.join(base, BRIDGE_SCRATCH_CONTAINER), os.path.join(base, OWNER_SCRATCH_CONTAINER))


def guest_layout_refusal(spec: MachineSpec, state: MachineState | Refusal | None,
                         protected: Sequence[str] | None) -> Refusal | None:
    """H-N09 production VM guest adapter: the machine as inspected INSIDE its guest (`inspect_machine`) against the
    approved single-root layout. Refuses an incomplete inspection, every refusal of `machine_refusal` (the share is
    exactly the root, by its podman tag, with nothing nested in it and no second share or alias of it in the guest),
    and a shared root that is, contains or lies inside a protected folder (`overlaps_protected`)."""
    if isinstance(state, Refusal):
        return state
    if (not isinstance(state, MachineState) or protected is None or isinstance(protected, (str, bytes))
            or not protected):
        return Refusal(*GUEST_INCOMPLETE)
    if state.running and (state.mounts is None or state.shares is None):
        return Refusal(*GUEST_INCOMPLETE)
    refusal = machine_refusal(spec, state)
    if refusal is not None:
        return refusal
    if overlaps_protected(machine_workspace_root(spec), protected):
        return Refusal("machine_share_protected", "CoCoLo's machine shares a folder that is, holds or lies inside "
                       "CoCoLo's private state, its private scratch or your home folder, so no run is started on it")
    return None


def engine_mount_refusal(layout: ShareLayout | None, mounts: object, protected: Sequence[str],
                         writable: Sequence[str] = (), *,
                         intended: Sequence[tuple[str, str, bool]] | None = None) -> Refusal | None:
    """H-N09: a container's mounts (podman inspect `Mounts`, or a planned list of the same shape) against the layout.
    Only tmpfs and binds are allowed; a bind is the fixed /dev/null marker or a folder strictly inside a child share
    of the layout (on a machine; `layout` None off a Mac checks protected folders only), never the root, the egress
    records or login staging, never a protected folder, its inside or a folder above it. Only the targets in
    `writable` may be writable. An incomplete or ambiguous table refuses, and so does an empty one (podman always
    reports at least the workspace).
    Fix round 1 (A1): the table must be exactly ONE run's. Given `intended` (the approved launch's (source, target,
    writable) rows), every row must be one of them and none may be missing. Without it, every bind (but /dev/null)
    must be the /workspace bind's folder or inside it, or (with a layout) the one bridge input leaf of the run."""
    incomplete = Refusal(*GUEST_INCOMPLETE)
    if not isinstance(mounts, list) or not mounts or len(mounts) > MAX_ENGINE_MOUNTS or not protected:
        return incomplete
    targets = set()
    reach = Refusal("mount_outside_layout", "A container mount is not a workspace or bridge input of CoCoLo's shared "
                    "folder, or reaches CoCoLo's private state, scratch or your home; nothing was started.")
    rows, sources = [], []
    for mount in mounts:
        if not isinstance(mount, dict):
            return incomplete
        kind, source, target, rw = (mount.get("Type"), mount.get("Source"), mount.get("Destination"),
                                    mount.get("RW"))
        if (type(target) is not str or not target.startswith("/") or "\0" in target or target in targets
                or ".." in target.split("/") or type(rw) is not bool):
            return incomplete
        targets.add(target)
        rows.append((source, target, rw))
        if rw and target not in writable:
            return reach
        if kind == "tmpfs":
            continue
        if kind != "bind" or type(source) is not str or not source.startswith("/") or "\0" in source:
            return incomplete
        if source == "/dev/null":
            if rw:
                return reach
            continue
        if overlaps_protected(source, protected):
            return reach
        if layout is not None:
            canonical = _canonical(source)
            inside = any(canonical.startswith(_canonical(layout.folder(role)) + "/") for role in CHILD_SHARE_ROLES)
            if not inside:
                return reach
        sources.append((target, _canonical(source)))
    if intended is not None:
        try:
            wanted = sorted((tuple(row) for row in intended), key=repr)
        except TypeError:
            return incomplete
        return None if sorted(rows, key=repr) == wanted else reach
    workspace = [source for target, source in sources if target == WORKSPACE_TARGET]
    if len(workspace) != 1:
        return reach
    inputs = set()
    for _target, source in sources:
        if source == workspace[0] or source.startswith(workspace[0].rstrip("/") + "/"):
            continue
        if layout is not None and os.path.dirname(source) == _canonical(layout.bridge_scratch):
            inputs.add(source)
            continue
        return reach
    return reach if len(inputs) > 1 else None


def _is_or_above(path: str, folder: str) -> bool:
    """True when `path` is `folder` or a folder above it, by canonical path or identity on disk."""
    canonical, chain = _canonical(path), _chain(_canonical(folder))
    if canonical in chain:
        return True
    here = _identity(canonical)
    return here is not None and here in {found for found in map(_identity, chain) if found is not None}


def machine_start(runner: PodmanRunner, spec: MachineSpec, timeout: float = MACHINE_START_TIMEOUT_SECONDS
                  ) -> Refusal | None:
    """Start CoCoLo's own machine (never any other); None when podman reports it started."""
    refusal = machine_spec_refusal(spec)
    if refusal is not None:
        return refusal
    try:
        result = _call_podman(runner, ["machine", "start", spec.name], timeout)
    except _Refused as refused:
        return refused.refusal
    if result.returncode != 0:
        return Refusal("machine_start_failed", "podman could not start CoCoLo's machine (another machine may be "
                       "running: only one runs at a time on a Mac)")
    return None


def machine_disk_usage(runner: PodmanRunner, name: str, timeout: float = MACHINE_TIMEOUT_SECONDS
                       ) -> tuple[int, int, int]:
    """(total, used, free) bytes of the machine's disk, read inside it (`df`, read only); OSError when unreadable."""
    if type(name) is not str or _MACHINE_NAME.fullmatch(name) is None:
        raise OSError("not CoCoLo's machine")
    try:
        result = _call_podman(runner, ["machine", "ssh", name, "df -P -B1 /var"], timeout)
        if result.returncode != 0:
            raise OSError("the machine did not answer")
        fields = result.stdout.splitlines()[1].split()
        total, used, free = (int(fields[1]), int(fields[2]), int(fields[3]))
        if len(fields) != _DF_FIELDS:
            raise ValueError("shape")
    except _Refused:
        raise OSError("podman did not answer") from None
    except (ValueError, IndexError):
        raise OSError("the disk reading was not readable") from None
    return total, used, free


def contained_share_root(runtime):
    """Resolve preparation and child-guard roots with the trusted launch config."""
    from .container_launch import egress_share_root
    if runtime.platform == 'darwin' and runtime.machine_spec is None and runtime.machine is None:
        raise ValueError("the shared root of CoCoLo's machine is not known")
    return egress_share_root(runtime, runtime.launch_config)


class ContainerRuntime:
    def __init__(self, project_id: str, *, name_prefix: str = DEFAULT_NAME_PREFIX,
                 runner: PodmanRunner | None = None, host_files: HostFiles | None = None,
                 machine: str | None = None, machine_spec: MachineSpec | None = None,
                 unavailable: Refusal | None = None, monotonic: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 command_timeout: float = DEFAULT_COMMAND_TIMEOUT_SECONDS, poll_seconds: float = 0.25,
                 workspace_base: str | None = None, state_root: str | None = None, login_recovery: bool = True,
                 launch_config=None, platform: str | None = None):
        if not _ID.fullmatch(project_id or ""):
            raise ValueError("project id must be 1-128 letters, digits or : . _ -")
        if not _PREFIX.fullmatch(name_prefix):
            raise ValueError("name prefix must be lowercase letters, digits and dashes, ending with a dash")
        self.platform = sys.platform if platform is None else platform
        self.launch_config = launch_config
        self.workspace_base = workspace_base if workspace_base is not None else (
            None if machine_spec is None else machine_spec.workspace_base)
        self.state_root = Path(state_root) if state_root is not None else Path(pwd.getpwuid(os.getuid()).pw_dir).resolve() / '.local/state/codex-agents'
        from threading import local as _thread_state
        self._custody_context = _thread_state()
        self._login_leases = {}
        self._login_kinds = {}  # Same lifetime as each owned lease; retain its launch-domain provenance.
        # S26 review r1: False (HM-1 while the container switch is off) never opens anything under login-locks.
        self.login_recovery = login_recovery
        self.project_id = project_id
        self.name_prefix = name_prefix
        self.runner = runner if runner is not None else SubprocessPodman()
        # S19b-2a: no usable machine (a Mac with none set, an unreadable setting): every launch refuses with this
        # reason and no podman command is ever issued (never podman's default machine).
        self.unavailable = unavailable
        if unavailable is not None:
            if not isinstance(unavailable, Refusal) or machine_spec is not None or machine is not None:
                raise ValueError("an unavailable runtime takes a Refusal and no machine")
            self.runner = _refusing_runner
            host_files = _RefusingHostFiles()
        if machine_spec is not None or machine is not None:
            # S19-3a: everything this runtime does goes to the checked machine, never to the default one. A
            # `machine` alone (the watchdog's and the recovery's runtime, S19 round 3) binds the same way.
            name = machine_spec.name if machine_spec is not None else machine
            if machine is not None and machine != name:
                raise ValueError("the machine named is not the machine the setting checks")
            if isinstance(host_files, LocalHostFiles) or (isinstance(host_files, MachineHostFiles)
                                                           and host_files.machine != name):
                raise ValueError("the podman host reader is not bound to the machine the setting checks")
            if type(name) is not str or _MACHINE_NAME.fullmatch(name) is None:
                if machine_spec is None:
                    raise ValueError("the machine is not CoCoLo's own machine")
                self.runner = _refusing_runner  # not CoCoLo's: the launch refuses before podman, and so does all else
            else:
                self.runner = bind_to_machine(self.runner, name)
            if host_files is None:
                host_files = MachineHostFiles(self.runner, name if type(name) is str else None)
        self.machine = getattr(self.runner, "machine", None)  # the machine this runtime is bound to, or None
        self.host_files = host_files if host_files is not None else default_host_files(self.runner, machine)
        self.monotonic = monotonic
        self.sleep = sleep
        self.command_timeout = command_timeout
        self.poll_seconds = poll_seconds
        self.machine_spec = machine_spec  # S19: when set, a launch first checks CoCoLo's machine

    def _machine_refusal(self) -> Refusal | None:
        state = inspect_machine(self.runner, self.machine_spec, self.host_files, self.command_timeout)
        try:
            protected = protected_roots(self.state_root)
        except ValueError:
            protected = None
        return guest_layout_refusal(self.machine_spec, state, protected)  # H-N09: the production guest adapter

    # -- identity (CS-1)
    def identity(self, run_id: str, kind: str = RUN_KIND) -> ContainerIdentity:
        if not isinstance(run_id, str) or not _ID.fullmatch(run_id):
            raise ValueError("run id must be 1-128 letters, digits or : . _ -")
        if kind not in CONTAINER_KINDS:
            raise ValueError("container kind must be one of " + ", ".join(CONTAINER_KINDS))
        digest = hashlib.sha256(f"{self.project_id}\0{run_id}".encode()).hexdigest()[:32]
        return ContainerIdentity(self.name_prefix + digest, run_id, self.project_id, kind)

    def expected_name(self, run_id: object) -> str | None:
        """The container name of run `run_id` (the same for every kind), or None when it is not a run id."""
        try:
            return self.identity(run_id).name if isinstance(run_id, str) else None
        except ValueError:
            return None

    # -- podman
    def _podman(self, args: Sequence[str], timeout: float | None = None, *, budget: _Budget | None = None
                ) -> PodmanResult:
        """One podman command. With a `budget` (a stop's one deadline) it is given only the time left, less
        REAP_SECONDS for ending its process group; no time left, or a command the deadline cut short, is the
        stop's `_DeadlineHit`, not a hung podman."""
        limit = timeout or self.command_timeout
        cut = False
        if budget is not None:
            room = budget.left() - REAP_SECONDS
            if room <= 0:
                raise _DeadlineHit(f"no time was left to run `podman {args[0]}`")
            if room < limit:
                limit, cut = room, True
        try:
            return _call_podman(self.runner, args, limit)
        except _Refused as refused:
            if cut and refused.refusal.reason == "podman_timeout":
                raise _DeadlineHit(f"`podman {args[0]}` was cut short by the deadline") from None
            raise

    def _inspect(self, ref: str, budget: _Budget | None = None) -> dict | None:
        result = self._podman(["container", "inspect", ref], budget=budget)
        if result.returncode != 0:
            if any(mark in result.stderr.lower() for mark in _NO_SUCH_CONTAINER):
                return None
            raise _Refused(Refusal("podman_failed", "podman could not inspect the container: "
                                   + _first_line(result.stderr)))
        try:
            rows = json.loads(result.stdout)
            if not isinstance(rows, list) or rows and not isinstance(rows[0], dict):
                raise ValueError('invalid inspection shape')
            return rows[0] if rows else None
        except (ValueError, IndexError, TypeError, RecursionError):
            raise _Refused(Refusal("podman_failed", "podman's inspect answer was not readable")) from None

    # -- S24-1b: the supported lifecycle interface for a one-shot run (the S24 test container). Callers outside
    # this module use these, never `_inspect`/`_podman`; each answers a value or a Refusal and never raises
    # for a podman fault. S24-1c: each only serves a container carrying this project's CoCoLo labels (and the
    # given `labels`, e.g. one run's identity labels); any other container is refused as `not_owned`.
    def _owned(self, ref: str, labels: Mapping[str, str] | None) -> dict | None | Refusal:
        try:
            info = self._inspect(ref)
        except _Refused as refused:
            return refused.refusal
        if info is None:
            return None
        wanted = {PROJECT_LABEL: self.project_id, KIND_LABEL: RUN_KIND, **(labels or {})}
        if not isinstance(info, dict) or not self._carries(info, wanted):
            return Refusal("not_owned", "the container is not one of this project's CoCoLo containers")
        return info

    def inspect_container(self, ref: str, *, labels: Mapping[str, str] | None = None) -> dict | None | Refusal:
        """podman's description of the container, None when there is no such container, or a Refusal."""
        return self._owned(ref, labels)

    def wait_container(self, ref: str, timeout: float, *, labels: Mapping[str, str] | None = None
                       ) -> int | Refusal:
        """The container command's exit status once it ends (`podman wait`), or a Refusal."""
        owned = self._owned(ref, labels)
        if not isinstance(owned, dict):
            return owned if isinstance(owned, Refusal) else Refusal("podman_failed", "there is no such container")
        try:
            result = self._podman(["wait", ref], timeout=timeout)
        except _Refused as refused:
            return refused.refusal
        if result.returncode != 0 or not re.fullmatch(r"-?[0-9]{1,5}\s*", result.stdout or ""):
            return Refusal("podman_failed", "podman could not report the container's exit status")
        return int(result.stdout)

    def container_logs(self, ref: str, timeout: float, *, limit: int, labels: Mapping[str, str] | None = None
                       ) -> tuple[bytes, bytes] | Refusal:
        """(stdout, stderr) of the container as raw bytes, each complete, or a Refusal (S24-4c): a failed
        `podman logs`, a runner that cannot capture raw bytes, or a stream over `limit` bytes (found while
        reading, the rest never read into memory) is never a partial answer."""
        owned = self._owned(ref, labels)
        if not isinstance(owned, dict):
            return owned if isinstance(owned, Refusal) else Refusal("podman_failed", "there is no such container")
        result = _call_podman_capture(self.runner, ["logs", ref], timeout or self.command_timeout, limit)
        if isinstance(result, Refusal):
            return result
        if result.truncated:
            return Refusal("output_too_large", "the container output is larger than the capture limit")
        if result.returncode != 0:
            return Refusal("podman_failed", "podman could not read the container output: "
                           + _first_line(result.stderr.decode("utf-8", "replace")))
        return result.stdout, result.stderr

    # -- validation and arguments (CS-1)
    def _spec_problems(self, spec: ContainerSpec) -> list[str]:
        problems = reviewed_image_problems(spec.image)
        if spec.kind not in CONTAINER_KINDS:
            problems.append("container kind is invalid")
        if not isinstance(spec.run_id, str) or not _ID.fullmatch(spec.run_id):
            problems.append("the run id must be 1-128 letters, digits or : . _ -")
        if (not isinstance(spec.image, str) or not _IMAGE.fullmatch(spec.image)
                or not re.fullmatch(r"[^@]+@sha256:[0-9a-f]{64}", spec.image)):
            problems.append("the image must be pinned by an exact sha256 digest")
        if not spec.command or not all(isinstance(part, str) and "\0" not in part for part in spec.command):
            problems.append("the command must be a non-empty list of strings")
        if spec.command and all(isinstance(part, str) for part in spec.command):
            # Check both direct provider launches and the fixed bridge wrapper's provider argv.
            command = tuple(spec.command)  # a list must not skip the wrapper unwrap (D1213)
            if command[:4] == ('/bin/sh', '-c', 'cd /workspace/export && exec "$@"', 'cocolo-reader'):
                command = command[4:]
            if command and Path(command[0]).name in ('codex', 'claude'):
                from .contained_arguments import contained_arguments

                def checked_path(value, option):
                    if option in {'-o', '--output-last-message'} and value == '/tmp/cocolo-last-message.json':
                        return value
                    if not (value == '/workspace' or value.startswith('/workspace/')) or '..' in Path(value).parts:
                        raise ValueError('path outside workspace')
                    return value

                try:
                    contained_arguments(Path(command[0]).name, command[1:], checked_path,
                                        runner=spec.interactive is True)
                except ValueError:
                    problems.append('the provider command contains an owner channel; no child was started')
        workspace = spec.workspace
        if not isinstance(workspace, str) or not os.path.isabs(workspace):
            problems.append("the workspace must be an absolute path")
        elif any(char in workspace for char in ",:\n\0"):
            problems.append("the workspace path must not contain , : or a newline")
        elif os.path.realpath(workspace) != workspace or not os.path.isdir(workspace):
            problems.append("the workspace must be an existing folder named without symlinks")
        profile = spec.seccomp_profile
        if not isinstance(profile, str) or not os.path.isabs(profile) or "," in profile or not os.path.isfile(profile):
            problems.append("the seccomp profile must be an existing file named by an absolute path")
        problems.extend(self._profile_problems(spec))
        from .login_store import WorkspaceRefused, validate_login
        try:
            self._workspace_plan(spec)
            if spec.login is not None:
                validate_login(spec.login, require_writer=True)
                if (spec.login.state_root.resolve() != self.state_root.resolve()
                        or not os.path.samefile(spec.login.state_root, self.state_root)):
                    raise ValueError('the selected login is outside the configured CoCoLo state root')
        except WorkspaceRefused as refused:  # GL-CON-3b/3c: plain, names no host path
            problems.append(str(refused))
        except (ValueError, TypeError, OSError):
            problems.append("the workspace or login path is unsafe or unreadable")
        if spec.network is not None and not _NETWORK.fullmatch(spec.network):
            problems.append("the network must be a plain network name")
        for name, value in dict(spec.environment).items():
            if not _ENV_NAME.fullmatch(str(name)) or not isinstance(value, str) or "\0" in value:
                problems.append(f"environment entry {name!r} is not a plain NAME=value")
        from .login_store import validate_extra_environment
        try:
            validate_extra_environment(spec.environment)
        except ValueError as error:
            problems.append(str(error))
        if "HOME" in dict(spec.environment):
            problems.append("environment entry HOME is set by the profile")
        timeout = spec.timeout_seconds
        if timeout is not None and (type(timeout) is not int or not 0 < timeout <= MAX_TIMEOUT_SECONDS):
            problems.append(f"the timeout must be a whole number of seconds from 1 to {MAX_TIMEOUT_SECONDS}")
        if type(spec.interactive) is not bool or (spec.interactive and (spec.login is not None or spec.stdin_data is not None)):
            problems.append("interactive transport requires separate authentication and no file-fed stdin")
        if spec.stdin_data is not None:
            from .bridge import MAX_STDIN_BYTES
            if type(spec.stdin_data) is not bytes or len(spec.stdin_data) > MAX_STDIN_BYTES:
                problems.append('the container stdin is invalid or too large')
        if not isinstance(spec.limits, ContainerLimits):
            problems.append("the limits must be ContainerLimits")
        else:
            problems.extend(spec.limits.problems())
        return problems

    def _workspace_plan(self, spec):
        from .login_store import workspace_plan
        plan = workspace_plan(spec.workspace, workspace_base=self.workspace_base, state_root=self.state_root)
        if spec.workspace_writable:
            # start_runner's owner-side boundary: record the very plan used for read-only mounts.
            from .git_admission import record_workspace, require_authority
            require_authority(self.state_root)
            record_workspace(self.state_root, plan)
        return plan

    @staticmethod
    def _place(place) -> str:
        root, rel = place
        base = {'workspace': WORKSPACE_TARGET, 'common': GIT_COMMON_TARGET, 'dir': GIT_DIR_TARGET}[root]
        return base + '/' + rel if rel else base

    def _repository_view(self, spec):
        """GL-CON-3c: (read-only binds as (source, target), masked targets, hidden targets, git environment)."""
        if self.workspace_base is None or self.state_root is None:
            # Only a bare argument builder gets here: launch refuses a runtime without both roots before create.
            return [], [], [], {}
        plan = self._workspace_plan(spec)
        binds = [(source, self._place(place if isinstance(place, tuple) else (place, '')))
                 for place, source in plan.binds]
        return (binds, [self._place(place) for place in plan.masks], [self._place(place) for place in plan.hidden],
                {name: self._place(place) for name, place in plan.environment})

    def _profile_problems(self, spec):
        try:
            profile_bytes(spec.seccomp_profile, spec.seccomp_sha256)
        except (OSError, TypeError, ValueError) as error:
            return [str(error)]
        return []

    def create_arguments(self, spec: ContainerSpec, identity: ContainerIdentity) -> list[str]:
        """The hardened profile (spike, PC-1..4). Every option uses the --name=value form."""
        from .child_launch import CHILD_CONTAINMENT_FILE
        from .login_store import child_environment
        limits = spec.limits
        binds, masks, hidden, git_environment = self._repository_view(spec)
        environment = {**child_environment(None if spec.login is None else spec.login.provider, spec.environment),
                       **git_environment}
        uid, gid = CONTAINER_USER
        args = [
            "create", f"--name={identity.name}", "--hostname=cocolo-contained",
            *(f"--label={key}={value}" for key, value in identity.labels.items()),
            *reviewed_start_arguments(spec.image, spec.seccomp_profile, spec.seccomp_sha256),
            f"--tmpfs=/tmp:size={limits.tmpfs_bytes}",
            f"--tmpfs={CONTAINER_HOME}:size={limits.tmpfs_bytes},mode=0700,U",
            f"--env=HOME={CONTAINER_HOME}",
            f"--userns=keep-id:uid={uid},gid={gid}",
            f"--pids-limit={limits.pids}",
            f"--memory={limits.memory_bytes}", f"--memory-swap={limits.memory_bytes}",
            f"--cpu-period={CPU_PERIOD_US}", f"--cpu-quota={limits.cpu_quota_us}",
            f"--network={spec.network or 'none'}",
            f"--volume={spec.workspace}:{WORKSPACE_TARGET}:{'rw' if spec.workspace_writable else 'ro'}",
            f"--volume=/dev/null:{CHILD_CONTAINMENT_FILE}:ro",
            # GL-CON-3c: outside git folders read-only; host-path link files and other worktrees' folders covered.
            *(f"--volume={source}:{target}:ro" for source, target in binds),
            *(f"--volume=/dev/null:{target}:ro" for target in masks),
            *(f"--tmpfs={target}:ro,size={MASK_TMPFS_BYTES},mode=0555" for target in hidden),
            *(["--interactive", "--log-driver=none"] if spec.interactive else []),
            "--stop-signal=SIGTERM",
            *([f"--timeout={spec.timeout_seconds}"] if spec.timeout_seconds is not None else []),
            *(f"--env={name}={value}" for name, value in environment.items()),
            "--entrypoint=" + json.dumps(["/bin/sh", "-c",
                _GATE_SCRIPT if spec.stdin_data is None else _STDIN_GATE_SCRIPT, "cocolo-gate"]),
            spec.image, *spec.command,
        ]
        return args

    # -- launch (CS-1, CS-2)
    def launch(self, spec: ContainerSpec, record: Callable[[ContainerIdentity], None]) -> Launched | Refusal:
        problems = reviewed_image_problems(spec.image)
        if problems:
            return Refusal('invalid_spec', '; '.join(problems))
        if self.unavailable is not None:
            return self.unavailable
        problems = self._spec_problems(spec)
        if problems:
            return Refusal("invalid_spec", "the container request is invalid: " + "; ".join(problems))
        if self.machine_spec is not None:
            refusal = self._machine_refusal()
            if refusal is not None:
                return refusal
        with contextlib.ExitStack() as stack:
            try:
                profile = stack.enter_context(private_seccomp(spec.seccomp_profile, self.state_root))
            except (OSError, ValueError, TypeError) as error:
                return Refusal('invalid_spec', 'the container profile could not be prepared: ' + _first_line(str(error)))
            return self._launch_reviewed(spec, record, profile)

    def _launch_reviewed(self, spec, record, profile):
        identity = self.identity(spec.run_id, spec.kind)
        try:
            # Strict admissions reject unsupported enforcement before the journal's create boundary.
            # No create was possible, so this refusal must not manufacture an uncertain custody hold.
            if spec.deadline_at_ms is not None:
                backstop, note = self._timeout_backstop(spec)
                if not backstop:
                    return Refusal('start_check_failed', 'The independent deadline could not be verified; '
                                   'no task was delivered. ' + note)
            if spec.network is not None:
                refusal = self._network_refusal(spec.network, identity)
                if refusal is not None:
                    return refusal
            try:
                record(identity)
            except Exception as error:  # the caller's store: refuse rather than run unrecorded
                return Refusal("record_failed", "the container's identity could not be recorded, so it was not "
                               f"created: {type(error).__name__}: {_first_line(str(error))}")
            if spec.deadline_at_ms is None:
                backstop, note = self._timeout_backstop(spec)
            try:
                arguments = self.create_arguments(replace(spec, seccomp_profile=profile), identity)
            except (ValueError, OSError) as error:  # e.g. the workspace changed after its check: nothing was created
                from .login_store import WorkspaceRefused
                return Refusal("invalid_spec", "the container request is invalid: " + (
                    str(error) if isinstance(error, WorkspaceRefused)
                    else "its arguments could not be built (the workspace may have changed during the launch)"))
            if not backstop:  # a podman that does not take `--timeout`: the run goes without it (and says so)
                arguments = [argument for argument in arguments if not argument.startswith("--timeout=")]
            if spec.login is not None:
                try:
                    spec.login.writer.claim(identity.name)
                except ValueError as error:
                    return Refusal("invalid_spec", str(error))
                self._login_leases[identity.name] = spec.login.writer
                self._login_kinds[identity.name] = spec.kind
            creating = getattr(record, 'creating', None)
            if creating is not None:
                creating(identity)
            created = self._podman(arguments)
            if created.returncode != 0:
                text = created.stderr.lower()
                if "already in use" in text:
                    return Refusal("name_in_use", f"a container named {identity.name} already exists; it was "
                                   "left alone")
                cleanup = self.stop(identity.name, grace_seconds=0)
                if "image not known" in text or "no such image" in text:
                    return Refusal("image_missing", f"the image {spec.image} is not present (it is never pulled "
                                   "automatically)", cleanup)
                return Refusal("create_failed", "podman could not create the container: "
                               + _first_line(created.stderr), cleanup)
            created_callback = getattr(record, 'created', None)
            if created_callback is not None:
                created_callback(identity, created.stdout.strip())
            # H-N09 fix round 1 (A1): every launch, read-only and runner-write, reads the created container's
            # EFFECTIVE mounts back before it starts and refuses (and removes it) unless they are exactly this launch's
            # approved plan and keep out of the protected folders and the layout's non-child roles.
            refusal = self._effective_mount_refusal(spec, identity)
            if refusal is not None:
                # Fix round 2 (B2): never started either way; when the removal fails the stop result is handed back
                # (not gone), so the launcher keeps the run's custody until a later stop proves it gone.
                cleanup = self.stop(identity.name, grace_seconds=0)
                return Refusal("start_check_failed", "the container was refused before it started because its mounts "
                               "failed the check: " + refusal.message.rstrip(".") + (
                                   "; it was removed." if cleanup.gone else
                                   "; it could not be proven removed, so its slot is held until it is."), cleanup)
            before_start = getattr(record, 'before_start', None)
            if before_start is not None:
                before_start(identity)
            started = self._podman(["start", identity.name])
            if started.returncode != 0:
                return Refusal("start_failed", "podman could not start the container: " + _first_line(started.stderr),
                               self.stop(identity.name, grace_seconds=0))
            if self._profile_problems(replace(spec, seccomp_profile=profile)):
                return Refusal('start_check_failed', 'the private seccomp profile changed',
                               self.stop(identity.name, grace_seconds=0))
            return self._check_and_open(spec, identity, backstop, note, getattr(record, "started", None),
                                        getattr(record, 'observed', None))
        except _Refused as refused:
            return refused.refusal

    def _timeout_backstop(self, spec: ContainerSpec) -> tuple[bool, str]:
        """Decision 49: whether the run's deadline can also be podman's own (`create --timeout`), and the plain
        line that says so, or why not ("" when the spec has no deadline). Both the client and the server it
        talks to must be at least MIN_TIMEOUT_PODMAN_VERSION; a version that cannot be read is not supported."""
        if spec.timeout_seconds is None:
            return False, ""
        try:
            result = self._podman(["version", "--format=json"])
        except _Refused as refused:
            if refused.refusal.reason == "podman_cleanup_failed":  # something it started may still run: a failure
                raise
            return False, ("skipped: podman's version could not be asked, so its --timeout cannot be relied on ("
                           + refused.refusal.reason + ")")
        try:
            document = json.loads(result.stdout) if result.returncode == 0 else None
            found = {side: str(document[side]["Version"]) for side in ("Client", "Server")}
            numbers = {side: _stable_version(text) for side, text in found.items()}
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            return False, ("skipped: podman's client and server versions could not both be read, so its --timeout "
                           "cannot be relied on ("
                           + _first_line(result.stderr if result.returncode else "unreadable answer") + ")")
        old = [f"{side.lower()} {found[side]}" for side, number in numbers.items()
               if number < (*MIN_TIMEOUT_PODMAN_VERSION, 0, 1)]
        if old:
            return False, (f"skipped: podman {', '.join(old)} is older than "
                           f"{'.'.join(map(str, MIN_TIMEOUT_PODMAN_VERSION))}, so --timeout is not relied on")
        return True, "applied (podman " + ", ".join(f"{side.lower()} {text}" for side, text in found.items()) + ")"

    def deadline_problem(self, info, deadline_at_ms, *, identity=None, timeout_seconds=None):
        """Verify enforcement before delivery; only positive loss authorizes live-owner HM-1 cleanup.

        DeadlineUnverifiable holds custody without signalling. A plain string describes positive loss.
        The VM clock is sampled at each check; the request interval bounds its offset. Both the earliest
        possible expiry (for delivery) and latest (for admission) must fit the unchanged wall deadline.
        """
        prefix = 'The independent deadline could not be verified: '
        def uncertain(detail):
            return DeadlineUnverifiable(prefix + detail)
        try:
            if not isinstance(info, dict):
                return uncertain('the container could not be inspected')
            if identity is not None and (info.get('Name') != identity.name or not self._carries(info, identity.labels)):
                return uncertain('the container identity changed')
            cid = info.get('Id')
            state, config = info['State'], info['Config']
            if state.get('Status') != 'running':
                return uncertain('the container is not an established running workload')
            started = datetime.fromisoformat(state['StartedAt'].replace('Z', '+00:00'))
            if started.tzinfo is None or type(deadline_at_ms) is not int:
                return uncertain('the engine start time or admitted deadline is unreadable')
            timeout = config.get('Timeout')
            if timeout is None or (type(timeout) is int and timeout == 0):
                return prefix + 'the effective engine timeout is missing'
            if type(timeout) is not int or not 0 < timeout <= MAX_TIMEOUT_SECONDS:
                return uncertain('the effective engine timeout is unreadable')
            if timeout_seconds is not None and timeout != timeout_seconds:
                return prefix + 'the effective engine timeout is different'
            before_ms = time.time_ns() / 1_000_000
            engine_ms = self.host_files.time_ms()
            now_ms = time.time_ns() / 1_000_000
            offset_low, offset_high = engine_ms - now_ms, engine_ms - before_ms
            if (now_ms < before_ms or not -ENGINE_CLOCK_SKEW_ALLOWANCE_SECONDS * 1000 <= offset_low
                    <= offset_high <= ENGINE_CLOCK_SKEW_ALLOWANCE_SECONDS * 1000):
                return uncertain('engine clock skew exceeds the supported allowance')
            expiry_ms = started.timestamp() * 1000 + timeout * 1000
            if now_ms >= expiry_ms - offset_low:
                return prefix + 'the engine timeout has already expired'
            if now_ms >= expiry_ms - offset_high:
                return uncertain('the engine timeout may already have expired')
            if now_ms >= deadline_at_ms:
                return prefix + 'the admitted deadline has passed'
            if (started.timestamp() * 1000 > engine_ms or expiry_ms - offset_low > deadline_at_ms):
                return uncertain('the engine lifetime exceeds the admitted deadline')
            pid = state.get('ConmonPid')
            if pid is None or pid == 0:
                return prefix + 'the running container monitor is missing'
            if (type(pid) is not int or pid < 0
                    or not isinstance(cid, str) or not re.fullmatch(r'[0-9a-f]{64}', cid)):
                return uncertain('the running container monitor identity is unreadable')
            cmd_path, status_path = f'/proc/{pid}/cmdline', f'/proc/{pid}/status'
            files = self.host_files.read([cmd_path, status_path])
            if files[cmd_path] is None or files[status_path] is None:
                return prefix + 'the container monitor is absent'
            argv = files[cmd_path].rstrip('\0').split('\0')
            status = dict(line.split(':', 1) for line in files[status_path].splitlines() if ':' in line)
            if not argv[0] or not status.get('Name') or not status.get('State'):
                return uncertain('the container monitor evidence is unreadable')
            process_state = status['State'].strip().split(' ', 1)[0]
            if process_state not in ('R', 'S', 'D', 'I', 'T', 't', 'Z', 'X', 'x'):
                return uncertain('the container monitor state is unreadable')
            if (os.path.basename(argv[0]) != 'conmon' or status['Name'].strip() != 'conmon'
                    or process_state in ('T', 't', 'Z', 'X', 'x')):
                return prefix + 'the container monitor is absent, stopped or has a reused pid'
            def values(short, long):
                found = []
                for index, arg in enumerate(argv[1:], 1):
                    if arg in (short, long):
                        found.append(argv[index + 1] if index + 1 < len(argv) else '')
                    elif arg.startswith(long + '='):
                        found.append(arg.split('=', 1)[1])
                return found
            if values('-c', '--cid') != [cid] or values('-T', '--timeout') != [str(timeout)]:
                return prefix + 'the monitor is not bound to this container and timeout'
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError, HostUnreadable):
            return uncertain('the engine or monitor evidence is unreadable')
        return None

    def _network_refusal(self, network: str, identity: ContainerIdentity) -> Refusal | None:
        result = self._podman(["network", "inspect", "--format=json", network])
        if result.returncode != 0:
            return Refusal("network_missing", f"the network {network} does not exist")
        try:
            rows = json.loads(result.stdout)
            internal = rows[0].get("internal") is True and len(rows) == 1
            labels = rows[0].get("labels") or {}
        except (ValueError, IndexError, AttributeError, TypeError, RecursionError):
            internal, labels = False, {}
        if not internal:
            return Refusal("network_not_internal", f"the network {network} is not an internal (per-run) network; "
                           "a container gets no network or an internal one")
        # C4: the per-run network is this run's own, by its labels.
        if (not isinstance(labels, dict) or labels.get(RUN_LABEL) != identity.run_id
                or labels.get(PROJECT_LABEL) != identity.project_id):
            return Refusal("network_not_this_run", f"the network {network} is not this run's own (its "
                           f"{RUN_LABEL} and {PROJECT_LABEL} labels do not name this run); it was not used")
        return None

    def _delivery_deadline_problem(self, spec, identity, container_id):
        fresh = self._inspect(container_id)
        if not isinstance(fresh, dict) or fresh.get('Id') != container_id:
            return 'the container identity changed before task delivery'
        return self.deadline_problem(fresh, spec.deadline_at_ms, identity=identity,
                                     timeout_seconds=spec.timeout_seconds)

    def _check_and_open(self, spec: ContainerSpec, identity: ContainerIdentity, backstop: bool = True,
                        note: str = "", recorded=None, observed=None) -> Launched | Refusal:
        cgroup_path, container_id, checks = "", "", []
        try:
            info = self._inspect(identity.name)
            if info is None:
                problems = ["the container vanished right after it started"]
            else:
                state = info.get('State')
                cgroup_path = state.get('CgroupPath', '') if isinstance(state, dict) else ''
                container_id = info.get('Id')
                valid_id = isinstance(container_id, str) and bool(container_id)
                valid_cgroup = isinstance(cgroup_path, str) and (not cgroup_path or bool(_HOST_PATH.fullmatch(cgroup_path)))
                if not valid_cgroup:
                    cgroup_path = ""
                if observed is not None:
                    observed(container_id if valid_id else '', cgroup_path if valid_cgroup else '')
                if not valid_id or not valid_cgroup:
                    problems = ['the container inspection identity or cgroup was unreadable']
                else:
                    checks, problems = self._start_checks(spec, identity, info, backstop)
            if not problems and spec.deadline_at_ms is not None:
                # Profile probes may have blocked since the first read-back. No task bytes before fresh proof.
                problem = self._delivery_deadline_problem(spec, identity, container_id)
                if problem:
                    problems.append(problem)
            if not problems and recorded is not None:
                try:
                    recorded(container_id, cgroup_path)
                except Exception:
                    problems = ['container custody could not be recorded before delivery']
            if not problems:
                # Every check passed: let the command run.
                if spec.stdin_data is not None:
                    writer = getattr(self.runner, 'write_input', None)
                    if writer is None:
                        problems = ['the container transport cannot deliver stdin']
                    else:
                        # The provider stays behind its gate until its private tmpfs
                        # input file is complete. No owner text enters podman's argv.
                        try:
                            fed = _call_podman(lambda args, timeout: writer(args, timeout, spec.stdin_data),
                                ['exec', '--interactive', container_id, 'python3', '-c', _WRITE_STDIN],
                                self.command_timeout)
                            if fed.returncode != 0:
                                problems = ['the container stdin could not be delivered']
                        except _Refused:
                            problems = ['the container stdin could not be delivered']
            if not problems and spec.deadline_at_ms is not None:
                # Staging stdin can block: verify again before opening the provider gate.
                problem = self._delivery_deadline_problem(spec, identity, container_id)
                if problem:
                    problems.append(problem)
            if not problems:
                opened = self._podman(["exec", container_id, "touch", GATE_FILE])
                if opened.returncode != 0:
                    problems = ["the start gate could not be opened: " + _first_line(opened.stderr)]
        except _Refused as refused:
            problems = [refused.refusal.message]
        if problems:
            cleanup = self.stop(identity.name, grace_seconds=0, cgroup_path=cgroup_path or None)
            return Refusal("start_check_failed", "the container was refused and removed because its start check "
                           "failed: " + "; ".join(problems), cleanup)
        return Launched(identity, container_id, cgroup_path,
                        tuple(checks) + (("timeout backstop", note),) if note else tuple(checks))

    def _planned_mounts(self, spec: ContainerSpec, binds, masks) -> list[tuple[str, str, bool]]:
        """The approved launch's bind mounts as podman reports them: (source, target, writable). Merge of U17a (no
        login mount, GL-CON-11) and U17g (read-only containment marker, OD-4): the credential-free workspace, the
        marker, the read-only git view and its masks; a login mount is never expected."""
        from .child_launch import CHILD_CONTAINMENT_FILE
        return ([(spec.workspace, WORKSPACE_TARGET, bool(spec.workspace_writable)),
                 ("/dev/null", CHILD_CONTAINMENT_FILE, False)]
                + [(source, target, False) for source, target in binds]
                + [("/dev/null", target, False) for target in masks])

    def _child_mount_guard(self) -> tuple[str, tuple[str, ...]]:
        """Machine share on Darwin; configured/runtime/scratch base on Linux.

        Preparation uses this same resolver and trusted launch_config. Unknown
        Mac machines refuse; protected scratch/state and other share roles are
        never child mounts. Resolution errors fail the effective mount check.
        """
        root = contained_share_root(self)
        layout = share_layout(root)
        return layout.root, (*protected_roots(self.state_root), layout.egress, layout.login_staging)

    def _effective_mount_refusal(self, spec: ContainerSpec, identity: ContainerIdentity) -> Refusal | None:
        """H-N09 fix round 1 (A1): the created (not started) container's effective mounts (podman inspect) against
        the exact approved plan (`_planned_mounts`, built again now), the protected folders and the layout's roles. An
        unreadable inspection, unknown protected folders or a plan that cannot be built again refuse."""
        incomplete = Refusal(*GUEST_INCOMPLETE)
        try:
            info = self._inspect(identity.name)
            binds, masks, _hidden, _environment = self._repository_view(spec)
            intended = self._planned_mounts(spec, binds, masks)
            root, guarded = self._child_mount_guard()
        except _Refused as refused:
            return refused.refusal
        except (ValueError, OSError, TypeError):
            return incomplete
        if not isinstance(info, dict):
            return incomplete
        mounts = info.get("Mounts")
        writable = (WORKSPACE_TARGET,) if spec.workspace_writable else ()
        # Fix round 2 (B4): on a machine, the approved layout of its shared root, so every planned source must lie
        # inside a child share role (workspaces, bridge inputs); off a Mac (no machine) the protected roots guard.
        layout = share_layout(root) if self.machine_spec is not None else None
        refusal = engine_mount_refusal(layout, mounts, guarded, writable, intended=intended)
        if refusal is not None:
            return refusal
        for source, _target, _rw in intended:
            if source != "/dev/null" and _is_or_above(source, root):
                return Refusal("mount_outside_layout", "A container mount is CoCoLo's shared folder or a folder "
                               "above it; nothing was started.")
        return None

    def _start_checks(self, spec: ContainerSpec, identity: ContainerIdentity,
                      info: Mapping, backstop: bool = True) -> tuple[list[tuple[str, str]], list[str]]:
        checks: list[tuple[str, str]] = []
        from .login_store import child_environment
        try:
            binds, masks, hidden, git_environment = self._repository_view(spec)
        except (ValueError, OSError):
            return checks, ["the workspace changed during the start (its repository layout is checked again)"]
        environment = {'HOME': CONTAINER_HOME,
                       **child_environment(None if spec.login is None else spec.login.provider, spec.environment),
                       **git_environment}
        problems: list[str] = (self._profile_problems(spec) + reviewed_image_problems(spec.image)
                               + effective_start_problems(info, environment))

        def expect(label: str, found: str | None, wanted: str) -> None:
            checks.append((label, "" if found is None else found))
            if found != wanted:
                problems.append(f"{label} is {found if found is not None else 'missing'}, expected {wanted}")

        if spec.deadline_at_ms is not None:
            problem = self.deadline_problem(info, spec.deadline_at_ms, identity=identity,
                                            timeout_seconds=spec.timeout_seconds)
            if problem:
                problems.append(problem)
        state = info.get("State") or {}
        host = info.get("HostConfig") or {}
        if state.get("Status") != "running":
            problems.append(f"the container is {state.get('Status') or 'in an unknown state'}, not running")
            return checks, problems
        cgroup_path, pid = state.get("CgroupPath") or "", state.get("Pid")
        # Configured values (from podman): read-only root, the one mount, the network, the deadline.
        if spec.timeout_seconds is not None and backstop:
            reported = (info.get("Config") or {}).get("Timeout")
            expect("timeout", str(reported) if type(reported) is int else None, str(spec.timeout_seconds))
        if host.get("ReadonlyRootfs") is not True:
            problems.append("the root filesystem is not read-only")
        mounts = [(m.get("Source"), m.get("Destination"), m.get("RW")) for m in info.get("Mounts") or []]
        # GL-CON-3c / GL-CON-11: the same mounts as a multiset (podman need not keep their order; duplicates still count)
        differ = sorted(mounts, key=repr) != sorted(self._planned_mounts(spec, binds, masks), key=repr)
        if differ:
            problems.append("the mounts differ from the credential-free workspace and read-only git view")
        networks = sorted((info.get("NetworkSettings") or {}).get("Networks") or {})
        if spec.network is None:
            if host.get("NetworkMode") != "none" or networks not in ([], ["none"]):
                problems.append(f"the network mode is {host.get('NetworkMode')} {networks}, expected none")
        elif networks != [spec.network]:
            problems.append(f"the networks are {networks}, expected [{spec.network}]")
        # Effective values (from the kernel, on the podman host).
        if not cgroup_path or type(pid) is not int or pid <= 0:
            problems.append("podman did not report the container's cgroup and process")
            return checks, problems
        limits = spec.limits
        status_path, membership_path = f"/proc/{pid}/status", f"/proc/{pid}/cgroup"
        try:
            process = self.host_files.read([status_path, membership_path])
            # The first process may sit in a child of the container's cgroup (crun's "container"
            # leaf under the systemd scope): every level from the container's cgroup down to it
            # limits it, so the effective value is the tightest one on that path.
            membership = (process.get(membership_path) or "").strip()
            own = membership[len("0::"):] if membership.startswith("0::") and "\n" not in membership else ""
            if own != cgroup_path and not own.startswith(cgroup_path.rstrip("/") + "/"):
                problems.append(f"the container's first process is not inside its cgroup {cgroup_path}")
                return checks, problems
            parts = [part for part in own[len(cgroup_path):].split("/") if part]
            levels = [cgroup_path] + [cgroup_path.rstrip("/") + "/" + "/".join(parts[:depth])
                                      for depth in range(1, len(parts) + 1)]
            names = ("pids.max", "memory.max", "memory.swap.max", "cpu.max")
            files = self.host_files.read([f"/sys/fs/cgroup{level}/{name}" for level in levels for name in names])
        except HostUnreadable as error:
            problems.append(f"the effective limits could not be read: {error}")
            return checks, problems
        values = {name: _tightest([files.get(f"/sys/fs/cgroup{level}/{name}") for level in levels],
                                  cpu=name == "cpu.max") for name in names}
        expect("pids.max", values["pids.max"], str(limits.pids))
        expect("memory.max", values["memory.max"], str(limits.memory_bytes))
        expect("memory.swap.max", values["memory.swap.max"], "0")
        expect("cpu.max", values["cpu.max"], f"{limits.cpu_quota_us} {CPU_PERIOD_US}")
        status = {}
        for line in (process.get(status_path) or "").splitlines():
            key, _, value = line.partition(":")
            status[key.strip()] = value.strip()
        for key in ("CapPrm", "CapEff", "CapBnd"):
            expect(key, status.get(key), _ZERO_CAPS)
        expect("NoNewPrivs", status.get("NoNewPrivs"), "1")
        expect("Seccomp", status.get("Seccomp"), "2")
        # Decision 464: observe BOTH actual mounts before releasing any client command.
        # GL-CON-3c: the tmpfs folders that hide other worktrees are observed the same way.
        probe = TMPFS_PROBE if not hidden else TMPFS_PROBE.replace(
            f"('/tmp', '{CONTAINER_HOME}')", repr(("/tmp", CONTAINER_HOME, *hidden)))
        probe = probe.replace("readonly_paths = ()", "readonly_paths = " + repr(tuple(hidden)))
        result = self._podman(["exec", identity.name, "python3", "-I", "-S", "-c", probe])
        try:
            observed = json.loads(result.stdout) if result.returncode == 0 else None
            for target, size in (("/tmp", limits.tmpfs_bytes), (CONTAINER_HOME, limits.tmpfs_bytes),
                                 *((target, MASK_TMPFS_BYTES) for target in hidden)):
                value = observed.get(target) if isinstance(observed, dict) else None
                found = (f"{value[0]} {value[1]}" if isinstance(value, list)
                         and len(value) == (3 if target in hidden else 2)
                         and isinstance(value[0], str) and type(value[1]) is int else None)
                expect("tmpfs " + target, found, f"tmpfs {size}")
                if target in hidden and (not isinstance(value, list) or len(value) != 3 or value[2] is not True):
                    problems.append("a repository tmpfs mask is not read-only")
        except (ValueError, TypeError, RecursionError):
            problems.append("the tmpfs mount type and capacity could not be read")
        # Nested user namespaces must be denied by the kernel, inside the container.
        result = self._podman(["exec", identity.name, "unshare", "-Ur", "true"])
        if result.returncode == 0:
            verdict = "allowed"
        elif "operation not permitted" in (result.stderr + result.stdout).lower() and result.returncode not in (
                125, 126, 127):
            verdict = "denied"
        else:
            verdict = "not checked (" + _first_line(result.stderr) + ")"
        expect("nested user namespace", verdict, "denied")
        return checks, problems

    # -- gone (CS-4)
    def gone(self, ref: str, *, cgroup_path: str | None = None) -> GoneState:
        try:
            return self._gone_state(ref, cgroup_path)
        except _Refused as refused:
            return GoneState("unknown", refused.refusal.message, refused.refusal)
        except ProcessCleanupError as error:
            refusal = Refusal("podman_cleanup_failed", str(error))
            return GoneState("unknown", refusal.message, refusal)

    def _read_host(self, paths: Sequence[str], budget: _Budget | None) -> dict[str, str | None]:
        """The podman host's files; on a podman machine (a command of its own) within a stop's deadline."""
        if budget is None or not isinstance(self.host_files, MachineHostFiles):
            return self.host_files.read(paths)
        room = budget.left() - REAP_SECONDS
        if room <= 0:
            raise _DeadlineHit("no time was left to read the podman host's files")
        return self.host_files.read(paths, timeout=room)

    def _gone_state(self, ref: str, cgroup_path: str | None, budget: _Budget | None = None) -> GoneState:
        info = self._inspect(ref, budget)
        if info is not None:
            status = str((info.get("State") or {}).get("Status") or "unknown")
            if status in _RUNNING_STATES or status not in ("exited", "stopped", "created", "configured"):
                return GoneState("present", f"the container is {status}")
            if not cgroup_path:
                return GoneState("unknown", f"the container is {status} but its cgroup was not recorded")
        elif not cgroup_path:
            return GoneState("gone", "the container no longer exists")
        events_path = f"/sys/fs/cgroup{cgroup_path}/cgroup.events"
        try:
            events = self._read_host([events_path], budget)[events_path]
        except HostUnreadable as error:
            return GoneState("unknown", f"its cgroup could not be read: {error}")
        where = "the container no longer exists" if info is None else "the container has exited"
        if events is None:
            return GoneState("gone", f"{where} and its cgroup is gone")
        fields = dict(line.split(" ", 1) for line in events.splitlines() if " " in line)
        if fields.get("populated", "").strip() == "0":
            return GoneState("gone", f"{where} and its cgroup reports populated 0")
        if fields.get("populated", "").strip() == "1":
            return GoneState("present", f"{where} but its cgroup still reports populated 1")
        return GoneState("unknown", "its cgroup's events could not be understood")

    # -- stop (CS-3, CS-4)
    def stop(self, ref: str, *, grace_seconds: int = DEFAULT_GRACE_SECONDS,
             gone_timeout: float = DEFAULT_GONE_TIMEOUT_SECONDS, cgroup_path: str | None = None,
             labels: Mapping[str, str] | None = None, deadline: float | None = None) -> StopResult:
        """Stop and remove the container; with `labels`, only one that carries every one of them (C4).

        Decision 49: `deadline` is the stop's ONE absolute deadline, on this runtime's clock (`monotonic`): every
        command, wait and reap of the stop is charged to it, and a stop that runs out of it answers "deadline".
        None: the stop gives itself the grace, the gone timeout and four commands' worth of time."""
        if deadline is None:
            deadline = self.monotonic() + (grace_seconds if type(grace_seconds) is int else 0) + gone_timeout \
                + 4 * self.command_timeout
        budget = _Budget(deadline, self.monotonic)
        try:
            result = self._stop(ref, grace_seconds, gone_timeout, cgroup_path, labels, budget)
        except _Refused as refused:
            return StopResult("refused", refused.refusal.message + "; the container is not known to be gone",
                              refusal=refused.refusal)
        except ProcessCleanupError as error:
            refusal = Refusal("podman_cleanup_failed", str(error))
            return StopResult("refused", refusal.message + "; the container is not known to be gone",
                              refusal=refusal)
        except _DeadlineHit as hit:
            return StopResult("deadline", f"the stop's time ran out before the container was proven gone ({hit}); "
                              "hold its slot and tell the owner")
        if result.gone and self._login_custody_closed(ref, labels):
            # S26 review r1: the death proof is fixed first. Login custody work after it can only add a note; an
            # unsafe or racing lock file never turns "gone" into an exception or a failed stop.
            problems = []
            # U4 fix round 1 M2: the lease leaves the map only once it is finished; a failed finish keeps it here, so
            # `finish_login_lease` can retry it after a fresh death proof.
            lease = self._login_leases.get(ref)
            try:
                if lease is not None:
                    lease.finish(gone=True)
                    self._forget_lease(ref, lease)
            except Exception as error:
                problems.append(f"its login lease could not be finished ({type(error).__name__}); it stays held")
            try:
                skipped = self.recover_login(ref)
            except Exception as error:
                from .login_store import ReconcileNoteError
                if isinstance(error, ReconcileNoteError):
                    problems.append(str(error))
                else:
                    problems.append(f"login marker recovery failed ({type(error).__name__}); its login stays refused")
            else:
                if skipped:
                    problems.append(f"{len(skipped)} unsafe or unreadable login lock file(s) were skipped")
            if problems:
                result = replace(result, detail=result.detail + "; " + "; ".join(problems))
        return result

    def _login_custody_closed(self, ref, labels=None):
        kind = self._login_kinds.get(ref, (labels or {}).get(KIND_LABEL))
        guard = getattr(self, "custody_guard", None)
        return kind == RUN_KIND or (guard is not None and guard(ref))

    def finish_login_lease(self, ref: str, *, cgroup_path: str | None = None,
                           labels: Mapping[str, str] | None = None) -> bool:
        """GL-CUS-8 (BLK-12): finish the login lease this runtime holds for container `ref` once the OS proves it gone,
        when another runtime (HM-1's) stopped it. True: finished now. False: none held here, or not proven gone (the
        lease is kept: custody until death proof). U4 fix round 1 M2: the lease stays held here until its finish
        succeeds; a finish that raises leaves it held (the error goes to the caller), so a retry with a fresh death
        proof can finish it."""
        # A read-only run never records host helpers. Its probe may deliberately remove
        # the journal before HM-1 stops it. Missing runner evidence remains unknown.
        if not self._login_custody_closed(ref, labels):
            return False
        if ref not in self._login_leases or not self.gone(ref, cgroup_path=cgroup_path).gone:
            return False
        lease = self._login_leases.get(ref)
        if lease is None:
            return False
        lease.finish(gone=True)
        self._forget_lease(ref, lease)
        return True

    def _forget_lease(self, ref: str, lease) -> None:
        """Drop a finished lease from the map, only if it is still that lease (never a newer one under the name)."""
        if self._login_leases.get(ref) is lease:
            del self._login_leases[ref]
            self._login_kinds.pop(ref, None)

    def recover_login(self, ref):
        """After OS death proof, recover the matching dead writer; never clear an unbound legacy marker. The lock
        files skipped as unsafe or unreadable (a tuple of names; empty when none)."""
        if (self.login_recovery and self.state_root is not None
                and (self.state_root / 'login-locks').is_dir()):
            from .login_store import LoginStore
            return LoginStore(self.state_root).recover_container(ref)
        return ()

    def _stop(self, ref: str, grace_seconds: int, gone_timeout: float, cgroup_path: str | None,
              labels: Mapping[str, str] | None, budget: _Budget) -> StopResult:
        if type(grace_seconds) is not int or grace_seconds < 0:
            raise ValueError("grace_seconds must be a whole number of seconds, 0 or more")
        if cgroup_path is not None and not _HOST_PATH.fullmatch(cgroup_path):
            raise ValueError("cgroup_path is not a cgroup path")
        info = self._inspect(ref, budget)
        exit_code = None
        removal_error = None
        if info is not None and labels is not None and not self._carries(info, labels):
            return StopResult("stop_failed", f"a container named {ref} exists but its labels are not this run's; it "
                              "was left alone. Hold its slot and tell the owner")
        if info is not None:
            state = info.get("State") or {}
            inspected_cgroup = state.get("CgroupPath")
            if not isinstance(inspected_cgroup, str) or not _HOST_PATH.fullmatch(inspected_cgroup):
                inspected_cgroup = None
            cgroup_path = cgroup_path or inspected_cgroup
            if state.get("Status") in _RUNNING_STATES:
                # SIGTERM to the first process, the grace, then SIGKILL to every process in the container. The
                # grace is what the time left allows once the margin for the kill, the removal and asking the
                # OS is kept back (CS-4), whole seconds.
                grace = min(grace_seconds, max(0, int(budget.left() - STOP_GRACE_MARGIN_SECONDS)))
                self._podman(["stop", f"--time={grace}", ref], timeout=grace + self.command_timeout, budget=budget)
            after = self._inspect(ref, budget)
            if after is not None:
                code = (after.get("State") or {}).get("ExitCode")
                exit_code = code if type(code) is int else None
                removal_error = self._remove(ref, budget) or removal_error
        end = min(self.monotonic() + gone_timeout, budget.deadline)
        while True:
            state = self._gone_state(ref, cgroup_path, budget)
            if state.gone:
                return StopResult("gone", state.detail, exit_code)
            if self.monotonic() >= end:
                if budget.left() <= 0:
                    raise _DeadlineHit(state.detail)
                return StopResult("stop_failed", f"not gone {gone_timeout:g} s after the kill: {state.detail}"
                                  + (f"; podman rm said: {removal_error}" if removal_error else "")
                                  + "; hold its slot and tell the owner", exit_code)
            self.sleep(max(0.0, min(self.poll_seconds, budget.left())))
            again = self._inspect(ref, budget)
            if again is not None:
                if labels is not None and not self._carries(again, labels):
                    return StopResult("stop_failed", f"a container named {ref} that is not this run's appeared; it "
                                      "was left alone. Hold its slot and tell the owner", exit_code)
                removal_error = self._remove(ref, budget) or removal_error

    @staticmethod
    def _carries(info: Mapping, labels: Mapping[str, str]) -> bool:
        found = (info.get("Config") or {}).get("Labels")
        return isinstance(found, dict) and all(found.get(name) == value for name, value in labels.items())

    def interactive_attach_arguments(self, ref: str) -> list[str]:
        """U10: stdin/stdout attach, never logs-follow; the client retains its machine binding."""
        if not isinstance(self.runner, SubprocessPodman) or not isinstance(ref, str) or not _ID.fullmatch(ref):
            raise ValueError("interactive attachment needs a fixed podman client and container identity")
        return [self.runner.path(), *self.runner.global_args, "attach", "--sig-proxy=false", ref]

    def attach_arguments(self, ref: str) -> list[str]:
        """C2: a local command that streams the container's output (`podman logs --follow`, from its
        start, so nothing written before it began is lost) and then exits with the container's exit
        code (`podman wait`), or 125 when either cannot be read. Only for the subprocess runner."""
        if not isinstance(self.runner, SubprocessPodman):
            raise ValueError("attaching needs the podman client at a fixed path")
        if not isinstance(ref, str) or not _ID.fullmatch(ref):
            raise ValueError("the container reference is not a plain name")
        return ["/bin/sh", "-c", _ATTACH_SCRIPT, "cocolo-attach", self.runner.path(), ref, *self.runner.global_args]

    def _remove(self, ref: str, budget: _Budget | None = None) -> str | None:
        """Kill whatever is left in the container and remove it; podman's own words when it said it could not."""
        result = self._podman(["rm", "--force", "--time=0", ref], budget=budget)
        if result.returncode != 0 and not any(mark in result.stderr.lower() for mark in _NO_SUCH_CONTAINER):
            return _first_line(result.stderr)
        return None

    # -- health monitor check 1 (CS-5), and C4's recovery listing
    def list_project(self) -> list[dict] | Refusal:
        """Every container carrying this project's label (`podman ps --all`), or a Refusal (podman unusable)."""
        rows = _listing(self.runner, f"{PROJECT_LABEL}={self.project_id}", self.command_timeout)
        if isinstance(rows, Refusal):
            return rows
        return [row for row in rows if row["Labels"].get(PROJECT_LABEL) == self.project_id]

    def sweep_orphans(self, live_run_ids: Iterable[str] | Mapping[str, tuple[str, str]], *,
                      grace_seconds: int = DEFAULT_GRACE_SECONDS,
                      gone_timeout: float = DEFAULT_GONE_TIMEOUT_SECONDS) -> SweepReport:
        rows = self.list_project()
        if isinstance(rows, Refusal):
            return SweepReport(refusal=rows)
        return self.stop_orphans(rows, live_run_ids, grace_seconds=grace_seconds, gone_timeout=gone_timeout)

    def stop_orphans(self, rows: Sequence[Mapping], live_run_ids: Iterable[str] | Mapping[str, tuple[str, str]], *,
                     grace_seconds: int = DEFAULT_GRACE_SECONDS,
                     gone_timeout: float = DEFAULT_GONE_TIMEOUT_SECONDS) -> SweepReport:
        """Stop each listed container of this project (run or runner kind) whose run id is not live; report every one.

        GL-CUS-3: every row is decided by the one orphan table (`orphan_outcome`): a live intent is kept; a hold
        (ambiguous identity, or `live_run_ids` None: an unreadable live set) is reported `skipped` and left alone;
        a stop is the common labelled one (the row's project, run and kind labels), its answer reported. A graded live
        set (HM-1's, {run id: (verdict, reason)}) is kept as it is; an intent graded uncertain is reported `held`."""
        live = None if live_run_ids is None else (
            dict(live_run_ids) if isinstance(live_run_ids, Mapping) else set(live_run_ids))
        entries: list[SweepEntry] = []
        kept = 0
        for row in rows:
            decision = orphan_outcome(row, live, project_id=self.project_id, expected_name=self.expected_name)
            if decision is None:
                continue  # not this project's: never touched
            if decision.outcome == ORPHAN_LEAVE_RUNNING:
                kept += 1
                continue
            if decision.outcome != ORPHAN_STOP:
                entries.append(SweepEntry(decision.run_id, decision.name, decision.container_id,
                                          "held" if decision.uncertain_intent else "skipped", decision.detail))
                continue
            result = self.stop(decision.container_id, grace_seconds=grace_seconds, gone_timeout=gone_timeout,
                               labels={PROJECT_LABEL: self.project_id, RUN_LABEL: decision.run_id,
                                       KIND_LABEL: decision.kind})
            outcome = {"gone": "removed"}.get(result.outcome, result.outcome)
            entries.append(SweepEntry(decision.run_id, decision.name, decision.container_id, outcome,
                                      f"{decision.detail}: {result.detail}"))
        return SweepReport(tuple(entries), kept)
