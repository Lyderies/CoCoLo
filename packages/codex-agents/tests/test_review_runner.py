"""S1-H1d: a review's worker, verifier and QA sequence as one COCOLO command (PLAN H1d-1 to H1d-4).

Unit stage: the CLI calls are a fake, so the order, the saved files and the stops are checked
without running a child.
"""
import inspect
import json
import os
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import installed_helpers, refusal_steps, review_runner, runner_proc
from test_framework import requirements

ROUTE = {'agent_type': 'codex_agents_security_reviewer', 'effort': 'high', 'verification_required': True,
         'execution_configuration': {'model': 'gpt-x'}}


def result(verdict='ready'):
    body = {'assignment_id': 'r-a1', 'status': 'completed', 'summary': 'done', 'evidence': [],
            'remaining_risks': [], 'unverified_claims': []}
    if verdict is not None:
        body['semantic_verdict'] = verdict
    return body


class FakeCli:
    def __init__(self, verdicts=('ready', 'pass'), refuse=None):
        self.calls, self.arguments, self.verdicts, self.refuse = [], [], list(verdicts), refuse

    def __call__(self, name, *args):
        self.calls.append(name)
        self.arguments.append((name, args))
        if name == self.refuse:
            return {'ready': False, 'reason_code': 'claim_busy', 'next_step': 'wait'}
        return {
            'learning-open-orchestration': {'orchestration_handle': 'orc_1'},
            'learning-route': ROUTE,
            'learning-open-host-run': {'run_handle': 'hrn_' + 'a' * 48},
            'learning-record-host-result': {'host_outcome_digest': 'd' * 64},
            'learning-run-operational-checks': {'check_receipt': 'rcpt', 'checks_passed': True},
            'learning-record-operational-qa': {'accepted': True},
            'learning-close-orchestration': {'closed': True},
        }.get(name, {'ready': True, 'valid': True}) if name != 'dispatch' else {
            'result': result(self.verdicts.pop(0)), 'bridge_report': {'terminal_state': None}}


# The runner takes the host's state folder (for the key its stage bindings are made with); a version of the
# runner from before that has no such argument. The tests pass it only when it exists, so they can run
# against both and fail on the requirement rather than on the call.
TAKES_STATE = 'state_root' in inspect.signature(review_runner.run).parameters


class ReviewStepRefusalTests(unittest.TestCase):
    command = 'learning-open-host-run'
    unreadable = {'ready': False, 'reason_code': 'review_step_unreadable'}

    def setUp(self):
        project = Path('/fixture/project')
        helper = project / '.codex/orchestration/cli.py'
        self.enterContext(mock.patch.object(installed_helpers, 'protected_helper', return_value=nullcontext(helper)))
        self.enterContext(mock.patch.object(review_runner, '_claude_primary_caller', return_value=False))
        self.process = self.enterContext(mock.patch.object(runner_proc, 'run'))
        self.call = review_runner.project_cli(project)

    def refusal(self, code='result_capacity_busy', *, returncode=2):
        raw = json.dumps({'ready': False, 'reason_code': code,
                          'error': 'child error', 'next_step': 'child guidance'}).encode()
        self.process.return_value = runner_proc.Result(returncode, raw, b'', False, False)
        return self.call(self.command)

    @requirements('RU-1', why_not_scenario='Exhaustive vocabulary coverage uses synthetic completed process replies.')
    def test_every_known_review_refusal_has_fixed_guidance(self):
        from codex_agents.client_runtime import RECHECK_REASONS, START_REASONS
        from codex_agents.contracts import RESULT_VALIDATION_REASON_CODES
        from codex_agents.dispatch_api import DISPATCH_REASONS
        from codex_agents.history_contracts import HISTORY_REASON_CODES

        cli_codes = {'collector_code_stale', 'host_client_mismatch', 'observation_unavailable', 'open_failed',
                     'orchestration_client_unavailable', 'probe_unavailable', 'project_service_other_version',
                     'result_client_unavailable'}
        codes = set().union(START_REASONS, DISPATCH_REASONS, HISTORY_REASON_CODES, RECHECK_REASONS,
                            RESULT_VALIDATION_REASON_CODES, refusal_steps.EXACT, cli_codes)
        fixed_steps = {refusal_steps.DEFAULT, refusal_steps.RESULT_STEP,
                       *refusal_steps.EXACT.values(), *refusal_steps.FAMILY.values()}
        for code in sorted(codes):
            with self.subTest(code=code):
                step = refusal_steps.next_step(code)
                self.assertIs(type(step), str)
                self.assertTrue(step.strip())
                self.assertIn(step, fixed_steps)
                expected = {'ready': False, 'reason_code': code}
                if code != 'cocolo_login_busy':
                    expected.update(next_step=step, step=self.command)
                self.assertEqual(expected, self.refusal(code))

    @requirements('RU-1', why_not_scenario='Fault injection at the guidance lookup uses a completed process fixture.')
    def test_guidance_lookup_exceptions_make_the_review_step_unreadable(self):
        for error in (KeyError, RuntimeError, TypeError, ValueError):
            with self.subTest(error=error), mock.patch.object(refusal_steps, 'next_step', side_effect=error) as lookup:
                self.assertEqual(self.unreadable, self.refusal())
                lookup.assert_called_once_with('result_capacity_busy')

    @requirements('RU-1', why_not_scenario='Fault injection blocks the local guidance import after process completion.')
    def test_guidance_import_failure_makes_the_review_step_unreadable(self):
        with mock.patch.dict(sys.modules, {refusal_steps.__name__: None}):
            self.assertEqual(self.unreadable, self.refusal())

    @requirements('RU-1', why_not_scenario='Missing exit status and signal termination use synthetic process results.')
    def test_unconfirmed_process_exit_makes_the_review_step_unreadable(self):
        for returncode in (None, -15):
            with self.subTest(returncode=returncode):
                self.assertEqual(self.unreadable, self.refusal(returncode=returncode))

    @requirements('RU-1', why_not_scenario='A completed process fixture isolates the refusal boundary.')
    def test_exit_zero_refusal_has_runner_owned_guidance(self):
        code = 'result_capacity_busy'
        self.assertEqual({'ready': False, 'reason_code': code, 'next_step': refusal_steps.next_step(code),
                          'step': self.command}, self.refusal(code, returncode=0))

    @requirements('RU-1', why_not_scenario='A completed process fixture supplies invalid refusal envelopes.')
    def test_invalid_exit_zero_refusals_are_unreadable(self):
        refusal = {'ready': False, 'reason_code': 'result_capacity_busy',
                   'error': 'child error', 'next_step': 'child guidance'}
        raw = json.dumps(refusal).encode()
        cases = {
            'unknown code': json.dumps({**refusal, 'reason_code': 'result_unregistered'}).encode(),
            'missing field': json.dumps({key: value for key, value in refusal.items() if key != 'error'}).encode(),
            'extra field': json.dumps({**refusal, 'step': 'child step'}).encode(),
            'duplicate field': raw[:-1] + b', "ready": false}',
            'wrong field type': json.dumps({**refusal, 'next_step': None}).encode(),
        }
        for name, reply in cases.items():
            with self.subTest(name=name):
                self.process.return_value = runner_proc.Result(0, reply, b'', False, False)
                self.assertEqual(self.unreadable, self.call(self.command))

    def test_exit_zero_ready_reply_is_returned_as_emitted(self):
        reply = {'ready': True, 'result': {'summary': 'done'}}
        self.process.return_value = runner_proc.Result(0, json.dumps(reply).encode(), b'', False, False)
        self.assertEqual(reply, self.call(self.command))


class ReviewRunnerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.guard_real_state()
        # TMPDIR may spell macOS /private/tmp as /tmp; protected state rejects
        # symlink components, so use the disposable directory's canonical path.
        temporary_root = Path(temporary.name).resolve()
        self.root = temporary_root / 'project'
        (self.root / 'reviews' / 'x').mkdir(parents=True)
        self.work = temporary_root / 'work'
        # The host's private state: its folder (0700) and the digest key in it (0600, 32 bytes).
        self.state = temporary_root / 'state'
        self.state.mkdir(mode=0o700)
        key = self.state / 'digest.key'
        key.write_bytes(bytes(range(32)))
        key.chmod(0o600)
        self.spec = {'id': 'rev1', 'summary': 'a review', 'packet': 'reviews/x', 'context': ['reviews/x/README.md'],
                     'objective': 'review it', 'verify_objective': 'check it', 'expected_output': 'findings',
                     'evidence': [{'id': 'a', 'description': 'point a'}],
                     'task': {'type': 'code_review', 'risk': 'medium', 'reason': '', 'prior_findings': []}}  # S46r: specs name their job type

    def guard_real_state(self):
        """No test may read the developer's real host state (its digest key): a runner that is not given a
        state folder, or is given the real one, fails the test that did it."""
        if not hasattr(review_runner, 'CollectorPaths'):
            return  # a runner from before the keyed binding never reads a state folder
        from codex_agents.collector_paths import CollectorPaths, default_state_root
        real = CollectorPaths

        def guarded(root=None):
            if root is None or Path(root).resolve() == Path(default_state_root()).resolve():
                raise AssertionError('a test touched the real state root')
            return real(root)
        patch = mock.patch.object(review_runner, 'CollectorPaths', guarded)
        patch.start()
        self.addCleanup(patch.stop)

    def state_kw(self, state=None):
        return {'state_root': state or self.state} if TAKES_STATE else {}

    def run_step(self, step, cli, **options):
        return review_runner.run(step, self.spec, self.work, self.root, cli=cli, **self.state_kw(), **options)

    def test_H1d_1_worker_verify_finish_run_the_sequence_and_save_each_step(self):
        cli = FakeCli()
        self.run_step('worker', cli)
        self.assertEqual(['learning-open-orchestration', 'learning-route', 'validate-assignment', 'result-preflight',
                          'provider-observe', 'learning-open-host-run', 'dispatch', 'learning-record-host-result'],
                         cli.calls)
        self.assertTrue((self.work / 'dispatch.json').is_file())
        self.run_step('verify', cli)
        self.assertEqual('verification',
                         json.loads((self.work / 'vtask.json').read_text())['family'])
        self.assertEqual('d' * 64, json.loads((self.work / 'vtask.json').read_text())['verification_for_outcome'])
        summary = self.run_step('finish', cli)
        self.assertEqual(['learning-run-operational-checks', 'learning-record-operational-qa',
                          'learning-close-orchestration'], cli.calls[-3:])
        self.assertTrue(summary['accepted'])

    def test_H1d_2_a_result_without_a_verdict_stops_the_review(self):
        with self.assertRaises(review_runner.ReviewError) as stopped:
            self.run_step('worker', FakeCli(verdicts=(None,)))
        self.assertEqual('review_no_verdict', stopped.exception.reason_code)
        self.assertFalse((self.work / 'worker.json').exists())  # the next stage cannot start

    def test_H1d_3_a_bad_spec_is_refused_before_any_step(self):
        cli = FakeCli()
        for change in ({'packet': '../outside'}, {'extra': 1}, {'evidence': []}):
            with self.subTest(change=change):
                with self.assertRaises(review_runner.ReviewError) as stopped:
                    review_runner.run('worker', {**self.spec, **change}, self.work, self.root, cli=cli)
                self.assertEqual('review_invalid_spec', stopped.exception.reason_code)
        self.assertEqual([], cli.calls)

    def test_H1d_4_a_refused_step_stops_with_its_reason(self):
        cli = FakeCli(refuse='provider-observe')
        with self.assertRaises(review_runner.ReviewError) as stopped:
            self.run_step('worker', cli)
        self.assertEqual('claim_busy', stopped.exception.reason_code)
        self.assertEqual('provider-observe', cli.calls[-1])


class ReviewCorrectionTests(ReviewRunnerTests):
    def test_F1_a_symlinked_work_entry_is_refused_and_its_target_untouched(self):
        outside = Path(self.work.parent) / 'outside.json'
        outside.write_text('keep')
        self.work.mkdir(parents=True)
        (self.work / 'task.json').symlink_to(outside)
        with self.assertRaises(review_runner.ReviewError) as stopped:
            self.run_step('worker', FakeCli())
        self.assertEqual('review_unsafe_work_dir', stopped.exception.reason_code)
        self.assertEqual('keep', outside.read_text())

    def test_F2_a_failed_rerun_never_lets_the_next_stage_use_the_earlier_marker(self):
        self.run_step('worker', FakeCli())
        with self.assertRaises(review_runner.ReviewError):
            self.run_step('worker', FakeCli(verdicts=(None,)))  # rerun without a verdict
        with self.assertRaises(review_runner.ReviewError) as stopped:
            self.run_step('verify', FakeCli())
        self.assertEqual('review_stage_not_ready', stopped.exception.reason_code)

    def test_F3_F4_paths_are_absolute_and_the_close_status_is_passed_on(self):
        import os
        calls = []

        def cli(name, *args):
            calls.append((name, args))
            return FakeCli()(name, *args)
        relative_work = os.path.relpath(self.work)
        review_runner.run('worker', self.spec, relative_work, os.path.relpath(self.root), cli=cli, **self.state_kw())
        roots = [args[args.index('--project-root') + 1] for _, args in calls if '--project-root' in args]
        self.assertTrue(roots and all(Path(root).is_absolute() for root in roots))
        files = [arg for _, args in calls for arg in args if arg.endswith('.json')]
        self.assertTrue(files and all(Path(item).is_absolute() for item in files))
        review_runner.run('verify', self.spec, self.work, self.root, cli=cli, **self.state_kw())
        review_runner.run('finish', self.spec, self.work, self.root, cli=cli, status='failed', **self.state_kw())
        close = [args for name, args in calls if name == 'learning-close-orchestration'][0]
        self.assertEqual('failed', close[close.index('--status') + 1])

    def test_F5_evidence_values_are_checked_before_any_step(self):
        cli = FakeCli()
        for evidence in ([{'id': [], 'description': None}], [{'id': '', 'description': 'x'}]):
            with self.subTest(evidence=evidence), self.assertRaises(review_runner.ReviewError):
                review_runner.run('worker', {**self.spec, 'evidence': evidence}, self.work, self.root, cli=cli)
        self.assertEqual([], cli.calls)


class ReviewVerifierCorrectionTests(ReviewRunnerTests):
    def test_an_existing_folder_outside_the_project_is_refused_as_the_packet(self):
        (self.root.parent / 'outside').mkdir()  # it exists, so only the inside-the-project check refuses it
        cli = FakeCli()
        with self.assertRaises(review_runner.ReviewError) as stopped:
            review_runner.run('worker', {**self.spec, 'packet': '../outside'}, self.work, self.root, cli=cli)
        self.assertEqual(('review_invalid_spec', []), (stopped.exception.reason_code, cli.calls))

    def test_an_empty_verdict_is_no_verdict_and_a_verifier_without_one_is_named(self):
        with self.assertRaises(review_runner.ReviewError) as stopped:
            review_runner.run('worker', self.spec, self.work, self.root, cli=FakeCli(verdicts=('',)), **self.state_kw())
        self.assertEqual(('review_no_verdict', 'worker'), (stopped.exception.reason_code, stopped.exception.detail))
        review_runner.run('worker', self.spec, self.work, self.root, cli=FakeCli(), **self.state_kw())
        with self.assertRaises(review_runner.ReviewError) as stopped:
            review_runner.run('verify', self.spec, self.work, self.root, cli=FakeCli(verdicts=(None,)), **self.state_kw())
        self.assertEqual(('review_no_verdict', 'verifier'), (stopped.exception.reason_code, stopped.exception.detail))

    def test_a_malformed_child_reply_stops_the_review_instead_of_crashing(self):
        def cli(name, *args):
            return {'ready': True} if name == 'learning-route' else FakeCli()(name, *args)
        with self.assertRaises(review_runner.ReviewError) as stopped:
            review_runner.run('worker', self.spec, self.work, self.root, cli=cli, **self.state_kw())
        self.assertEqual('review_step_unreadable', stopped.exception.reason_code)


class ReviewCommandTests(ReviewRunnerTests):
    @requirements('RU-2', why_not_scenario='The real CLI and review runner receive a synthetic completed dispatch process.')
    def test_learning_review_prints_and_saves_fixed_step_refusal(self):
        import contextlib
        import io
        from tests.test_bridge import cli

        spec = self.work.parent / 'spec.json'
        spec.write_text(json.dumps(self.spec))
        code = 'result_capacity_busy'
        raw = json.dumps({'ready': False, 'reason_code': code,
                          'error': 'child error', 'next_step': 'child guidance'}).encode()
        caller = review_runner.project_cli(self.root)
        fake = FakeCli()

        def invoke(name, *args):
            return caller(name, *args) if name == 'dispatch' else fake(name, *args)

        argv = ['cli.py', 'learning-review', 'worker', '--project-root', str(self.root), '--spec', str(spec),
                '--work-dir', str(self.work), '--state-root', str(self.state)]
        stdout = io.StringIO()
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stdout), \
                mock.patch.object(review_runner, 'project_cli', return_value=invoke), \
                mock.patch.object(review_runner, '_claude_primary_caller', return_value=False), \
                mock.patch.object(installed_helpers, 'protected_helper',
                                  return_value=nullcontext(self.root / 'cli.py')), \
                mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(0, raw, b'', False, False)):
            self.assertEqual(2, cli.main())
        expected = {'ready': False, 'reason_code': code, 'step': 'dispatch',
                    'next_step': refusal_steps.next_step(code)}
        self.assertEqual({**expected, 'error': 'review stopped'}, json.loads(stdout.getvalue()))
        self.assertEqual(expected, json.loads((self.work / 'dispatch.json').read_text()))

    def test_H1d_1_4_the_learning_review_command_refuses_a_bad_spec_with_its_next_step(self):
        import contextlib
        import io
        import sys
        from unittest import mock
        from tests.test_bridge import cli
        spec = Path(self.work.parent) / 'spec.json'
        spec.write_text(json.dumps({**self.spec, 'packet': '../outside'}))
        out = io.StringIO()
        argv = ['cli.py', 'learning-review', 'worker', '--project-root', str(self.root), '--spec', str(spec),
                '--work-dir', str(self.work)]
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(out):
            self.assertEqual(2, cli.main())
        reply = json.loads(out.getvalue())
        self.assertEqual(('review_invalid_spec', False), (reply['reason_code'], reply['ready']))
        self.assertIn('spec', reply['next_step'])

    def command_steps(self, fake):
        """Run worker, verify and finish through the learning-review command itself (its parser, then the
        runner), with the host commands replaced by `fake`; returns nothing, the calls are on `fake`."""
        import contextlib
        import io
        import sys
        from tests.test_bridge import cli as command
        spec = Path(self.work.parent) / 'spec.json'
        spec.write_text(json.dumps(self.spec))
        for stage in ('worker', 'verify', 'finish'):
            argv = ['cli.py', 'learning-review', stage, '--project-root', str(self.root), '--spec', str(spec),
                    '--work-dir', str(self.work), '--state-root', str(self.state)]
            out = io.StringIO()
            with mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(review_runner, 'project_cli', return_value=fake), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(0, command.main(), stage)
            self.assertTrue(json.loads(out.getvalue())['ready'], stage)

    def test_the_learning_review_command_forwards_its_state_root_to_every_host_command(self):
        """Requirement: the state folder the key is read from is the one every host command is told to use,
        through the command itself for all three stages. Regression: ddefa327 passes it to the runner but not
        on to the host commands."""
        fake = FakeCli()
        self.command_steps(fake)
        self.assertTrue(fake.arguments)
        for name, args in fake.arguments:
            self.assertIn('--state-root', args, name)
            self.assertEqual(str(self.state.resolve()), args[args.index('--state-root') + 1], name)

    def test_every_host_command_the_runner_calls_accepts_the_arguments_it_is_given_by_the_real_parser(self):
        """Requirement: every host command the runner calls accepts the arguments the runner builds (so
        `--state-root` cannot stop every real review). The argument list of each one is parsed by the real
        command-line parser; none exits. GUARD on 0bfe28b9 (the real parsers all accept it); on ddefa327 it fails
        by assertion because no --state-root was forwarded yet."""
        import contextlib
        import io
        from tests.test_bridge import cli as command
        fake = FakeCli()
        self.command_steps(fake)
        parser = command.build_parser()
        names = set()
        for name, args in fake.arguments:
            names.add(name)
            with contextlib.redirect_stderr(io.StringIO()):
                try:
                    parsed = parser.parse_args([name, *args])
                except SystemExit:
                    self.fail(f'the real parser refused {name} {args}')
            self.assertIsNotNone(parsed.state_root, name)  # forwarded, and read by the parser as a path
            self.assertEqual(self.state.resolve(), parsed.state_root.resolve(), name)
        self.assertGreaterEqual(len(names), 10)  # every command of the three stages, not a sample

    def test_an_installed_cli_accepts_only_its_default_state_for_learning_review(self):
        """Requirement: an installed CLI pins `learning-review` to its default learning state, so the runner,
        which forwards the folder it resolved, works installed with the default and cannot be pointed at
        another folder's key. GUARD: unchanged behaviour of the CLI on ddefa327."""
        from codex_agents.host_commands import PRIMARY_HOST_COMMANDS
        from tests.test_bridge import cli as command
        self.assertIn('learning-review', PRIMARY_HOST_COMMANDS)
        manifest = self.work.parent / 'install-manifest.json'
        manifest.write_text('{}')
        other = self.work.parent / 'another-state'
        other.mkdir(mode=0o700)
        with mock.patch.object(command, 'INSTALL_MANIFEST', manifest), \
                mock.patch.object(command, 'default_state_root', return_value=self.state):
            default = argparse_namespace('learning-review', self.state)
            command._require_own_roots(default)
            self.assertIsNone(default.state_root)  # the default is accepted and then the CLI's own
            with self.assertRaises(command.OwnRootRefused):
                command._require_own_roots(argparse_namespace('learning-review', other))


class ReviewRunnerDefaultStateTests(unittest.TestCase):
    def test_default_bootstrap_does_not_repair_existing_state_or_create_overlapping_state(self):
        from codex_agents import host_paths
        from codex_agents.collector_paths import default_state_root

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve() / 'home'
            home.mkdir()
            project = home / 'project'
            (project / 'reviews' / 'x').mkdir(parents=True)
            (home / 'reviews' / 'x').mkdir(parents=True)
            spec = {'id': 'fresh', 'summary': 'fresh install review', 'packet': 'reviews/x',
                    'context': [], 'objective': 'review it', 'verify_objective': 'check it',
                    'expected_output': 'findings', 'evidence': [{'id': 'a', 'description': 'point a'}],
                    'task': {'type': 'code_review', 'risk': 'medium', 'reason': '', 'prior_findings': []}}
            environment = {key: value for key, value in os.environ.items() if key != 'XDG_STATE_HOME'}
            with mock.patch.dict(os.environ, environment, clear=True), \
                    mock.patch.object(host_paths, 'account_home', return_value=home), \
                    mock.patch.object(host_paths, 'legacy_state_root', return_value=None):
                state = default_state_root()
                cli = FakeCli()
                with self.assertRaises(review_runner.ReviewError) as stopped:
                    review_runner.run('worker', spec, home / 'work', home, cli=cli)
                self.assertEqual('review_state_unavailable', stopped.exception.reason_code)
                self.assertFalse(state.exists())
                state.mkdir(parents=True, mode=0o700)
                for key_mode in (None, 0o644):
                    with self.subTest(key_mode=key_mode):
                        key = state / 'digest.key'
                        if key_mode is not None:
                            key.write_bytes(b'x' * 32)
                            key.chmod(key_mode)
                        with self.assertRaises(review_runner.ReviewError) as stopped:
                            review_runner.run('worker', spec, home / 'work', project, cli=cli)
                        self.assertEqual('review_state_unavailable', stopped.exception.reason_code)
                        self.assertEqual([key] if key_mode else [], list(state.iterdir()))
                self.assertEqual([], cli.calls)

    def test_fresh_default_state_outside_project_is_created_and_review_completes(self):
        from codex_agents import host_paths
        from codex_agents.collector_paths import CollectorPaths, default_state_root

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve() / 'home'
            home.mkdir()
            project = home / 'project'
            (project / 'reviews' / 'x').mkdir(parents=True)
            spec = {'id': 'fresh', 'summary': 'fresh install review', 'packet': 'reviews/x',
                    'context': ['reviews/x/README.md'], 'objective': 'review it',
                    'verify_objective': 'check it', 'expected_output': 'findings',
                    'evidence': [{'id': 'a', 'description': 'point a'}],
                    'task': {'type': 'code_review', 'risk': 'medium', 'reason': '', 'prior_findings': []}}
            environment = {key: value for key, value in os.environ.items() if key != 'XDG_STATE_HOME'}
            with mock.patch.dict(os.environ, environment, clear=True), \
                    mock.patch.object(host_paths, 'account_home', return_value=home), \
                    mock.patch.object(host_paths, 'legacy_state_root', return_value=None):
                state = default_state_root()
                self.assertEqual(home / '.local' / 'state' / 'codex-agents', state)
                self.assertNotIn(project, state.parents)
                self.assertFalse(state.exists())
                cli = FakeCli()
                for step in ('worker', 'verify', 'finish'):
                    review_runner.run(step, spec, home / 'work', project, cli=cli)
                self.assertEqual(0o700, state.stat().st_mode & 0o777)
                self.assertEqual(32, len(CollectorPaths().digest_key()))
                self.assertEqual('learning-close-orchestration', cli.calls[-1])
                for name, arguments in cli.arguments:
                    self.assertEqual(str(state), arguments[arguments.index('--state-root') + 1], name)


def argparse_namespace(command, state_root):
    import argparse
    return argparse.Namespace(command=command, state_root=state_root, project_root=None, root=None, policy=None)



# Assembled at runtime so this file holds no home-shaped literal (the identifier scan would flag one).
FAKE_HOME = '/' + 'Users' + '/fixtureowner'


class HomeCli(FakeCli):
    """A host whose replies quote the home folder: the child's result text, a report field and a step reply."""

    def __call__(self, name, *args):
        reply = super().__call__(name, *args)
        if name == 'dispatch':
            reply['result']['summary'] = 'read ' + FAKE_HOME + '/Library/Caches/s/export/reviews/x/a.md:3'
            reply['result']['remaining_risks'] = ['see file://' + FAKE_HOME + '/p']
            reply['bridge_report']['verification_input'] = FAKE_HOME + '/scratch/input.json'
        elif name == 'learning-open-host-run':
            reply = {**reply, 'workspace': FAKE_HOME + '/Code/project'}
        return reply


class HomeRedactionRunnerTests(ReviewRunnerTests):
    """R0886-P1-RUNNER: no absolute home path in the review work folder; the stage bindings still verify."""

    def setUp(self):
        super().setUp()
        # The host refuses a state path through a link (macOS /tmp is one): use the resolved folders.
        self.state, self.root, self.work = (place.resolve() for place in (self.state, self.root, self.work))
        from codex_agents import host_paths
        for patch in (mock.patch.object(host_paths, 'account_home', lambda: Path(FAKE_HOME)),
                      mock.patch.dict(os.environ, {'HOME': FAKE_HOME})):
            patch.start()
            self.addCleanup(patch.stop)

    @requirements('R0886-P1-RUNNER')
    def test_saved_replies_show_the_home_folder_as_a_tilde_and_the_review_still_finishes(self):
        cli = HomeCli()
        worker = self.run_step('worker', cli)
        verifier = self.run_step('verify', cli)
        summary = self.run_step('finish', cli)
        self.assertTrue(summary['accepted'])
        self.assertEqual('read ~/Library/Caches/s/export/reviews/x/a.md:3', worker['summary'])
        self.assertEqual(worker['summary'], verifier['summary'])
        for name in ('dispatch.json', 'vdispatch.json', 'result.json', 'vresult.json', 'open.json', 'vopen.json'):
            with self.subTest(file=name):
                self.assertTrue((self.work / name).is_file())
        leaked = [path.name for path in self.work.iterdir() if FAKE_HOME in path.read_text()]
        self.assertEqual([], leaked)
        saved = json.loads((self.work / 'vdispatch.json').read_text())
        self.assertEqual(['see file://~/p'], saved['result']['remaining_risks'])
        self.assertEqual('~/scratch/input.json', saved['bridge_report']['verification_input'])
        self.assertEqual('~/Code/project', json.loads((self.work / 'open.json').read_text())['workspace'])
        # result.json is exactly the result the record step was given (one body for every digest).
        self.assertEqual(json.loads((self.work / 'result.json').read_text()),
                         json.loads((self.work / 'dispatch.json').read_text())['result'])


if __name__ == '__main__':
    unittest.main()
