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
import json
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

# The probe programs. Each takes the result file first and writes one line the interpreters below read.
MEMORY_PROBE = r"""
import os, sys
result, target = sys.argv[1], int(sys.argv[2])
step = min(4, target)
held = []
for number in range(step, target + 1, step):
    chunk = bytearray(step * 1024 * 1024)
    for offset in range(0, len(chunk), 4096):
        chunk[offset] = 1
    held.append(chunk)
    with open(result + ".tmp", "w") as handle:
        handle.write("mib %d\n" % number)
    os.replace(result + ".tmp", result)
with open(result + ".tmp", "w") as handle:
    handle.write("done %d\n" % target)
os.replace(result + ".tmp", result)
"""

# Optional 4th argument "hold": after writing its line the program waits (at most 30 s) for the file named by the 5th
# argument, so the host can read the cgroup's pids.current and pids.events while the children still exist.
PIDS_PROBE = r"""
import errno, os, sys, time
result, target = sys.argv[1], int(sys.argv[2])
hold, release = len(sys.argv) > 4 and sys.argv[3] == "hold", sys.argv[-1]
read_end, write_end = os.pipe()
count, error = 0, ""
while count < target:
    try:
        pid = os.fork()
    except OSError as exc:
        error = errno.errorcode.get(exc.errno, str(exc.errno))
        break
    if pid == 0:
        os.close(write_end)
        os.read(read_end, 1)  # waits until the parent exits (the pipe closes), then ends
        os._exit(0)
    count += 1
with open(result + ".tmp", "w") as handle:
    handle.write("count=%d error=%s\n" % (count, error))
os.replace(result + ".tmp", result)
if hold:
    for _ in range(300):
        if os.path.exists(release):
            break
        time.sleep(0.1)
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
class Outcome:
    """What one probe container did. start: "launched", "refused" (the runtime refused the start) or "error"."""

    start: str
    detail: str = ""
    result: str = ""
    exit_code: int | None = None
    oom_killed: bool | None = None
    removed: bool | None = None
    # Read from the capped cgroup on the host (None: not read). oom_kill: memory.events, the highest count seen while
    # the container ran; pids_current / pids_max_events: pids.current and pids.events "max" after the forks stopped.
    oom_kill_events: int | None = None
    pids_current: int | None = None
    pids_max_events: int | None = None


@dataclass(frozen=True)
class CapResult:
    cap: str
    status: str  # "enforced", "refused", "unenforced" or "unknown"
    detail: str


@dataclass(frozen=True)
class Gate:
    ok: bool
    detail: str


# What a refused start must name for each cap (the start check's own wording).
_REFUSAL_NAMES = {"memory": ("memory.max",), "pids": ("pids.max",), "disk": ("tmpfs",)}


def interpret(cap: str, outcome: Outcome) -> CapResult:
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


def _memory(outcome: Outcome, text: str) -> CapResult:
    """S29a-1: a kill proves the cap only with OOM evidence from the capped cgroup (podman's OOMKilled, or the cgroup's
    memory.events oom_kill count) and allocation progress near the cap: a SIGKILL alone proves no memory limit."""
    cap_mib = MEMORY_CAP_BYTES // MIB
    if text.startswith("done "):
        return CapResult("memory", "unenforced", f"the command allocated {MEMORY_TARGET_MIB} MiB past the "
                         f"{cap_mib} MiB cap and finished")
    evidence = outcome.oom_killed is True or (outcome.oom_kill_events or 0) > 0
    if not evidence:
        return CapResult("memory", "unknown", f"no out-of-memory evidence from the cgroup (OOMKilled "
                         f"{outcome.oom_killed}, memory.events oom_kill {outcome.oom_kill_events}, exit "
                         f"{outcome.exit_code}); a kill alone proves no memory limit")
    found = re.fullmatch(r"mib (\d+)", text)
    if not found:
        return CapResult("memory", "unknown", f"out-of-memory evidence, but no allocation progress was recorded ({text!r})")
    progress = int(found.group(1))
    if progress > cap_mib:
        return CapResult("memory", "unenforced", f"{progress} MiB were allocated past the {cap_mib} MiB cap before the kill")
    if progress < cap_mib // 2:
        return CapResult("memory", "unknown", f"killed after only {progress} MiB, far below the {cap_mib} MiB cap")
    return CapResult("memory", "enforced", f"out-of-memory kill (OOMKilled {outcome.oom_killed}, oom_kill events "
                     f"{outcome.oom_kill_events}) after {progress} MiB of a {cap_mib} MiB cap")


def _pids(outcome: Outcome, text: str) -> CapResult:
    """S29a-2: EAGAIN counts only when the cgroup was saturated at the cap (existing tasks plus the children forked
    equal the cap) and its pids.events max count rose."""
    found = re.fullmatch(r"count=(\d+) error=(\w*)", text)
    if not found:
        return CapResult("pids", "unknown", f"the probe's result was not readable: {text!r}")
    count, error = int(found.group(1)), found.group(2)
    if error not in ("", "EAGAIN"):
        return CapResult("pids", "unknown", f"fork failed with {error} after {count} children")
    if error == "":
        return CapResult("pids", "unenforced", f"{count} children were forked without error (cap {PIDS_CAP})")
    current, events = outcome.pids_current, outcome.pids_max_events
    if current is None or events is None:
        return CapResult("pids", "unknown", "the cgroup's pids.current and pids.events were not read, so the EAGAIN "
                         "cannot be attributed to the cap")
    existing = current - count
    if count < 1 or existing < 1:
        return CapResult("pids", "unknown", f"EAGAIN after {count} children with {current} tasks in the cgroup")
    if current > PIDS_CAP:
        return CapResult("pids", "unenforced", f"{current} tasks ran in the cgroup past the cap of {PIDS_CAP}")
    if current < PIDS_CAP or events < 1:
        return CapResult("pids", "unknown", f"EAGAIN at {current} tasks (cap {PIDS_CAP}), pids.events max {events}: "
                         "not stopped by the cap")
    return CapResult("pids", "enforced", f"saturated at {current} tasks ({existing} existing + {count} forked), "
                     f"pids.events max {events} (cap {PIDS_CAP})")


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
    if avail <= 0 or written < avail - 4096:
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


def read_counter(base: str, name: str, key: str | None, *, tree: bool = True) -> int | None:
    """A cgroup v2 counter from the capped cgroup `base` (a host path): the file's number, or the `key` line of a
    key/value file, summed over the cgroup and its descendants when `tree` (the limit may sit on a child). None when
    nothing could be read (the cgroup is gone, or the controller is not enabled)."""
    import os  # noqa: PLC0415

    total, found = 0, False
    folders = [folder for folder, _, _ in os.walk(base)] if tree else [base]
    for folder in folders:
        try:
            text = Path(folder, name).read_text()
        except OSError:
            continue
        values = dict(line.split(None, 1) for line in text.splitlines() if " " in line) if key else {"": text}
        try:
            total += int(values[key or ""].strip())
            found = True
        except (KeyError, ValueError):
            continue
    return total if found else None


REPOSITORY = Path(__file__).resolve().parents[1]
ORCHESTRATION = REPOSITORY / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"


class RealEnv:
    def __init__(self, image: str):
        sys.path.insert(0, str(ORCHESTRATION))
        from codex_agents import container_runtime as cr  # noqa: PLC0415

        self.cr, self.image = cr, image
        path = next((p for p in cr.PODMAN_PATHS if Path(p).is_file()), None)
        if path is None:
            raise RuntimeError("podman is not installed at any of " + ", ".join(cr.PODMAN_PATHS))
        self.podman_path = path
        self.runner = cr.SubprocessPodman(path)
        self.host = cr.LocalHostFiles()
        profile = cr.read_default_seccomp_profile(self.host)
        if isinstance(profile, cr.Refusal):
            raise RuntimeError("the host's default seccomp profile is unreadable: " + profile.message)
        import tempfile  # noqa: PLC0415

        self.folder = Path(tempfile.mkdtemp(prefix="cocolo-s29a-", dir="/tmp")).resolve()
        self.seccomp = self.folder / "seccomp.json"
        self.seccomp.write_text(json.dumps(cr.derive_seccomp_profile(profile)))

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
            return self._run("memory", ("python3", "-c", MEMORY_PROBE, "/workspace/result.txt", str(MEMORY_TARGET_MIB)),
                             cr.ContainerLimits(memory_bytes=MEMORY_CAP_BYTES))
        if cap == "pids":
            return self._run("pids", ("python3", "-c", PIDS_PROBE, "/workspace/result.txt", str(PIDS_TARGET), "hold",
                                      "/workspace/release"), cr.ContainerLimits(pids=PIDS_CAP))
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
        workspace = Path(tempfile.mkdtemp(prefix="ws-", dir=self.folder)).resolve()
        runtime = cr.ContainerRuntime("cocolo-s29a-" + secrets.token_hex(4), name_prefix="cocolo-s29a-",
                                      runner=self.runner, host_files=host_files or self.host)
        spec = cr.ContainerSpec(run_id=f"s29a-{cap}", image=self.image, command=command, workspace=str(workspace),
                                seccomp_profile=str(self.seccomp), workspace_writable=True, limits=limits)
        name = runtime.identity(spec.run_id).name
        try:
            launched = runtime.launch(spec, lambda identity: None)
            if isinstance(launched, cr.Refusal):
                removed = self.runner(["container", "exists", name], 30).returncode == 1
                return Outcome("refused", launched.message, removed=removed)
            base = getattr(launched, "cgroup_path", "") or ""
            base = CGROUP_ROOT + base if base else ""
            result = workspace / "result.txt"
            deadline, state, oom_events, pids_read = time.monotonic() + 120, {}, None, None
            while time.monotonic() < deadline:
                if base and cap == "memory":  # the count is read while the cgroup exists: it goes with the container
                    seen = read_counter(base, "memory.events", "oom_kill")
                    if seen is not None:
                        oom_events = max(oom_events or 0, seen)
                if base and cap == "pids" and pids_read is None and result.exists():
                    # Read the saturated cgroup, then release the probe (it waits so the children still exist).
                    pids_read = (read_counter(base, "pids.current", None, tree=False),
                                 read_counter(base, "pids.events", "max"))
                    (workspace / "release").write_text("1")
                info = self.runner(["container", "inspect", name], 30)
                rows = json.loads(info.stdout or "[]") if info.returncode == 0 else []
                state = (rows[0].get("State") if rows else None) or {}
                if state.get("Status") in ("exited", "stopped"):
                    break
                time.sleep(0.2)
            else:
                return Outcome("error", "the probe container did not finish within 120 s")
            return Outcome("launched", result=result.read_text() if result.exists() else "",
                           exit_code=state.get("ExitCode"), oom_killed=state.get("OOMKilled"),
                           oom_kill_events=oom_events, pids_current=pids_read[0] if pids_read else None,
                           pids_max_events=pids_read[1] if pids_read else None)
        finally:
            runtime.stop(name, grace_seconds=0)
            self.runner(["rm", "--force", "--time=0", name], 60)
            shutil.rmtree(workspace, ignore_errors=True)

    def close(self) -> None:
        import shutil  # noqa: PLC0415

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
    for cap in ("memory", "pids"):
        outcome = guarded(cap + " refusal control", lambda cap=cap: env.run_refusal_control(cap))
        if outcome is None:
            continue
        failure = control_failure(cap, outcome)
        print(f"  {cap} refusal control: {'refused and removed' if failure is None else 'FAILED'}")
        if failure:
            verdict.failures.append(failure)
    return verdict


def main(argv=None, *, platform: str | None = None, make_env=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", default="python:3.12-slim", help="the probe image (never pulled here)")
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
    env = make_env() if make_env is not None else RealEnv(args.image)
    print("Linux rootless-limits check (S29a)")
    try:
        verdict = run_checks(env, require_enforced=args.require_enforced, child_image=args.child_image_git)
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
