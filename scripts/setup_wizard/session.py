"""ONE-13, ONE-13a, ONE-13b, ONE-14: the setup engine's session with the project's core.

`Session.open(project)` is what the engine's `session.open` method runs. It decides the installed-version case, makes sure
this release's core service is running for the project (starting it detached, replacing an outdated one this engine
started, refusing a listener it cannot identify), waits until the core answers `initialize` with an owner token, and
returns the socket path and that token. The token exists only in that reply and in the terminal's memory: the core keeps
its hash, nothing keeps the token on disk (owner decision ONE-C). `close()` revokes this session's token only.

Identity (ONE-13a). A core this engine starts gets a LEASE, `<records>/core.lease` (private, atomic): its pid, the
process start, the release and the digest of the runtime bundle it was started from, the socket and the project. A core
counts as managed only when the lease, the process (its start time and command line) and the socket's peer agree. A
listener that answers but does not match is never touched: the open is refused with what to do. A managed core of an
older release or runtime digest is stopped (SIGTERM, bounded wait, never killed hard) and replaced before Home.

Sessions (ONE-13b). Each session has a unique id and a lease on its engine process. Its token's label is
`terminal-session:<id>:<engine pid>:<engine start hash>`; only rows in exactly that form can ever be called stale, and
only when the engine process is provably gone (no such pid, or the pid now has another start time). A repeated open
rotates only this session's own previous token. No file or database I/O at import time."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import secrets
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from . import effects

VERSION_PATTERN = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
LABEL = re.compile(r"terminal-session:([0-9a-f]{16}):([0-9]{1,10}):([0-9a-f]{12})")
READY_SECONDS = 10.0
STOP_SECONDS = 10.0
PYF = ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"]
PROTOCOL = "1.0"


class Refusal(Exception):
    """The session does not open: `code` is fixed, `message` and `action` are plain sentences for the owner."""

    def __init__(self, code: str, message: str, action: str) -> None:
        super().__init__(message)
        self.code, self.message, self.action = code, message, action


def release() -> str:
    return (effects.CLONE / "packages" / "codex-agents" / "native-package" / "VERSION").read_text("ascii").strip()


def _tuple(version: str):
    return tuple(int(part) for part in version.split("."))


def version_case(project) -> dict:
    """ONE-13: the installed-version case of a project: equal (and its bytes checked), older, newer, missing, malformed,
    unreadable or differs (equal version, other bytes). Never raises; `action` says what the owner can do."""
    attest = effects.attest()
    mine = release()
    reply = {"release": mine, "installed": ""}
    try:
        root = os.open(os.path.realpath(project), os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        return {**reply, "case": "missing", "action": "Choose a project folder that exists, or run setup."}
    except OSError:
        return {**reply, "case": "unreadable", "action": "Check that this account can open the project folder."}
    try:
        raw = attest._read_below(root, attest.MANIFEST_RELATIVE.as_posix(), limit=1024 * 1024)
    except OSError:
        return {**reply, "case": "unreadable", "action": "Check this project: its install record cannot be read safely."}
    finally:
        os.close(root)
    if raw is None:
        return {**reply, "case": "missing", "action": "This project has no CoCoLo install: run setup on it."}
    try:
        manifest = json.loads(raw)
        installed = manifest.get("version") if isinstance(manifest, dict) else None
    except (UnicodeDecodeError, ValueError):
        installed = None
    if not isinstance(installed, str) or not VERSION_PATTERN.fullmatch(installed) or not VERSION_PATTERN.fullmatch(mine):
        return {**reply, "case": "malformed", "action": "Check this project: its install record is damaged. Nothing was changed."}
    reply["installed"] = installed
    if _tuple(installed) > _tuple(mine):
        return {**reply, "case": "newer",
                "action": f"This project has CoCoLo {installed}; use that download. CoCoLo never installs an older version."}
    if _tuple(installed) < _tuple(mine):
        return {**reply, "case": "older", "action": f"Update this project to CoCoLo {mine}; you confirm the update first."}
    try:
        attest.check_project_runtime(Path(project))
    except attest.AttestError:
        return {**reply, "case": "differs", "action": "Check this project: its installed files are not an exact copy of this release."}
    return {**reply, "case": "equal", "action": ""}


def runtime_digest() -> str:
    """The digest of the runtime bundle this release installs (what a core started from it runs)."""
    bundle = effects.attest()._runtime_bundle()
    digest = hashlib.sha256()
    for name in sorted(bundle):
        digest.update(name.encode() + b"\0" + hashlib.sha256(bundle[name]).digest())
    return digest.hexdigest()


class ProcInfo(NamedTuple):
    """One coherent sample of a process: its kernel start identifier and its exact argv."""
    start: str
    argv: tuple


class _Marker:
    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return self.name

    def __bool__(self) -> bool:
        return False


ABSENT = _Marker("ABSENT")  # the process is confirmed not to exist
UNKNOWN = _Marker("UNKNOWN")  # it could not be inspected (timeout, permission, odd output): never proof of anything


def _linux_sample(pid: int):
    try:
        stat = Path("/proc/%d/stat" % pid).read_text("utf-8", "replace")
        cmdline = Path("/proc/%d/cmdline" % pid).read_bytes()
    except (FileNotFoundError, ProcessLookupError, NotADirectoryError):
        return ABSENT
    except OSError:
        return UNKNOWN
    fields = stat[stat.rfind(")") + 2:].split()
    if len(fields) < 20 or fields[0] == "Z" or not cmdline:
        return UNKNOWN
    return ProcInfo(fields[19], tuple(part.decode("utf-8", "surrogateescape") for part in cmdline.rstrip(b"\0").split(b"\0")))


def _darwin_sysctl(mib: list, size: int):
    libc = ctypes.CDLL(None, use_errno=True)
    array = (ctypes.c_int * len(mib))(*mib)
    buffer = ctypes.create_string_buffer(size)
    length = ctypes.c_size_t(size)
    if libc.sysctl(array, len(mib), buffer, ctypes.byref(length), None, 0) != 0:
        return ctypes.get_errno(), b""
    return 0, buffer.raw[:length.value] if length.value < size else None


def _darwin_sample(pid: int):
    import errno
    code, info = _darwin_sysctl([1, 14, 1, pid], 4096)  # CTL_KERN, KERN_PROC, KERN_PROC_PID
    if code == errno.ESRCH or (code == 0 and info == b""):
        return ABSENT
    if code != 0 or not info or len(info) < 48 or struct.unpack_from("i", info, 40)[0] != pid:
        return UNKNOWN
    seconds, micro = struct.unpack_from("qi", info, 0)  # p_starttime
    code, args = _darwin_sysctl([1, 49, pid], 1 << 20)  # KERN_PROCARGS2
    if code == errno.ESRCH:
        return ABSENT
    if code != 0 or not args or len(args) < 8:
        return UNKNOWN
    argc = struct.unpack_from("i", args, 0)[0]
    rest = args[4:]
    end = rest.find(b"\0")
    if end < 0 or argc < 1:
        return UNKNOWN
    rest = rest[end:].lstrip(b"\0").split(b"\0")
    if len(rest) < argc + 1:
        return UNKNOWN
    return ProcInfo("%d.%06d" % (seconds, micro), tuple(part.decode("utf-8", "surrogateescape") for part in rest[:argc]))


def _ps_sample(pid: int):
    """Fallback: one `ps` call (coherent start and command), fixed locale, status checked, never truncated."""
    env = {"LC_ALL": "C", "LANG": "C", "PATH": "/bin:/usr/bin"}
    try:
        done = subprocess.run(["/bin/ps", "-ww", "-o", "lstart=", "-o", "command=", "-p", str(pid)], capture_output=True,
                              text=True, stdin=subprocess.DEVNULL, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN
    line = done.stdout.strip("\n")
    if done.returncode == 1 and not line.strip() and not done.stderr.strip():
        return ABSENT
    if done.returncode != 0 or len(line) < 26:
        return UNKNOWN
    return ProcInfo(line[:24].strip(), tuple(line[25:].strip().split(" ")))


def process_info(pid: int):
    """ProcInfo (kernel start identifier, exact argv), ABSENT (confirmed gone) or UNKNOWN (could not tell)."""
    try:
        if sys.platform.startswith("linux"):
            return _linux_sample(pid)
        if sys.platform == "darwin":
            first = _darwin_sample(pid)  # never mixed with `ps` text: a start identifier has one source per system
            return first if first in (ABSENT, UNKNOWN) or _darwin_sample(pid) == first else UNKNOWN
    except (OSError, ValueError, AttributeError, struct.error):
        return UNKNOWN
    return _ps_sample(pid)


class ProcessGone(Exception):
    """The process this handle was opened on has already ended."""


class ProcessHandle:
    """A handle on ONE process generation: opened before the identity checks, signalled only through itself.
    Linux: a pidfd (the kernel refuses a signal once that process has gone, even if its pid was reused). macOS: a kqueue
    exit watch on that process, checked immediately before the signal. Anything else: `open_handle` raises OSError and the
    caller refuses automatic replacement."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.fd = -1
        self.kq = None
        if hasattr(os, "pidfd_open"):
            try:
                self.fd = os.pidfd_open(pid)
            except ProcessLookupError as error:
                raise ProcessGone() from error
        elif hasattr(select, "kqueue"):
            self.kq = select.kqueue()
            try:
                self.kq.control([select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                               select.KQ_NOTE_EXIT)], 0, 0)
            except ProcessLookupError as error:
                self.kq.close()
                raise ProcessGone() from error
            except BaseException:
                self.kq.close()
                raise
        else:
            raise OSError("no generation-bound process handle on this system")

    def gone(self, timeout: float = 0.0) -> bool:
        if self.fd >= 0:
            return bool(select.select([self.fd], [], [], timeout)[0])
        done = bool(self.kq.control(None, 1, timeout))
        if done:
            try:
                os.waitpid(self.pid, os.WNOHANG)  # a child of this process is reaped, so it never lingers
            except ChildProcessError:
                pass
        return done

    def terminate(self) -> None:
        if self.gone():
            raise ProcessGone()
        if self.fd >= 0:
            signal.pidfd_send_signal(self.fd, signal.SIGTERM)
        else:
            os.kill(self.pid, signal.SIGTERM)

    def wait(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.gone(0.1):
                return True
        return self.gone()

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
        if self.kq is not None:
            self.kq.close()
            self.kq = None


def open_handle(pid: int) -> ProcessHandle:
    return ProcessHandle(pid)


def start_hash(start: str) -> str:
    return hashlib.sha256(start.encode()).hexdigest()[:12]


def _alive(pid: int) -> bool:
    try:
        if os.waitpid(pid, os.WNOHANG)[0] == pid:  # a core this process started and that has ended: reaped, not alive
            return False
    except ChildProcessError:
        pass  # not our child
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def hello(socket_path: str, token: str | None = None, timeout: float = 2.0, verify=None):
    """One `initialize` on the core's socket: (reply dict, the peer's pid) or None. `verify(pid)` runs on the CONNECTED
    socket's peer before anything, the token included, is sent; a False answer sends nothing and returns None. The reply
    must be the JSON-RPC answer to this request (jsonrpc 2.0, id 1, a result or an error object)."""
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(timeout)
    try:
        sock.connect(socket_path)
        pid = effects.attest().clone_module("core_api").peer_pid(sock)
        if verify is not None and not verify(pid):
            return None
        params = {"protocol": PROTOCOL, **({"token": token} if token else {})}
        sock.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params}) + "\n").encode())
        data = b""
        while not data.endswith(b"\n") and len(data) < 65536:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        reply = json.loads(data.decode("utf-8"))
        if not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0" or reply.get("id") != 1 \
                or not isinstance(reply.get("result", reply.get("error")), dict):
            return None
        return reply, pid
    except (OSError, ValueError):
        return None
    finally:
        sock.close()


CORE_SUFFIX = ("native-package", ".codex", "orchestration", "codex_agents", "core_api.py")


class Session:
    def __init__(self, *, python: str, state_root=None, minter=None, pid: int | None = None, process=process_info,
                 hello_function=hello, open_handle_function=None) -> None:
        self.python = python
        self.state_root = state_root
        self.minter = minter
        self.pid = os.getpid() if pid is None else pid
        self.process = process
        self.hello = hello_function
        self.open_handle = open_handle_function or open_handle
        self.session_id = secrets.token_hex(8)
        self.label: str | None = None
        self._set_label()
        self.token_id: str | None = None
        self.project: str | None = None
        self.paused = False

    def _set_label(self) -> None:
        info = self.process(self.pid)
        if isinstance(info, ProcInfo):
            self.label = "terminal-session:%s:%d:%s" % (self.session_id, self.pid, start_hash(info.start))

    # Core ----------------------------------------------------------------------------------------------

    def _api(self):
        return effects.attest().clone_module("core_api")

    @staticmethod
    def _records(project) -> Path:
        return Path(project) / ".orch" / "records"

    def _lease_path(self, project) -> Path:
        return self._records(project) / "core.lease"

    def _read_lease(self, project):
        try:
            data = json.loads(self._lease_path(project).read_text("utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _write_lease(self, project, lease: dict) -> None:
        path = self._lease_path(project)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".core.lease.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(lease, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _binding_ok(self, project, lease) -> bool:
        """The lease binds exactly this project, its records and its socket, and records the exact core invocation
        (a core_api.py of ANY download: the recorded launch is validated, never the current clone's path)."""
        argv, script = lease.get("argv"), lease.get("script")
        records = str(self._records(project))
        socket_path = self._api().default_socket_path(project)
        if not isinstance(argv, list) or not all(isinstance(part, str) for part in argv) or not isinstance(script, str) \
                or not os.path.isabs(script) or Path(script).parts[-len(CORE_SUFFIX):] != CORE_SUFFIX \
                or lease.get("python") != (argv[0] if argv else None):
            return False
        python = lease.get("python")
        head = [python, *PYF, script, "--records", records, "--socket", socket_path, "--project", str(project)]
        tail = argv[len(head):]
        return argv[:len(head)] == head and (tail == [] or (len(tail) == 2 and tail[0] == "--state-root")) \
            and lease.get("records") == records and lease.get("socket") == socket_path and lease.get("project") == str(project)

    def _matches_lease(self, project, lease, peer, info) -> bool:
        """The lease, the sampled process (start identifier, exact argv) and the connected socket's peer agree."""
        return bool(lease) and isinstance(lease.get("pid"), int) and peer == lease["pid"] and isinstance(info, ProcInfo) \
            and start_hash(info.start) == lease.get("start") and list(info.argv) == lease.get("argv") \
            and self._binding_ok(project, lease)

    def _verified_peer(self, project, peer) -> bool:
        lease = self._read_lease(project)
        return bool(lease) and isinstance(lease.get("pid"), int) \
            and self._matches_lease(project, lease, peer, self.process(lease["pid"]))

    def _start_core(self, project, socket_path: str, digest: str) -> int:
        records = self._records(project)
        records.mkdir(mode=0o700, parents=True, exist_ok=True)
        script = (effects.CLONE / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
                  / "codex_agents" / "core_api.py")
        command = [self.python, *PYF, str(script), "--records", str(records), "--socket", socket_path,
                   "--project", str(project)]
        if self.state_root:
            command += ["--state-root", str(self.state_root)]
        log = os.open(str(records / "core.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        finally:
            os.close(log)
        deadline = time.monotonic() + READY_SECONDS
        refused = []

        def only_child(peer) -> bool:
            if peer == child.pid:
                return True
            refused.append(peer)
            return False
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise Refusal("core_not_started", "This project's core service stopped while starting.",
                              "Look at core.log in the project's .orch/records folder, fix what it names, then try again.")
            answer = self.hello(socket_path, verify=only_child)
            if refused or (answer is not None and answer[1] != child.pid):
                child.terminate()
                raise Refusal("core_unidentified", "Something other than the core just started answered on this project's "
                              "core socket.", "Stop that program (or remove " + socket_path
                              + " if it is a leftover), then try again.")
            if answer is not None and "result" in answer[0]:
                info = self.process(child.pid)
                if not isinstance(info, ProcInfo):
                    child.terminate()
                    raise Refusal("core_not_ready", "This project's core service could not be identified.",
                                  "Try again; if it keeps failing, look at core.log in the project's .orch/records folder.")
                self._write_lease(project, {"schema": 2, "pid": child.pid, "start": start_hash(info.start),
                                            "release": release(), "digest": digest, "socket": socket_path,
                                            "project": str(project), "records": str(records), "python": info.argv[0],
                                            "script": str(script), "argv": list(info.argv), "engine_pid": self.pid})
                return child.pid
            time.sleep(0.1)
        child.terminate()
        raise Refusal("core_not_ready", "This project's core service did not answer in time.",
                      "Try again; if it keeps failing, look at core.log in the project's .orch/records folder.")

    def _stop_managed(self, project, lease) -> None:
        """Stop an outdated managed core through a handle bound to ITS process generation, opened before the identity is
        checked again. Without such a handle the replacement is refused with what to do (never a bare pid signal)."""
        manual = Refusal("core_replace_manual", "The earlier core service for this project cannot be replaced automatically "
                         "here.", "Close the CoCoLo windows for this project, stop its core service, then try again.")
        pid = lease["pid"]
        try:
            handle = self.open_handle(pid)
        except ProcessGone:
            return
        except OSError as error:
            raise manual from error
        try:
            info = self.process(pid)
            if not isinstance(info, ProcInfo) or start_hash(info.start) != lease.get("start") \
                    or list(info.argv) != lease.get("argv") or not self._binding_ok(project, lease):
                raise Refusal("core_unidentified", "The earlier core service for this project can no longer be identified.",
                              "Stop that program, then try again. CoCoLo will not touch it.")
            try:
                handle.terminate()
            except ProcessGone:
                return
            if not handle.wait(STOP_SECONDS):
                raise Refusal("core_will_not_stop", "The earlier core service for this project did not stop.",
                              "Close any window still using it, wait a minute, then try again.")
        finally:
            handle.close()

    def ensure_core(self, project) -> str:
        """ONE-13a: a running core of this release for the project, or a Refusal. Returns the socket path."""
        api = self._api()
        socket_path = api.default_socket_path(project)
        digest = runtime_digest()
        answer = self.hello(socket_path) if os.path.lexists(socket_path) else None
        if answer is None:
            self._start_core(project, socket_path, digest)
            return socket_path
        reply, peer = answer
        lease = self._read_lease(project)
        info = self.process(lease["pid"]) if lease and isinstance(lease.get("pid"), int) else None
        if not self._matches_lease(project, lease, peer, info):
            raise Refusal("core_unidentified", "Something is listening on this project's core socket that CoCoLo "
                          "cannot identify as its own.", "Stop that program (or remove " + socket_path
                          + " if it is a leftover), then try again. CoCoLo will not touch it.")
        if "result" not in reply or reply["result"].get("protocol") != PROTOCOL:
            raise Refusal("core_incompatible", "This project's core service speaks another protocol.",
                          "Update this project, or close the window that started it, then try again.")
        if lease.get("release") != release() or lease.get("digest") != digest:
            self._stop_managed(project, lease)  # a managed core of an older runtime: replaced before Home
            self._start_core(project, socket_path, digest)
        return socket_path

    # Tokens ---------------------------------------------------------------------------------------------

    def _mint(self, project) -> str:
        records = self._records(project)
        mint = self.minter or self._api().mint_token
        return mint(str(records), "owner", self.label)

    def sweep_stale(self, project) -> int:
        """ONE-13b: revoke session tokens whose engine process is provably gone; a shared label alone is never proof."""
        api = self._api()
        removed = []

        def mutate(tokens):
            keep = []
            for row in tokens:
                match = LABEL.fullmatch(str(row.get("label", ""))) if isinstance(row, dict) else None
                if match and row.get("label") != self.label:
                    info = self.process(int(match.group(2)))
                    # only confirmed absence or a confirmed other generation revokes; unknown keeps the token
                    if info is ABSENT or (isinstance(info, ProcInfo) and start_hash(info.start) != match.group(3)):
                        removed.append(row["id"])
                        continue
                keep.append(row)
            tokens[:] = keep
        api._locked_tokens(str(self._records(project)), mutate)
        return len(removed)

    def _revoke_own(self, project) -> None:
        if self.token_id is not None:
            self._api().revoke_token(str(self._records(project)), self.token_id)
            self.token_id = None

    # Public methods -------------------------------------------------------------------------------------

    def open(self, project) -> dict:
        """The engine's `session.open`: {"version_case", "action", "socket", "session_id", "token"} (token and socket
        only for an equal version). Raises Refusal for a core that cannot be started or identified."""
        if self.paused:
            raise Refusal("session_paused", "An update is running.", "Wait for it to finish; the session reopens after it.")
        if self.label is None:
            self._set_label()
        if self.label is None:
            raise Refusal("session_unidentified", "This window's own process could not be identified.",
                          "Close this window and open CoCoLo again.")
        project = os.path.realpath(project)
        case = version_case(project)
        reply = {"version_case": case["case"], "action": case["action"], "release": case["release"],
                 "installed": case["installed"]}
        if case["case"] != "equal":
            return reply
        if self.project not in (None, project):
            self._revoke_own(self.project)
        socket_path = self.ensure_core(project)
        self.sweep_stale(project)
        token = self._mint(project)
        previous, self.token_id = self.token_id, self._api()._hash_token(token)
        if previous is not None:  # rotate: only this session's own earlier token goes
            self._api().revoke_token(str(self._records(project)), previous)
        self.project = project
        refused = []

        def managed_peer(peer) -> bool:  # checked on the connected socket, before the token is sent
            ok = self._verified_peer(project, peer)
            if not ok:
                refused.append(peer)
            return ok
        answer = self.hello(socket_path, token, verify=managed_peer)
        if refused or (answer is not None and not self._verified_peer(project, answer[1])):
            self._revoke_own(project)
            raise Refusal("core_unidentified", "The listener on this project's core socket changed and CoCoLo cannot "
                          "identify it as its own.", "Stop that program (or remove " + socket_path
                          + " if it is a leftover), then try again. CoCoLo sent it nothing.")
        result = answer[0].get("result", {}) if answer is not None else {}
        if result.get("scope") != "owner" or result.get("protocol") != PROTOCOL:
            self._revoke_own(project)
            raise Refusal("core_not_ready", "This project's core service did not accept the session.",
                          "Try again; if it keeps failing, look at core.log in the project's .orch/records folder.")
        reply.update(socket=socket_path, session_id=self.session_id, token=token)
        return reply

    def close(self) -> dict:
        """End of the session: this session's token is revoked, no other."""
        if self.project is not None:
            self._revoke_own(self.project)
        return {"closed": True}

    def begin_update(self) -> dict:
        """The terminal stops using the core while an update runs; the token is kept only by the terminal."""
        self.paused = True
        return {"paused": True}

    def finish_update(self, project) -> dict:
        """After an update (or its rollback): verify the version and the core against the resulting runtime, replace an
        outdated managed core, rotate this session's token, then the terminal may go on to Home."""
        self.paused = False
        return self.open(project)
