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
import time
from datetime import datetime
from pathlib import Path

from . import runner_proc as orch_proc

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


def _exclusive_temp(path):
    """(fd, temp path) for a temp file created here and now: O_CREAT|O_EXCL|O_NOFOLLOW, owner-only. A name that
    already exists (another writer's temp file, a planted symlink) is never opened; another name is drawn."""
    for _ in range(100):
        tmp = path.with_name("%s.%d.%s.tmp" % (path.name, os.getpid(), os.urandom(8).hex()))
        try:
            return os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600), tmp
        except FileExistsError:
            continue
    raise FileExistsError("no free temp name next to %s" % path)


def atomic_write(path, data, durable=False):
    """Write to a temp file of its own (created exclusively, never shared between writers), fsync, rename; a failure
    leaves no temp file. durable=True also fsyncs the directory, so the rename itself survives a power loss."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = _exclusive_temp(path)
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))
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
            pass
        finally:
            os.close(dfd)


@contextlib.contextmanager
def locked(directory):
    """Exclusive cross-process lock for a read-modify-write of the records in `directory` (the runner and the
    `record` CLI both write state.json)."""
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(d / ".records.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)        # closing releases the flock


def _read_json(path):
    try:
        v = json.loads(Path(path).read_text())
        return v if isinstance(v, dict) else None
    except (OSError, ValueError, RecursionError):
        return None


def _empty_state():
    return {"step": None, "activity": None, "units": {}, "children": None, "questions": [], "decisions": [],
            "branch": None, "head": None, "updated": None}


class Records:
    def __init__(self, directory, keep_full=3, max_decisions=20, clock=time.time):
        self.dir = Path(directory)
        self.keep_full = max(1, int(keep_full))
        self.max_decisions = max_decisions
        self.clock = clock

    # ---- continuous state ---------------------------------------------------------------------
    def state(self):
        st = _empty_state()
        cur = _read_json(self.dir / "state.json")
        if cur:
            st.update(cur)
        return st

    def _save(self, st):
        st["updated"] = self._now()
        atomic_write(self.dir / "state.json", st)

    def _mutate(self, **fields):
        with locked(self.dir):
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
        with locked(self.dir):
            st = self.state()
            st["questions"] = ([q for q in st["questions"] if q.get("id") != qid]
                               + [{"id": str(qid)[:META_MAX], "text": str(text)[:FIELD_MAX]}])[-MAX_QUESTIONS:]
            self._save(st)

    def resolve_question(self, qid):
        with locked(self.dir):
            st = self.state()
            st["questions"] = [q for q in st["questions"] if q.get("id") != qid]
            self._save(st)

    def note_decision(self, text):
        with locked(self.dir):
            st = self.state()
            st["decisions"] = (st["decisions"] + [{"ts": self._now(), "text": str(text)[:FIELD_MAX]}])[-self.max_decisions:]
            self._save(st)

    def snapshot_git(self, cwd):
        """Best-effort branch and HEAD; never raises."""
        def git(*a):
            try:
                r = orch_proc.git(cwd, *a, timeout=5, limit=4096)  # decision 669: hardened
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
            rec = _read_json(p)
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
        with locked(self.dir):
            return self._write_handoff(text, nxt, session, reason)

    def defer_handoff(self, version, why):
        """Mark a written hand-off as not used: the close was deferred and the session kept working after it."""
        with locked(self.dir):
            p = self._hdir() / ("h-%04d.json" % version)
            rec = _read_json(p)
            if rec and rec.get("version") == version:
                rec["deferred"] = str(why)[:META_MAX]
                atomic_write(p, rec)
                atomic_write(self.dir / "handoff.json", self.get())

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
        atomic_write(self._hdir() / ("h-%04d.json" % version), rec)
        full = [r for r in self.handoffs() if r["kind"] == "full"]
        for r in full[:-self.keep_full]:
            small = {"version": r["version"], "kind": "summary", "created": r["created"],
                     "session": r.get("session"), "summary": r["summary"], "next": r.get("next", {})}
            atomic_write(self._hdir() / ("h-%04d.json" % r["version"]), small)
        for old in self.handoffs()[:-MAX_HANDOFFS]:
            (self._hdir() / ('h-%04d.json' % old['version'])).unlink(missing_ok=True)
        atomic_write(self.dir / "handoff.json", self.get())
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
