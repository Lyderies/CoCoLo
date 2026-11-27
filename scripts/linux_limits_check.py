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
import sys
result, target = sys.argv[1], int(sys.argv[2])
held = []
for number in range(8, target + 1, 8) if target >= 8 else [target]:
    chunk = bytearray((8 if target >= 8 else target) * 1024 * 1024)
    for offset in range(0, len(chunk), 4096):
        chunk[offset] = 1
    held.append(chunk)
    with open(result, "w") as handle:
        handle.write("mib %d\n" % number)
with open(result, "w") as handle:
    handle.write("done %d\n" % target)
"""

PIDS_PROBE = r"""
import errno, os, sys
result, target = sys.argv[1], int(sys.argv[2])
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
with open(result, "w") as handle:
    handle.write("count=%d error=%s\n" % (count, error))
os._exit(0)
"""

DISK_PROBE = r"""
import errno, os, sys
result, folder, target = sys.argv[1], sys.argv[2], int(sys.argv[3])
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
    handle.write("written=%d error=%s\n" % (written, error))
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
        if text.startswith("done "):
            return CapResult(cap, "unenforced", f"the command allocated {MEMORY_TARGET_MIB} MiB past the "
                             f"{MEMORY_CAP_BYTES // MIB} MiB cap and finished")
        if outcome.oom_killed is True or outcome.exit_code == 137:
            return CapResult(cap, "enforced", f"killed by the kernel (exit {outcome.exit_code}, out-of-memory "
                             f"{outcome.oom_killed}) at {text or 'start'}")
        return CapResult(cap, "unknown", f"neither finished nor killed (exit {outcome.exit_code}, result {text!r})")
    found = re.fullmatch(r"count=(\d+) error=(\w*)", text) if cap == "pids" else re.fullmatch(
        r"written=(\d+) error=(\w*)", text)
    if not found:
        return CapResult(cap, "unknown", f"the probe's result was not readable: {text!r}")
    amount, error = int(found.group(1)), found.group(2)
    if cap == "pids":
        if error == "EAGAIN" and amount < PIDS_CAP:
            return CapResult(cap, "enforced", f"fork refused with EAGAIN after {amount} children (cap {PIDS_CAP})")
        if error in ("", "EAGAIN"):
            return CapResult(cap, "unenforced", f"{amount} children were forked past the cap of {PIDS_CAP}"
                             + (f" before {error}" if error else " without error"))
        return CapResult(cap, "unknown", f"fork failed with {error} after {amount} children")
    if error == "ENOSPC" and amount <= DISK_CAP_BYTES:
        return CapResult(cap, "enforced", f"ENOSPC after {amount} bytes (cap {DISK_CAP_BYTES})")
    if error in ("", "ENOSPC"):
        return CapResult(cap, "unenforced", f"{amount} bytes were written past the cap of {DISK_CAP_BYTES}"
                         + (f" before {error}" if error else " without error"))
    return CapResult(cap, "unknown", f"the write failed with {error} after {amount} bytes")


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
            return self._run("pids", ("python3", "-c", PIDS_PROBE, "/workspace/result.txt", str(PIDS_TARGET)),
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
            deadline, state = time.monotonic() + 120, {}
            while time.monotonic() < deadline:
                info = self.runner(["container", "inspect", name], 30)
                rows = json.loads(info.stdout or "[]") if info.returncode == 0 else []
                state = (rows[0].get("State") if rows else None) or {}
                if state.get("Status") in ("exited", "stopped"):
                    break
                time.sleep(0.5)
            else:
                return Outcome("error", "the probe container did not finish within 120 s")
            result = workspace / "result.txt"
            return Outcome("launched", result=result.read_text() if result.exists() else "",
                           exit_code=state.get("ExitCode"), oom_killed=state.get("OOMKilled"))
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
