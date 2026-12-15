#!/usr/bin/env python3
"""S29a: prove on Linux with rootless podman that the container limits are enforced, or the start is refused.

Run by the `linux-limits` CI job on ubuntu-24.04 (docs/requirements/s29a.md). Every container is started through the
product's own ContainerRuntime (the same arguments, the same start check), then:

- memory: a command allocates past the cap and must be killed by the kernel (S29a-1);
- pids: a command forks past the cap and must get EAGAIN (S29a-2);
- disk: a command writes past the capped tmpfs and must get ENOSPC (S29a-3);
- an unenforceable cap (the host reports no limit) must refuse the start and remove the container (S29a-4);
- git in the Linux CI image must be 2.50.1 or newer; missing, unreadable or below closes the gate (S29a-5, GA-12).

The check passes only when every cap is enforced (S29a-6). With --require-enforced (the CI job) a refused start is
safe but is not a pass. A system other than Linux is SKIPPED with a plain reason and exit status 3 (S29a-7).
Exit status: 0 pass, 1 fail, 3 skipped.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

GIT_FLOOR = (2, 50, 1)
MIB = 1024 * 1024

MEMORY_CAP_BYTES = 64 * MIB
MEMORY_TARGET_MIB = 320
PIDS_CAP = 32
PIDS_TARGET = 200
DISK_CAP_BYTES = 8 * MIB
DISK_TARGET_BYTES = 64 * MIB

EXIT_PASS, EXIT_FAIL, EXIT_SKIPPED = 0, 1, 3

# The probe programs. The memory and pids probes take the shared folder (the workspace) first and run a live handshake
# with the host through files in it, so the host reads the capped cgroup at the two moments that matter:
#   probe: ready (its pid and own cgroup) -> host: checks that identity, reads the baseline snapshot, writes go -> probe: the load, then result.txt and
#   finished / saturated -> host: reads the counters again (the probe and its children still exist), writes release ->
#   probe: ends. There is no timed wait in a probe: the host's own deadline (120 s) stops a probe that is never released.
_HANDSHAKE = r"""
import os, sys, time
folder, target = sys.argv[1], int(sys.argv[2])
def put(name, text):
    path = os.path.join(folder, name)
    with open(path + ".tmp", "w") as handle:
        handle.write(text)
    os.replace(path + ".tmp", path)
def wait(name):
    while not os.path.exists(os.path.join(folder, name)):
        time.sleep(0.02)
def ready():
    # The probe names itself: its pid and its own cgroup as it sees them (the host checks both against what it reads).
    own = "unknown"
    try:
        for line in open("/proc/self/cgroup"):
            if line.startswith("0::"):
                own = line[3:].strip() or "/"
    except OSError:
        pass
    put("ready", "pid=%d cgroup=%s\n" % (os.getpid(), own))
"""

# The allocation runs in a child that offers itself to the OOM killer first (oom_score_adj 1000), so the first process
# survives to report how the child ended and to hold while the host reads memory.events after the kill.
MEMORY_PROBE = _HANDSHAKE + r"""
ready()
wait("go")
pid = os.fork()
if pid == 0:
    try:
        with open("/proc/self/oom_score_adj", "w") as handle:
            handle.write("1000")
    except OSError:
        pass
    step, held = min(4, target), []
    for number in range(step, target + 1, step):
        chunk = bytearray(step * 1024 * 1024)
        for offset in range(0, len(chunk), 4096):
            chunk[offset] = 1
        held.append(chunk)
        put("progress", "%d\n" % number)
        # Lockstep: the next step waits until the host has sampled memory.current at this one (sampled-<n>), so the
        # last plateau before the kill is always measured, however slow the host's loop is.
        wait("sampled-%d" % number)
    put("progress", "done\n")
    os._exit(0)
_, status = os.waitpid(pid, 0)
try:
    progress = open(os.path.join(folder, "progress")).read().strip()
except OSError:
    progress = "0"
if os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0 and progress == "done":
    line = "done %d" % target
elif os.WIFSIGNALED(status):
    line = "killed signal=%d mib=%s" % (os.WTERMSIG(status), progress)
else:
    line = "exited status=%d mib=%s" % (status, progress)
put("result.txt", line + "\n")
put("finished", "1\n")
wait("release")
"""

# The children wait on a pipe the first process holds, so they exist until it ends (after the release).
PIDS_PROBE = _HANDSHAKE + r"""
import errno
ready()
wait("go")
read_end, write_end = os.pipe()
count, error, children = 0, "", []
while count < target:
    try:
        pid = os.fork()
    except OSError as exc:
        error = errno.errorcode.get(exc.errno, str(exc.errno))
        break
    if pid == 0:
        os.close(write_end)
        os.read(read_end, 1)  # waits until the first process ends (the pipe closes), then ends
        os._exit(0)
    count += 1
    children.append(pid)
put("children", " ".join(map(str, children)) + "\n")
put("result.txt", "count=%d error=%s\n" % (count, error))
put("saturated", "1\n")
wait("release")
os._exit(0)
"""

# The folder's mount type and capacity are read inside the container: a size cap is real only on a tmpfs of that size.
DISK_PROBE = r"""
import errno, os, sys
result, folder, target = sys.argv[1], sys.argv[2], int(sys.argv[3])
fstype = "unknown"
try:
    best = ""
    for line in open("/proc/self/mountinfo"):
        left, _, right = line.partition(" - ")
        point = left.split()[4]
        if (folder == point or folder.startswith(point.rstrip("/") + "/")) and len(point) >= len(best):
            best, fstype = point, right.split()[0]
except OSError:
    pass
stat = os.statvfs(folder)
total, avail = stat.f_blocks * stat.f_frsize, stat.f_bavail * stat.f_frsize
path = os.path.join(folder, ".cocolo-fill")
written, error = 0, ""
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
chunk = b"x" * (1024 * 1024)
try:
    while written < target:
        written += os.write(fd, chunk[: min(len(chunk), target - written)])
except OSError as exc:
    error = errno.errorcode.get(exc.errno, str(exc.errno))
finally:
    os.close(fd)
    try:
        os.unlink(path)
    except OSError:
        pass
with open(result, "w") as handle:
    handle.write("fstype=%s total=%d avail=%d written=%d error=%s\n" % (fstype, total, avail, written, error))
"""


# ------------------------------------------------------------------------------------------------
# Values and judgement (pure: no podman, runs anywhere)
# ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CgroupEvidence:
    """What the host read about the probe, by identity. C is the container's own cgroup (podman's CgroupPath, the scope
    the runtime created); P is the probe's own cgroup, read on the host from /proc/<the container's first process>/cgroup,
    which must be C or C's only child cgroup. The cap must be on exactly one of them (LL-6: on C with P uncapped, or on
    P = C's only child with C uncapped or capped higher and holding no process of its own); that cgroup's own events
    and counters are the ones judged.

    `before` and `after` are snapshots of the same files (label -> value; None: unreadable), taken when the probe said
    ready and while it held after its load: each cgroup's OWN files only (memory.events.local, never a subtree sum).
    Labels: "C memory.max", "P memory.max", "C memory.events.local oom", "P memory.events.local oom_kill", "C pids.max",
    "P pids.max", "C pids.current", "P pids.events max" (or "C pids.events.local max"), "C cgroups" (C's child cgroup
    names), "C procs" (C's own processes), "P procs" / "P tasks" (P's processes / threads as pids inside the
    container, mapped by each one's NSpid)."""

    probe: str  # P, relative to /sys/fs/cgroup
    reported_pid: int | None  # the probe's pid as it reported it (inside the container)
    reported_cgroup: str | None  # the probe's /proc/self/cgroup path as it reported it (its cgroup namespace)
    nspid: int | None  # the innermost NSpid of the host process podman names as the container's first process
    before: dict | None = None
    after: dict | None = None
    usage_peak: int | None = None  # memory: C's memory.peak reset at the baseline, else C's memory.current sampled
    usage_source: str = ""  # "reset memory.peak" or "sampled memory.current"
    children: tuple | None = None  # pids: the held children's pids the probe reported (inside the container)
    # LL-5: when the first process is not the probe (the product's --init is NSpid 1, the probe its child), the host
    # processes inside the container (the first process's descendants, or members of C or C's only child) whose
    # innermost NSpid is the reported pid, each as (host pid, in the first process's pid namespace); None: not searched.
    probe_hosts: tuple | None = None
    first_cgroup: str | None = None  # LL-5: the first process's (the init's) cgroup, relative to /sys/fs/cgroup
    # LL-6: the cgroup whose usage was measured (memory.peak reset or memory.current sampled), relative to
    # /sys/fs/cgroup; it must be the cgroup that carries the cap. None: the container's cgroup C.
    usage_cgroup: str | None = None


@dataclass(frozen=True)
class Outcome:
    """What one probe container did. start: "launched", "refused" (cap refusal), "setup_error" (image refusal), or "error"."""

    start: str
    detail: str = ""
    result: str = ""
    exit_code: int | None = None
    oom_killed: bool | None = None  # podman's flag: reported, never evidence on its own
    removed: bool | None = None
    cgroup_path: str = ""  # the container's own cgroup (podman's State.CgroupPath)
    cgroup: CgroupEvidence | None = None


@dataclass(frozen=True)
class CapResult:
    cap: str
    status: str  # "enforced", "refused", "unenforced", "unknown" or "setup_error"
    detail: str


@dataclass(frozen=True)
class Gate:
    ok: bool
    detail: str


# What a refused start must name for each cap (the start check's own wording).
_REFUSAL_NAMES = {"memory": ("memory.max",), "pids": ("pids.max",), "disk": ("tmpfs",)}


def interpret(cap: str, outcome: Outcome) -> CapResult:
    if outcome.start == "setup_error":
        return CapResult(cap, "setup_error", outcome.detail)
    if outcome.start == "refused":
        if any(name in outcome.detail for name in _REFUSAL_NAMES[cap]):
            return CapResult(cap, "refused", outcome.detail)
        return CapResult(cap, "unknown", "the start was refused for another reason: " + outcome.detail)
    if outcome.start != "launched":
        return CapResult(cap, "unknown", outcome.detail or "the container did not run")
    text = outcome.result.strip()
    if cap == "memory":
        return _memory(outcome, text)
    if cap == "pids":
        return _pids(outcome, text)
    return _disk(text)


PAGE = 4096
# memory.peak at a cap-caused OOM kill is the cap less at most one charge; one probe step (4 MiB) of slack also covers
# a sampled memory.current when memory.peak is not there.
MEMORY_PEAK_SLACK = 4 * MIB


def _holder(snap: dict, kind: str, cap: int, nested: bool) -> str | None:
    """LL-6: which cgroup carries the cap: "C" (the container's cgroup; its child, if any, has no limit of its own) or
    "P" (the probe's cgroup K, C's only child, when C has no limit or only a higher one: no lower competing limit);
    None for anything else (the cap on neither, a different value on each, or a lower limit beside it).
    LL-7 (memory only): "both" when crun put the same cap on C and on K, C's only child."""
    c, p = snap.get(f"C {kind}.max"), snap.get(f"P {kind}.max")
    if not nested:
        return "C" if c == cap else None
    if c == cap and p == "max":
        return "C"
    if p == cap and (c == "max" or (type(c) is int and c > cap)):
        return "P"
    if kind == "memory" and c == cap and p == cap:
        return "both"
    return None


def _identity(outcome: Outcome, kind: str, cap: int):
    """The evidence when the probe's identity, its place under the container and complete comparable snapshots are all
    there and the cap is on exactly one cgroup that holds every container process: C, or (LL-6) C's only child K (the
    probe's cgroup) when C has no process of its own; otherwise (None, why). The evidence comes with the side that
    carries the cap ("C" or "P") and that cgroup's path: its own events and counters are the ones that count."""
    found, container = outcome.cgroup, outcome.cgroup_path
    if not container:
        return None, "podman did not report the container's cgroup"
    if found is None:
        return None, f"the container's cgroup {container} was not read (no handshake with the probe)"
    if found.reported_pid is None:
        return None, "the probe reported no pid"
    if found.nspid != found.reported_pid:
        why = _through_init(found, container)
        if why:
            return None, why
    own = found.reported_cgroup or ""
    if not own or (own != "/" and not found.probe.endswith(own.rstrip("/"))):
        return None, f"the probe reported cgroup {own!r}, the host read {found.probe}"
    nested = found.probe != container
    if nested and found.probe.rsplit("/", 1)[0] != container:
        return None, f"the probe's cgroup {found.probe} is neither the container's cgroup {container} nor its child"
    if found.before is None or found.after is None or set(found.before) != set(found.after):
        return None, "the two snapshots are missing or did not read the same files"
    sides = set()
    for label, snap in (("baseline", found.before), ("hold", found.after)):
        unread = sorted(key for key, value in snap.items() if value is None)
        if unread:
            return None, f"unreadable at the {label}: {', '.join(unread)}"
        side = _holder(snap, kind, cap, nested)
        if side is None:
            c, p = snap.get(f"C {kind}.max"), snap.get(f"P {kind}.max")
            if not nested:
                return None, f"{kind}.max of {container} is {c} at the {label}, not the cap {cap}"
            return None, (f"{kind}.max of {container} is {c} and of the probe's cgroup {found.probe} is {p} at the "
                          f"{label}: the cap {cap} must be on exactly one of them with no lower limit on the other")
        sides.add(side)
        children = snap.get("C cgroups")
        expected = (found.probe.rsplit("/", 1)[1],) if nested else ()
        if tuple(children or ()) != expected:
            return None, f"{container} has child cgroups {children} at the {label}, expected only {expected}"
        own = _init_in(found, container) if side == "C" else ()  # LL-6/7: under K's cap, C holds no process at all
        if nested and tuple(snap.get("C procs") or ()) != own:
            return None, f"{container} holds processes of its own at the {label}: {snap.get('C procs')}"
    if len(sides) != 1:
        return None, f"the cap moved between {container} and {found.probe} from the baseline to the hold"
    members = "P procs" if kind == "memory" else "P tasks"
    if tuple(found.before.get(members) or ()) != tuple(sorted((*_init_in(found, found.probe), found.reported_pid))):
        return None, f"the probe's cgroup held {found.before.get(members)} at the baseline, not only the probe"
    side = sides.pop()
    return (found, side, container if side == "C" else found.probe), ""


def _equal_caps(evidence: CgroupEvidence) -> tuple:
    """LL-7: the same memory cap on C and its only child K (C holds no process of its own, checked): usage(C) ==
    usage(K), so the out-of-memory kill may be counted at either level. (oom rise, oom_kill rise, why) from the sum of
    C's and K's own memory.events.local; why is non-empty when a counter is missing or went down."""
    keys = [f"{side} memory.events.local {name}" for name in ("oom", "oom_kill") for side in ("C", "P")]
    missing = [key for key in keys if key not in evidence.before]
    if missing:
        return 0, 0, f"{', '.join(missing)} not read"
    rises = {key: _rise(evidence, key) for key in keys}
    if any(value < 0 for value in rises.values()):
        return 0, 0, f"a counter went down between the snapshots: {rises}"
    return (rises[keys[0]] + rises[keys[1]], rises[keys[2]] + rises[keys[3]], "")


def _through_init(found: CgroupEvidence, container: str) -> str:
    """LL-5: the first process is not the probe. It must be the product's init (NSpid 1), read in the container's
    cgroups, and exactly one host process inside the container, in the init's pid namespace, must carry the probe's pid.
    Empty when that holds; otherwise why not."""
    claim = f"the host's first process (NSpid {found.nspid}) is not the probe that reported pid {found.reported_pid}"
    if found.nspid != 1:
        return claim + " nor the product's init (NSpid 1)"
    if found.first_cgroup not in (container, found.probe):
        return claim + f"; the init was read in cgroup {found.first_cgroup!r}, outside the container"
    hosts = found.probe_hosts or ()
    if len(hosts) != 1:
        return claim + (f"; {len(hosts)} processes inside the container carry pid {found.reported_pid}" if hosts else
                        f"; no process inside the container carries pid {found.reported_pid}")
    if hosts[0][1] is not True:
        return claim + f"; host process {hosts[0][0]} is not in the init's pid namespace"
    return ""


def _init_in(found: CgroupEvidence, cgroup: str) -> tuple:
    """LL-5: (1,) when the probe came through the init and the init was read in `cgroup`, else ()."""
    return (1,) if found.nspid == 1 != found.reported_pid and found.first_cgroup == cgroup else ()


def _rise(found: CgroupEvidence, key: str) -> int:
    return found.after[key] - found.before[key]


def _memory(outcome: Outcome, text: str) -> CapResult:
    """S29a-1: the probe's allocating child was SIGKILLed, the container's scope (memory.max == the cap, the only limit
    on the probe's path inside the container) counted its OWN limit event (memory.events.local oom rose: a global or a
    descendant's OOM does not raise it), the probe's own cgroup counted the kill (its memory.events.local oom_kill
    rose) and the scope's usage during this load reached the cap. podman's OOMKilled flag, an exit status or any
    unreadable file prove nothing: unknown."""
    cap, cap_mib = MEMORY_CAP_BYTES, MEMORY_CAP_BYTES // MIB
    if text.startswith("done "):
        return CapResult("memory", "unenforced", f"the command allocated {MEMORY_TARGET_MIB} MiB past the "
                         f"{cap_mib} MiB cap and finished")
    found = re.fullmatch(r"killed signal=(\d+) mib=(\d+)", text)
    if not found:
        return CapResult("memory", "unknown", f"the probe did not report a killed allocation ({text!r}; OOMKilled "
                         f"{outcome.oom_killed}, exit {outcome.exit_code})")
    signal, progress = int(found.group(1)), int(found.group(2))
    if progress > cap_mib:
        return CapResult("memory", "unenforced", f"{progress} MiB were allocated past the {cap_mib} MiB cap before the kill")
    if signal != 9:
        return CapResult("memory", "unknown", f"the allocation ended by signal {signal}, not an out-of-memory SIGKILL")
    attributed, why = _identity(outcome, "memory", cap)
    if attributed is None:
        return CapResult("memory", "unknown", why + "; the kill cannot be attributed to the cap")
    evidence, side, capped = attributed
    oom_key = f"{side} memory.events.local oom"
    if side != "both" and oom_key not in evidence.before:
        return CapResult("memory", "unknown", f"{capped}'s own memory.events.local was not read")
    if tuple(evidence.after["P procs"]) != tuple(sorted((*_init_in(evidence, evidence.probe), evidence.reported_pid))):
        return CapResult("memory", "unknown", f"the probe's cgroup held {evidence.after['P procs']} at the hold, "
                         "not only the probe")
    if side == "both":
        oom, kill, why = _equal_caps(evidence)
        if why:
            return CapResult("memory", "unknown", f"the same cap on {outcome.cgroup_path} and {capped}: {why}")
    else:
        oom, kill = _rise(evidence, oom_key), _rise(evidence, "P memory.events.local oom_kill")
    if oom <= 0:
        return CapResult("memory", "unknown", f"the capped cgroup's own oom event did not rise in {capped}: "
                         "its cap caused no out-of-memory kill (a global or another cgroup's OOM)")
    if kill <= 0:
        return CapResult("memory", "unknown", f"oom_kill did not rise in the probe's cgroup {evidence.probe}")
    peak = evidence.usage_peak
    if peak is None or not evidence.usage_source:
        return CapResult("memory", "unknown", "the capped cgroup's usage during the load was not measured")
    measured = evidence.usage_cgroup or outcome.cgroup_path
    # LL-7: under the same cap on both, C and K bound exactly the same processes: either one's usage counts.
    if measured != capped and not (side == "both" and measured == outcome.cgroup_path):
        return CapResult("memory", "unknown", f"usage was measured in {measured}, not in {capped} that carries the cap")
    if peak > cap + PAGE:
        return CapResult("memory", "unenforced", f"{capped} used {peak} bytes past the cap of {cap}")
    if peak < cap - MEMORY_PEAK_SLACK:
        return CapResult("memory", "unknown", f"{capped} reached {peak} bytes ({evidence.usage_source}), "
                         f"not the cap of {cap}")
    return CapResult("memory", "enforced", f"SIGKILL after {progress} MiB; {capped} (memory.max {cap}) "
                     f"own oom +{oom}, {evidence.probe} own oom_kill +{kill}, usage {peak} bytes "
                     f"({evidence.usage_source})")


def _pids(outcome: Outcome, text: str) -> CapResult:
    """S29a-2: EAGAIN counts only when the scope (pids.max == the cap, the only limit inside the container) was at its
    cap while the children were held, the probe's cgroup held exactly the probe and the children it reported (by pid,
    not by arithmetic), as many as the cap, and the pids.events max count rose."""
    found = re.fullmatch(r"count=(\d+) error=(\w*)", text)
    if not found:
        return CapResult("pids", "unknown", f"the probe's result was not readable: {text!r}")
    count, error = int(found.group(1)), found.group(2)
    if error not in ("", "EAGAIN"):
        return CapResult("pids", "unknown", f"fork failed with {error} after {count} children")
    if error == "" or count >= PIDS_CAP:
        return CapResult("pids", "unenforced", f"{count} children were forked{' without error' if not error else ''} "
                         f"(cap {PIDS_CAP})")
    attributed, why = _identity(outcome, "pids", PIDS_CAP)
    if attributed is None:
        return CapResult("pids", "unknown", why + "; the EAGAIN cannot be attributed to the cap")
    evidence, side, capped = attributed
    # LL-6: the capped cgroup's own counter and its own pids.events.local; a kernel without pids.events.local counts
    # the refused fork in the forking cgroup (the probe's), read as P pids.events.
    events = next((key for key in (f"{side} pids.events.local max", "P pids.events max") if key in evidence.after), None)
    if f"{side} pids.current" not in evidence.after or events is None:
        return CapResult("pids", "unknown", f"{capped}'s own pids.current or pids.events was not read")
    current = evidence.after[f"{side} pids.current"]
    if current > PIDS_CAP:
        return CapResult("pids", "unenforced", f"{current} tasks ran in {capped} past the cap of {PIDS_CAP}")
    if _rise(evidence, events) <= 0:
        return CapResult("pids", "unknown", f"{events} did not rise: the cap refused no fork")
    children = evidence.children
    init_p, init_c = _init_in(evidence, evidence.probe), _init_in(evidence, outcome.cgroup_path)
    if (not children or len(set(children)) != count or evidence.reported_pid in children
            or (init_p or init_c) and 1 in children):
        return CapResult("pids", "unknown", f"the probe reported children {children} for {count} forks")
    held = tuple(sorted(evidence.after["P tasks"]))
    if held != tuple(sorted((*init_p, evidence.reported_pid, *children))):
        return CapResult("pids", "unknown", f"the probe's cgroup held {len(held)} tasks that are not exactly the probe "
                         f"and its {count} children" + (" and the init" if init_p else ""))
    # LL-5: an init in C beside the probe's cgroup takes one of the cap's tasks (C procs is exactly (1,), checked).
    tasks = len(held) + (len(init_c) if evidence.probe != outcome.cgroup_path else 0)
    if tasks != PIDS_CAP or current != PIDS_CAP:
        return CapResult("pids", "unknown", f"EAGAIN at {tasks} tasks ({current} in {capped}), cap "
                         f"{PIDS_CAP}: not stopped by the cap")
    return CapResult("pids", "enforced", f"the probe and its {count} children ({len(held)} tasks, by pid) in "
                     f"{evidence.probe}; {capped} at pids.max {PIDS_CAP}; {events} "
                     f"+{_rise(evidence, events)}")


def _disk(text: str) -> CapResult:
    """S29a-3: the folder must be a tmpfs of exactly the cap, and the writes must reach the space that was available
    before ENOSPC (zero progress proves nothing)."""
    found = re.fullmatch(r"fstype=(\S+) total=(\d+) avail=(\d+) written=(\d+) error=(\w*)", text)
    if not found:
        return CapResult("disk", "unknown", f"the probe's result was not readable: {text!r}")
    fstype, total, avail, written, error = found.group(1), *map(int, found.group(2, 3, 4)), found.group(5)
    if fstype != "tmpfs":
        return CapResult("disk", "unenforced", f"the capped folder is on {fstype}, not a tmpfs")
    if total != DISK_CAP_BYTES:
        return CapResult("disk", "unenforced", f"the tmpfs is {total} bytes, not the cap of {DISK_CAP_BYTES}")
    if error == "" or written > total:
        return CapResult("disk", "unenforced", f"{written} bytes were written without ENOSPC on a {total} byte tmpfs")
    if error != "ENOSPC":
        return CapResult("disk", "unknown", f"the write failed with {error} after {written} bytes")
    if written <= 0:
        return CapResult("disk", "unknown", f"ENOSPC with no bytes written ({avail} available): zero progress "
                         "proves no cap")
    if avail <= 0 or written < avail - PAGE:
        return CapResult("disk", "unknown", f"ENOSPC after {written} bytes with {avail} available: the writes did not "
                         "reach the available space")
    return CapResult("disk", "enforced", f"tmpfs of {total} bytes: {written} bytes written of {avail} available, "
                     "then ENOSPC")


def parse_git_version(text: str | None) -> tuple[int, int, int] | None:
    """(major, minor, patch) from `git version 2.50.1 ...`; a missing patch number reads as 0."""
    found = re.search(r"\bgit version (\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return None if not found else (int(found.group(1)), int(found.group(2)), int(found.group(3) or 0))


def git_gate(text: str | None, label: str) -> Gate:
    """GA-12: git 2.50.1 or newer. Missing, unreadable or below the floor closes the gate."""
    floor = ".".join(map(str, GIT_FLOOR))
    if text is None:
        return Gate(False, f"git is missing from the {label}; the floor is {floor}")
    version = parse_git_version(text)
    if version is None:
        return Gate(False, f"git's version in the {label} is unreadable ({text.strip()[:60]!r}); the floor is {floor}")
    if version < GIT_FLOOR:
        return Gate(False, f"git {'.'.join(map(str, version))} in the {label} is below the floor {floor}")
    return Gate(True, f"git {'.'.join(map(str, version))} in the {label} (floor {floor})")


def control_failure(cap: str, outcome: Outcome) -> str | None:
    """S29a-4: with the host reporting no limit, the start must be refused naming the cap, container removed."""
    if outcome.start != "refused":
        return (f"{cap}: the start was not refused although the host reports no {cap} limit "
                f"({outcome.start}: {outcome.detail})")
    if not any(name in outcome.detail for name in _REFUSAL_NAMES[cap]):
        return f"{cap}: the start was refused, but not for the {cap} limit: {outcome.detail}"
    if outcome.removed is not True:
        return f"{cap}: the refused container was not removed (removed: {outcome.removed})"
    return None


@dataclass
class Verdict:
    caps: list[CapResult] = field(default_factory=list)
    gates: list[Gate] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures


def cap_failure(result: CapResult, require_enforced: bool) -> str | None:
    if result.status == "setup_error":
        return f"setup error: {result.detail}"
    if result.status == "enforced":
        return None
    if result.status == "unenforced":
        return f"{result.cap}: cap NOT enforced and the start was not refused: {result.detail}"
    if result.status == "unknown":
        return f"{result.cap}: result unknown (fails closed): {result.detail}"
    if require_enforced:
        return (f"{result.cap}: start refused ({result.detail}); safe, but this run requires the cap to be "
                "enforced, not refused")
    return None


# ------------------------------------------------------------------------------------------------
# The real environment (Linux, rootless podman, the product's ContainerRuntime)
# ------------------------------------------------------------------------------------------------

CGROUP_ROOT = "/sys/fs/cgroup"


PROC_ROOT = "/proc"


def _text(path: str) -> str | None:
    try:
        return Path(path).read_text()
    except OSError:
        return None


def read_value(path: str):
    """A single-value cgroup file: its number, the word "max", or None (unreadable or not a number)."""
    text = _text(path)
    if text is None:
        return None
    text = text.strip()
    return "max" if text == "max" else int(text) if text.isdigit() else None


def read_key(path: str, key: str) -> int | None:
    """One key of a flat-keyed cgroup file (memory.events.local, pids.events); None when unreadable or absent."""
    for line in (_text(path) or "").splitlines():
        name, _, value = line.partition(" ")
        if name == key and value.strip().isdigit():
            return int(value)
    return None


def ns_pid(host_id: int) -> int | None:
    """The innermost NSpid of a host process or thread: its pid inside the container."""
    for line in (_text(f"{PROC_ROOT}/{host_id}/status") or "").splitlines():
        if line.startswith("NSpid:"):
            fields = line.split()[1:]
            return int(fields[-1]) if fields and fields[-1].isdigit() else None
    return None


def _status(host_id: int, key: str) -> list | None:
    for line in (_text(f"{PROC_ROOT}/{host_id}/status") or "").splitlines():
        if line.startswith(key + ":"):
            return line.split()[1:]
    return None


def cgroup_of(host_id: int) -> str:
    """A host process's cgroup v2 path relative to /sys/fs/cgroup ("" when unreadable or not a single v2 line)."""
    membership = (_text(f"{PROC_ROOT}/{host_id}/cgroup") or "").strip()
    return membership[3:] if membership.startswith("0::") and "\n" not in membership else ""


def pid_namespace(host_id: int) -> str | None:
    import os  # noqa: PLC0415

    try:
        return os.readlink(f"{PROC_ROOT}/{host_id}/ns/pid")
    except OSError:
        return None


def probe_hosts(first: int, reported: int, container: str) -> tuple:
    """LL-5: the host processes inside the container whose innermost NSpid is the probe's reported pid, each as (host
    pid, in the first process's pid namespace). Inside: a descendant of podman's first process, or a member of the
    container's cgroup C or of C's only child cgroup. A process elsewhere with that NSpid (the host's kthreadd is pid
    2; another container's) is never a candidate."""
    import os  # noqa: PLC0415

    try:
        hosts = [int(name) for name in os.listdir(PROC_ROOT) if name.isdigit()]
    except OSError:
        return ()
    parents = {}
    for host in hosts:
        field = _status(host, "PPid")
        parents[host] = int(field[0]) if field and field[0].isdigit() else None
    children = child_cgroups(CGROUP_ROOT.rstrip("/") + container) or ()
    inside_cgroups = {container} | ({container.rstrip("/") + "/" + children[0]} if len(children) == 1 else set())

    def descends(host):
        seen = set()
        while host is not None and host not in seen:
            seen.add(host)
            host = parents.get(host)
            if host == first:
                return True
        return False

    namespace = pid_namespace(first)
    found = []
    for host in sorted(hosts):
        if host == first or ns_pid(host) != reported:
            continue
        if descends(host) or cgroup_of(host) in inside_cgroups:
            found.append((host, namespace is not None and pid_namespace(host) == namespace))
    return tuple(found)


def members(path: str) -> tuple | None:
    """cgroup.procs / cgroup.threads mapped to pids inside the container, sorted; None if any one is unreadable."""
    text = _text(path)
    if text is None:
        return None
    found = [ns_pid(int(line)) for line in text.split() if line.isdigit()]
    return None if any(value is None for value in found) else tuple(sorted(found))


def child_cgroups(path: str) -> tuple | None:
    import os  # noqa: PLC0415

    try:
        return tuple(sorted(entry.name for entry in os.scandir(path) if entry.is_dir(follow_symlinks=False)))
    except OSError:
        return None


class CgroupWatch:
    """The host's side of a probe's handshake (see _HANDSHAKE). On "ready": the probe's identity (its reported pid and
    cgroup against the host's /proc/<first process> NSpid and cgroup), the list of files to read, the baseline
    snapshot and (memory) a memory.peak reset; then "go". While the load runs: memory.current samples of the scope. On
    the probe's signal file: the same files again, then "release"."""

    SIGNALS = {"memory": "finished", "pids": "saturated"}

    def __init__(self, cap: str, container: str, workspace: Path):
        self.cap, self.container, self.workspace = cap, container, workspace
        self.files: dict | None = None
        self.identity: dict = {}
        self.before = self.after = None
        self.peak_fd, self.sampled, self.released, self.acknowledged = None, None, False, ""

    @property
    def loading(self) -> bool:
        return self.files is not None and not self.released

    @property
    def evidence(self) -> CgroupEvidence | None:
        if not self.released:
            return None
        children = None
        if self.cap == "pids":
            text = _text(str(self.workspace / "children"))
            words = (text or "").split()
            children = tuple(int(word) for word in words) if words and all(w.isdigit() for w in words) else None
        peak, source = self.identity.get("peak"), self.identity.get("source", "")
        return CgroupEvidence(probe=self.identity.get("probe", ""), reported_pid=self.identity.get("pid"),
                              reported_cgroup=self.identity.get("cgroup"), nspid=self.identity.get("nspid"),
                              before=self.before, after=self.after, usage_peak=peak, usage_source=source,
                              children=children, probe_hosts=self.identity.get("hosts"),
                              first_cgroup=self.identity.get("first_cgroup"),
                              usage_cgroup=self.identity.get("usage_cgroup"))

    def step(self, host_pid) -> None:
        if self.released or not self.container:
            return
        if self.files is None:
            if (self.workspace / "ready").exists():
                self._baseline(host_pid)
                (self.workspace / "go").write_text("1\n")
            return
        self.sample()
        if (self.workspace / self.SIGNALS[self.cap]).exists():
            self.after = self._snapshot()
            if self.cap == "memory":
                self._read_peak()
            (self.workspace / "release").write_text("1\n")
            self.released = True

    def sample(self) -> None:
        """Memory: sample the scope's memory.current; when the probe's child has reached a new step (progress <n>),
        the sample is taken at that step's plateau and acknowledged (sampled-<n>) so the child may go on."""
        if self.cap != "memory" or not self.loading:
            return
        progress = (_text(str(self.workspace / "progress")) or "").strip()
        current = read_value(self._usage + "/memory.current")
        if isinstance(current, int):
            self.sampled = max(self.sampled or 0, current)
        if progress.isdigit() and progress != self.acknowledged and isinstance(current, int):
            (self.workspace / f"sampled-{progress}").write_text(f"{current}\n")
            self.acknowledged = progress

    @property
    def _c(self) -> str:
        return CGROUP_ROOT.rstrip("/") + self.container

    @property
    def _usage(self) -> str:
        """LL-6: memory usage is measured in the cgroup that carries the cap (C, or its child K)."""
        return CGROUP_ROOT.rstrip("/") + (self.identity.get("usage_cgroup") or self.container)

    def _baseline(self, host_pid) -> None:
        reported = dict(part.split("=", 1) for part in (_text(str(self.workspace / "ready")) or "").split()
                        if "=" in part)
        pid = reported.get("pid", "")
        self.identity = {"pid": int(pid) if pid.isdigit() else None, "cgroup": reported.get("cgroup")}
        probe = ""
        if type(host_pid) is int and host_pid > 0:
            self.identity["nspid"] = first = ns_pid(host_pid)
            probe = cgroup_of(host_pid)
            if self.identity["pid"] is not None and first != self.identity["pid"]:
                # LL-5: the product's --init is the first process; the probe is found inside the container by its pid.
                hosts = probe_hosts(host_pid, self.identity["pid"], self.container)
                self.identity.update(first_cgroup=probe or None, hosts=hosts)
                probe = cgroup_of(hosts[0][0]) if len(hosts) == 1 else ""
        self.identity["probe"] = probe
        c, p = self._c, CGROUP_ROOT.rstrip("/") + probe if probe else ""
        if self.cap == "memory":
            files = {"C memory.max": (read_value, c + "/memory.max"),
                     "P memory.max": (read_value, p + "/memory.max"),
                     "C memory.events.local oom": (read_key, c + "/memory.events.local", "oom"),
                     "P memory.events.local oom": (read_key, p + "/memory.events.local", "oom"),
                     "C memory.events.local oom_kill": (read_key, c + "/memory.events.local", "oom_kill"),
                     "P memory.events.local oom_kill": (read_key, p + "/memory.events.local", "oom_kill"),
                     "P procs": (members, p + "/cgroup.procs")}
        else:
            # Kernels before the pids.events.local change count a refused fork in the forking cgroup (the probe's);
            # newer ones count the cap's own hits in the capped cgroup's pids.events.local (LL-6: C's or K's, so
            # both are read and the judgement takes the one with the cap).
            events = ({"C pids.events.local max": (read_key, c + "/pids.events.local", "max"),
                       "P pids.events.local max": (read_key, p + "/pids.events.local", "max")}
                      if Path(c + "/pids.events.local").exists() else
                      {"P pids.events max": (read_key, p + "/pids.events", "max")})
            files = {"C pids.max": (read_value, c + "/pids.max"), "P pids.max": (read_value, p + "/pids.max"),
                     "C pids.current": (read_value, c + "/pids.current"),
                     "P pids.current": (read_value, p + "/pids.current"), **events,
                     "P tasks": (members, p + "/cgroup.threads")}
        files.update({"C cgroups": (child_cgroups, c), "C procs": (members, c + "/cgroup.procs")})
        if not p:  # no probe cgroup: every probe-side file is unreadable, so the verdict is unknown
            files = {label: ((lambda *_: None),) + spec[1:] if label.startswith("P ") else spec
                     for label, spec in files.items()}
        self.files = files
        self.before = self._snapshot()
        # LL-6: under the systemd cgroup manager crun may put the cap on C's child K (the probe's cgroup): usage is
        # then measured there. The judgement checks the layout again and refuses usage from any other cgroup.
        nested = bool(probe) and probe != self.container
        capped = nested and self.cap == "memory" and self.before.get("P memory.max") == MEMORY_CAP_BYTES
        self.identity["usage_cgroup"] = probe if capped else self.container
        if self.cap == "memory":
            # LL-7: the same cap on C and K: K's memory.peak first, C's when K has none (both bound the same processes).
            both = capped and self.before.get("C memory.max") == MEMORY_CAP_BYTES
            self._reset_peak(fallback=self.container if both else None)

    def _snapshot(self) -> dict:
        return {label: reader(*arguments) for label, (reader, *arguments) in self.files.items()}

    def _reset_peak(self, fallback: str | None = None) -> None:
        """memory.peak can be reset for one open file (kernel 6.12+): write to it and read it through the same fd at
        the hold. Older kernels refuse the write (or the file is read-only): memory.current is sampled instead."""
        import os  # noqa: PLC0415

        try:
            fd = os.open(self._usage + "/memory.peak", os.O_RDWR)
        except OSError:
            fd = None
        if fd is not None:
            try:
                os.write(fd, b"reset\n")
            except OSError:
                os.close(fd)
                fd = None
        if fd is not None:
            self.peak_fd = fd
        elif fallback is not None:
            # Move to C only when C's memory.peak resets; otherwise K's memory.current stays the sampled usage.
            kept = self.identity.get("usage_cgroup")
            self.identity["usage_cgroup"] = fallback
            self._reset_peak()
            if self.peak_fd is None:
                self.identity["usage_cgroup"] = kept

    def _read_peak(self) -> None:
        import os  # noqa: PLC0415

        if self.peak_fd is not None:
            try:
                os.lseek(self.peak_fd, 0, os.SEEK_SET)
                text = os.read(self.peak_fd, 64).decode().strip()
                if text.isdigit():
                    self.identity.update(peak=int(text), source="reset memory.peak")
            except OSError:
                pass
            finally:
                os.close(self.peak_fd)
                self.peak_fd = None
            if "source" in self.identity:
                return
        if self.sampled is not None:
            self.identity.update(peak=self.sampled, source="sampled memory.current")


REPOSITORY = Path(__file__).resolve().parents[1]
ORCHESTRATION = REPOSITORY / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"


def pinned_local_image(runner, image):
    """S20: resolve the explicitly chosen, already-local CI probe image, never pull it.

    Product child image trust comes from the reviewed S20 recipe; this helper is
    only for S29a's disposable limit probe and does not authorize a product image.
    """
    pattern = r"[^@]+@sha256:[0-9a-f]{64}"
    if re.fullmatch(pattern, image):
        return image
    result = runner(["image", "inspect", "--format=json", image], 30)
    try:
        rows = json.loads(result.stdout) if result.returncode == 0 else []
        references = rows[0]['RepoDigests']
        if not isinstance(references, list):
            raise ValueError('missing local digest')
        pinned = next(value for value in references if isinstance(value, str) and re.fullmatch(pattern, value))
    except (ValueError, IndexError, KeyError, TypeError, StopIteration) as error:
        raise RuntimeError('the local probe image has no readable exact repository digest; it was not pulled') from error
    return pinned


PROBE_RECIPE = REPOSITORY / "images" / "ci-limits" / "recipe.json"
# LL-4: the hostname the unchanged product launcher itself sets (--hostname=cocolo-contained), so the reviewed probe
# environment names what podman really reports; the probe no longer overrides the product's hostname.
PROBE_HOSTNAME = "cocolo-contained"


def admission_binding(cr, state_root):
    """LL-2 (D1735/D1738): a writable workspace is only accepted when the runtime state root is the host's admission
    authority (git_admission.require_authority). The probe is its own trusted host, so it binds its private state root
    exactly as the product host does; no product check is changed. There is no silent fallback: a runtime without
    package metadata is refused unless a test double supplies its own `admission_authority` context explicitly."""
    package = getattr(cr, "__package__", None)
    if package:
        return importlib.import_module(package + ".git_admission").admission_authority(state_root)
    supplied = getattr(cr, "admission_authority", None)
    if supplied is None:
        raise RuntimeError("the probe runtime has no package metadata: refusing to launch without the git admission authority")
    return supplied(state_root)


def unload_probe_runtime(runtime):
    """Remove only this check's isolated imports, never the product's installed package."""
    prefix = runtime.__package__
    for name in list(sys.modules):
        if name == prefix or name.startswith(prefix + "."):
            del sys.modules[name]


def reviewed_probe_runtime(folder):
    """Install the repository-reviewed probe recipe through S20's ordinary packaged-file authority.

    Copy product code unchanged, separately from the mounted workspace. No runtime policy is patched and no
    observed image metadata becomes authority. The production package/recipe are never written or reconfigured.
    """
    import importlib.util  # noqa: PLC0415
    import secrets  # noqa: PLC0415
    import shutil  # noqa: PLC0415

    name = "_cocolo_s29a_" + secrets.token_hex(8)
    target = Path(folder) / name
    shutil.copytree(ORCHESTRATION / "codex_agents", target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copyfile(PROBE_RECIPE, target / "child-image-recipe.json")
    spec = importlib.util.spec_from_file_location(name, target / "__init__.py")
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    try:
        spec.loader.exec_module(package)
        return importlib.import_module(name + ".container_runtime")
    except BaseException:
        for key in list(sys.modules):
            if key == name or key.startswith(name + "."):
                del sys.modules[key]
        raise


class RealEnv:
    def __init__(self, image: str | None):
        import tempfile  # noqa: PLC0415

        self.folder = Path(tempfile.mkdtemp(prefix="cocolo-s29a-", dir="/tmp")).resolve()
        try:
            self.cr = cr = reviewed_probe_runtime(self.folder)
            self.image = image or cr.reviewed_recipe()["output_image"]
            problems = cr.reviewed_image_problems(self.image)
            if problems:
                raise RuntimeError(f"image {self.image}: {'; '.join(problems)}")
            path = next((p for p in cr.PODMAN_PATHS if Path(p).is_file()), None)
            if path is None:
                raise RuntimeError("podman is not installed at any of " + ", ".join(cr.PODMAN_PATHS))
            self.podman_path = path
            # D1707: the copy's Podman client resolves its engine through checked_engine, which needs a recorded
            # digest (the product installer records one; the switched-off build pins none). Record this CI
            # runner's own engine in the isolated copy only; checked_digest itself is unchanged and still verifies it.
            helpers = importlib.import_module(cr.__package__ + ".installed_helpers")
            helpers.ENGINE_DIGESTS[path] = hashlib.sha256(Path(path).read_bytes()).hexdigest()

            class ProbePodman(cr.SubprocessPodman):
                def __call__(self, args, timeout):
                    if args[:1] == ["create"] and not any(str(a).startswith("--hostname=") for a in args):
                        args = ["create", "--hostname=" + PROBE_HOSTNAME, *args[1:]]
                    return super().__call__(args, timeout)

            self.runner = ProbePodman(path)
            self.host = cr.LocalHostFiles()
            self.seccomp = Path(cr.BUNDLED_SECCOMP_PATH)
            self.seccomp_sha256 = cr.BUNDLED_SECCOMP_SHA256
            cr.profile_bytes(str(self.seccomp), self.seccomp_sha256)
        except BaseException:
            self.close()
            raise

    # -- git
    def git_version(self) -> str | None:
        import subprocess  # noqa: PLC0415

        try:
            done = subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=30,
                                  stdin=subprocess.DEVNULL)
        except FileNotFoundError:
            return None
        return done.stdout if done.returncode == 0 else ""

    def image_git_version(self, image: str) -> str | None:
        done = self.runner(["run", "--rm", "--pull=never", image, "git", "--version"], 120)
        if done.returncode != 0:
            return None if "executable file" in done.stderr or "not found" in done.stderr else ""
        return done.stdout

    # -- probes
    def run_cap(self, cap: str) -> Outcome:
        cr = self.cr
        if cap == "memory":
            return self._run("memory", ("python3", "-c", MEMORY_PROBE, "/workspace", str(MEMORY_TARGET_MIB)),
                             cr.ContainerLimits(memory_bytes=MEMORY_CAP_BYTES))
        if cap == "pids":
            return self._run("pids", ("python3", "-c", PIDS_PROBE, "/workspace", str(PIDS_TARGET)),
                             cr.ContainerLimits(pids=PIDS_CAP))
        if cap == "disk":
            return self._run("disk", ("python3", "-c", DISK_PROBE, "/workspace/result.txt", "/tmp",
                                      str(DISK_TARGET_BYTES)), cr.ContainerLimits(tmpfs_bytes=DISK_CAP_BYTES))
        raise ValueError(cap)

    def run_refusal_control(self, cap: str) -> Outcome:
        """The cap is set, but the host files say there is no such limit: the start check must refuse."""
        host_files = self.cr.LocalHostFiles()
        real_read, name = host_files.read, {"memory": "memory.max", "pids": "pids.max"}[cap]

        def read(paths):
            found = real_read(paths)
            return {path: ("max\n" if path.endswith("/" + name) else value) for path, value in found.items()}

        host_files.read = read
        return self._run(cap, ("sleep", "30"), self.cr.ContainerLimits(), host_files=host_files)

    def _run(self, cap: str, command, limits, *, host_files=None) -> Outcome:
        import secrets  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        import time  # noqa: PLC0415

        cr = self.cr
        workspace_base = self.folder / "workspaces"
        workspace_base.mkdir(mode=0o700, exist_ok=True)
        state_root = self.folder / "state"
        state_root.mkdir(mode=0o700, exist_ok=True)
        admission = admission_binding(cr, state_root)  # refuses before any launch when it cannot be bound
        workspace = Path(tempfile.mkdtemp(prefix="ws-", dir=workspace_base)).resolve()
        runtime = cr.ContainerRuntime("cocolo-s29a-" + secrets.token_hex(4), name_prefix="cocolo-s29a-",
                                      runner=self.runner, host_files=host_files or self.host,
                                      workspace_base=str(workspace_base), state_root=str(state_root))
        spec = cr.ContainerSpec(run_id=f"s29a-{cap}", image=self.image, command=command, workspace=str(workspace),
                                seccomp_profile=str(self.seccomp), workspace_writable=True, limits=limits,
                                **({"seccomp_sha256": self.seccomp_sha256} if hasattr(self, "seccomp_sha256") else {}))
        name = runtime.identity(spec.run_id).name
        # D1738 LL-2: the authority is bound for the whole lifecycle per run (launch, wait, stop, cleanup), as the
        # trusted host does (project_service.serve_project holds admission_authority around the whole host run).
        with admission:
            try:
                launched = runtime.launch(spec, lambda identity: None)
                if isinstance(launched, cr.Refusal):
                    removed = self.runner(["container", "exists", name], 30).returncode == 1
                    if "image" in launched.message.lower():
                        return Outcome("setup_error", f"image {self.image}: {launched.message}", removed=removed)
                    return Outcome("refused", launched.message, removed=removed)
                container = getattr(launched, "cgroup_path", "") or ""
                result = workspace / "result.txt"
                watch = CgroupWatch(cap, container, workspace) if cap in CgroupWatch.SIGNALS else None
                deadline, state = time.monotonic() + 120, {}
                while time.monotonic() < deadline:
                    info = self.runner(["container", "inspect", name], 30)
                    rows = json.loads(info.stdout or "[]") if info.returncode == 0 else []
                    state = (rows[0].get("State") if rows else None) or {}
                    if watch is not None:
                        watch.step(state.get("Pid"))
                        # During the load: no idle sleep, sample (and acknowledge each step) every 20 ms between inspects.
                        # The probe's child waits for each acknowledgement, so the time an inspect takes loses no step.
                        for _ in range(25 if watch.loading else 0):
                            time.sleep(0.02)
                            watch.step(state.get("Pid"))
                    if state.get("Status") in ("exited", "stopped"):
                        break
                    if watch is None or not watch.loading:
                        time.sleep(0.2)
                else:
                    return Outcome("error", "the probe container did not finish within 120 s", cgroup_path=container)
                return Outcome("launched", result=result.read_text() if result.exists() else "",
                               exit_code=state.get("ExitCode"), oom_killed=state.get("OOMKilled"), cgroup_path=container,
                               cgroup=watch.evidence if watch is not None and watch.released else None)
            finally:
                runtime.stop(name, grace_seconds=0)
                self.runner(["rm", "--force", "--time=0", name], 60)
                shutil.rmtree(workspace, ignore_errors=True)

    def close(self) -> None:
        import shutil  # noqa: PLC0415

        if hasattr(self, "cr") and hasattr(self.cr, "__package__"):
            unload_probe_runtime(self.cr)
        shutil.rmtree(self.folder, ignore_errors=True)


# ------------------------------------------------------------------------------------------------
# The entry point
# ------------------------------------------------------------------------------------------------

def run_checks(env, *, require_enforced: bool, child_image: str | None = None) -> Verdict:
    verdict = Verdict()

    def guarded(label, call):
        try:
            return call()
        except Exception as error:  # fail closed: an exception is a failure, never a pass
            verdict.failures.append(f"{label}: the check raised {type(error).__name__}: {error}")
            print(f"  {label}: RAISED {type(error).__name__}: {error}")
            return None

    gate = git_gate(guarded("git", env.git_version), "Linux CI image")
    verdict.gates.append(gate)
    if child_image:
        verdict.gates.append(git_gate(guarded("child image git", lambda: env.image_git_version(child_image)),
                                      f"child image {child_image}"))
    for item in verdict.gates:
        print(f"  git: {'ok' if item.ok else 'CLOSED'}: {item.detail}")
        if not item.ok:
            verdict.failures.append("git: " + item.detail)
    for cap in ("memory", "pids", "disk"):
        outcome = guarded(cap, lambda cap=cap: env.run_cap(cap))
        if outcome is None:
            continue
        result = interpret(cap, outcome)
        verdict.caps.append(result)
        print(f"  {cap}: {result.status}: {result.detail}")
        failure = cap_failure(result, require_enforced)
        if failure:
            verdict.failures.append(failure)
        if result.status == "setup_error":
            return verdict
    for cap in ("memory", "pids"):
        outcome = guarded(cap + " refusal control", lambda cap=cap: env.run_refusal_control(cap))
        if outcome is None:
            continue
        failure = control_failure(cap, outcome)
        print(f"  {cap} refusal control: {'refused and removed' if failure is None else 'FAILED'}")
        if failure:
            verdict.failures.append(failure)
    return verdict


@contextlib.contextmanager
def private_owner_state():
    """LL-1 (D1726): the probe copy's spawn guard judges every process by the owner state folder, which a CI runner does
    not have. Build a private 0700 one in a temporary HOME for the whole run (the same pattern the tests use; never the
    account's, and no check of the product is bypassed or replaced), then restore the environment. LL-3: podman's
    XDG_DATA_HOME/XDG_CONFIG_HOME stay the account's, so its pulled image is still found."""
    import tempfile  # noqa: PLC0415

    with tempfile.TemporaryDirectory(prefix="cocolo-s29a-home-") as directory:
        home = Path(os.path.realpath(directory)) / "home"
        state = home / ".local" / "state"
        home.mkdir(mode=0o700)
        for folder in (home / ".local", state, state / "codex-agents"):
            folder.mkdir(mode=0o700)
        saved = dict(os.environ)
        # LL-3 (D1756): rootless podman finds its image store and config through these; keep the account's own.
        account = Path(os.environ.get("HOME") or Path.home())
        data = os.environ.get("XDG_DATA_HOME") or str(account / ".local" / "share")
        config = os.environ.get("XDG_CONFIG_HOME") or str(account / ".config")
        for key in ("CODEX_HOME", "XDG_STATE_HOME"):
            os.environ.pop(key, None)
        os.environ["HOME"] = str(home)
        os.environ["XDG_STATE_HOME"] = str(state)
        os.environ["XDG_DATA_HOME"] = data
        os.environ["XDG_CONFIG_HOME"] = config
        try:
            yield home
        finally:
            os.environ.clear()
            os.environ.update(saved)


def main(argv=None, *, platform: str | None = None, make_env=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", help="candidate probe image (default: the checked-in reviewed digest; never pulled here)")
    parser.add_argument("--require-enforced", action="store_true",
                        help="a refused start is safe but not a pass (the CI job sets this)")
    parser.add_argument("--child-image-git", metavar="IMAGE", help="also check git inside this image")
    parser.add_argument("--report", metavar="FILE", help="write the verdict as JSON")
    args = parser.parse_args(argv)
    platform = sys.platform if platform is None else platform
    if not platform.startswith("linux"):
        print(f"SKIPPED (not a pass): the Linux rootless-limits check needs Linux with rootless podman; this system is "
              f"{platform}. Its limits are covered by the `linux-limits` CI job.")
        if args.report:
            Path(args.report).write_text(json.dumps({"status": "skipped", "reason": f"system is {platform}"}) + "\n")
        return EXIT_SKIPPED
    print("Linux rootless-limits check (S29a)")
    env = None
    with private_owner_state():
        try:
            env = make_env() if make_env is not None else RealEnv(args.image)
            verdict = run_checks(env, require_enforced=args.require_enforced, child_image=args.child_image_git)
        except Exception as error:
            image = args.image or "the checked-in reviewed CI image"
            verdict = Verdict(failures=[f"setup error for image {image}: {type(error).__name__}: {error}"])
        finally:
            close = getattr(env, "close", None)
            if close is not None:
                close()
    status = "pass" if verdict.ok else "fail"
    for failure in verdict.failures:
        print("FAIL: " + failure)
    print(status.upper())
    if args.report:
        Path(args.report).write_text(json.dumps({
            "status": status, "require_enforced": args.require_enforced, "failures": verdict.failures,
            "caps": [asdict(row) for row in verdict.caps],
            "gates": [asdict(row) for row in verdict.gates]}, indent=1) + "\n")
    return EXIT_PASS if verdict.ok else EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
