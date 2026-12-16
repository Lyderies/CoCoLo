"""S29a: the Linux rootless-limits check fails when a cap is reported but not enforced.

Everything here runs on any system with fakes: no podman, no container. The real run is the `linux-limits` CI job
(scripts/linux_limits_check.py on ubuntu-24.04). The probe programs run at tiny sizes in test_linux_limits_probes.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import importlib.util
import io
import json
import os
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


# The container's own cgroup as podman reports it (State.CgroupPath: the scope the runtime created, which carries the
# caps) and crun's leaf below it, where the probe runs. The probe is the container's first process: pid 1 inside.
CONTAINER = "/user.slice/user-1001.slice/user-session.slice/libpod-0123abcd.scope"
PROBE_CGROUP = CONTAINER + "/container"
CHILDREN = tuple(range(2, llc.PIDS_CAP + 1))  # the 31 children the pids probe forks before EAGAIN (1 + 31 = the cap)


def merged(base, changes):
    """A snapshot with some files changed; None for the whole snapshot: not read."""
    return None if changes is None else {**base, **changes}


def memory_snapshots():
    before = {"C memory.max": llc.MEMORY_CAP_BYTES, "P memory.max": "max", "C memory.events.local oom": 0,
              "P memory.events.local oom_kill": 0, "C cgroups": ("container",), "C procs": (), "P procs": (1,)}
    return before, {**before, "C memory.events.local oom": 1, "P memory.events.local oom_kill": 1}


def pids_snapshots():
    before = {"C pids.max": llc.PIDS_CAP, "P pids.max": "max", "C pids.current": 1, "P pids.events max": 0,
              "C cgroups": ("container",), "C procs": (), "P tasks": (1,)}
    return before, {**before, "C pids.current": llc.PIDS_CAP, "P pids.events max": 3, "P tasks": (1, *CHILDREN)}


def evidence(snapshots, before=(), after=(), **changes):
    base_before, base_after = snapshots
    values = dict(probe=PROBE_CGROUP, reported_pid=1, reported_cgroup="/", nspid=1,
                  before=merged(base_before, dict(before) if before is not None else None),
                  after=merged(base_after, dict(after) if after is not None else None))
    return llc.CgroupEvidence(**{**values, **changes})


def memory_outcome(result="killed signal=9 mib=56", before=(), after=(), **changes):
    """An out-of-memory kill caused by the cap: the scope's own (local) oom event and the probe cgroup's own oom_kill
    rose, the scope's usage reached the cap. `before` / `after`: files changed in a snapshot (None: not read)."""
    changes = {"usage_peak": llc.MEMORY_CAP_BYTES, "usage_source": "sampled memory.current", **changes}
    return outcome(result=result, exit_code=0, oom_killed=False, cgroup_path=CONTAINER,
                   cgroup=evidence(memory_snapshots(), before, after, **changes))


def pids_outcome(result="count=31 error=EAGAIN", before=(), after=(), **changes):
    """EAGAIN at the cap: the probe and exactly its reported children in its cgroup, the scope at its cap, the
    probe cgroup's pids.events max rose."""
    changes = {"children": CHILDREN, **changes}
    return outcome(result=result, exit_code=0, cgroup_path=CONTAINER,
                   cgroup=evidence(pids_snapshots(), before, after, **changes))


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
        # The cgroups' own (local) memory.events are the evidence, with or without podman's OOMKilled flag (the probe's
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
        self.assertEqual("unenforced", llc.interpret("pids", pids_outcome(result=f"count={llc.PIDS_CAP + 40} error=EAGAIN", after={"C pids.current": llc.PIDS_CAP + 41})).status)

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
        # Round 3/4: "near the cap" is the scope's measured usage during this load (memory.peak reset at the baseline,
        # else memory.current sampled), not the probe's own progress count (interpreter and page-cache charges make a
        # legitimate kill below half the target possible). Round 4 keeps mib=4 enforced only because the evidence is
        # now cap-local and by identity: the reviewer's descendant-OOM payload fails (ReviewRound4FalsePassTests).
        self.assertEqual("enforced", llc.interpret("memory", memory_outcome(result="killed signal=9 mib=4")).status)
        self.assertEqual("unknown", llc.interpret("memory", memory_outcome(result="")).status)
        self.assertEqual("unenforced", llc.interpret("memory", memory_outcome(result="killed signal=9 mib=200")).status)
        self.assertEqual("unknown", llc.interpret("memory", memory_outcome(after={
            "C memory.events.local oom": 0, "P memory.events.local oom_kill": 0})).status)
        self.assertEqual("unknown", llc.interpret("memory", memory_outcome(usage_peak=8 * MIB)).status)

    @requirements("S29a-2")
    def test_S29a_2_pids_must_saturate_at_the_cap_counting_existing_tasks_and_raise_pids_events(self):
        # Round 4: tasks are counted by identity (the probe's pid and the children it reported, in its cgroup), not by
        # arithmetic; an extra task is an outsider.
        cases = {  # (children forked, scope pids.current at the hold, events rise, extra tasks) -> status
            (31, 32, 1, ()): "enforced",      # the probe + 31 forked = the cap
            (30, 31, 1, ()): "unknown",       # stopped below the cap: something else refused the fork
            (31, 32, 0, ()): "unknown",       # at the cap but the cgroup never counted a max event
            (31, 35, 1, ()): "unenforced",    # more tasks in the scope than the cap
            (30, 32, 1, (99,)): "unknown",    # an outsider in the probe's cgroup makes up the count
        }
        for (count, current, rise, extra), status in cases.items():
            with self.subTest(count=count, current=current, rise=rise, extra=extra):
                children = tuple(range(2, count + 2))
                found = pids_outcome(result=f"count={count} error=EAGAIN", children=children, after={
                    "C pids.current": current, "P pids.events max": rise, "P tasks": (1, *children, *extra)})
                self.assertEqual(status, llc.interpret("pids", found).status)
        self.assertEqual("unknown", llc.interpret("pids", outcome(result="count=31 error=EAGAIN")).status)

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
        for field in ("before", "after", "usage_peak"):
            with self.subTest(unreadable=field):
                self.assert_fails("memory", memory_outcome(**{field: None}))
        self.assert_fails("memory", memory_outcome(before={"C memory.max": None}, after={"C memory.max": None}))

    @requirements("S29a-1")
    def test_S29a_1_oom_kill_from_a_global_oom_or_counted_in_a_parent_is_not_a_memory_pass(self):
        # A global OOM kill counts oom_kill but no memcg limit event (oom): the cap did not cause it.
        self.assert_fails("memory", memory_outcome(after={"C memory.events.local oom": 0}))
        # The probe's cgroup is a parent of the container's cgroup, or another container's.
        self.assert_fails("memory", memory_outcome(probe=CONTAINER.rsplit("/", 1)[0]))
        self.assert_fails("memory", memory_outcome(probe=CONTAINER + "-other.scope/container"))
        # The counters of a cgroup whose limit is not the configured cap.
        twice = {"C memory.max": 2 * llc.MEMORY_CAP_BYTES}
        self.assert_fails("memory", memory_outcome(before=twice, after=twice))
        # No rise: the same counts before and after.
        self.assert_fails("memory", memory_outcome(before={"C memory.events.local oom": 1,
                                                           "P memory.events.local oom_kill": 1}))

    @requirements("S29a-1")
    def test_S29a_1_memory_peak_must_reach_the_cap(self):
        self.assert_fails("memory", memory_outcome(usage_peak=llc.MEMORY_CAP_BYTES // 2))
        self.assertEqual("unenforced", llc.interpret("memory", memory_outcome(
            usage_peak=llc.MEMORY_CAP_BYTES + 8 * MIB)).status)
        self.assert_fails("memory", memory_outcome(result="killed signal=15 mib=56"))

    @requirements("S29a-2")
    def test_S29a_2_count_1_current_32_without_an_event_rise_is_not_a_pids_pass(self):
        # The confirm's payload: count=1, current=32, max=1, with the baseline the host reads before the forks.
        one = dict(result="count=1 error=EAGAIN", children=(2,))
        self.assert_fails("pids", pids_outcome(**one, before={"P pids.events max": 1, "C pids.current": 31},
                                               after={"P pids.events max": 1, "P tasks": (1, 2)}))
        # Without a baseline there is no rise to see.
        self.assert_fails("pids", pids_outcome(**one, before=None, after={"P tasks": (1, 2)}))
        # A rise, but the probe's cgroup holds tasks other than the probe and its reported child.
        self.assert_fails("pids", pids_outcome(**one, after={"P tasks": (1, 2, *range(40, 70))}))
        # The limit read from the scope is not the configured cap, or the probe's cgroup is a parent's.
        self.assert_fails("pids", pids_outcome(before={"C pids.max": 64}, after={"C pids.max": 64}))
        self.assert_fails("pids", pids_outcome(probe=CONTAINER.rsplit("/", 1)[0]))
        self.assert_fails("pids", pids_outcome(after={"P tasks": None}))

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


class ReviewRound4FalsePassTests(unittest.TestCase):
    """Codex confirm of 2e46f536 (decision 472): attribution must be by identity, snapshots complete and comparable."""

    assert_fails = ReviewRound3FalsePassTests.assert_fails

    @requirements("S29a-1")
    def test_S29a_1_a_descendant_oom_with_a_stale_ancestor_peak_is_not_a_memory_pass(self):
        # The probe's cgroup has its own 16 MiB limit: its own oom fires, the scope's local oom does not.
        sixteen = {"P memory.max": 16 * MIB}
        self.assert_fails("memory", memory_outcome(result="killed signal=9 mib=4", before=sixteen,
                                                   after={**sixteen, "C memory.events.local oom": 0}))
        # Even with the scope's local oom risen, a limit below the scope is not the configured cap.
        self.assert_fails("memory", memory_outcome(result="killed signal=9 mib=4", before=sixteen, after=sixteen))
        # A usage figure that is not from this load (no reset peak, nothing sampled) proves nothing.
        self.assert_fails("memory", memory_outcome(result="killed signal=9 mib=4", usage_peak=None, usage_source=""))

    @requirements("S29a-1", "S29a-2")
    def test_S29a_1_a_decoy_subtree_beside_the_probe_is_not_a_pass(self):
        decoy = {"C cgroups": ("a-decoy", "container")}
        self.assert_fails("memory", memory_outcome(before=decoy, after=decoy))
        self.assert_fails("pids", pids_outcome(before=decoy, after=decoy))
        # The scope holds a process of its own beside the probe's cgroup.
        self.assert_fails("memory", memory_outcome(after={"C procs": (7,)}))
        # The probe's cgroup is not the scope or its direct child.
        self.assert_fails("memory", memory_outcome(probe=CONTAINER + "/a/container"))

    @requirements("S29a-1", "S29a-2")
    def test_S29a_1_a_counter_unreadable_at_either_snapshot_is_unknown_never_a_rise(self):
        for key in ("C memory.events.local oom", "P memory.events.local oom_kill", "C memory.max", "P procs"):
            with self.subTest(key=key):
                self.assert_fails("memory", memory_outcome(before={key: None}))
                self.assert_fails("memory", memory_outcome(after={key: None}))
        for key in ("P pids.events max", "C pids.current", "P tasks"):
            with self.subTest(key=key):
                self.assert_fails("pids", pids_outcome(before={key: None}))
        # Snapshots that did not read the same files cannot be compared.
        before, _ = memory_snapshots()
        partial = {key: value for key, value in before.items() if key != "C memory.events.local oom"}
        found = memory_outcome()
        self.assert_fails("memory", outcome(**{**found.__dict__, "cgroup": llc.CgroupEvidence(
            **{**found.cgroup.__dict__, "before": partial})}))

    @requirements("S29a-1", "S29a-2")
    def test_S29a_1_the_probe_identity_must_match(self):
        self.assert_fails("memory", memory_outcome(nspid=7))  # the host's process is not the probe that reported
        self.assert_fails("memory", memory_outcome(nspid=None))
        self.assert_fails("memory", memory_outcome(reported_cgroup="/elsewhere"))
        self.assert_fails("memory", memory_outcome(before={"P procs": (1, 9)}))  # an outsider in the probe's cgroup
        self.assert_fails("pids", pids_outcome(children=CHILDREN[:-1] + (99,)))  # an outsider replaced a child
        self.assert_fails("pids", pids_outcome(children=None))
        alone = {"C cgroups": ()}  # the cap on the probe's own cgroup (no leaf) passes too
        self.assertEqual("enforced", llc.interpret("memory", memory_outcome(probe=CONTAINER, before=alone,
                                                                            after=alone)).status)


# LL-5 (CI run 6): the product always starts containers with --init, so podman's first process is the init (NSpid 1)
# and the probe is its child (pid 2). The probe's host process is found inside the container by its innermost NSpid.
INIT_PROBE_HOST = 4243  # the probe's host pid when the init (HOST_PID) is the container's first process
INIT_CHILDREN = tuple(range(3, llc.PIDS_CAP + 1))  # init 1 + probe 2 + 30 children = the cap


def init_memory_outcome(probe=PROBE_CGROUP, first_cgroup=PROBE_CGROUP, procs=(1, 2), c_procs=(), **changes):
    """The init (NSpid 1, podman's first process) and the probe (pid 2, its child) in the container: by default both
    in the probe's cgroup P; `first_cgroup` is where the host read the init."""
    files = {"P procs": procs, "C procs": c_procs}
    values = {"reported_pid": 2, "nspid": 1, "probe_hosts": ((INIT_PROBE_HOST, True),), "first_cgroup": first_cgroup,
              "probe": probe, **changes}
    return memory_outcome(before=files, after=files, **values)


def init_pids_outcome(first_cgroup=PROBE_CGROUP, tasks=(1, 2, *INIT_CHILDREN), c_procs=(), **changes):
    values = {"reported_pid": 2, "nspid": 1, "probe_hosts": ((INIT_PROBE_HOST, True),), "first_cgroup": first_cgroup,
              "children": INIT_CHILDREN, **changes}
    return pids_outcome(result=f"count={len(INIT_CHILDREN)} error=EAGAIN",
                        before={"P tasks": (1, 2) if first_cgroup == PROBE_CGROUP else (2,), "C procs": c_procs},
                        after={"P tasks": tasks, "C procs": c_procs}, **values)


class LL5InitAttributionTests(unittest.TestCase):
    """LL-5: results are attributed to the cap through the product's init only when the probe's host process is inside
    the container, in the first process's pid namespace, and the first process is the init (NSpid 1)."""

    assert_fails = ReviewRound3FalsePassTests.assert_fails

    @requirements("S29a-1", "S29a-2")
    def test_LL_5_init_as_pid_1_and_probe_pid_2_is_attributed(self):
        self.assertEqual("enforced", llc.interpret("memory", init_memory_outcome()).status)
        self.assertEqual("enforced", llc.interpret("pids", init_pids_outcome()).status)
        # The init in the container's cgroup C, the probe in C's only child P.
        self.assertEqual("enforced", llc.interpret("memory", init_memory_outcome(
            first_cgroup=CONTAINER, procs=(2,), c_procs=(1,))).status)
        self.assertEqual("enforced", llc.interpret("pids", init_pids_outcome(
            first_cgroup=CONTAINER, tasks=(2, *INIT_CHILDREN), c_procs=(1,))).status)
        # The init and the probe both directly in C (no child cgroup).
        alone = {"C cgroups": ()}
        found = init_memory_outcome(probe=CONTAINER, first_cgroup=CONTAINER)
        found = outcome(**{**found.__dict__, "cgroup": llc.CgroupEvidence(**{
            **found.cgroup.__dict__, "before": {**found.cgroup.before, **alone},
            "after": {**found.cgroup.after, **alone}})})
        self.assertEqual("enforced", llc.interpret("memory", found).status)

    @requirements("S29a-1", "S29a-2")
    def test_LL_5_probe_in_another_pid_namespace_is_not_attributed(self):
        self.assert_fails("memory", init_memory_outcome(probe_hosts=((INIT_PROBE_HOST, False),)))
        self.assert_fails("pids", init_pids_outcome(probe_hosts=((INIT_PROBE_HOST, False),)))

    @requirements("S29a-1", "S29a-2")
    def test_LL_5_nspid_match_outside_the_container_is_not_attributed(self):
        # The host searched inside the container only: a pid-2 process elsewhere (kthreadd, another container) is no
        # match, so nothing was found.
        self.assert_fails("memory", init_memory_outcome(probe_hosts=()))
        self.assert_fails("pids", init_pids_outcome(probe_hosts=()))
        self.assert_fails("memory", init_memory_outcome(probe_hosts=None))  # not searched
        # Ambiguous: two processes inside the container claim the probe's pid.
        self.assert_fails("memory", init_memory_outcome(probe_hosts=((INIT_PROBE_HOST, True), (4250, True))))
        # The first process is neither the probe nor the init.
        self.assert_fails("memory", init_memory_outcome(nspid=3))
        self.assert_fails("memory", init_memory_outcome(nspid=None))
        # The init read outside the container's cgroups.
        self.assert_fails("memory", init_memory_outcome(first_cgroup="/elsewhere"))
        self.assert_fails("memory", init_memory_outcome(first_cgroup=None))
        # The probe's cgroup holds an outsider beside the init and the probe, or not the init the host read there.
        self.assert_fails("memory", init_memory_outcome(procs=(1, 2, 9)))
        self.assert_fails("memory", init_memory_outcome(procs=(2,)))
        self.assert_fails("memory", init_memory_outcome(first_cgroup=CONTAINER, procs=(2,), c_procs=()))
        # The pids cap: the init takes one of the cap's tasks; an outsider in its place is not attributed.
        self.assert_fails("pids", init_pids_outcome(tasks=(1, 2, *INIT_CHILDREN[:-1], 99)))
        self.assert_fails("pids", init_pids_outcome(children=(1, *INIT_CHILDREN[1:])))

    @requirements("S29a-1", "S29a-2")
    def test_LL_5_the_direct_case_probe_as_nspid_1_is_still_attributed(self):
        self.assertEqual("enforced", llc.interpret("memory", memory_outcome()).status)
        self.assertEqual("enforced", llc.interpret("pids", pids_outcome()).status)
        self.assertEqual("enforced", llc.interpret("memory", memory_outcome(probe_hosts=None, first_cgroup=None)).status)


# LL-6 (CI run 7): with --init under the systemd cgroup manager, crun puts the container's processes in C's child
# "container" (K) and the caps on K, not on C; C (the libpod scope) carries no memory cap and systemd's own, higher pids
# limit. The probe attributes a result to the cap only when the cap is on exactly one cgroup holding every container
# process, and reads that cgroup's own events and counters.
SYSTEMD_TASKS_MAX = 16666  # the scope's own pids.max in CI run 7: higher than the cap, so not a competing limit


def leaf_memory_outcome(before=(), after=(), **changes):
    """The cap on K (the probe's cgroup, C's only child); C has no memory limit and no process of its own. The kill
    raised K's own oom and oom_kill; K's usage was measured and reached the cap."""
    files = {"C memory.max": "max", "P memory.max": llc.MEMORY_CAP_BYTES, "C memory.events.local oom": 0,
             "P memory.events.local oom": 0}
    risen = {**files, "P memory.events.local oom": 1}
    changes = {"usage_cgroup": PROBE_CGROUP, **changes}
    return memory_outcome(before={**files, **dict(before)}, after={**risen, **dict(after)}, **changes)


def leaf_pids_outcome(before=(), after=(), **changes):
    """The pids cap on K; C carries systemd's higher pids.max; the cap's own hits counted in K's pids.events.local."""
    files = {"C pids.max": SYSTEMD_TASKS_MAX, "P pids.max": llc.PIDS_CAP, "C pids.current": 1, "P pids.current": 1,
             "C pids.events.local max": 0, "P pids.events.local max": 0, "P pids.events max": 0}
    risen = {**files, "C pids.current": llc.PIDS_CAP, "P pids.current": llc.PIDS_CAP, "P pids.events.local max": 3,
             "P pids.events max": 3}
    return pids_outcome(before={**files, **dict(before)}, after={**risen, "P tasks": (1, *CHILDREN), **dict(after)},
                        **changes)


def init_leaf_memory_outcome(before=(), **changes):
    """CI run 7's layout: the init (NSpid 1) and the probe (pid 2) both in K, the cap on K."""
    files = {"P procs": (1, 2)}
    values = {"reported_pid": 2, "nspid": 1, "probe_hosts": ((INIT_PROBE_HOST, True),), "first_cgroup": PROBE_CGROUP,
              **changes}
    return leaf_memory_outcome(before={**files, **dict(before)}, after=files, **values)


def init_leaf_pids_outcome(**changes):
    values = {"reported_pid": 2, "nspid": 1, "probe_hosts": ((INIT_PROBE_HOST, True),), "first_cgroup": PROBE_CGROUP,
              "children": INIT_CHILDREN, **changes}
    return leaf_pids_outcome(result=f"count={len(INIT_CHILDREN)} error=EAGAIN", before={"P tasks": (1, 2)},
                             after={"P tasks": (1, 2, *INIT_CHILDREN)}, **values)


class LL6CapOnTheContainersChildTests(unittest.TestCase):
    """LL-6: the cap may sit on C (no capped child) or on C's only child K (C uncapped or capped higher, no process of
    its own, no other child); everything else stays unknown. Events and counters come from the cgroup with the cap."""

    assert_fails = ReviewRound3FalsePassTests.assert_fails

    @requirements("S29a-1", "S29a-2")
    def test_LL_6_cap_on_the_containers_only_child_with_the_container_uncapped_is_attributed(self):
        self.assertEqual("enforced", llc.interpret("memory", leaf_memory_outcome()).status)
        self.assertEqual("enforced", llc.interpret("pids", leaf_pids_outcome()).status)
        # CI run 7 exactly: the product's init and the probe both in K.
        self.assertEqual("enforced", llc.interpret("memory", init_leaf_memory_outcome()).status)
        self.assertEqual("enforced", llc.interpret("pids", init_leaf_pids_outcome()).status)
        # A kernel without pids.events.local counts the refused fork in the forking cgroup (K).
        older = leaf_pids_outcome()
        older = outcome(**{**older.__dict__, "cgroup": llc.CgroupEvidence(**{**older.cgroup.__dict__, **{
            side: {k: v for k, v in getattr(older.cgroup, side).items() if ".local" not in k}
            for side in ("before", "after")}})})
        self.assertEqual("enforced", llc.interpret("pids", older).status)

    @requirements("S29a-1", "S29a-2")
    def test_LL_6_cap_on_the_container_with_an_uncapped_child_is_still_attributed(self):
        self.assertEqual("enforced", llc.interpret("memory", memory_outcome()).status)
        self.assertEqual("enforced", llc.interpret("pids", pids_outcome()).status)
        self.assertEqual("enforced", llc.interpret("memory", init_memory_outcome(
            first_cgroup=CONTAINER, procs=(2,), c_procs=(1,))).status)

    @requirements("S29a-1", "S29a-2")
    def test_LL_6_cap_on_both_or_a_lower_competing_limit_is_not_attributed(self):
        half = llc.MEMORY_CAP_BYTES // 2
        self.assert_fails("memory", leaf_memory_outcome(before={"C memory.max": half}, after={"C memory.max": half}))
        # The same memory cap on both is LL-7 (attributed, D1782): covered by LL7EqualCapOnTheContainerAndItsChildTests.
        self.assert_fails("memory", memory_outcome(before={"P memory.max": 2 * llc.MEMORY_CAP_BYTES},
                                                   after={"P memory.max": 2 * llc.MEMORY_CAP_BYTES}))
        lower = {"C pids.max": llc.PIDS_CAP // 2}
        self.assert_fails("pids", leaf_pids_outcome(before=lower, after=lower))
        same = {"C pids.max": llc.PIDS_CAP}
        self.assert_fails("pids", leaf_pids_outcome(before=same, after=same))
        # The cap on neither, or only at one of the two snapshots.
        self.assert_fails("pids", leaf_pids_outcome(before={"P pids.max": "max"}, after={"P pids.max": "max"}))
        self.assert_fails("memory", leaf_memory_outcome(after={"P memory.max": "max", "C memory.max":
                                                               llc.MEMORY_CAP_BYTES}))

    @requirements("S29a-1", "S29a-2")
    def test_LL_6_a_process_of_the_containers_own_beside_the_capped_child_is_not_attributed(self):
        self.assert_fails("memory", leaf_memory_outcome(before={"C procs": (7,)}, after={"C procs": (7,)}))
        self.assert_fails("pids", leaf_pids_outcome(after={"C procs": (7,)}))
        # The init in C, outside the capped K: not every container process is under the cap.
        self.assert_fails("memory", init_leaf_memory_outcome(first_cgroup=CONTAINER, before={"P procs": (2,)}))
        found = init_memory_outcome(first_cgroup=CONTAINER, procs=(2,), c_procs=(1,))
        moved = {"C memory.max": "max", "P memory.max": llc.MEMORY_CAP_BYTES, "P memory.events.local oom": 1}
        found = outcome(**{**found.__dict__, "cgroup": llc.CgroupEvidence(**{
            **found.cgroup.__dict__, "usage_cgroup": PROBE_CGROUP,
            "before": {**found.cgroup.before, **moved, "P memory.events.local oom": 0},
            "after": {**found.cgroup.after, **moved}})})
        self.assert_fails("memory", found)

    @requirements("S29a-1", "S29a-2")
    def test_LL_6_a_second_child_or_a_capped_sibling_is_not_attributed(self):
        two = {"C cgroups": ("container", "other")}
        self.assert_fails("memory", leaf_memory_outcome(before=two, after=two))
        self.assert_fails("pids", leaf_pids_outcome(before=two, after=two))
        # The probe is not in the capped cgroup (the cap sits on a sibling): K is uncapped, C uncapped.
        self.assert_fails("memory", leaf_memory_outcome(before={"P memory.max": "max"}, after={"P memory.max": "max"}))

    @requirements("S29a-1", "S29a-2")
    def test_LL_6_events_and_counters_come_from_the_cgroup_with_the_cap(self):
        # The cap on K, but only C's own oom rose (K's cap fired nothing).
        self.assert_fails("memory", leaf_memory_outcome(after={"P memory.events.local oom": 0,
                                                               "C memory.events.local oom": 1}))
        # Usage measured on C while the cap is on K, or not said where.
        self.assert_fails("memory", leaf_memory_outcome(usage_cgroup=CONTAINER))
        self.assert_fails("memory", leaf_memory_outcome(usage_cgroup=None))
        # pids: K's own counter at the cap, its own event rise; C's figures do not count.
        self.assert_fails("pids", leaf_pids_outcome(after={"P pids.current": llc.PIDS_CAP - 1}))
        self.assert_fails("pids", leaf_pids_outcome(after={"P pids.events.local max": 0, "C pids.events.local max": 3}))
        # Unreadable cap-side files stay unknown.
        for key in ("P memory.events.local oom", "C memory.max", "P memory.max"):
            with self.subTest(key=key):
                self.assert_fails("memory", leaf_memory_outcome(before={key: None}))
        for key in ("P pids.current", "P pids.events.local max", "C pids.max"):
            with self.subTest(key=key):
                self.assert_fails("pids", leaf_pids_outcome(after={key: None}))


def equal_memory_outcome(before=(), after=(), **changes):
    """LL-7 (CI run 8): crun sets the memory cap on BOTH C and its only child K; C holds no process of its own. The kill
    raised the oom event and oom_kill in K's own memory.events.local; C's stayed 0; usage measured on K."""
    files = {"C memory.max": llc.MEMORY_CAP_BYTES, "P memory.max": llc.MEMORY_CAP_BYTES,
             "C memory.events.local oom": 0, "P memory.events.local oom": 0,
             "C memory.events.local oom_kill": 0, "P memory.events.local oom_kill": 0}
    risen = {**files, "P memory.events.local oom": 1, "P memory.events.local oom_kill": 1}
    changes = {"usage_cgroup": PROBE_CGROUP, **changes}
    return memory_outcome(before={**files, **dict(before)}, after={**risen, **dict(after)}, **changes)


class LL7EqualCapOnTheContainerAndItsChildTests(unittest.TestCase):
    """LL-7: the same memory cap on C and its only child K is attributed when C holds no process of its own; the kill
    may be counted at either level (the sum of C's and K's own counters), usage measured on K (or C)."""

    assert_fails = ReviewRound3FalsePassTests.assert_fails

    @requirements("S29a-1")
    def test_LL_7_equal_memory_caps_on_the_container_and_its_only_child_are_attributed(self):
        self.assertEqual("enforced", llc.interpret("memory", equal_memory_outcome()).status)
        # CI run 8 exactly: the product's init and the probe both in K.
        both = {"P procs": (1, 2)}
        self.assertEqual("enforced", llc.interpret("memory", equal_memory_outcome(
            before=both, after=both, reported_pid=2, nspid=1, probe_hosts=((INIT_PROBE_HOST, True),),
            first_cgroup=PROBE_CGROUP)).status)
        # Usage measured on C (K had no memory.peak): C and K bound the same processes.
        self.assertEqual("enforced", llc.interpret("memory", equal_memory_outcome(usage_cgroup=CONTAINER)).status)

    @requirements("S29a-1")
    def test_LL_7_equal_caps_with_the_oom_counted_only_in_the_container_are_attributed(self):
        only_c = {"P memory.events.local oom": 0, "C memory.events.local oom": 1}
        self.assertEqual("enforced", llc.interpret("memory", equal_memory_outcome(after=only_c)).status)
        all_c = {**only_c, "P memory.events.local oom_kill": 0, "C memory.events.local oom_kill": 1}
        self.assertEqual("enforced", llc.interpret("memory", equal_memory_outcome(after=all_c)).status)

    @requirements("S29a-1")
    def test_LL_7_equal_caps_with_a_process_of_the_containers_own_or_a_second_child_are_unknown(self):
        self.assert_fails("memory", equal_memory_outcome(before={"C procs": (7,)}, after={"C procs": (7,)}))
        # The init in C beside K: not every container process sits in K.
        self.assert_fails("memory", equal_memory_outcome(
            before={"P procs": (2,), "C procs": (1,)}, after={"P procs": (2,), "C procs": (1,)}, reported_pid=2,
            nspid=1, probe_hosts=((INIT_PROBE_HOST, True),), first_cgroup=CONTAINER))
        two = {"C cgroups": ("container", "other")}
        self.assert_fails("memory", equal_memory_outcome(before=two, after=two))

    @requirements("S29a-1")
    def test_LL_7_different_or_lower_limits_stay_unknown(self):
        cap = llc.MEMORY_CAP_BYTES
        for c_max, k_max in ((cap, 2 * cap), (cap // 2, cap), (cap, cap // 2), (cap // 2, cap // 2)):
            with self.subTest(c=c_max, k=k_max):
                limits = {"C memory.max": c_max, "P memory.max": k_max}
                self.assert_fails("memory", equal_memory_outcome(before=limits, after=limits))
        # LL-6 kept: C higher than the cap on K is attributed.
        higher = {"C memory.max": 2 * cap}
        self.assertEqual("enforced", llc.interpret("memory", equal_memory_outcome(before=higher, after=higher)).status)
        # Equal on both only at one snapshot.
        self.assert_fails("memory", equal_memory_outcome(after={"C memory.max": "max"}))
        # The pids cap equal on both is not part of LL-7.
        same = {"C pids.max": llc.PIDS_CAP}
        self.assert_fails("pids", leaf_pids_outcome(before=same, after=same))

    @requirements("S29a-1")
    def test_LL_7_equal_caps_need_a_counted_kill_readable_counters_and_usage_near_the_cap(self):
        self.assert_fails("memory", equal_memory_outcome(after={"P memory.events.local oom": 0}))  # no oom anywhere
        self.assert_fails("memory", equal_memory_outcome(after={"P memory.events.local oom_kill": 0}))  # no kill
        for key in ("C memory.events.local oom_kill", "C memory.events.local oom", "P memory.events.local oom"):
            with self.subTest(key=key):
                self.assert_fails("memory", equal_memory_outcome(before={key: None}))
        found = equal_memory_outcome()
        partial = {k: v for k, v in found.cgroup.before.items() if k != "C memory.events.local oom_kill"}
        self.assert_fails("memory", outcome(**{**found.__dict__, "cgroup": llc.CgroupEvidence(**{
            **found.cgroup.__dict__, "before": partial,
            "after": {k: v for k, v in found.cgroup.after.items() if k != "C memory.events.local oom_kill"}})}))
        self.assert_fails("memory", equal_memory_outcome(usage_cgroup="/elsewhere"))
        self.assert_fails("memory", equal_memory_outcome(usage_peak=llc.MEMORY_CAP_BYTES // 2))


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
        self.events = []

        @contextlib.contextmanager
        def admission_authority(root):  # the double supplies the authority context explicitly (D1738)
            module.events.append(("bind", str(root)))
            try:
                yield
            finally:
                module.events.append(("release", str(root)))

        self.admission_authority = admission_authority

        class ContainerRuntime:
            def __init__(self, project, *, name_prefix, runner, host_files, workspace_base=None, state_root=None):
                module.hosts.append(host_files)
                module.workspace_base, module.state_root = workspace_base, state_root

            def identity(self, run_id):
                return types.SimpleNamespace(name="cocolo-s29a-" + run_id)

            def launch(self, spec, record):
                module.specs.append(spec)
                module.events.append(("launch", None))
                module.workspace = spec.workspace
                if module.refuse is not None:
                    return module.Refusal(module.refuse)
                if module.result is not None:
                    Path(spec.workspace, "result.txt").write_text(module.result)
                return types.SimpleNamespace(cgroup_path=module.cgroup_path)

            def stop(self, name, grace_seconds):
                module.events.append(("stop", None))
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

    @requirements("S29a-8")
    def test_LL_2_the_authority_spans_launch_stop_and_cleanup_of_every_run(self):
        """D1738: bound before the launch, still bound at stop, released only after cleanup (also on a refusal)."""
        for refuse in (None, "start check failed: memory.max is max"):
            with self.subTest(refuse=refuse):
                cr = FakeRuntimeModule(state={}, result="mib 8\n", refuse=refuse)
                env = self.env(cr, {"Status": "exited", "ExitCode": 0, "OOMKilled": False})
                env.run_cap("memory")
                root = str(self.folder / "state")
                self.assertEqual([("bind", root), ("launch", None), ("stop", None), ("release", root)], cr.events)

    @requirements("S29a-6")
    def test_S29a_6_unreviewed_image_is_a_setup_error_naming_the_image(self):
        for message in ("image not reviewed yet", "the image differs from the reviewed recipe output digest"):
            for require in ((), ("--require-enforced",)):
                with self.subTest(message=message, require=require):
                    env = self.env(FakeRuntimeModule(refuse=message))
                    env.git_version = lambda: "git version 2.51.0"
                    env.close = lambda: None
                    code, text, report = run_main(env, *require)
                    self.assertEqual(llc.EXIT_FAIL, code)
                    self.assertEqual("setup_error", report["caps"][0]["status"])
                    self.assertIn(env.image, report["failures"][0])
                    self.assertIn(message, report["failures"][0])
                    self.assertIn("setup error", text)
                    self.assertNotIn("unknown", text)
                    self.assertEqual(1, len(env.cr.specs))
                    self.assertFalse(any(self.folder.rglob("ws-*")))

    @requirements("S29a-6")
    def test_S29a_6_environment_setup_failure_is_reported_as_json(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as output:
            report = Path(folder) / "report.json"
            with mock.patch.object(llc, "RealEnv", side_effect=RuntimeError("image not reviewed yet")):
                code = llc.main(["--image", "unreviewed:tag", "--report", str(report)], platform="linux")
            data = json.loads(report.read_text())
        self.assertEqual(llc.EXIT_FAIL, code)
        self.assertEqual("fail", data["status"])
        self.assertEqual([], data["caps"])
        self.assertIn("unreviewed:tag", data["failures"][0])
        self.assertIn("image not reviewed yet", output.getvalue())

    @requirements("S29a-8", "S20-1a", "S20-2a")
    def test_S29a_8_isolated_recipe_uses_product_review_without_changing_production(self):
        source = llc.ORCHESTRATION / "codex_agents"
        original = (source / "child-image-recipe.json").read_bytes()
        runtime = llc.reviewed_probe_runtime(self.folder)
        self.addCleanup(llc.unload_probe_runtime, runtime)
        recipe = json.loads(llc.PROBE_RECIPE.read_text())
        self.assertEqual(recipe, runtime.reviewed_recipe())
        self.assertEqual("localhost/cocolo-child@sha256:f0d0305808ad453a79bd97714d6440f7c2fc5a3e0f85496160faa3900886073f", json.loads(original)["output_image"])
        self.assertEqual(original, (source / "child-image-recipe.json").read_bytes())
        self.assertEqual((source / "container_runtime.py").read_bytes(), Path(runtime.__file__).read_bytes())
        self.assertEqual([], runtime.reviewed_image_problems(recipe["output_image"]))
        for image in ("python:3.12-slim", "other@sha256:" + "b" * 64):
            self.assertTrue(runtime.reviewed_image_problems(image))
        self.assertEqual([], runtime.effective_start_problems(
            {"HostConfig": {"Init": True}, "Config": {"Env": [f"{k}={v}" for k, v in recipe["environment"].items()]}}, {}))
        self.assertTrue(runtime.effective_start_problems(
            {"HostConfig": {"Init": True}, "Config": {"Env": ["EVIL=extra"]}}, {}))
        self.assertRegex(recipe["output_image"], r"^docker.io/library/python@sha256:[0-9a-f]{64}$")
        self.assertTrue(runtime.reviewed_start_arguments(recipe["output_image"], runtime.BUNDLED_SECCOMP_PATH))

    @requirements("S29a-8")
    def test_LL_4_effective_hostname_of_the_product_create_matches_the_reviewed_probe_environment(self):
        # CI run 5: the product create names --hostname=cocolo-contained after the probe's own hostname, podman keeps the
        # last one, so HOSTNAME differed from the reviewed probe recipe and every cap probe was refused at its start check.
        runtime = llc.reviewed_probe_runtime(self.folder)
        self.addCleanup(llc.unload_probe_runtime, runtime)
        calls = []

        class Podman:
            def __init__(self, path):
                pass

            def __call__(self, args, timeout):
                calls.append(list(args))

        with mock.patch.object(llc, "reviewed_probe_runtime", return_value=runtime), \
                mock.patch.object(runtime, "PODMAN_PATHS", (sys.executable,)), \
                mock.patch.object(runtime, "SubprocessPodman", Podman):
            env = llc.RealEnv(None)
        self.addCleanup(env.close)
        base, state = Path(self.folder) / "workspaces", Path(self.folder) / "state"
        base.mkdir(mode=0o700)
        state.mkdir(mode=0o700)
        workspace = base / "ws"
        workspace.mkdir()
        spec = runtime.ContainerSpec(run_id="test", image=env.image, command=("sleep", "1"),
                                     workspace=str(workspace), seccomp_profile=str(env.seccomp))
        product = runtime.ContainerRuntime("test", workspace_base=str(base), state_root=str(state))
        identity = product.identity(spec.run_id)
        env.runner(product.create_arguments(spec, identity), 30)
        args = calls[-1]
        hostnames = [a.split("=", 1)[1] for a in args if a.startswith("--hostname=")]
        intended = dict(a[len("--env="):].split("=", 1) for a in args if a.startswith("--env="))
        # image ENV (the reviewed recipe), then the --env values, then podman's hostname: the last --hostname wins
        effective = {**runtime.reviewed_recipe()["environment"], **intended, "HOSTNAME": hostnames[-1]}
        problems = runtime.effective_start_problems(
            {"HostConfig": {"Init": True}, "Config": {"Env": [f"{k}={v}" for k, v in effective.items()]}}, intended)
        self.assertNotIn("the effective container environment differs from the reviewed environment", problems)
        self.assertEqual(runtime.reviewed_recipe()["environment"]["HOSTNAME"], hostnames[-1])

    def _probe_create_calls(self, *creates):
        runtime = llc.reviewed_probe_runtime(self.folder)
        self.addCleanup(llc.unload_probe_runtime, runtime)
        calls = []

        class Podman:
            def __init__(self, path):
                pass

            def __call__(self, args, timeout):
                calls.append(list(args))

        with mock.patch.object(llc, "reviewed_probe_runtime", return_value=runtime), \
                mock.patch.object(runtime, "PODMAN_PATHS", (sys.executable,)), \
                mock.patch.object(runtime, "SubprocessPodman", Podman):
            env = llc.RealEnv(None)
        self.addCleanup(env.close)
        for create in creates:
            env.runner(create, 30)
        return calls

    @requirements("S29a-8")
    def test_LL_4_probe_adds_exactly_one_product_hostname_to_a_create_without_one(self):
        calls = self._probe_create_calls(["create", "--name=test"])
        self.assertEqual(["create", "--hostname=cocolo-contained", "--name=test"], calls[-1])
        self.assertEqual(1, sum(a.startswith("--hostname=") for a in calls[-1]))

    @requirements("S29a-8")
    def test_LL_4_probe_keeps_a_hostname_the_create_already_carries_and_adds_no_second(self):
        # Restoring the old unconditional prepend would leave two --hostname options (the probe's first, podman keeps the last).
        calls = self._probe_create_calls(["create", "--name=test", "--hostname=other"])
        self.assertEqual(["create", "--name=test", "--hostname=other"], calls[-1])
        self.assertEqual(1, sum(a.startswith("--hostname=") for a in calls[-1]))

    @requirements("S29a-8", "S20-1a", "S20-2a", "S20-4a")
    def test_S29a_8_real_environment_uses_bundled_profile_fixed_hostname_and_private_roots(self):
        runtime = llc.reviewed_probe_runtime(self.folder)
        self.addCleanup(llc.unload_probe_runtime, runtime)
        calls = []

        class Podman:
            def __init__(self, path):
                calls.append(path)

            def __call__(self, args, timeout):
                calls.append(args)

        with mock.patch.object(llc, "reviewed_probe_runtime", return_value=runtime), \
                mock.patch.object(runtime, "PODMAN_PATHS", (sys.executable,)), \
                mock.patch.object(runtime, "SubprocessPodman", Podman):
            env = llc.RealEnv(None)
        self.addCleanup(env.close)
        self.assertEqual(runtime.reviewed_recipe()["output_image"], env.image)
        self.assertEqual(runtime.BUNDLED_SECCOMP_SHA256, env.seccomp_sha256)
        self.assertEqual((llc.ORCHESTRATION / "codex_agents/child-seccomp.json").read_bytes(), env.seccomp.read_bytes())
        env.runner(["create", "--name=test"], 30)
        self.assertEqual(["create", "--hostname=" + llc.PROBE_HOSTNAME, "--name=test"], calls[-1])
        self.assertEqual(llc.PROBE_HOSTNAME, runtime.reviewed_recipe()["environment"]["HOSTNAME"])
        fake = FakeRuntimeModule(refuse="start check failed: memory.max is max")
        fake_env = self.env(fake)
        fake_env.run_cap("memory")
        workspace = Path(fake.specs[0].workspace)
        self.assertTrue(workspace.is_relative_to(fake.workspace_base))
        self.assertFalse(workspace.is_relative_to(fake.state_root))
        self.assertEqual(0o700, Path(fake.state_root).stat().st_mode & 0o777)
        # The same product validator accepts these actual paths/profile/image without using Podman.
        workspace.mkdir()
        spec = runtime.ContainerSpec(run_id="test", image=env.image, command=("sleep", "1"),
                                     workspace=str(workspace), seccomp_profile=str(env.seccomp))
        check = runtime.ContainerRuntime("test", workspace_base=fake.workspace_base, state_root=fake.state_root)
        self.assertEqual([], check._spec_problems(spec))
        prefix = runtime.__package__
        env.close()
        self.assertFalse(env.folder.exists())
        self.assertFalse(any(key == prefix or key.startswith(prefix + ".") for key in sys.modules))

    @requirements("S29a-8", "S20-1a")
    def test_S29a_8_probe_copy_records_the_engine_digest_every_cap_path_resolves(self):
        """D1707: the copy's Podman client resolves its engine through checked_engine; the check must record that
        engine's digest in the copy (as the product installer does) or every cap raises 'no recorded digest'."""
        runtime = llc.reviewed_probe_runtime(self.folder)
        self.addCleanup(llc.unload_probe_runtime, runtime)
        engine = self.folder / "podman"
        engine.write_text("#!/bin/sh\nexit 99\n")
        engine.chmod(0o700)
        engine = str(engine.resolve())
        with mock.patch.object(llc, "reviewed_probe_runtime", return_value=runtime), \
                mock.patch.object(runtime, "PODMAN_PATHS", (engine,)):
            env = llc.RealEnv(None)
            self.addCleanup(env.close)
            self.assertEqual(engine, env.runner.path())
        helpers = sys.modules[runtime.__package__ + ".installed_helpers"]
        self.assertEqual(hashlib.sha256(Path(engine).read_bytes()).hexdigest(),
                         helpers.ENGINE_DIGESTS[engine])

    @requirements("S29a-8")
    def test_LL_1_probe_runs_with_its_own_private_owner_state_not_the_absent_real_one(self):
        """D1726: on a CI runner the owner state folder is absent, so the copy's spawn guard cannot rule out a session
        and refuses. The check must run with its own private 0700 owner state, and give the environment back."""
        seen = {}

        def make_env():
            runtime = llc.reviewed_probe_runtime(self.folder)
            self.addCleanup(llc.unload_probe_runtime, runtime)
            guard = importlib.import_module(runtime.__package__ + ".child_launch")
            seen["answer"] = guard.runner_session_active()
            seen["root"] = guard.runner_sessions_root()
            raise RuntimeError("stop after the guard answer")

        absent = self.folder / "absent-home"  # a runner's home: no ~/.local/state/codex-agents
        absent.mkdir(mode=0o700)
        before = {"HOME": str(absent), "XDG_STATE_HOME": str(absent / ".local" / "state")}
        with mock.patch.dict(os.environ, before), contextlib.redirect_stdout(io.StringIO()):
            os.environ.pop("CODEX_HOME", None)
            llc.main([], platform="linux", make_env=make_env)
            self.assertEqual(before, {key: os.environ.get(key) for key in before})
        self.assertIsNone(seen["answer"])
        self.assertFalse(str(seen["root"]).startswith(str(absent)))
        self.assertFalse(seen["root"].exists())

    @requirements("S29a-8")
    def test_LL_3_probe_keeps_the_accounts_podman_image_store_and_config(self):
        """D1756: rootless podman finds its images through XDG_DATA_HOME/XDG_CONFIG_HOME (default under HOME). The private
        owner state must not move them: they stay the account's, set or unset, and the environment is restored."""
        account = self.folder / "account-home"
        account.mkdir(mode=0o700)
        explicit = self.folder / "explicit"
        cases = {
            "unset": ({"HOME": str(account)}, str(account / ".local" / "share"), str(account / ".config")),
            "set": ({"HOME": str(account), "XDG_DATA_HOME": str(explicit / "data"),
                     "XDG_CONFIG_HOME": str(explicit / "config")}, str(explicit / "data"), str(explicit / "config")),
        }
        for name, (before, data, config) in cases.items():
            with self.subTest(name), mock.patch.dict(os.environ, before):
                for key in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
                    if key not in before:
                        os.environ.pop(key, None)
                snapshot = dict(os.environ)
                with llc.private_owner_state() as home:
                    self.assertNotEqual(str(account), os.environ["HOME"])
                    self.assertEqual(str(home), os.environ["HOME"])
                    self.assertEqual(data, os.environ["XDG_DATA_HOME"])
                    self.assertEqual(config, os.environ["XDG_CONFIG_HOME"])
                    self.assertFalse(data.startswith(str(home)))
                    self.assertTrue(os.environ["XDG_STATE_HOME"].startswith(str(home)))
                self.assertEqual(snapshot, dict(os.environ))

    def ll2_run(self, *, binding=None, package=None):
        """Run one memory probe through the real probe copy with a recording fake Podman.

        Returns (outcome, calls) where each call is (args, active git admission authority at that moment)."""
        runtime = llc.reviewed_probe_runtime(self.folder)
        self.addCleanup(llc.unload_probe_runtime, runtime)
        admission = importlib.import_module(runtime.__package__ + ".git_admission")
        calls = []

        class Podman:
            def __init__(self, path):
                pass

            def __call__(self, args, timeout):
                try:
                    active = admission.authority_root()
                except ValueError:
                    active = None
                calls.append((list(args), active))
                return types.SimpleNamespace(returncode=1, stdout="", stderr="stop")

        absent = self.folder / "absent-home"
        absent.mkdir(mode=0o700)
        before = {"HOME": str(absent), "XDG_STATE_HOME": str(absent / ".local" / "state")}
        with mock.patch.dict(os.environ, before), llc.private_owner_state(), \
                mock.patch.object(llc, "reviewed_probe_runtime", return_value=runtime), \
                mock.patch.object(runtime, "PODMAN_PATHS", (sys.executable,)), \
                mock.patch.object(runtime, "SubprocessPodman", Podman):
            env = llc.RealEnv(None)
            self.addCleanup(env.close)
            with contextlib.ExitStack() as stack:
                if binding is not None:
                    stack.enter_context(mock.patch.object(llc, "admission_binding", binding))
                if package is not None:
                    stack.enter_context(mock.patch.object(runtime, "__package__", package))
                outcome = env._run("memory", ("sleep", "1"), runtime.ContainerLimits())
            return outcome, calls, env, admission

    @requirements("S29a-8")
    def test_LL_2_the_probe_launch_passes_the_workspace_and_login_check_with_its_own_state_root(self):
        """D1735/D1738: the writable-workspace check requires the runtime state root to be the host's admission
        authority. The probe binds its own state root for the whole run; the start must get past validation to the
        engine's run call, with that root as the active authority during launch and during stop and cleanup."""
        outcome, calls, env, admission = self.ll2_run()
        state_root = env.folder / "state"
        self.assertNotIn("unsafe or unreadable", outcome.detail)
        runs = [item for item in calls if "run" in item[0] or "create" in item[0]]
        self.assertTrue(runs, f"the fake Podman never received the run call: {[c[0] for c in calls]}")
        self.assertEqual(state_root, runs[0][1])
        removals = [item for item in calls if item[0][:1] == ["rm"]]
        self.assertTrue(removals)
        self.assertEqual(state_root, removals[-1][1], "the authority must still be bound during cleanup")
        self.assertIsNone(admission._AUTHORITY, "the authority must be released once the run is over")

    @requirements("S29a-8")
    def test_LL_2_without_the_binding_the_exact_workspace_refusal_returns(self):
        """D1738 negative case: the same run with no authority bound is refused by the unchanged product check."""
        outcome, calls, _, _ = self.ll2_run(binding=lambda cr, root: contextlib.nullcontext())
        self.assertEqual("refused", outcome.start)
        self.assertIn("the workspace or login path is unsafe or unreadable", outcome.detail)
        self.assertFalse([c for c in calls if "run" in c[0] or "create" in c[0]])

    @requirements("S29a-8")
    def test_LL_2_a_runtime_without_package_metadata_refuses_before_any_launch(self):
        """D1738: no silent fallback. Missing or empty package metadata is refused; no engine call is made."""
        for package in ("", None):
            with self.subTest(package=package):
                runtime = llc.reviewed_probe_runtime(self.folder)
                self.addCleanup(llc.unload_probe_runtime, runtime)
                with mock.patch.object(runtime, "__package__", package):
                    with self.assertRaisesRegex(RuntimeError, "no package metadata"):
                        llc.admission_binding(runtime, self.folder / "state")
                outcome_env = self.env(runtime)
                with mock.patch.object(runtime, "__package__", package), \
                        self.assertRaisesRegex(RuntimeError, "no package metadata"):
                    outcome_env._run("memory", ("sleep", "1"), runtime.ContainerLimits())
                self.assertEqual([], outcome_env.runner.calls)

    @requirements("S29a-6", "S29a-8")
    def test_S29a_8_unreviewed_candidate_is_rejected_before_podman_and_cleans_setup(self):
        runtime = llc.reviewed_probe_runtime(self.folder)
        self.addCleanup(llc.unload_probe_runtime, runtime)
        temporary = self.folder / "setup"
        temporary.mkdir()
        with mock.patch.object(llc, "reviewed_probe_runtime", return_value=runtime), \
                mock.patch.object(runtime, "SubprocessPodman") as podman, \
                mock.patch("tempfile.mkdtemp", return_value=str(temporary)):
            with self.assertRaisesRegex(RuntimeError, "image unreviewed:tag.*reviewed recipe output digest"):
                llc.RealEnv("unreviewed:tag")
        podman.assert_not_called()
        self.assertFalse(temporary.exists())

    HOST_PID = 4242  # the container's first process (the probe) as the host sees it; pid 1 inside

    def cgroup(self, relative, **files):
        folder = self.folder / "sys" / relative.lstrip("/")
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            Path(folder, name.replace("_", ".")).write_text(text)
        return folder

    def proc(self, host_id, nspid, cgroup=None):
        folder = self.folder / "proc" / str(host_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "status").write_text(f"Name:\tpython3\nPid:\t{host_id}\nNSpid:\t{host_id}\t{nspid}\n")
        if cgroup is not None:
            (folder / "cgroup").write_text(f"0::{cgroup}\n")

    def memory_tree(self, probe=PROBE_CGROUP, scope_max=None, probe_max="max\n"):
        scope = self.cgroup(CONTAINER, memory_max=scope_max or f"{llc.MEMORY_CAP_BYTES}\n", cgroup_procs="",
                            memory_events_local="low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\n",
                            memory_current="9000000\n")
        leaf = self.cgroup(probe, memory_max=probe_max, cgroup_procs=f"{self.HOST_PID}\n",
                           memory_events_local="low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\n") if probe != CONTAINER else scope
        if probe == CONTAINER:
            (scope / "cgroup.procs").write_text(f"{self.HOST_PID}\n")
        self.proc(self.HOST_PID, 1, probe)
        return scope, leaf

    def pids_tree(self):
        scope = self.cgroup(CONTAINER, pids_max=f"{llc.PIDS_CAP}\n", pids_current="1\n", cgroup_procs="")
        leaf = self.cgroup(PROBE_CGROUP, pids_max="max\n", pids_current="1\n", pids_events="max 0\n",
                           cgroup_procs=f"{self.HOST_PID}\n", cgroup_threads=f"{self.HOST_PID}\n")
        self.proc(self.HOST_PID, 1, PROBE_CGROUP)
        return scope, leaf

    def simulated(self, cr, env, signal, load, ready="pid=1 cgroup=/"):
        """Play the probe's side of the handshake from inside the fake container (one step per inspect)."""
        steps = []

        def step():
            workspace = Path(cr.workspace)
            if not steps:
                (workspace / "ready").write_text(ready + "\n")
                steps.append("ready")
            elif steps[-1] == "ready" and (workspace / "go").exists():
                load()  # the probe's load runs only after the host has read the baseline and said go
                (workspace / signal).write_text("1\n")
                steps.append("held")
            elif steps[-1] == "held" and (workspace / "release").exists():
                import shutil  # noqa: PLC0415

                shutil.rmtree(self.folder / "sys" / CONTAINER.lstrip("/"))  # the cgroup goes with the container
                env.runner.state = {"Status": "exited", "ExitCode": 0, "OOMKilled": False, "Pid": 0}
                steps.append("released")

        env.runner.on_inspect = step
        return steps

    def run_cap(self, env, cap):
        with mock.patch.object(llc, "CGROUP_ROOT", str(self.folder / "sys")), \
                mock.patch.object(llc, "PROC_ROOT", str(self.folder / "proc")), mock.patch("time.sleep", lambda s: None):
            return env.run_cap(cap)

    def memory_run(self, load, **tree):
        scope, leaf = self.memory_tree(**tree)
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running", "Pid": self.HOST_PID})

        def run_load():
            load(scope, leaf)
            Path(cr.workspace, "result.txt").write_text("killed signal=9 mib=56\n")

        steps = self.simulated(cr, env, "finished", run_load)
        return self.run_cap(env, "memory"), steps, cr

    @staticmethod
    def cap_kill(scope, leaf):
        """What a kill caused by the scope's cap leaves: the scope's own oom, the probe cgroup's own oom_kill."""
        (scope / "memory.events.local").write_text("low 0\nhigh 0\nmax 17\noom 1\noom_kill 0\n")
        if leaf != scope:
            (leaf / "memory.events.local").write_text("low 0\nhigh 0\nmax 0\noom 0\noom_kill 1\n")
        else:
            (scope / "memory.events.local").write_text("low 0\nhigh 0\nmax 17\noom 1\noom_kill 1\n")
        (scope / "memory.current").write_text(f"{llc.MEMORY_CAP_BYTES - 4096}\n")

    @requirements("S29a-1")
    def test_S29a_1_the_memory_probe_reads_the_capped_cgroup_before_and_after_the_kill_through_a_live_handshake(self):
        # A parent cgroup outside the container with its own counts and a stale peak: never read.
        self.cgroup("/user.slice", memory_events_local="oom 9\noom_kill 9\n", memory_peak=f"{llc.MEMORY_CAP_BYTES}\n")
        result, steps, cr = self.memory_run(self.cap_kill)
        self.assertEqual(["ready", "held", "released"], steps)
        evidence = result.cgroup
        self.assertEqual((CONTAINER, PROBE_CGROUP, 1, 1, "/"), (result.cgroup_path, evidence.probe,
                                                               evidence.reported_pid, evidence.nspid,
                                                               evidence.reported_cgroup))
        self.assertEqual((0, 1), (evidence.before["C memory.events.local oom"], evidence.after["C memory.events.local oom"]))
        self.assertEqual((0, 1), (evidence.before["P memory.events.local oom_kill"],
                                  evidence.after["P memory.events.local oom_kill"]))
        self.assertEqual(((1,), ("container",)), (evidence.before["P procs"], evidence.before["C cgroups"]))
        self.assertEqual((llc.MEMORY_CAP_BYTES - 4096, "sampled memory.current"), (evidence.usage_peak,
                                                                                  evidence.usage_source))
        self.assertEqual("enforced", llc.interpret("memory", result).status)
        self.assertEqual(("python3", "-c", llc.MEMORY_PROBE, "/workspace"), tuple(cr.specs[0].command[:4]))

    def plateau_run(self, waits_for_sample=True, inspect_seconds=0.15):
        """The confirm-r4 timing: the allocating child holds each 4 MiB plateau 100 ms (interpreter 1.5 MiB + steps),
        the last one 61.5 MiB, then its next step is killed by the cap. podman inspect takes `inspect_seconds` on a
        fake clock. With `waits_for_sample` the child (as the probe does) also waits for the host's sampled-<n>."""
        scope, leaf = self.memory_tree()
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running", "Pid": self.HOST_PID})
        plateaus = [int((1.5 + 4 * k) * MIB) for k in range(1, 16)]  # 5.5 ... 57.5, 61.5 MiB
        clock, probe = [0.0], {"phase": "start", "step": 0, "since": 0.0}

        def current(value):
            (scope / "memory.current").write_text(f"{value}\n")

        def tick():
            workspace = Path(cr.workspace)
            if probe["phase"] == "start":
                (workspace / "ready").write_text("pid=1 cgroup=/\n")
                probe["phase"] = "ready"
            elif probe["phase"] == "ready" and (workspace / "go").exists():
                probe.update(phase="load", step=1, since=clock[0])
                current(plateaus[0])
                (workspace / "progress").write_text("4\n")
            elif probe["phase"] == "load":
                step = probe["step"]
                sampled = (workspace / f"sampled-{4 * step}").exists() or not waits_for_sample
                if clock[0] - probe["since"] >= 0.1 and sampled:
                    if step == len(plateaus):  # the next step goes past the cap: killed
                        self.cap_kill(scope, leaf)
                        current(int(1.5 * MIB))
                        (workspace / "result.txt").write_text(f"killed signal=9 mib={4 * step}\n")
                        (workspace / "finished").write_text("1\n")
                        probe["phase"] = "held"
                    else:
                        probe.update(step=step + 1, since=clock[0])
                        current(plateaus[step])
                        (workspace / "progress").write_text(f"{4 * (step + 1)}\n")
            elif probe["phase"] == "held" and (workspace / "release").exists():
                env.runner.state = {"Status": "exited", "ExitCode": 0, "OOMKilled": False, "Pid": 0}
                probe["phase"] = "done"

        def inspect():
            clock[0] += inspect_seconds
            tick()

        def sleep(seconds):
            clock[0] += seconds
            tick()

        env.runner.on_inspect = inspect
        with mock.patch.object(llc, "CGROUP_ROOT", str(self.folder / "sys")), \
                mock.patch.object(llc, "PROC_ROOT", str(self.folder / "proc")), \
                mock.patch("time.sleep", sleep), mock.patch("time.monotonic", lambda: clock[0]):
            return env.run_cap("memory"), plateaus

    @requirements("S29a-1")
    def test_S29a_1_every_allocation_plateau_is_sampled_even_with_slow_inspects(self):
        # Confirm r4 (a): bursts with 200 ms gaps missed the 100 ms final plateau (61.5 MiB read as 57.5 -> unknown).
        for inspect_seconds in (0.0, 0.15, 0.5):
            with self.subTest(inspect_seconds=inspect_seconds):
                result, plateaus = self.plateau_run(inspect_seconds=inspect_seconds)
                self.assertEqual((plateaus[-1], "sampled memory.current"), (result.cgroup.usage_peak,
                                                                           result.cgroup.usage_source))
                self.assertEqual("enforced", llc.interpret("memory", result).status)
                import shutil  # noqa: PLC0415

                shutil.rmtree(self.folder / "sys", ignore_errors=True)

    @requirements("S29a-1")
    def test_S29a_1_the_cap_may_sit_on_the_probes_own_cgroup(self):
        result, _, _ = self.memory_run(self.cap_kill, probe=CONTAINER)
        self.assertEqual(CONTAINER, result.cgroup.probe)
        self.assertEqual("enforced", llc.interpret("memory", result).status)

    @requirements("S29a-1")
    def test_S29a_1_real_env_descendant_oom_with_a_stale_ancestor_peak_is_unknown(self):
        # The reviewer's tree: the probe's cgroup carries 16 MiB and OOMs; the scope's own oom stays 0; an ancestor
        # (and the scope) hold a stale 64 MiB peak.
        self.cgroup("/user.slice", memory_peak=f"{llc.MEMORY_CAP_BYTES}\n")

        def load(scope, leaf):
            (leaf / "memory.events.local").write_text("low 0\nhigh 0\nmax 5\noom 1\noom_kill 1\n")
            (scope / "memory.current").write_text(f"{16 * MIB}\n")

        result, _, _ = self.memory_run(load, probe_max=f"{16 * MIB}\n")
        self.assertEqual("unknown", llc.interpret("memory", result).status)

    @requirements("S29a-1")
    def test_S29a_1_real_env_decoy_subtree_is_unknown(self):
        # The cap sits on a decoy beside the probe's (unlimited) cgroup, whose events rise.
        self.cgroup(CONTAINER + "/a-decoy", memory_max=f"{llc.MEMORY_CAP_BYTES}\n",
                    memory_events_local="oom 0\noom_kill 0\n")

        def load(scope, leaf):
            self.cap_kill(scope, leaf)
            (self.folder / "sys" / CONTAINER.lstrip("/") / "a-decoy" / "memory.events.local").write_text(
                "oom 1\noom_kill 1\n")

        result, _, _ = self.memory_run(load, scope_max="max\n")
        self.assertEqual("unknown", llc.interpret("memory", result).status)
        result2 = self.decoy_beside_capped_scope()
        self.assertEqual("unknown", llc.interpret("memory", result2).status)

    def decoy_beside_capped_scope(self):
        import shutil  # noqa: PLC0415

        shutil.rmtree(self.folder / "sys", ignore_errors=True)
        self.cgroup(CONTAINER + "/a-decoy", memory_max="max\n", memory_events_local="oom 0\noom_kill 0\n")
        result, _, _ = self.memory_run(self.cap_kill)
        return result

    @requirements("S29a-1")
    def test_S29a_1_real_env_counter_unreadable_at_the_baseline_is_unknown(self):
        scope_events = self.folder / "sys" / CONTAINER.lstrip("/") / "memory.events.local"

        def load(scope, leaf):
            self.cap_kill(scope, leaf)  # the file reappears with counts

        self.memory_tree()
        scope_events.unlink()  # unreadable at the baseline
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running", "Pid": self.HOST_PID})
        scope, leaf = scope_events.parent, scope_events.parent / "container"

        def run_load():
            load(scope, leaf)
            Path(cr.workspace, "result.txt").write_text("killed signal=9 mib=56\n")

        self.simulated(cr, env, "finished", run_load)
        result = self.run_cap(env, "memory")
        self.assertIsNone(result.cgroup.before["C memory.events.local oom"])
        self.assertEqual("unknown", llc.interpret("memory", result).status)

    @requirements("S29a-2")
    def test_S29a_2_the_pids_probe_is_released_only_after_the_cgroup_was_read_at_saturation(self):
        scope, leaf = self.pids_tree()
        children = range(2, llc.PIDS_CAP + 1)
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running", "Pid": self.HOST_PID})

        def load():
            for nspid in children:
                self.proc(5000 + nspid, nspid)
            (leaf / "cgroup.threads").write_text("".join(f"{tid}\n" for tid in
                                                         (self.HOST_PID, *(5000 + n for n in children))))
            (scope / "pids.current").write_text(f"{llc.PIDS_CAP}\n")
            (leaf / "pids.events").write_text("max 4\n")  # kernel 6.8 counts the event in the forking cgroup
            Path(cr.workspace, "children").write_text(" ".join(map(str, children)) + "\n")
            Path(cr.workspace, "result.txt").write_text(f"count={llc.PIDS_CAP - 1} error=EAGAIN\n")

        steps = self.simulated(cr, env, "saturated", load)
        result = self.run_cap(env, "pids")
        self.assertEqual(["ready", "held", "released"], steps)
        evidence = result.cgroup
        self.assertEqual((PROBE_CGROUP, 1, tuple(children)), (evidence.probe, evidence.nspid, evidence.children))
        self.assertEqual((0, 4), (evidence.before["P pids.events max"], evidence.after["P pids.events max"]))
        self.assertEqual(((1,), (1, *children)), (evidence.before["P tasks"], evidence.after["P tasks"]))
        self.assertEqual("enforced", llc.interpret("pids", result).status)
        self.assertEqual(("python3", "-c", llc.PIDS_PROBE, "/workspace"), tuple(cr.specs[0].command[:4]))

    @requirements("S29a-2")
    def test_S29a_2_real_env_decoy_subtree_is_unknown(self):
        self.cgroup(CONTAINER, pids_max="max\n", pids_current="1\n", cgroup_procs="")
        decoy = self.cgroup(CONTAINER + "/a-decoy", pids_max=f"{llc.PIDS_CAP}\n", pids_current="1\n",
                            pids_events="max 0\n")
        self.cgroup(CONTAINER + "/z-probe", pids_max="max\n", pids_events="max 0\n",
                    cgroup_procs=f"{self.HOST_PID}\n", cgroup_threads=f"{self.HOST_PID}\n")
        self.proc(self.HOST_PID, 1, CONTAINER + "/z-probe")
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running", "Pid": self.HOST_PID})

        def load():
            (decoy / "pids.current").write_text(f"{llc.PIDS_CAP}\n")
            (decoy / "pids.events").write_text("max 1\n")
            Path(cr.workspace, "children").write_text("2\n")
            Path(cr.workspace, "result.txt").write_text(f"count={llc.PIDS_CAP - 1} error=EAGAIN\n")

        self.simulated(cr, env, "saturated", load)
        result = self.run_cap(env, "pids")
        self.assertEqual("unknown", llc.interpret("pids", result).status)

    @requirements("S29a-1", "S29a-2")
    def test_S29a_1_a_probe_that_never_says_ready_leaves_no_cgroup_evidence(self):
        cr = FakeRuntimeModule(result="killed signal=9 mib=40\n")
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "exited", "ExitCode": 137, "OOMKilled": True})
        result = self.run_cap(env, "memory")
        self.assertIsNone(result.cgroup)
        self.assertEqual("unknown", llc.interpret("memory", result).status)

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

    CONTAINER_PIDNS = "pid:[4026532001]"  # the container's pid namespace as /proc/<pid>/ns/pid names it

    def proc_with(self, host_id, nspid_line, cgroup, ppid, pidns):
        """A host /proc entry with its parent and pid namespace (LL-5)."""
        folder = self.folder / "proc" / str(host_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "status").write_text(f"Name:\tpython3\nPid:\t{host_id}\nPPid:\t{ppid}\nNSpid:\t{nspid_line}\n")
        (folder / "cgroup").write_text(f"0::{cgroup}\n")
        (folder / "ns").mkdir(exist_ok=True)
        os.symlink(pidns, folder / "ns" / "pid")

    def init_memory_run(self, probe_pidns=None, probe_cgroup=PROBE_CGROUP, probe_parent=None):
        """The product's --init: podman's first process (HOST_PID) is the init, NSpid 1; the probe (INIT_PROBE_HOST,
        pid 2 inside) is its child in the same cgroup. The host's kthreadd (host pid 2, NSpid 2) sits outside."""
        scope, leaf = self.memory_tree()
        (leaf / "cgroup.procs").write_text(f"{self.HOST_PID}\n{INIT_PROBE_HOST}\n")
        import shutil  # noqa: PLC0415

        shutil.rmtree(self.folder / "proc" / str(self.HOST_PID))
        self.proc_with(self.HOST_PID, f"{self.HOST_PID}\t1", PROBE_CGROUP, 4000, self.CONTAINER_PIDNS)
        self.proc_with(INIT_PROBE_HOST, f"{INIT_PROBE_HOST}\t2", probe_cgroup,
                       self.HOST_PID if probe_parent is None else probe_parent, probe_pidns or self.CONTAINER_PIDNS)
        self.proc_with(2, "2", "/", 0, "pid:[4026531836]")  # kthreadd: NSpid 2, outside the container
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running", "Pid": self.HOST_PID})

        def run_load():
            self.cap_kill(scope, leaf)
            Path(cr.workspace, "result.txt").write_text("killed signal=9 mib=56\n")

        self.simulated(cr, env, "finished", run_load, ready="pid=2 cgroup=/")
        return self.run_cap(env, "memory")

    @requirements("S29a-1")
    def test_LL_5_real_env_init_as_pid_1_and_probe_pid_2_is_attributed(self):
        result = self.init_memory_run()
        evidence = result.cgroup
        self.assertEqual((PROBE_CGROUP, 2, 1, ((INIT_PROBE_HOST, True),), PROBE_CGROUP),
                         (evidence.probe, evidence.reported_pid, evidence.nspid, evidence.probe_hosts,
                          evidence.first_cgroup))
        self.assertEqual((1, 2), evidence.before["P procs"])
        self.assertEqual("enforced", llc.interpret("memory", result).status)

    @requirements("S29a-1")
    def test_LL_5_real_env_probe_in_another_pid_namespace_is_not_attributed(self):
        result = self.init_memory_run(probe_pidns="pid:[4026532999]")
        self.assertEqual(((INIT_PROBE_HOST, False),), result.cgroup.probe_hosts)
        self.assertEqual("unknown", llc.interpret("memory", result).status)

    @requirements("S29a-1")
    def test_LL_5_real_env_nspid_match_outside_the_container_is_not_attributed(self):
        # The pid-2 process is neither the init's descendant nor in the container's cgroups: no match inside.
        result = self.init_memory_run(probe_cgroup="/user.slice/other.scope", probe_parent=1)
        self.assertEqual((), result.cgroup.probe_hosts)
        self.assertEqual("unknown", llc.interpret("memory", result).status)

    @staticmethod
    def leaf_kill(scope, leaf):
        """LL-6: what a kill caused by K's cap leaves: K's own oom and oom_kill, K's usage at the cap."""
        (leaf / "memory.events.local").write_text("low 0\nhigh 0\nmax 17\noom 1\noom_kill 1\n")
        (leaf / "memory.current").write_text(f"{llc.MEMORY_CAP_BYTES - 4096}\n")

    @requirements("S29a-1")
    def test_LL_6_real_env_memory_cap_on_the_containers_child_is_read_there(self):
        # CI run 7's layout: the libpod scope C has no memory cap; crun's "container" child K carries it.
        result, _, _ = self.memory_run(self.leaf_kill, scope_max="max\n", probe_max=f"{llc.MEMORY_CAP_BYTES}\n")
        evidence = result.cgroup
        self.assertEqual(PROBE_CGROUP, evidence.usage_cgroup)
        self.assertEqual((0, 1), (evidence.before["P memory.events.local oom"],
                                  evidence.after["P memory.events.local oom"]))
        self.assertEqual((llc.MEMORY_CAP_BYTES - 4096, "sampled memory.current"), (evidence.usage_peak,
                                                                                  evidence.usage_source))
        self.assertEqual("enforced", llc.interpret("memory", result).status)

    @requirements("S29a-2")
    def test_LL_6_real_env_pids_cap_on_the_containers_child_is_read_there(self):
        scope = self.cgroup(CONTAINER, pids_max="16666\n", pids_current="1\n", pids_events_local="max 0\n",
                            cgroup_procs="")
        leaf = self.cgroup(PROBE_CGROUP, pids_max=f"{llc.PIDS_CAP}\n", pids_current="1\n", pids_events="max 0\n",
                           pids_events_local="max 0\n", cgroup_procs=f"{self.HOST_PID}\n",
                           cgroup_threads=f"{self.HOST_PID}\n")
        self.proc(self.HOST_PID, 1, PROBE_CGROUP)
        children = range(2, llc.PIDS_CAP + 1)
        cr = FakeRuntimeModule()
        cr.cgroup_path = CONTAINER
        env = self.env(cr, {"Status": "running", "Pid": self.HOST_PID})

        def load():
            for nspid in children:
                self.proc(5000 + nspid, nspid)
            (leaf / "cgroup.threads").write_text("".join(f"{tid}\n" for tid in
                                                         (self.HOST_PID, *(5000 + n for n in children))))
            for folder in (scope, leaf):
                (folder / "pids.current").write_text(f"{llc.PIDS_CAP}\n")
            (leaf / "pids.events.local").write_text("max 4\n")  # the cap's own hits, counted where the cap is
            (leaf / "pids.events").write_text("max 4\n")
            Path(cr.workspace, "children").write_text(" ".join(map(str, children)) + "\n")
            Path(cr.workspace, "result.txt").write_text(f"count={llc.PIDS_CAP - 1} error=EAGAIN\n")

        self.simulated(cr, env, "saturated", load)
        result = self.run_cap(env, "pids")
        evidence = result.cgroup
        self.assertEqual((0, 4), (evidence.before["P pids.events.local max"], evidence.after["P pids.events.local max"]))
        self.assertEqual((1, llc.PIDS_CAP), (evidence.before["P pids.current"], evidence.after["P pids.current"]))
        self.assertEqual("enforced", llc.interpret("pids", result).status)

    @requirements("S29a-1")
    def test_LL_7_real_env_equal_memory_caps_read_both_counters_and_measure_on_the_child(self):
        cap = f"{llc.MEMORY_CAP_BYTES}\n"
        result, _, _ = self.memory_run(self.leaf_kill, scope_max=cap, probe_max=cap)
        evidence = result.cgroup
        self.assertEqual(PROBE_CGROUP, evidence.usage_cgroup)
        self.assertEqual((0, 0), (evidence.before["C memory.events.local oom_kill"],
                                  evidence.after["C memory.events.local oom_kill"]))
        self.assertEqual((0, 1), (evidence.before["P memory.events.local oom_kill"],
                                  evidence.after["P memory.events.local oom_kill"]))
        self.assertEqual("enforced", llc.interpret("memory", result).status)

    @requirements("S29a-1")
    def test_LL_7_real_env_equal_caps_measure_on_the_container_when_the_child_has_no_memory_peak(self):
        cap = f"{llc.MEMORY_CAP_BYTES}\n"
        (self.folder / "sys" / CONTAINER.lstrip("/")).mkdir(parents=True, exist_ok=True)
        Path(self.folder / "sys" / CONTAINER.lstrip("/") / "memory.peak").write_text("0\n")

        def kill(scope, leaf):
            self.leaf_kill(scope, leaf)
            (scope / "memory.current").write_text(f"{llc.MEMORY_CAP_BYTES - 4096}\n")

        result, _, _ = self.memory_run(kill, scope_max=cap, probe_max=cap)
        self.assertEqual(CONTAINER, result.cgroup.usage_cgroup)
        self.assertEqual("enforced", llc.interpret("memory", result).status)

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
    def test_S29a_8_job_pulls_only_the_checked_in_reviewed_digest(self):
        job = self.jobs["linux-limits"]
        self.assertIn("images/ci-limits/recipe.json", job)
        self.assertIn('podman pull "$image"', job)
        self.assertNotIn("python:3.12-slim", job)
        self.assertNotIn("--image docker.io/library/python", job)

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
        # These existing required jobs keep their version tags (the owner's choice).
        self.assertIn("uses: actions/checkout@v7.0.1\n", self.jobs["unit"])
        self.assertIn("uses: actions/download-artifact@v7.0.0\n", self.jobs["requirements"])

    @requirements("S29a-8")
    def test_S29a_8_existing_job_names_are_unchanged_and_the_new_job_is_not_required_yet(self):
        expected = {"checks", "unit", "integration", "full", "release-replay", "integration-budget", "pr-e2e",
                    "lifecycle-e2e", "requirements", "assertion-diff", "release-evidence", "terminal-build", "publish-hygiene"}
        self.assertEqual(expected | {"linux-limits"}, set(self.jobs))
        for name in expected - {"requirements"}:
            self.assertNotIn("linux-limits", self.jobs[name], name)
        needs = re.search(r"(?m)^    needs: \[([^\]]*)\]", self.jobs["requirements"]).group(1)
        self.assertNotIn("linux-limits", needs)
        self.assertEqual("[unit, integration, full, pr-e2e, release-evidence]", f"[{needs}]")
        # The required checks (ruleset) are named by job, and the matrix names stay as they were.
        self.assertIn("os: [ubuntu-latest, macos-latest]", self.jobs["unit"])
        self.assertIn("shard: [1, 2, 3, 4, 5, 6]", self.jobs["integration"])


if __name__ == "__main__":
    unittest.main()
