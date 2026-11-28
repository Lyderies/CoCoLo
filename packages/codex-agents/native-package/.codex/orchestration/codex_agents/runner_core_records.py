"""Records the core API reads, written by the runner (formats: cocolo-tm0 tm0-api-reqs 55eb3d40).

  activity.jsonl      {"unit_id","ts","kind":"tool|output","name"?,"text"}          text <= 500
  changes.json        {"worktrees":[{"name","branch","files":[{"path","status"}],"commits":[{"id","summary"}]}]}
  diffs.jsonl         {"path","diff","ts"}                                           diff <= 60000 bytes
  messages.jsonl      {"id":"M-n","ts","role","text","unit_id"?}
  history.jsonl       stop record {"type":"stop","id":"H-n","code","reason","by","ts","next","unit_id"?,"v":1}
  command_acks.jsonl  {"type":"ack","command_id","action","unit_id"?,"state":"done|refused","reason","ts","v":1}

Appends are one O_APPEND write; when a file passes its cap it is rewritten atomically with the newest rows.
"""
import json
import os
from pathlib import Path

from . import runner_proc as orch_proc
from .runner_records import atomic_write

TEXT_MAX = 500
MSG_MAX = 2000
DIFF_MAX = 60000
MAX_FILES, MAX_COMMITS, MAX_WORKTREES, MAX_DIFFS = 200, 10, 8, 20
GIT_TIMEOUT = 5
GIT_OUT_MAX = 1 << 20     # git output kept in memory: more is cut off (the diff cap and file caps are far below)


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
    @staticmethod
    def _git(cwd, *args, limit=GIT_OUT_MAX):
        """Text output of a git command, at most `limit` bytes of it (the process is stopped once it has produced
        more); None when git fails or times out. Git runs under orch_proc: its whole process group is ended at the
        timeout and on every exit path, so a helper holding the pipe cannot outlive it."""
        try:
            r = orch_proc.git(cwd, *args, timeout=GIT_TIMEOUT, limit=limit)  # decision 669: hardened
        except (OSError, ValueError):
            return None
        if r.timed_out or (r.returncode != 0 and not r.cut):
            return None
        return r.stdout.decode("utf-8", "replace")

    def _worktrees(self, project):
        out = self._git(project, "worktree", "list", "--porcelain")
        paths = [line[9:] for line in (out or "").splitlines() if line.startswith("worktree ")]
        return (paths or [str(project)])[:MAX_WORKTREES]

    def _files(self, cwd):
        out = self._git(cwd, "status", "--porcelain", "-z")
        if out is None:
            return None
        files, parts, i = [], out.split("\0"), 0
        while i < len(parts):
            e = parts[i]
            i += 1
            if len(e) < 4:
                continue
            x, y, path = e[0], e[1], e[3:]
            if x in "RC":
                i += 1                      # the old name follows
            st = "?" if x == "?" else (x if x != " " else y)
            if "\n" not in path and "\r" not in path:
                files.append({"path": path, "status": st})
        return files[:MAX_FILES]

    def sync_changes(self, project):
        """changes.json and diffs.jsonl from git; nothing is written when git gives no answer (the core says unknown).

        Decision 674: a repository whose drivers cannot all be switched off (orch_proc.UnsafeRepository) gets no
        status, diff or log at all; the change view says so in a plain line and keeps no earlier diff."""
        try:
            return self._sync_changes(Path(project))
        except orch_proc.UnsafeRepository:
            atomic_write(self.dir / "changes.json", {"worktrees": "unknown", "reason": orch_proc.UNSAFE_REASON})
            atomic_write(self.dir / "diffs.jsonl", "")
            return True

    def _sync_changes(self, project):
        if self._git(project, "rev-parse", "--git-dir") is None:
            return False
        wts, primary = [], None
        for path in self._worktrees(project):
            files = self._files(path)
            if files is None:
                continue
            branch = (self._git(path, "rev-parse", "--abbrev-ref", "HEAD") or "").strip() or "unknown"
            commits = []
            for line in (self._git(path, "log", "-n", str(MAX_COMMITS), "--format=%h%x09%s") or "").splitlines():
                cid, _, summary = line.partition("\t")
                commits.append({"id": cid, "summary": summary[:200]})
            wts.append({"name": Path(path).name, "branch": branch, "files": files, "commits": commits})
            if primary is None:
                primary = (path, files)
        if not wts:
            return False
        atomic_write(self.dir / "changes.json", {"worktrees": wts})
        rows = []
        for f in primary[1][:MAX_DIFFS]:
            if f["status"] == "?":
                continue
            d = self._git(primary[0], "diff", "HEAD", "--", f["path"], limit=DIFF_MAX + 8)
            if d:
                rows.append({"path": f["path"], "diff": d.encode()[:DIFF_MAX].decode("utf-8", "ignore"),
                             "ts": self._ts()})
        atomic_write(self.dir / "diffs.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        return True
