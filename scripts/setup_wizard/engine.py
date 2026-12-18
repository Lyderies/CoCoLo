"""ONE-2, ONE-7, ONE-7a, ONE-8, ONE-9, ONE-9c, ONE-10, ONE-11, ONE-15: the setup engine and its duplex protocol.

`setup.sh --engine` runs this in ONE long-lived process per window. Descriptors 0-2 stay the real terminal (passphrase
prompts read and write it directly); the protocol is newline-delimited JSON-RPC 2.0 on descriptor 3 (requests in) and
descriptor 4 (replies and notifications out). The engine has ONE thread and no reader thread: a cooperative event pump
(`Engine.pump`) drains the bounded writer, detects end of input, dispatches answers and refuses concurrent mutations.
It runs in the initialization wait, in every question wait, in every child wait (`Terminal._idle`) and, through ONE interval
timer (`Engine.servicing`), while an in-process operation or a spinner-less helper child blocks.

Maximum servicing interval (ONE-7a): SERVICE_INTERVAL (0.25 s) on EVERY path of a run: the timer's signal handler runs
between bytecodes on the main thread (a blocking system call is interrupted for it and resumed), skips itself when the pump,
a write or a dispatch is already running (no re-entry), and is off during a tty hand-over. The only time it cannot run is a
single long C call that makes no system call and never returns to the interpreter. Writer backpressure waits (a full queue)
keep reading into the input buffer and are bounded by the 10 s stall deadline. Cancellation does not need the pipe: it is
SIGTERM (ONE-9). A lost terminal inside a protected scope or in the final proof/cleanup never unwinds them (see `Channel.lose`)."""

import contextlib
import hashlib
import io
import json
import os
import signal
import stat
import sys
import time
from collections import deque

from . import effects, flow, inproc
from .terminal import NO_COLOURS, Stop, Terminal, _UNSHOWN_IN_BODY, shown

PROTOCOL = 1
LINE_CAP = 1 << 20  # one request line, newline included (the core API's default request line cap is 1 MiB)
QUEUE_LIMIT = 64  # messages waiting for fd 4
STALL_SECONDS = 10.0  # a write that cannot make progress for this long = the terminal is lost
INIT_SECONDS = 10.0  # `initialize` (with the source preload) must arrive in this time
SERVICE_INTERVAL = 0.25
RPC_CODES = {"parse_error": -32700, "invalid_request": -32600, "method_not_found": -32601,
             "invalid_params": -32602, "internal_error": -32603}  # the core API's (codex_agents/core_api.py:119)
APP_ERROR = -32000
MUTATING = ("setup.run", "update.run", "install.reviewed")
CHANGED_TEXT = "Some changes may have completed; check this project before continuing."


class TerminalLost(BaseException):
    """A BaseException, so the wizard's catch-alls cannot swallow it. End of input, a write that cannot finish in time, or no `initialize` in time: handled like SIGTERM (ONE-9)."""


class PreviewChanged(BaseException):
    """The plan changed after the preview question was asked: its answer authorises nothing (ONE-7)."""


class Declined(Exception):
    """The terminal answered a request with an error."""


class Channel:
    """One bounded writer and one line reader over two non-blocking descriptors (ONE-11)."""

    def __init__(self, rfd: int, wfd: int, stall: float) -> None:
        os.set_blocking(rfd, False)
        os.set_blocking(wfd, False)
        self.rfd, self.wfd, self.stall = rfd, wfd, stall
        self.queue: deque = deque()
        self.partial = b""
        self.since = None  # monotonic time of the last write that made no progress
        self.inbuf = b""
        self.discarding = False
        self.dead = False
        self.busy = 0  # a write, read or dispatch is running: the timer's pump must not re-enter
        self.hold = 0  # > 0: final proof / cleanup: a loss is noted, never raised
        self.on_loss = None
        self.service = None  # the engine's pump: called while a push waits for room, so dispatch never stops (ONE-7a)
        self.nested = lambda: False  # True while the pump itself is running (its replies must not wait for room)
        self.lost_why = ""

    def deferred(self) -> bool:
        return self.hold > 0 or inproc._PROTECTED[0] > 0

    def lose(self, why: str):
        """The terminal is gone (end of input, a failed or stalled write). Inside a protected scope or the final proof/
        cleanup nothing is raised: the channel is marked dead, UI writes are dropped, and (in a scope) the cancellation is
        latched so the scope finishes or rolls back through its own journal first (ONE-9). Anywhere else it is raised."""
        first = not self.dead
        self.dead = True
        self.lost_why = self.lost_why or why
        self.queue.clear()
        self.partial = b""
        if self.deferred():
            if first and self.on_loss is not None:
                self.on_loss()
            return
        raise TerminalLost(why)

    def push(self, message: dict) -> None:
        if self.dead:
            return
        data = json.dumps(message, separators=(",", ":")).encode() + b"\n"
        self.busy += 1
        try:
            nested = self.nested()
            while len(self.queue) >= (2 * QUEUE_LIMIT if nested else QUEUE_LIMIT) and not self.dead:  # overflow: wait for room
                import select
                select.select([self.rfd], [self.wfd], [], 0.05)
                self.fill()  # keep reading while we wait: the terminal may be blocked writing to us
                self.flush()
                if self.service is not None and not nested and not self.dead:
                    self.busy -= 1  # the waiting push is not a reason to hold the pump back: dispatch what arrived
                    try:
                        self.service()
                    finally:
                        self.busy += 1
            if not self.dead:
                self.queue.append(data)
                self.flush()
        finally:
            self.busy -= 1

    def fill(self) -> None:
        """Read what has arrived into the input buffer, without interpreting it (bounded)."""
        if self.dead or len(self.inbuf) > 2 * LINE_CAP:
            return
        try:
            chunk = os.read(self.rfd, 65536)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            return self.lose("input failed")
        if chunk == b"":
            return self.lose("end of input")
        self.inbuf += chunk

    def pending(self) -> bool:
        return bool(self.partial or self.queue)

    def flush(self) -> None:
        if self.dead:
            return
        progressed = False
        while self.partial or self.queue:
            if not self.partial:
                self.partial = self.queue.popleft()
            try:
                count = os.write(self.wfd, self.partial)
            except BlockingIOError:
                break
            except OSError:
                return self.lose("the terminal stopped reading")
            self.partial = self.partial[count:]
            progressed = progressed or count > 0
        now = time.monotonic()
        if not self.pending() or progressed:
            self.since = now if self.pending() else None
        elif self.since is None:
            self.since = now
        elif now - self.since > self.stall:
            return self.lose("the terminal did not read for %g s" % self.stall)

    def poll(self, timeout: float) -> list:
        """Service the writer and read what has arrived: parsed messages, or ("error", id, code, text)."""
        import select
        if self.dead:
            if self.deferred():
                return []
            raise TerminalLost(self.lost_why or "the terminal is gone")
        self.busy += 1
        try:
            ready, writable, _ = select.select([self.rfd], [self.wfd] if self.pending() else [], [], max(timeout, 0))
            if writable or self.pending():
                self.flush()
            if ready and not self.dead:
                self.fill()
        finally:
            self.busy -= 1
        found: list = []
        while True:
            if self.discarding:
                cut = self.inbuf.find(b"\n")
                if cut < 0:
                    self.inbuf = b""
                    break
                self.inbuf, self.discarding = self.inbuf[cut + 1:], False
            cut = self.inbuf.find(b"\n")
            if cut < 0:
                if len(self.inbuf) >= LINE_CAP:
                    self.inbuf, self.discarding = b"", True
                    found.append(("error", None, "too_large", "request line is too large"))
                break
            line, self.inbuf = self.inbuf[:cut], self.inbuf[cut + 1:]
            if cut + 1 > LINE_CAP:
                found.append(("error", None, "too_large", "request line is too large"))
                continue
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except (ValueError, RecursionError):
                found.append(("error", None, "parse_error", "not JSON"))
                continue
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                found.append(("error", None, "invalid_request", "not a JSON-RPC 2.0 object"))
                continue
            found.append(message)
        return found


class Engine:
    def __init__(self, rfd: int = 3, wfd: int = 4, *, stall_seconds: float = STALL_SECONDS, reviewed=None,
                 preload=None, session=None) -> None:
        self.channel = Channel(rfd, wfd, stall_seconds)
        self.state = "starting"  # starting -> ready -> running <-> handover; cancelling; ready again after a run
        self.reviewed = reviewed
        self.preload = inproc.preload if preload is None else preload
        self._session = session  # U2c's Session (session.open / close, update lifecycle); built on first use
        self.init_end = None  # absolute monotonic deadline of `initialize`, preload included
        self.channel.on_loss = self.latch_loss
        self.channel.service = lambda: self.pump(0)
        self.channel.nested = lambda: self._in_pump
        self.serviced: list = []  # monotonic times at which the timer's pump handled a message (tests, diagnostics)
        self.scope_outcomes: list = []  # one record per protected scope of the run: scope, outcome, cancelled
        self._in_pump = False
        self.runs = 0
        self.run_id = ""
        self.qn = 0
        self.issued: set = set()
        self.answered: set = set()
        self.pending = None
        self.digests: dict = {}
        self.seen_ids: set = set()  # mutating request ids: never run twice, never retried (ONE-11)
        self.run_queue: deque = deque()
        self.closing = False
        self.pid = os.getpid()

    # Sending -------------------------------------------------------------------------------------------

    def notify(self, method: str, params: dict) -> None:
        self.channel.push({"jsonrpc": "2.0", "method": method, "params": params})

    def reply(self, ident, result: dict) -> None:
        self.channel.push({"jsonrpc": "2.0", "id": ident, "result": result})

    def error(self, ident, code: str, text: str, action: str = "", **extra) -> None:
        data = {"code": code, **({"action": action} if action else {}), **extra}
        self.channel.push({"jsonrpc": "2.0", "id": ident, "error": {
            "code": RPC_CODES.get(code, APP_ERROR), "message": text, "data": data}})

    @property
    def session(self):
        """The window's session with the project's core (ONE-14): one per engine, built on first use."""
        if self._session is None:
            from .session import Session
            self._session = Session(python=os.environ.get("COCOLO_PYTHON") or sys.executable)
        return self._session

    def set_state(self, state: str) -> None:
        self.state = state
        self.notify("run.state", {"state": state, "protected": bool(inproc._PROTECTED[0])})

    # Receiving -----------------------------------------------------------------------------------------

    def pump(self, timeout: float = SERVICE_INTERVAL) -> None:
        """The one event pump (ONE-7a): drain writes, detect end of input, dispatch what arrived. With the terminal lost
        (cleanup and the proof still run, UI writes ignored) it only waits."""
        if self._in_pump:
            return
        self._in_pump = True
        try:
            self._pump(timeout)
        finally:
            self._in_pump = False

    def _pump(self, timeout: float) -> None:
        if self.channel.dead:
            if self.channel.deferred():
                time.sleep(min(timeout, 0.15))
                return
            raise TerminalLost(self.channel.lost_why or "the terminal is gone")
        for item in self.channel.poll(timeout):
            if isinstance(item, tuple):
                self.error(item[1], item[2], item[3])
            elif "method" in item and "id" in item:
                self.serviced.append(time.monotonic())
                self.dispatch(item)
            elif "method" in item:
                continue  # a notification from the terminal: nothing is defined for the engine
            elif "id" in item and ("result" in item or "error" in item):
                self.answer(item)
            else:
                self.error(item.get("id"), "invalid_request", "not a request or a reply")

    def dispatch(self, message: dict) -> None:
        ident, method = message["id"], message["method"]
        params = message.get("params", {})
        if isinstance(ident, bool) or not isinstance(ident, (int, str)) or not isinstance(method, str):
            return self.error(None, "invalid_request", "the id must be a number or a string")
        if not isinstance(params, dict):
            return self.error(ident, "invalid_params", "params must be an object")
        if method == "initialize":
            if self.state != "starting":
                return self.error(ident, "invalid_request", "initialize only once, first")
            if params.get("protocol") != PROTOCOL:
                return self.error(ident, "version_mismatch", "engine protocol %d" % PROTOCOL)
            try:
                self.preload(self.check_init)
            except Stop as stop:  # CANCEL-1: Contaminated is a Stop (a BaseException): a protocol reply, never a crash
                return self.error(ident, "unavailable", stop.message or "the engine could not load its code (%s)" % type(stop).__name__)
            except Exception as exc:  # noqa: BLE001 - the plain reason goes to the terminal
                return self.error(ident, "unavailable", "the engine could not load its code (%s)" % type(exc).__name__)
            self.check_init()  # the deadline includes the preload: no ready reply after it
            self.reply(ident, {"protocol": PROTOCOL, "release": release(), "engine_pid": self.pid})
            self.state = "ready"
            return None
        if self.state == "starting":
            return self.error(ident, "invalid_request", "initialize first")
        if method in MUTATING:
            if ident in self.seen_ids:
                return self.error(ident, "conflict", "this request id was already received; it is never retried")
            if self.state != "ready" or self.run_queue:
                return self.error(ident, "busy", "another run is in progress")
            problem = self.params_problem(method, params)
            if problem:
                return self.error(ident, "invalid_params", problem)
            self.seen_ids.add(ident)
            self.run_queue.append(message)
            return None
        if method == "shutdown":
            if self.state != "ready" or self.run_queue:
                return self.error(ident, "busy", "a run is in progress")
            self.reply(ident, {})
            self.closing = True
            return None
        if method in ("session.open", "session.close"):
            if self.state != "ready" or self.run_queue:
                return self.error(ident, "busy", "a run is in progress")
            return self.serve_session(ident, method, params)
        if self.state != "ready":
            return self.error(ident, "busy", "a run is in progress")
        return self.error(ident, "method_not_found", method)

    def control(self, project: str) -> bool | None:
        """The authoritative control-project answer (the reviewed adapter's own report): True, False, or None when unknown (no
        adapter, i.e. no trusted control-project record yet, or an unreadable report; decisions 607, 834). session.open sends it
        as is, so the terminal sees null, never a guessed false."""
        from .terminal_actions import control_answer
        return control_answer(project, None if self.reviewed is None else self.reviewed.inspect)

    def update_refusal(self, project: str) -> str:
        """F4 enforced by the engine itself (F4-ONE, decisions 825, 834): an update never replaces the control project's runtime
        (it goes only through install.reviewed), and an unknown answer refuses too (fail-closed, decision 607). "" when the
        update may start. Used by update.run and, through EngineWizard.update_refusal, by setup.run's own Update choice."""
        answer = self.control(project)
        if answer is True:
            return ("This is the control project: it updates only through a reviewed install, so nothing was changed. "
                    "Choose Reviewed install.")
        if answer is None:
            from .steps import update_command
            return ("The control project could not be identified here, so Update is closed in this window and nothing was "
                    "changed. If this is not the control project, update it from the CoCoLo folder with: %s "
                    "(the control project updates only through a reviewed install)." % update_command(project))
        return ""

    def serve_session(self, ident, method: str, params: dict) -> None:
        """session.open {project} -> {version_case, action, release, installed[, socket, session_id, token]}; refusals are errors
        with data {code, action}; session.close {} ends this session's token only (ONE-13, ONE-13b, ONE-14)."""
        from .session import Refusal
        try:
            if method == "session.close":
                if params:
                    return self.error(ident, "invalid_params", "session.close takes no parameters")
                return self.reply(ident, self.session.close())
            problem = self.params_problem("update.run", params)
            if problem:
                return self.error(ident, "invalid_params", problem)
            control = self.control(params["project"])
            return self.reply(ident, {**self.session.open(params["project"]), "control_project": control})
        except Refusal as refusal:
            return self.error(ident, refusal.code, refusal.message, refusal.action,
                              control_project=self.control(params.get("project", "")))
        except TerminalLost:
            raise
        except Exception as exc:  # noqa: BLE001 - plain words out, never a traceback
            return self.error(ident, "internal_error", "The session could not be opened (%s)." % type(exc).__name__,
                              "Close this window and open CoCoLo again.")

    def check_init(self) -> None:
        if self.init_end is not None and time.monotonic() >= self.init_end:
            self.channel.lose("initialize (with the source preload) took longer than %g s" % INIT_SECONDS)
            raise TerminalLost("initialize deadline")

    @staticmethod
    def params_problem(method: str, params: dict) -> str:
        allowed = {"setup.run": {"project"}, "update.run": {"project"}, "install.reviewed": {"project"}}[method]
        if set(params) - allowed:
            return "only " + ", ".join(sorted(allowed)) + " is accepted"
        project = params.get("project")
        if project is None and method == "setup.run":
            return ""
        if not isinstance(project, str) or not project.startswith("/") or "\0" in project or len(project) > 4096:
            return "project must be an absolute path"
        return ""

    # Questions -----------------------------------------------------------------------------------------

    def next_qid(self, digest=None) -> str:
        """`<run>:<n>`, run scoped and single use; a preview question's id also carries the plan digest (ONE-7)."""
        self.qn += 1
        stem = "%s:%d" % (self.run_id, self.qn)
        qid = stem if digest is None else "%s:%s" % (stem, digest())
        self.digests[qid] = (stem, digest, None if digest is None else digest())
        self.issued.add(qid)
        return qid

    def send_request(self, method: str, params: dict, qid: str, validate=None) -> None:
        if self.channel.dead:
            raise TerminalLost("the terminal is gone")
        stem, digest, at = self.digests[qid]
        self.pending = {"qid": qid, "stem": stem, "digest": digest, "at": at, "validate": validate, "done": False,
                        "result": None, "declined": None, "changed": False}
        self.channel.push({"jsonrpc": "2.0", "id": qid, "method": method, "params": {**params, "qid": qid}})

    def wait_answer(self, qid: str, validate=None):
        pending = self.pending
        if validate is not None:
            pending["validate"] = validate
        while not pending["done"]:
            if self.channel.dead:
                raise TerminalLost("the terminal is gone")
            self.pump(SERVICE_INTERVAL)
        self.pending = None
        if pending["changed"]:
            raise PreviewChanged(qid)
        if pending["declined"] is not None:
            raise Declined(pending["declined"])
        return pending["result"]

    def ask(self, method: str, params: dict, validate, digest=None):
        if digest is not None and validate is None:
            raise ValueError("a preview question needs its validator")
        qid = self.next_qid(digest)
        self.send_request(method, params, qid, validate)  # the validator is in place before the question can be answered
        return self.wait_answer(qid, validate)

    def reject(self, qid, reason: str) -> None:
        self.notify("ui.rejected", {"qid": str(qid)[:80], "reason": reason})

    def answer(self, message: dict) -> None:
        qid, pending = message["id"], self.pending
        if isinstance(qid, str) and qid in self.answered:
            return self.reject(qid, "duplicate")
        if pending is not None and qid == pending["qid"]:
            if "error" in message:
                error = message.get("error")
                text = error.get("message", "declined") if isinstance(error, dict) else error
                pending.update(done=True, declined=str(text)[:200])
                self.answered.add(qid)
                return
            if pending["digest"] is not None and pending["digest"]() != pending["at"]:
                pending.update(done=True, changed=True)  # the preview changed: this answer authorises nothing
                self.answered.add(qid)
                return
            result = message.get("result")
            if pending["digest"] is not None and pending["validate"] is None:
                return self.reject(qid, "invalid")  # a preview answer is never accepted unchecked
            if pending["validate"] is not None and not pending["validate"](result):
                return self.reject(qid, "invalid")  # the question stays open
            pending.update(done=True, result=result)
            self.answered.add(qid)
            return
        key = qid if isinstance(qid, str) else None
        if key in self.answered:
            return self.reject(qid, "duplicate")
        if key is not None and (key in self.issued or (pending is not None and key.startswith(pending["stem"] + ":"))):
            return self.reject(qid, "stale")
        return self.reject(qid, "unknown")

    # Main loop -----------------------------------------------------------------------------------------

    def serve_until_ready(self, deadline: float = INIT_SECONDS) -> None:
        end = time.monotonic() + deadline
        self.init_end = end
        while self.state == "starting":
            if time.monotonic() >= end:
                self.channel.lose("no initialize in %g s" % deadline)
            self.pump(min(SERVICE_INTERVAL, max(end - time.monotonic(), 0.01)))

    def next_run_request(self, deadline=None):
        end = None if deadline is None else time.monotonic() + deadline
        while True:
            if self.run_queue:
                return self.run_queue.popleft()
            if self.closing:
                return None
            if end is not None and time.monotonic() >= end:
                raise TimeoutError("no run request")
            self.pump(SERVICE_INTERVAL)

    def serve(self) -> int:
        """The engine's whole life. 0 after `shutdown`, 130 when the terminal is lost or the engine is cancelled idle."""
        saved = {n: signal.getsignal(n) for n in inproc.CANCEL_SIGNALS}

        def idle(signum, frame):
            raise SystemExit(130)
        try:
            for number in saved:
                signal.signal(number, idle)
            self.serve_until_ready()
            while True:
                message = self.next_run_request()
                if message is None:
                    self.drain()
                    return 0
                self.run_request(message)
        except TerminalLost:
            return 130
        except SystemExit as leave:
            return leave.code if isinstance(leave.code, int) else 130
        finally:
            if self._session is not None:  # this session's token goes; no other
                with contextlib.suppress(Exception):
                    self._session.close()
            for number, handler in saved.items():
                with contextlib.suppress(Exception):
                    signal.signal(number, handler)

    def drain(self) -> None:
        while self.channel.pending() and not self.channel.dead:
            self.channel.poll(0.05)

    # Servicing, loss and protected scopes ---------------------------------------------------------------

    @contextlib.contextmanager
    def servicing(self):
        """ONE-7a: while this is on, a timer pumps the pipe every SERVICE_INTERVAL even though the one thread is blocked in an
        operation or a child wait (see the module docstring)."""
        previous = signal.signal(signal.SIGALRM, self._tick)
        signal.setitimer(signal.ITIMER_REAL, SERVICE_INTERVAL, SERVICE_INTERVAL)
        try:
            yield
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)

    def _tick(self, signum, frame) -> None:
        if self._in_pump or self.channel.busy or self.state in ("handover", "starting"):
            return
        self.pump(0)

    @contextlib.contextmanager
    def hold(self):
        """The final proof and cleanup: a lost terminal is noted (UI writes are dropped), never raised (ONE-9, ONE-6)."""
        self.channel.hold += 1
        try:
            yield
        finally:
            self.channel.hold -= 1

    def latch_loss(self) -> None:
        """The terminal was lost inside a protected scope: it is a cancellation, latched like SIGTERM (ONE-9)."""
        if inproc._PROTECTED[0] > 0:
            inproc._LATCHED.append(signal.SIGTERM)
            self.state = "cancelling"
            if self.scope_outcomes_open():
                self.scope_open["cancelled"] = True

    def scope_outcomes_open(self) -> bool:
        return getattr(self, "scope_open", None) is not None

    def scope_event(self, event: str, scope: str, status) -> None:
        """inproc's protected-scope hook: published to the terminal and kept for the final reply (ONE-9)."""
        if event == "enter":
            self.scope_open = {"scope": scope, "outcome": "running", "cancelled": False}
        elif event == "latched" and self.scope_outcomes_open():
            self.scope_open["cancelled"] = True
        elif event == "exit" and self.scope_outcomes_open():
            record = dict(self.scope_open, outcome="completed" if status == 0 else "failed")
            self.scope_outcomes.append(record)
            self.scope_open = None
        with contextlib.suppress(TerminalLost):
            self.notify("run.state", {"state": self.state, "protected": event != "exit", "scope": scope, "event": event,
                                      **({"outcome": self.scope_outcomes[-1]["outcome"]} if event == "exit" and self.scope_outcomes else {})})

    # Runs ----------------------------------------------------------------------------------------------

    def run_request(self, message: dict) -> None:
        self.runs += 1
        self.run_id, self.qn = "r%d" % self.runs, 0
        self.issued, self.answered, self.pending = set(), set(), None
        method, params = message["method"], message.get("params", {})
        self.set_state("running")
        lost = None
        try:
            result = self.execute(method, params)
        except TerminalLost as exc:
            lost = exc
            result = None
        except Exception as exc:  # noqa: BLE001 - the engine stays up; the reply is honest about what may have happened
            self.state = "finishing"
            self.error(message["id"], "internal_error", "the run failed unexpectedly (%s). %s" % (type(exc).__name__, CHANGED_TEXT))
            self.set_state("ready")
            return
        if lost is not None:
            raise lost
        self.state = "finishing"
        self.reply(message["id"], result)
        if self.channel.dead:  # the terminal was lost during the run (deferred): the engine ends now
            raise TerminalLost(self.channel.lost_why or "the terminal is gone")
        self.set_state("ready")

    @contextlib.contextmanager
    def cancellable(self):
        """ONE-9c: the run's own cancellation (SIGINT, SIGTERM, SIGHUP raise Stop) and, afterwards, the engine's handlers,
        the environment and the working folder put back in an outer finally."""
        saved = {n: signal.getsignal(n) for n in (*inproc.CANCEL_SIGNALS, signal.SIGWINCH)}
        env_key = "COCOLO_SETUP_COMPILED"
        env = os.environ.get(env_key)
        cwd = os.getcwd()

        def on_signal(signum, frame):
            self.state = "cancelling"
            raise Stop(130)
        self.scope_outcomes = []
        inproc.scope_hook = self.scope_event
        try:
            for number in inproc.CANCEL_SIGNALS:
                signal.signal(number, on_signal)
            signal.signal(signal.SIGWINCH, signal.SIG_IGN)
            with self.servicing():
                yield
        finally:
            inproc.scope_hook = None
            for number, handler in saved.items():
                with contextlib.suppress(Exception):
                    signal.signal(number, handler)
            if env is None:
                os.environ.pop(env_key, None)
            else:
                os.environ[env_key] = env
            with contextlib.suppress(OSError):
                os.chdir(cwd)

    def execute(self, method: str, params: dict) -> dict:
        if method == "install.reviewed":
            return self.reviewed_run(params["project"])
        start = params.get("project") or os.getcwd()
        updating = method == "update.run"
        if updating:  # F4: the engine's own control-project check comes first; a refusal starts nothing
            refused = self.update_refusal(start)
            if refused:
                return {"status": "failed", "changed": "none", "project": start, "providers": {}, "protected": [],
                        "summary": [refused]}
        if updating:  # ONE-13a: no terminal traffic to the core while the runtime changes; no pause, no update
            try:
                self.session.begin_update()
            except Exception:  # noqa: BLE001 - nothing started, so nothing to verify; told plainly
                return {"status": "failed", "changed": "none", "project": start, "providers": {}, "protected": [],
                        "summary": ["The update did not start: the session could not be paused, so nothing was changed. "
                                    "Close this window and open CoCoLo again."]}
        session_note = ""
        try:
            term = JsonTerminal(self)
            wizard = EngineWizard(term, start=start, python=os.environ.get("COCOLO_PYTHON") or sys.executable,
                                  owner_path=os.environ.get("COCOLO_OWNER_PATH", ""),
                                  bash_version=os.environ.get("COCOLO_BASH_VERSION", ""), update=updating)
            term.digest = wizard.plan_digest
            code, notes, status, lost = 0, [], None, None
            with self.cancellable():
                try:
                    wizard.main()
                except Stop as stop:
                    code = stop.code
                    notes = [line for line in (stop.message or "").split("\n") if line]
                except PreviewChanged:
                    code, status = 1, "failed"
                    notes = ["The files to change were different when you answered, so nothing was applied. Run setup again."]
                except TerminalLost as exc:
                    lost = exc
                except Exception as exc:  # noqa: BLE001 - reported honestly below
                    code, status = 1, "failed"
                    notes = ["The engine stopped unexpectedly (%s)." % type(exc).__name__]
                finally:
                    with self.hold():
                        wizard.cleanup()
        finally:
            if updating:  # on EVERY exit (done, stopped, lost, any failure): verify the core against the resulting runtime
                session_note = self.finish_session(start)
        if lost is not None:
            raise lost
        if status is None:
            status = "stopped" if code == 130 or (code == 0 and notes == ["Stopped."]) else (
                "done" if code == 0 and not wizard.failed_any else "failed")
        changed = wizard.changed_state()
        summary = [*notes]
        for number in sorted(wizard.note):
            if wizard.note[number] and 0 < number <= len(term.names):
                summary.append("%s: %s" % (term.names[number - 1], wizard.note[number]))
        if status != "done" and changed != "none":
            summary.append(CHANGED_TEXT)
        summary.extend(self.scope_summary())
        if session_note:
            summary.append(session_note)
        return {"status": status, "changed": changed, "project": wizard.project, "providers": wizard.providers_chosen,
                "protected": self.scope_outcomes, "summary": [shown(line)[:300] for line in summary][:40]}

    def finish_session(self, project: str) -> str:
        """After an update (done, stopped or rolled back): the session reopens on what is installed now; a refusal is told, plainly."""
        from .session import Refusal
        try:
            self.session.finish_update(project)
        except Refusal as refusal:
            return (refusal.message + " " + refusal.action).strip()
        except Exception as exc:  # noqa: BLE001
            return "The session could not be reopened (%s); close this window and open CoCoLo again." % type(exc).__name__
        return ""

    def scope_summary(self) -> list:
        """Which protected changes finished before a stop took effect, and how (ONE-9)."""
        return ["The stop arrived during the %s change; it %s first, then the run stopped." % (
            record["scope"], "finished" if record["outcome"] == "completed" else "ended without completing (rolled back "
            "through its own journal where it could)") for record in self.scope_outcomes if record["cancelled"]]

    def reviewed_run(self, project: str) -> dict:
        """ONE-15: today's terminal_actions.dispatch with its own authoritative recheck; nothing from the terminal decides it."""
        from types import SimpleNamespace

        from . import terminal_actions
        captured, real, started = io.StringIO(), sys.stderr, []
        adapter = self.reviewed
        wrapped = None
        if adapter is not None:
            def inspect():
                effects.require_reviewed_owner_state()
                return adapter.inspect()

            def install(control, build):
                started.append(True)
                with self.handover("reviewed install"):
                    sys.stderr = real
                    try:
                        return adapter.install(control, build)
                    finally:
                        sys.stderr = captured
            wrapped = SimpleNamespace(inspect=inspect, install=install)
        code, status = 2, "failed"
        with self.cancellable(), contextlib.redirect_stderr(captured):
            try:
                code = terminal_actions.dispatch(["--reviewed-install", project], wizard=lambda argv: 2, reviewed=wrapped)
                status = "done" if code == 0 else "failed"
            except Stop:
                status = "stopped"
        changed = "none" if not started else ("some" if status == "done" else "unknown")
        summary = [shown(line)[:300] for line in captured.getvalue().split("\n") if line.strip()][:40]
        if status != "done" and changed != "none":
            summary.append(CHANGED_TEXT)
        return {"status": status, "changed": changed, "project": project, "providers": {}, "protected": [],
                "summary": summary}

    @contextlib.contextmanager
    def handover(self, why: str):
        """ONE-8: ask the terminal to stop reading and release the screen; the prompt starts only after it replied. The cleanup
        covers the whole transition: `tty.done` goes out on every exit once the request was sent (the terminal may have
        released its screen), and is idempotent for the terminal."""
        before = self.state
        sent = False
        try:
            qid = self.next_qid()
            sent = True
            self.send_request("tty.handover", {"why": why}, qid)
            self.wait_answer(qid, lambda result: isinstance(result, dict))
            self.set_state("handover")
            yield
        finally:
            if self.state == "handover":
                self.state = before
            if sent:
                with contextlib.suppress(TerminalLost):
                    self.notify("tty.done", {"why": why})
                    self.notify("run.state", {"state": self.state, "protected": False})


def release() -> str:
    try:
        return (effects.CLONE / "packages" / "codex-agents" / "native-package" / "VERSION").read_text("ascii").strip()
    except OSError:
        return ""


class JsonTerminal(Terminal):
    """The wizard's screen as protocol messages (ONE-11): a second Terminal class, the flow code is the same (ONE-12)."""
    confirms_preview = True

    def __init__(self, engine: Engine) -> None:
        self.engine = engine  # before the base class: its step_log setter streams through it
        self.digest = None
        self._log: list = []
        super().__init__(out=io.StringIO(), read=lambda count, timeout: b"", colours=NO_COLOURS,
                         size=lambda: (80, 24))

    # The step log streams as it happens (ONE-10).
    @property
    def step_log(self):
        return self._log

    @step_log.setter
    def step_log(self, value) -> None:
        self._log = _Streaming(self.engine, value)

    def write(self, text: str) -> None:
        pass

    def render(self) -> None:
        name = self.names[self.step - 1] if 0 < self.step <= len(self.names) else ""
        self.engine.notify("ui.step", {"step": self.step, "name": name, "status": {str(k): v for k, v in self.stat.items()}})

    def body(self, text: str) -> None:
        super().body(text)
        self.engine.notify("ui.body", {"text": _UNSHOWN_IN_BODY.sub("", text)})

    def screen_reset(self) -> None:
        super().screen_reset()
        self.engine.notify("ui.reset", {})

    def _list(self, kind: str, text: str) -> None:
        self.engine.notify("ui.list", {"kind": kind, "text": shown(text)})

    def list_add(self, kind: str, text: str) -> None:
        self._list(kind, text)

    def list_sub(self, text: str) -> None:
        self._list("sub", text)

    def list_cmd(self, text: str) -> None:
        self._list("cmd", text)

    def list_plain(self, text: str) -> None:
        self._list("plain", text)

    def list_heading(self, text: str) -> None:
        self._list("heading", text)

    def _title(self) -> str:
        return self.names[self.step - 1] if 0 < self.step <= len(self.names) else ""

    def menu(self, default: int, items: list[str]) -> int:
        count = len(items)
        preview = bool(items) and items[0] == "Install now" and self.digest is not None
        result = self.engine.ask("ui.menu", {"title": self._title(), "items": [shown(i) for i in items], "default": default},
                                 lambda r: isinstance(r, dict) and type(r.get("index")) is int and 0 <= r["index"] < count,
                                 digest=self.digest if preview else None)
        return result["index"]

    def ask_text(self, prompt: str, default: str, *, home: str) -> tuple[str, str]:
        result = self.engine.ask("ui.ask_text", {"prompt": shown(prompt), "default": shown(default)},
                                 lambda r: isinstance(r, dict) and isinstance(r.get("text"), str) and len(r["text"]) <= 4096)
        answer = result["text"] or default
        return flow.steps.expand_home(answer, home), answer

    def toggles(self, state: str, items: list[str]) -> str:
        result = self.engine.ask("ui.toggles", {"state": state, "items": [shown(i) for i in items]},
                                 lambda r: isinstance(r, dict) and isinstance(r.get("state"), str)
                                 and len(r["state"]) == len(state) and set(r["state"]) <= {"0", "1"})
        return result["state"]

    def view_text(self, text: str, title: str) -> None:
        self.engine.ask("ui.view_text", {"title": shown(title), "text": _UNSHOWN_IN_BODY.sub("", text)}, lambda r: True)

    def pause(self) -> None:
        if not self.no_pauses:
            self.engine.ask("ui.pause", {}, lambda r: True)

    def _line(self, complete=lambda text: []):
        self.engine.ask("ui.pause", {}, lambda r: True)
        return ""

    def show_details(self) -> None:
        pass

    def handover(self, why: str):
        return self.engine.handover(why)

    def _idle(self) -> None:
        self.engine.pump(0.15)

    def run_cmd(self, label: str, argv: list[str], **options) -> int:
        self.engine.notify("ui.progress", {"label": shown(label), "state": "start"})
        try:
            return super().run_cmd(label, argv, **options)
        finally:
            self.engine.notify("ui.progress", {"label": shown(label), "state": "end"})

    def run_inproc(self, label: str, execute, **options) -> int:
        self.engine.notify("ui.progress", {"label": shown(label), "state": "start"})
        self.engine.pump(0)
        try:
            return super().run_inproc(label, execute, **options)
        finally:
            self.engine.notify("ui.progress", {"label": shown(label), "state": "end"})
            self.engine.pump(0)


class _Streaming(list):
    """The step log: every line goes to the terminal as `log.line` as it is added (sanitised)."""

    def __init__(self, engine: Engine, items) -> None:
        super().__init__(items)
        self.engine = engine

    def append(self, line: str) -> None:
        super().append(line)
        self.engine.notify("log.line", {"text": shown(str(line))[:400]})


class EngineWizard(flow.Wizard):
    """The wizard with the facts the engine reports: whether a change began, the providers chosen, the plan digest."""

    def __init__(self, term, **options) -> None:
        self.began = False
        self.unknown = False
        self.providers_chosen: dict = {}
        super().__init__(term, **options)

    def note_persisting(self, argv: list[str]) -> None:
        super().note_persisting(argv)
        if self.bytecode_unproven:
            self.began = True

    def record_operation(self, record: dict) -> None:
        super().record_operation(record)
        if str(record.get("outcome", "")).startswith("interrupted"):
            self.unknown = True

    def exit_proof(self):
        with self.t.engine.hold():  # the proof runs under its own deadline, whatever the terminal does (ONE-9, ONE-6)
            return super().exit_proof()

    def plan_digest(self) -> str:
        text = json.dumps([self.project, self.install_opts, [list(entry) for entry in self.plan]], sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:12]

    def changed_state(self) -> str:
        if self.unknown or self.legacy_move_uncertain:
            return "unknown"
        return "some" if self.began or self.install_applied or self.legacy_moved_aside else "none"

    def update_refusal(self, folder: str):
        """F4-ONE finding 4: setup.run on an installed project offers Update (and the walk-through update) in its own menu, and
        both replace the runtime. The engine's control-project refusal comes first there too, before the update pre-check,
        the preview or any install (flow calls this for every existing install, and again right before the first write)."""
        refused = self.t.engine.update_refusal(folder)
        if refused:
            return "control_project", refused.rstrip(".")
        return super().update_refusal(folder)


def main() -> int:
    for number in (3, 4):
        try:
            piped = stat.S_ISFIFO(os.fstat(number).st_mode)
        except OSError:
            piped = False
        if not piped:
            print("setup.sh --engine needs descriptors 3 and 4 to be pipes (the terminal program provides them).",
                  file=sys.stderr)
            return 2
    return Engine(3, 4).serve()

