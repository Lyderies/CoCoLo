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
        self._hashes = {}  # decision 676: (worktree, path) -> (stat, blob id) of hashed working files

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
    # Decision 676 (S32-GIT-HARDENED): the change view reads helper-free plumbing only (no porcelain status, diff or
    # log): worktrees from `rev-parse --git-common-dir` and its worktrees folder, the HEAD tree (`ls-tree`), the
    # index (`ls-files -s`), untracked paths (`ls-files --others --exclude-standard`), blobs (`cat-file blob`) and
    # commits (`rev-list --format`). Working files are hashed here, without git filters (by their stat first, cached),
    # staged/unstaged/untracked and the diff text are computed here. None of these commands reads attributes or runs
    # a filter, driver, textconv, hook, pager or fsmonitor, so no configuration change between any check and a read
    # can make one run. The view says that contents are shown without git filters (NO_FILTER_NOTE).
    NO_FILTER_NOTE = "Contents are shown without git filters."
    STILL_READING = "CoCoLo is still reading this repository's files; changes are shown on a later update"

    @staticmethod
    def _git_raw(cwd, *args, limit=GIT_OUT_MAX):
        """Raw output of one plumbing read, at most `limit` bytes; None when git fails or times out. Git runs under
        orch_proc: its whole process group is ended at the timeout and on every exit path."""
        try:
            r = orch_proc.git(cwd, *args, timeout=GIT_TIMEOUT, limit=limit)  # decision 669/676: hardened plumbing
        except (OSError, ValueError):
            return None
        if r.timed_out or r.cut or r.returncode != 0:
            return None
        return r.stdout

    @classmethod
    def _git(cls, cwd, *args, limit=GIT_OUT_MAX):
        out = cls._git_raw(cwd, *args, limit=limit)
        return None if out is None else out.decode("utf-8", "replace")

    def _worktrees(self, project):
        common = (self._git(project, "rev-parse", "--git-common-dir") or "").strip()
        if not common:
            return [str(project)]
        common = Path(common) if os.path.isabs(common) else Path(project) / common
        paths = []
        try:
            common = common.resolve()
            if (common.parent / ".git").resolve() == common:
                paths.append(str(common.parent))
            linked = common / "worktrees"
            for entry in sorted(linked.iterdir()) if linked.is_dir() else ():
                try:
                    gitdir = (entry / "gitdir").read_bytes().decode("utf-8", "replace").strip()
                except OSError:
                    continue
                if gitdir and "\n" not in gitdir:
                    paths.append(str(Path(gitdir).parent))
        except OSError:
            pass
        return (paths or [str(project)])[:MAX_WORKTREES]

    def _object_format(self, cwd):
        return "sha256" if (self._git(cwd, "rev-parse", "--show-object-format") or "").strip() == "sha256" else "sha1"

    @staticmethod
    def _entries(raw, fields):
        """-z records of `<fields space separated>\t<path>` -> {path bytes: (fields...)}."""
        out = {}
        for record in (raw or b"").split(b"\0"):
            head, tab, path = record.partition(b"\t")
            if tab and path:
                parts = head.split(b" ")
                if len(parts) == fields:
                    out[path] = tuple(part.decode("ascii", "replace") for part in parts)
        return out

    def _working(self, cwd, path, mode, algorithm):
        """(mode, blob id, bytes) of a working-tree file read without filters; None when it is gone; RuntimeError when
        the hashing budget of this update is spent (_HashBudget)."""
        import hashlib
        import stat as st
        full = os.path.join(cwd, os.fsdecode(path))
        try:
            info = os.lstat(full)
        except OSError:
            return None
        if st.S_ISLNK(info.st_mode):
            kind, data = "120000", os.fsencode(os.readlink(full))
        elif st.S_ISREG(info.st_mode):
            kind, data = ("100755" if info.st_mode & 0o100 else "100644"), None
        elif st.S_ISDIR(info.st_mode) and mode == "160000":
            return mode, None, None                         # a submodule: ignored, as status --ignore-submodules
        else:
            return None
        key = (cwd, path)
        stamp = (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_mode)
        cached = self._hashes.get(key)
        if data is None and cached is not None and cached[0] == stamp:
            return kind, cached[1], None
        if data is None:
            # Each update hashes at least one file, so a file larger than the budget never stalls the view.
            if self._hash_budget != HASH_BUDGET_BYTES and self._hash_budget - info.st_size < 0:
                raise _HashBudget()
            self._hash_budget -= info.st_size
            try:
                with open(full, "rb") as stream:
                    data = stream.read()
            except OSError:
                return None
        digest = hashlib.new(algorithm, b"blob %d\0" % len(data) + data).hexdigest()
        if kind != "120000":
            self._hashes[key] = (stamp, digest)
        return kind, digest, data

    def _files(self, cwd, algorithm="sha1", details=None):
        """[{path, status}] as `git status --porcelain` reports them (staged code first, then the worktree's), from
        plumbing; `details` (if given) receives path -> (HEAD entry, worktree entry) for the diffs."""
        head = self._git_raw(cwd, "ls-tree", "-r", "-z", "--full-tree", "HEAD")
        head = self._entries(head, 3) if head is not None else {}
        index_raw = self._git_raw(cwd, "ls-files", "-s", "-z")
        if index_raw is None:
            return None
        index, conflicted = {}, set()
        for path, (mode, oid, stage) in self._entries(index_raw, 3).items():
            if stage != "0":
                conflicted.add(path)
            else:
                index[path] = (mode, oid)
        for record in index_raw.split(b"\0"):                # every stage of a conflicted path
            head_part, tab, path = record.partition(b"\t")
            if tab and head_part.split(b" ")[-1:] != [b"0"]:
                conflicted.add(path)
        others = self._git_raw(cwd, "ls-files", "-z", "--others", "--exclude-standard", "--directory",
                               "--no-empty-directory")
        if others is None:
            return None
        live = set()
        changed = {}
        for path in sorted(set(head) | set(index) | conflicted):
            if path in conflicted:
                changed[path] = "U"
                continue
            old = head.get(path)
            new = index.get(path)
            x = " "
            if old is None:
                x = "A"
            elif new is None:
                x = "D"
            elif old[0] == "160000" or new[0] == "160000":
                x = " "
            elif (old[0] == "120000") != (new[0] == "120000"):
                x = "T"
            elif old[2] != new[1] or old[0] != new[0]:
                x = "M"
            y = " "
            work = None
            if new is not None:
                live.add((cwd, path))
                work = self._working(cwd, path, new[0], algorithm)
                if work is None:
                    y = "D"
                elif new[0] == "160000":
                    y = " "
                elif (new[0] == "120000") != (work[0] == "120000"):
                    y = "T"
                elif work[1] != new[1] or work[0] != new[0]:
                    y = "M"
            if x != " " or y != " ":
                changed[path] = x if x != " " else y
                if details is not None:
                    details[path] = (old if old is None else (old[0], old[2]), work)
        for key in [key for key in self._hashes if key[0] == cwd and key not in live]:
            del self._hashes[key]
        files = []
        for path, status in changed.items():
            name = path.decode("utf-8", "replace")
            if "\n" not in name and "\r" not in name:
                files.append({"path": name, "status": status})
        for path in sorted(p for p in others.split(b"\0") if p):
            name = path.decode("utf-8", "replace")
            if "\n" not in name and "\r" not in name:
                files.append({"path": name, "status": "?"})
        return files[:MAX_FILES]

    def _commits(self, cwd):
        out = self._git(cwd, "rev-list", "-n", str(MAX_COMMITS), "--format=%h%x09%s", "HEAD")
        commits, lines = [], (out or "").splitlines()
        for header, line in zip(lines[0::2], lines[1::2]):
            if header.startswith("commit "):
                cid, _, summary = line.partition("\t")
                commits.append({"id": cid, "summary": summary[:200]})
        return commits

    def _blob(self, cwd, oid):
        return self._git_raw(cwd, "cat-file", "blob", oid, limit=DIFF_MAX * 4)

    def sync_changes(self, project):
        """changes.json and diffs.jsonl from git; nothing is written when git gives no answer (the core says unknown).

        Decision 674: a repository whose drivers cannot all be switched off (orch_proc.UnsafeRepository) gets no
        reads at all; the change view says so in a plain line and keeps no earlier diff. Decision 676: plumbing
        only, contents without filters (NO_FILTER_NOTE)."""
        self._hash_budget = HASH_BUDGET_BYTES
        try:
            return self._sync_changes(Path(project))
        except orch_proc.UnsafeRepository:
            atomic_write(self.dir / "changes.json", {"worktrees": "unknown", "reason": orch_proc.UNSAFE_REASON})
            atomic_write(self.dir / "diffs.jsonl", "")
            return True
        except _HashBudget:
            # Bounded hashing: the files read so far are remembered by their stat, so a later update goes on.
            atomic_write(self.dir / "changes.json", {"worktrees": "unknown", "reason": self.STILL_READING})
            atomic_write(self.dir / "diffs.jsonl", "")
            return True

    def _sync_changes(self, project):
        if self._git(project, "rev-parse", "--git-dir") is None:
            return False
        wts, primary = [], None
        for path in self._worktrees(project):
            algorithm, details = self._object_format(path), {}
            files = self._files(path, algorithm, details)
            if files is None:
                continue
            branch = (self._git(path, "rev-parse", "--abbrev-ref", "HEAD") or "").strip() or "unknown"
            wts.append({"name": Path(path).name, "branch": branch, "files": files, "commits": self._commits(path)})
            if primary is None:
                primary = (path, files, details)
        if not wts:
            return False
        atomic_write(self.dir / "changes.json", {"worktrees": wts, "note": self.NO_FILTER_NOTE})
        rows = []
        for f in primary[1][:MAX_DIFFS]:
            if f["status"] == "?":
                continue
            entry = primary[2].get(f["path"].encode("utf-8", "surrogateescape"))
            d = None if entry is None else self._diff(primary[0], f["path"], *entry)
            if d:
                rows.append({"path": f["path"], "diff": d.encode()[:DIFF_MAX].decode("utf-8", "ignore"),
                             "ts": self._ts()})
        atomic_write(self.dir / "diffs.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        return True

    def _diff(self, cwd, path, old, work):
        """`git diff HEAD -- path` text from the HEAD blob and the working file (no filters, no textconv)."""
        old_mode, old_oid = old if old is not None else (None, None)
        if work is not None and work[0] == "160000" or old_mode == "160000":
            return None
        old_bytes = b"" if old is None else self._blob(cwd, old_oid)
        if old_bytes is None:
            return None
        new_mode, new_oid, new_bytes = work if work is not None else (None, None, None)
        if work is not None and new_bytes is None:
            try:
                with open(os.path.join(cwd, path), "rb") as stream:
                    new_bytes = stream.read(DIFF_MAX * 4 + 1)
            except OSError:
                return None
            if len(new_bytes) > DIFF_MAX * 4:
                return None                                 # as the HEAD side past the same read bound
        new_bytes = b"" if new_bytes is None else new_bytes
        if old is not None and work is not None and old_oid == new_oid and old_mode == new_mode:
            return None
        return git_style_diff(path, old_mode, old_oid, old_bytes, new_mode, new_oid, new_bytes)


class _HashBudget(Exception):
    """This update's file-hashing budget is spent; the next update goes on from the stat cache."""


ZERO_ID = "0000000"
HASH_BUDGET_BYTES = 256 * 1_048_576   # file bytes hashed in one update; the rest goes on in the next (stat cache)


def _function_line(lines, before):
    """git's default hunk-header function line: the nearest earlier line starting with a letter, '_' or '$'."""
    for line in reversed(lines[:before]):
        if line[:1].isalpha() or line[:1] in (b"_", b"$"):
            return b" " + line.rstrip(b"\r\n")[:80].rstrip()
    return b""


def git_style_diff(path, old_mode, old_oid, old_bytes, new_mode, new_oid, new_bytes):
    """A unified diff laid out as git prints `git diff HEAD -- path` (context 3, a/ b/ names, index line)."""
    import difflib

    def short(oid):
        return ZERO_ID if oid is None else oid[:7]

    name = path.encode("utf-8", "surrogateescape")
    out = [b"diff --git a/%s b/%s\n" % (name, name)]
    if old_mode is None:
        out.append(b"new file mode %s\n" % new_mode.encode())
        out.append(b"index %s..%s\n" % (short(None).encode(), short(new_oid).encode()))
    elif new_mode is None:
        out.append(b"deleted file mode %s\n" % old_mode.encode())
        out.append(b"index %s..%s\n" % (short(old_oid).encode(), short(None).encode()))
    elif old_mode != new_mode:
        out.append(b"old mode %s\nnew mode %s\n" % (old_mode.encode(), new_mode.encode()))
        if old_oid != new_oid:
            out.append(b"index %s..%s\n" % (short(old_oid).encode(), short(new_oid).encode()))
    else:
        out.append(b"index %s..%s %s\n" % (short(old_oid).encode(), short(new_oid).encode(), old_mode.encode()))
    if old_oid == new_oid and old_mode is not None and new_mode is not None:
        return b"".join(out).decode("utf-8", "replace")
    a_name = b"/dev/null" if old_mode is None else b"a/" + name
    b_name = b"/dev/null" if new_mode is None else b"b/" + name
    if b"\0" in old_bytes[:8000] or b"\0" in new_bytes[:8000]:
        out.append(b"Binary files %s and %s differ\n" % (a_name, b_name))
        return b"".join(out).decode("utf-8", "replace")
    out.append(b"--- %s\n+++ %s\n" % (a_name, b_name))
    a, b = old_bytes.splitlines(keepends=True), new_bytes.splitlines(keepends=True)

    def emit(sign, line):
        out.append(sign + line)
        if not line.endswith(b"\n"):
            out.append(b"\n\\ No newline at end of file\n")

    def span(start, stop):
        length = stop - start
        return b"%d" % (start + 1) if length == 1 else b"%d,%d" % (start if length == 0 else start + 1, length)

    for group in difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(3):
        i1, i2, j1, j2 = group[0][1], group[-1][2], group[0][3], group[-1][4]
        out.append(b"@@ -%s +%s @@%s\n" % (span(i1, i2), span(j1, j2), _function_line(a, i1)))
        for tag, a1, a2, b1, b2 in group:
            if tag == "equal":
                for line in a[a1:a2]:
                    emit(b" ", line)
                continue
            for line in a[a1:a2]:
                emit(b"-", line)
            for line in b[b1:b2]:
                emit(b"+", line)
    return b"".join(out).decode("utf-8", "replace")
