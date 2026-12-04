"""The one durable ledger of the core API command stream (records/commands.jsonl) (r4, command intake).

Its state is saved by the runner inside state.json, in the same atomic write as the held messages the commands
produced, and is the only source of truth for what has been read and performed:

  generation  bumped each time a new stream is seen (another file, a truncation or a rewrite of consumed bytes)
  offset      bytes of this generation consumed; a line before it is never read again
  skipping    inside a line longer than READ_MAX: everything up to its newline is discarded, never parsed
  stream      identity of the stream: device and inode, plus hashes of the first HEAD_MAX consumed bytes and of
              the TAIL_MAX bytes right before the offset
  ids         command ids performed, per generation (this one and the one before; a rotated file keeps old rows)
  pending     acknowledgements decided but not yet written; never dropped, and new commands wait while
              PENDING_MAX of them are outstanding
  failures    command id -> {reason, attempts}: a command whose handler failed. It is not acknowledged and the
              offset stays before it, so it is tried again (the runner refuses it, with the reason, after a few tries)

r5: the stream fingerprint is computed from the same bytes the handlers were given (one read), never from a second
read after them, so a rewrite while commands run is seen on the next pass. A generation holds at most IDS_MAX ids;
at that point intake waits (`full`) until the stream is rotated, it never forgets an id. A 5ecceb0 state file
(command_offset, command_stream, command_ids, pending_acks) is migrated, never silently dropped.
"""
import hashlib
import os
from pathlib import Path

READ_MAX = 1 << 20      # bytes read per pass
LINE_MAX = 1 << 16      # a longer line is skipped whole
HEAD_MAX = 4096
TAIL_MAX = 256
PENDING_MAX = 1000      # outstanding acknowledgements before intake waits for them to be written
IDS_MAX = 100_000       # command ids per stream generation; intake waits (full) beyond it, until a rotation
ID_MAX = 128


def valid_id(x):
    return isinstance(x, str) and 0 < len(x) <= ID_MAX


def _h(b):
    return hashlib.sha256(b).hexdigest()


class CommandLedger:
    def __init__(self, path, anchor=None):
        self.path = Path(path)
        self.anchor = anchor    # A4-R fix round 1: the stream is opened through its folder reached from here, no link
        self.generation = 0
        self.offset = 0
        self.skipping = False
        self.stream = None
        self.ids = {}           # generation -> set of command ids
        self.pending = []
        self.failures = {}      # command id -> {"reason", "attempts"}
        self.legacy = None      # a 5ecceb0 ledger waiting to be matched to the file: {"offset", "first_line"}
        self.full = False       # IDS_MAX reached in this generation: intake waits for a rotation
        self.dirty = False      # changed since the last successful save

    # ---- persistence (inside the runner's state.json) ------------------------------------------------
    def to_dict(self):
        return {"generation": self.generation, "offset": self.offset, "skipping": self.skipping,
                "stream": self.stream, "ids": {str(g): sorted(s) for g, s in self.ids.items()},
                "pending": self.pending, "failures": self.failures, "legacy": self.legacy}

    def load(self, d, legacy=None):
        """Load the ledger from state.json; without one, migrate a 5ecceb0 state (`legacy` = the whole old state)."""
        if not isinstance(d, dict):
            self._migrate(legacy if isinstance(legacy, dict) else {})
            return
        g, off = d.get("generation"), d.get("offset")
        if isinstance(g, int) and not isinstance(g, bool) and g >= 0:
            self.generation = g
        if isinstance(off, int) and not isinstance(off, bool) and off >= 0:
            self.offset = off
        self.skipping = d.get("skipping") is True
        st = d.get("stream")
        keys = {"dev", "ino", "head_len", "head", "tail_len", "tail"}
        self.stream = st if isinstance(st, dict) and keys <= set(st) else None
        ids = d.get("ids")
        if isinstance(ids, dict):
            self.ids = {int(k): {i for i in v if valid_id(i)} for k, v in ids.items()
                        if str(k).isdigit() and isinstance(v, list)}
        pa = d.get("pending")
        self.pending = [a for a in pa if isinstance(a, dict) and valid_id(a.get("command_id"))] \
            if isinstance(pa, list) else []
        fl = d.get("failures")
        self.failures = {k: v for k, v in fl.items() if valid_id(k) and isinstance(v, dict)} \
            if isinstance(fl, dict) else {}
        lg = d.get("legacy")
        self.legacy = lg if isinstance(lg, dict) and isinstance(lg.get("offset"), int) else None

    def _migrate(self, old):
        """5ecceb0 kept command_offset, command_stream (sha1 of the first line), command_ids (newest 2000) and
        pending_acks. Its ids and owed acknowledgements are kept; its offset is trusted once the file's first line
        still has the recorded hash (else the file is read from its start, the ids still guarding replays)."""
        co, cs = old.get("command_offset"), old.get("command_stream")
        ids, pa = old.get("command_ids"), old.get("pending_acks")
        if not any(k in old for k in ("command_offset", "command_stream", "command_ids", "pending_acks")):
            return
        self.ids = {0: {i for i in ids if valid_id(i)}} if isinstance(ids, list) else {}
        self.pending = [a for a in pa if isinstance(a, dict) and valid_id(a.get("command_id"))] \
            if isinstance(pa, list) else []
        if isinstance(co, int) and not isinstance(co, bool) and co > 0 and isinstance(cs, str):
            self.legacy = {"offset": co, "first_line": cs}
        self.dirty = True

    def _adopt_legacy(self, fh, st):
        lg, self.legacy = self.legacy, None
        fh.seek(0)
        head = fh.read(256)
        ident = hashlib.sha1(head.split(b"\n")[0]).hexdigest() if (b"\n" in head or len(head) >= 256) else None
        if ident != lg["first_line"] or st.st_size < lg["offset"]:
            return False
        self.generation += 1
        self.ids = {self.generation: self.ids.get(0, set())}
        self.offset, self.skipping = lg["offset"], False
        self.stream = {"dev": st.st_dev, "ino": st.st_ino}
        start = max(0, lg["offset"] - TAIL_MAX) if lg["offset"] > HEAD_MAX else 0
        fh.seek(start)
        self._seal(fh.read(lg["offset"] - start), start, fh)
        self.dirty = True
        return True

    def failed(self, cid, reason):
        """A handler failure for this command: counted; returns the number of attempts so far."""
        f = self.failures.setdefault(cid, {"reason": None, "attempts": 0})
        f["reason"], f["attempts"] = str(reason)[:300], f["attempts"] + 1
        self.dirty = True
        return f["attempts"]

    # ---- replay protection -----------------------------------------------------------------------------
    def seen(self, cid):
        return any(cid in s for s in self.ids.values())

    def performed(self, cid, ack):
        """Record a performed command and its acknowledgement-to-be (in memory; saved with the offset)."""
        self.ids.setdefault(self.generation, set()).add(cid)
        self.pending.append(ack)
        self.failures.pop(cid, None)
        self.dirty = True

    # ---- stream identity -------------------------------------------------------------------------------
    def _same_stream(self, fh, st, buf, start):
        """Identity check against one snapshot `buf` (file bytes from `start`)."""
        s = self.stream
        if not s or "head" not in s or (s["dev"], s["ino"]) != (st.st_dev, st.st_ino) or st.st_size < self.offset:
            return False
        if s["head_len"] > self.offset or s["tail_len"] > self.offset:
            return False
        if start == 0:
            head = buf[:s["head_len"]]
        else:
            fh.seek(0)
            head = fh.read(s["head_len"])
        if _h(head) != s["head"]:
            return False
        rel = self.offset - start
        return _h(buf[rel - s["tail_len"]:rel]) == s["tail"]

    def _new_stream(self, st):
        self.generation += 1
        self.ids = {g: v for g, v in self.ids.items() if g == self.generation - 1}
        self.ids.setdefault(self.generation, set())
        self.offset, self.skipping, self.full = 0, False, False
        self.stream = {"dev": st.st_dev, "ino": st.st_ino, "head_len": 0, "head": _h(b""), "tail_len": 0,
                       "tail": _h(b"")}
        self.dirty = True

    def _seal(self, buf, start, fh=None):
        """Fingerprint the consumed bytes from the snapshot the handlers saw (never a later read)."""
        hl, tl = min(HEAD_MAX, self.offset), min(TAIL_MAX, self.offset)
        if start == 0:
            head = buf[:hl]
        elif self.stream.get("head_len") == hl and "head" in self.stream:
            head = None                 # unchanged: the head was complete before this pass
        else:
            fh.seek(0)
            head = fh.read(hl)
        rel = self.offset - start
        tail = buf[rel - tl:rel]
        if head is not None:
            self.stream.update(head_len=hl, head=_h(head))
        self.stream.update(tail_len=tl, tail=_h(tail))

    # ---- reading -----------------------------------------------------------------------------------------
    def read(self, handle):
        """Pass each new complete line (bytes, at most LINE_MAX) to handle(line); the offset moves past exactly the
        lines handled or skipped. A handler that raises stops the pass before its line (the line is read again).
        Stops while PENDING_MAX acknowledgements are outstanding or IDS_MAX ids are held in this generation."""
        from .runner_records import dir_fd, open_regular
        try:                    # A4R-5: no link, no FIFO (never blocks), a regular file only; reads stay bounded
            if self.anchor is None:
                fh = os.fdopen(open_regular(self.path), "rb")
            else:               # A4-R fix round 1: no linked folder below the anchor either
                dfd = dir_fd(self.path.parent, self.anchor, create=False)
                try:
                    fh = os.fdopen(open_regular(self.path.name, dir_fd=dfd), "rb")
                finally:
                    os.close(dfd)
        except OSError:
            return
        with fh:
            st = os.fstat(fh.fileno())
            if self.legacy and self.stream is None:
                self._adopt_legacy(fh, st)
            start = 0 if self.offset <= HEAD_MAX else self.offset - TAIL_MAX
            fh.seek(start)
            buf = fh.read(self.offset - start + READ_MAX)      # one snapshot: handlers and the seal use these bytes
            if not self._same_stream(fh, st, buf, start):
                self._new_stream(st)
                start = 0
                fh.seek(0)
                buf = fh.read(READ_MAX)
            data = buf[self.offset - start:]
            pos = 0
            if self.skipping:
                nl = data.find(b"\n")
                pos = len(data) if nl < 0 else nl + 1
                self.skipping = nl < 0
            self.full = len(self.ids.get(self.generation, ())) >= IDS_MAX
            while pos < len(data) and len(self.pending) < PENDING_MAX and not self.full:
                nl = data.find(b"\n", pos)
                if nl < 0:
                    if pos == 0 and len(data) >= READ_MAX:      # one line longer than a whole read: skip to its end
                        self.skipping = True
                        pos = len(data)
                    break                                       # else a partial line: read again from its start
                line, at = data[pos:nl], pos
                pos = nl + 1
                if len(line) <= LINE_MAX:
                    try:
                        handle(line)
                    except Exception:   # noqa: BLE001 - the handler recorded why; this line is read again
                        pos = at
                        self.dirty = True
                        break
                self.full = len(self.ids.get(self.generation, ())) >= IDS_MAX
            if pos:
                self.offset += pos
                self.dirty = True
                self._seal(buf, start, fh)

    def compact(self):
        """Bound replay-id memory without rewriting the append-only API-23 audit file.

        The durable offset and fingerprint protect consumed bytes. Keep the previous
        logical window of ids as well; the file inode and all audit rows stay intact.
        """
        if self.pending or not self.stream or not self.full:
            return False
        previous = self.ids.get(self.generation, set())
        self.generation += 1
        self.ids = {self.generation - 1: previous, self.generation: set()}
        self.full = False
        self.dirty = True
        return True


def retire_prefix(dfd, name, offset, expect=None):
    """Retire the first `offset` bytes of the stream `name` in the folder `dfd` (the caller holds that folder's lock
    and reached it from its anchor without following a link). A4-R fix round 1: every step goes through `dfd` (source
    opened O_NOFOLLOW, temp created O_EXCL|O_NOFOLLOW, rename and cleanup by name in it); a folder swapped meanwhile
    is never followed. `expect` ({dev, ino}) is checked on the opened source, not on a path: another file is left
    alone (None). Returns the new stream identity {dev, ino}."""
    import shutil
    from .runner_records import _NOFOLLOW, _CLOEXEC, open_regular
    source_fd = open_regular(name, dir_fd=dfd)
    with os.fdopen(source_fd, "rb") as source:
        info = os.fstat(source.fileno())
        if expect is not None and {"dev": info.st_dev, "ino": info.st_ino} != expect:
            return None
        for _ in range(100):
            tmp = "%s.%d.%s.tmp" % (name, os.getpid(), os.urandom(8).hex())
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC, 0o600, dir_fd=dfd)
                break
            except FileExistsError:
                continue
        else:
            raise FileExistsError("no free temp name next to %s" % name)
        try:
            with os.fdopen(fd, "wb") as target:
                source.seek(offset)
                shutil.copyfileobj(source, target, 65536)
                target.flush()
                os.fsync(target.fileno())
                new = os.fstat(target.fileno())
            os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=dfd)
            except OSError:
                pass
            raise
    try:
        os.fsync(dfd)           # the rename itself survives a power loss
    except OSError:
        pass
    return {"dev": new.st_dev, "ino": new.st_ino}
