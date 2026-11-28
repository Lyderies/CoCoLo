"""Records the core API reads, written by the runner (formats: cocolo-tm0 tm0-api-reqs 55eb3d40).

  activity.jsonl      {"unit_id","ts","kind":"tool|output","name"?,"text"}          text <= 500
  changes.json        {"worktrees":[{"name","branch","files":[{"path","status"}],"commits":[{"id","summary"}]}]}
                      decision 680: written only as {"worktrees":"unknown","reason":UNAVAILABLE} (view off)
  diffs.jsonl         {"path","diff","ts"}                                           diff <= 60000 bytes
  messages.jsonl      {"id":"M-n","ts","role","text","unit_id"?}
  history.jsonl       stop record {"type":"stop","id":"H-n","code","reason","by","ts","next","unit_id"?,"v":1}
  command_acks.jsonl  {"type":"ack","command_id","action","unit_id"?,"state":"done|refused","reason","ts","v":1}

Appends are one O_APPEND write; when a file passes its cap it is rewritten atomically with the newest rows.
"""
import json
import os
from pathlib import Path

from .runner_records import atomic_write

TEXT_MAX = 500
MSG_MAX = 2000
DIFF_MAX = 60000


class CoreRecords:
    def __init__(self, directory, clock, max_rows=500):
        self.dir = Path(directory)
        self.clock = clock
        self.max_rows = max_rows
        self._counts = {}

    def _ts(self):
        return int(self.clock())

    def _append(self, name, rec, max_rows=None):
        cap = max_rows or self.max_rows
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(rec) + "\n").encode())
        finally:
            os.close(fd)
        n = self._counts.get(name)
        n = (len(self._rows(name)) if n is None else n + 1)
        if n > cap:                                     # keep the newest three quarters, atomically
            lines = path.read_text().splitlines()
            lines = lines[-(cap * 3 // 4):]
            atomic_write(path, "\n".join(lines) + "\n")
            n = len(lines)
        self._counts[name] = n

    def _rows(self, name):
        try:
            out = []
            for line in (self.dir / name).read_text().splitlines():
                try:
                    out.append(json.loads(line))
                except (ValueError, RecursionError):
                    pass
            return out
        except OSError:
            return []

    def _next_id(self, name, prefix):
        best = 0
        for r in self._rows(name)[-50:]:
            try:
                p, _, n = str(r.get("id", "")).partition("-")
                if p == prefix:
                    best = max(best, int(n))
            except ValueError:
                pass
        return "%s-%d" % (prefix, best + 1)

    # ---- activity / messages / stop / ack ----------------------------------------------------
    def activity(self, unit_id, kind, text, name=None):
        rec = {"unit_id": str(unit_id), "ts": self._ts(), "kind": kind}
        if name:
            rec["name"] = str(name)[:80]
        rec["text"] = str(text)[:TEXT_MAX]
        self._append("activity.jsonl", rec)

    def message(self, role, text, unit_id=None):
        rec = {"id": self._next_id("messages.jsonl", "M"), "ts": self._ts(), "role": role, "text": str(text)[:MSG_MAX]}
        if unit_id:
            rec["unit_id"] = str(unit_id)
        self._append("messages.jsonl", rec)

    def stop(self, code, reason, by, nxt=None, unit_id=None):
        rec = {"type": "stop", "id": self._next_id("history.jsonl", "H"), "code": code, "reason": reason, "by": by,
               "ts": self._ts(), "next": nxt, "v": 1}
        if unit_id:
            rec["unit_id"] = unit_id
        self._append("history.jsonl", rec, max_rows=2000)

    def ack(self, command, state, reason):
        rec = {"type": "ack", "command_id": command.get("command_id"), "action": command.get("action"),
               "state": state, "reason": reason, "ts": self._ts(), "v": 1}
        if command.get("unit_id"):
            rec["unit_id"] = command["unit_id"]
        self._append("command_acks.jsonl", rec)

    def acked_ids(self):
        return {r.get("command_id") for r in self._rows("command_acks.jsonl") if isinstance(r, dict)
                and isinstance(r.get("command_id"), str)}

    # ---- changes and diffs -------------------------------------------------------------------
    # Decision 680: the runner's git change view is OFF. Four review rounds of a hardened porcelain and then a
    # plumbing-only view each found new HIGH issues, so the runner reads no repository contents, file lists, diffs or
    # logs at all; the view states one fixed plain reason and never a stale or partial list. A safe change view is
    # the later step S32c (design first, reviewed twice, then build).
    UNAVAILABLE = "Changes are not available yet in this version."

    def sync_changes(self, project):
        """changes.json and diffs.jsonl: the fixed unavailable state (decision 680); nothing of `project` is read."""
        atomic_write(self.dir / "changes.json", {"worktrees": "unknown", "reason": self.UNAVAILABLE})
        atomic_write(self.dir / "diffs.jsonl", "")
        return True
