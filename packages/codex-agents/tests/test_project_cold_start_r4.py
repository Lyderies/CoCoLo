"""R4 (probe-reuse analysis, T5): concurrent opens on a cold project all open.

Two CLI processes ask for an orchestration on a project whose service is not running. Both must
be answered by the one service that starts; neither may report the service unavailable.
"""
import contextlib
import subprocess
import threading
import unittest

from tests import test_project_service_startup as startup
from test_framework import requirements


class ColdStartConcurrentOpenTests(unittest.TestCase):
    setUp = startup.ProjectServiceStartupTests.setUp
    hosts = startup.ProjectServiceStartupTests.hosts
    stop_hosts = startup.ProjectServiceStartupTests.stop_hosts
    env = startup.ProjectServiceStartupTests.__dict__['env']
    cli_command = startup.ProjectServiceStartupTests.cli_command

    # A smoke test: the interleaving is left to the OS, so it can pass on old code. The gate for the
    # interleaving is LostStartWaitsForTheWinnerTests below, which is deterministic.
    def test_T5_smoke_two_concurrent_opens_on_a_cold_project_both_open(self):
        for round_ in range(6):
            project = self.base / f'cold{round_}'
            (project / '.git').mkdir(parents=True)
            self.ledger.register_project(project)
            barrier, results = threading.Barrier(2), []

            def run(index):
                barrier.wait()
                done = subprocess.run(self.cli_command('learning-open-orchestration', '--request-id',
                    f'r4-{round_}-{index}', project=project), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    env=self.env(), timeout=40, check=False)
                results.append((done.returncode, (done.stdout + done.stderr).decode(errors='replace')))
            threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual([0, 0], sorted(code for code, _ in results), (round_, results))
            self.stop_hosts()


class LostStartWaitsForTheWinnerTests(unittest.TestCase):
    """Deterministic: a start whose host ended at once (it lost to another start's host, which holds no
    host lock yet) waits for that host instead of reporting the project unserved."""

    def run_start(self, reason, serves_after):
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock
        from codex_agents import project_host_client as client
        calls = []

        class Clock:  # injected time: sleeping advances it, nothing really waits
            now = 1000.0

            def monotonic(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds
        clock = Clock()

        def serving():
            calls.append(1)
            return len(calls) > serves_after
        with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as base:
            report_path = Path(base) / 'report.json'
            report_path.write_text(json.dumps({'ready': False, 'reason_code': reason}))
            state = mock.Mock(root=Path(base))
            with mock.patch.object(client, 'time', clock), \
                    mock.patch.object(client.os, 'posix_spawn', return_value=4242), \
                    mock.patch.object(client.os, 'waitpid', return_value=(4242, 0)), \
                    mock.patch.object(client, '_host_alive', return_value=None), \
                    mock.patch.object(client, 'runtime_directory', return_value=Path(base)):
                return client._spawn_and_wait(state, Path('host.py'), Path(base), serving, 5, [], report_path, {})

    def test_T5_a_start_that_lost_before_the_winner_took_the_host_lock_waits_for_it(self):
        for reason in ('history_writer_busy', 'history_service_unavailable'):
            self.assertIs(True, self.run_start(reason, serves_after=40), reason)

    def test_T5_a_start_that_failed_for_another_reason_does_not_wait(self):
        self.assertIs(False, self.run_start('history_incompatible', serves_after=40))


class HostStartWaitTests(unittest.TestCase):
    """108g HS-WAIT-1/2: a spawned host that is alive and has not failed is waited for up to 60 s; one that
    exited is refused at once. Deterministic: an injected clock, no process, no real wait."""

    def start(self, *, serves_after, exited):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from codex_agents import project_host_client as client

        class Clock:
            now = 1000.0

            def monotonic(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds
        clock = Clock()

        @contextlib.contextmanager
        def entry(_entry, _root):
            yield Path('host.py')
        with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as base:
            state_root, project = Path(base) / 'state', Path(base) / 'project'
            state_root.mkdir(mode=0o700)
            project.mkdir()
            hinted = (None, None, True)
            with mock.patch.object(client, 'time', clock), \
                    mock.patch.object(client, '_service_entry', entry), \
                    mock.patch.object(client, '_hinted_host',
                                      side_effect=lambda *a, **k: hinted if clock.now >= 1000.0 + serves_after else None), \
                    mock.patch.object(client.os, 'posix_spawn', return_value=4242), \
                    mock.patch.object(client.os, 'waitpid', return_value=(4242 if exited else 0, 0)), \
                    mock.patch.object(client, '_host_alive', return_value=None), \
                    mock.patch.object(client, 'runtime_directory', return_value=Path(base)):
                served = client.ensure_project_host(state_root, Path(base), project)
        return served, clock.now - 1000.0

    @requirements('HS-WAIT-1', why_not_scenario='Deterministic injected clock and fake spawn; the real process start is covered by test_project_service_startup.')
    def test_HS_WAIT_1_a_live_host_that_publishes_after_eight_seconds_is_waited_for(self):
        self.assertEqual(True, self.start(serves_after=30.0, exited=False)[0])

    @requirements('HS-WAIT-1', why_not_scenario='Deterministic injected clock and fake spawn; the real process start is covered by test_project_service_startup.')
    def test_HS_WAIT_1_a_live_host_that_never_publishes_is_refused_after_sixty_seconds(self):
        served, waited = self.start(serves_after=10_000.0, exited=False)
        self.assertEqual(False, served)
        self.assertTrue(59.0 <= waited <= 61.0, waited)

    @requirements('HS-WAIT-2', why_not_scenario='Deterministic injected clock and fake spawn; the real process start is covered by test_project_service_startup.')
    def test_HS_WAIT_2_a_host_that_exited_is_refused_at_once(self):
        served, waited = self.start(serves_after=10_000.0, exited=True)
        self.assertEqual(False, served)
        self.assertLess(waited, 1.0)

    def wait(self, *, other_host, serves_after, contended_reason=None):
        """_spawn_and_wait for a host that exited at once: `other_host` is what `_host_alive` says of the project's
        host lock (True = another live host holds it, None = nobody does). Returns (served, seconds waited)."""
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock
        from codex_agents import project_host_client as client

        class Clock:
            now = 1000.0

            def monotonic(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds
        clock = Clock()
        with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as base:
            report_path = Path(base) / 'report.json'
            report_path.write_text(json.dumps({'ready': False, 'reason_code': contended_reason}) if contended_reason else '{}')
            with mock.patch.object(client, 'time', clock), \
                    mock.patch.object(client.os, 'posix_spawn', return_value=4242), \
                    mock.patch.object(client.os, 'waitpid', return_value=(4242, 0)), \
                    mock.patch.object(client, '_host_alive', return_value=other_host), \
                    mock.patch.object(client, 'runtime_directory', return_value=Path(base)):
                served = client._spawn_and_wait(mock.Mock(root=Path(base)), Path('host.py'), Path(base),
                                                lambda: clock.now >= 1000.0 + serves_after, 60.0, [], report_path, {})
        return served, clock.now - 1000.0

    @requirements('HS-WAIT-2', why_not_scenario='Deterministic injected clock and fake spawn; the real process start is covered by test_project_service_startup.')
    def test_HS_WAIT_2_CI2_a_start_whose_host_ended_waits_for_another_live_host_that_publishes_after_eight_seconds(self):
        self.assertEqual(True, self.wait(other_host=True, serves_after=30.0)[0])

    @requirements('HS-WAIT-2', why_not_scenario='Deterministic injected clock and fake spawn; the real process start is covered by test_project_service_startup.')
    def test_HS_WAIT_2_CI2_another_live_host_that_never_publishes_is_waited_for_up_to_the_sixty_second_deadline(self):
        served, waited = self.wait(other_host=True, serves_after=10_000.0)
        self.assertEqual(False, served)
        self.assertTrue(59.0 <= waited <= 61.0, waited)

    @requirements('HS-WAIT-2', why_not_scenario='Deterministic injected clock and fake spawn; the real process start is covered by test_project_service_startup.')
    def test_HS_WAIT_2_R4_a_collision_with_no_live_host_waits_only_the_three_second_grace(self):
        served, waited = self.wait(other_host=None, serves_after=10_000.0, contended_reason='history_writer_busy')
        self.assertEqual(False, served)
        self.assertTrue(2.9 <= waited <= 3.2, waited)


if __name__ == '__main__':
    unittest.main()
