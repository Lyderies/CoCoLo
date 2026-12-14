"""D1717 R-REAL-1..3: the real-container test helpers use the import-time Podman environment and fail loudly. No Podman."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import real_probe


def completed(code, out="", err=""):
    return subprocess.CompletedProcess(["podman"], code, out, err)


class PodmanEnvironmentTests(unittest.TestCase):
    def test_R_REAL_1_a_drifted_environment_still_passes_the_import_snapshot(self):
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"], seen["env"] = command, kwargs.get("env")
            return completed(0)

        snapshot = {"HOME": "/account/home", "TMPDIR": "/account/tmp"}
        with mock.patch.object(real_probe, "_IMPORT_PODMAN_ENVIRONMENT", snapshot), \
                mock.patch.dict(os.environ, {"HOME": "/fixture/home", "TMPDIR": "/fixture/tmp", "CONTAINER_HOST": "x"}), \
                mock.patch.object(subprocess, "run", fake_run):
            real_probe.podman("/usr/bin/podman", "ps")
        self.assertEqual(["/usr/bin/podman", "ps"], seen["command"])
        self.assertEqual("/account/home", seen["env"]["HOME"])
        self.assertEqual("/account/tmp", seen["env"]["TMPDIR"])
        self.assertNotIn("CONTAINER_HOST", seen["env"])


class FailLoudlyTests(unittest.TestCase):
    CONNECT = "Cannot connect to Podman. Please verify your connection to the Linux system"

    def test_R_REAL_2_cleanup_raises_when_the_listing_fails(self):
        removed = []

        def call(*args, timeout=60):
            removed.append(args)
            return completed(125, "", self.CONNECT)

        with self.assertRaises(real_probe.PodmanFailed) as caught:
            real_probe.remove_labelled_containers(call, "l", "p")
        self.assertIn("Cannot connect", str(caught.exception))
        self.assertEqual(1, len(removed))

    def test_R_REAL_2_cleanup_removes_only_its_own_labelled_containers_and_raises_on_a_failed_remove(self):
        rows = [{"Names": ["cocolo-test-a"], "Labels": {"l": "p"}}, {"Names": ["cocolo-test-b"], "Labels": {"l": "other"}},
                {"Names": ["owners"], "Labels": {"l": "p"}}]
        calls = []

        def call(*args, timeout=60):
            calls.append(args)
            return completed(0, json.dumps(rows)) if args[0] == "ps" else completed(0)

        real_probe.remove_labelled_containers(call, "l", "p")
        self.assertEqual([("rm", "--force", "--time=0", "cocolo-test-a")], [c for c in calls if c[0] == "rm"])

        def failing(*args, timeout=60):
            return completed(0, json.dumps(rows)) if args[0] == "ps" else completed(125, "", self.CONNECT)

        with self.assertRaises(real_probe.PodmanFailed):
            real_probe.remove_labelled_containers(failing, "l", "p")

    def test_R_REAL_2_status_raises_on_a_connection_failure_but_no_such_container_is_absent(self):
        def call_for(result):
            return lambda *args, timeout=60: result

        with self.assertRaises(real_probe.PodmanFailed):
            real_probe.container_status(call_for(completed(125, "", self.CONNECT)), "c")
        self.assertEqual("absent", real_probe.container_status(
            call_for(completed(125, "", "Error: no such container c")), "c"))
        self.assertEqual("running", real_probe.container_status(call_for(completed(0, "running\n")), "c"))


class FakeService:
    """A service process stand-in: `exited` is poll()'s answer."""

    pid = 99999999

    def __init__(self, exited=None):
        self.exited, self.returncode, self.killed = exited, exited, False

    def poll(self):
        return self.exited

    def kill(self):
        self.killed = True


class EndServiceGroupTests(unittest.TestCase):
    """D1720 R-REAL-4 (test 4): the cleanup of a real test's service never replaces the failure it reports."""

    def old_cleanup(self, killpg):
        # The pre-D1720 shape of the real tests: an unconditional killpg in `finally`.
        with mock.patch.object(os, "killpg", killpg):
            try:
                raise AssertionError("the original startup failure")
            finally:
                os.killpg(FakeService.pid, signal.SIGKILL)

    def new_cleanup(self, killpg, service):
        with mock.patch.object(os, "killpg", killpg):
            try:
                raise AssertionError("the original startup failure")
            finally:
                self.note = real_probe.end_service_group(service)

    @staticmethod
    def refused(*args):
        raise PermissionError(1, "Operation not permitted")

    def test_R_REAL_4_the_old_unconditional_killpg_masked_the_original_failure(self):
        with self.assertRaises(PermissionError):  # RED shape: the EPERM is what the run reported
            self.old_cleanup(self.refused)

    def test_R_REAL_4_a_refused_killpg_keeps_the_original_failure_and_says_why(self):
        service = FakeService()
        with self.assertRaises(AssertionError) as caught:
            self.new_cleanup(self.refused, service)
        self.assertIn("original startup failure", str(caught.exception))
        self.assertIn("PermissionError", self.note)
        self.assertTrue(service.killed)

    def test_R_REAL_4_a_gone_group_keeps_the_original_failure(self):
        def gone(*args):
            raise ProcessLookupError(3, "No such process")

        with self.assertRaises(AssertionError):
            self.new_cleanup(gone, FakeService())
        self.assertIn("ProcessLookupError", self.note)

    def test_R_REAL_4_an_already_exited_service_is_not_signalled_at_all(self):
        def never(*args):
            raise AssertionError("killpg must not be called for an exited service")

        with self.assertRaises(AssertionError) as caught:
            self.new_cleanup(never, FakeService(exited=1))
        self.assertIn("original startup failure", str(caught.exception))
        self.assertIn("already exited with status 1", self.note)

    def test_R_REAL_4_a_live_group_is_killed(self):
        calls = []
        with self.assertRaises(AssertionError):
            self.new_cleanup(lambda pid, sig: calls.append((pid, sig)), FakeService())
        self.assertEqual([(FakeService.pid, signal.SIGKILL)], calls)


class StopEvidenceTests(unittest.TestCase):
    """D1720 R-REAL-4 (tests 1-2): a failed watchdog stop carries the record, the container state and the budget."""

    def test_R_REAL_4_the_budget_is_the_products_own_worst_case(self):
        from codex_agents import process_tree
        seconds, how = real_probe.stop_budget()
        self.assertEqual(process_tree.WATCHDOG_INTERVAL_SECONDS + process_tree.WATCHDOG_STOP_TOTAL_SECONDS, seconds)
        self.assertIn(f"{seconds:g} s", how)

    def test_R_REAL_4_the_evidence_names_record_state_labels_and_timing(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ("lnc_" + "a" * 32 + ".watchdog")).write_text('{"exit": 4, "outcome": "deadline"}')
            asked = []

            def call(*args, timeout=60):
                asked.append(args)
                return completed(0, '{"Status":"running"} labels={"cocolo.run":"x"}\n')

            text = real_probe.stop_evidence(call, "cocolo-test-" + "b" * 32, folder, killed_at=100.0, waited=20, now=121.5)
        self.assertIn("the watchdog did not stop the container", text)
        self.assertIn('"exit": 4', text)
        self.assertIn('"Status":"running"', text)
        self.assertIn("cocolo.run", text)
        self.assertIn("21.5 s from the service kill", text)
        self.assertIn("worst case", text)
        self.assertEqual("container", asked[0][0])

    def test_R_REAL_4_no_record_and_a_failing_podman_are_stated_never_raised(self):
        with tempfile.TemporaryDirectory() as folder:
            def call(*args, timeout=60):
                raise subprocess.TimeoutExpired("podman", 60)

            text = real_probe.stop_evidence(call, "cocolo-test-" + "b" * 32, folder, killed_at=time.monotonic(), waited=20)
        self.assertIn("no watchdog result record was written", text)
        self.assertIn("inspect unavailable: TimeoutExpired", text)

    def test_R_REAL_4_a_wait_shorter_than_the_worst_case_is_reported_not_edited(self):
        text = real_probe.stop_evidence(lambda *a, timeout=60: completed(0, "x"), "n", tempfile.gettempdir() + "/none",
                                        killed_at=0.0, waited=5, now=6.0)
        self.assertIn("SHORTER than the product's own worst case", text)


class RealTestsUseTheEvidenceTests(unittest.TestCase):
    """D1720: the real tests are wired to the helpers (real tests are skipped in CI, so pin the source)."""

    def source(self, name):
        return (Path(__file__).parent / name).read_text()

    def test_R_REAL_4_the_stop_tests_report_evidence_and_never_raise_from_cleanup(self):
        text = self.source("test_container_stop.py")
        self.assertIn("real_probe.stop_evidence(", text)
        self.assertIn("real_probe.end_service_group(service)", text)
        self.assertNotIn("os.killpg(service.pid", text)

    def test_R_REAL_4_the_launch_test_keeps_its_failure_and_prints_the_timestamps(self):
        text = self.source("test_container_launch_journal.py")
        self.assertIn("real_probe.end_service_group(service)", text)
        self.assertIn("[R-REAL-4] launch began at monotonic", text)
        self.assertIn("child start-up included", text)

    def test_R_REAL_4_the_orphan_test_reports_findings_and_decisions(self):
        text = self.source("test_health_containers.py")
        self.assertIn("self.sweep_decisions(", text)
        self.assertIn("[R-REAL-4] the sweep found", text)
        self.assertIn("deadline_problem", text)


if __name__ == "__main__":
    unittest.main()
