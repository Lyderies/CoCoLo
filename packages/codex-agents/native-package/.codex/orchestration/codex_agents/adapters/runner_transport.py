"""Shared RT-18 stream transport; no provider selection or import effects."""
import os
import queue
import signal

SCRUBBED_ENV = ()

class Adapter:
    provider = "?"
    metered = True          # False: the provider reports no spend, so the runner cannot count it

    def __init__(self, policy):
        self.policy = policy
        self.proc = None
        self.events = queue.Queue()
        self._busy = False
        self.gate = None        # set by the runner: () -> None when a dispatch may happen now, else the reason (r5)

    def may_dispatch(self):
        """The one dispatch gate (STOP, PAUSE), asked at the moment of every dispatch, queued work included."""
        g = self.gate
        return g is None or g() is None

    def pump(self):
        """Dispatch work kept back by the gate, if the gate is open now and no turn is running."""

    def argv_for(self, model, effort):
        raise NotImplementedError

    def env(self):
        e = dict(os.environ)
        for k in SCRUBBED_ENV:
            e.pop(k, None)
        return e

    def start(self, model, effort, cwd, extra_env=None):
        raise NotImplementedError

    def send(self, text):
        raise NotImplementedError

    def is_alive(self):
        return self.proc is not None and self.proc.poll() is None

    def poll(self, timeout=0.2):
        """Next parsed event, or None on timeout; {"type": "_eof"} once when the process output ends."""
        try:
            ev = self.events.get(timeout=timeout)
        except queue.Empty:
            return None
        if ev.get("type") in ("result", "_eof"):
            self._busy = self._has_more_work()
        return ev

    def _has_more_work(self):
        """True when work is still queued or running after a result."""
        return False

    def is_idle(self):
        """Alive and between turns (the last send has been answered by a result)."""
        return self.is_alive() and not self._busy

    def unsent(self):
        """Messages accepted by send() but never written to a process; taken once (the runner holds them again)."""
        return []

    def close(self, wait_s=30, sigint_wait_s=5, term_wait_s=5, kill_wait_s=5):
        """End: close stdin, wait, then SIGINT, then SIGTERM, then SIGKILL, each step until the process group is
        empty. Safe to call again: a group already ended is never signalled (orch_proc.ProcGroup). False when the
        group could not be emptied: it is still owned and retried (orch_proc.unfinished)."""
        p = self.proc
        if p is None:
            return True
        p.close_stdin()
        return p.end(((None, wait_s), (signal.SIGINT, sigint_wait_s), (signal.SIGTERM, term_wait_s),
                      (signal.SIGKILL, kill_wait_s)))


