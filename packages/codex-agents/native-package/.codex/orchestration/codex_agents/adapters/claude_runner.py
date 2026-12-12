"""RT-18 Claude session transport, ported from a92d479."""
from ..child_launch import child_launch, claude_init_reports_memory, refuse_native
import json
import queue
import signal
import threading
from .. import runner_proc as orch_proc
from ..runner_proc import LINE_MAX
from .runner_transport import Adapter, offer
from ..immutable_import import parse_json


# S47D-K2: each step's wait when a session that reports memory is stopped (SIGTERM, then SIGKILL).
MEMORY_STOP_WAIT_S = 2


class ClaudeTransport(Adapter):
    """One long-lived `claude -p` stream-json process. One turn at a time: a message sent while a turn runs is
    queued here and written by pump() once the runner has accounted that turn's result (A4R-7), so every send has
    exactly one result and the adapter is never idle while a message waits (r4 F4). A stdin write is bounded and a
    failed one ends the session (A4R-4)."""
    provider = "claude"
    SCRUBBED_ENV = ("CLAUDE_CODE_EFFORT_LEVEL", "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS")

    def __init__(self, policy):
        super().__init__(policy)
        self._lock = threading.Lock()
        self._queued = []       # accepted while a turn runs, not yet written
        self._inflight = 0      # written to the process, result not yet polled
        self._write_failed = False
        self._eof_sent = False
        self._reader_closed = threading.Event()

    def argv_for(self, model, effort):
        pol = self.policy
        argv = list(pol.get("command") or ["claude"])
        argv += ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                 "--model", model, "--effort", effort,
                 "--permission-mode", pol.get("permission_mode", "auto"),
                 "--autocompact", str(pol.get("autocompact_tokens", 320000))]
        if pol.get("session_budget_usd"):
            argv += ["--max-budget-usd", str(pol["session_budget_usd"])]
        return child_launch('claude', argv, path='runner').argv

    def start(self, model, effort, cwd, extra_env=None):
        # S47D-A1: managed policy on this machine (managed settings, the managed CLAUDE.md or .claude/rules) refuses
        # the session BEFORE any process is spawned, as it refuses the gated dispatch, the client check and the
        # billing probe. Managed instructions never show in the init frame, so the reader's init check cannot see
        # them. The runner's begin_session reports the reason (start_failed) and starts nothing.
        from .. import bridge
        refusal = bridge.provider_adapter('claude').managed_configuration_refusal(bridge)
        if refusal is not None:
            raise ValueError(refusal)
        refuse_native('claude', 'runner')  # GL-SCOPE-1: the runner's model child is contained, never native
        launch = child_launch('claude', self.argv_for(model, effort), self.env(extra_env), path='runner')
        self.proc = orch_proc.ProcGroup(launch.argv, cwd=str(cwd), env=launch.environment,
                                        linger=self.policy.get("exit_linger_s", 10))
        threading.Thread(target=self._read, args=(self.proc, self.events, self._reader_closed), daemon=True).start()

    @staticmethod
    def _read(proc, q, closed=None):
        """Parsed events onto the bounded queue (A4R-5: the reader waits while it is full; once the group is ended
        nothing more is queued, except the reader's own refusal reason while the consumer is still active)."""
        abandoned = getattr(proc, "_abandon", None)
        end_cancel = abandoned
        end = {"type": "_eof"}
        try:
            for line in proc.stdout:
                # ProcGroup._Lines bounds pipe reads and yields immutable text.
                # Preserve the ordinary provider's pipe limit, including for
                # iterable fixtures. Contained transport owns its smaller cap.
                if len(line.encode('utf-8')) > LINE_MAX:
                    return
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = parse_json(line)
                except (ValueError, RecursionError):
                    continue
                if (isinstance(ev, dict) and ev.get("type") == "system" and ev.get("subtype") == "init"
                        and claude_init_reports_memory(ev)):
                    # S47D-R4: a session that reports a memory source is not used: nothing of it is passed on and
                    # the session ends with the reason. S47D-K2: its process group is stopped here, at once, before
                    # the runner hears of it, so the child never goes on with its turn (the runner's own close
                    # afterwards finds the group released). A group that cannot be proven empty stays owned and
                    # retried (runner_proc.unfinished), as for any other close.
                    end = {"type": "_eof", "reason": "init_memory_present"}
                    # Ending the group abandons provider output, but the active runner still needs this reason.
                    # Keep bounded backpressure; only an actual transport close cancels this notification.
                    end_cancel = closed
                    stop = getattr(proc, "end", None)
                    if stop is not None:
                        stop(((signal.SIGTERM, MEMORY_STOP_WAIT_S), (signal.SIGKILL, MEMORY_STOP_WAIT_S)))
                    return
                if isinstance(ev, dict) and not offer(q, ev, abandoned):
                    return
        except (OSError, ValueError):   # includes UnicodeDecodeError; the stream ends either way
            pass
        finally:
            offer(q, end, end_cancel)

    def close(self, wait_s=30, sigint_wait_s=5, term_wait_s=5, kill_wait_s=5):
        # Before any process waits: release a refusal notification blocked on a full queue.
        self._reader_closed.set()
        return super().close(wait_s, sigint_wait_s, term_wait_s, kill_wait_s)

    def _write(self, text):
        """A4R-4: a bounded, STOP-cancellable write. Any failure (a child that stopped reading, a partial write)
        ends this session: poll() reports `_eof` next, so the runner retires it through its close-before-replace step."""
        msg = {"type": "user", "message": {"role": "user", "content": text}}
        try:
            self.proc.write(json.dumps(msg) + "\n", self.policy.get("stdin_write_timeout_s", 10),
                            cancel=self.stopping)
        except (OSError, ValueError):
            self._write_failed = True       # poll() reports the end first (never a blocking put on the runner's thread)
            self._inflight = 0
            raise

    def send(self, text):
        with self._lock:
            if self.proc is None or self._write_failed:
                raise OSError("claude session is not running")
            self._busy = True
            if self._inflight or not self.may_dispatch():
                self._queued.append(text)
                return
            self._write(text)
            self._inflight = 1

    def _next(self):
        """Write the next queued message (the lock is held) when no turn runs and the gate is open."""
        if self._queued and not self._inflight and not self._write_failed and self.may_dispatch():
            try:
                self._write(self._queued[0])
                self._queued.pop(0)
                self._inflight = 1
            except (OSError, ValueError):
                pass            # the process is gone: the message stays queued for unsent()

    def pump(self):
        with self._lock:
            self._next()
            self._busy = bool(self._inflight or self._queued)

    def poll(self, timeout=0.2):
        with self._lock:
            if self._write_failed and not self._eof_sent:
                self._eof_sent, self._busy = True, False
                return {"type": "_eof", "reason": "stdin_write_failed"}
        try:
            ev = self.events.get(timeout=timeout)
        except queue.Empty:
            return None
        t = ev.get("type")
        with self._lock:
            if t == "result":       # queued work waits for pump(): the runner accounts this result first (A4R-7)
                self._inflight = max(0, self._inflight - 1)
            elif t == "_eof":
                self._inflight = 0
            self._busy = bool(self._inflight or self._queued) and t != "_eof"
        return ev

    def is_idle(self):
        with self._lock:
            return self.is_alive() and not self._inflight and not self._queued

    def unsent(self):
        with self._lock:
            out, self._queued = self._queued, []
            return out


