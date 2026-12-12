"""The one owner of every child process the runner starts: Claude sessions, Codex turns, git calls and the
children check (r4, process lifetime).

Each child is the leader of a new session, so its process group id is its pid. ProcGroup keeps three promises:
  * It signals the group only while the leader is unreaped. Leader exit is seen with waitid(WNOWAIT), which leaves
    the zombie in place, so the numeric id cannot pass to another process group while it is still signalled. The
    leader is reaped only once the group is empty, and after that the group is never signalled again (released).
  * Ending a group escalates until the group is empty, not merely until the leader exits; SIGKILL is repeated
    for KILL_BOUND_S. A group still not empty then is NOT ended: end() returns False, the group stays owned (leader
    unreaped, so its id stays reserved) and is listed by unfinished() until retry_unfinished() empties it (r5).
  * Output readers stop when the group has been ended (abandoned) or when the leader has exited and no output has
    come for `linger` seconds, so a descendant that keeps stdout open cannot wedge a reader.

A4T-2/A4T-3 (custody). Every process is known by pid plus kernel start time (process_tree.process_record) and by
descent: the leader's parent (this runner) and session id are recorded at launch, and the leader's descendants are
adopted from the process list (a tracker polls every TRACK_INTERVAL_S, and every check lists again), each only when
its own kernel record names a tracked parent that is still that process. A descendant that calls setsid is still
found that way, or by its session id while the leader is unreaped. Signals other than the leader's group signal follow
a fresh record read whose start time must match: a saved numeric pid alone is never signalled.
Custody is 'live', 'empty' or 'unknown' with a plain reason (Custody). An externally reaped leader, a denied or
failed enumeration, an unreadable process list, an uninspectable descendant or a mismatched identity is unknown,
never empty; end() is True only for proven emptiness. With a journal (set_journal, the runner's custody.json) every
owned group is recorded at launch and on every change; restore() rebuilds the recorded groups of an earlier runner
(RecordedGroup) so that a restarted runner can stop them by verified identity and starts nothing while any may live.
The residual (what polling cannot see) is written in docs/requirements/a4t-custody/REQUIREMENTS.md.
"""
import ctypes
import ctypes.util
import os
import select
import signal
import subprocess
import sys
from functools import wraps
import threading
import time

from . import process_tree

KILL_BOUND_S = 5.0          # SIGKILL repeats for at most this long after the configured steps
LINE_MAX = 8 << 20          # A4R-5: a stdout line longer than this is dropped whole, never buffered further
WRITE_TIMEOUT_S = 10.0      # A4R-4: default deadline for one stdin write to a child
_PROC_PGRP_ONLY = 2
_libproc = None
TRACK_INTERVAL_S = 0.5      # A4T-2: how often the tracker adopts the descendants of live groups
CUSTODY_VERSION = 1
CUSTODY_GROUPS_MAX = 256
CUSTODY_DESCENDANTS_MAX = 1024
LIVE, EMPTY, UNKNOWN = "live", "empty", "unknown"
_unfinished = {}            # pid -> ProcGroup whose end() could not empty it: still owned, retried
_unfinished_lock = threading.Lock()
_owned = {}                 # id(group) -> every group whose custody is not yet proven empty (journalled)
_journal = None             # A4T-2: callable(snapshot dict) that records custody durably, or None
_journal_lock = threading.RLock()
_pending_changes = {}       # group (None for pre-fork) -> [started operations, completed operations]
_journal_error = None       # A4-T fix round 1: why the last custody write failed (None after a good one); blocks
_tracker = None


class ForkNotStarted(OSError):
    """Popen failed and cleaned up its child; no helper escaped this fork attempt."""


class Custody:
    """A4T-3: 'live', 'empty' or 'unknown', a plain reason, and the pids seen (live or not proven gone)."""
    __slots__ = ("state", "reason", "pids")

    def __init__(self, state, reason="", pids=()):
        self.state, self.reason, self.pids = state, reason, sorted(set(pids))

    def __repr__(self):
        return "Custody(%r, %r, %r)" % (self.state, self.reason, self.pids)


def unfinished():
    """Pids of owned process groups that an end() could not empty (they are kept and retried, never forgotten)."""
    with _unfinished_lock:
        return sorted(_unfinished)


def outstanding():
    """A4T-2/A4T-3: (pid, Custody) of every unfinished group, restored earlier-runner groups included, whose custody
    is not proven empty. Nothing may replace a session while this is not empty. A4T-5: while more groups are owned
    than the custody record keeps, custody is unknown too (pid 0: no one group is at fault)."""
    with _unfinished_lock:
        groups = list(_unfinished.values())
    out = []
    for g in groups:
        c = g.custody()
        if c.state != EMPTY:
            out.append((g.pid, c))
    if _journal_error is not None:      # A4-T fix round 2: a failed custody write is retried before it is reported
        _publish()
    data = snapshot()
    for entry in data["groups"]:        # A4T-6: a group whose record leaves started processes out
        if "descendants_truncated" in entry:
            out.append((entry["leader"]["pid"], Custody(UNKNOWN, _cut_group_reason(entry))))
        if "uncertain_truncated" in entry:      # A4-T fix round 2: so does one that leaves uncertainty out
            out.append((entry["leader"]["pid"], Custody(UNKNOWN, _cut_uncertain_reason(entry))))
    cut = data.get("truncated")
    if cut is not None:
        out.append((0, Custody(UNKNOWN, "more process groups are owned (%d) than the custody record (custody.json) "
                               "records at most %d, so the ones it leaves out could not be checked after a crash"
                               % (cut["groups"], cut["limit"]))))
    failed = _journal_error
    if failed is not None:              # A4-T fix round 1: a custody write that failed is never silent
        out.append((0, Custody(UNKNOWN, "the record of this runner's processes (custody.json) could not be written "
                               "(%s), so a crash now could lose track of them" % failed)))
    return out


def retry_unfinished():
    """Try again to end every unfinished group (SIGKILL until empty). Returns the pids that are now gone."""
    with _unfinished_lock:
        groups = list(_unfinished.values())
    done = []
    for g in groups:
        if g.end(((signal.SIGKILL, 0.5),)):
            done.append(g.pid)
    return done


_BOOT = []


def boot_id():
    """This boot's identity (macOS kern.bootsessionuuid, Linux boot_id); None when it cannot be read. Read once.
    A4-T fix round 1: macOS no longer uses kern.boottime, which moves when the clock is set."""
    if not _BOOT:
        value = _read_boot_id()
        if value is None:
            return None
        _BOOT.append(value)
    return _BOOT[0]


def _read_boot_id():
    try:
        if sys.platform == "darwin":
            lib = ctypes.CDLL(process_tree.DARWIN_LIBSYSTEM, use_errno=True)
            fn = lib.sysctlbyname
            fn.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p,
                           ctypes.c_size_t]
            buf = ctypes.create_string_buffer(64)
            size = ctypes.c_size_t(64)
            if fn(b"kern.bootsessionuuid", buf, ctypes.byref(size), None, 0) != 0 or not 0 < size.value <= 64:
                return None
            value = buf.raw[:size.value].split(b"\0", 1)[0].decode("ascii").strip()
            return "darwin-boot:" + value if value else None
        if sys.platform.startswith("linux"):
            with open("/proc/sys/kernel/random/boot_id", "rb") as fh:
                return "linux:" + fh.read(64).decode("ascii").strip()
    except (OSError, AttributeError, ValueError, UnicodeDecodeError):
        return None
    return None


def boot_changed(recorded, now=None):
    """A4-T fix round 1: True only when `recorded` names another boot than this one by an identity that cannot move.
    An older macOS record ("darwin:", from kern.boottime, which the clock moves) is never taken as proof."""
    now = boot_id() if now is None else now
    if not isinstance(recorded, str) or not isinstance(now, str) or recorded.startswith("darwin:"):
        return False
    return recorded != now


def set_journal(writer):
    """A4T-2: record custody through `writer(snapshot)` (the runner's durable custody.json); None stops recording.
    Recording starts at once with every group already owned."""
    global _journal, _journal_error
    with _journal_lock:
        _journal = writer
        _journal_error = None
    if writer is not None:
        _publish()


def clear_journal(writer):
    """Stop recording through `writer` if it is the current journal (another runner's journal is left alone)."""
    global _journal
    with _journal_lock:
        if _journal == writer:
            _journal = None


def snapshot(*, committing=False):
    """The custody record of every owned group not yet proven empty (what set_journal's writer receives). A4T-5: it
    keeps at most CUSTODY_GROUPS_MAX groups; past that it says so (`truncated`: the limit and how many groups are
    owned), outstanding() counts custody as unknown, and restore() and release_check() never trust such a record."""
    with _journal_lock:
        with _unfinished_lock:
            groups = list(_owned.values())
        groups.extend(g for g in _pending_changes if g is not None and g not in groups)
        records = [r for r in (_publication_record(g, committing) for g in groups
                              if getattr(g, "_custody_writer", None) is None) if r is not None]
        data = {"version": CUSTODY_VERSION, "boot": boot_id(), "groups": records[:CUSTODY_GROUPS_MAX]}
        if any(_change_pending(group, committing) for group in _pending_changes
                   if getattr(group, "_custody_writer", None) is None):
            data["pending"] = True
        if len(records) > CUSTODY_GROUPS_MAX:
            data["truncated"] = {"limit": CUSTODY_GROUPS_MAX, "groups": len(records)}
        return data


def _listed_descendants(desc):
    """A4T-6: the started processes one group record lists (at most CUSTODY_DESCENDANTS_MAX) and, past that, the
    mark the record carries (`descendants_truncated`: the limit and how many there are), else None. The one rule
    behind both a live group's record and a restored group's record."""
    if len(desc) > CUSTODY_DESCENDANTS_MAX:
        return desc[:CUSTODY_DESCENDANTS_MAX], {"limit": CUSTODY_DESCENDANTS_MAX, "descendants": len(desc)}
    return desc, None


def _cut_group_reason(entry):
    """A4T-6: the plain reason a group record whose started processes were cut can never be trusted."""
    cut = entry.get("descendants_truncated")
    limit = cut.get("limit") if isinstance(cut, dict) and type(cut.get("limit")) is int else CUSTODY_DESCENDANTS_MAX
    return ("its record lists at most %d of the processes it started, so the ones it leaves out may still be running "
            "and cannot be checked" % limit)


def _cut_uncertain_reason(entry):
    """A4-T fix round 2: the plain reason a group record whose uninspected processes were cut can never be trusted."""
    cut = entry.get("uncertain_truncated")
    limit = cut.get("limit") if isinstance(cut, dict) and type(cut.get("limit")) is int else CUSTODY_DESCENDANTS_MAX
    return ("its record lists at most %d of the processes the runner could not inspect, so the ones it leaves out "
            "may still be running and cannot be checked" % limit)


def _cut_reason(data):
    """A4T-5: the plain reason a recorded custody.json that says it was cut can never be trusted."""
    cut = data.get("truncated")
    limit = cut.get("limit") if isinstance(cut, dict) and type(cut.get("limit")) is int else CUSTODY_GROUPS_MAX
    return ("the record of earlier sessions' processes (custody.json) was cut at %d process groups, so processes it "
            "leaves out may still be running and cannot be checked" % limit)


def _change_pending(group, committing=False):
    started, completed = _pending_changes.get(group, (0, 0))
    return started > (completed if committing else 0)


def _publication_record(group, committing=False):
    record = group.record()
    with _journal_lock:
        if _change_pending(group, committing):
            return {**(record or {'pid': group.pid}), 'publication_pending': True}
    return record


def _commit_changes(group):
    state = _pending_changes.get(group)
    if state is not None:
        state[0] -= state[1]
        state[1] = 0
        if not state[0]:
            del _pending_changes[group]


def _prepare_change(group=None):
    """Register uncertainty under the publication lock before a fork or scan.

    A failed prepare forbids a new fork. An existing group must still scan and retain
    verified descendants, so the retry can publish everything learned during failure.
    """
    global _journal_error
    with _journal_lock:
        target = getattr(group, '_custody_writer', None)
        if target is None and _journal is None:
            return True
        _pending_changes.setdefault(group, [0, 0])[0] += 1
        try:
            if target is not None:
                target(_publication_record(group))
            else:
                _journal(snapshot())
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            _journal_error = str(error)
            return False
        except BaseException:
            # Nothing was forked or scanned: roll this operation back so it cannot stay pending forever. A pending
            # flag that may already be durable is cleared by the next committing publication.
            state = _pending_changes.get(group)
            if state is not None:
                state[0] -= 1
                if not state[0] and not state[1]:
                    del _pending_changes[group]
            raise
        return True


def _complete_change(group, *, strict=False):
    with _journal_lock:
        if group in _pending_changes:
            _pending_changes[group][1] += 1
        _publish(strict=strict)


_SCAN_UNREAD = "custody scan was interrupted; retry a complete scan before release"


def _custody_scan(scan):
    @wraps(scan)
    def adopt(group, table):
        with _journal_lock:
            if getattr(group, '_disowned', False) or group.released:
                return False
            _prepare_change(group)
            try:
                changed = scan(group, table)
                with group._track_lock:
                    if group.uncertain.get(group.pid) == _SCAN_UNREAD:
                        del group.uncertain[group.pid]
                return changed
            except BaseException:
                # Retain partial verified adoption, but never let an incomplete scan
                # count as proof. A later complete scan can reconcile this hold.
                with group._track_lock:
                    # Never replace an earlier, different reason; it is cleared only by whoever proved it.
                    group.uncertain.setdefault(group.pid, _SCAN_UNREAD)
                raise
            finally:
                _complete_change(group)
    return adopt


def _publish(strict=False):
    """Write the snapshot through the journal. strict=True re-raises a failed write (launch must not go on)."""
    global _journal_error
    with _journal_lock:
        writer = _journal
        helper_error = None
        with _unfinished_lock:
            groups = list(_owned.values())
        groups.extend(g for g in _pending_changes if g is not None and g not in groups)
        for group in groups:
            target = getattr(group, '_custody_writer', None)
            if target is not None:
                try:
                    target(_publication_record(group, committing=True))
                    _commit_changes(group)
                except (OSError, ValueError, TypeError, RuntimeError) as error:
                    helper_error = _journal_error = str(error)
                    if strict:
                        raise OSError('helper custody could not be recorded') from error
        if writer is None:
            _journal_error = helper_error
            return
        try:
            writer(snapshot(committing=True))
        except (OSError, ValueError, TypeError) as error:
            _journal_error = str(error)[:200] or type(error).__name__     # outstanding() reports it: fail closed
            if strict:
                raise
        else:
            for group in list(_pending_changes):
                if getattr(group, "_custody_writer", None) is None:
                    _commit_changes(group)
            _journal_error = helper_error


def _own(group):
    with _unfinished_lock:
        _owned[id(group)] = group
    _start_tracker()


def _disown(group):
    with _journal_lock:
        group._disowned = True
        _pending_changes.pop(group, None)
        with _unfinished_lock:
            _owned.pop(id(group), None)
            if _unfinished.get(group.pid) is group:
                del _unfinished[group.pid]
        _publish()


def _start_tracker():
    global _tracker
    with _unfinished_lock:
        if _tracker is not None:
            return
        _tracker = threading.Thread(target=_track, name="cocolo-custody-tracker", daemon=True)
        _tracker.start()


def _track():
    """Adopt the descendants of every live owned group every TRACK_INTERVAL_S (A4T-2), until none is owned."""
    global _tracker
    while True:
        time.sleep(TRACK_INTERVAL_S)
        with _unfinished_lock:
            groups = [g for g in _owned.values() if not g.released]     # restored groups adopt by descent too
            if not _owned:
                _tracker = None     # under the lock: the next _own starts a new tracker
                return
        if not groups:
            continue
        table = process_tree.process_table()
        if table is None:
            continue
        for g in groups:
            try:
                g._adopt(table)
            except Exception:       # noqa: BLE001 - the tracker never dies; the group's own checks still run
                pass


def _record(pid):
    """(parent, group, start time, exited) of `pid` from one kernel read; None when unreadable or gone."""
    return process_tree.process_record(pid)


def _gone(pid):
    """Positive evidence that no process has this pid now."""
    return process_tree.process_gone(pid)


def _same(pid, birth):
    """The kernel record of `pid` while it is still the process born at `birth` and has not exited; else None."""
    rec = _record(pid)
    return rec if rec is not None and rec[2] == birth and not rec[3] else None


def _signal_verified(pid, birth, sig, group=False):
    """Signal `pid` only right after a fresh record read shows it is still the process born at `birth` (never a
    saved numeric pid alone). With group=True and the process leading its own group, the group is signalled too."""
    if pid <= 1 or pid == os.getpid():
        return False
    rec = _same(pid, birth)
    if rec is None:
        return False
    try:
        if group and rec[1] == pid and pid != os.getpgrp():
            os.killpg(pid, sig)
        if _same(pid, birth) is None:
            return False
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _session_members(sid, table, exclude=()):
    """This user's live processes in session `sid` from `table` ({pid: listed parent}): {pid: start time}, or None
    when a member cannot be inspected (incomplete)."""
    found = {}
    for pid in table:
        if pid in exclude or pid <= 1 or pid == os.getpid():
            continue
        try:
            if os.getsid(pid) != sid:
                continue
        except ProcessLookupError:
            continue
        except OSError:
            return None
        rec = _record(pid)
        if rec is None:
            if _gone(pid):
                continue
            return None
        if not rec[3]:
            found[pid] = rec[2]
    return found


class MemberScan(dict):
    """Verified members survive partial inspection; completeness remains explicit."""
    complete = True


def _members_of(ids, table, exclude=(), groups=True):
    """A4-T fix round 1: this user's live processes from `table` whose session (or, with groups=True, process group)
    is one of `ids`: {pid: start time}; None when one cannot be inspected (incomplete)."""
    ids = set(ids)
    found = MemberScan()
    if not ids:
        return found
    for pid in table:
        if pid in exclude or pid <= 1 or pid == os.getpid():
            continue
        try:
            inside = os.getsid(pid) in ids or (groups and os.getpgid(pid) in ids)
        except ProcessLookupError:
            continue
        except OSError:
            found.complete = False
            continue
        if not inside:
            continue
        rec = _record(pid)
        if rec is None:
            if _gone(pid):
                continue
            found.complete = False
            continue
        if not rec[3]:
            found[pid] = rec[2]
    return found


def _id_absent(pid, table):
    """A4-T fix round 1: None when no process has `pid` and none is left in a process group or session with that id
    (positive proof that whatever was recorded under it ended); else the plain reason it cannot be proven."""
    if type(pid) is not int or pid <= 1:
        return "it has no process id that can be checked"
    if not _gone(pid):
        return "pid %d could not be proven gone" % pid
    if not process_tree.group_empty(pid):
        return "its process group (pid %d) still has processes" % pid
    if table is None:
        return "the process list could not be read"
    left = _members_of({pid}, table, groups=False)
    if left is None or not getattr(left, "complete", True):
        return "a process in its session (pid %d) could not be inspected" % pid
    if left:
        return "its session (pid %d) still has processes (pid %s)" % (pid, ", ".join(map(str, sorted(left)[:10])))
    return None


_SESSION_UNREAD = "a process in its session could not be inspected"
_LED_UNREAD = "a process in a group or session that a process it started leads could not be inspected"


def _uncertain_list(uncertain):
    """A4-T fix round 2: (listed entries, cut mark or None): uncertainty past CUSTODY_DESCENDANTS_MAX is never cut
    silently; the record says so (`uncertain_truncated`) and that record is unknown for good."""
    rows = [{"pid": p, "reason": r} for p, r in sorted(uncertain.items())]
    if len(rows) > CUSTODY_DESCENDANTS_MAX:
        return rows[:CUSTODY_DESCENDANTS_MAX], {"limit": CUSTODY_DESCENDANTS_MAX, "uncertain": len(rows)}
    return rows, None


def _scan_settled(uncertain, scanned, reason):
    """Remove the `reason` entries a complete scan over `scanned` settled (the scan-specific uncertainty clears only
    by that scan succeeding or by proof, never because its key pid is known)."""
    for pid in [p for p, r in uncertain.items() if r == reason and p in scanned]:
        del uncertain[pid]


def _darwin_group(pgid):
    global _libproc
    if _libproc is None:
        _libproc = ctypes.CDLL(ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib", use_errno=True)
        _libproc.proc_listpids.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int]
    n = 256
    while True:
        buf = (ctypes.c_int * n)()
        got = _libproc.proc_listpids(_PROC_PGRP_ONLY, pgid, buf, ctypes.sizeof(buf))
        if got < 0:
            return None
        cnt = got // ctypes.sizeof(ctypes.c_int)
        if cnt < n:
            return [buf[i] for i in range(cnt) if buf[i] > 0]
        n *= 4


def _linux_group(pgid):
    """A4T-3: a process that vanished since the listing is skipped; any other unreadable entry makes the whole scan
    incomplete (None), never a shorter list."""
    out = []
    try:
        names = os.listdir("/proc")
    except OSError:
        return None
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % name, "rb") as fh:
                rest = fh.read().rsplit(b")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        except (OSError, IndexError):
            return None
        if len(rest) > 2 and rest[0] != b"Z" and int(rest[2]) == pgid:
            out.append(int(name))
    return out


def group_pids(pgid):
    """Pids whose process group is `pgid` (None when the platform cannot list them)."""
    try:
        if sys.platform == "darwin":
            return _darwin_group(pgid)
        if sys.platform.startswith("linux"):
            return _linux_group(pgid)
    except (OSError, AttributeError, ValueError):
        return None
    return None


class _Lines:
    """Line iterator over a group's stdout (decoded text, newline kept). Ends at EOF, when the group is abandoned,
    or when the leader has exited and nothing has arrived for `linger` seconds. Closes the pipe when it ends.
    A4R-5: a line longer than LINE_MAX is dropped whole (the buffer never grows past LINE_MAX plus one read)."""

    def __init__(self, group, linger, line_limit=None, overflow_line=None):
        self.g, self.linger, self.max_line_bytes = group, linger, line_limit
        self.overflow_line = overflow_line

    def __iter__(self):
        g = self.g
        max_line_bytes = LINE_MAX if self.max_line_bytes is None else self.max_line_bytes
        f = g._p.stdout
        g._reader = True
        buf = bytearray()
        skipping = False
        try:
            fd = f.fileno()
            po = select.poll()
            po.register(fd, select.POLLIN | select.POLLHUP | select.POLLERR)
            quiet_since = None
            while not g._abandon.is_set():
                if not po.poll(200):
                    if g.exited():
                        quiet_since = quiet_since or time.monotonic()
                        if time.monotonic() - quiet_since >= self.linger:
                            break       # the leader is gone and a straggler holds the pipe: stop reading
                    continue
                quiet_since = None
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                if skipping:                    # inside an over-long line: discard up to its newline
                    nl = chunk.find(b"\n")
                    if nl < 0:
                        continue
                    chunk, skipping = chunk[nl + 1:], False
                buf += chunk
                start = 0
                while True:
                    nl = buf.find(b"\n", start)
                    if nl < 0:
                        break
                    if nl + 1 - start <= max_line_bytes:
                        yield bytes(buf[start:nl + 1]).decode("utf-8", "replace")
                    elif self.overflow_line is not None:
                        yield self.overflow_line
                    start = nl + 1
                del buf[:start]
                if len(buf) > max_line_bytes:
                    buf.clear()
                    skipping = True
                    if self.overflow_line is not None:
                        yield self.overflow_line
            if buf and not skipping and not g._abandon.is_set():
                yield bytes(buf).decode("utf-8", "replace")
        finally:
            g._reader = False
            try:
                f.close()
            except OSError:
                pass


class ProcGroup:
    """One child process and its process group, owned from start to reap."""

    def __init__(self, argv, cwd=None, env=None, stdin=True, stderr=False, linger=10.0, line_limit=None,
                 custody_writer=None, overflow_line=None):
        self._custody_writer = custody_writer
        if custody_writer is None and not _prepare_change():
            # No fork was attempted. Complete this operation once; a failed
            # publication retains it for retry without leaving an in-flight fork.
            _complete_change(None)
            raise OSError('custody intent could not be recorded; no helper started')
        try:
            self._p = subprocess.Popen(argv, cwd=cwd, env=env, bufsize=0, start_new_session=True,
                                       stdin=subprocess.PIPE if stdin else subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE if stderr else subprocess.DEVNULL)
        except (OSError, ValueError, TypeError) as error:
            # Popen cleans up a child on launch failure. A crash (BaseException)
            # still leaves the pre-fork hold, as does any other unfinished fork.
            if custody_writer is None:
                _complete_change(None)
                raise
            raise ForkNotStarted(str(error)) from error
        self.pid = self._p.pid          # also the process group id (a new session); the only id ever signalled
        self.returncode = None
        self.released = False           # leader reaped by us once empty was proven: the id is never signalled again
        self.lost = None                # A4T-3: plain reason once custody can never be proven (leader reaped elsewhere)
        self._state = threading.Lock()
        self._end_lock = threading.Lock()
        self._track_lock = threading.Lock()
        self._abandon = threading.Event()
        self._reader = False
        self._wlock = threading.Lock()
        self.feed_error = None          # A4-R fix round 1: why a feed() write failed (the prompt is not whole)
        self.stdout = _Lines(self, linger, line_limit, overflow_line)
        # A4T-2: identity at launch. The leader is this process's unreaped child (a zombie too), so the pid cannot pass
        # to another process yet and its record, checked by its parent, is its own: start time, group, session.
        rec = _record(self.pid)
        me = _record(os.getpid())
        self.birth = rec[2] if rec is not None and rec[0] == os.getpid() else None
        try:
            self.sid = os.getsid(self.pid)
        except OSError:
            self.sid = None
        self.parent = {"pid": os.getpid(), "birth": me[2] if me is not None else None}
        self.boot = boot_id()
        self.tracked = {} if self.birth is None else {self.pid: self.birth}   # pid -> start time (leader included)
        self.uncertain = {}             # A4T-3: pid -> plain reason it could not be inspected (journalled, kept
        #                                 until it is adopted or proven gone with its group and session empty)
        _own(self)
        try:
            if custody_writer is None:
                _complete_change(None, strict=True)
            else:
                _publish(strict=True)   # the launch record precedes use of the child
        except (OSError, ValueError, TypeError):
            self.end(((signal.SIGKILL, 1),))
            raise OSError("the new session's processes could not be recorded, so it was stopped")

    def record(self):
        """The custody record (journal entry) of this group."""
        with self._track_lock:
            desc = [{"pid": p, "birth": b} for p, b in self.tracked.items() if p != self.pid]
        listed, cut = _listed_descendants(desc)
        out = {"leader": {"pid": self.pid, "birth": self.birth}, "pgid": self.pid, "sid": self.sid,
               "parent": self.parent, "boot": self.boot, "descendants": listed, "lost": self.lost}
        if cut is not None:                         # A4T-6: the record says it leaves processes out
            out["descendants_truncated"] = cut
        with self._track_lock:
            uncertain = dict(self.uncertain)
        if uncertain:                               # A4-T fix round 1: uncertainty survives a crash
            out["uncertain"], ucut = _uncertain_list(uncertain)
            if ucut is not None:                    # A4-T fix round 2: never cut silently
                out["uncertain_truncated"] = ucut
        return out

    @property
    def _incomplete(self):
        """The first plain reason something could not be inspected, or None."""
        with self._track_lock:
            return next(iter(self.uncertain.values()), None)

    # ---- leader and members, without reaping --------------------------------------------------------
    def exited(self):
        """True once the leader has exited. Its zombie is left in place, so the id stays reserved."""
        with self._state:
            if self.released or self.lost:
                return True
            try:
                r = os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError:       # reaped behind our back: the id may be reused, so stop signalling
                self.lost = ("its first process (pid %d) was collected by something else, so its process group "
                             "can no longer be checked safely" % self.pid)
                return True
            return r is not None and r.si_pid != 0

    def poll(self):
        """None while the leader runs (as Popen.poll), else a non-None value. Never reaps."""
        if not self.exited():
            return None
        return self.returncode if self.returncode is not None else -1

    def members(self):
        """Pids still in the group other than the leader; None when they cannot be listed (A4T-3: a denied or
        failed enumeration is never an empty list)."""
        pids = group_pids(self.pid)
        if pids is None:
            try:
                os.killpg(self.pid, 0)
                return [-1]
            except ProcessLookupError:
                return []
            except OSError:
                return None
        return [p for p in pids if p != self.pid]

    @_custody_scan
    def _adopt(self, table):
        """A4T-2: adopt the descendants listed under tracked processes (each verified by its own kernel record and
        its parent's), and session members while the leader is unreaped. A4-T fix round 1: also the members of the
        groups and sessions a tracked descendant led, while that pid is still that process or free (the kernel does
        not reuse a pid that is a live group or session id); session adoption only after a fresh check that the leader
        was not collected elsewhere. True when something new was adopted."""
        self.exited()                   # sets `lost` now if the leader was collected behind our back
        with self._track_lock:
            if self.birth is None:
                return False
            before, tracked_before = dict(self.uncertain), dict(self.tracked)
            new = False
            live = {}
            for p, b in self.tracked.items():
                rec = _record(p)
                if rec is not None and rec[2] == b:
                    live[p] = b
            live[self.pid] = self.birth
            grew = True
            while grew:
                grew = False
                for pid, listed in table.items():
                    if pid in live or listed not in live or pid <= 1 or pid == os.getpid():
                        continue
                    rec = _record(pid)
                    if rec is None:
                        if not _gone(pid):
                            self.uncertain[pid] = "a process it started (pid %d) could not be inspected" % pid
                        continue
                    parent = _record(rec[0]) if rec[0] in live else None
                    if parent is None or parent[2] != live[rec[0]]:
                        continue
                    live[pid] = rec[2]
                    new = new or self.tracked.get(pid) != rec[2]
                    grew = True
            if not self.released and not self.lost and self.sid == self.pid:
                members = _session_members(self.sid, table, exclude=live)
                if members is None:
                    self.uncertain[self.pid] = _SESSION_UNREAD
                else:
                    _scan_settled(self.uncertain, {self.pid}, _SESSION_UNREAD)
                    for pid, birth in members.items():
                        live[pid] = birth
                        new = True
            led = []                    # tracked descendants whose pid is still theirs or free: their group/session
            for pid, birth in self.tracked.items():
                if pid == self.pid:
                    continue
                rec = _record(pid)
                if (rec is not None and rec[2] == birth) or (rec is None and _gone(pid)):
                    led.append(pid)
            members = _members_of(led, table, exclude=live)
            if members is None or not getattr(members, "complete", True):
                for pid in led:         # A4-T fix round 2: every scanned id stays uncertain until a scan succeeds
                    self.uncertain[pid] = _LED_UNREAD
            else:
                _scan_settled(self.uncertain, set(led), _LED_UNREAD)
            for pid, birth in (members or {}).items():
                live[pid] = birth
                new = True
            verified = set(live)
            for pid, birth in list(self.tracked.items()):     # keep what is not proven gone
                if pid not in live:
                    rec = _record(pid)
                    if rec is None and not _gone(pid):
                        live[pid] = birth
            self.tracked = live
            for pid, reason in list(self.uncertain.items()):   # resolved by verification or proof, never forgetting
                per_pid = reason not in (_SESSION_UNREAD, _LED_UNREAD)
                if (per_pid and pid != self.pid and pid in verified) or _id_absent(pid, table) is None:
                    del self.uncertain[pid]
            # A4-T fix round 2: any change to what is owned or uncertain is journalled (the caller publishes)
            return (new or self.uncertain != before or self.tracked != tracked_before
                    or _journal is not None or getattr(self, "_custody_writer", None) is not None)

    def custody(self, fresh=True):
        """A4T-3: Custody('live' | 'empty' | 'unknown', plain reason, pids). fresh=True lists the processes again and
        adopts new descendants first; an unreadable list is unknown."""
        if self.birth is None:
            return Custody(UNKNOWN, "its first process (pid %d) could not be identified when it started" % self.pid,
                           (self.pid,))
        leader_done = self.exited()
        if self.lost:
            return Custody(UNKNOWN, self.lost, self._descendants())
        if self.released:
            return Custody(EMPTY, "its processes have ended")
        if fresh:
            table = process_tree.process_table()
            if table is None:
                return Custody(UNKNOWN, "the process list could not be read", self._descendants())
            self._adopt(table)
        if not leader_done:
            return Custody(LIVE, "its first process (pid %d) is running" % self.pid, (self.pid,))
        members = self.members()
        if members is None:
            return Custody(UNKNOWN, "its process group (pid %d) could not be listed" % self.pid, (self.pid,))
        if members:
            return Custody(LIVE, "processes are still in its group", [p for p in members if p > 0])
        reason = self._incomplete
        if reason:
            return Custody(UNKNOWN, reason, self._descendants())
        running, unread = [], []
        with self._track_lock:
            items = [(p, b) for p, b in self.tracked.items() if p != self.pid]
        for pid, birth in items:
            rec = _record(pid)
            if rec is None:
                if not _gone(pid):
                    unread.append(pid)
            elif rec[2] == birth and not rec[3]:
                running.append(pid)
        if running:
            return Custody(LIVE, "processes it started are still running (pid %s)" % ", ".join(map(str, running)),
                           running)
        if unread:
            return Custody(UNKNOWN, "processes it started could not be inspected (pid %s)"
                           % ", ".join(map(str, unread)), unread)
        return Custody(EMPTY, "its processes have ended")

    def _descendants(self):
        with self._track_lock:
            return [p for p in self.tracked if p != self.pid] or [self.pid]

    def empty(self):
        """True only when the group is proven empty (A4T-3: unknown is not empty)."""
        return self.custody().state == EMPTY

    # ---- signals: only while the id is ours ----------------------------------------------------------
    def signal_group(self, sig):
        """Signal the whole group, then every tracked descendant outside it after re-verifying its identity. The group
        is a no-op once the leader is reaped or lost (the numeric id may belong to another group by then) and never
        the runner's own group. True when a signal was sent."""
        sent = False
        with self._state:
            if not (self.released or self.lost or self.pid <= 1 or self.pid == os.getpgrp()):
                try:                    # A4-T fix round 1: ownership checked now, not a cached flag
                    os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                except ChildProcessError:
                    self.lost = ("its first process (pid %d) was collected by something else, so its process group "
                                 "can no longer be checked safely" % self.pid)
            if not (self.released or self.lost or self.pid <= 1 or self.pid == os.getpgrp()):
                try:
                    os.killpg(self.pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
                sent = True
        with self._track_lock:
            items = [(p, b) for p, b in self.tracked.items() if p != self.pid]
        for pid, birth in items:
            sent = _signal_verified(pid, birth, sig, group=True) or sent
        return sent

    def wait_empty(self, timeout):
        end = time.monotonic() + max(timeout, 0)
        while True:
            c = self.custody(fresh=False)
            if c.state != LIVE and self.empty():
                return True
            if self.lost or self.birth is None or self._incomplete:
                return False            # A4T-3: a lasting unknown: waiting cannot prove it empty
            if time.monotonic() >= end:
                return False
            time.sleep(0.02 if c.state == LIVE else 0.1)

    def end(self, steps=((None, 10), (signal.SIGTERM, 3), (signal.SIGKILL, 3))):
        """End the group: for each (signal or None, wait) step, signal and wait until the group is empty; then SIGKILL
        until it is. Readers are abandoned, the leader is reaped and the group released. Safe to call any number of
        times from any thread. True only when the group is proven gone (A4T-3); otherwise it stays owned, listed by
        unfinished() and retried."""
        with self._end_lock:
            if self.released:
                self._abandon.set()
                self._close_pipes()
                return True
            for sig, wait in steps:
                if self.empty():
                    break
                if sig is not None:
                    self.signal_group(sig)
                if self.wait_empty(wait):
                    break
            end = time.monotonic() + KILL_BOUND_S
            while not self.empty() and time.monotonic() < end:
                if not self.signal_group(signal.SIGKILL) and self.custody(fresh=False).state == UNKNOWN:
                    break               # unknown with nothing left to signal: waiting cannot prove it empty
                self.wait_empty(0.2)
            gone = self.empty()
            self._abandon.set()
            if gone:
                with self._state:
                    if not self.released:
                        try:
                            self.returncode = self._p.wait(5)
                        except (subprocess.TimeoutExpired, ChildProcessError):
                            pass
                        self.released = True
            with _unfinished_lock:
                if gone:
                    _unfinished.pop(self.pid, None)
                else:
                    _unfinished[self.pid] = self        # still owned: listed and retried, not reported ended
            if gone:
                _disown(self)
            else:
                _publish()
            self._close_pipes()
            return gone

    # ---- pipes ---------------------------------------------------------------------------------------
    def write(self, text, timeout=None, cancel=None):
        """Write all of `text` to stdin. A4R-4: non-blocking, bounded by `timeout` seconds (WRITE_TIMEOUT_S by
        default) and cancellable: `cancel()` true, or the group ended, stops it. OSError (TimeoutError past the
        deadline) when the child is gone, stopped reading or the write was cancelled; a partial write is never resumed."""
        data = text.encode("utf-8")
        end = time.monotonic() + (WRITE_TIMEOUT_S if timeout is None else max(timeout, 0))
        with self._wlock:
            f = self._p.stdin
            if f is None or f.closed:
                raise OSError("stdin is closed")
            fd = f.fileno()
            os.set_blocking(fd, False)
            po = select.poll()
            po.register(fd, select.POLLOUT | select.POLLERR | select.POLLHUP)
            view = memoryview(data)
            while view:
                if self._abandon.is_set():
                    raise OSError("the process group was ended during a stdin write")
                if cancel is not None and cancel():
                    raise OSError("stdin write cancelled")
                left = end - time.monotonic()
                if left <= 0:
                    raise TimeoutError("the child did not read its stdin in time")
                if not po.poll(min(left, 0.05) * 1000):
                    continue
                try:
                    n = os.write(fd, view)
                except BlockingIOError:
                    continue
                view = view[n:]

    def close_stdin(self):
        """Close stdin unless a write is in progress (that writer fails once the group ends, then closes it)."""
        if not self._wlock.acquire(blocking=False):
            return
        try:
            f = self._p.stdin
            if f is not None and not f.closed:
                try:
                    f.close()
                except OSError:
                    pass
        finally:
            self._wlock.release()

    def feed(self, text, timeout=None, cancel=None, on_error=None):
        """Write `text` then close stdin, in a thread of its own (a child that never reads cannot block the caller;
        the write itself is bounded by `timeout` and stopped by `cancel`, A4R-4). A failed write is never swallowed
        (A4-R fix round 1): it is kept in `feed_error` and `on_error(error)` runs BEFORE stdin is closed, so the
        caller can end the group before the child could take a partial prompt as a whole one."""
        def run():
            try:
                self.write(text, timeout, cancel)
            except (OSError, ValueError) as error:
                self.feed_error = error
                if on_error is not None:
                    try:
                        on_error(error)
                    except Exception:   # noqa: BLE001 - the error stays recorded in feed_error for the reader
                        pass
            finally:
                self.close_stdin()
        threading.Thread(target=run, daemon=True).start()

    def _close_pipes(self):
        self.close_stdin()
        for f in ((self._p.stdout,) if not self._reader else ()) + (self._p.stderr,):
            try:
                f and f.close()
            except OSError:
                pass


def _valid_identity(item):
    return (isinstance(item, dict) and type(item.get("pid")) is int and item["pid"] > 1
            and isinstance(item.get("birth"), str) and 0 < len(item["birth"]) <= 64)


class RecordedGroup:
    """A4T-2: a group an earlier runner recorded (custody.json) and did not prove empty. It is not this process's
    child: it is checked and stopped only by verified identity (pid plus start time), never reaped, and its custody is
    'empty' only with proof. A record that cannot be read or checked is 'unknown' and blocks every new session.
    A4-T fix round 1: the whole record is validated (a malformed or oversized descendant list is unknown, never cut
    silently); recorded descendants are kept even under an unverified leader; recorded inspection uncertainty is
    restored; new descendants are adopted through the parent chain of verified live recorded processes (and the
    groups and sessions recorded descendants led) and journalled before anything is signalled."""

    def __init__(self, entry, boot=None, why=None):
        self.entry = entry
        self.why = why                  # plain reason the record itself cannot be trusted (unknown for good)
        self.boot = boot
        entry = entry if isinstance(entry, dict) else {}
        leader = entry.get("leader") if isinstance(entry.get("leader"), dict) else {}
        ok = why is None and _valid_identity(leader)
        self.pid = leader.get("pid", entry.get("pid", 0))
        if type(self.pid) is not int:
            self.pid = 0
        self.birth = leader["birth"] if ok else None
        desc = entry.get("descendants", [])
        self.descendants = {}
        if not isinstance(desc, list) or len(desc) > CUSTODY_DESCENDANTS_MAX:
            bad = True
        else:
            bad = False
            for d in desc:
                if _valid_identity(d):
                    self.descendants[d["pid"]] = d["birth"]
                else:
                    bad = True
        if entry.get("publication_pending"):
            self.why = "helper publication was interrupted; reconcile then use release-custody"
        if entry.get("malformed") is True:     # A4-T fix round 2: a malformed record stays malformed when re-recorded
            bad = True
        self.uncertain = {}
        unc = entry.get("uncertain", [])
        if not isinstance(unc, list) or len(unc) > CUSTODY_DESCENDANTS_MAX:
            bad = True
        else:
            for u in unc:
                if isinstance(u, dict) and type(u.get("pid")) is int and isinstance(u.get("reason"), str):
                    self.uncertain[u["pid"]] = u["reason"][:200]
                else:
                    bad = True
        if ok and entry.get("lost"):
            lost = str(entry["lost"])[:200]
            self.why = lost if lost.startswith("an earlier runner") else "an earlier runner lost track of it: " + lost
        if why is None and not ok:
            self.why = "its record has no verifiable identity"
        self.bad = bad
        if bad and self.why is None:
            self.why = "its record of the processes it started could not be read"
        self.cut = entry.get("descendants_truncated") if "descendants_truncated" in entry else None
        if self.cut is not None and self.why is None:     # A4T-6: what the record leaves out can never be checked
            self.why = _cut_group_reason(entry)
        self.ucut = entry.get("uncertain_truncated") if "uncertain_truncated" in entry else None
        if self.ucut is not None and self.why is None:    # A4-T fix round 2: likewise for uncertainty
            self.why = _cut_uncertain_reason(entry)
        self.released = False
        self._end_lock = threading.Lock()
        self._track_lock = threading.Lock()

    def record(self):
        if self.released:
            return None
        with self._track_lock:
            desc = [{"pid": p, "birth": b} for p, b in self.descendants.items()]
            uncertain = dict(self.uncertain)
        listed, cut = _listed_descendants(desc)
        if self.why is not None and self.birth is None:
            out = {"leader": {"pid": self.pid, "birth": None}, "unverified": self.why}
            if desc:
                out["descendants"] = listed
        else:
            out = {"leader": {"pid": self.pid, "birth": self.birth}, "pgid": self.pid, "sid": self.pid,
                   "boot": self.boot, "lost": self.why, "descendants": listed}
        if cut is not None and self.cut is None:
            self.cut = cut
        if self.cut is not None:
            out["descendants_truncated"] = self.cut     # A4T-6: the mark survives every restart
        if uncertain:
            out["uncertain"], ucut = _uncertain_list(uncertain)
            if ucut is not None and self.ucut is None:
                self.ucut = ucut
        if self.ucut is not None:
            out["uncertain_truncated"] = self.ucut      # A4-T fix round 2: so does the uncertainty cut mark
        if self.bad:
            out["malformed"] = True                     # A4-T fix round 2: and the malformed mark
        return out

    def _identities(self):
        with self._track_lock:
            out = dict(self.descendants)
        if self.birth is not None:
            out.setdefault(self.pid, self.birth)
        return out

    def _prior_boot(self):
        """Recorded in an earlier boot by an identity that cannot move, and no recorded process is still the same
        process (A4-T fix round 1: a boot id is never the only proof while a recorded identity is alive)."""
        if not boot_changed(self.boot):
            return False
        return all(_same(pid, birth) is None for pid, birth in self._identities().items())

    @_custody_scan
    def _adopt(self, table):
        """A4-T fix round 1: adopt (and journal) the descendants of verified live recorded processes through the
        parent chain, and the members of groups and sessions a recorded descendant led while its pid is that process
        or free. True when something new was adopted."""
        if self.released:
            return False
        ids = self._identities()
        with self._track_lock:
            before, desc_before = dict(self.uncertain), dict(self.descendants)
            live = {}
            for pid, birth in ids.items():
                rec = _record(pid)
                if rec is not None and rec[2] == birth:
                    live[pid] = birth
            new = False
            grew = True
            while grew:
                grew = False
                for pid, listed in table.items():
                    if pid in live or listed not in live or pid <= 1 or pid == os.getpid():
                        continue
                    rec = _record(pid)
                    if rec is None:
                        if not _gone(pid):
                            self.uncertain[pid] = "a process it started (pid %d) could not be inspected" % pid
                        continue
                    parent = _record(rec[0]) if rec[0] in live else None
                    if parent is None or parent[2] != live[rec[0]]:
                        continue
                    live[pid] = rec[2]
                    if (pid != self.pid or rec[2] != self.birth) and self.descendants.get(pid) != rec[2]:
                        self.descendants[pid] = rec[2]      # A4-T fix round 2: a reused pid takes its new identity
                        new = True
                    grew = True
            led = []
            for pid, birth in self.descendants.items():
                rec = _record(pid)
                if (rec is not None and rec[2] == birth) or (rec is None and _gone(pid)):
                    led.append(pid)
            members = _members_of(led, table, exclude=set(live))
            if members is None or not getattr(members, "complete", True):
                for pid in led:         # A4-T fix round 2: every scanned id stays uncertain until a scan succeeds
                    self.uncertain[pid] = _LED_UNREAD
            else:
                _scan_settled(self.uncertain, set(led), _LED_UNREAD)
            for pid, birth in (members or {}).items():
                self.descendants[pid] = birth
                live[pid] = birth
                new = True
            for pid, reason in list(self.uncertain.items()):   # resolved by verification or proof only
                per_pid = reason not in (_SESSION_UNREAD, _LED_UNREAD)
                if (per_pid and pid in live) or _id_absent(pid, table) is None:
                    del self.uncertain[pid]
        # A4-T fix round 2: any change to what is owned or uncertain is journalled (custody publishes it)
        return new or self.uncertain != before or self.descendants != desc_before or _journal is not None

    def custody(self, fresh=True):
        if self.released:
            return Custody(EMPTY, "its processes have ended")
        if self._prior_boot():
            return Custody(EMPTY, "the computer has restarted since, which ended them")
        table = process_tree.process_table() if fresh else None
        if fresh and table is not None:
            self._adopt(table)           # completes publication before anything is signalled
        running, unknown = [], []
        if self.birth is None:
            if self.pid <= 1:
                unknown.append((self.pid, (self.why or "it was recorded without its identity")
                                + "; owner: reconcile evidence, then run orch release-custody"))
            else:
                why = _id_absent(self.pid, table) if fresh else "its session was not checked"
                if why is not None:
                    unknown.append((self.pid, "%s, so whether it ended cannot be proven (%s)" % (
                        self.why or "it was recorded without its identity", why)))
            leader = None
        else:
            rec = _record(self.pid)
            if rec is None:
                leader = "free" if _gone(self.pid) else "unreadable"
            elif rec[2] != self.birth:
                leader = "reused"
            else:
                leader = "exited" if rec[3] else "running"
            if leader == "running":
                running.append(self.pid)
            elif leader == "unreadable":
                unknown.append((self.pid, "its first process (pid %d) could not be inspected" % self.pid))
            if leader == "reused":      # A4T-3: a mismatched identity is unknown, never empty, and never signalled
                unknown.append((self.pid, "pid %d now belongs to a different process than the one recorded, so "
                                "whether the earlier session's processes ended cannot be proven" % self.pid))
            else:
                members = group_pids(self.pid)
                if members is None:
                    unknown.append((self.pid, "its process group (pid %d) could not be listed" % self.pid))
                else:
                    running.extend(m for m in members if m != self.pid)
        with self._track_lock:
            items = list(self.descendants.items())
            uncertain = list(self.uncertain.items())
        for pid, birth in items:
            drec = _record(pid)
            if drec is None:
                if not _gone(pid):
                    unknown.append((pid, "a process it started (pid %d) could not be inspected" % pid))
            elif drec[2] == birth and not drec[3]:
                running.append(pid)
        if fresh and leader in ("running", "exited", "free"):
            if table is None:
                unknown.append((self.pid, "the process list could not be read"))
            else:
                found = _session_members(self.pid, table)
                if found is None:
                    unknown.append((self.pid, "a process in its session could not be inspected"))
                else:
                    running.extend(found)
        for pid, reason in uncertain:
            unknown.append((pid, "an earlier runner could not inspect a process: %s" % reason))
        if self.why is not None and (self.birth is not None or self.bad or self.cut is not None
                                     or self.ucut is not None):
            unknown.append((self.pid, self.why))        # lost, cut or malformed: unknown for good
        if running:
            return Custody(LIVE, "processes of an earlier session are still running (pid %s)"
                           % ", ".join(map(str, sorted(set(running)))), running)
        if unknown:
            return Custody(UNKNOWN, unknown[0][1], [p for p, _ in unknown])
        return Custody(EMPTY, "its processes have ended")

    def empty(self):
        return self.custody().state == EMPTY

    def _targets(self):
        """(pid, start time, lead) of every process to signal, each re-read from the kernel just now: the leader and
        recorded descendants by their recorded start time; group and session members only while the leader is that
        same process or its pid is provably free (then no other group or session can have that id)."""
        out = []
        with self._track_lock:
            items = list(self.descendants.items())
        if self.birth is not None:
            rec = _record(self.pid)
            leader_ok = rec is not None and rec[2] == self.birth
            free = rec is None and _gone(self.pid)
            if leader_ok and not rec[3]:
                out.append((self.pid, self.birth, rec[1] == self.pid))
        else:
            leader_ok = free = False    # no verifiable leader identity: its number is never signalled
        for pid, birth in items:
            if _same(pid, birth) is not None:
                out.append((pid, birth, True))
        if leader_ok or free:
            seen = {pid for pid, _, _ in out}
            for pid in group_pids(self.pid) or ():
                mrec = _record(pid)
                if pid not in seen and mrec is not None and mrec[1] == self.pid and not mrec[3]:
                    out.append((pid, mrec[2], False))
                    seen.add(pid)
            table = process_tree.process_table()
            for pid, birth in (_session_members(self.pid, table) or {}).items() if table else ():
                if pid not in seen:
                    out.append((pid, birth, False))
        return out

    def signal_group(self, sig):
        sent = False
        for pid, birth, lead in self._targets():
            sent = _signal_verified(pid, birth, sig, group=lead) or sent
        return sent

    def end(self, steps=((signal.SIGTERM, 2), (signal.SIGKILL, 2))):
        """Stop the recorded processes by verified identity; True only when custody is proven empty."""
        with self._end_lock:
            if self.released:
                return True
            for sig, wait in steps:
                if self.empty():
                    break
                if sig is not None:
                    self.signal_group(sig)
                end = time.monotonic() + max(wait, 0)
                while self.custody(fresh=False).state == LIVE and time.monotonic() < end:
                    time.sleep(0.05)
            gone = self.empty()
            if gone:
                self.released = True
                _disown(self)
            return gone


def restore(data, legacy_pids=()):
    """A4T-2: rebuild the groups an earlier runner recorded (custody.json content, already parsed, or None when there
    is no file) as RecordedGroups, owned and listed by unfinished() until proven empty. `legacy_pids` are the numeric
    pids an older state.json kept (no identity). Unreadable or malformed content is one unknown entry: it blocks.
    Earlier restored groups are replaced. Returns the restored groups."""
    with _unfinished_lock:
        for key, g in list(_owned.items()):
            if isinstance(g, RecordedGroup):
                del _owned[key]
                if _unfinished.get(g.pid) is g:
                    del _unfinished[g.pid]
    groups = []
    if data is not None:
        if (not isinstance(data, dict) or data.get("version") != CUSTODY_VERSION
                or not isinstance(data.get("groups"), list) or len(data["groups"]) > CUSTODY_GROUPS_MAX):
            groups.append(RecordedGroup({"pid": 0}, why="the record of earlier sessions' processes (custody.json) "
                                        "could not be read"))
        else:
            if data.get("pending"):
                groups.append(RecordedGroup({"pid": 0}, why="custody publication was interrupted; use release-custody"))
            if "truncated" in data:     # A4T-5: a cut record is unknown for good (kept first, so a re-cut keeps it)
                groups.append(RecordedGroup({"pid": 0}, why=_cut_reason(data)))
            boot = data.get("boot") if isinstance(data.get("boot"), str) else None
            for entry in data["groups"]:
                if isinstance(entry, dict) and isinstance(entry.get("unverified"), str):
                    g = RecordedGroup(entry, boot, why=entry["unverified"][:200])
                else:
                    g = RecordedGroup(entry, entry.get("boot") if isinstance(entry, dict) and isinstance(
                        entry.get("boot"), str) else boot)
                groups.append(g)
    known = {g.pid for g in groups}
    for pid in legacy_pids or ():
        if type(pid) is int and pid > 1 and pid not in known:
            groups.append(RecordedGroup({"pid": pid}, why="an earlier runner recorded it without its identity"))
    with _unfinished_lock:
        for g in groups:
            _owned[id(g)] = g
            _unfinished[g.pid] = g
    _publish()
    return groups


def release_check(data, legacy_pids=()):
    """A4T-4: may the owner release the recorded custody (custody.json content, parsed; None when there is none)?
    Returns (released, blockers). `released` lists {"pid", "birth", "proof"} for every recorded process proven gone:
    'absent' (no process has that pid, and no process is left in a group or session with that id), 'different' (the
    pid now has another kernel start time: the kernel does not hand out a pid still used as a live group or session
    id) or 'restarted' (recorded in an earlier boot). `blockers` lists (pid, plain reason) for every recorded process
    that may still live or cannot be checked; the owner may release only when it is empty. Nothing is signalled."""
    released, blockers = [], []
    sids = []                           # lazily: {pid: session id} of this user's processes, or None (unreadable)

    def session_left(sid):
        if not sids:
            table = process_tree.process_table()
            found = None
            if table is not None:
                found = {}
                for pid in table:
                    try:
                        found[pid] = os.getsid(pid)
                    except ProcessLookupError:
                        continue
                    except OSError:
                        found = None
                        break
            sids.append(found)
        if sids[0] is None:
            return "the process list could not be read"
        left = sorted(p for p, s in sids[0].items() if s == sid and p != sid)
        return "its session still has processes (pid %s)" % ", ".join(map(str, left[:10])) if left else None

    def absent(pid):
        """None when no process has `pid` and none is left in a group or session with that id; else a reason."""
        if not _gone(pid):
            return "it could not be inspected"
        if not process_tree.group_empty(pid):
            return "its process group (pid %d) still has processes" % pid
        return session_left(pid)

    def check(ident, prior_boot):
        pid, birth = ident["pid"], ident["birth"]
        if prior_boot and _same(pid, birth) is None:   # A4-T fix round 1: never while it is that same process
            released.append({"pid": pid, "birth": birth, "proof": "restarted"})
            return
        rec = _record(pid)
        if rec is not None and rec[2] != birth:
            released.append({"pid": pid, "birth": birth, "proof": "different"})
        elif rec is not None:
            blockers.append((pid, "pid %d is the recorded process and %s" % (
                pid, "has exited but was not yet collected" if rec[3] else "is still running")))
        else:
            why = absent(pid)
            if why is None:
                released.append({"pid": pid, "birth": birth, "proof": "absent"})
            else:
                blockers.append((pid, "pid %d: %s" % (pid, why)))

    def check_bare(pid, what):
        """A pid recorded without its start time: proven gone only when absent with its group and session empty."""
        if type(pid) is not int or pid <= 1:
            blockers.append((0, "%s, so nothing in it can be checked" % what))
            return
        if _record(pid) is not None:
            blockers.append((pid, "pid %d was recorded without its start time and a process has that pid now" % pid))
            return
        why = absent(pid)
        if why is None:
            released.append({"pid": pid, "birth": None, "proof": "absent"})
        else:
            blockers.append((pid, "pid %d was recorded without its start time and %s" % (pid, why)))

    if data is not None:
        if (not isinstance(data, dict) or data.get("version") != CUSTODY_VERSION
                or not isinstance(data.get("groups"), list) or len(data["groups"]) > CUSTODY_GROUPS_MAX):
            blockers.append((0, "the record of earlier sessions' processes (custody.json) could not be read, so "
                             "nothing in it can be checked"))
            return released, blockers
        if data.get("pending"):
            blockers.append((0, "custody publication was interrupted; reconcile then use release-custody"))
        if "truncated" in data:         # A4T-5: what a cut record leaves out can never be proven gone
            blockers.append((0, _cut_reason(data)))
            return released, blockers
        top = data.get("boot") if isinstance(data.get("boot"), str) else None
        for entry in data["groups"]:
            if not isinstance(entry, dict):
                blockers.append((0, "an entry of custody.json could not be read, so it cannot be checked"))
                continue
            boot = entry.get("boot") if isinstance(entry.get("boot"), str) else top
            prior = boot_changed(boot)
            leader = entry.get("leader") if isinstance(entry.get("leader"), dict) else {}
            lpid = leader.get("pid", entry.get("pid"))
            at = lpid if type(lpid) is int and lpid > 1 else 0
            if isinstance(entry.get("unverified"), str) or not _valid_identity(leader):
                if prior and type(lpid) is int and (lpid > 1 or lpid == 0):     # pid 0: an unreadable record
                    released.append({"pid": lpid, "birth": None, "proof": "restarted"})
                else:
                    check_bare(lpid, str(entry.get("unverified") or "an entry was recorded without an identity")[:200])
            else:
                check(leader, prior)
            # A4-T fix round 2: cut and malformed marks refuse whatever the leader's record says
            if "descendants_truncated" in entry and not prior:   # A4T-6: what it leaves out cannot be checked
                blockers.append((at, "pid %d: %s" % (at, _cut_group_reason(entry))))
            if "uncertain_truncated" in entry and not prior:
                blockers.append((at, "pid %d: %s" % (at, _cut_uncertain_reason(entry))))
            if entry.get("publication_pending") and not prior:
                blockers.append((at, "helper publication was interrupted; use release-custody"))
            if entry.get("malformed") is True and not prior:
                blockers.append((at, "pid %d: its record of the processes it started could not be read" % at))
            # A4-T fix round 1: every recorded descendant is checked whatever the leader's record says; a malformed
            # or oversized list is refused whole (never read as empty or cut short).
            desc = entry.get("descendants", [])
            if not isinstance(desc, list) or len(desc) > CUSTODY_DESCENDANTS_MAX:
                blockers.append((at, "the processes recorded under pid %d could not be read, so they cannot be "
                                 "checked" % at))
                desc = [d for d in desc if _valid_identity(d)] if isinstance(desc, list) else []
            for d in desc:
                if _valid_identity(d):
                    check(d, prior)
                else:
                    blockers.append((at, "a process recorded under pid %d has no verifiable identity" % at))
            unc = entry.get("uncertain", [])
            if not isinstance(unc, list) or len(unc) > CUSTODY_DESCENDANTS_MAX:
                blockers.append((at, "what an earlier runner could not inspect under pid %d could not be read" % at))
                unc = unc if isinstance(unc, list) else []
            for u in unc:               # an earlier runner could not inspect it: proven gone only, never assumed
                upid = u.get("pid") if isinstance(u, dict) else None
                if prior and type(upid) is int:
                    continue
                why = _id_absent(upid, process_tree.process_table())
                if why is not None:
                    blockers.append((upid if type(upid) is int else at, "a process an earlier runner could not "
                                     "inspect (pid %s): %s" % (upid, why)))
    known = {r["pid"] for r in released} | {p for p, _ in blockers}
    for pid in legacy_pids or ():
        if type(pid) is int and pid > 1 and pid not in known:
            check_bare(pid, "an earlier runner recorded it without its identity")
    return released, blockers


class Result:
    def __init__(self, rc, out, err, timed_out, cut):
        self.returncode, self.stdout, self.stderr, self.timed_out, self.cut = rc, out, err, timed_out, cut


def run(argv, cwd=None, env=None, timeout=10.0, limit=1 << 20, stderr=False):
    """Run a short child under a ProcGroup: at most `limit` bytes of stdout are kept (more stops the child, cut=True),
    the whole group is ended at `timeout` (timed_out=True) and on every exit path. Raises OSError when it cannot
    start. returncode is None when the child was stopped or could not be reaped."""
    g = ProcGroup(argv, cwd=cwd, env=env, stdin=False, stderr=stderr)
    out, err, cut, timed_out = bytearray(), bytearray(), False, False
    try:
        fds = {g._p.stdout.fileno(): out}
        if stderr:
            fds[g._p.stderr.fileno()] = err
        po = select.poll()
        for fd in fds:
            po.register(fd, select.POLLIN | select.POLLHUP | select.POLLERR)
        deadline = time.monotonic() + timeout
        quiet_since = None
        while fds:
            left = deadline - time.monotonic()
            if left <= 0:
                timed_out = True
                break
            ready = po.poll(min(left, 0.2) * 1000)
            if not ready:
                if g.exited():           # leader gone, a straggler holds a pipe: give it a moment, then stop
                    quiet_since = quiet_since or time.monotonic()
                    if time.monotonic() - quiet_since >= 0.5:
                        break
                continue
            quiet_since = None
            for fd, _ in ready:
                sink = fds.get(fd)
                if sink is None:
                    continue
                want = (limit + 1 - len(out)) if sink is out else 65536
                chunk = os.read(fd, max(1, min(65536, want)))
                if not chunk:
                    po.unregister(fd)
                    del fds[fd]
                    continue
                sink += chunk if sink is out else chunk[:max(0, 65536 - len(err))]
                if sink is out and len(out) > limit:
                    cut = True
                    fds.clear()
                    break
    finally:
        stopped = timed_out or cut or bool(fds)
        g.end(((signal.SIGTERM, 1), (signal.SIGKILL, 1)) if stopped else ((None, 2), (signal.SIGTERM, 1),
                                                                           (signal.SIGKILL, 1)))
        for f in (g._p.stdout, g._p.stderr):
            try:
                f and f.close()
            except OSError:
                pass
    rc = None if (timed_out or not g.released) else g.returncode
    return Result(rc, bytes(out[:limit]), bytes(err), timed_out, cut)


# GL-STORE-9: keep the legacy result interface, but never start host git.
def git(cwd, subcommand, *args, timeout=10.0, limit=1 << 20, stderr=False):
    """Two fixed display queries through the config-proof reader; no process fallback."""
    if subcommand != "rev-parse" or args not in (("--abbrev-ref", "HEAD"), ("--short", "HEAD")):
        raise ValueError("the runner reads only branch and HEAD display labels")
    try:
        from .runner_git import snapshot
        branch, head = snapshot(cwd)
    except (ImportError, OSError, ValueError):
        return Result(1, b"", b"git display unavailable", False, False)
    output = ((branch if args[0] == "--abbrev-ref" else head) + "\n").encode()
    return Result(0, output[:limit], b"", False, len(output) > limit)
