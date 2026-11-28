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
"""
import ctypes
import ctypes.util
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import threading
import time

KILL_BOUND_S = 5.0          # SIGKILL repeats for at most this long after the configured steps
_PROC_PGRP_ONLY = 2
_libproc = None
_unfinished = {}            # pid -> ProcGroup whose end() could not empty it: still owned, retried
_unfinished_lock = threading.Lock()


def unfinished():
    """Pids of owned process groups that an end() could not empty (they are kept and retried, never forgotten)."""
    with _unfinished_lock:
        return sorted(_unfinished)


def retry_unfinished():
    """Try again to end every unfinished group (SIGKILL until empty). Returns the pids that are now gone."""
    with _unfinished_lock:
        groups = list(_unfinished.values())
    done = []
    for g in groups:
        if g.end(((signal.SIGKILL, 0.5),)):
            done.append(g.pid)
    return done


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
        except (OSError, IndexError):
            continue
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
    or when the leader has exited and nothing has arrived for `linger` seconds. Closes the pipe when it ends."""

    def __init__(self, group, linger):
        self.g, self.linger = group, linger

    def __iter__(self):
        g = self.g
        f = g._p.stdout
        g._reader = True
        buf = bytearray()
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
                buf += chunk
                start = 0
                while True:
                    nl = buf.find(b"\n", start)
                    if nl < 0:
                        break
                    yield bytes(buf[start:nl + 1]).decode("utf-8", "replace")
                    start = nl + 1
                del buf[:start]
            if buf and not g._abandon.is_set():
                yield bytes(buf).decode("utf-8", "replace")
        finally:
            g._reader = False
            try:
                f.close()
            except OSError:
                pass


class ProcGroup:
    """One child process and its process group, owned from start to reap."""

    def __init__(self, argv, cwd=None, env=None, stdin=True, stderr=False, linger=10.0):
        self._p = subprocess.Popen(argv, cwd=cwd, env=env, bufsize=0, start_new_session=True,
                                   stdin=subprocess.PIPE if stdin else subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE if stderr else subprocess.DEVNULL)
        self.pid = self._p.pid          # also the process group id (a new session); the only id ever signalled
        self.returncode = None
        self.released = False           # leader reaped: the id is no longer ours and is never signalled again
        self._state = threading.Lock()
        self._end_lock = threading.Lock()
        self._abandon = threading.Event()
        self._reader = False
        self._wlock = threading.Lock()
        self.stdout = _Lines(self, linger)

    # ---- leader and members, without reaping --------------------------------------------------------
    def exited(self):
        """True once the leader has exited. Its zombie is left in place, so the id stays reserved."""
        with self._state:
            if self.released:
                return True
            try:
                r = os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError:       # reaped behind our back: the id may be reused, so stop signalling
                self.released = True
                return True
            return r is not None and r.si_pid != 0

    def poll(self):
        """None while the leader runs (as Popen.poll), else a non-None value. Never reaps."""
        if not self.exited():
            return None
        return self.returncode if self.returncode is not None else -1

    def members(self):
        """Pids still in the group other than the leader (None when they cannot be listed)."""
        pids = group_pids(self.pid)
        if pids is None:
            try:
                os.killpg(self.pid, 0)
                return [-1]
            except (ProcessLookupError, PermissionError):
                return []
        return [p for p in pids if p != self.pid]

    def empty(self):
        if not self.exited():
            return False
        if self.released:
            return True
        m = self.members()
        return not m

    # ---- signals: only while the id is ours ----------------------------------------------------------
    def signal_group(self, sig):
        """Signal the whole group. A no-op once the leader is reaped (the numeric id may belong to another group by
        then) and never the runner's own group. True when a signal was sent."""
        with self._state:
            if self.released or self.pid <= 1 or self.pid == os.getpgrp():
                return False
            try:
                os.killpg(self.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
            return True

    def wait_empty(self, timeout):
        end = time.monotonic() + max(timeout, 0)
        while True:
            if self.empty():
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.02)

    def end(self, steps=((None, 10), (signal.SIGTERM, 3), (signal.SIGKILL, 3))):
        """End the group: for each (signal or None, wait) step, signal and wait until the group is empty; then SIGKILL
        until it is. Readers are abandoned, the leader is reaped and the group released. Safe to call any number of
        times from any thread. True when the group is gone."""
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
                self.signal_group(signal.SIGKILL)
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
            self._close_pipes()
            return gone

    # ---- pipes ---------------------------------------------------------------------------------------
    def write(self, text):
        """Write all of `text` to stdin (OSError when the child is gone)."""
        data = text.encode("utf-8")
        with self._wlock:
            f = self._p.stdin
            if f is None or f.closed:
                raise OSError("stdin is closed")
            view = memoryview(data)
            while view:
                n = os.write(f.fileno(), view)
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

    def feed(self, text):
        """Write `text` then close stdin, in a thread of its own (a child that never reads cannot block the caller)."""
        def run():
            try:
                self.write(text)
            except (OSError, ValueError):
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


# Decision 669 (S32-GIT-HARDENED): the runner's git calls (its change view, git-dir and branch reads) run the trusted
# git with git_plumbing's GIT_OPTIONS and GIT_ENVIRONMENT, so the repository's own helpers never run: no fsmonitor,
# pager, hooks or credential helper (GIT_OPTIONS), no system or global configuration (GIT_ENVIRONMENT), and for the
# porcelain reads no external diff, textconv, signature check or submodule recursion; attributes come from an empty
# tree (GIT_ATTR_SOURCE) and none from system or global files.
# Decision 672: $GIT_DIR/info/attributes is read whatever the attribute source, so it can still name a driver. Every
# filter, diff and merge driver the repository's configuration defines is therefore switched off on the command line,
# which overrides every configuration file: no clean, smudge or process filter, no textconv or diff command, no merge
# driver.
# Decision 674 (fail closed): the configuration is read whole as raw bytes (plumbing `config --list -z`, which follows
# include/includeIf and reads the worktree configuration), never through a locale-sensitive pattern and never decoded
# with replacement. A driver whose name is not printable ASCII without "=" cannot be overridden exactly, so for such a
# repository (or one whose configuration cannot be read) status, diff and log do not run at all: UnsafeRepository,
# and the change view shows UNSAFE_REASON. Inherited GIT_CONFIG_COUNT/KEY_*/VALUE_*/GIT_CONFIG_PARAMETERS never
# reach a runner git call (the environment is built here, never inherited).
_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
RUNNER_GIT_OPTIONS = (
    "-c", "core.attributesFile=/dev/null",
    "-c", "diff.external=",
    "-c", "log.showSignature=false",
    "-c", "submodule.recurse=false",
    "-c", "status.submoduleSummary=false",
)
_RUNNER_GIT_ARGUMENTS = {"diff": ("--no-ext-diff", "--no-textconv"), "status": ("--ignore-submodules=all",)}
_DRIVER_OFF = {
    b"filter": ("clean=", "smudge=", "process=", "required=false"),
    b"diff": ("textconv=", "command=", "cachetextconv=false"),
    b"merge": ("driver=",),
}
_DRIVER_SUBCOMMANDS = frozenset({"status", "diff", "log", "ls-files", "ls-tree", "cat-file", "rev-list"})
_CONFIG_MAX = 1 << 20
UNSAFE_REASON = "CoCoLo cannot show changes for this repository safely"


class UnsafeRepository(Exception):
    """Status, diff and log were not run: the repository's drivers cannot all be switched off exactly."""


def _safe_name(name):
    return bool(name) and all(0x20 <= byte <= 0x7E for byte in name) and b"=" not in name


def _drivers_off(executable, cwd):
    """`-c` settings that switch off every filter, diff and merge driver the configuration names; or UnsafeRepository."""
    from .git_plumbing import run_git
    try:
        result = run_git(executable, Path(cwd), "config", "--list", "-z", timeout=10, max_output_bytes=_CONFIG_MAX)
    except Exception:
        raise UnsafeRepository("configuration unreadable") from None
    if result.returncode != 0 or not isinstance(result.stdout, bytes):
        raise UnsafeRepository("configuration unreadable")
    settings = {}
    for entry in result.stdout.split(b"\0"):
        key = entry.split(b"\n", 1)[0]
        first, last = key.find(b"."), key.rfind(b".")
        if first <= 0 or last == first or key[:first].lower() not in _DRIVER_OFF:
            continue
        section, name = key[:first].lower(), key[first + 1:last]
        if not _safe_name(name):
            raise UnsafeRepository("a driver name cannot be overridden exactly")
        for value in _DRIVER_OFF[section]:
            settings["%s.%s.%s" % (section.decode("ascii"), name.decode("ascii"), value)] = None
    return tuple(item for setting in settings for item in ("-c", setting))


def _environment():
    from .git_plumbing import GIT_ENVIRONMENT
    environment = {**GIT_ENVIRONMENT, "GIT_ATTR_NOSYSTEM": "1", "GIT_ATTR_SOURCE": _EMPTY_TREE}
    for key in list(environment):
        if key in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS") or key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")):
            del environment[key]
    return environment


def git(cwd, subcommand, *args, timeout=10.0, limit=1 << 20, stderr=False):
    """`run` for one git read in `cwd`; raises OSError when no trusted git exists, and UnsafeRepository (status, diff
    and log only) when the repository's drivers cannot all be switched off."""
    from .git_plumbing import GIT_OPTIONS, git_executable
    executable = git_executable((Path(cwd),))
    if executable is None:
        raise OSError("no trusted git")
    drivers = _drivers_off(executable, cwd) if subcommand in _DRIVER_SUBCOMMANDS else ()
    return run([executable, *GIT_OPTIONS, *RUNNER_GIT_OPTIONS, *drivers, "-C", str(cwd),
                subcommand, *_RUNNER_GIT_ARGUMENTS.get(subcommand, ()), *args],
               cwd=cwd, env=_environment(), timeout=timeout, limit=limit, stderr=stderr)
