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


# The container's own cgroup as podman reports it (State.CgroupPath) and crun's leaf below it.
CONTAINER = "/user.slice/user-1001.slice/user-session.slice/libpod-0123abcd.scope"


def memory_evidence(**changes):
    """What the host reads from the capped cgroup around an out-of-memory kill caused by the cap."""
    values = dict(path=CONTAINER, limit=llc.MEMORY_CAP_BYTES, before={"max": 0, "oom": 0, "oom_kill": 0},
                  after={"max": 14, "oom": 1, "oom_kill": 1}, usage_peak=llc.MEMORY_CAP_BYTES)
    return llc.CgroupEvidence(**{**values, **changes})


def pids_evidence(**changes):
    """What the host reads from the capped cgroup before the forks and while the children are held."""
    values = dict(path=CONTAINER, limit=llc.PIDS_CAP, before={"max": 0}, after={"max": 3}, tasks_before=1,
                  tasks_saturated=llc.PIDS_CAP)
    return llc.CgroupEvidence(**{**values, **changes})


def memory_outcome(result="killed signal=9 mib=56", **changes):
    return outcome(result=result, exit_code=0, oom_killed=False, cgroup_path=CONTAINER,
                   cgroup=memory_evidence(**changes))


def pids_outcome(result="count=31 error=EAGAIN", **changes):
    return outcome(result=result, exit_code=0, cgroup_path=CONTAINER, cgroup=pids_evidence(**changes))


ENFORCED = {
    "memory": memory_outcome(),
    "pids": pids_outcome(),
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
        # The capped cgroup's own memory.events is the evidence, with or without podman's OOMKilled flag (the probe's
        # allocating child is killed, not the container's first process); OOMKilled alone is not.
        by_events = memory_outcome(result="killed signal=9 mib=48")
        self.assertEqual("enforced", llc.interpret("memory", by_events).status)
        flag_only = outcome(result="killed signal=9 mib=48", exit_code=137, oom_killed=True, cgroup_path=CONTAINER)
        self.assertEqual("unknown", llc.interpret("memory", flag_only).status)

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
        self.assertEqual("unenforced", llc.interpret("pids", pids_outcome(result=f"count={llc.PIDS_CAP + 40} error=EAGAIN", tasks_saturated=llc.PIDS_CAP + 41)).status)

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
        # Round 3: "near the cap" is the capped cgroup's measured usage (memory.peak), not the probe's own progress
        # count (interpreter and page-cache charges make a legitimate kill below half the target possible).
        self.assertEqual("enforced", llc.interpret("memory", memory_outcome(result="killed signal=9 mib=4")).status)
        self.assertEqual("unknown", llc.interpret("memory", memory_outcome(result="")).status)
        self.assertEqual("unenforced", llc.interpret("memory", memory_outcome(result="killed signal=9 mib=200")).status)
        self.assertEqual("unknown", llc.interpret("memory", memory_outcome(after={"max": 0, "oom": 0,
                                                                                  "oom_kill": 0})).status)
        self.assertEqual("unknown", llc.interpret("memory", memory_outcome(usage_peak=8 * MIB)).status)

    @requirements("S29a-2")
    def test_S29a_2_pids_must_saturate_at_the_cap_counting_existing_tasks_and_raise_pids_events(self):
        result = "count=30 error=EAGAIN"
        cases = {  # (pids.current at saturation, pids.events max rise, pids.current before the forks) -> status
            (32, 1, 2): "enforced",       # 2 existing tasks + 30 forked = the cap
            (31, 1, 1): "unknown",        # stopped below the cap: something else refused the fork
            (32, 0, 2): "unknown",        # at the cap but the cgroup never counted a max event
            (35, 1, 5): "unenforced",     # more tasks than the cap
            (30, 1, 0): "unknown",        # no existing task at all: not this cgroup's accounting
        }
        for (current, events, existing), status in cases.items():
            with self.subTest(current=current, events=events):
                found = pids_outcome(result=result, tasks_saturated=current, after={"max": events},
                                     tasks_before=existing)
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


class ReviewRound3FalsePassTests(unittest.TestCase):
    """Codex confirm of 02eae4ce: four results that still passed overall without attributable evidence."""

    def assert_fails(self, cap, found):
        self.assertNotEqual("enforced", llc.interpret(cap, found).status)
        code, text, report = run_main(FakeEnv(caps={**ENFORCED, cap: found}), "--require-enforced")
        self.assertEqual(1, code, text)
        self.assertTrue(any(failure.startswith(cap + ":") for failure in report["failures"]), report["failures"])

    @requirements("S29a-1")
    def test_S29a_1_oom_killed_with_unreadable_cgroup_files_is_not_a_memory_pass(self):
        for result in ("mib 40", "killed signal=9 mib=40"):
            with self.subTest(result=result):
                self.assert_fails("memory", outcome(result=result, exit_code=137, oom_killed=True))
                self.assert_fails("memory", outcome(result=result, exit_code=137, oom_killed=True,
                                                    cgroup_path=CONTAINER))
        unreadable = dict(before=None, after=None, usage_peak=None)
        for field in unreadable:
            with self.subTest(unreadable=field):
                self.assert_fails("memory", memory_outcome(**{field: None}))
        self.assert_fails("memory", memory_outcome(limit=None))

    @requirements("S29a-1")
    def test_S29a_1_oom_kill_from_a_global_oom_or_counted_in_a_parent_is_not_a_memory_pass(self):
        # A global OOM kill counts oom_kill but no memcg limit event (oom): the cap did not cause it.
        self.assert_fails("memory", memory_outcome(after={"max": 0, "oom": 0, "oom_kill": 1}))
        # The rise was read in a parent of the container's cgroup, not in it.
        parent = CONTAINER.rsplit("/", 1)[0]
        self.assert_fails("memory", memory_outcome(path=parent))
        self.assert_fails("memory", memory_outcome(path=CONTAINER + "-other.scope"))
        # The counters of a cgroup whose limit is not the configured cap.
        self.assert_fails("memory", memory_outcome(limit=2 * llc.MEMORY_CAP_BYTES))
        # No rise: the same counts before and after.
        self.assert_fails("memory", memory_outcome(before={"max": 14, "oom": 1, "oom_kill": 1}))

    @requirements("S29a-1")
    def test_S29a_1_memory_peak_must_reach_the_cap(self):
        self.assert_fails("memory", memory_outcome(usage_peak=llc.MEMORY_CAP_BYTES // 2))
        self.assertEqual("unenforced", llc.interpret("memory", memory_outcome(
            usage_peak=llc.MEMORY_CAP_BYTES + 8 * MIB)).status)
        self.assert_fails("memory", memory_outcome(result="killed signal=15 mib=56"))

    @requirements("S29a-2")
    def test_S29a_2_count_1_current_32_without_an_event_rise_is_not_a_pids_pass(self):
        # The confirm's payload: count=1, current=32, max=1, now with the baseline the host reads before the forks.
        self.assert_fails("pids", pids_outcome(result="count=1 error=EAGAIN", before={"max": 1}, after={"max": 1},
                                               tasks_before=31))
        # Without a baseline there is no rise to see.
        self.assert_fails("pids", pids_outcome(result="count=1 error=EAGAIN", before=None, after={"max": 1},
                                               tasks_before=None))
        # A rise, but the cgroup's tasks do not add up to the existing ones plus the probe's children.
        self.assert_fails("pids", pids_outcome(result="count=1 error=EAGAIN", tasks_before=2))
        # The limit read from the cgroup is not the configured cap, or the counters are a parent's.
        self.assert_fails("pids", pids_outcome(limit=64))
        self.assert_fails("pids", pids_outcome(path=CONTAINER.rsplit("/", 1)[0]))
        self.assert_fails("pids", pids_outcome(tasks_saturated=None))

    @requirements("S29a-3")
    def test_S29a_3_zero_bytes_written_on_a_nearly_full_tmpfs_is_not_a_disk_pass(self):
        found = outcome(result=tmpfs(8 * MIB, 4096, 0, "ENOSPC"))
        self.assert_fails("disk", found)
        self.assertIn("no bytes", llc.interpret("disk", found).detail)

    @requirements("S29a-1")
    def test_S29a_1_mib_40_oom_killed_with_an_unreadable_cgroup_through_real_env(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cr = FakeRuntimeModule(result="mib 40\n")
        cr.cgroup_path = "/gone.scope"
        env = object.__new__(llc.RealEnv)
        env.cr, env.image, env.folder = cr, "img:1", Path(folder.name).resolve()
        env.seccomp, env.runner = env.folder / "seccomp.json", FakeRunner({"Status": "exited", "ExitCode": 137,
                                                                          "OOMKilled": True})
        env.host = cr.LocalHostFiles()
        with mock.patch.object(llc, "CGROUP_ROOT", str(env.folder / "sys")):
            found = env.run_cap("memory")
        self.assert_fails("memory", found)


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

    def cgroup(self, relative, **files):
        folder = self.folder / "sys" / relative.lstrip("/")
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            Path(folder, name.replace("_", ".")).write_text(text)
        return folder

    def simulated(self, cr, env, signal, load):
        """Play the probe's side of the handshake from inside the fake container (one step per inspect)."""
        steps = []

        def step():
            workspace = Path(cr.workspace)
            if not steps:
                (workspace / "ready").write_text("1\n")
                steps.append("ready")
            elif steps[-1] == "ready" and (workspace / "go").exists():
                load()  # the probe's load runs only after the host has read the baseline and said go
                (workspace / signal).write_text("1\n")
                steps.append("held")
            elif steps[-1] == "held" and (workspace / "release").exists():
                import shutil  # noqa: PLC0415

                shutil.rmtree(self.folder / "sys" / CONTAINER.lstrip("/"))  # the cgroup goes with the container
                env.runner.state = {"Status": "exited", "ExitCode": 0, "OOMKilled": False}
                steps.append("released")

        env.runner.on_inspect = step
        return steps

    @requirements("S29a-1")
    def test_S29a_1_the_memory_probe_reads_the_capped_cgroup_before_and_after_the_kill_through_a_live_handshake(self):
        # A parent cgroup outside the container with its own oom_kill count: never read.
        self.cgroup("/user.slice", **{"memory_events": "oom 9\noom_kill 9\n", "memory_max": "max\n"})
        scope = self.cgroup(CONTAINER, memory_max=f"{llc.MEMORY_CAP_BYTES}\n",
                            memory_events="low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\noom_group_kill 0\n",
                            memory_peak="9000000\n", memory_current="9000000\n")
        self.cgroup(CONTAINER + "/container", memory_max="max\n")
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running"})

        def load():
            (scope / "memory.events").write_text("low 0\nhigh 0\nmax 17\noom 1\noom_kill 1\noom_group_kill 0\n")
            (scope / "memory.peak").write_text(f"{llc.MEMORY_CAP_BYTES}\n")
            Path(cr.workspace, "result.txt").write_text("killed signal=9 mib=56\n")

        steps = self.simulated(cr, env, "finished", load)
        with mock.patch.object(llc, "CGROUP_ROOT", str(self.folder / "sys")), mock.patch("time.sleep", lambda s: None):
            result = env.run_cap("memory")
        self.assertEqual(["ready", "held", "released"], steps)
        self.assertEqual(CONTAINER, result.cgroup_path)
        self.assertEqual(CONTAINER, result.cgroup.path)
        self.assertEqual(llc.MEMORY_CAP_BYTES, result.cgroup.limit)
        self.assertEqual((0, 0), (result.cgroup.before["oom"], result.cgroup.before["oom_kill"]))
        self.assertEqual((1, 1), (result.cgroup.after["oom"], result.cgroup.after["oom_kill"]))
        self.assertEqual(llc.MEMORY_CAP_BYTES, result.cgroup.usage_peak)
        self.assertEqual("enforced", llc.interpret("memory", result).status)
        self.assertEqual(("python3", "-c", llc.MEMORY_PROBE, "/workspace"), tuple(cr.specs[0].command[:4]))

    @requirements("S29a-1")
    def test_S29a_1_the_capped_cgroup_is_the_level_that_carries_the_cap(self):
        self.cgroup(CONTAINER, memory_max="max\n", memory_events="oom 0\noom_kill 0\n")
        leaf = self.cgroup(CONTAINER + "/container", memory_max=f"{llc.MEMORY_CAP_BYTES}\n",
                           memory_events="oom 0\noom_kill 0\n")
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running"})

        def load():
            (leaf / "memory.events").write_text("max 3\noom 1\noom_kill 1\n")
            (leaf / "memory.peak").write_text(f"{llc.MEMORY_CAP_BYTES - 4096}\n")
            Path(cr.workspace, "result.txt").write_text("killed signal=9 mib=52\n")

        self.simulated(cr, env, "finished", load)
        with mock.patch.object(llc, "CGROUP_ROOT", str(self.folder / "sys")), mock.patch("time.sleep", lambda s: None):
            result = env.run_cap("memory")
        self.assertEqual(CONTAINER + "/container", result.cgroup.path)
        self.assertEqual("enforced", llc.interpret("memory", result).status)

    @requirements("S29a-2")
    def test_S29a_2_the_pids_probe_is_released_only_after_the_cgroup_was_read_at_saturation(self):
        scope = self.cgroup(CONTAINER, pids_max=f"{llc.PIDS_CAP}\n", pids_current="1\n", pids_events="max 0\n")
        leaf = self.cgroup(CONTAINER + "/container", pids_max="max\n", pids_current="1\n", pids_events="max 0\n")
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running"})

        def load():
            (scope / "pids.current").write_text(f"{llc.PIDS_CAP}\n")
            (leaf / "pids.events").write_text("max 4\n")  # kernel 6.8 counts the event in the forking cgroup
            Path(cr.workspace, "result.txt").write_text(f"count={llc.PIDS_CAP - 1} error=EAGAIN\n")

        steps = self.simulated(cr, env, "saturated", load)
        with mock.patch.object(llc, "CGROUP_ROOT", str(self.folder / "sys")), mock.patch("time.sleep", lambda s: None):
            result = env.run_cap("pids")
        self.assertEqual(["ready", "held", "released"], steps)
        evidence = result.cgroup
        self.assertEqual((CONTAINER, llc.PIDS_CAP, 1, llc.PIDS_CAP), (evidence.path, evidence.limit,
                                                                       evidence.tasks_before, evidence.tasks_saturated))
        self.assertEqual(({"max": 0}, {"max": 4}), (evidence.before, evidence.after))
        self.assertEqual("enforced", llc.interpret("pids", result).status)
        self.assertEqual(("python3", "-c", llc.PIDS_PROBE, "/workspace"), tuple(cr.specs[0].command[:4]))

    @requirements("S29a-1", "S29a-2")
    def test_S29a_1_a_probe_that_never_says_ready_leaves_no_cgroup_evidence(self):
        cr = FakeRuntimeModule(result="killed signal=9 mib=40\n")
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "exited", "ExitCode": 137, "OOMKilled": True})
        with mock.patch.object(llc, "CGROUP_ROOT", str(self.folder / "sys")):
            result = env.run_cap("memory")
        self.assertIsNone(result.cgroup)
        self.assertEqual("unknown", llc.interpret("memory", result).status)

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
    def test_S29a_8_the_linux_limits_job_pins_its_actions_to_commit_shas(self):
        pins = {"actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1"),
                "actions/setup-python": ("5fda3b95a4ea91299a34e894583c3862153e4b97", "v7.0.0"),
                "actions/upload-artifact": ("cf430e030ddbb5b0abf93d22962f4752f3646cd9", "v7.0.2")}
        found = re.findall(r"uses: ([\w-]+/[\w-]+)@(\S+)(?: # (\S+))?", self.jobs["linux-limits"])
        self.assertEqual(sorted(pins), sorted(name for name, _, _ in found))
        for name, ref, comment in found:
            with self.subTest(action=name):
                self.assertRegex(ref, r"^[0-9a-f]{40}$")
                self.assertEqual(pins[name], (ref, comment))
        # The other jobs keep their version tags (required checks; the owner's choice).
        self.assertIn("uses: actions/checkout@v7.0.1\n", self.jobs["unit"])
        self.assertIn("uses: actions/download-artifact@v7.0.0\n", self.jobs["requirements"])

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
