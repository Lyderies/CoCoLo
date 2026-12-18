"""S47E-R2: personal instructions refuse a launch; only disposable homes are used."""
# ruff: noqa: I001 -- support bootstraps the native package.
import os
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from tests import support
from tests.test_s1_child_launch import isolated_owner_state
from test_framework import requirements
from codex_agents import child_launch, refusal_steps
from codex_agents.adapters.codex_runner import CodexTransport

REASON = 'codex_personal_instructions_present'
WHY = 'Exercises the production launch boundary and transport with disposable homes; no provider or socket starts.'
PATHS = ('bridge', 'gate', 'runner', 'runner-resume', 'restricted', 'observation', 'billing', 'container')


class PersonalInstructionsTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='s47e-r2-'))).resolve()
        self.enterContext(isolated_owner_state(self.home))
        self.env = {'HOME': str(self.home), 'CODEX_HOME': str(self.home / 'codex')}
        Path(self.env['CODEX_HOME']).mkdir()
        self.enterContext(mock.patch.dict(os.environ, self.env))
        self.enterContext(mock.patch.object(child_launch.pwd, 'getpwuid',
            return_value=SimpleNamespace(pw_dir=str(self.home), pw_name='fixture')))

    def build(self, path, env=None):
        argv = ['/fake/codex', 'exec', '--ignore-user-config', '--ignore-rules', '--json', '-']
        if path in ('gate', 'observation'):
            argv = ['/fake/codex', 'app-server', '--listen', 'stdio://']
        if path == 'runner-resume':
            argv.insert(2, 'resume')
        return child_launch.child_launch('codex', argv, self.env if env is None else env,
                                        path='runner' if path == 'runner-resume' else path, container_home=self.env['CODEX_HOME'])

    @requirements('S47E-R2-1', 'S47E-R2-2', why_not_scenario=WHY)
    def test_every_path_refuses_unsafe_personal_files_before_spawn(self):
        for name in ('AGENTS.md', 'AGENTS.override.md'):
            for kind in ('content', 'symlink', 'directory', 'unreadable', 'stat-denied', 'fifo'):
                file = Path(self.env['CODEX_HOME']) / name
                for path in PATHS:
                    with self.subTest(name=name, kind=kind, path=path):
                        if kind == 'symlink':
                            file.symlink_to(self.home / 'absent')
                        elif kind == 'directory':
                            file.mkdir()
                        elif kind == 'fifo':
                            os.mkfifo(file)
                        else:
                            file.write_text('private instructions' if kind == 'content' else '')
                            if kind == 'unreadable':
                                file.chmod(0)
                        try:
                            original = os.lstat
                            def lstat(target, *args, **kwargs):
                                if kind == 'stat-denied' and Path(target) == file:
                                    raise PermissionError('fixture')
                                return original(target, *args, **kwargs)
                            with mock.patch.object(child_launch.os, 'lstat', side_effect=lstat), \
                                    mock.patch('subprocess.Popen') as spawn:
                                with self.assertRaises(ValueError) as caught:
                                    self.build(path)
                                self.assertEqual(REASON, getattr(caught.exception, 'reason_code', None))
                                self.assertEqual(f'Your personal Codex instructions file {file} has content; '
                                    'CoCoLo helpers must not read it. Empty it or move it, then try again.',
                                    getattr(caught.exception, 'message', None))
                                spawn.assert_not_called()
                        finally:
                            if kind == 'directory':
                                file.rmdir()
                            else:
                                file.unlink()

    @requirements('S47E-R2-2', 'S47E-R2-4', why_not_scenario=WHY)
    def test_missing_and_empty_regular_files_keep_argv_environment_and_bytes(self):
        for path in PATHS:
            before = self.build(path)
            files = [Path(self.env['CODEX_HOME']) / n for n in ('AGENTS.md', 'AGENTS.override.md')]
            for file in files:
                file.touch()
            identities = [file.stat() for file in files]
            with mock.patch('builtins.open', side_effect=AssertionError('must not read instruction content')):
                after = self.build(path)
            self.assertEqual(before, after)
            self.assertEqual(identities, [file.stat() for file in files])
            for file in files:
                file.unlink()

    @requirements('S47E-R2-1', 'S47E-R2-4', why_not_scenario=WHY)
    def test_child_home_selection_uses_explicit_environment_and_default_home(self):
        default = self.home / '.codex'
        default.mkdir()
        (default / 'AGENTS.md').write_text('private')
        self.build('restricted')  # explicit clean CODEX_HOME wins
        with self.assertRaises(ValueError):
            self.build('restricted', {'HOME': str(self.home)})
        with self.assertRaises(ValueError):
            self.build('restricted', {})  # password-database fallback, patched to the disposable home

    @requirements('S47E-R2-1', 'S47E-R2-2', why_not_scenario=WHY)
    def test_runner_rechecks_actual_home_on_resume_and_blocks_without_retry(self):
        transport = CodexTransport({})
        transport.start('fixture', 'high', self.home, self.env)
        transport.thread_id = '12345678-1234-1234-1234-123456789abc'
        file = Path(self.env['CODEX_HOME']) / 'AGENTS.md'
        file.write_text('private')
        with mock.patch('codex_agents.adapters.codex_runner.orch_proc.ProcGroup') as spawn:
            with self.assertRaises(ValueError) as caught:
                transport.send('resume')
            self.assertEqual(REASON, getattr(caught.exception, 'reason_code', None))
            self.assertEqual(REASON, (transport.blocked or {}).get('reason'))
            transport.pump()
            spawn.assert_not_called()
        self.assertIsNone(transport.poll(0))  # no crash/EOF event
        transport.close(0, 0, 0, 0)

    @requirements('S47E-R2-3', why_not_scenario=WHY)
    def test_reason_registration_and_release_documentation(self):
        from codex_agents import codex_worker, dispatch_api, preparation_reasons
        self.assertIn(REASON, preparation_reasons.PREPARATION_STAGE_REASONS)
        self.assertIn(REASON, dispatch_api.CAUSE_DETAILS)
        self.assertIn(REASON, dispatch_api._OUTCOMES)
        self.assertIn(REASON, codex_worker._OUTCOMES)
        self.assertIn('Empty', refusal_steps.EXACT.get(REASON, ''))
        root = support.ORCHESTRATION_ROOT.parents[4]
        for name in ('docs/security-model.md', 'docs/requirements/s47e/EVIDENCE.md', 'CHANGELOG.md'):
            self.assertIn(REASON, (root / name).read_text())
        self.assertIn('enforced by refusal; separate helper home in 0.5.0',
                      (root / 'docs/security-model.md').read_text())

    @requirements('S47E-R2-2', why_not_scenario=WHY)
    def test_runner_initial_refusal_is_terminal_not_failed_start_retry(self):
        from tests.test_s32_runner import RunnerTests
        RunnerTests.setUp(self)
        runner = RunnerTests.runner(self)
        diagnostic = self.enterContext(mock.patch.object(runner, 'codex_unavailable_reason', return_value=None))
        (Path(self.env['CODEX_HOME']) / 'AGENTS.md').write_text('private')
        with mock.patch('codex_agents.adapters.codex_runner.orch_proc.ProcGroup') as spawn:
            self.assertFalse(runner.begin_session('codex', 'gpt-6.1-sol', 'high', 'go'))
            self.assertEqual(REASON, runner._stop)
            diagnostic.assert_not_called()
            self.assertEqual([], runner.crash_times)
            self.assertFalse(runner.failed_start('codex', 'gpt-6.1-sol', 'high', 'go'))
            spawn.assert_not_called()

    @requirements('S47E-R2-1', 'S47E-R2-2', why_not_scenario=WHY)
    def test_relative_home_cannot_check_a_different_working_directory(self):
        with self.assertRaises(ValueError) as caught:
            self.build('restricted', {'HOME': str(self.home), 'CODEX_HOME': 'relative-home'})
        self.assertEqual(REASON, getattr(caught.exception, 'reason_code', None))

    @requirements('S47E-R2-1', 'S47E-R2-2', why_not_scenario=WHY)
    def test_observation_refusal_survives_worker_owner_and_is_not_retryable(self):
        from tests.test_account_observation import AccountObservationTests
        from codex_agents import account_observation, account_billing_jobs, learning_contracts
        from codex_agents.provider_observation_contracts import ObservationError
        fixture = AccountObservationTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        reservation = fixture.reserve()
        (Path(self.env['CODEX_HOME']) / 'AGENTS.md').write_text('private')
        adapter = SimpleNamespace(observe_snapshot=lambda **kwargs: self.build('observation'))
        with mock.patch('codex_agents.installed_catalogue.provider_adapter', return_value=adapter):
            completion = account_observation.run_observation_probe(reservation.capture)
        self.assertEqual(REASON, completion.reason)
        with self.assertRaises(ObservationError) as caught:
            fixture.owner.complete(reservation, completion)
        self.assertEqual(REASON, caught.exception.reason_code)
        self.assertNotIn(REASON, account_billing_jobs.RETRIED_OBSERVATION_REASONS)
        self.assertIn(REASON, learning_contracts.OBSERVATION_UNAVAILABLE_REASONS)

    @requirements('S47E-R2-3', why_not_scenario=WHY)
    def test_launch_digest_and_public_builder_inventory_are_unchanged(self):
        from tests.s47c_launch import launch
        from tests.test_s1_child_launch import launches
        self.assertEqual('f85756798c989f4cdaeeb9ac1cbf0ea673bf9896e0099612ab32eca583a0b8af',
                         launch('codex')['launch_digest'])
        rows = launches(self.home)
        self.assertEqual({'bridge/worker/client-check', 'runner', 'runner-resume', 'container', 'gate', 'observation',
                          'billing-profile-on-runner-argv'},
                         {path for provider, path, _, model in rows if provider == 'codex' and model})

    @requirements('S47E-R2-1', 'S47E-R2-2', why_not_scenario=WHY)
    def test_bridge_worker_uses_actual_environment_and_returns_terminal_refusal(self):
        from codex_agents import bridge, providers, codex_worker
        from codex_agents.adapters.codex import CodexAdapter
        from tests.learning_support import assignment
        private = Path(self.env['CODEX_HOME']) / 'AGENTS.md'
        private.write_text('private')
        route = {'model': 'gpt-6.1-sol', 'effort': 'high'}
        args = dict(ledger=None, project_id='fixture', route=route, assignment=assignment(), export=self.home,
            control=self.home, schema=b'{"type":"object"}', environ={}, deadline_seconds=1, executable='/fake/codex',
            worker_result_path=None, role_prompt='task', _execution=None, raw_answer=None)
        with mock.patch.object(bridge, 'client_environment', return_value=self.env), \
                mock.patch.object(bridge, 'run_child') as spawn:
            result, report = CodexAdapter().bridge_run_codex(bridge, **args)
            spawn.assert_not_called()
        self.assertIsNone(result)
        self.assertEqual(REASON, report['outcome'])
        self.assertEqual(REASON, json.loads(codex_worker._safe_report(report, 'codex'))['outcome'])
        result, _, fenced, _, terminal, _ = bridge.prepare_dispatch_result(args['assignment'], result, report)
        self.assertTrue(fenced)
        self.assertEqual('failed', terminal)
        self.assertIn('~/codex/AGENTS.md', result['summary'])  # existing result scrubber abbreviates HOME
        # The production environment strips caller overrides. Preparation checks that same home before diagnostics.
        default = self.home / '.codex'
        default.mkdir(exist_ok=True)
        (default / 'AGENTS.md').write_text('private')
        with mock.patch.object(bridge, 'codex_exec_options') as diagnostic:
            self.assertEqual(REASON, CodexAdapter().preparation_refusal(
                bridge, {'CODEX_HOME': str(self.home / 'irrelevant')}, self.home, '/fake/codex', self.home))
            diagnostic.assert_not_called()
        self.assertEqual(str(self.home), providers.client_environment({}, self.home)['HOME'])

    @requirements('S47E-R2-1', 'S47E-R2-2', why_not_scenario=WHY)
    def test_launch_validation_raises_instead_of_returning_an_ignored_reason(self):
        from codex_agents import bridge
        from codex_agents.adapters.codex import CodexAdapter
        default = self.home / '.codex'
        default.mkdir()
        (default / 'AGENTS.md').write_text('private')
        with mock.patch.object(bridge, 'codex_exec_options') as diagnostic:
            with self.assertRaises(ValueError) as caught:
                CodexAdapter().validate_launch_client(bridge, {}, '/fake/codex', {}, self.home)
            self.assertEqual(REASON, getattr(caught.exception, 'reason_code', None))
            diagnostic.assert_not_called()
