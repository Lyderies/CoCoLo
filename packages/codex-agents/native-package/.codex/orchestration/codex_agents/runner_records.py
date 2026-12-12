"""Orchestrator records (RT-18c, TERM-38): continuous state, versioned hand-offs with rolling retention,
a generated resume packet, and the read API `handoff.get` / `handoff.list`.

Layout under <records_dir>:
  state.json            continuous state: step, units, children, questions, decisions, branch/head
  handoffs/h-NNNN.json  one record per hand-off; the newest `keep_full` are full, older ones are summaries
  handoff.json          the latest handoff.get result (packet included), for the core API to serve

Every write is atomic (temp file, fsync, rename). Reads skip stray temp files and tolerate a corrupt file.
"""
import contextlib
import fcntl
import json
import os
import stat
import time
from datetime import datetime
from pathlib import Path

from . import runner_proc as orch_proc
from .immutable_import import UnsafeImport, snapshot, parse_json

PACKET_MAX_CHARS = 12000          # the packet's budget in UTF-8 BYTES (r5): a token is at least one byte in the
#                                   tokenizers in use, so this is a hard bound of 12000 tokens; about 3k for English
HANDOFF_TEXT_MAX = 20000          # characters of hand-off text kept in a record (read_handoff caps it lower)
SUMMARY_MAX = 400
FIELD_MAX = 500                   # step, decision and question text, per field (r3 F12)
MAX_QUESTIONS = 50
META_MAX = 200                    # each next-session field copied into a hand-off record
MAX_HANDOFFS = 128             # total full + summary records, not just full-text retention
MAX_UNITS = 50
CHILDREN_MAX = 2000
PACKET_QUESTIONS = 15             # pending questions listed in the packet (newest), each cut to PACKET_Q_CHARS
PACKET_Q_CHARS = 300


RECORD_MAX = 4 << 20             # A4R-5: a records JSON file read whole is at most this many bytes
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)


class UnsafeRecord(UnsafeImport):
    """A4R-5/A4R-6: a record that is a link, not a regular file, not ours, hard-linked or over its bound."""


def _exclusive_temp(path):
    """(fd, temp path) for a temp file created here and now: O_CREAT|O_EXCL|O_NOFOLLOW, owner-only. A name that
    already exists (another writer's temp file, a planted symlink) is never opened; another name is drawn."""
    for _ in range(100):
        tmp = path.with_name("%s.%d.%s.tmp" % (path.name, os.getpid(), os.urandom(8).hex()))
        try:
            return os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600), tmp
        except FileExistsError:
            continue
    raise FileExistsError("no free temp name next to %s" % path)


# ---- A4R-5: bounded reads of files a child can write --------------------------------------------------------
def open_regular(path, dir_fd=None):
    """Read-only fd of an existing regular file: O_NOFOLLOW (a link is refused) and O_NONBLOCK (a FIFO never blocks
    the opener); anything but a regular file is refused (UnsafeRecord)."""
    fd = os.open(path, os.O_RDONLY | _NOFOLLOW | os.O_NONBLOCK | _CLOEXEC, dir_fd=dir_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise UnsafeRecord("%s is not a regular file" % Path(path).name)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _read_fd(fd, cap):
    chunks, total = [], 0
    while total <= cap:
        chunk = os.read(fd, min(1 << 16, cap + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def read_bounded(path, cap=RECORD_MAX):
    """One immutable import; keep the existing public refusal type."""
    try:
        return snapshot(path, cap)
    except UnsafeImport as error:
        raise UnsafeRecord(str(error)) from error


def read_tail(path, cap=RECORD_MAX):
    try:
        return snapshot(path, cap, tail=True)
    except UnsafeImport as error:
        raise UnsafeRecord(str(error)) from error


# ---- A4R-6: writes under the project never follow a link -----------------------------------------------------
def dir_fd(directory, anchor=None, create=True):
    """An fd of `directory`. Every component below `anchor` (trusted, as the owner named it; default the directory
    itself) is opened O_NOFOLLOW|O_DIRECTORY, so a symlinked .orch or records folder is refused (ELOOP/ENOTDIR);
    missing components are created 0700. A directory that is not under the anchor it was given is refused
    (UnsafeRecord), never reached by its own path (A4-R fix round 1: the refusal no longer fails open)."""
    directory = Path(directory)
    anchor = directory if anchor is None else Path(anchor)
    try:
        parts = directory.relative_to(anchor).parts
    except ValueError:
        raise UnsafeRecord("records path is not under its anchor") from None
    if create:
        anchor.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(anchor, os.O_RDONLY | _DIRECTORY | _CLOEXEC)
    try:
        for part in parts:
            if part in ("..", "."):
                raise UnsafeRecord("records path leaves its anchor")
            try:
                nxt = os.open(part, os.O_RDONLY | _DIRECTORY | _NOFOLLOW | _CLOEXEC, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                nxt = os.open(part, os.O_RDONLY | _DIRECTORY | _NOFOLLOW | _CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd


def _own_regular(fd, single_link=True):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or (single_link and info.st_nlink != 1)):
        raise UnsafeRecord("refused to write through a link, special or foreign file")


def open_append(path, anchor=None):
    """An O_APPEND fd of a records file under `anchor`: created owner-only, never through a symlink (O_NOFOLLOW),
    and refused unless it is a regular file of ours with one link, all checked before anything is written."""
    path = Path(path)
    dfd = dir_fd(path.parent, anchor)
    try:
        fd = os.open(path.name, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NOFOLLOW | os.O_NONBLOCK | _CLOEXEC, 0o600,
                     dir_fd=dfd)
    finally:
        os.close(dfd)
    try:
        _own_regular(fd)
    except BaseException:
        os.close(fd)
        raise
    return fd


def append_bytes(path, data, anchor=None):
    fd = open_append(path, anchor)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
    finally:
        os.close(fd)


def open_lock(path, anchor=None):
    """A lock file's fd: O_NOFOLLOW, created owner-only, refused unless a regular file of ours."""
    path = Path(path)
    dfd = dir_fd(path.parent, anchor)
    try:
        fd = os.open(path.name, os.O_RDWR | os.O_CREAT | _NOFOLLOW | os.O_NONBLOCK | _CLOEXEC, 0o600, dir_fd=dfd)
    finally:
        os.close(dfd)
    try:
        _own_regular(fd, single_link=False)
    except BaseException:
        os.close(fd)
        raise
    return fd


def remove(path, anchor=None):
    """Unlink a marker under `anchor` (the name itself is removed, never a link's target; no folder is followed)."""
    path = Path(path)
    try:
        dfd = dir_fd(path.parent, anchor, create=False)
    except FileNotFoundError:
        return
    try:
        os.unlink(path.name, dir_fd=dfd)
    except FileNotFoundError:
        pass
    finally:
        os.close(dfd)


def unlink_names(directory, names, anchor=None):
    """Unlink plain file `names` in `directory`, all through one descriptor of it reached from `anchor` without
    following a link (A4-R fix round 1: a folder swapped for a link is refused, never pruned through)."""
    names = list(names)
    if not names:
        return
    dfd = dir_fd(directory, anchor, create=False)
    try:
        for name in names:
            if not name or "/" in name or name in (".", ".."):
                raise UnsafeRecord("not a plain record name")
            try:
                os.unlink(name, dir_fd=dfd)
            except FileNotFoundError:
                pass
    finally:
        os.close(dfd)


def secure_dir(directory, anchor=None, mode=0o700):
    """Create `directory` under `anchor` without following a link and set its mode through that descriptor."""
    fd = dir_fd(directory, anchor)
    try:
        os.fchmod(fd, mode)
    finally:
        os.close(fd)


def atomic_write(path, data, durable=False, anchor=None, confirm=False):
    """Write to a temp file of its own (created exclusively, never shared between writers), fsync, rename; a failure
    leaves no temp file. durable=True also fsyncs the directory, so the rename itself survives a power loss.
    A file-sync error always propagates. A directory-sync error propagates only with confirm=True (D1257: the legacy
    migration must prove its rename durable); otherwise it is tolerated as before, because some file systems refuse to
    sync a directory and ordinary state saves must keep working there. After a raised directory-sync failure the
    published name may exist but is not confirmed durable.
    A4R-6: with an `anchor` the folder is reached without following a link below it (no anchor: the folder as given);
    the rename replaces the name, never writing through a link or into a hard-linked inode."""
    path = Path(path)
    if anchor is None:              # no anchor: the folder as given (its own final rename still never follows a link)
        _atomic_write_path(path, data, durable, confirm)
        return
    dfd = dir_fd(path.parent, anchor)
    try:
        for _ in range(100):
            tmp = "%s.%d.%s.tmp" % (path.name, os.getpid(), os.urandom(8).hex())
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC, 0o600, dir_fd=dfd)
                break
            except FileExistsError:
                continue
        else:
            raise FileExistsError("no free temp name next to %s" % path)
        try:
            with os.fdopen(fd, "wb" if isinstance(data, bytes) else "w") as fh:     # bytes are kept as they are
                fh.write(data if isinstance(data, (str, bytes)) else json.dumps(data))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path.name, src_dir_fd=dfd, dst_dir_fd=dfd)
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=dfd)
            except OSError:
                pass
            raise
        if durable:
            try:
                os.fsync(dfd)
            except OSError:
                if confirm:
                    raise
    finally:
        os.close(dfd)


def _atomic_write_path(path, data, durable, confirm=False):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = _exclusive_temp(path)
    try:
        with os.fdopen(fd, "wb" if isinstance(data, bytes) else "w") as fh:
            fh.write(data if isinstance(data, (str, bytes)) else json.dumps(data))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if durable:
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        except OSError:
            if confirm:
                raise
        finally:
            os.close(dfd)


@contextlib.contextmanager
def locked(directory, anchor=None):
    """Exclusive cross-process lock for a read-modify-write of the records in `directory` (the runner and the
    `record` CLI both write state.json). A4R-6: the lock file is never opened through a link."""
    d = Path(directory)
    fd = open_lock(d / ".records.lock", anchor)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)        # closing releases the flock


def _read_json(path):
    try:
        v = parse_json(read_bounded(path, RECORD_MAX))
        return v if isinstance(v, dict) else None
    except (OSError, ValueError, RecursionError):
        return None


def _empty_state():
    return {"step": None, "activity": None, "units": {}, "children": None, "questions": [], "decisions": [],
            "branch": None, "head": None, "updated": None}


class Records:
    def __init__(self, directory, keep_full=3, max_decisions=20, clock=time.time, anchor=None):
        self.dir = Path(directory)
        self.anchor = anchor            # A4R-6: writes reach self.dir without following a link below it
        self.keep_full = max(1, int(keep_full))
        self.max_decisions = max_decisions
        self.clock = clock

    def _lock(self):
        """The lock every read-modify-write below takes: the folder's own `.records.lock`. GL-STORE-1: the protected
        runner store (runner_store.StoreRecords) replaces it with the store's one shared lock."""
        return locked(self.dir, self.anchor)

    def _read_json(self, path):
        """Read seam: protected stores retain their checked directory descriptor through the read."""
        return _read_json(path)

    # ---- continuous state ---------------------------------------------------------------------
    def state(self):
        st = _empty_state()
        cur = self._read_json(self.dir / "state.json")
        if cur:
            st.update(cur)
        return st

    def _save(self, st):
        st["updated"] = self._now()
        atomic_write(self.dir / "state.json", st, anchor=self.anchor)

    def _mutate(self, **fields):
        with self._lock():
            st = self.state()
            st.update(fields)
            self._save(st)

    def _now(self):
        return datetime.fromtimestamp(self.clock()).isoformat(timespec="seconds")

    def set_step(self, step):
        self._mutate(step=step if step is None else str(step)[:FIELD_MAX])

    def set_activity(self, text):
        """Automatic: first line of the orchestrator's latest reply. `step` stays what the orchestrator declared."""
        self._mutate(activity=text if text is None else str(text)[:FIELD_MAX])

    def set_units(self, units):
        self._mutate(units={str(k)[:100]: str(v)[:100] for k, v in list(units.items())[:MAX_UNITS]})

    def set_children(self, children):
        self._mutate(children=None if children is None else str(children)[:CHILDREN_MAX])

    def set_git(self, branch, head):
        self._mutate(branch=branch if branch is None else str(branch)[:META_MAX],
                     head=head if head is None else str(head)[:META_MAX])

    def add_question(self, qid, text):
        with self._lock():
            st = self.state()
            st["questions"] = ([q for q in st["questions"] if q.get("id") != qid]
                               + [{"id": str(qid)[:META_MAX], "text": str(text)[:FIELD_MAX]}])[-MAX_QUESTIONS:]
            self._save(st)

    def resolve_question(self, qid):
        with self._lock():
            st = self.state()
            st["questions"] = [q for q in st["questions"] if q.get("id") != qid]
            self._save(st)

    def note_decision(self, text):
        with self._lock():
            st = self.state()
            st["decisions"] = (st["decisions"] + [{"ts": self._now(), "text": str(text)[:FIELD_MAX]}])[-self.max_decisions:]
            self._save(st)

    def snapshot_git(self, cwd):
        """Best-effort branch and HEAD; never raises."""
        def git(*a):
            try:
                r = orch_proc.git(cwd, *a, timeout=5, limit=4096)  # GL-STORE-9: config-proof, no process
            except (OSError, ValueError):
                return None
            return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None
        b, h = git("rev-parse", "--abbrev-ref", "HEAD"), git("rev-parse", "--short", "HEAD")
        if b or h:
            self.set_git(b, h)

    # ---- hand-offs ----------------------------------------------------------------------------
    def _hdir(self):
        return self.dir / "handoffs"

    def handoffs(self):
        out = []
        for p in sorted(self._hdir().glob("h-*.json")):
            rec = self._read_json(p)
            if rec and "version" in rec:
                out.append(rec)
        return sorted(out, key=lambda r: r["version"])

    def _summary(self, rec):
        d = "; ".join(x["text"] for x in rec.get("decisions", [])[-3:])
        s = "v%d %s session %s objective %s decisions: %s" % (
            rec["version"], rec.get("created", ""), rec.get("session") or "-",
            (rec.get("next") or {}).get("phase") or rec.get("step") or "-", d or "-")
        return s[:SUMMARY_MAX]

    def write_handoff(self, text, nxt, session=None, reason=None):
        """Store a new full hand-off record; older ones beyond keep_full are reduced to a summary in place. The
        version is allocated and every file published under the records lock (r4: two writers never share one)."""
        with self._lock():
            return self._write_handoff(text, nxt, session, reason)

    def defer_handoff(self, version, why):
        """Mark a written hand-off as not used: the close was deferred and the session kept working after it."""
        with self._lock():
            p = self._hdir() / ("h-%04d.json" % version)
            rec = self._read_json(p)
            if rec and rec.get("version") == version:
                rec["deferred"] = str(why)[:META_MAX]
                atomic_write(p, rec, anchor=self.anchor)
                atomic_write(self.dir / "handoff.json", self.get(), anchor=self.anchor)

    def _write_handoff(self, text, nxt, session, reason):
        existing = self.handoffs()
        version = (existing[-1]["version"] if existing else 0) + 1
        st = self.state()
        cap = lambda v: v if v is None else str(v)[:META_MAX]       # noqa: E731
        rec = {"version": version, "kind": "full", "created": self._now(), "session": cap(session),
               "reason": cap(reason),
               "next": {str(k)[:40]: cap(v) for k, v in list(dict(nxt or {}).items())[:10]},
               "text": str(text)[:HANDOFF_TEXT_MAX], "step": st["step"], "units": st["units"],
               "children": st["children"], "questions": st["questions"], "decisions": st["decisions"],
               "branch": st["branch"], "head": st["head"]}
        rec["summary"] = self._summary(rec)
        atomic_write(self._hdir() / ("h-%04d.json" % version), rec, anchor=self.anchor)
        full = [r for r in self.handoffs() if r["kind"] == "full"]
        for r in full[:-self.keep_full]:
            small = {"version": r["version"], "kind": "summary", "created": r["created"],
                     "session": r.get("session"), "summary": r["summary"], "next": r.get("next", {})}
            atomic_write(self._hdir() / ("h-%04d.json" % r["version"]), small, anchor=self.anchor)
        unlink_names(self._hdir(), ["h-%04d.json" % old["version"] for old in self.handoffs()[:-MAX_HANDOFFS]],
                     self.anchor)       # A4-R fix round 1: one anchored folder descriptor, never a path
        atomic_write(self.dir / "handoff.json", self.get(), anchor=self.anchor)
        return version

    # ---- packet and read API ------------------------------------------------------------------
    def resume_packet(self, preamble=None, version=None):
        hs = self.handoffs()
        st = self.state()
        if not hs and not any((st["step"], st["units"], st["children"], st["questions"], st["decisions"])):
            return None
        full = [h for h in hs if h["kind"] == "full"]
        last = (next((h for h in full if h["version"] == version), None) if version else (full[-1] if full else None))
        older = [h["summary"] for h in hs if h["kind"] == "summary"][-10:]
        body = last["text"].strip() if last else ""

        def build(body_text, with_older, ndec, nunits, with_activity):
            parts = [preamble.strip()] if preamble else []
            parts.append("RESUME PACKET (generated from CoCoLo records; no chat history is needed).")
            if last:
                parts.append("## Last hand-off (v%d, %s%s)\n%s" % (
                    last["version"], last["created"],
                    ", written but not used: the session kept working after it" if last.get("deferred") else "",
                    body_text))
            parts.append("## Current state (recorded as it happened)")
            parts.append("step: %s" % (st["step"] or "unknown"))
            if st["activity"] and with_activity:
                parts.append("last activity: %s" % st["activity"])
            if st["branch"] or st["head"]:
                parts.append("git: branch %s HEAD %s" % (st["branch"], st["head"]))
            if st["units"]:
                parts.append("open units: " + "; ".join("%s: %s" % kv for kv in list(st["units"].items())[:nunits]))
            parts.append("pending owner questions: " + ("; ".join(      # "[id] text": the runner checks what is carried
                "[%s] %s" % (q.get("id"), q["text"][:PACKET_Q_CHARS]) for q in st["questions"][-PACKET_QUESTIONS:])
                or "none"))
            parts.append("last decisions: " + ("; ".join(d["text"] for d in st["decisions"][-ndec:]) or "none"))
            parts.append("Open CoCoLo children (they are never blocked by a hand-off and keep running): "
                         + (st["children"] or "none recorded"))
            if older and with_older:
                parts.append("## Earlier hand-offs (summaries)\n" + "\n".join(older))
            parts.append("Continue seamlessly: do not ask the owner to repeat anything; answer pending questions first.")
            return "\n\n".join(parts)

        def size(t):
            return len(t.encode("utf-8"))

        pkt = build(body, True, 10, MAX_UNITS, True)
        # Over the budget (UTF-8 bytes): shed what continuation needs least, in this order. Pending questions, children
        # and the closing instruction are kept whole (each is capped at ingestion); a question left out is sent on its
        # own by the runner anyway, since it counts as carried only when the packet holds it whole.
        for with_older, ndec, nunits, with_act in ((False, 10, MAX_UNITS, True), (False, 3, 10, False)):
            if size(pkt) <= PACKET_MAX_CHARS:
                break
            pkt = build(body, with_older, ndec, nunits, with_act)
            if size(pkt) > PACKET_MAX_CHARS and last:      # then the hand-off body: cut it to fit, with a marker
                keep = body
                while keep and size(pkt) > PACKET_MAX_CHARS:
                    over = size(pkt) - PACKET_MAX_CHARS
                    keep = keep[:max(len(keep) - max(over, 16) - 40, 0)]
                    pkt = build(keep + "\n[truncated]", with_older, ndec, nunits, with_act)
        if size(pkt) > PACKET_MAX_CHARS:                   # last resort: cut the middle, keep the head and the tail
            tail = pkt.encode("utf-8")[-1500:].decode("utf-8", "ignore")
            room = PACKET_MAX_CHARS - size(tail) - 20
            pkt = pkt.encode("utf-8")[:room].decode("utf-8", "ignore") + "\n[truncated]\n" + tail
        return pkt

    def get(self, version=None, preamble=None):
        """handoff.get shape: {version, kind, created, session, next, text?, summary, state, packet}."""
        hs = self.handoffs()
        st = self.state()
        if version is None:
            h = hs[-1] if hs else None
        else:
            h = next((x for x in hs if x["version"] == version), None)
            if h is None:
                return None
        pkt = self.resume_packet(preamble=preamble, version=(h["version"] if h and h["kind"] == "full" else None))
        if h is None and pkt is None:
            return None
        return {"version": h["version"] if h else None, "kind": h["kind"] if h else None,
                "created": h["created"] if h else None, "session": h.get("session") if h else None,
                "next": (h or {}).get("next", {}), "text": (h or {}).get("text"),
                "summary": (h or {}).get("summary"), "state": st, "packet": pkt}


def handoff_get(directory, version=None, preamble=None, keep_full=3):
    """Read API `handoff.get`: a pure function of the records directory."""
    d = Path(directory)
    if not d.is_dir():
        return None
    return Records(d, keep_full=keep_full).get(version, preamble)


def handoff_list(directory):
    """Read API `handoff.list`: version, kind, created, session, summary for every hand-off."""
    return [{k: h.get(k) for k in ("version", "kind", "created", "session", "summary")}
            for h in Records(directory).handoffs()]
