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

    def __init__(self, exited=None, waits=None, kills=None):
        self.exited, self.returncode, self.killed = exited, exited, False
        self.waits, self.kills, self.stdout, self.stderr = waits, kills, None, None

    def poll(self):
        return self.exited

    def kill(self):
        if self.kills is not None:
            raise self.kills
        self.killed = True

    def wait(self, timeout=None):
        if self.waits is not None:
            raise self.waits
        return 0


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
        self.assertIn("members may remain", self.note)  # D1723 M1b: a reaped leader's group is not ours; say so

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


class WatchdogPinningTests(unittest.TestCase):
    """D1721 R-REAL-5 (no process, no Podman): the container watchdog launch carries the engine fingerprint as a literal."""

    HELPER = "/copy/.codex/orchestration/codex_agents/process_tree.py"

    def launch(self):
        import sys
        return [sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", self.HELPER, "42", "birth", "1.0",
                "--container", "{}"]

    def test_R_REAL_5_the_watchdog_launch_records_the_engine_digest_as_a_literal(self):
        command = real_probe.watchdog_command(self.launch(), "/engine/podman", "d" * 64)
        self.assertIn("-c", command)
        script = command[command.index("-c") + 1]
        self.assertIn("installed_helpers.ENGINE_DIGESTS = {'/engine/podman': '" + "d" * 64 + "'}", script)
        self.assertIn("sys.path.insert(0, '/copy/.codex/orchestration')", script)  # the verified copy, not the source tree
        self.assertEqual(["--container", "{}"], command[-2:])
        self.assertEqual(["42", "birth", "1.0"], command[command.index("-c") + 2:command.index("--container")])
        self.assertNotIn(self.HELPER, command)

    def test_R_REAL_5_no_environment_variable_and_no_other_command_is_touched(self):
        import sys
        other = [sys.executable, "-I", self.HELPER, "42"]  # not the container watchdog
        self.assertEqual(other, real_probe.watchdog_command(other, "/e", "d" * 64))
        podman = ["/engine/podman", "ps"]
        self.assertEqual(podman, real_probe.watchdog_command(podman, "/e", "d" * 64))
        self.assertNotIn("environ", "".join(real_probe.watchdog_command(self.launch(), "/e", "d" * 64)))

    def test_R_REAL_5_the_pinned_popen_rewrites_only_the_watchdog_and_stays_a_popen(self):
        seen = []

        class Recording:
            def __init__(self, command, *args, **kwargs):
                seen.append(command)

        pinned = real_probe.watchdog_pinning_popen(Recording, "/engine/podman", "d" * 64)
        self.assertTrue(issubclass(pinned, Recording))
        pinned(self.launch(), env={})
        pinned(["/bin/echo", "x"])
        self.assertIn("-c", seen[0])
        self.assertEqual(["/bin/echo", "x"], seen[1])

    def test_R_REAL_5_every_real_class_and_service_child_pins_the_watchdog_launch(self):
        import inspect
        self.assertIn("watchdog_pinning_popen(", inspect.getsource(real_probe.pin_test_engine))
        self.assertIn("watchdog_pinning_popen(", inspect.getsource(real_probe.patch_in_child))


class CleanupNeverReplacesTheFailureTests(unittest.TestCase):
    """D1723 (M1a, M-cleanup): the whole cleanup sequence (group kill, bounded reap, stream close) records every OSError and
    TimeoutExpired in a note, and the note joins the failure the test reports."""

    def failing(self, service, killpg):
        with mock.patch.object(os, "killpg", killpg):
            with real_probe.service_cleanup(service):
                raise AssertionError("the original failure")

    def caught(self, service, killpg):
        with self.assertRaises(AssertionError) as caught:
            self.failing(service, killpg)
        return caught.exception

    def test_R_REAL_4_the_cleanup_note_is_added_to_the_reported_failure(self):
        error = self.caught(FakeService(), lambda *a: None)
        self.assertEqual("the original failure", str(error))
        self.assertTrue(any("process group was killed" in note for note in error.__notes__), error.__notes__)

    def test_R_REAL_4_a_reaped_leader_is_not_signalled_and_the_failure_says_members_may_remain(self):
        def never(*args):
            raise AssertionError("a reaped leader's pid must never be signalled")

        error = self.caught(FakeService(exited=0), never)
        self.assertTrue(any("members may remain" in note for note in error.__notes__), error.__notes__)

    def test_R_REAL_4_an_other_oserror_from_the_group_kill_falls_back_and_keeps_the_failure(self):
        def broken(*args):
            raise OSError(22, "Invalid argument")

        service = FakeService()
        error = self.caught(service, broken)
        self.assertEqual("the original failure", str(error))
        self.assertTrue(service.killed)
        self.assertTrue(any("Invalid argument" in note for note in error.__notes__), error.__notes__)

    def test_R_REAL_4_a_service_that_will_not_die_is_a_timeout_note_not_an_exception(self):
        service = FakeService(waits=subprocess.TimeoutExpired("service", 10), kills=OSError(1, "no"))
        error = self.caught(service, self.refused_group)
        self.assertEqual("the original failure", str(error))
        notes = " ".join(error.__notes__)
        self.assertIn("not reaped within 10 s", notes)
        self.assertIn("could not be killed either", notes)

    def test_R_REAL_4_an_oserror_from_the_wait_and_the_stream_close_are_notes_too(self):
        class Stream:
            def close(self):
                raise OSError(9, "bad stream")

        service = FakeService(waits=OSError(10, "no child"))
        service.stdout = Stream()
        error = self.caught(service, lambda *a: None)
        notes = " ".join(error.__notes__)
        self.assertIn("no child", notes)
        self.assertIn("bad stream", notes)

    def test_R_REAL_4_a_passing_body_keeps_the_note_and_raises_nothing(self):
        with mock.patch.object(os, "killpg", lambda *a: None):
            with real_probe.service_cleanup(FakeService()) as cleanup:
                pass
        self.assertIn("process group was killed", cleanup.note)

    def test_R_REAL_4_a_passing_body_with_a_service_that_cannot_be_reaped_fails_the_test_with_the_note(self):
        service = FakeService(waits=subprocess.TimeoutExpired("service", 10))
        with mock.patch.object(os, "killpg", lambda *a: None):
            with self.assertRaises(AssertionError) as caught:
                with real_probe.service_cleanup(service):
                    pass  # the body passed
        self.assertIn("not reaped within 10 s", str(caught.exception))

    def test_R_REAL_4_a_passing_body_with_a_stream_that_cannot_close_fails_the_test(self):
        class Stream:
            def close(self):
                raise OSError(9, "bad stream")

        service = FakeService()
        service.stdout = Stream()
        with mock.patch.object(os, "killpg", lambda *a: None):
            with self.assertRaises(AssertionError) as caught:
                with real_probe.service_cleanup(service):
                    pass
        self.assertIn("bad stream", str(caught.exception))

    def test_R_REAL_4_a_passing_body_with_a_harmless_note_still_passes(self):
        with mock.patch.object(os, "killpg", self.refused_group):  # refused group, fallback kill, clean reap
            with real_probe.service_cleanup(FakeService()) as cleanup:
                pass
        self.assertIn("refused", cleanup.note)
        with real_probe.service_cleanup(FakeService(exited=0)) as cleanup:  # already reaped: members may remain
            pass
        self.assertIn("members may remain", cleanup.note)

    @staticmethod
    def refused_group(*args):
        raise PermissionError(1, "Operation not permitted")


class CheckedCleanupAndExistsTests(unittest.TestCase):
    """D1723 (M-health, M-exists): a per-container cleanup and an existence check never read a podman failure as absent."""

    def test_R_REAL_2_removing_a_container_raises_on_a_connection_failure_rc_125(self):
        with self.assertRaises(real_probe.PodmanFailed):
            real_probe.remove_container(lambda *args: completed(125, "", "Cannot connect to Podman"), "cocolo-test-x")

    def test_R_REAL_2_removing_a_container_tolerates_only_real_absence_and_success(self):
        real_probe.remove_container(lambda *args: completed(1, "", "Error: no such container cocolo-test-x"), "cocolo-test-x")
        real_probe.remove_container(lambda *args: completed(0), "cocolo-test-x")

    def test_R_REAL_2_the_health_test_registers_the_checked_cleanup_and_it_raises_on_rc_125(self):
        from tests.test_health_containers import RealPodmanTests
        case = RealPodmanTests("test_real_an_orphan_cocolo_test_container_is_stopped_and_removed_and_a_live_one_is_kept")
        identity = mock.Mock(labels={"a": "b"})
        identity.name = "cocolo-test-health"
        case.runtime, case.created = mock.Mock(identity=lambda token: identity), set()
        case.podman = lambda *args, **kwargs: completed(0, "container-id")
        with mock.patch.object(case, "addCleanup") as register:
            case.container("lnc_" + "a" * 32)
        function, *arguments = register.call_args.args
        self.assertIs(real_probe.remove_container, function)
        self.assertEqual("cocolo-test-health", arguments[-1])
        with self.assertRaises(real_probe.PodmanFailed):  # the registered cleanup, given a dead engine
            function(lambda *args: completed(125, "", "Cannot connect"), arguments[-1])

    def test_R_REAL_2_exists_raises_on_rc_125_and_reads_only_0_and_1(self):
        self.assertTrue(real_probe.exists(lambda *args: completed(0), "n"))
        self.assertFalse(real_probe.exists(lambda *args: completed(1), "n"))
        with self.assertRaises(real_probe.PodmanFailed):
            real_probe.exists(lambda *args: completed(125, "", "Cannot connect to Podman"), "n")

    def test_R_REAL_2_both_real_classes_answer_exists_through_the_checked_helper(self):
        from tests.test_container_launch_journal import RealContainerLaunchTests
        from tests.test_container_stop import RealContainerStopTests
        for case in (RealContainerStopTests, RealContainerLaunchTests):
            instance = case.__new__(case)
            instance.podman = lambda *args, **kwargs: completed(125, "", "Cannot connect to Podman")
            with self.assertRaises(real_probe.PodmanFailed, msg=case.__name__):
                instance.exists("cocolo-test-x")


class EvidenceRunnerTests(unittest.TestCase):
    """D1721 R-REAL-5 (no Podman): the evidence client reports the create's engine timeout and the container's State before a
    removal, never raises, and passes every command through unchanged."""

    def run_with(self, calls, answer):
        from codex_agents import container_runtime as cr
        lines, seen = [], []

        def fake(self, args, timeout):
            seen.append(list(args))
            return answer(list(args))

        client = real_probe.runner("/nonexistent/podman", evidence=lines.append)
        with mock.patch.object(cr.SubprocessPodman, "__call__", fake):
            for args in calls:
                client(args, 5)
        return lines, seen

    def test_R_REAL_5_the_create_timeout_and_the_state_before_the_first_removal_are_reported(self):
        state = '{"ExitCode":137,"Error":"","FinishedAt":"2026-12-14T00:00:01Z","OOMKilled":false} timeout=1'
        lines, seen = self.run_with(
            [["create", "--timeout=1", "image"], ["rm", "--force", "--time=0", "cocolo-test-x"],
             ["rm", "--force", "--time=0", "cocolo-test-x"]],
            lambda args: completed(0, state if args[:1] == ["container"] else ""))
        self.assertEqual("podman create carries ['--timeout=1']", lines[0])
        self.assertEqual(2, len(lines))  # the second removal of the same container reports nothing more
        self.assertIn('"ExitCode":137', lines[1])
        self.assertIn("timeout=1", lines[1])
        self.assertEqual(["create", "--hostname=" + real_probe.HOSTNAME, "--timeout=1", "image"], seen[0])
        self.assertEqual(["rm", "--force", "--time=0", "cocolo-test-x"], seen[2])

    def test_R_REAL_5_the_evidence_inspect_is_bounded_so_it_cannot_delay_the_products_cleanup(self):
        from codex_agents import container_runtime as cr
        timeouts = {}

        def fake(self, args, timeout):
            timeouts[args[0]] = timeout
            return completed(0, "{}")

        client = real_probe.runner("/nonexistent/podman", evidence=lambda line: None)
        with mock.patch.object(cr.SubprocessPodman, "__call__", fake):
            client(["rm", "--force", "cocolo-test-z"], 60)
        self.assertLessEqual(timeouts["container"], 2)  # D1723: was 30 s, before the product's own rm
        self.assertEqual(60, timeouts["rm"])  # the forwarded command keeps its own timeout

    def test_R_REAL_5_a_hanging_inspect_delays_the_forwarded_command_by_at_most_two_seconds(self):
        from codex_agents import container_runtime as cr
        forwarded = {}

        def fake(self, args, timeout):
            if args[0] == "container":  # the engine hangs: the real timeout enforcement ends the wait
                subprocess.run(["/bin/sleep", "30"], timeout=timeout)
            forwarded.setdefault(args[0], time.monotonic())
            return completed(0)

        client = real_probe.runner("/nonexistent/podman", evidence=lambda line: None)
        with mock.patch.object(cr.SubprocessPodman, "__call__", fake):
            began = time.monotonic()
            client(["rm", "--force", "cocolo-test-hang"], 60)
        self.assertLessEqual(forwarded["rm"] - began, 2.5)  # the 2 s bound plus scheduling; was 30 s

    def test_R_REAL_5_an_inspect_that_fails_is_written_down_not_raised(self):
        def answer(args):
            if args[:1] == ["container"]:
                raise OSError("boom")
            return completed(0)

        lines, _ = self.run_with([["rm", "--force", "cocolo-test-y"]], answer)
        self.assertIn("evidence unavailable: OSError: boom", lines[0])

    def test_R_REAL_5_the_orphan_test_client_runs_in_the_import_time_environment(self):
        from tests.test_health_containers import Guarded
        snapshot = {"HOME": "/account/home", "TMPDIR": "/account/tmp"}
        with mock.patch.object(real_probe, "_IMPORT_PODMAN_ENVIRONMENT", snapshot), \
                mock.patch.dict(os.environ, {"HOME": "/fixture/home"}):
            self.assertEqual(snapshot, Guarded("/nonexistent/podman", set())._environment)

    def test_R_REAL_5_the_kept_container_carries_an_engine_timeout_inside_the_admitted_deadline(self):
        text = (Path(__file__).parent / "test_health_containers.py").read_text()
        self.assertIn("self.container(token, timeout=LIVE_ENGINE_TIMEOUT)", text)
        self.assertIn("LIVE_ENGINE_TIMEOUT = 300", text)
        self.assertIn("+ 600_000)", text)  # the admitted deadline the timeout must fit inside


class RealTestsUseTheEvidenceTests(unittest.TestCase):
    """D1720: the real tests are wired to the helpers (real tests are skipped in CI, so pin the source)."""

    def source(self, name):
        return (Path(__file__).parent / name).read_text()

    def test_R_REAL_4_the_stop_tests_report_evidence_and_never_raise_from_cleanup(self):
        text = self.source("test_container_stop.py")
        self.assertIn("real_probe.stop_evidence(", text)
        self.assertIn("real_probe.service_cleanup(service)", text)  # behaviour: CleanupNeverReplacesTheFailureTests
        self.assertIn("real_probe.STOP_WAIT_SECONDS", text)  # D1723 L6: one wait, shared with the evidence
        self.assertNotIn("os.killpg(service.pid", text)

    def test_R_REAL_4_the_launch_test_keeps_its_failure_and_prints_the_timestamps(self):
        text = self.source("test_container_launch_journal.py")
        self.assertIn("real_probe.service_cleanup(service)", text)
        self.assertIn("[R-REAL-4] launch began at monotonic", text)
        self.assertIn("child start-up included", text)

    def test_R_REAL_4_the_orphan_test_reports_findings_and_decisions(self):
        text = self.source("test_health_containers.py")
        self.assertIn("self.sweep_decisions(", text)
        self.assertIn("[R-REAL-4] the sweep found", text)
        self.assertIn("deadline_problem", text)


if __name__ == "__main__":
    unittest.main()
