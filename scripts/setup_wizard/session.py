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

import hashlib
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path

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


def process_info(pid: int):
    """(start text, command line) of a process, or None when there is none."""
    try:
        start = subprocess.run(["/bin/ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL, timeout=10).stdout.strip()
        command = subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                                 stdin=subprocess.DEVNULL, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return (start, command) if start and command else None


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


def hello(socket_path: str, token: str | None = None, timeout: float = 2.0):
    """One `initialize` on the core's socket: (reply dict or error dict, the peer's pid) or None when nothing answers."""
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(timeout)
    try:
        sock.connect(socket_path)
        pid = effects.attest().clone_module("core_api").peer_pid(sock)
        params = {"protocol": PROTOCOL, **({"token": token} if token else {})}
        sock.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params}) + "\n").encode())
        data = b""
        while not data.endswith(b"\n") and len(data) < 65536:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        return json.loads(data.decode("utf-8")), pid
    except (OSError, ValueError):
        return None
    finally:
        sock.close()


class Session:
    def __init__(self, *, python: str, state_root=None, minter=None, pid: int | None = None, process=process_info,
                 hello_function=hello) -> None:
        self.python = python
        self.state_root = state_root
        self.minter = minter
        self.pid = os.getpid() if pid is None else pid
        self.process = process
        self.hello = hello_function
        self.session_id = secrets.token_hex(8)
        info = process(self.pid)
        self.label = "terminal-session:%s:%d:%s" % (self.session_id, self.pid, start_hash(info[0] if info else ""))
        self.token_id: str | None = None
        self.project: str | None = None
        self.paused = False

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

    def _matches_lease(self, project, lease, peer) -> bool:
        """The lease, the process (command line names this clone's core and these records) and the socket's peer agree."""
        if not lease or not isinstance(lease.get("pid"), int) or peer != lease["pid"] or not _alive(lease["pid"]):
            return False
        info = self.process(lease["pid"])
        script = str(effects.CLONE / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
                     / "codex_agents" / "core_api.py")
        return bool(info) and start_hash(info[0]) == lease.get("start") and script in info[1] \
            and str(self._records(project)) in info[1]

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
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise Refusal("core_not_started", "This project's core service stopped while starting.",
                              "Look at core.log in the project's .orch/records folder, fix what it names, then try again.")
            answer = self.hello(socket_path)
            if answer is not None and "result" in answer[0]:
                info = self.process(child.pid)
                self._write_lease(project, {"schema": 1, "pid": child.pid, "start": start_hash(info[0] if info else ""),
                                            "release": release(), "digest": digest, "socket": socket_path,
                                            "project": str(project), "engine_pid": self.pid})
                return child.pid
            time.sleep(0.1)
        child.terminate()
        raise Refusal("core_not_ready", "This project's core service did not answer in time.",
                      "Try again; if it keeps failing, look at core.log in the project's .orch/records folder.")

    def _stop_managed(self, pid: int) -> None:
        os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + STOP_SECONDS
        while time.monotonic() < deadline and _alive(pid):
            time.sleep(0.1)
        if _alive(pid):
            raise Refusal("core_will_not_stop", "The earlier core service for this project did not stop.",
                          "Close any window still using it, wait a minute, then try again.")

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
        if not self._matches_lease(project, lease, peer):
            raise Refusal("core_unidentified", "Something is listening on this project's core socket that CoCoLo "
                          "cannot identify as its own.", "Stop that program (or remove " + socket_path
                          + " if it is a leftover), then try again. CoCoLo will not touch it.")
        if "result" not in reply:
            raise Refusal("core_incompatible", "This project's core service speaks another protocol.",
                          "Update this project, or close the window that started it, then try again.")
        if lease.get("release") != release() or lease.get("digest") != digest:
            self._stop_managed(lease["pid"])  # a managed core of an older runtime: replaced before Home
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
                    pid = int(match.group(2))
                    info = self.process(pid) if _alive(pid) else None
                    if info is None or start_hash(info[0]) != match.group(3):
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
        answer = self.hello(socket_path, token)
        if answer is None or answer[0].get("result", {}).get("scope") != "owner":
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
