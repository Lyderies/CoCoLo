"""Codex usage and plan-window readings for the orchestrator runner (RT-19, owner decision 2026-11-21 A).

Pure helpers: no process, no clock of their own. What they read is the Codex rollout under $CODEX_HOME/sessions,
which Codex appends to after EVERY model call (so a mid-turn reading is always taken at the end of a model call):

  token_usage_record   payload: turn_id, usage (this call), turn_token_usage (the turn so far), thread_token_usage
  event_msg/token_count payload.rate_limits: primary / secondary {used_percent, window_minutes, resets_at}

Usage fields (measured on codex-cli 0.169.0): input includes cached, output includes reasoning, total = input +
output. Weighted tokens are for reports and status only; the budget is the plan window.
"""
import json
import os
import re
import threading

DEFAULT_WEIGHTS = {"cached": 0.1, "output": 8}
FALLBACK_RESET_S = 5 * 3600     # a window that names no reset time (and no length) is assumed to last five hours


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def valid_weights(w):
    return isinstance(w, dict) and all(_number(w.get(k)) and w[k] >= 0 for k in ("cached", "output"))


def valid_threshold(p):
    return _number(p) and 0 < p <= 100


def validate_usage(u):
    """(clean usage dict, None) or (None, reason). Cached is a subset of input, reasoning a subset of output, and
    total_tokens (when present) is input + output; anything else is unusable, never guessed."""
    if not isinstance(u, dict):
        return None, "usage is not an object"
    for k in ("input_tokens", "cached_input_tokens", "output_tokens"):
        if not _count(u.get(k)):
            return None, "%s is missing or not a non-negative integer" % k
    reasoning, cw = u.get("reasoning_output_tokens", 0), u.get("cache_write_input_tokens", 0)
    if not _count(reasoning) or not _count(cw):
        return None, "reasoning_output_tokens or cache_write_input_tokens is not a non-negative integer"
    i, c, o = u["input_tokens"], u["cached_input_tokens"], u["output_tokens"]
    if c > i:
        return None, "cached_input_tokens %d is more than input_tokens %d" % (c, i)
    if reasoning > o:
        return None, "reasoning_output_tokens %d is more than output_tokens %d" % (reasoning, o)
    if "total_tokens" in u and u["total_tokens"] != i + o:
        return None, "total_tokens %r is not input_tokens + output_tokens (%d)" % (u["total_tokens"], i + o)
    return {"input_tokens": i, "cached_input_tokens": c, "output_tokens": o, "reasoning_output_tokens": reasoning,
            "cache_write_input_tokens": cw}, None


def weighted(u, weights=None):
    """Weighted input-equivalent tokens: (input - cached) + wc * cached + wo * output (reasoning is inside output;
    cache writes count as plain input)."""
    w = weights if valid_weights(weights) else DEFAULT_WEIGHTS
    return (u["input_tokens"] - u["cached_input_tokens"]) + w["cached"] * u["cached_input_tokens"] \
        + w["output"] * u["output_tokens"]


def window_reading(rate_limits, now):
    """The plan windows of one rate_limits object as {"primary": {...}, "secondary": {...}, "plan_type", "observed"},
    or None when it names no usable window (that is "unknown", not "ok")."""
    if not isinstance(rate_limits, dict):
        return None
    out = {}
    for name in ("primary", "secondary"):
        w = rate_limits.get(name)
        if isinstance(w, dict) and _number(w.get("used_percent")):
            out[name] = {"used_percent": w["used_percent"],
                         "window_minutes": w["window_minutes"] if _count(w.get("window_minutes")) else None,
                         "resets_at": w["resets_at"] if _number(w.get("resets_at")) else None}
    if not out:
        return None
    if isinstance(rate_limits.get("plan_type"), str):
        out["plan_type"] = rate_limits["plan_type"]
    out["observed"] = now
    return out


def sanitize_reading(r):
    """A reading loaded from state.json: the same shape or None."""
    if not isinstance(r, dict):
        return None
    out = {k: v for k, v in r.items() if k in ("state", "plan_type", "observed")}
    for name in ("primary", "secondary"):
        w = r.get(name)
        if isinstance(w, dict) and _number(w.get("used_percent")):
            out[name] = {"used_percent": w["used_percent"],
                         "window_minutes": w.get("window_minutes") if _count(w.get("window_minutes")) else None,
                         "resets_at": w.get("resets_at") if _number(w.get("resets_at")) else None}
    if out.get("state") not in ("ok", "blocked", "unknown"):
        out["state"] = "unknown"
    if not _number(out.get("observed")):
        out["observed"] = 0
    return out if (out.get("primary") or out.get("secondary") or out["state"] == "unknown") else None


def window_over(reading, threshold, now):
    """(used_percent, resets_at) of the fullest window at or over the threshold whose reset has not passed, with the
    LATEST reset among the windows that are over; None when nothing blocks. Reset time unknown: observed time plus the
    window's length, else five hours."""
    if not reading or not valid_threshold(threshold):
        return None
    pct, reset = None, None
    for name in ("primary", "secondary"):
        w = reading.get(name)
        if not isinstance(w, dict) or not _number(w.get("used_percent")) or w["used_percent"] < threshold:
            continue
        at = w.get("resets_at")
        if not _number(at):
            at = (reading.get("observed") or now) + (w["window_minutes"] * 60 if _count(w.get("window_minutes"))
                                                     else FALLBACK_RESET_S)
        if at <= now:
            continue                    # that window has reset since: never treated as still full
        pct = w["used_percent"] if pct is None else max(pct, w["used_percent"])
        reset = at if reset is None else max(reset, at)
    return None if pct is None else (pct, reset)


def version_tuple(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


ROLLOUT_READ_MAX = 4 << 20       # A4R-5: rollout bytes read per TurnMeter.read call


class TurnMeter:
    """Incremental reader of one turn's rollout lines. `read()` takes the lines written since the last call (whole
    lines only) and keeps: the number of model calls seen, the latest turn_token_usage and its turn id, and the
    latest plan-window reading. Thread-safe: the watcher polls it mid-turn and the turn's end reads it again."""

    def __init__(self, path_fn, offset, now, threshold=None):
        self._path_fn = path_fn
        self._pos = offset
        self._now = now
        self._threshold = threshold
        self._lock = threading.Lock()
        self._skipping = False
        self.calls = 0
        self.turn_id = None
        self.turn_usage = None
        self.reading = None
        self.cross_call = None      # the call count at which the threshold was first seen
        self.cross_reading = None   # the reading at that call

    def read(self):
        """A4R-5: at most ROLLOUT_READ_MAX bytes per call, from a regular file opened without following a link or
        blocking on a FIFO; a line longer than one read is skipped whole."""
        from ..runner_records import open_regular
        with self._lock:
            path = self._path_fn()
            if not path:
                return
            try:
                with os.fdopen(open_regular(path), "rb") as fh:
                    fh.seek(self._pos)
                    data = fh.read(ROLLOUT_READ_MAX)
            except OSError:
                return
            if self._skipping:
                nl = data.find(b"\n")
                if nl < 0:
                    self._pos += len(data)
                    return
                self._pos += nl + 1
                data = data[nl + 1:]
                self._skipping = False
            end = data.rfind(b"\n") + 1
            if end == 0 and len(data) >= ROLLOUT_READ_MAX:
                self._pos += len(data)
                self._skipping = True
                return
            self._pos += end
            for line in data[:end].decode("utf-8", "replace").splitlines():
                try:
                    rec = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(rec, dict):
                    self._take(rec)

    def _take(self, rec):
        p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        kind = p.get("type") if rec.get("type") == "event_msg" else rec.get("type")
        if kind == "token_usage_record" or p.get("type") == "token_usage_record":
            if p.get("turn_token_usage") is not None:
                self.turn_usage = p["turn_token_usage"]
                self.turn_id = p.get("turn_id") if isinstance(p.get("turn_id"), str) else self.turn_id
        elif kind == "token_count":
            self.calls += 1
            self.reading = window_reading(p.get("rate_limits"), self._now())
            if (self.cross_call is None and self.reading is not None
                    and window_over(self.reading, self._threshold, self._now()) is not None):
                self.cross_call = self.calls
                self.cross_reading = self.reading


def tail_size(path):
    try:
        return os.path.getsize(path) if path else 0
    except OSError:
        return 0
