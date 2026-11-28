"""Part 3 of the 0.8.76 split of test_container_runtime.py (decision 528): half of the real-podman tests, moved verbatim from test_container_runtime_2.py (they run only where a reviewed local image and podman exist); the class set-up and helpers are inherited from there."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import sys
import time
import unittest
import tests.support  # noqa: F401
from tests import real_probe
from codex_agents import container_runtime as cr
from tests.test_container_runtime import (  # noqa: E402
    FORK_BOMB,
    REAL_IMAGE,
    REAL_PODMAN,
    REAL_SKIP_REASON,
    SURVIVOR,
)
from tests import test_container_runtime_2 as _part2  # noqa: E402
from tests.test_container_runtime_2 import RealPodmanTests as _HomeRealPodmanTests  # noqa: E402


@unittest.skipIf(REAL_PODMAN is None, REAL_SKIP_REASON)
class RealPodmanTests(_HomeRealPodmanTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The inherited set-up pins REAL_IMAGE in test_container_runtime_2's globals; these tests read this module's.
        global REAL_IMAGE
        REAL_IMAGE = _part2.REAL_IMAGE

    def test_real_double_fork_survivor_ends_with_the_container(self):
        """Spike PC-1: a setsid double-forked grandchild ignoring TERM/HUP/INT ends when main exits."""
        marker = "cocolo-test-marker-" + secrets.token_hex(6)
        launched = self.launch(self.spec("run:survivor", ("python3", "-c", SURVIVOR, marker, "3", "0")))
        self.assertTrue(launched.ok, launched)
        # S20-3: every child runs under --init, whose own command line carries the marker too: init, main, grandchild.
        self.assertTrue(self.wait_for(lambda: len(self.processes_in_host(marker)) == 3, 10),
                        "init, main and the grandchild were not all seen")
        self.assertEqual("present", self.runtime.gone(launched.identity.name, cgroup_path=launched.cgroup_path).state)
        started = time.monotonic()
        self.assertTrue(self.wait_for(
            lambda: self.runtime.gone(launched.identity.name, cgroup_path=launched.cgroup_path).gone, 15))
        seconds = time.monotonic() - started
        self.assertEqual([], self.processes_in_host(marker))
        state = json.loads(self.podman("container", "inspect", launched.identity.name).stdout)[0]["State"]
        self.assertEqual(("exited", 0), (state["Status"], state["ExitCode"]))
        stopped = self.runtime.stop(launched.identity.name, cgroup_path=launched.cgroup_path)
        self.assertEqual("gone", stopped.outcome, stopped)
        self.assertEqual(1, self.podman("container", "exists", launched.identity.name).returncode)
        print(f"\n[CS-1/4 real] survivor gone {seconds:.2f} s after it was seen; 0 processes left", file=sys.stderr)

    def test_real_stop_of_a_term_ignoring_main_with_a_survivor(self):
        """CS-3/CS-4: TERM ignored by main and grandchild; the grace, then the kill; gone asked of the OS."""
        marker = "cocolo-test-marker-" + secrets.token_hex(6)
        launched = self.launch(self.spec("run:ignorer", ("python3", "-c", SURVIVOR, marker, "3600", "1")))
        self.assertTrue(launched.ok, launched)
        self.assertTrue(self.wait_for(lambda: len(self.processes_in_host(marker)) == 3, 10))  # S20-3: init, main, grandchild
        events = self.host.read([f"/sys/fs/cgroup{launched.cgroup_path}/cgroup.events"])
        self.assertIn("populated 1", next(iter(events.values())))
        started = time.monotonic()
        stopped = self.runtime.stop(launched.identity.name, grace_seconds=2, cgroup_path=launched.cgroup_path)
        seconds = time.monotonic() - started
        self.assertEqual("gone", stopped.outcome, stopped)
        self.assertEqual(137, stopped.exit_code)
        self.assertGreaterEqual(seconds, 2.0)
        self.assertLess(seconds, 10.0)
        self.assertEqual([], self.processes_in_host(marker))
        events = self.host.read([f"/sys/fs/cgroup{launched.cgroup_path}/cgroup.events"])
        self.assertEqual([None], list(events.values()), "the cgroup is still there")
        print(f"\n[CS-3/4 real] stop with grace 2 s took {seconds:.2f} s, exit {stopped.exit_code}, "
              "cgroup removed, 0 processes left", file=sys.stderr)

    def test_real_fork_bomb_is_held_by_pids_max(self):
        launched = self.launch(self.spec("run:bomb", ("python3", "-c", FORK_BOMB), workspace_writable=True))
        self.assertTrue(launched.ok, launched)
        result = os.path.join(self.workspace, "bomb.txt")
        self.assertTrue(self.wait_for(lambda: os.path.exists(result) and Path(result).read_text().endswith("\n"), 30))
        count, error = Path(result).read_text().split()
        self.assertLess(int(count), 128)
        self.assertEqual("EAGAIN", error)
        stopped = self.runtime.stop(launched.identity.name, grace_seconds=1, cgroup_path=launched.cgroup_path)
        self.assertEqual("gone", stopped.outcome, stopped)
        print(f"\n[CS-2 real] fork bomb held at {count} forks ({error}) by pids.max 128; stopped and gone",
              file=sys.stderr)

    def test_real_orphan_sweep(self):
        live = self.launch(self.spec("run:live", ("sleep", "60")))
        orphan = self.launch(self.spec("run:orphan", ("sleep", "60")))
        self.assertTrue(live.ok and orphan.ok, (live, orphan))
        # A container of another (test) project and one with no labels at all: never touched.
        other = cr.ContainerRuntime(self.project + "-other", name_prefix="cocolo-test-",
                                    runner=real_probe.runner(REAL_PODMAN), **self.options())
        self.addCleanup(self.podman, "rm", "--force", "--time=0", other.identity("run:orphan").name)
        foreign = other.launch(self.spec("run:orphan", ("sleep", "60")), lambda identity: None)
        self.assertTrue(foreign.ok, foreign)
        bare = "cocolo-test-bare-" + secrets.token_hex(4)
        self.addCleanup(self.podman, "rm", "--force", "--time=0", bare)
        self.assertEqual(0, self.podman("run", "-d", "--name", bare, "--network=none", "--pull=never",
                                        REAL_IMAGE, "sleep", "60").returncode)
        started = time.monotonic()
        report = self.runtime.sweep_orphans({"run:live"}, grace_seconds=1)
        seconds = time.monotonic() - started
        self.assertIsNone(report.refusal)
        self.assertEqual([("run:orphan", "removed")], [(e.run_id, e.outcome) for e in report.entries])
        self.assertEqual(1, report.kept)
        self.assertEqual(1, self.podman("container", "exists", orphan.identity.name).returncode)
        for name in (live.identity.name, foreign.identity.name, bare):
            state = json.loads(self.podman("container", "inspect", name).stdout)[0]["State"]["Status"]
            self.assertEqual("running", state, name)
        print(f"\n[CS-5 real] sweep removed 1 orphan, kept 1 live, left 2 others running, {seconds:.2f} s",
              file=sys.stderr)


for _name in dir(_HomeRealPodmanTests):  # every other test of RealPodmanTests runs in test_container_runtime_2
    if _name.startswith("test") and _name not in vars(RealPodmanTests):
        setattr(RealPodmanTests, _name, None)
del _HomeRealPodmanTests
