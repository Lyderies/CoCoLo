"""A run's own internal podman network, whose only way out is COCOLO's allowlist proxy.

Owner decision 2026-11-21 (PLAN-0.4.0.md, "Containment decided"): each run has "a per-run network
allowing only its provider". Evidence: RESEARCH-0.4.0-podman-spike.md PC-3 (the default rootless
network reaches the internet and the Mac's loopback; an --internal network plus an allowlist
CONNECT proxy allowed only the providers; children on one internal network reach each other, so
one network per run; both clients honour HTTPS_PROXY; the proxy log is the record).

Requirements:
- CN-1 A run's network is created `--internal --disable-dns` with the labels `cocolo.run`,
  `cocolo.project`, `cocolo.role=run-network` and `cocolo.provider`, named from the project and
  run id, and never shared: a second request for a run whose network exists is refused. It is
  removed when the run is gone (`release_run`: the proxy leaves it first, so the run is cut off
  even when a container still holds the network, which is then kept and reported "in_use"), and by
  the health monitor's sweep (`sweep_networks`) when its run is not live. `network rm` is never
  forced (that would remove containers).
- CN-2 One proxy container per project (`egress_proxy.py`, run isolated with `python3 -I -c`) on
  the project's own egress network, hardened (read-only root, cap-drop ALL, no-new-privileges,
  keep-id user, pids/memory/cpu limits, only the records folder mounted, never pulled), connected
  to every run network of the project. Its policy, derived from podman's own labels (the run
  networks the proxy is connected to), gives each run its provider's hosts only (PROVIDER_HOSTS).
  The proxy carries `cocolo.proxy=<project>`, never `cocolo.project`, so the container sweep
  never sees it.
- CN-3 `records()` reads the proxy's record (egress_proxy.read_records).
- CN-4 `client_spec` gives a client's ContainerSpec its own network and the proxy variables
  (HTTPS_PROXY, HTTP_PROXY, NO_PROXY and their lower-case forms); a caller's own *_PROXY variable,
  another run's network or no network is refused. Commands-only runs do not use it and keep
  `--network none` (container_runtime's default).
- CN-5 Fail closed: no proxy, no network. A run network is handed out only after the proxy
  answers on its port, is connected to that network, and has confirmed (by digest) the policy
  naming it; any failure undoes what was made and refuses plainly. A network that came out not
  internal or with DNS is removed and refused. Nothing ever falls back to podman's default
  network: a child's only path out is the proxy, so when the proxy is down the child reaches
  nothing. Every operation answers a plain Refusal when podman is missing, hangs or is stopped.
- CN-6 (S20 LOW-C, S26 GL-CON-2) Proxy trust is never a label. A create Id, name and full create-time
  configuration are inspected and recorded with matching labels in the owner-only state folder before start. Every exec requires the same recorded engine Id and
  hardened read-back: exact labels, image, command, root, capabilities (including CapDrop), security options, resource
  limits, tmpfs, mount and namespace modes, Init, Env and only this project's egress/run networks. Missing fields
  refuse. Operations use that Id, never the reusable container name. Only a record plus labels matching its saved
  digest authorize removal, independently of the current command digest. Unproven ownership refuses and leaves the
  container alone; failed hardened read-back on an owned proxy records and logs an owner alert before replacement. A private per-proxy OS lock serializes lifecycle operations.
  The reviewed seccomp profile is supplied at create, but inspect omits its effective identity: U19's live
  `proxy-read-back` probe must verify the applied profile and kernel enforcement before U21 opens the gate.

The caller's duties (not done here): call `release_run` after the run's container is gone, keep
`sweep_networks`'s live set as complete as the container sweep's, run `ensure_proxy` from the
health monitor (a stopped proxy is replaced and reconnected), and keep the records folder
owner-only.

Standard library only.
"""

from __future__ import annotations

from .installed_catalogue import ProviderPolicies

import dataclasses
import contextlib
from dataclasses import dataclass
import hashlib
import fcntl
import functools
import logging
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
from typing import Callable, Iterable, Sequence

from . import egress_proxy, container_runtime as cr
from .container_runtime import (
    CONTAINER_USER, CPU_PERIOD_US, PODMAN_PATHS, PROJECT_LABEL, RUN_LABEL, ContainerSpec, PodmanResult, PodmanRunner,
    Refusal, SubprocessPodman, bind_to_machine,
)

ROLE_LABEL = "cocolo.role"
PROVIDER_LABEL = "cocolo.provider"
PROXY_LABEL = "cocolo.proxy"
DIGEST_LABEL = "cocolo.proxy.digest"
RUN_ROLE = "run-network"
EGRESS_ROLE = "egress"
PROXY_ROLE = "egress-proxy"
DEFAULT_NAME_PREFIX = "cocolo-"
# Each provider's hosts (spike PC-3: unauthenticated Claude contacted only api.anthropic.com;
# Codex used chatgpt.com and auth.openai.com, and api.openai.com was denied without harm).
PROVIDER_HOSTS = ProviderPolicies()
NO_PROXY = "localhost,127.0.0.1,::1"
PROXY_PIDS = 1024  # threads count: two per open tunnel, at most 256 tunnels
PROXY_MEMORY_BYTES = 256 * 1024 * 1024
PROXY_TMPFS_BYTES = 16 * 1024 * 1024
# S20 LOW-C (GL-CON-2): the host's own record of the proxy container CoCoLo created and read back, in the
# owner-only state folder (never mounted into any container). Labels are written by whoever creates a container,
# so they are never trust on their own.
PROXY_RECORD_FOLDER = "egress-proxies"
PROXY_RECORD_VERSION = 1
PROXY_RECORD_MAX_BYTES = 4096
PROXY_ENTRYPOINT = "python3"
DEFAULT_COMMAND_TIMEOUT_SECONDS = 30.0
DEFAULT_READY_TIMEOUT_SECONDS = 10.0

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,127}")
_PREFIX = re.compile(r"[a-z][a-z0-9-]{0,30}-")
_IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,511}")
_UNREACHABLE_MARKS = ("cannot connect to podman", "unable to connect to podman")
_NOT_FOUND = ("not found", "no such network", "unable to find network")
_NO_SUCH_CONTAINER = ("no such container", "no container with name or id")
_IN_USE = ("being used", "associated containers", "in use")
_CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
# Exact supported inspect representation. Other engine versions fail closed pending U19 evidence.
_NAMESPACE_MODES = {"NetworkMode": "bridge", "PidMode": "private", "IpcMode": "shareable", "UTSMode": "private"}
# D1659/D1667 (Podman 6.1.0 client / 6.1.4 server; real controls d1667-controls). Two namespaces need their own rule:
# - User namespace: the reviewed proxy is created with `--userns=keep-id:uid=..,gid=..`, a user namespace of its own.
#   Podman 6.1 reports it "private" (earlier engines, and a created container, may report ""); once the proxy is running
#   only "private" is accepted. host / container: / ns: and every other value are refused in both states. No rootless
#   engine knowledge is used: "" is never trusted for a started proxy.
# - Cgroup namespace: Podman 6.1 never reports HostConfig.CgroupnsMode. HostConfig.CgroupMode is the faithful report
#   ("host" or "private", checked against the kernel namespace inodes in the D1667 controls) and must be exactly
#   "private". A CgroupnsMode that IS reported must also be "private" (earlier engines).
_USERNS_BEFORE_START = ("", "private")
_USERNS_STARTED = ("private",)
# The capabilities Podman grants a container by default (containers.conf default_capabilities, Podman 6.1). With
# `--cap-add` empty, dropping all of them leaves the container no capability, exactly what `--cap-drop=ALL` means;
# Podman 6.1 reports the explicit list in HostConfig.CapDrop instead of "ALL". A reported list is accepted as
# "drops everything" only when it is ["ALL"] or contains every one of these (a superset is stricter, never weaker);
# a list missing any one of them leaves that capability granted and is refused.
PODMAN_DEFAULT_CAPABILITIES = frozenset({
    "CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_FOWNER", "CAP_FSETID", "CAP_KILL", "CAP_NET_BIND_SERVICE",
    "CAP_SETFCAP", "CAP_SETGID", "CAP_SETPCAP", "CAP_SETUID", "CAP_SYS_CHROOT"})
_CAPABILITY = re.compile(r"CAP_[A-Z0-9_]{1,40}")
_PRIVATE_PROFILE = re.compile(r"start-[A-Za-z0-9_]{1,32}")


def _drops_every_capability(host: dict) -> bool:
    dropped = host.get("CapDrop")
    if not isinstance(dropped, list) or any(not isinstance(item, str) for item in dropped):
        return False
    return dropped == ["ALL"] or (all(_CAPABILITY.fullmatch(item) for item in dropped)
                                   and PODMAN_DEFAULT_CAPABILITIES <= set(dropped))


# ------------------------------------------------------------------------------------------------
# Values
# ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RunNetwork:
    run_id: str
    name: str
    provider: str
    subnet: str
    proxy_address: str
    allow: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return True

    @property
    def proxy_url(self) -> str:
        return f"http://{self.proxy_address}:{egress_proxy.PROXY_PORT}"

    @property
    def environment(self) -> dict[str, str]:
        url = self.proxy_url
        return {"HTTPS_PROXY": url, "https_proxy": url, "HTTP_PROXY": url, "http_proxy": url,
                "NO_PROXY": NO_PROXY, "no_proxy": NO_PROXY}


@dataclass(frozen=True)
class ProxyReady:
    name: str
    egress_network: str
    connected: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return True


@dataclass(frozen=True)
class NetworkRelease:
    """outcome: "removed", "absent", "in_use" (a container still holds it: kept, cut off),
    "skipped" (not this run's network: left alone) or "refused" (podman unusable)."""

    run_id: str
    name: str
    outcome: str
    detail: str
    refusal: Refusal | None = None


@dataclass(frozen=True)
class NetworkSweepEntry:
    run_id: str
    name: str
    outcome: str
    detail: str


@dataclass(frozen=True)
class NetworkSweep:
    entries: tuple[NetworkSweepEntry, ...] = ()
    kept: int = 0
    refusal: Refusal | None = None


class _Refused(Exception):
    def __init__(self, refusal: Refusal):
        super().__init__(refusal.message)
        self.refusal = refusal


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:300]
    return "no message"


def _has(text: str, marks: Iterable[str]) -> bool:
    lowered = (text or "").lower()
    return any(mark in lowered for mark in marks)


def _serialized_proxy(method):
    """Hold the cross-process reservation through the entire operation, including undo and policy."""
    @functools.wraps(method)
    def locked(self, *args, **kwargs):
        if method.__name__ in ("ensure_proxy", "prepare_run"):
            problems = cr.reviewed_image_problems(self.image)
            if problems:
                return Refusal("invalid_spec", "; ".join(problems))
        try:
            with self._proxy_lock():
                return method(self, *args, **kwargs)
        except _Refused as refused:
            if method.__name__ in ("stop_proxy", "release_run"):
                run_id = args[0] if args else kwargs.get("run_id", "")
                return NetworkRelease(run_id, self.proxy_name, "refused", refused.refusal.message, refused.refusal)
            return refused.refusal
    locked.__wrapped__ = method
    return locked


# ------------------------------------------------------------------------------------------------
# Launch (CN-4)
# ------------------------------------------------------------------------------------------------

def private_engine_profile_root():
    """Private engine inputs outside the state root; never mounted into any container."""
    import tempfile
    from .login_store import _private_directory
    root = Path(tempfile.gettempdir()).resolve() / f'cocolo-engine-profiles-{os.getuid()}'
    _private_directory(root, create=True)
    return root


def client_spec(spec: ContainerSpec, network: RunNetwork, *, trust=None) -> ContainerSpec:
    """A client's spec on its own run network with the proxy variables; anything else is refused."""
    if not isinstance(network, RunNetwork):
        raise ValueError("a client run needs its own run network from prepare_run; it never gets another one")
    if spec.run_id != network.run_id:
        raise ValueError(f"the network {network.name} belongs to run {network.run_id}, not {spec.run_id}")
    if spec.network not in (None, network.name):
        raise ValueError(f"the spec already names the network {spec.network}; a client gets only its own")
    environment = dict(spec.environment)
    own = sorted(name for name in environment if str(name).upper().endswith("PROXY"))
    if own:
        raise ValueError("the proxy variables are set by COCOLO, not the caller: " + ", ".join(own))
    environment.update(network.environment if trust is None else
                       {name: value for name, value in trust.environment.items() if name.upper().endswith("PROXY")})
    return dataclasses.replace(spec, network=network.name, environment=environment)


# ------------------------------------------------------------------------------------------------
# Networks and the proxy
# ------------------------------------------------------------------------------------------------

class RunNetworks:
    def __init__(self, project_id: str, records_dir: str, image: str, *, name_prefix: str = DEFAULT_NAME_PREFIX,
                 runner: PodmanRunner | None = None, command_timeout: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
                 ready_timeout: float = DEFAULT_READY_TIMEOUT_SECONDS,
                 max_record_bytes: int = egress_proxy.DEFAULT_MAX_BYTES,
                 monotonic: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 poll_seconds: float = 0.1, machine: str | None = None, state_root: str | None = None,
                 authority_dir: str | None = None):
        if not isinstance(project_id, str) or not _ID.fullmatch(project_id):
            raise ValueError("project id must be 1-128 letters, digits or : . _ -")
        if not isinstance(name_prefix, str) or not _PREFIX.fullmatch(name_prefix):
            raise ValueError("name prefix must be lowercase letters, digits and dashes, ending with a dash")
        if not isinstance(image, str) or not _IMAGE.fullmatch(image):
            raise ValueError("the proxy image must be a plain image reference")
        if (not isinstance(records_dir, str) or not os.path.isabs(records_dir)
                or any(char in records_dir for char in ",:\n\0")):
            raise ValueError("the records folder must be an absolute path without , : or a newline")
        if type(max_record_bytes) is not int or max_record_bytes < 1024:
            raise ValueError("max_record_bytes must be 1024 or more")
        from .login_store import os_owner_home
        self.state_root = Path(state_root) if state_root is not None else os_owner_home() / '.local/state/codex-agents'
        self.seccomp_profile = cr.BUNDLED_SECCOMP_PATH
        self.project_id = project_id
        self.records_dir = records_dir
        # H-N09 (GL-CON-10, GL-STORE-1a): the protected authority folder (the policy lock) beside the runner store in
        # the owner-only state, never mounted; `records_dir` is only the proxy-facing record folder it mounts. The
        # production manager (container_launch.networks_for_runtime) keeps the two apart: records in the shared root.
        self.authority_dir = str(self.state_root / 'projects' / project_id / 'egress') if authority_dir is None \
            else authority_dir
        if not isinstance(self.authority_dir, str) or not os.path.isabs(self.authority_dir):
            raise ValueError("the egress authority folder must be an absolute path")
        self.image = image
        self.name_prefix = name_prefix
        self.runner = runner if runner is not None else SubprocessPodman()
        if machine is not None:  # S19 round 3: every network/proxy command goes to CoCoLo's machine only
            self.runner = bind_to_machine(self.runner, machine)
        self.deadline = None
        self.command_timeout = command_timeout
        self.ready_timeout = ready_timeout
        self.max_record_bytes = max_record_bytes
        self.monotonic = monotonic
        self.sleep = sleep
        self.poll_seconds = poll_seconds
        digest = hashlib.sha256(project_id.encode()).hexdigest()[:24]
        self.proxy_name = f"{name_prefix}proxy-{digest}"
        self.egress_name = f"{name_prefix}egress-{digest}"
        self._proxy_id = None
        self._proxy_digest = None
        self.proxy_source = Path(egress_proxy.__file__).with_suffix(".py").read_text(encoding="utf-8")

    # -- names
    def network_name(self, run_id: str) -> str:
        if not isinstance(run_id, str) or not _ID.fullmatch(run_id):
            raise ValueError("run id must be 1-128 letters, digits or : . _ -")
        digest = hashlib.sha256(f"{self.project_id}\0{run_id}".encode()).hexdigest()[:32]
        return f"{self.name_prefix}net-{digest}"

    def _network_labels(self, run_id: str, provider: str) -> dict[str, str]:
        return {RUN_LABEL: run_id, PROJECT_LABEL: self.project_id, ROLE_LABEL: RUN_ROLE, PROVIDER_LABEL: provider}

    # -- podman
    def _podman(self, args: Sequence[str], timeout: float | None = None) -> PodmanResult:
        try:
            limit = self.command_timeout if timeout is None else timeout
            if self.deadline is not None:
                limit = min(limit, self.deadline - time.monotonic())
            if limit <= 0:
                raise _Refused(Refusal("podman_timeout", "the network cleanup deadline expired"))
            result = self.runner(list(args), limit)
        except (FileNotFoundError, PermissionError, NotADirectoryError):
            raise _Refused(Refusal("podman_missing", "podman is not installed (looked in "
                                   + ", ".join(PODMAN_PATHS) + "); no run network can be made")) from None
        except subprocess.TimeoutExpired:
            raise _Refused(Refusal("podman_timeout", f"podman did not answer `{args[0]}` within "
                                   f"{timeout or self.command_timeout:g} s; its machine may be stuck")) from None
        except OSError as error:
            raise _Refused(Refusal("podman_unavailable", f"podman could not be run: {error.strerror}")) from None
        if result.returncode == 125 and _has(result.stderr, _UNREACHABLE_MARKS):
            raise _Refused(Refusal("podman_unavailable", "podman is installed but not reachable: its machine or "
                                   "service is stopped (start it with `podman machine start`)"))
        return result

    def _quiet(self, args: Sequence[str]) -> None:
        """Best effort (undoing): podman's answer, or its absence, changes nothing."""
        try:
            self._podman(args)
        except _Refused:
            pass

    def _json(self, result: PodmanResult, what: str):
        try:
            return json.loads(result.stdout or "null")
        except (ValueError, RecursionError):
            raise _Refused(Refusal("podman_failed", f"podman's answer about {what} was not readable")) from None

    def _inspect_network(self, name: str) -> dict | None:
        result = self._podman(["network", "inspect", "--format=json", name])
        if result.returncode != 0:
            if _has(result.stderr, _NOT_FOUND):
                return None
            raise _Refused(Refusal("podman_failed", f"podman could not inspect the network {name}: "
                                   + _first_line(result.stderr)))
        rows = self._json(result, f"the network {name}")
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise _Refused(Refusal("podman_failed", f"podman's answer about the network {name} was not one network"))
        return rows[0]

    def _inspect_container(self, name: str) -> dict | None:
        result = self._podman(["container", "inspect", name])
        if result.returncode != 0:
            if _has(result.stderr, _NO_SUCH_CONTAINER):
                return None
            raise _Refused(Refusal("podman_failed", f"podman could not inspect {name}: " + _first_line(result.stderr)))
        rows = self._json(result, name)
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise _Refused(Refusal("proxy_unavailable", "the proxy inspect answer was not one container"))
        return rows[0]

    def _project_networks(self) -> list[dict]:
        result = self._podman(["network", "ls", "--format=json", f"--filter=label={PROJECT_LABEL}={self.project_id}"])
        if result.returncode != 0:
            raise _Refused(Refusal("podman_failed", "podman could not list networks: " + _first_line(result.stderr)))
        rows = self._json(result, "the networks")
        if not isinstance(rows, list):
            raise _Refused(Refusal("podman_failed", "podman's network list was not readable"))
        if any(not isinstance(row, dict) or not isinstance(row.get("labels"), dict) for row in rows):
            raise _Refused(Refusal("podman_failed", "the network list has malformed labels"))
        return [row for row in rows if row["labels"].get(PROJECT_LABEL) == self.project_id]

    def _run_networks(self) -> list[dict]:
        rows = [row for row in self._project_networks() if row["labels"].get(ROLE_LABEL) == RUN_ROLE]
        for row in rows:
            labels, subnets = row["labels"], row.get("subnets")
            # Preserve odd/foreign names for sweep's existing explicit "skipped" result.
            try:
                expected = self.network_name(labels.get(RUN_LABEL))
            except ValueError:
                continue
            if row.get("name") != expected:
                continue
            if (any(not isinstance(labels.get(key), str) for key in (RUN_LABEL, PROVIDER_LABEL))
                    or not isinstance(row.get("name"), str) or not isinstance(subnets, list)
                    or any(not isinstance(entry, dict) or not isinstance(entry.get("subnet"), str)
                           for entry in subnets)):
                raise _Refused(Refusal("podman_failed", "the run network metadata is malformed"))
        return rows

    @staticmethod
    def _networks_of(info: dict | None, *, allow_unassigned: bool = False) -> dict:
        if info is None:
            return {}
        settings = info.get("NetworkSettings")
        networks = settings.get("Networks") if isinstance(settings, dict) else None
        if not isinstance(networks, dict) or any(not isinstance(value, dict) for value in networks.values()):
            raise _Refused(Refusal("proxy_unavailable", "the proxy network settings are malformed"))
        for value in networks.values():
            try:
                if not isinstance(value.get("IPAddress"), str):
                    raise ValueError("missing address")
                # A created, not yet started container has no address yet (Podman 6.1 reports ""): only then.
                if not (allow_unassigned and value["IPAddress"] == ""):
                    ipaddress.ip_address(value["IPAddress"])
            except ValueError:
                raise _Refused(Refusal("proxy_unavailable", "the proxy network address is malformed")) from None
        return networks

    # -- the proxy container (CN-2)
    def _proxy_arguments(self, profile=None) -> tuple[list[str], str]:
        uid, gid = CONTAINER_USER
        options = [
            f"--name={self.proxy_name}", f"--label={PROXY_LABEL}={self.project_id}", f"--label={ROLE_LABEL}={PROXY_ROLE}",
            *cr.reviewed_start_arguments(self.image, profile or self.seccomp_profile),
            f"--tmpfs=/tmp:size={PROXY_TMPFS_BYTES}", f"--userns=keep-id:uid={uid},gid={gid}",
            f"--pids-limit={PROXY_PIDS}", f"--memory={PROXY_MEMORY_BYTES}", f"--memory-swap={PROXY_MEMORY_BYTES}",
            f"--cpu-period={CPU_PERIOD_US}", f"--cpu-quota={CPU_PERIOD_US}",
            f"--network={self.egress_name}",
            f"--volume={self.records_dir}:{egress_proxy.RECORDS_TARGET}:rw",
            "--stop-signal=SIGTERM", "--entrypoint=" + json.dumps([PROXY_ENTRYPOINT]),
        ]
        command = [self.image, *self._proxy_command()]
        # A private profile path changes each start; its trusted content is the identity.
        stable = [('--security-opt=seccomp=sha256:' + cr.BUNDLED_SECCOMP_SHA256)
                  if value.startswith('--security-opt=seccomp=') else value for value in options]
        digest = hashlib.sha256(json.dumps([stable, command]).encode()).hexdigest()
        return ["create", *options, f"--label={DIGEST_LABEL}={digest}", *command], digest

    def _proxy_command(self) -> list[str]:
        return ["-I", "-c", self.proxy_source, "--policy", egress_proxy.POLICY_PATH,
                "--records", egress_proxy.RECORDS_TARGET, "--port", str(egress_proxy.PROXY_PORT),
                "--max-bytes", str(self.max_record_bytes)]

    # -- S20 LOW-C (GL-CON-2): the host record and the complete read-back
    @property
    def proxy_record(self) -> str:
        """Where this project's proxy record lives: the owner-only state folder, outside every container mount."""
        return str(self.state_root / PROXY_RECORD_FOLDER / f"{self.proxy_name}.json")

    @contextlib.contextmanager
    def _proxy_lock(self):
        from .login_store import _plain_path, _private_directory
        fd = None
        try:
            root = _plain_path(self.state_root)
            _private_directory(root, create=True)
            _private_directory(root / PROXY_RECORD_FOLDER, create=True)
            fd = os.open(Path(self.proxy_record).with_suffix(".lock"),
                         os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError("unsafe proxy lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, ValueError):
            if fd is not None:
                os.close(fd)
            raise _Refused(Refusal("proxy_unavailable", "the proxy is busy or its private lock is unsafe; "
                                   "no proxy operation was performed")) from None
        try:
            self._proxy_id = None
            self._proxy_digest = None
            yield
        finally:
            self._proxy_id = None
            self._proxy_digest = None
            os.close(fd)  # Never unlink: another process may already hold an fd for this inode.

    def _replacement_alert(self, *, upgrade=False):
        """Persist before removing anything; report the fixed message without echoing engine data."""
        message = ("Owner alert: the egress proxy failed its read-back; replacement was requested. "
                   "Inspect the private proxy state before enabling live execution.")
        if upgrade:
            message = "Owner alert: the egress proxy needs routine replacement after a CoCoLo update."
        folder = Path(self.proxy_record).parent
        temporary = None
        try:
            fd, temporary = tempfile.mkstemp(prefix=".alert-", dir=folder)
            with os.fdopen(fd, "w") as stream:
                stream.write(message + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, Path(self.proxy_record).with_suffix(".alert"))
        except OSError:
            raise _Refused(Refusal("proxy_unavailable", "the proxy failed read-back and its owner alert "
                                   "could not be recorded; it was left alone")) from None
        finally:
            if temporary is not None:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
        logging.getLogger(__name__).warning(message)

    def _labels_match(self, info, digest):
        config = info.get("Config") if isinstance(info, dict) else None
        labels = config.get("Labels") if isinstance(config, dict) else None
        return labels == {PROXY_LABEL: self.project_id, ROLE_LABEL: PROXY_ROLE, DIGEST_LABEL: digest}

    def _owned_id(self, info):
        record = self._read_record()
        if (record is None or not isinstance(info, dict) or info.get("Id") != record["id"]
                or not self._labels_match(info, record["digest"])):
            raise _Refused(Refusal("proxy_name_in_use", "the proxy's ownership cannot be proved by its "
                                   "private record and matching labels; the container was left alone. "
                                   + self._owner_cleanup_step()))
        return record["id"]

    def _owner_cleanup_step(self):
        machine = getattr(self.runner, "machine", None)
        command = f"podman --connection {machine}" if machine is not None else "podman"
        return (f"The owner must inspect container {self.proxy_name}; only after confirming it is the unused "
                f"CoCoLo create, clear the name with `{command} rm {self.proxy_name}`, then retry.")

    def _require_idle_upgrade(self, info):
        """Under the proxy lock, refuse until both attachments and launch intents prove it idle."""
        from .launch_journal import container_tokens
        try:
            joined = set(self._networks_of(info))
        except _Refused:
            joined = None
        # A missing/unsafe/unreadable journal is unknown, never an empty live set. Intents precede
        # prepare_run, whose same proxy lock prevents a new network attachment during replacement.
        live = container_tokens(self.state_root / "projects" / self.project_id / "launches")
        if joined != {self.egress_name} or live is None or live:
            raise _Refused(Refusal("proxy_unavailable", "the proxy is in use by a running task; the update "
                                   "finishes when that task ends (or its liveness can be established)"))

    def _existing_proxy_id(self):
        info = self._inspect_container(self.proxy_name)
        if info is None:
            return None
        # Cleanup proves historical ownership without requiring the current image, source or profile.
        self._proxy_id = self._owned_id(info)
        return self._proxy_id

    def _record_body(self, container_id: str, digest: str) -> dict:
        return {"version": PROXY_RECORD_VERSION, "project": self.project_id, "name": self.proxy_name,
                "id": container_id, "digest": digest}

    def _read_record(self) -> dict | None:
        """Read exact owner-only historical identity; the saved digest need not be the current command digest."""
        from .login_store import _plain_path, _private_directory
        try:
            root = _plain_path(self.state_root)
            _private_directory(root)
            _private_directory(root / PROXY_RECORD_FOLDER)
            fd = os.open(self.proxy_record, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                        or stat.S_IMODE(info.st_mode) & 0o077):
                    return None
                raw = stream.read(PROXY_RECORD_MAX_BYTES + 1)
            record = json.loads(raw) if len(raw) <= PROXY_RECORD_MAX_BYTES else None
        except (OSError, ValueError, RecursionError):
            return None
        if not isinstance(record, dict) or type(record.get("version")) is not int:
            return None
        found = record.get("id")
        if not isinstance(found, str) or not _CONTAINER_ID.fullmatch(found):
            return None
        digest = record.get("digest")
        if not isinstance(digest, str) or not _CONTAINER_ID.fullmatch(digest):
            return None
        return record if record == self._record_body(found, digest) else None

    def _write_record(self, container_id: str, digest: str) -> None:
        """Record verified create-time identity and configuration before start; full read-back still gates every exec."""
        from .login_store import _plain_path, _private_directory
        try:
            root = _plain_path(self.state_root)
            _private_directory(root, create=True)
            folder = root / PROXY_RECORD_FOLDER
            _private_directory(folder, create=True)
            fd, temporary = tempfile.mkstemp(prefix=".proxy-", suffix=".tmp", dir=folder)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(json.dumps(self._record_body(container_id, digest), sort_keys=True).encode())
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.proxy_record)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
                raise
        except (OSError, ValueError):
            raise _Refused(Refusal("proxy_unavailable", "the proxy's host record could not be written in the "
                                   "private CoCoLo state folder")) from None

    def _discard_record(self) -> None:
        with contextlib.suppress(OSError):
            os.unlink(self.proxy_record)

    def _private_profile_path(self, path: object) -> bool:
        """A seccomp path this project's own `private_seccomp` made: <state root>/container-profiles/start-*/seccomp.json."""
        if not isinstance(path, str):
            return False
        parts = path.split("/")
        if (len(parts) < 4 or ".." in parts or parts[-1] != "seccomp.json" or parts[-3] != "container-profiles"
                or not _PRIVATE_PROFILE.fullmatch(parts[-2])):
            return False
        root = "/".join(parts[:-3]) or "/"
        return os.path.realpath(root) in {os.path.realpath(str(self.state_root)), str(private_engine_profile_root())}

    def _read_back_problems(self, info: dict | None, digest: str, container_id: str | None,
                            *, before_start: bool = False, profile: str | None = None) -> list[str]:
        """Everything the reviewed create set, as the engine reports it now. Never echo observed values."""
        if not isinstance(info, dict):
            return ["the proxy could not be read back"]
        problems = []
        if not (isinstance(container_id, str) and _CONTAINER_ID.fullmatch(container_id)
                and info.get("Id") == container_id):
            problems.append("the proxy is not the container CoCoLo created and recorded")
        state, config, host = info.get("State"), info.get("Config"), info.get("HostConfig")
        expected_status = "created" if before_start else "running"
        if (not isinstance(state, dict) or state.get("Status") != expected_status
                or state.get("Running") is not (not before_start)):
            problems.append("the proxy is not in the expected lifecycle state")
        if not isinstance(config, dict) or not isinstance(host, dict):
            return problems + ["the proxy configuration could not be read back"]
        if info.get("Name") != self.proxy_name or config.get("Image") != self.image:
            problems.append("the proxy name or image differs from the reviewed proxy")
        if not self._labels_match(info, digest):
            problems.append("the proxy labels differ from the reviewed proxy")
        # podman 4 reports the entrypoint as a string, podman 5 as a list.
        if (config.get("Entrypoint") not in ([PROXY_ENTRYPOINT], PROXY_ENTRYPOINT)
                or config.get("Cmd") != self._proxy_command()):
            problems.append("the proxy command differs from the reviewed proxy program")
        if host.get("ReadonlyRootfs") is not True:
            problems.append("the proxy root filesystem is not read-only")
        # Real Podman 6.1 reports both sets as null (key present) for a created AND a running proxy (D1664): in either
        # state null or [] means none held. A missing key, or any other value, is not "none held".
        def none_held(name: str) -> bool:
            return name in info and (info[name] is None or info[name] == [])
        if (host.get("Privileged") is not False or host.get("CapAdd") != [] or not _drops_every_capability(host)
                or not none_held("EffectiveCaps") or not none_held("BoundingCaps")):
            problems.append("the proxy holds privileges or capabilities")
        # Podman 6.1 reports the applied profile as `seccomp=<path>` next to `no-new-privileges`. The path is the
        # private copy this project made for the create (never the mutable source): exactly the one passed when it is
        # known, otherwise any path under this project's own container-profiles folder. Any other option or path refuses.
        options = host.get("SecurityOpt")
        seccomp = [value for value in options if isinstance(value, str) and value.startswith("seccomp=")] \
            if isinstance(options, list) else []
        if (not isinstance(options, list) or len(options) != 2 or options.count("no-new-privileges") != 1
                or len(seccomp) != 1 or not (seccomp[0] == "seccomp=" + profile if profile is not None
                                             else self._private_profile_path(seccomp[0][len("seccomp="):]))):
            problems.append("the proxy security options differ from the reviewed options")
        limits = {"PidsLimit": PROXY_PIDS, "Memory": PROXY_MEMORY_BYTES, "MemorySwap": PROXY_MEMORY_BYTES,
                  "CpuPeriod": CPU_PERIOD_US, "CpuQuota": CPU_PERIOD_US}
        if any(type(host.get(name)) is not int or host.get(name) != value for name, value in limits.items()):
            problems.append("the proxy pids, memory, swap or cpu limits differ from the reviewed proxy")
        tmpfs = host.get("Tmpfs")
        scratch = tmpfs.get("/tmp") if isinstance(tmpfs, dict) else None
        if isinstance(scratch, str):
            scratch = scratch.split(",")
        # Podman 6.1 reports the options as one string without "rw": a tmpfs is writable unless "ro" is given, so a
        # missing "rw" means the same and "ro" (not in the set) still refuses. Podman 5 listed "rw" explicitly.
        expected_tmpfs = {f"size={PROXY_TMPFS_BYTES}", "rprivate", "nosuid", "nodev", "tmpcopyup"}
        if (not isinstance(scratch, list) or set(tmpfs) != {"/tmp"}
                or any(not isinstance(part, str) for part in scratch)
                or len(set(scratch)) != len(scratch) or set(scratch) - {"rw"} != expected_tmpfs):
            problems.append("the proxy /tmp tmpfs differs from the reviewed proxy")
        mounts = info.get("Mounts")
        if not isinstance(mounts, list) or [
                (mount.get("Source"), mount.get("Destination"), mount.get("RW") is True,
                 mount.get("Type"), mount.get("Propagation")) if isinstance(mount, dict) else None
                for mount in mounts] != [(self.records_dir, egress_proxy.RECORDS_TARGET, True, "bind", "rprivate")]:
            problems.append("the proxy mounts differ from its records folder")
        if host.get("PortBindings") != {} or host.get("Devices") != []:
            problems.append("the proxy publishes a port or holds a device")
        userns = host.get("UsernsMode")
        if (any(host.get(name) != value for name, value in _NAMESPACE_MODES.items())
                or not (type(userns) is str and userns in (_USERNS_BEFORE_START if before_start else _USERNS_STARTED))
                or host.get("CgroupMode") != "private"
                or ("CgroupnsMode" in host and host["CgroupnsMode"] != "private")):
            problems.append("the proxy namespace modes differ from the reviewed proxy")
        try:
            networks = self._networks_of(info, allow_unassigned=before_start)
        except _Refused:
            return problems + ["the proxy network settings are malformed"]
        joined = set(networks)
        if self.egress_name not in joined:
            problems.append("the proxy is not on its egress network")
        elif joined - {self.egress_name}:
            allowed = set()
            for row in self._run_networks():
                with contextlib.suppress(ValueError):
                    if (row.get("internal") is True and row.get("dns_enabled") is False
                            and row.get("name") == self.network_name(row["labels"].get(RUN_LABEL))
                            and row["labels"].get(PROVIDER_LABEL) in PROVIDER_HOSTS):
                        allowed.add(row["name"])
            if joined - {self.egress_name} - allowed:
                problems.append("the proxy is on a network that is not this project's egress or run network")
        return problems

    def _proxy_problems(self, info: dict | None, digest: str, container_id: str | None,
                        *, before_start: bool = False, profile: str | None = None) -> list[str]:
        return (cr.reviewed_image_problems(self.image) + cr.effective_start_problems(info or {}, {})
                + self._read_back_problems(info, digest, container_id, before_start=before_start, profile=profile))

    def _proxy_exec(self, *args: str) -> PodmanResult:
        if self._proxy_id is None:
            raise _Refused(Refusal("proxy_unavailable", "no verified proxy is available for execution"))
        digest = self._proxy_digest
        if digest is None:
            try:
                _, digest = self._proxy_arguments()
            except (OSError, TypeError, ValueError):
                raise _Refused(Refusal("invalid_spec", "the reviewed proxy arguments are unavailable")) from None
        info = self._inspect_container(self._proxy_id)
        self._owned_id(info)
        if self._proxy_problems(info, digest, self._proxy_id):
            raise _Refused(Refusal("proxy_unavailable", "the proxy failed read-back before execution"))
        return self._podman(["exec", self._proxy_id, "python3", "-I", "-c", self.proxy_source, *args])

    def _remove_proxy(self) -> None:
        if self._proxy_id is None:
            return
        info = self._inspect_container(self._proxy_id)
        if info is not None:
            container_id = self._owned_id(info)
            removed = self._podman(["rm", "--force", "--time=0", container_id])
            if removed.returncode != 0 or self._inspect_container(container_id) is not None:
                raise _Refused(Refusal("proxy_unavailable", "the owned proxy could not be removed"))
        self._discard_record()
        self._proxy_id = None

    def _ensure_egress(self) -> None:
        info = self._inspect_network(self.egress_name)
        if info is None:
            created = self._podman(["network", "create", f"--label={PROJECT_LABEL}={self.project_id}",
                                    f"--label={ROLE_LABEL}={EGRESS_ROLE}", self.egress_name])
            if created.returncode != 0:
                raise _Refused(Refusal("proxy_unavailable", "the proxy's egress network could not be created: "
                                       + _first_line(created.stderr)))
            info = self._inspect_network(self.egress_name)
        labels = (info or {}).get("labels")
        if not isinstance(labels, dict):
            raise _Refused(Refusal("egress_network_foreign", "the egress network labels are malformed"))
        if labels.get(PROJECT_LABEL) != self.project_id or labels.get(ROLE_LABEL) != EGRESS_ROLE:
            raise _Refused(Refusal("egress_network_foreign", f"a network named {self.egress_name} exists but is not "
                                   "this project's egress network; it was left alone"))
        if info.get("internal") is not False:
            raise _Refused(Refusal("egress_network_foreign", f"the network {self.egress_name} is internal, so the "
                                   "proxy could reach nothing; it was left alone"))

    def _ensure_proxy(self) -> ProxyReady:
        problems = cr.reviewed_image_problems(self.image)
        if problems:
            raise _Refused(Refusal('invalid_spec', '; '.join(problems)))
        with contextlib.ExitStack() as stack:
            try:
                profile = stack.enter_context(cr.private_seccomp(self.seccomp_profile, private_engine_profile_root()))
            except (OSError, TypeError, ValueError):
                raise _Refused(Refusal('invalid_spec', 'the proxy seccomp profile could not be prepared')) from None
            return self._ensure_proxy_reviewed(profile)

    def _ensure_proxy_reviewed(self, profile) -> ProxyReady:
        if os.path.realpath(self.records_dir) != self.records_dir or not os.path.isdir(self.records_dir):
            raise _Refused(Refusal("records_unusable", f"the records folder {self.records_dir} must exist and be "
                                   "named without symlinks"))
        arguments, digest = self._proxy_arguments(profile)
        self._proxy_digest = digest
        info = self._inspect_container(self.proxy_name)
        container_id = None
        if info is not None:
            container_id = self._owned_id(info)
            self._proxy_id = container_id
            upgrade = not self._labels_match(info, digest)
            if upgrade:
                self._require_idle_upgrade(info)
        self._ensure_egress()
        if info is not None and self._proxy_problems(info, digest, container_id):
            self._replacement_alert(upgrade=upgrade)
            self._remove_proxy()
            info, container_id = None, None
        if info is None:
            self._discard_record()
            created = self._podman(arguments)
            if created.returncode != 0:
                # A competing create can have won the name: it has no ownership record from us.
                missing = _has(created.stderr, ("image not known", "no such image"))
                raise _Refused(Refusal("proxy_unavailable", (
                    f"the proxy image {self.image} is not present (it is never pulled automatically)" if missing
                    else "the egress proxy could not be created")))
            container_id = (created.stdout or "").strip()
            if not _CONTAINER_ID.fullmatch(container_id):
                raise _Refused(Refusal("proxy_unavailable", "create did not return one container Id"))
            try:
                info = self._inspect_container(container_id)
                problems = self._proxy_problems(info, digest, container_id, before_start=True, profile=profile)
            except _Refused:
                problems = ["the created proxy could not be read back"]
            if problems:
                raise _Refused(Refusal("proxy_unavailable", "the created proxy identity or configuration could not be verified; "
                                       "no container was started or removed. " + self._owner_cleanup_step()))
            # Ownership is durable before any start/removal. A record never bypasses hardened read-back.
            self._write_record(container_id, digest)
            self._proxy_id = container_id
            started = self._podman(["start", container_id])
            if started.returncode != 0:
                self._remove_proxy()
                raise _Refused(Refusal("proxy_unavailable", "the egress proxy could not be started"))
            info = self._inspect_container(container_id)
        problems = self._proxy_problems(info, digest, container_id)
        try:
            cr.profile_bytes(profile)
            cr.profile_bytes(self.seccomp_profile)
        except (OSError, TypeError, ValueError):
            problems.append('the proxy seccomp profile changed')
        if problems:
            self._remove_proxy()
            raise _Refused(Refusal('proxy_unavailable', '; '.join(problems)))
        self._wait_ready()
        # A replaced proxy rejoins every run network of this project (an orphan's is swept later).
        joined = self._networks_of(info)
        for row in self._run_networks():
            name = row.get("name")
            try:
                expected = self.network_name(row["labels"].get(RUN_LABEL))
            except ValueError:
                continue
            if (name == expected and name not in joined and row.get("internal") is True
                    and row.get("dns_enabled") is False and row["labels"].get(PROVIDER_LABEL) in PROVIDER_HOSTS):
                self._quiet(["network", "connect", name, self._proxy_id])
        policy = self._push_policy()
        return ProxyReady(self.proxy_name, self.egress_name, tuple(sorted(run["run"] for run in policy["runs"])))

    def _wait_ready(self) -> None:
        deadline = self.monotonic() + self.ready_timeout
        while True:
            result = self._proxy_exec("--check", "--port", str(egress_proxy.PROXY_PORT))
            if result.returncode == 0:
                return
            if self.monotonic() >= deadline:
                self._remove_proxy()
                raise _Refused(Refusal("proxy_unavailable", f"the egress proxy did not answer on its port within "
                                       f"{self.ready_timeout:g} s and was removed: " + _first_line(result.stderr)))
            self.sleep(self.poll_seconds)

    def _policy(self) -> dict:
        """Derived from podman: each run network of this project that the proxy is connected to."""
        joined = self._networks_of(self._inspect_container(self._proxy_id))
        runs = []
        for row in self._run_networks():
            labels = row.get("labels") or {}
            run_id, provider, name = labels.get(RUN_LABEL), labels.get(PROVIDER_LABEL), row.get("name")
            try:
                expected = self.network_name(run_id)
            except ValueError:
                continue
            if name != expected or name not in joined or provider not in PROVIDER_HOSTS or row.get("internal") is not True:
                continue
            subnets = [entry.get("subnet") for entry in row.get("subnets") or [] if isinstance(entry, dict)]
            runs.append({"run": run_id, "subnets": subnets, "allow": sorted(PROVIDER_HOSTS[provider])})
        try:
            return egress_proxy.validate_policy({"version": egress_proxy.POLICY_VERSION, "runs": runs})
        except ValueError as error:
            raise _Refused(Refusal("proxy_policy_failed", f"the proxy's policy could not be made: {error}")) from None

    def _push_policy(self) -> dict:
        policy = self._policy()
        result = self._proxy_exec("--policy", egress_proxy.POLICY_PATH, "--set-policy", egress_proxy.policy_text(policy))
        if result.returncode != 0 or result.stdout.strip() != egress_proxy.policy_digest(policy):
            raise _Refused(Refusal("proxy_policy_failed", "the proxy did not confirm its new policy: "
                                   + _first_line(result.stderr or result.stdout)))
        return policy

    @_serialized_proxy
    def ensure_proxy(self) -> ProxyReady | Refusal:
        """The project's proxy running, answering, on every run network, with the current policy."""
        try:
            return self._ensure_proxy()
        except _Refused as refused:
            return refused.refusal

    # -- a run's network (CN-1, CN-2, CN-5)
    @_serialized_proxy
    def prepare_run(self, run_id: str, provider: str, *, owner_id=None) -> RunNetwork | Refusal:
        if provider not in PROVIDER_HOSTS:
            return Refusal("invalid_request", f"unknown provider {provider!r}: a run network allows one of "
                           + ", ".join(sorted(PROVIDER_HOSTS)))
        try:
            name = self.network_name(run_id)
        except ValueError as error:
            return Refusal("invalid_request", str(error))
        try:
            self._ensure_proxy()
            if self._inspect_network(name) is not None:
                return Refusal("network_in_use", f"run {run_id} already has the network {name}; a network is never "
                               "shared or reused (release it first)")
            labels = self._network_labels(run_id, provider)
            if owner_id is not None:
                labels["cocolo.network-owner"] = owner_id
            # Explicit gateway gives the trusted listener a bridge address. Allocate
            # under the project policy lock, and let the engine reject other-project collisions.
            rows = self._project_networks()
            used = [ipaddress.ip_network(row['subnet']) for item in rows for row in item.get('subnets', [])]
            subnet = next((ipaddress.ip_network(f'10.89.{number}.0/24') for number in range(2, 255)
                           if not any(ipaddress.ip_network(f'10.89.{number}.0/24').overlaps(old) for old in used)), None)
            if subnet is None:
                raise _Refused(Refusal('network_failed', 'no private run subnet is available'))
            gateway = str(subnet.network_address + 1)
            created = self._podman(["network", "create", "--internal", "--disable-dns", f"--subnet={subnet}", f"--gateway={gateway}",
                                    *(f"--label={key}={value}" for key, value in labels.items()), name])
            if created.returncode != 0:
                if _has(created.stderr, ("already",)):
                    return Refusal("network_in_use", f"the network {name} already exists; it was left alone")
                return Refusal("network_failed", "podman could not create the run's network: "
                               + _first_line(created.stderr))
            try:
                return self._join(run_id, provider, name, labels)
            except _Refused:
                self._undo(name)
                raise
        except _Refused as refused:
            return refused.refusal

    def _join(self, run_id: str, provider: str, name: str, labels: dict[str, str]) -> RunNetwork:
        info = self._inspect_network(name) or {}
        found = info.get("labels")
        if not isinstance(found, dict):
            raise _Refused(Refusal("podman_failed", "the network labels are malformed"))
        if info.get("internal") is not True or info.get("dns_enabled") is not False:
            raise _Refused(Refusal("network_not_internal", f"the network {name} came out internal="
                                   f"{info.get('internal')} dns={info.get('dns_enabled')}; it was removed"))
        if any(found.get(key) != value for key, value in labels.items()):
            raise _Refused(Refusal("network_failed", f"the network {name} does not carry its labels; it was removed"))
        subnets = [entry.get("subnet") for entry in info.get("subnets") or [] if isinstance(entry, dict)]
        try:
            subnet = ipaddress.ip_network(subnets[0]) if len(subnets) == 1 else None
        except (TypeError, ValueError):
            subnet = None
        if subnet is None:
            raise _Refused(Refusal("network_failed", f"the network {name} does not have exactly one subnet"))
        joined = self._podman(["network", "connect", name, self._proxy_id])
        if joined.returncode != 0:
            raise _Refused(Refusal("proxy_unavailable", "the proxy could not join the run's network: "
                                   + _first_line(joined.stderr)))
        address = (self._networks_of(self._inspect_container(self._proxy_id)).get(name) or {}).get("IPAddress")
        try:
            inside = ipaddress.ip_address(address) in subnet
        except (TypeError, ValueError):
            inside = False
        if not inside:
            raise _Refused(Refusal("proxy_unavailable", f"the proxy has no address on the network {name}"))
        policy = self._push_policy()
        entry = next((run for run in policy["runs"] if run["run"] == run_id), None)
        if entry is None or entry["subnets"] != [str(subnet)]:
            raise _Refused(Refusal("proxy_policy_failed", f"the proxy's policy does not name run {run_id}"))
        return RunNetwork(run_id, name, provider, str(subnet), str(address), tuple(entry["allow"]))

    def _undo(self, name: str) -> None:
        """Take a half-made run network apart again (best effort; a leftover is swept later)."""
        self._quiet(["network", "disconnect", name, self._proxy_id])
        self._quiet(["network", "rm", name])
        try:
            self._push_policy()
        except _Refused:
            pass

    @_serialized_proxy
    def release_run(self, run_id: str) -> NetworkRelease:
        try:
            name = self.network_name(run_id)
        except ValueError as error:
            return NetworkRelease(str(run_id), "", "refused", str(error), Refusal("invalid_request", str(error)))
        try:
            info = self._inspect_network(name)
            if info is None:
                return NetworkRelease(run_id, name, "absent", "the run has no network")
            labels = info.get("labels")
            if not isinstance(labels, dict):
                raise _Refused(Refusal("podman_failed", "the network labels are malformed"))
            if (labels.get(PROJECT_LABEL), labels.get(RUN_LABEL), labels.get(ROLE_LABEL)) != (
                    self.project_id, run_id, RUN_ROLE):
                return NetworkRelease(run_id, name, "skipped", "the network is not this run's; it was left alone")
            # The proxy leaves first, but only when this install can prove its ownership.
            self._existing_proxy_id()
            left = (self._podman(["network", "disconnect", name, self._proxy_id])
                    if self._proxy_id is not None else PodmanResult(0, "", ""))
            if left.returncode != 0 and not _has(left.stderr, ("not connected", "no such container", "not found")):
                return NetworkRelease(run_id, name, "refused", "the proxy could not leave the network: "
                                      + _first_line(left.stderr),
                                      Refusal("podman_failed", _first_line(left.stderr)))
            if self._proxy_id is not None and self._inspect_container(self._proxy_id) is not None:
                try:
                    self._push_policy()
                except _Refused:
                    pass  # the proxy is off the network already; a later push replaces the entry
            removed = self._podman(["network", "rm", name])
            if removed.returncode == 0:
                return NetworkRelease(run_id, name, "removed", "the network was removed")
            if _has(removed.stderr, _IN_USE):
                return NetworkRelease(run_id, name, "in_use", "a container still holds the network; it was kept, "
                                      "cut off from the proxy (remove the run's container, then release again)")
            if _has(removed.stderr, _NOT_FOUND):
                return NetworkRelease(run_id, name, "absent", "the network was already gone")
            return NetworkRelease(run_id, name, "refused", "podman could not remove the network: "
                                  + _first_line(removed.stderr), Refusal("podman_failed", _first_line(removed.stderr)))
        except _Refused as refused:
            return NetworkRelease(run_id, name, "refused", refused.refusal.message, refused.refusal)

    @_serialized_proxy
    def release_project_if_unused(self) -> NetworkRelease:
        if self._run_networks():
            return NetworkRelease('', self.proxy_name, 'absent', 'other runs still own the project proxy')
        return self.stop_proxy.__wrapped__(self)

    # -- health monitor (CN-1)
    def sweep_networks(self, live_run_ids: Iterable[str] | Callable[[], Iterable[str] | None]) -> NetworkSweep:
        """A callable reads journal intents AFTER the network listing, closing the new-launch race."""
        try:
            rows = self._run_networks()
        except _Refused as refused:
            return NetworkSweep(refusal=refused.refusal)
        selected = live_run_ids() if callable(live_run_ids) else live_run_ids
        if selected is None:
            return NetworkSweep(refusal=Refusal('invalid_request', 'the live launch intents could not be read; '
                                               'no run network was removed'))
        live = set(selected)
        entries: list[NetworkSweepEntry] = []
        kept = 0
        for row in rows:
            labels = row.get("labels") or {}
            run_id, name = labels.get(RUN_LABEL), row.get("name")
            try:
                expected = self.network_name(run_id)
            except ValueError:
                expected = None
            if expected is None or name != expected:
                entries.append(NetworkSweepEntry(str(run_id), str(name), "skipped", "carries this project's label "
                                                 "but is not a COCOLO run's network; left alone"))
                continue
            if run_id in live:
                kept += 1
                continue
            result = self.release_run(run_id)
            entries.append(NetworkSweepEntry(run_id, name, result.outcome, f"no live run {run_id}: {result.detail}"))
        return NetworkSweep(tuple(entries), kept)

    # -- shutdown and the record
    @_serialized_proxy
    def stop_proxy(self) -> NetworkRelease:
        """Remove this project's proxy and its egress network (run networks are released separately)."""
        try:
            self._existing_proxy_id()
            self._remove_proxy()
            self._discard_record()
            egress = self._inspect_network(self.egress_name)
            if (egress is not None and isinstance(egress.get("labels"), dict)
                    and egress["labels"].get(ROLE_LABEL) == EGRESS_ROLE
                    and egress["labels"].get(PROJECT_LABEL) == self.project_id):
                removed = self._podman(["network", "rm", self.egress_name])
                if removed.returncode != 0 and not _has(removed.stderr, _NOT_FOUND):
                    return NetworkRelease("", self.egress_name, "in_use", "the egress network was kept: "
                                          + _first_line(removed.stderr))
            return NetworkRelease("", self.proxy_name, "removed", "the proxy and its egress network were removed")
        except _Refused as refused:
            return NetworkRelease("", self.proxy_name, "refused", refused.refusal.message, refused.refusal)

    def records(self, run_id: str | None = None) -> list[dict]:
        """The proxy's record of every attempt, oldest first (CN-3)."""
        return egress_proxy.read_records(self.records_dir, run_id)
