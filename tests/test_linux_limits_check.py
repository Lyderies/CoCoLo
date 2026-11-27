"""S29a: the Linux rootless-limits check fails when a cap is reported but not enforced.

Everything here runs on any system with fakes: no podman, no container. The real run is the `linux-limits` CI job
(scripts/linux_limits_check.py on ubuntu-24.04). The probe programs run at tiny sizes in test_linux_limits_probes.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from test_framework import requirements  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("linux_limits_check", ROOT / "scripts" / "linux_limits_check.py")
llc = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = llc
_SPEC.loader.exec_module(llc)

MIB = 1024 * 1024


def outcome(**values):
    return llc.Outcome(**{"start": "launched", **values})


def tmpfs(total, avail, written, error, fstype="tmpfs"):
    return f"fstype={fstype} total={total} avail={avail} written={written} error={error}"


ENFORCED = {
    "memory": outcome(result="mib 60", exit_code=137, oom_killed=True, oom_kill_events=1),
    "pids": outcome(result="count=30 error=EAGAIN", exit_code=0, pids_current=32, pids_max_events=3),
    "disk": outcome(result=tmpfs(8 * MIB, 8 * MIB, 8 * MIB, "ENOSPC"), exit_code=0),
}
NOT_ENFORCED = {
    "memory": outcome(result=f"done {llc.MEMORY_TARGET_MIB}", exit_code=0, oom_killed=False),
    "pids": outcome(result=f"count={llc.PIDS_TARGET} error=", exit_code=0),
    "disk": outcome(result=tmpfs(64 * MIB, 64 * MIB, llc.DISK_TARGET_BYTES, ""), exit_code=0),
}
REFUSED = {
    "memory": outcome(start="refused", detail="the container was refused and removed because its start check failed: "
                      "memory.max is max, expected 67108864"),
    "pids": outcome(start="refused", detail="the container was refused and removed because its start check failed: "
                    "pids.max is max, expected 32"),
    "disk": outcome(start="refused", detail="tmpfs size is not enforced"),
}
CONTROL_REFUSED = {
    "memory": outcome(start="refused", removed=True, detail="start check failed: memory.max is max, expected 67108864"),
    "pids": outcome(start="refused", removed=True, detail="start check failed: pids.max is max, expected 32"),
}


class FakeEnv:
    def __init__(self, caps=None, control=None, host_git="git version 2.51.0", image_git=None):
        self.caps = dict(ENFORCED if caps is None else caps)
        self.control = dict(CONTROL_REFUSED if control is None else control)
        self.host_git, self.image_git = host_git, image_git
        self.calls = []

    def git_version(self):
        return self.host_git

    def image_git_version(self, image):
        self.calls.append(("image_git", image))
        return self.image_git

    def run_cap(self, cap):
        self.calls.append(("cap", cap))
        return self.caps[cap]

    def run_refusal_control(self, cap):
        self.calls.append(("control", cap))
        return self.control[cap]


def run_main(env, *argv, platform="linux"):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), tempfile.TemporaryDirectory() as folder:
        report = Path(folder, "report.json")
        code = llc.main([*argv, "--report", str(report)], platform=platform, make_env=lambda: env)
        data = json.loads(report.read_text()) if report.exists() else None
    return code, out.getvalue(), data


class CapInterpretationTests(unittest.TestCase):
    @requirements("S29a-1")
    def test_S29a_1_memory_killed_past_the_cap_is_enforced(self):
        self.assertEqual("enforced", llc.interpret("memory", ENFORCED["memory"]).status)
        # The cgroup's own memory.events count is evidence too, with or without podman's OOMKilled flag.
        by_events = outcome(result="mib 48", exit_code=137, oom_killed=False, oom_kill_events=1)
        self.assertEqual("enforced", llc.interpret("memory", by_events).status)

    @requirements("S29a-1")
    def test_S29a_1_memory_cap_reported_but_not_enforced_is_unenforced(self):
        result = llc.interpret("memory", NOT_ENFORCED["memory"])
        self.assertEqual("unenforced", result.status)

    @requirements("S29a-1")
    def test_S29a_1_memory_start_refused_for_memory_is_refused_and_for_anything_else_unknown(self):
        self.assertEqual("refused", llc.interpret("memory", REFUSED["memory"]).status)
        self.assertEqual("unknown", llc.interpret("memory", outcome(start="refused", detail="image is not present")).status)
        self.assertEqual("unknown", llc.interpret("memory", outcome(start="error", detail="podman is missing")).status)
        self.assertEqual("unknown", llc.interpret("memory", outcome(result="", exit_code=1)).status)

    @requirements("S29a-2")
    def test_S29a_2_pids_eagain_below_the_cap_is_enforced(self):
        self.assertEqual("enforced", llc.interpret("pids", ENFORCED["pids"]).status)

    @requirements("S29a-2")
    def test_S29a_2_pids_forks_past_the_cap_are_unenforced(self):
        self.assertEqual("unenforced", llc.interpret("pids", NOT_ENFORCED["pids"]).status)
        self.assertEqual("unenforced", llc.interpret("pids", outcome(result=f"count={llc.PIDS_CAP + 40} error=EAGAIN", pids_current=llc.PIDS_CAP + 41, pids_max_events=1)).status)

    @requirements("S29a-2")
    def test_S29a_2_pids_refusal_and_unreadable_results(self):
        self.assertEqual("refused", llc.interpret("pids", REFUSED["pids"]).status)
        self.assertEqual("unknown", llc.interpret("pids", outcome(result="count=3 error=ENOMEM")).status)
        self.assertEqual("unknown", llc.interpret("pids", outcome(result="garbage")).status)

    @requirements("S29a-3")
    def test_S29a_3_disk_enospc_within_the_cap_is_enforced(self):
        self.assertEqual("enforced", llc.interpret("disk", ENFORCED["disk"]).status)

    @requirements("S29a-3")
    def test_S29a_3_disk_writes_past_the_cap_are_unenforced(self):
        self.assertEqual("unenforced", llc.interpret("disk", NOT_ENFORCED["disk"]).status)
        past = outcome(result=tmpfs(9 * MIB, 9 * MIB, 9 * MIB, "ENOSPC"))
        self.assertEqual("unenforced", llc.interpret("disk", past).status)


    @requirements("S29a-1")
    def test_S29a_1_memory_needs_progress_near_the_cap(self):
        base = dict(exit_code=137, oom_killed=True, oom_kill_events=1)
        self.assertEqual("unknown", llc.interpret("memory", outcome(result="mib 4", **base)).status)
        self.assertEqual("unknown", llc.interpret("memory", outcome(result="", **base)).status)
        self.assertEqual("unenforced", llc.interpret("memory", outcome(result="mib 200", **base)).status)
        self.assertEqual("unknown", llc.interpret("memory", outcome(result="mib 60", exit_code=137,
                                                                     oom_killed=None, oom_kill_events=0)).status)

    @requirements("S29a-2")
    def test_S29a_2_pids_must_saturate_at_the_cap_counting_existing_tasks_and_raise_pids_events(self):
        result = "count=30 error=EAGAIN"
        cases = {  # (pids.current, pids.events max) -> status
            (32, 1): "enforced",       # 2 existing tasks + 30 forked = the cap
            (31, 1): "unknown",        # stopped below the cap: something else refused the fork
            (32, 0): "unknown",        # at the cap but the cgroup never counted a max event
            (35, 1): "unenforced",     # more tasks than the cap
            (30, 1): "unknown",        # no existing task at all: not this cgroup's accounting
        }
        for (current, events), status in cases.items():
            with self.subTest(current=current, events=events):
                found = outcome(result=result, pids_current=current, pids_max_events=events)
                self.assertEqual(status, llc.interpret("pids", found).status, (current, events))
        self.assertEqual("unknown", llc.interpret("pids", outcome(result=result)).status)

    @requirements("S29a-3")
    def test_S29a_3_disk_needs_a_tmpfs_of_the_cap_size_and_writes_reaching_the_available_space(self):
        cases = {
            tmpfs(8 * MIB, 8 * MIB, 8 * MIB, "ENOSPC"): "enforced",
            tmpfs(8 * MIB, 8 * MIB - 4096, 8 * MIB - 4096, "ENOSPC"): "enforced",
            tmpfs(8 * MIB, 8 * MIB, 0, "ENOSPC"): "unknown",
            tmpfs(8 * MIB, 8 * MIB, 1 * MIB, "ENOSPC"): "unknown",
            tmpfs(8 * MIB, 8 * MIB, 8 * MIB, "ENOSPC", fstype="overlay"): "unenforced",
            tmpfs(8 * MIB, 8 * MIB, 8 * MIB, "ENOSPC", fstype="unknown"): "unenforced",
            tmpfs(16 * MIB, 16 * MIB, 16 * MIB, "ENOSPC"): "unenforced",
            tmpfs(8 * MIB, 8 * MIB, 8 * MIB, ""): "unenforced",
            tmpfs(8 * MIB, 0, 0, "ENOSPC"): "unknown",
        }
        for text, status in cases.items():
            with self.subTest(text=text):
                self.assertEqual(status, llc.interpret("disk", outcome(result=text)).status, text)

    @requirements("S29a-3")
    def test_S29a_3_disk_other_errors_and_refusals(self):
        self.assertEqual("unknown", llc.interpret("disk", outcome(result=tmpfs(8 * MIB, 8 * MIB, 10, "EIO"))).status)
        self.assertEqual("unknown", llc.interpret("disk", outcome(result="")).status)
        self.assertEqual("refused", llc.interpret("disk", REFUSED["disk"]).status)


class GitGateTests(unittest.TestCase):
    @requirements("S29a-5")
    def test_S29a_5_the_floor_is_2_50_1(self):
        self.assertEqual((2, 50, 1), llc.GIT_FLOOR)

    @requirements("S29a-5")
    def test_S29a_5_equal_and_above_pass(self):
        for text in ("git version 2.50.1", "git version 2.50.1\n", "git version 2.51.0", "git version 2.50.2",
                     "git version 3.0.0", "git version 2.50.1.windows.1", "git version 2.50.1 (Apple Git-155)"):
            with self.subTest(text=text):
                self.assertTrue(llc.git_gate(text, "CI image").ok, text)

    @requirements("S29a-5")
    def test_S29a_5_below_the_floor_closes_the_gate(self):
        for text in ("git version 2.50.0", "git version 2.49.9", "git version 2.39.5 (Apple Git-154)",
                     "git version 1.99.9", "git version 2.50"):
            with self.subTest(text=text):
                gate = llc.git_gate(text, "CI image")
                self.assertFalse(gate.ok, text)
                self.assertIn("2.50.1", gate.detail)

    @requirements("S29a-5")
    def test_S29a_5_missing_or_unreadable_closes_the_gate(self):
        for text in (None, "", "   ", "git version", "not git", "git version two.fifty.one"):
            with self.subTest(text=text):
                self.assertFalse(llc.git_gate(text, "CI image").ok)
        self.assertIn("missing", llc.git_gate(None, "CI image").detail)
        self.assertIn("unreadable", llc.git_gate("not git", "CI image").detail)


class VerdictTests(unittest.TestCase):
    @requirements("S29a-6")
    def test_S29a_6_everything_enforced_passes(self):
        code, text, report = run_main(FakeEnv(), "--require-enforced")
        self.assertEqual(0, code, text)
        self.assertEqual("pass", report["status"])
        self.assertEqual([], report["failures"])
        self.assertEqual({"memory", "pids", "disk"}, {row["cap"] for row in report["caps"]})

    @requirements("S29a-1", "S29a-2", "S29a-3", "S29a-6")
    def test_S29a_6_each_cap_reported_but_not_enforced_fails(self):
        for cap in ("memory", "pids", "disk"):
            with self.subTest(cap=cap):
                env = FakeEnv(caps={**ENFORCED, cap: NOT_ENFORCED[cap]})
                for flags in ((), ("--require-enforced",)):
                    code, text, report = run_main(env, *flags)
                    self.assertEqual(1, code, text)
                    self.assertEqual("fail", report["status"])
                    self.assertTrue(any(cap in failure and "NOT enforced" in failure for failure in report["failures"]),
                                    report["failures"])

    @requirements("S29a-6")
    def test_S29a_6_a_refused_start_is_safe_but_not_a_pass_under_require_enforced(self):
        env = FakeEnv(caps={**ENFORCED, "memory": REFUSED["memory"]})
        code, text, report = run_main(env)
        self.assertEqual(0, code, text)
        self.assertEqual("refused", {row["cap"]: row["status"] for row in report["caps"]}["memory"])
        code, text, report = run_main(env, "--require-enforced")
        self.assertEqual(1, code, text)
        self.assertTrue(any("memory" in failure and "refused" in failure for failure in report["failures"]))

    @requirements("S29a-6")
    def test_S29a_6_an_unknown_result_fails_closed(self):
        env = FakeEnv(caps={**ENFORCED, "pids": outcome(result="", exit_code=None)})
        for flags in ((), ("--require-enforced",)):
            code, text, report = run_main(env, *flags)
            self.assertEqual(1, code, text)
            self.assertTrue(any("pids" in failure and "unknown" in failure for failure in report["failures"]))

    @requirements("S29a-6")
    def test_S29a_6_a_probe_that_raises_fails_the_check_never_passes_it(self):
        class Raising(FakeEnv):
            def run_cap(self, cap):
                raise RuntimeError("podman exploded")

        code, text, report = run_main(Raising(), "--require-enforced")
        self.assertEqual(1, code, text)
        self.assertEqual("fail", report["status"])
        self.assertIn("podman exploded", text)

    @requirements("S29a-4")
    def test_S29a_4_an_unenforceable_cap_that_does_not_refuse_the_start_fails(self):
        for cap in ("memory", "pids"):
            with self.subTest(cap=cap):
                launched = outcome(start="launched", removed=None)
                env = FakeEnv(control={**CONTROL_REFUSED, cap: launched})
                code, text, report = run_main(env, "--require-enforced")
                self.assertEqual(1, code, text)
                self.assertTrue(any(cap in failure and "not refused" in failure for failure in report["failures"]),
                                report["failures"])

    @requirements("S29a-4")
    def test_S29a_4_a_refused_start_must_name_the_cap_and_remove_the_container(self):
        other = outcome(start="refused", removed=True, detail="image is not present")
        left = outcome(start="refused", removed=False, detail="start check failed: memory.max is max, expected 1")
        for control in ({**CONTROL_REFUSED, "memory": other}, {**CONTROL_REFUSED, "memory": left}):
            code, text, report = run_main(FakeEnv(control=control), "--require-enforced")
            self.assertEqual(1, code, text)
            self.assertTrue(any("memory" in failure for failure in report["failures"]), report["failures"])

    @requirements("S29a-5", "S29a-6")
    def test_S29a_5_git_below_the_floor_or_missing_fails_the_check(self):
        for git in ("git version 2.49.0", None, "nonsense"):
            with self.subTest(git=git):
                code, text, report = run_main(FakeEnv(host_git=git), "--require-enforced")
                self.assertEqual(1, code, text)
                self.assertTrue(any("git" in failure for failure in report["failures"]), report["failures"])

    @requirements("S29a-5")
    def test_S29a_5_a_child_image_is_checked_only_when_named_and_fails_below_the_floor(self):
        env = FakeEnv(image_git="git version 2.40.0")
        code, text, report = run_main(env, "--require-enforced")
        self.assertEqual(0, code, text)
        self.assertNotIn(("image_git", "child:1"), env.calls)
        code, text, report = run_main(env, "--require-enforced", "--child-image-git", "child:1")
        self.assertEqual(1, code, text)
        self.assertIn(("image_git", "child:1"), env.calls)
        code, text, report = run_main(FakeEnv(image_git="git version 2.50.1"), "--require-enforced",
                                      "--child-image-git", "child:1")
        self.assertEqual(0, code, text)
        code, text, report = run_main(FakeEnv(image_git=None), "--require-enforced", "--child-image-git", "child:1")
        self.assertEqual(1, code, text)

    @requirements("S29a-7")
    def test_S29a_7_a_system_other_than_linux_is_skipped_with_a_reason_and_never_a_pass(self):
        def no_env():
            raise AssertionError("the environment must not be built on a system other than Linux")

        for platform in ("darwin", "win32"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = llc.main(["--require-enforced"], platform=platform, make_env=no_env)
            self.assertEqual(3, code)
            self.assertNotEqual(0, code)
            self.assertIn("SKIPPED", out.getvalue())
            self.assertIn("Linux", out.getvalue())
            self.assertNotIn("PASS", out.getvalue())


class ReviewRound2FalsePassTests(unittest.TestCase):
    """Codex review of c8852461: three results that passed with no proof the cap was what stopped the command."""

    @requirements("S29a-1")
    def test_S29a_1_sigkill_without_oom_evidence_is_not_a_memory_pass(self):
        for result in ("mib 8", "", "mib 56"):
            with self.subTest(result=result):
                found = outcome(result=result, exit_code=137, oom_killed=False)
                self.assertNotEqual("enforced", llc.interpret("memory", found).status)
                code, text, report = run_main(FakeEnv(caps={**ENFORCED, "memory": found}), "--require-enforced")
                self.assertEqual(1, code, text)

    @requirements("S29a-2")
    def test_S29a_2_eagain_with_no_children_is_not_a_pids_pass(self):
        found = outcome(result="count=0 error=EAGAIN", exit_code=0)
        self.assertNotEqual("enforced", llc.interpret("pids", found).status)
        code, text, report = run_main(FakeEnv(caps={**ENFORCED, "pids": found}), "--require-enforced")
        self.assertEqual(1, code, text)

    @requirements("S29a-3")
    def test_S29a_3_enospc_with_no_bytes_written_is_not_a_disk_pass(self):
        found = outcome(result="written=0 error=ENOSPC", exit_code=0)
        self.assertNotEqual("enforced", llc.interpret("disk", found).status)
        code, text, report = run_main(FakeEnv(caps={**ENFORCED, "disk": found}), "--require-enforced")
        self.assertEqual(1, code, text)


class FakeRuntimeModule:
    """Stands in for the product's container_runtime module so RealEnv's own logic runs without podman."""

    class ContainerLimits:
        def __init__(self, **values):
            self.values = values

    class ContainerSpec:
        def __init__(self, **values):
            self.__dict__.update(values)

    class Refusal:
        def __init__(self, message):
            self.message = message

    class LocalHostFiles:
        def read(self, paths):
            return {path: "123\n" for path in paths}

    def __init__(self, refuse=None, state=None, result=None):
        module = self
        self.stopped, self.specs, self.hosts = [], [], []
        self.refuse, self.state, self.result = refuse, state, result
        self.cgroup_path = ""

        class ContainerRuntime:
            def __init__(self, project, *, name_prefix, runner, host_files):
                module.hosts.append(host_files)

            def identity(self, run_id):
                return types.SimpleNamespace(name="cocolo-s29a-" + run_id)

            def launch(self, spec, record):
                module.specs.append(spec)
                module.workspace = spec.workspace
                if module.refuse is not None:
                    return module.Refusal(module.refuse)
                if module.result is not None:
                    Path(spec.workspace, "result.txt").write_text(module.result)
                return types.SimpleNamespace(cgroup_path=module.cgroup_path)

            def stop(self, name, grace_seconds):
                module.stopped.append(name)

        self.ContainerRuntime = ContainerRuntime


class FakeRunner:
    def __init__(self, state):
        self.state, self.calls, self.on_inspect = state, [], None

    def __call__(self, args, timeout):
        self.calls.append(list(args))
        if args[:2] == ["container", "exists"]:
            return types.SimpleNamespace(returncode=1, stdout="", stderr="")
        if args[:2] == ["container", "inspect"]:
            if self.on_inspect:
                self.on_inspect()
            return types.SimpleNamespace(returncode=0, stdout=json.dumps([{"State": self.state}]), stderr="")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")


class RealEnvLogicTests(unittest.TestCase):
    """RealEnv's own steps (limits per cap, refusal, waiting, reading the result, cleanup) against a fake runtime."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def env(self, cr, state=None):
        env = object.__new__(llc.RealEnv)
        env.cr, env.image, env.folder, env.seccomp = cr, "img:1", self.folder, self.folder / "seccomp.json"
        env.runner, env.host = FakeRunner(state or {}), cr.LocalHostFiles()
        return env

    @requirements("S29a-1", "S29a-2", "S29a-3")
    def test_S29a_1_each_probe_sets_its_own_cap_and_a_finished_container_is_read_then_removed(self):
        for cap, expected in (("memory", {"memory_bytes": llc.MEMORY_CAP_BYTES}), ("pids", {"pids": llc.PIDS_CAP}),
                              ("disk", {"tmpfs_bytes": llc.DISK_CAP_BYTES})):
            with self.subTest(cap=cap):
                cr = FakeRuntimeModule(state={}, result="mib 8\n")
                env = self.env(cr, {"Status": "exited", "ExitCode": 137, "OOMKilled": True})
                result = env.run_cap(cap)
                self.assertEqual(expected, cr.specs[0].limits.values)
                self.assertEqual(("launched", "mib 8\n", 137, True), (result.start, result.result, result.exit_code,
                                                                       result.oom_killed))
                self.assertEqual([f"cocolo-s29a-s29a-{cap}"], cr.stopped)
                self.assertIn(["rm", "--force", "--time=0", f"cocolo-s29a-s29a-{cap}"], env.runner.calls)
                self.assertFalse(Path(cr.specs[0].workspace).exists())
                self.assertTrue(cr.specs[0].workspace_writable)

    @requirements("S29a-1")
    def test_S29a_1_the_memory_probe_reads_the_capped_cgroups_oom_kill_count_while_it_runs(self):
        cgroup = self.folder / "sys" / "machine.slice" / "scope"
        (cgroup / "container").mkdir(parents=True)
        (cgroup / "container" / "memory.events").write_text("low 0\nhigh 0\nmax 9\noom 1\noom_kill 1\n")
        cr = FakeRuntimeModule(result="mib 60\n")
        cr.cgroup_path = "/machine.slice/scope"
        env = self.env(cr, {"Status": "exited", "ExitCode": 137, "OOMKilled": False})
        with mock.patch.object(llc, "CGROUP_ROOT", str(self.folder / "sys")):
            result = env.run_cap("memory")
        self.assertEqual((1, False), (result.oom_kill_events, result.oom_killed))
        self.assertEqual("enforced", llc.interpret("memory", result).status)

    @requirements("S29a-2")
    def test_S29a_2_the_pids_probe_is_released_only_after_the_cgroup_was_read_at_saturation(self):
        cgroup = self.folder / "sys" / "scope"
        cgroup.mkdir(parents=True)
        (cgroup / "pids.current").write_text("32\n")
        (cgroup / "pids.events").write_text("max 4\n")
        cr = FakeRuntimeModule(result="count=30 error=EAGAIN\n")
        cr.cgroup_path = "/scope"
        env = self.env(cr, {"Status": "exited", "ExitCode": 0})
        released = []
        env.runner.on_inspect = lambda: released.append(Path(cr.workspace, "release").exists())
        with mock.patch.object(llc, "CGROUP_ROOT", str(self.folder / "sys")):
            result = env.run_cap("pids")
        self.assertEqual((32, 4), (result.pids_current, result.pids_max_events))
        self.assertEqual([True], released)
        self.assertEqual("enforced", llc.interpret("pids", result).status)
        self.assertEqual("hold", cr.specs[0].command[5])

    @requirements("S29a-2")
    def test_S29a_2_read_counter_sums_the_tree_and_reports_nothing_when_unreadable(self):
        (self.folder / "a" / "b").mkdir(parents=True)
        (self.folder / "a" / "pids.events").write_text("max 1\n")
        (self.folder / "a" / "b" / "pids.events").write_text("max 2\n")
        (self.folder / "a" / "pids.current").write_text("7\n")
        self.assertEqual(3, llc.read_counter(str(self.folder / "a"), "pids.events", "max"))
        self.assertEqual(7, llc.read_counter(str(self.folder / "a"), "pids.current", None, tree=False))
        self.assertIsNone(llc.read_counter(str(self.folder / "a"), "memory.events", "oom_kill"))
        self.assertIsNone(llc.read_counter(str(self.folder / "gone"), "pids.events", "max"))

    @requirements("S29a-4")
    def test_S29a_4_a_refused_start_is_reported_with_its_message_and_whether_the_container_is_gone(self):
        cr = FakeRuntimeModule(refuse="start check failed: memory.max is max, expected 1")
        env = self.env(cr)
        result = env.run_cap("memory")
        self.assertEqual(("refused", True), (result.start, result.removed))
        self.assertIn("memory.max", result.detail)
        self.assertEqual(["cocolo-s29a-s29a-memory"], cr.stopped)

    @requirements("S29a-4")
    def test_S29a_4_the_refusal_control_makes_the_host_report_no_limit_for_that_cap_only(self):
        cr = FakeRuntimeModule(refuse="refused")
        env = self.env(cr)
        env.run_refusal_control("memory")
        lying = cr.hosts[0]
        read = lying.read(["/sys/fs/cgroup/x/memory.max", "/sys/fs/cgroup/x/pids.max", "/proc/1/status"])
        self.assertEqual("max\n", read["/sys/fs/cgroup/x/memory.max"])
        self.assertEqual("123\n", read["/sys/fs/cgroup/x/pids.max"])
        self.assertEqual("123\n", read["/proc/1/status"])
        env.run_refusal_control("pids")
        read = cr.hosts[1].read(["/sys/fs/cgroup/x/memory.max", "/sys/fs/cgroup/x/pids.max"])
        self.assertEqual(["123\n", "max\n"], [read["/sys/fs/cgroup/x/memory.max"], read["/sys/fs/cgroup/x/pids.max"]])

    @requirements("S29a-6")
    def test_S29a_6_a_container_that_never_finishes_is_an_error_not_a_pass(self):
        cr = FakeRuntimeModule()
        env = self.env(cr, {"Status": "running"})
        clock = iter([0.0, 1.0, 500.0])
        with mock.patch("time.monotonic", lambda: next(clock)), mock.patch("time.sleep", lambda seconds: None):
            result = env.run_cap("memory")
        self.assertEqual("error", result.start)
        self.assertEqual("unknown", llc.interpret("memory", result).status)
        self.assertEqual(["cocolo-s29a-s29a-memory"], cr.stopped)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
        body = self.text.split("\njobs:\n", 1)[1]
        self.jobs = {m.group(1): m.group(2)
                     for m in re.finditer(r"^  ([a-z0-9-]+):\n((?:    .*\n|\n)*)", body, re.M)}

    @requirements("S29a-8")
    def test_S29a_8_the_linux_limits_job_runs_the_check_on_ubuntu_24_04_with_rootless_podman(self):
        job = self.jobs["linux-limits"]
        self.assertRegex(job, r"\n    runs-on: ubuntu-24\.04\n")
        self.assertIn("podman", job)
        self.assertIn("scripts/linux_limits_check.py", job)
        self.assertIn("--require-enforced", job)
        self.assertIn("git --version", job)
        self.assertNotIn("sudo podman", job)  # rootless: podman never runs as root
        self.assertNotIn("continue-on-error", job)

    @requirements("S29a-8")
    def test_S29a_8_existing_job_names_are_unchanged_and_the_new_job_is_not_required_yet(self):
        expected = {"checks", "unit", "integration", "full", "release-replay", "integration-budget", "pr-e2e",
                    "lifecycle-e2e", "requirements", "assertion-diff"}
        self.assertEqual(expected | {"linux-limits"}, set(self.jobs))
        for name in expected - {"requirements"}:
            self.assertNotIn("linux-limits", self.jobs[name], name)
        needs = re.search(r"(?m)^    needs: \[([^\]]*)\]", self.jobs["requirements"]).group(1)
        self.assertNotIn("linux-limits", needs)
        self.assertEqual("[unit, integration, full, pr-e2e]", f"[{needs}]")
        # The required checks (ruleset) are named by job, and the matrix names stay as they were.
        self.assertIn("os: [ubuntu-latest, macos-latest]", self.jobs["unit"])
        self.assertIn("shard: [1, 2, 3, 4, 5, 6]", self.jobs["integration"])


if __name__ == "__main__":
    unittest.main()
