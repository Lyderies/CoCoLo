"""RT-18/19 Codex session transport, ported from a92d479."""
from ..child_launch import CodexPersonalInstructionsRefused, child_launch, refuse_native
import glob
import re
import os
import json
import signal
import threading
import time
from .. import runner_proc as orch_proc
from .runner_transport import Adapter, offer, EVENT_LINE_MAX
from . import runner_usage as orch_codex_usage

def valid_thread_id(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', value) is not None


class CodexTransport(Adapter):
    """Codex through its non-interactive mode, one process per turn: `codex exec --json -` for the first turn,
    `codex exec resume --json <thread_id> -` for later turns (prompt on stdin). Codex JSONL is translated to the
    Claude-shaped events the runner reads: one `assistant` event per turn (text of its agent messages, usage
    input_tokens = context size) then one `result`. Context size is the last `token_count` event's
    `last_token_usage.input_tokens` in the thread's rollout file ($CODEX_HOME/sessions), which `exec --json` does not
    print; without a rollout it falls back to `turn.completed` usage.input_tokens (a sum over the turn's model calls,
    so an upper bound: it hands off earlier, never later). The JSONL and rollout formats are not a stable contract.

    Budget (RT-19, owner decision 2026-11-21 A): the plan usage window. A watcher thread per turn reads the new
    rollout lines every `codex_poll_s` seconds (the rollout grows after every model call). When primary or secondary
    `used_percent` reaches `codex_window_stop_pct` the turn is let finish its current model call, then its whole
    process group is ended; the `result` is an error `codex_window_reached` carrying the reset time, and the session
    is blocked: send() raises and queued turns are handed back by unsent(). `codex_usage` on each `result` is that
    turn's usage (rollout turn_token_usage, else turn.completed usage) or an unknown/invalid note; two such turns in a
    row block the session too. Weighted tokens are counted by the runner, for reports and status only."""
    provider = "codex"
    SCRUBBED_ENV = ("CODEX_EFFORT", "CLAUDE_CODE_EFFORT_LEVEL", "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS")
    TEXTS_MAX = 1 << 20     # A4R-5: bytes of agent text kept per turn; the rest is dropped with a marker

    def __init__(self, policy):
        super().__init__(policy)
        self.thread_id = None
        self.context_window = None
        self._lock = threading.Lock()
        self._pending = []
        self._unsent = []       # queued turns that never ran (the session ended first)
        self._closed = False
        self._dead = False
        self._turn_active = False
        self._turns = 0
        self._unpolled = 0              # results queued but not yet taken by the runner (A4R-7)
        self._last_total = None
        self._blocked = None            # {"reason", ...}: no further turn is started (the runner reads `blocked`)
        self._ended = None              # set by the watcher just before it ends a turn for the window
        self._unusable = 0              # consecutive turns whose usage was missing or unusable
        self._unusable_kind = None
        self._now = time.time
        self._model = self._effort = self._cwd = None
        self._env = None
        self._exit_wait = policy.get("codex_exit_wait_s", 10)          # leader's time to exit after its last event
        self._turn_timeout = policy.get("codex_turn_timeout_s", 3600)  # a turn that never completes is killed
        self._stop_pct = policy.get("codex_window_stop_pct")           # plan window percent that stops new turns
        self._poll_s = policy.get("codex_poll_s", 2.0)                 # rollout poll interval during a turn
        self._grace_s = policy.get("codex_call_grace_s", 120)
        self._cleanup_retry_s = policy.get("cleanup_retry_s", 2.0)   # a turn group that would not empty: retry period          # most a turn may run on after the window is reached

    def argv_for(self, model, effort, thread_id=None):
        if thread_id is not None and not valid_thread_id(thread_id):
            raise ValueError('invalid Codex thread UUID')
        pol = self.policy
        argv = list(pol.get("codex_command") or ["codex"])
        argv += ["exec"] + (["resume"] if thread_id else []) + ["--json", "-m", model,
                                                               "-c", "model_reasoning_effort=" + effort,
                                                               "-c", 'sandbox_mode="%s"' % pol.get("codex_sandbox", "workspace-write"),
                                                               "-c", 'approval_policy="never"']
        return child_launch('codex', argv + ([thread_id] if thread_id else []) + ["-"], self._env if self._env is not None else self.env(), path='runner').argv

    def start(self, model, effort, cwd, extra_env=None):
        self._model, self._effort, self._cwd = model, effort, str(cwd)
        self._env = self.env(extra_env)
        self._env = child_launch('codex', self.argv_for(model, effort), self._env, path='runner').environment
        self._closed = self._dead = False

    def is_alive(self):
        return not self._closed and not self._dead and self._cwd is not None

    def is_idle(self):
        with self._lock:
            return self.is_alive() and not self._busy and not self._turn_active and not self._pending

    def _has_more_work(self):
        with self._lock:
            return self._turn_active or bool(self._pending)

    @property
    def blocked(self):
        """None, or why no further turn is started: {"reason": "codex_window_reached", "used_percent", "resets_at",
        "window"} or {"reason": "codex_usage_unknown" | "codex_usage_invalid"}."""
        with self._lock:
            return dict(self._blocked) if self._blocked else None

    def send(self, text):
        with self._lock:
            if not self.is_alive():
                raise OSError("codex session is not running")
            if self._blocked:
                raise OSError("codex session takes no further turn: %s" % self._blocked["reason"])
            self._busy = True
            if self._turn_active or self._unpolled or not self.may_dispatch():
                self._pending.append(text)
                return
            self._launch(text)

    def pump(self):
        with self._lock:
            if (self._pending and not self._turn_active and not self._unpolled and self.is_alive()
                    and not self._blocked and self.may_dispatch()):
                nxt = self._pending.pop(0)
                try:
                    self._launch(nxt)
                except (OSError, ValueError):
                    self._pending.insert(0, nxt)    # a failed start keeps the owner message (runner r6 MED-1)
                    raise

    def _launch(self, text):
        """Start one turn (the lock is held). A start failure raises OSError to the caller; during a runner session
        the turn is refused (providers.NativeLaunchRefused, never an OSError start failure; GL-SCOPE-1)."""
        refuse_native('codex', 'runner')
        try:
            launch = child_launch('codex', self.argv_for(self._model, self._effort, self.thread_id),
                                  self._env, path='runner')
        except CodexPersonalInstructionsRefused as error:
            self._blocked = {'reason': error.reason_code, 'message': error.message}
            self._busy = False
            self._unsent += [text, *self._pending]
            self._pending = []
            raise
        meter = orch_codex_usage.TurnMeter(self._find_rollout, orch_codex_usage.tail_size(self._find_rollout()),
                                           self._now, self._stop_pct)       # this turn's lines start here
        proc = orch_proc.ProcGroup(launch.argv, cwd=self._cwd,
                                   env=self._env, linger=self._exit_wait)
        self.proc = proc
        self._turn_active = True
        self._ended = None
        timer = None
        if self._turn_timeout:
            timer = threading.Timer(self._turn_timeout, self._deadline_kill, args=(proc,))
            timer.daemon = True
            timer.start()
        done = threading.Event()
        threading.Thread(target=self._read_turn, args=(proc, timer, meter, done), daemon=True).start()
        threading.Thread(target=self._watch, args=(proc, meter, done), daemon=True).start()
        proc.feed(text, self.policy.get("stdin_write_timeout_s", 10), cancel=self.stopping,
                  on_error=lambda error, p=proc: self._feed_failed(p))     # own thread, bounded, STOP-cancelled (A4R-4)

    @staticmethod
    def _feed_failed(proc):
        """A4R-4 (fix round 1): the prompt did not reach the turn whole. Its group is ended at once (it never runs on
        a partial prompt); the turn's reader then reports the session ended (`_eof`), and the runner retires it
        through its close-before-replace step (A4R-3)."""
        proc.end(((signal.SIGTERM, 1), (signal.SIGKILL, 2)))

    @staticmethod
    def _deadline_kill(proc):
        """The turn passed its deadline: end its whole process group (until it is empty, not until the leader exits)
        and abandon its reader, so the turn ends even when a descendant keeps stdout open."""
        proc.end(((signal.SIGTERM, 2), (signal.SIGKILL, 2)))

    def _reap(self, proc):
        """End one turn's process group for good before the turn is reported complete or its handle replaced. False
        when it would not empty."""
        return proc.end(((None, self._exit_wait), (signal.SIGTERM, 3), (signal.SIGKILL, 3)))

    def _watch(self, proc, meter, done):
        """Mid-turn plan-window watch: every poll interval read the rollout lines written since the last look, pass
        each new reading on to the runner, and when the window is at the threshold let the CURRENT model call finish
        (the next record, bounded by codex_call_grace_s) and then end the turn."""
        last, deadline = None, None
        while not done.wait(self._poll_s):
            try:
                meter.read()
            except Exception:       # a watcher that dies must not take the turn with it
                continue
            rd = meter.reading
            if rd is not None and rd is not last:
                last = rd
                self._emit({"type": "rate_limits", "window": rd}, proc)
            if meter.cross_call is None:
                continue
            now = time.monotonic()
            if deadline is None:
                deadline = now + self._grace_s
            if meter.calls > meter.cross_call or now >= deadline:
                over = orch_codex_usage.window_over(meter.cross_reading, self._stop_pct, self._now())
                if over is None:    # the window has reset since: nothing to stop
                    meter.cross_call = None
                    deadline = None
                    continue
                with self._lock:
                    self._ended = {"reason": "codex_window_reached", "used_percent": over[0], "resets_at": over[1],
                                   "window": meter.cross_reading}
                proc.end(((signal.SIGTERM, 1), (signal.SIGKILL, 2)))
                return

    def _find_rollout(self):
        if not valid_thread_id(self.thread_id):
            return None
        home = self._env.get("CODEX_HOME") or os.path.expanduser("~/.codex")
        hits = glob.glob(os.path.join(home, "sessions", "*", "*", "*", "rollout-*-%s.jsonl" % self.thread_id))
        return hits[0] if hits else None

    def _rollout_usage(self):
        """(last_token_usage.input_tokens, model_context_window) from the newest token_count, else None."""
        path = self._find_rollout() if self.thread_id else None
        if not path:
            return None
        try:
            from ..runner_records import read_tail
            lines = read_tail(path, 512 * 1024).decode("utf-8", "replace").splitlines()  # A4R-5: no link, no FIFO
        except OSError:
            return None
        for line in reversed(lines):
            if '"token_count"' not in line:
                continue
            try:
                info = json.loads(line)["payload"]["info"]
                tokens = info["last_token_usage"]["input_tokens"]
            except (ValueError, KeyError, TypeError, RecursionError):
                continue
            if isinstance(tokens, int) and not isinstance(tokens, bool):
                return tokens, info.get("model_context_window"), info.get("total_token_usage")
        return None

    def _turn_context(self, usage):
        """Context size for the turn that just completed."""
        found = None
        for _ in range(6):      # the rollout may lag the turn.completed line by a moment
            found = self._rollout_usage()
            if found is None or found[2] != self._last_total or self._last_total is None:
                break
            time.sleep(0.1)
        if found and self._last_total is not None and found[2] == self._last_total:
            found = None        # still the previous turn's numbers: use this turn's own usage, never the stale ones
        if found:
            self._last_total = found[2]
            if isinstance(found[1], int):
                self.context_window = found[1]
            return found[0]
        v = usage.get("input_tokens") if isinstance(usage, dict) else None
        return v if isinstance(v, int) and not isinstance(v, bool) else 0

    def _resolve_usage(self, meter, completed):
        """The usage of the turn that just completed, as the note carried on its `result`: the rollout's
        turn_token_usage first (it is the authority and counts a resume turn alone), else turn.completed.usage; a
        rollout that lags gets the retry window (6 x 0.1 s) only when turn.completed has nothing usable. Unusable
        (cached over input, reasoning over output, total != input + output) or missing usage is UNKNOWN, never zero."""
        meter.read()
        have = orch_codex_usage.validate_usage(completed)[0] is not None
        for _ in range(5):
            if meter.turn_usage is not None or have:
                break
            time.sleep(0.1)
            meter.read()
        if meter.turn_usage is not None:
            clean, why = orch_codex_usage.validate_usage(meter.turn_usage)
            tid, source, missing = meter.turn_id, "rollout", False
        else:
            clean, why = orch_codex_usage.validate_usage(completed)
            tid, source = "codex-%s-%d" % (self.thread_id, self._turns), "turn.completed"
            missing = completed is None or completed == {}
            if missing:
                why = "no usage in turn.completed or in the rollout"
        if clean is None:
            return {"known": False, "turn_id": tid, "invalid": not missing, "reason": why, "source": source}
        return dict(clean, known=True, turn_id=tid, source=source)

    OBSERVED_MAX = 4096     # item ids remembered for the replay rule; past it the transport stops observing (CH-11)
    ROWS_MAX = 64           # file rows copied per item (CH-7)
    PATH_BYTES_MAX = 1024
    FILE_STATUSES = ("in_progress", "completed", "failed")
    COMMAND_STATUSES = ("in_progress", "completed", "failed", "declined")

    def _bounded_id(self, value):
        try:
            return isinstance(value, str) and 0 < len(value.encode("utf-8")) <= 200
        except UnicodeEncodeError:
            return False

    def _flush_unread(self):
        """One coalesced `changes_unreadable` event per turn, never one per dropped item."""
        n, self._unread = getattr(self, "_unread", 0), 0
        if n:
            self._emit({"type": "changes_unreadable", "count": min(n, 1 << 20)})

    def _observe_item(self, it):
        """CH-2, CH-4: a completed `file_change` item becomes one `files_changed` event (at most ROWS_MAX bounded
        path/kind rows, copied before queueing) and a `command_execution` item one `command_observed` event (no
        command text), once per item id. Malformed or over-bound items are counted, coalesced per turn. The unit is
        this session (the runner attributes it), never event content."""
        kind = it.get("type")
        if kind not in ("file_change", "command_execution"):
            return
        status = it.get("status")
        if status not in (self.FILE_STATUSES if kind == "file_change" else self.COMMAND_STATUSES):
            self._unread = getattr(self, "_unread", 0) + 1
            return
        if kind == "file_change" and status != "completed":
            return
        if kind == "command_execution" and status in ("in_progress", "declined"):
            return
        iid = it.get("id")
        seen = self.__dict__.setdefault("_observed", set())
        if not self._bounded_id(iid) or (iid not in seen and len(seen) >= self.OBSERVED_MAX):
            self._unread = getattr(self, "_unread", 0) + 1
            return
        if iid in seen:
            return
        seen.add(iid)
        if kind == "command_execution":
            self._emit({"type": "command_observed"})
            return
        rows = it.get("changes")
        if not isinstance(rows, list):
            self._unread = getattr(self, "_unread", 0) + 1
            return
        copy, bad = [], max(len(rows) - self.ROWS_MAX, 0) and 1
        for row in rows[:self.ROWS_MAX]:
            path = row.get("path") if isinstance(row, dict) else None
            how = row.get("kind") if isinstance(row, dict) else None
            if isinstance(path, str) and len(path) <= self.PATH_BYTES_MAX and isinstance(how, str) and len(how) <= 16:
                copy.append({"path": path, "kind": how})
            else:
                bad = 1
        if bad:
            self._unread = getattr(self, "_unread", 0) + 1
        self._emit({"type": "files_changed", "changes": copy})

    def _keep_text(self, texts, text, kept):
        """A4R-5: agent text of one turn is kept up to TEXTS_MAX bytes; past it one marker, then nothing."""
        if not isinstance(text, str):
            return kept
        size = len(text.encode("utf-8", "replace"))
        if kept >= self.TEXTS_MAX:
            return kept
        if kept + size > self.TEXTS_MAX:
            room = self.TEXTS_MAX - kept
            texts.append(text.encode("utf-8", "replace")[:room].decode("utf-8", "ignore") + "\n[truncated]")
            return self.TEXTS_MAX
        texts.append(text)
        return kept + size

    def _emit_assistant(self, texts, out_tokens, usage):
        from .runner_transport import bounded_json, EventQueue
        bounded = isinstance(self.events, EventQueue)
        prefix, remaining, truncated = [], EVENT_LINE_MAX, False
        for text in texts if bounded else ():
            prefix.append(text[:remaining])
            remaining -= len(prefix[-1]) + 30
            if remaining <= 0:
                truncated = True
                break
        texts = prefix if bounded else texts
        ctx = self._turn_context(usage)
        self._turns += 1
        event = {"type": "assistant", "parent_tool_use_id": None, "session_id": self.thread_id,
                         "message": {"id": "codex-%s-%d" % (self.thread_id, self._turns), "role": "assistant",
                                     "content": [{"type": "text", "text": x} for x in texts],
                                     "usage": {"input_tokens": ctx, "output_tokens": (
                                         out_tokens if isinstance(out_tokens, int) else 0)}}}
        if bounded:
            try:
                bounded_json(event)
            except ValueError:
                truncated = True
        if truncated:
            # Provider lines are bounded separately. Combining many lines into one
            # assistant event must not silently lose the entire answer at the queue.
            text = "\n".join(texts)
            block = {"type": "text", "text": ""}
            event['message']['content'] = [block]
            lo, hi = 0, min(len(text), EVENT_LINE_MAX)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                block['text'] = text[:mid] + "\n[truncated]"
                try:
                    bounded_json(event)
                except ValueError:
                    hi = mid - 1
                else:
                    lo = mid
            block['text'] = text[:lo] + "\n[truncated]"
        self._emit(event)

    def _read_turn(self, proc, timer=None, meter=None, done=None):
        texts, finished, error, info, kept = [], False, None, None, 0
        lines = iter(proc.stdout)
        try:
            for line in lines:
                try:
                    ev = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(ev, dict):
                    continue
                t = ev.get("type")
                if t == "thread.started" and isinstance(ev.get("thread_id"), str) and not self.thread_id:
                    if not valid_thread_id(ev['thread_id']):
                        error = 'invalid Codex thread UUID'
                        break
                    self.thread_id = ev["thread_id"]
                elif t == "item.completed" and isinstance(ev.get("item"), dict):
                    it = ev["item"]
                    if it.get("type") == "agent_message" and it.get("text"):
                        kept = self._keep_text(texts, it["text"], kept)
                    else:
                        self._observe_item(it)
                elif t == "turn.failed" or t == "error":
                    e = ev.get("error") if isinstance(ev.get("error"), dict) else {}
                    error = str(e.get("message") or ev.get("message") or "turn failed")
                    if t == "turn.failed":
                        finished = True
                        break
                elif t == "turn.completed":
                    finished = True
                    usage = ev.get("usage") if isinstance(ev.get("usage"), dict) else {}
                    if meter is not None:
                        info = self._resolve_usage(meter, ev.get("usage"))
                    self._emit_assistant(texts, usage.get("output_tokens"), usage)
                    break
        except Exception:       # a malformed stream ends this turn; cleanup and the terminal event still follow
            pass
        finally:
            getattr(lines, "close", lambda: None)()
            self._flush_unread()
        if timer is not None:
            timer.cancel()
        if done is not None:
            done.set()
        if not self._reap(proc):        # the group did not empty: the turn is not reported ended (r5)
            self._emit({"type": "cleanup_failed", "pid": proc.pid, "what": "codex turn"})
            while not self._closed and not proc.end(((signal.SIGKILL, 1),)):
                time.sleep(self._cleanup_retry_s)
            if not proc.released:
                return                  # closed while still owned: orch_proc.retry_unfinished keeps at it
        if getattr(proc, "feed_error", None) is not None:
            finished = False            # A4R-4: a turn whose prompt write failed never completes; the session ends
        with self._lock:
            ended = self._ended if not finished else None
        if ended is not None and self.thread_id is not None:        # ended for the plan window, mid-turn
            if meter is not None:
                meter.read()
                if meter.turn_usage is not None:
                    info = self._resolve_usage(meter, None)
            self._emit_assistant(texts, None, {})
        out = []                        # emitted after the lock is released (a full queue never blocks under it)
        with self._lock:
            self._turn_active = False
            if self._closed:
                return
            if ended is not None and self.thread_id is not None:
                self._blocked = self._blocked or ended
                self._busy = False
                self._unsent += self._pending
                self._pending = []
                out.append({"type": "result", "subtype": "error", "is_error": True,
                            "error": "codex_window_reached", "session_id": self.thread_id,
                            "resets_at": ended["resets_at"], "used_percent": ended["used_percent"],
                            "window": ended["window"], **({"codex_usage": info} if info else {})})
            elif not finished or self.thread_id is None:
                self._dead = True
                self._unsent += self._pending
                self._pending = []
                out.append({"type": "_eof"})
            else:
                self._busy = False
                extra = {}
                if meter is not None and error is None:
                    reading = meter.reading
                    extra["window"] = reading
                    if info is not None:
                        extra["codex_usage"] = info
                        self._unusable = 0 if info["known"] else self._unusable + 1
                        self._unusable_kind = None if info["known"] else (
                            "codex_usage_invalid" if info.get("invalid") else "codex_usage_unknown")
                        if self._unusable >= 2 and not self._blocked:
                            self._blocked = {"reason": self._unusable_kind}
                    over = orch_codex_usage.window_over(reading, self._stop_pct, self._now())
                    if over is not None and not self._blocked:      # the turn ended on its own at or over the threshold
                        self._blocked = {"reason": "codex_window_reached", "used_percent": over[0],
                                         "resets_at": over[1], "window": reading}
                if error is not None:
                    out.append({"type": "result", "subtype": "error", "is_error": True, "error": error,
                                "session_id": self.thread_id})
                else:
                    out.append({"type": "result", "subtype": "success", "is_error": False,
                                "session_id": self.thread_id, **extra})
                if self._blocked:           # no further turn: what was queued is handed back to the runner
                    self._unsent += self._pending
                    self._pending = []
                # A4R-7: a queued turn is NOT started here. The runner polls and accounts this result first, then
                # releases queued work through its gate (pump refuses while a result is unpolled).
                self._unpolled += 1
        for ev in out:
            self._emit(ev)

    def _emit(self, ev, proc=None):
        """A4R-5: onto the bounded queue, waiting while it is full (backpressure). Dropped only when nobody will read
        it: the session was closed, or (for a mid-turn reading) the turn's group was ended."""
        adapter = self

        class _Gone:
            @staticmethod
            def is_set():
                return adapter._closed or (proc is not None and proc._abandon.is_set())
        return offer(self.events, ev, _Gone)

    def poll(self, timeout=0.2):
        ev = super().poll(timeout)
        if ev is not None and ev.get("type") == "result":
            with self._lock:
                self._unpolled = max(0, self._unpolled - 1)
        return ev

    def close(self, wait_s=30, sigint_wait_s=5, term_wait_s=5, kill_wait_s=5):
        """End the session: a running turn gets wait_s, then SIGINT, SIGTERM, SIGKILL, each step until its process
        group is empty. A turn already reaped is never signalled again (orch_proc.ProcGroup)."""
        with self._lock:
            self._closed = True
            self._unsent += self._pending
            self._pending = []
            p = self.proc
        if p is None:
            return True
        return p.end(((None, wait_s), (signal.SIGINT, sigint_wait_s), (signal.SIGTERM, term_wait_s),
                      (signal.SIGKILL, kill_wait_s)))

    def unsent(self):
        with self._lock:
            out, self._unsent = self._unsent, []
            return out


