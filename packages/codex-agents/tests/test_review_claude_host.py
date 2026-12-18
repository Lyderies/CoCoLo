"""109v: learning-review steps run for a Claude primary; a Codex primary keeps the protected copy.

Real processes: an installed project and its protected runtime copy are provisioned, and review_runner's default
caller (`project_cli`) runs the real CLI it selects (runner_proc.run is never patched in the key cases).
"""
import contextlib
import os
from pathlib import Path
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import runner_proc
from test_framework import requirements

CLAUDE_ENV = {'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': '109v-claude-session'}
CODEX_ENV = {'CODEX_THREAD_ID': '109v-codex-thread'}
HOST_MARKERS = ('CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID',
                'COCOLO_CHILD_SESSION')


class ReviewCallerHostTests(unittest.TestCase):
    __why_not_scenario__ = ('The review caller runs the real installed or protected CLI as a child process with its real '
                            'gates; a whole learning-review scenario needs live provider children, so one review step '
                            'stands in for the worker, verify and finish steps, which share this caller.')
    def setUp(self):
        from tests import test_dupd1_service_launch as fixtures
        self.fixture = fixtures.ServiceLaunchTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.enterContext(self.fixture.located())
        self.project = self.fixture.installed()
        self.copy = self.fixture.protected(self.project)
        # The disposable account-location seam ProtectedRouteTests uses (test_u20_helper_corrections): the child
        # interpreter sees this test's HOME and no temporary-root refusal; every CLI gate and check stays real.
        home = self.fixture.home
        self.location_bootstrap = home / 'review-location.py'
        self.location_bootstrap.write_text(
            'import sys,runpy; from pathlib import Path; '
            'entry=sys.argv[1]; sys.argv=sys.argv[1:]; sys.path.append(str(Path(entry).parent)); '
            'from codex_agents import host_commands,session_guard; '
            f'session_guard.account_home=lambda:Path({str(home)!r}); '
            f'host_commands.account_home=lambda:Path({str(home)!r}); '
            'host_commands.temp_roots=lambda:set(); runpy.run_path(entry,run_name="__main__")')
        self.launches = []
        real = runner_proc.run

        def launch(argv, **options):
            # The selected CLI (argv[6]) runs for real, behind the location seam only.
            done = real([*argv[:6], str(self.location_bootstrap), *argv[6:]], **options)
            self.launches.append((list(argv), options.get('cwd'), done))
            return done
        self.launch = launch

    @contextlib.contextmanager
    def host(self, markers):
        saved = {name: os.environ.pop(name) for name in HOST_MARKERS if name in os.environ}
        try:
            with mock.patch.dict(os.environ, markers):
                yield
        finally:
            os.environ.update(saved)

    def validate(self):
        from codex_agents import review_runner
        # `inventory` is a primary-host command (same gates as every review step) that this fixture project can answer
        # with exit 0; `validate` exits 1 here because the fixture has no hooks or routing configuration.
        return review_runner.project_cli(self.project)('inventory', '--root', str(self.project))

    @requirements('CRV-1', 'CRV-3')
    def test_claude_primary_review_step_runs_the_real_project_cli(self):
        """Red on 0.8.108: the protected copy's session guard refuses a caller without CODEX_THREAD_ID (rc 2), so the
        first step is `review_step_unreadable`. Green: the step runs and returns the CLI's own reply."""
        with self.host(CLAUDE_ENV), mock.patch.object(runner_proc, 'run', side_effect=self.launch):
            reply = self.validate()
        seen = self.launches
        self.assertEqual(1, len(seen))
        self.assertNotIn(b'did not come from a Codex session', seen[0][2].stdout,
                         'the Codex-session guard refused a Claude primary')
        self.assertNotEqual({'ready': False, 'reason_code': 'review_step_unreadable'}, reply)
        self.assertIsInstance(reply, dict)
        self.assertIsInstance(reply.get('candidates'), list, reply)
        argv, cwd, _ = seen[0]
        self.assertEqual(str(self.project / '.codex/orchestration/cli.py'), argv[6])
        self.assertEqual(['-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null'], argv[1:6])
        self.assertEqual(self.project, Path(cwd))

    @requirements('CRV-2', 'CRV-3')
    def test_codex_primary_keeps_the_protected_copy_and_its_session_guard(self):
        """A Codex primary still runs the protected copy, whose session guard still decides (here: a thread with no
        session record is refused, so the reply is the unchanged `review_step_unreadable`)."""
        with self.host(CODEX_ENV), mock.patch.object(runner_proc, 'run', side_effect=self.launch):
            reply = self.validate()
        seen = [argv for argv, _, _ in self.launches]
        self.assertIn(b'session', self.launches[0][2].stdout, 'the protected copy session guard decides')
        self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable'}, reply)
        self.assertEqual([str(self.copy / '.codex/orchestration/cli.py')], [argv[6] for argv in seen])

    @requirements('CRV-3')
    def test_unknown_or_ambiguous_host_keeps_the_protected_copy(self):
        for markers in ({}, {**CLAUDE_ENV, **CODEX_ENV}, {'CLAUDECODE': '1'}):
            with self.subTest(markers=sorted(markers)):
                with self.host(markers), mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(
                        0, b'{}', b'', False, False)) as run:
                    self.validate()
                self.assertEqual(str(self.copy / '.codex/orchestration/cli.py'), run.call_args.args[0][6])

    @requirements('CRV-4')
    def test_a_child_session_with_claude_markers_is_still_refused(self):
        with self.host({**CLAUDE_ENV, 'COCOLO_CHILD_SESSION': '1'}), \
                mock.patch.object(runner_proc, 'run', side_effect=self.launch):
            reply = self.validate()
        self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable'}, reply)
        self.assertEqual(str(self.copy / '.codex/orchestration/cli.py'), self.launches[0][0][6])
        self.assertIn(b'child session cannot run the primary-host commands', self.launches[0][2].stdout)

    @requirements('CRV-2', 'CRV-3')
    def test_a_protected_runtime_never_selects_the_project_cli(self):
        """Inside a protected copy the caller keeps the protected copy, whatever the host markers say."""
        from codex_agents import installed_helpers
        runtime = self.copy / '.codex/orchestration'
        with self.host(CLAUDE_ENV), mock.patch.object(installed_helpers, 'RUNTIME_ROOT', runtime), \
                mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(0, b'{}', b'', False, False)) as run:
            self.validate()
        self.assertEqual(str(runtime / 'cli.py'), run.call_args.args[0][6])


if __name__ == '__main__':
    unittest.main()
