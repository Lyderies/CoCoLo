"""Shared RT-18 stream transport; no provider selection or import effects."""
import os
import json
import time
import queue
import signal
import sys

from ..child_launch import CHILD_COCOLO_VARIABLES

# A4R-1: the ONLY variables a runner provider child receives, named here once. Everything else in the runner's
# environment (COCOLO_* secrets, SSH_AUTH_SOCK, tokens, the other provider's home) stays behind. The A2M1-1 process-
# custody markers (child_launch.CHILD_COCOLO_VARIABLES: run tag, test custody, test unit number) pass: they grant
# nothing, and stop, cleanup and the leak check find the runner's descendants by them (batch 0.8.87 seam S1).
CHILD_ENV_COMMON = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "TMPDIR", "USER", "LOGNAME", "SHELL",
                    "SSL_CERT_FILE") + tuple(sorted(CHILD_COCOLO_VARIABLES))
CHILD_ENV_PROVIDER = {
    "claude": ("HOME", "CLAUDE_CONFIG_DIR", "NODE_EXTRA_CA_CERTS"),
    "codex": ("HOME", "CODEX_HOME"),
}
# Test seam: the scripted fake providers take their behaviour from FAKE_* variables. Only a test process registers
# the marker module (tests/support.py); the product never imports it, and only this one prefix can ever be added.
_SEAM_MODULE, _SEAM_PREFIX = "cocolo_test_seams", "FAKE_"

EVENTS_MAX = 4096           # A4R-5: events held between a reader thread and the runner (reader backpressure beyond it)


EVENT_LINE_MAX = 64 << 10
EVENT_BYTES_MAX = 1 << 20


def bounded_json(item):
    """Snapshot JSON without materialising an unbounded string or container encoding.

    String chunks allocate at most 6 KiB of escaped data; retained bytes never exceed
    the event ceiling. Iteration stops at the first excess byte, including nested data.
    """
    out = bytearray()
    def emit(raw):
        if len(out) + len(raw) > EVENT_LINE_MAX:
            raise ValueError('event exceeds 64 KiB')
        out.extend(raw)
    def encode(value):
        if isinstance(value, str):
            emit(b'"')
            for start in range(0, len(value), 1024):
                emit(json.dumps(value[start:start + 1024], ensure_ascii=False)[1:-1].encode())
            emit(b'"')
        elif isinstance(value, dict):
            emit(b'{')
            for index, (key, child) in enumerate(value.items()):
                if not isinstance(key, str):
                    raise ValueError('event keys must be strings')
                if index:
                    emit(b', ')
                encode(key)
                emit(b': ')
                encode(child)
            emit(b'}')
        elif isinstance(value, (list, tuple)):
            emit(b'[')
            for index, child in enumerate(value):
                if index:
                    emit(b', ')
                encode(child)
            emit(b']')
        elif value is None or isinstance(value, (bool, int, float)):
            emit(json.dumps(value, allow_nan=False).encode())
        else:
            raise ValueError('event must contain JSON data')
    try:
        encode(item)
    except RecursionError:
        raise ValueError('event nesting exceeds limit') from None
    return bytes(out)


class EventQueue(queue.Queue):
    """Count and byte backpressure. Stored JSON snapshots cannot grow after put().
    The reader waits on the queue condition only; owner commands never take this lock.
    """
    def __init__(self):
        super().__init__(maxsize=EVENTS_MAX)
        self.bytes_pending = 0
        self.closed = False

    def put(self, item, block=True, timeout=None):
        raw = bounded_json(item)
        with self.not_full:
            end = None if timeout is None else time.monotonic() + timeout
            while not self.closed and (self._qsize() >= self.maxsize or self.bytes_pending + len(raw) > EVENT_BYTES_MAX):
                if not block:
                    raise queue.Full
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    raise queue.Full
                self.not_full.wait(left)
            if self.closed:
                raise ValueError('event queue abandoned')
            self._put(raw)
            self.bytes_pending += len(raw)
            self.unfinished_tasks += 1
            self.not_empty.notify()

    def close(self):
        with self.not_full:
            self.closed = True
            self.not_full.notify_all()

    def _get(self):
        raw = super()._get()
        self.bytes_pending -= len(raw)
        return json.loads(raw)


def _fixture_prefixes():
    seam = sys.modules.get(_SEAM_MODULE)
    return (_SEAM_PREFIX,) if _SEAM_PREFIX in tuple(getattr(seam, "RUNNER_CHILD_ENV_PREFIXES", ()) or ()) else ()


def child_environment(provider, environ, extra=None, scrubbed=()):
    """The provider child's environment: the allowlisted names present in `environ`, minus `scrubbed`, plus `extra`,
    whose names must pass the same allowlist (ValueError otherwise)."""
    if provider not in CHILD_ENV_PROVIDER:
        raise ValueError("unknown runner provider")
    allowed = set(CHILD_ENV_COMMON) | set(CHILD_ENV_PROVIDER[provider])
    prefixes = _fixture_prefixes()

    def passes(name):
        return name not in scrubbed and (name in allowed or bool(prefixes) and name.startswith(prefixes))

    out = {k: v for k, v in dict(environ).items() if isinstance(k, str) and isinstance(v, str) and passes(k)}
    for k, v in dict(extra or {}).items():
        if not (isinstance(k, str) and isinstance(v, str) and passes(k)):
            raise ValueError("extra environment variable %r is not allowed for a %s child" % (str(k)[:40], provider))
        out[k] = v
    return out


def offer(q, item, abandoned=None, step=0.2):
    """Put `item` on a bounded queue, waiting while it is full (backpressure on the reader). Dropped once the
    process group has been ended (`abandoned` set): nobody reads that queue any more. True when queued."""
    while abandoned is None or not abandoned.is_set():
        try:
            q.put(item, timeout=step)
            return True
        except ValueError:
            if getattr(q, 'closed', False):
                return False
            raise
        except queue.Full:
            if abandoned is not None and abandoned.is_set():
                return False
    return False


class Adapter:
    provider = "?"
    metered = True          # False: the provider reports no spend, so the runner cannot count it
    SCRUBBED_ENV = ()       # names removed even when the allowlist would pass them (per transport; applied by env())

    def __init__(self, policy):
        self.policy = policy
        self.proc = None
        self.events = queue.Queue(maxsize=EVENTS_MAX)
        self._busy = False
        self.gate = None        # set by the runner: () -> None when a dispatch may happen now, else the reason (r5)

    def may_dispatch(self):
        """The one dispatch gate (STOP, PAUSE, daily cap), asked at the moment of every dispatch, queued work too."""
        g = self.gate
        return g is None or g() is None

    def stopping(self):
        """True once the runner's gate says it is stopping: an in-progress stdin write is cancelled (A4R-4)."""
        g = self.gate
        try:
            return g is not None and g() == "stopping"
        except Exception:       # noqa: BLE001 - a gate that cannot answer never cancels a write
            return False

    def pump(self):
        """Dispatch work kept back by the gate, if the gate is open now and no turn is running."""

    def argv_for(self, model, effort):
        raise NotImplementedError

    def env(self, extra_env=None):
        """A4R-1: the allowlisted child environment for this provider (child_environment), this transport's scrubs
        applied; `extra_env` passes the same rule."""
        return child_environment(self.provider, os.environ, extra_env, type(self).SCRUBBED_ENV)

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
        close = getattr(self.events, 'close', None)
        if close is not None:
            close()
        p = self.proc
        if p is None:
            return True
        p.close_stdin()
        return p.end(((None, wait_s), (signal.SIGINT, sigint_wait_s), (signal.SIGTERM, term_wait_s),
                      (signal.SIGKILL, kill_wait_s)))
