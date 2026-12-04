"""Records the core API reads, written by the runner (formats: cocolo-tm0 tm0-api-reqs 55eb3d40).

  activity.jsonl      {"unit_id","ts","kind":"tool|output","name"?,"text"}          text <= 500
  changes.json        format 2 (decision 697): {"v":2,"agents":[{"unit_id","files":[{"path","kind","ts"}],"commands",
                      "outside","unreadable","more"}],"dropped_agents":{"count","files","commands","outside","unreadable"}}
                      built from the agents' own actions, paths handled as text (ChangeSet); never git, never a file read
  diffs.jsonl         {"path","diff","ts"}                                           diff <= 60000 bytes
  messages.jsonl      {"id":"M-n","ts","role","text","unit_id"?}
  history.jsonl       stop record {"type":"stop","id":"H-n","code","reason","by","ts","next","unit_id"?,"v":1}
  command_acks.jsonl  {"type":"ack","command_id","action","unit_id"?,"state":"done|refused","reason","ts","v":1}

Appends are one O_APPEND write; when a file passes its cap it is rewritten atomically with the newest rows.
"""
import json
import unicodedata
from collections import OrderedDict
from pathlib import Path

from .runner_records import append_bytes, atomic_write, read_tail

TEXT_MAX = 500
ROWS_READ_MAX = 1 << 20     # A4R-5: newest bytes of a row file read (the files are capped at max_rows rows anyway)
MSG_MAX = 2000
DIFF_MAX = 60000


PATH_MAX_BYTES = 1024
ID_MAX_BYTES = 200
_BAD_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Zl", "Zp"))


def _parts(text):
    return [x for x in text.split("/") if x not in ("", ".")]


def touched_path(raw, root, cwd):
    """CH-6, one rule for the runner and the core, string-only (no stat, open, readlink, realpath or git).
    Returns ("ok", project-relative path), ("outside", None) or ("unreadable", None); rejected text is never echoed."""
    if not isinstance(raw, str) or not raw:
        return "unreadable", None
    try:
        if len(raw.encode("utf-8")) > PATH_MAX_BYTES:
            return "unreadable", None
    except UnicodeEncodeError:
        return "unreadable", None
    if raw.startswith("~") or any(unicodedata.category(c) in _BAD_CATEGORIES for c in raw):
        return "unreadable", None
    if ".." in raw.split("/"):
        return "unreadable", None
    base, rootp = _parts(str(cwd)), _parts(str(root))
    parts = _parts(raw) if raw.startswith("/") else base + _parts(raw)
    if parts[:len(rootp)] != rootp or len(parts) <= len(rootp):
        return "outside", None
    return "ok", "/".join(parts[len(rootp):])


def _valid_id(value):
    if not isinstance(value, str) or not value:
        return False
    try:
        return len(value.encode("utf-8")) <= ID_MAX_BYTES
    except UnicodeEncodeError:
        return False


class ChangeSet:
    """CH-1..4, 6, 7, 11: per-agent lists of files from the agents' own actions (Claude tool calls, Codex file_change
    events). Bounded before retention: identifier bytes, pending ids, replay state, files per agent, agents, bytes."""
    PENDING_MAX = 256
    REPLAY_MAX = 4096
    FILES_MAX = 200
    AGENTS_MAX = 16
    CHANGES_PER_EVENT = 64
    BYTES_MAX = 1 << 20
    CLAUDE_KINDS = {"Write": "written", "Edit": "edited", "MultiEdit": "edited", "NotebookEdit": "edited"}
    CODEX_KINDS = {"add": "added", "update": "edited", "delete": "deleted"}

    def __init__(self):
        self.agents = OrderedDict()
        self.dropped = {"count": 0, "files": 0, "commands": 0, "outside": 0, "unreadable": 0}
        self.pending = OrderedDict()        # (unit, tool id) -> (status, kind, path)
        self.replay = set()                 # (unit, tool id) seen once; bounded, then the scope stops accepting
        self.closed = False
        self.generation = 0
        self.dirty = True
        self._seq = 0

    def replay_state(self):
        return self.replay

    # ---- bookkeeping ---------------------------------------------------------------------------
    def _agent(self, unit):
        a = self.agents.get(unit)
        if a is None:
            a = self.agents[unit] = {"files": OrderedDict(), "commands": 0, "outside": 0, "unreadable": 0, "more": 0}
        self._seq += 1
        a["seq"] = self._seq
        self.agents.move_to_end(unit)
        while len(self.agents) > self.AGENTS_MAX:
            _, old = self.agents.popitem(last=False)
            d = self.dropped
            d["count"] += 1
            d["files"] += len(old["files"]) + old["more"]
            for k in ("commands", "outside", "unreadable"):
                d[k] += old[k]
        self.dirty = True
        return a

    def _unreadable(self, unit="orchestrator", n=1):
        self._agent(unit)["unreadable"] += n

    def _add(self, unit, rel, kind, ts):
        a = self._agent(unit)
        a["files"].pop(rel, None)
        a["files"][rel] = (kind, ts, self._seq)
        while len(a["files"]) > self.FILES_MAX:
            a["files"].popitem(last=False)
            a["more"] += 1

    def _file(self, unit, raw, kind, root, ts):
        status, rel = touched_path(raw, root, root)
        if status == "ok":
            self._add(unit, rel, kind, ts)
        elif status == "outside":
            self._agent(unit)["outside"] += 1
        else:
            self._agent(unit)["unreadable"] += 1

    def _remember(self, key, unit):
        """True when this (unit, id) is new and the replay scope still accepts; else counted and refused."""
        if key in self.replay:
            return False
        if self.closed or len(self.replay) >= self.REPLAY_MAX:
            self.closed = True
            self._unreadable(unit)
            return False
        self.replay.add(key)
        return True

    # ---- Claude --------------------------------------------------------------------------------
    def observe(self, ev, root, ts, generation=0):
        try:
            self._observe(ev, root, ts, generation)
        except Exception:       # noqa: BLE001 - a hostile event must never stop the runner; it is counted instead
            self._unreadable()

    def _retire_scope(self, generation):
        """A new session: the ended session's pending tool ids can never complete (counted per agent, then dropped)
        and its replay state is released; the totals stay in the per-agent counters."""
        for (unit, _tid) in list(self.pending):
            self._unreadable(unit)
        self.pending.clear()
        self.replay.clear()
        self.closed = False
        self.generation = generation
        self.dirty = True

    def _observe(self, ev, root, ts, generation):
        if generation != self.generation:
            self._retire_scope(generation)
        t = ev.get("type") if isinstance(ev, dict) else None
        if t in ("assistant", "user"):
            parent = ev.get("parent_tool_use_id")
            unit = "orchestrator" if parent is None or parent == "" else parent
            if not _valid_id(unit):
                self._unreadable()
                return
            msg = ev.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            if not isinstance(content, list):
                if t == "assistant" and msg is not None and isinstance(msg, dict) and content is not None:
                    self._unreadable(unit)
                return
            if len(content) > self.CHANGES_PER_EVENT:       # CH-7: at most 64 actions per event; the rest is counted
                content = content[:self.CHANGES_PER_EVENT]
                self._unreadable(unit)
            for b in content:
                if isinstance(b, dict):
                    (self._tool_use if t == "assistant" else self._tool_result)(b, unit, root, ts)
        elif t == "files_changed":
            self._codex(ev, root, ts)
        elif t == "command_observed":
            self._agent("orchestrator")["commands"] += 1
        elif t == "changes_unreadable":
            n = ev.get("count")
            self._unreadable("orchestrator", n if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 1 << 20 else 1)

    def _tool_use(self, b, unit, root, ts):
        if b.get("type") != "tool_use":
            return
        name = b.get("name")
        if not isinstance(name, str):
            self._unreadable(unit)
            return
        if name != "Bash" and name not in self.CLAUDE_KINDS:
            return
        tid = b.get("id")
        if not _valid_id(tid):
            self._unreadable(unit)
            return
        key = (unit, tid)
        if not self._remember(key, unit):
            return
        if name == "Bash":
            self._agent(unit)["commands"] += 1
            return
        inp = b.get("input") if isinstance(b.get("input"), dict) else {}
        raw = inp.get("notebook_path" if name == "NotebookEdit" else "file_path")
        status, rel = touched_path(raw, root, root)
        self.pending[key] = (status, self.CLAUDE_KINDS[name], rel)
        while len(self.pending) > self.PENDING_MAX:
            (old_unit, _), _v = self.pending.popitem(last=False)
            self._unreadable(old_unit)
        self.dirty = True

    def _tool_result(self, b, unit, root, ts):
        if b.get("type") != "tool_result":
            return
        tid = b.get("tool_use_id")
        if not _valid_id(tid):
            return
        entry = self.pending.pop((unit, tid), None)
        if entry is None:
            return
        err = b.get("is_error") if "is_error" in b else False
        if err is True:
            return
        status, kind, rel = entry
        if err is not False:
            self._unreadable(unit)
        elif status == "ok":
            self._add(unit, rel, kind, ts)
        elif status == "outside":
            self._agent(unit)["outside"] += 1
        else:
            self._agent(unit)["unreadable"] += 1

    # ---- Codex ---------------------------------------------------------------------------------
    def _codex(self, ev, root, ts):
        rows = ev.get("changes")
        if not isinstance(rows, list):
            self._unreadable()
            return
        if len(rows) > self.CHANGES_PER_EVENT:
            rows = rows[:self.CHANGES_PER_EVENT]
            self._unreadable()
        for row in rows:
            kind = self.CODEX_KINDS.get(row.get("kind")) if isinstance(row, dict) and isinstance(
                row.get("kind"), str) else None
            if kind is None:
                self._unreadable()
                continue
            self._file("orchestrator", row.get("path"), kind, root, ts)

    # ---- the record ----------------------------------------------------------------------------
    def _document(self):
        agents = []
        for unit, a in self.agents.items():
            agents.append({"unit_id": unit, "files": [{"path": p, "kind": k, "ts": t}
                                                      for p, (k, t, _s) in a["files"].items()],
                           "commands": a["commands"], "outside": a["outside"], "unreadable": a["unreadable"],
                           "more": a["more"]})
        return {"v": 2, "agents": agents, "dropped_agents": dict(self.dropped)}

    def document(self):
        """Format 2 within BYTES_MAX on the final serialized bytes: the oldest files, then the oldest agents, are
        evicted deterministically and counted (never truncated JSON, never a silent reset)."""
        doc = self._document()
        size = len(json.dumps(doc))
        while size > self.BYTES_MAX:
            order = sorted(((t, s, u, p) for u, a in self.agents.items() for p, (_k, t, s) in a["files"].items()))
            if not order:
                self.dropped_oldest_agent()
            freed = 0
            for _t, _s, u, p in order:
                if freed >= size - self.BYTES_MAX:
                    break
                self.agents[u]["files"].pop(p)
                self.agents[u]["more"] += 1
                freed += len(json.dumps({"path": p, "kind": "written", "ts": 0})) + 2
            doc = self._document()
            size = len(json.dumps(doc))
        return doc

    def dropped_oldest_agent(self):
        _, old = self.agents.popitem(last=False)
        d = self.dropped
        d["count"] += 1
        d["files"] += len(old["files"]) + old["more"]
        for k in ("commands", "outside", "unreadable"):
            d[k] += old[k]


class CoreRecords:
    def __init__(self, directory, clock, max_rows=500, anchor=None):
        self.dir = Path(directory)
        self.anchor = anchor            # A4R-6: writes reach self.dir without following a link below it
        self.clock = clock
        self.max_rows = max_rows
        self._counts = {}
        self.changes = ChangeSet()
        self._changes_written = False

    def _ts(self):
        return int(self.clock())

    def _append(self, name, rec, max_rows=None):
        cap = max_rows or self.max_rows
        path = self.dir / name
        append_bytes(path, (json.dumps(rec) + "\n").encode(), self.anchor)    # A4R-6: no link, one regular file
        n = self._counts.get(name)
        n = (len(self._rows(name)) if n is None else n + 1)
        if n > cap:                                     # keep the newest three quarters, atomically
            lines = read_tail(path, ROWS_READ_MAX).decode("utf-8", "replace").splitlines()
            lines = lines[-(cap * 3 // 4):]
            atomic_write(path, "\n".join(lines) + "\n", anchor=self.anchor)
            n = len(lines)
        self._counts[name] = n

    def _rows(self, name):
        try:
            out = []
            for line in read_tail(self.dir / name, ROWS_READ_MAX).decode("utf-8", "replace").splitlines():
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

    # ---- changes (decision 697) ---------------------------------------------------------------
    # The runner's git view stays off (decisions 680, 697). The list of files each agent changed comes from the
    # agents' own actions (ChangeSet); nothing of the project, its files or its repository is read.
    def observe_changes(self, ev, root, generation=0):
        self.changes.observe(ev, str(root), self._ts(), generation)

    def sync_changes(self, project):
        """changes.json (format 2) and an empty diffs.jsonl; the first call always writes (it replaces an older format),
        later calls write only when something changed."""
        if self._changes_written and not self.changes.dirty:
            return True
        atomic_write(self.dir / "changes.json", self.changes.document(), anchor=self.anchor)
        atomic_write(self.dir / "diffs.jsonl", "", anchor=self.anchor)
        self._changes_written, self.changes.dirty = True, False
        return True
