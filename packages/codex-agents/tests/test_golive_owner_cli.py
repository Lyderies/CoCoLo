"""U7: owner commands use the registry store while the runner remains off."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import TEMP_ROOT
from test_framework import requirements
from codex_agents import container_launch, runner, runner_store
from codex_agents.learning_store import LearningLedger, LearningState


class OwnerCliTests(unittest.TestCase):
    __why_not_scenario__ = ('The owner CLI and its registry store are exercised with a disposable ledger; '
                            'the runner gate stays closed and no provider or engine starts.')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temporary.cleanup)
        base = Path(os.path.realpath(temporary.name))
        self.project = base / 'project'
        self.project.mkdir()
        self.state = base / 'state'
        ledger = LearningLedger(LearningState(self.state))
        self.project_id = ledger.register_project(self.project, now_ms=1)
        ledger.close()
        self.store = runner_store.open_store(self.project, self.state)
        self.default_state = mock.patch('codex_agents.collector_paths.default_state_root', return_value=self.state)
        self.default_state.start()
        self.addCleanup(self.default_state.stop)

    def call(self, command, text=None):
        args = [command]
        if text is not None:
            args.append(text)
        args += ['--project', str(self.project)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = runner.main(args)
        return result, out.getvalue(), err.getvalue()

    @requirements('GL-SCOPE-2-G2')
    def test_g2_malformed_billing_record_released_only_after_custody_proof(self):
        from codex_agents import child_launch
        sessions = self.state / 'runner-sessions'
        sessions.mkdir(mode=0o700)
        record = sessions / 'not a session.json'
        record.write_text('unreadable JSON')
        record.chmod(0o600)
        with mock.patch.object(child_launch, 'runner_sessions_root', return_value=sessions):
            self.assertIsNotNone(child_launch.billing_refusal())
            # Unknown/live custody must preserve the billing blocker.
            self.store.write('custody.json', b'{"bad":true}')
            rc, _, _ = self.call('release-custody', record.name)
            self.assertNotEqual(0, rc)
            self.assertTrue(record.exists())
            # A valid empty custody record and no launch history prove no workload.
            from codex_agents import runner_proc
            self.store.write('custody.json', json.dumps({'version': runner_proc.CUSTODY_VERSION,
                                                       'boot': 'fixture', 'groups': []}).encode())
            # A different project's unproven launch also prevents an ambiguous release.
            other = self.state / 'projects' / 'other'
            other.mkdir(mode=0o700)
            launches = other / 'launches'
            launches.mkdir(mode=0o700)
            pending = launches / ('lnc_' + 'a' * 32 + '.json')
            pending.write_text('broken')
            rc, _, _ = self.call('release-custody', record.name)
            self.assertNotEqual(0, rc)
            self.assertTrue(record.exists())
            pending.unlink()  # synthetic journal blocker, never the session record
            rc, out, err = self.call('release-custody', record.name)
            self.assertEqual(0, rc, out + err)
            self.assertFalse(record.exists())
            self.assertIsNone(child_launch.billing_refusal())

    @requirements('GL-STORE-3')
    def test_every_owner_route_resolves_the_registry_store(self):
        self.assertIn('runner_store', {name for name, _ in container_launch.ACTIVATION_BLOCKERS})
        self.assertIsNone(container_launch.SETTINGS)
        for command, text, name in (
            ('say', 'hello', 'inbox.jsonl'), ('stop', None, 'STOP'),
            ('pause', None, 'PAUSE'), ('handoff-now', None, 'HANDOFF_NOW'),
            ('record', 'step finished', 'records/state.json'),
        ):
            with self.subTest(command=command):
                self.call(command, text)
                self.assertIsNotNone(self.store.read(name))
                self.assertFalse((self.project / '.orch' / name).exists())
        self.call('resume')
        self.assertFalse(self.store.exists('PAUSE'))
        self.assertIn('hello', self.store.read('inbox.jsonl').decode())
        self.assertIn('finished', self.store.read('records/state.json').decode())
        project_record = dict(v=1, steps=[dict(id='U7', merged=False)], reviews=[], runs=[],
                              last_merge_ms=None, usage={})
        self.call('record', 'project ' + json.dumps(project_record))
        self.assertEqual(project_record, json.loads(self.store.read('records/project.json')))
        self.assertIn('null', self.call('handoff-get')[1])
        self.assertIn('no runner state', self.call('status')[1])
        self.assertIn('Nothing is recorded', self.call('release-custody')[1])

    @requirements('GL-STORE-3')
    def test_unregistered_owner_routes_keep_legacy_effects(self):
        project = self.project.parent / 'unregistered'
        project.mkdir()
        legacy = project / '.orch'
        with mock.patch.object(runner, 'Runner', side_effect=AssertionError('runner started')):
            for command, text, name in (
                ('say', 'legacy hello', 'inbox.jsonl'), ('stop', None, 'STOP'),
                ('pause', None, 'PAUSE'), ('phase-done', None, 'PHASE_DONE'),
                ('handoff-now', None, 'HANDOFF_NOW'), ('record', 'step legacy step', 'records/state.json'),
            ):
                args = [command, *([] if text is None else [text]), '--project', str(project)]
                with self.subTest(command=command):
                    self.assertEqual(0, runner.main(args))
                    self.assertTrue((legacy / name).is_file())
            self.assertIn('legacy hello', (legacy / 'inbox.jsonl').read_text())
            self.assertEqual('legacy step', json.loads((legacy / 'records/state.json').read_text())['step'])
            self.assertEqual(0, runner.main(['resume', '--project', str(project)]))
            self.assertFalse((legacy / 'PAUSE').exists())
            for command in ('status', 'handoff-get', 'release-custody'):
                with self.subTest(command=command), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, runner.main([command, '--project', str(project)]))
        self.assertFalse((self.state / 'projects').joinpath('unregistered').exists())

    @requirements('GL-STORE-3')
    def test_owner_status_before_setup_keeps_legacy_result_without_creating_state(self):
        missing = self.project.parent / 'no-owner-state'
        with mock.patch('codex_agents.collector_paths.default_state_root', return_value=missing):
            result, out, err = self.call('status')
        self.assertEqual(0, result, err)
        self.assertEqual('no runner state\n', out)
        self.assertEqual('', err)
        self.assertFalse(missing.exists())

    @requirements('GL-STORE-3')
    def test_registered_store_refusal_never_falls_back_to_legacy(self):
        self.store.root.chmod(0o755)
        result, _, err = self.call('stop')
        self.assertEqual(2, result)
        self.assertIn('not private', err)
        self.assertFalse((self.project / '.orch').exists())
        self.assertFalse((self.store.root / 'STOP').exists())

    @requirements('GL-STORE-3')
    def test_handwritten_control_files_warn_plainly(self):
        legacy = self.project / '.orch'
        legacy.mkdir()
        for name, command in (('STOP', 'stop'), ('PAUSE', 'pause'), ('inbox.jsonl', 'say')):
            (legacy / name).write_text('handwritten')
            with self.subTest(name=name):
                _, _, warning = self.call('status')
                self.assertIn(name, warning)
                self.assertIn(command, warning)
                self.assertIn('orch', warning)

    @requirements('GL-STORE-3')
    def test_lifetime_setup_resolves_store_without_state_root_argument(self):
        from codex_agents import runner_lifetime
        with mock.patch.object(runner, 'runner_refused', return_value=False), \
                mock.patch.object(runner, 'load_policy', return_value={}), \
                mock.patch.object(runner_lifetime, 'ProductEndpoint') as endpoint, \
                mock.patch.object(runner_lifetime, 'Lifetime') as lifetime, \
                mock.patch.object(runner, 'Runner') as active:
            args = ['run', '--project', str(self.project), '--message', 'go', '--host-client', 'fixture']
            result = runner.main(args)
        self.assertEqual(active.return_value.run.return_value, result)
        endpoint.assert_called_once_with(self.state, str(self.project), 'fixture', since=None, until=None)
        lifetime.assert_called_once_with(self.store.root / 'lifetime.json', endpoint.return_value,
                                         anchor=self.store.root)
        self.assertEqual(self.store.root, active.call_args.kwargs['state_dir'])

    @requirements('GL-STORE-3')
    def test_tombstone_readme_is_written_and_kept(self):
        self.assertTrue(hasattr(runner, 'write_legacy_tombstone'))
        runner.write_legacy_tombstone(self.project)
        tombstone = self.project / '.orch' / 'README'
        self.assertIn('orch stop', tombstone.read_text())
        runner.write_legacy_tombstone(self.project)
        self.assertTrue(tombstone.exists())
        self.assertFalse((self.project / '.orch' / 'STOP').exists())

    @requirements('GL-STORE-3')
    def test_tombstone_collision_refuses_and_verified_copy_is_preserved(self):
        legacy = self.project / '.orch'
        legacy.mkdir()
        readme = legacy / 'README'
        for make in (lambda: readme.write_text('unrelated'), lambda: readme.mkdir(),
                     lambda: readme.symlink_to('missing'), lambda: readme.symlink_to(self.state)):
            with self.subTest(make=make):
                make()
                try:
                    with self.assertRaisesRegex(ValueError, 'README'):
                        runner.write_legacy_tombstone(self.project)
                finally:
                    if readme.is_dir() and not readme.is_symlink():
                        readme.rmdir()
                    else:
                        readme.unlink()
        runner.write_legacy_tombstone(self.project)
        original = readme.read_bytes()
        runner.write_legacy_tombstone(self.project)
        self.assertEqual(original, readme.read_bytes())

    @requirements('GL-STORE-3')
    def test_explicit_missing_state_root_refuses_without_legacy_stop(self):
        missing = self.state.parent / 'missing'
        result, _, error = self._call_args(
            ['stop', '--project', str(self.project), '--state-root', str(missing)])
        self.assertEqual(2, result)
        self.assertIn('state', error.lower())
        self.assertFalse((self.project / '.orch' / 'STOP').exists())
        empty = self.state.parent / 'empty-state'
        empty.mkdir()
        result, _, error = self._call_args(['stop', '--project', str(self.project), '--state-root', str(empty)])
        self.assertEqual(2, result)
        self.assertIn('state', error.lower())
        self.assertFalse((self.project / '.orch' / 'STOP').exists())

    def _call_args(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = runner.main(args)
        return result, out.getvalue(), err.getvalue()

    # Merge of U6b (owner policy) and U7 (owner CLI on the store): the combined entry point (D1201).
    @requirements('GL-STORE-2')
    def test_merge_run_with_policy_path_is_a_plain_refusal(self):
        from codex_agents import runner_lifetime, runner_policy
        policy = self.state.parent / 'chosen-policy.json'
        policy.write_text('{}')
        with mock.patch.object(runner, 'runner_refused', return_value=False), \
                mock.patch.object(runner_lifetime, 'ProductEndpoint'), mock.patch.object(runner, 'Runner') as start:
            result, out, err = self._call_args(['run', '--project', str(self.project), '--policy', str(policy),
                                                '--host-client', 'host', '--message', 'test'])
        self.assertEqual(2, result)
        self.assertIn(runner_policy.PATH_REFUSAL, err)
        self.assertNotIn('Traceback', err)
        start.assert_not_called()

    @requirements('GL-STORE-3')
    def test_merge_unregistered_run_keeps_default_policy_and_project_lifetime(self):
        from codex_agents import runner_lifetime, runner_policy
        runner_policy.update_owner_policy(self.project, {'hard_tokens': 123}, state_root=self.state)
        other = self.state.parent / 'unregistered'
        other.mkdir()
        with mock.patch.object(runner, 'runner_refused', return_value=False), \
                mock.patch.object(runner_lifetime, 'ProductEndpoint') as endpoint, \
                mock.patch.object(runner_lifetime, 'Lifetime') as lifetime, \
                mock.patch.object(runner, 'Runner') as start:
            start.return_value.run.return_value = 0
            result, _, err = self._call_args(['run', '--project', str(other), '--state-root', str(self.state),
                                              '--host-client', 'host', '--message', 'test'])
        self.assertEqual(0, result, err)
        self.assertEqual(runner.load_policy()['hard_tokens'], start.call_args.args[1]['hard_tokens'])
        self.assertNotEqual(123, start.call_args.args[1]['hard_tokens'])
        self.assertEqual(other / '.orch' / 'lifetime.json', lifetime.call_args.args[0])
        self.assertEqual(other / '.orch', start.call_args.kwargs['state_dir'])
        self.assertEqual(self.state.resolve(), endpoint.call_args.args[0])
        self.assertEqual(self.state.resolve(), start.call_args.kwargs['settings_root'])

    @requirements('GL-STORE-10')
    def test_merge_status_survives_a_corrupt_owner_policy(self):
        from codex_agents import runner_policy
        runner_policy.update_owner_policy(self.project, {'lock_files': ['.orch/CUSTOM_LOCK']}, state_root=self.state)
        (self.store.root / runner_policy.POLICY_NAME).write_text('{bad')
        result, out, err = self._call_args(['status', '--project', str(self.project)])
        self.assertEqual(0, result, err)
        self.assertIn('Policy cannot be checked', out)
        self.assertGreater(len(out.splitlines()), 1, 'status must still print after the policy line')
        self.assertNotIn('Traceback', err)

    @requirements('GL-STORE-10')
    def test_merge_status_stays_responsive_while_the_store_lock_is_held(self):
        import fcntl
        import time
        holder = os.open(self.store.root / runner_store.LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, holder)
        fcntl.flock(holder, fcntl.LOCK_EX)
        self.addCleanup(fcntl.flock, holder, fcntl.LOCK_UN)
        started = time.monotonic()
        with mock.patch.object(runner_store, 'LOCK_WAIT_SECONDS', 0.3):
            result, out, err = self._call_args(['status', '--project', str(self.project)])
        self.assertLess(time.monotonic() - started, 5)
        self.assertNotIn('Traceback', err)
        # Intended (U7): status reads the store under its lock, so a held lock is a bounded, plain busy answer.
        self.assertEqual(2, result)
        self.assertIn('busy with another CoCoLo command', err)
        self.assertIn('nothing was changed', err)

    @requirements('GL-STORE-10')
    def test_status_uses_policy_markers_and_external_git_directory(self):
        external = self.state.parent / 'external-git'
        external.mkdir()
        (self.project / '.git').write_text('gitdir: ' + str(external))
        (external / 'index.lock').write_text('busy')
        legacy = self.project / '.orch'
        legacy.mkdir()
        (legacy / 'CUSTOM_LOCK').write_text('busy')
        (legacy / 'MERGE_LOCK').write_text('not configured')
        (legacy / 'CUSTOM_LOCK-ish').write_text('near match')
        # U6b (merge): caller-selected policy files are refused; the custom policy lives in the owner's protected state.
        from codex_agents import runner_policy
        runner_policy.update_owner_policy(self.project, {'lock_files': ['.orch/CUSTOM_LOCK']}, state_root=self.state)
        result, status, _ = self._call_args(['status', '--project', str(self.project)])
        self.assertEqual(0, result)
        self.assertIn(str(external / 'index.lock'), status)
        self.assertIn('.orch/CUSTOM_LOCK', status)
        self.assertNotIn('MERGE_LOCK', status)
        self.assertNotIn('CUSTOM_LOCK-ish', status)
        active = object.__new__(runner.Runner)
        active.project = self.project
        active.policy = {'lock_files': ['.orch/CUSTOM_LOCK'], 'owner_quiet_s': 0}
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        active._git_dir = lambda: (True, external)
        self.assertEqual((False, str(external / 'index.lock')), active.safe_point())
        (external / 'index.lock').rename(external / 'Index.lock')
        case_insensitive = (external / 'index.lock').exists()
        if case_insensitive:
            self.assertEqual((False, str(external / 'Index.lock')), active.safe_point())
            self.assertIn(str(external / 'Index.lock'), self._call_args(
                ['status', '--project', str(self.project)])[1])
        else:
            self.assertNotEqual((False, str(external / 'Index.lock')), active.safe_point())
            self.assertNotIn(str(external / 'Index.lock'), self._call_args(
                ['status', '--project', str(self.project)])[1])

    @requirements('GL-STORE-10')
    def test_status_does_not_follow_symlinked_orch(self):
        outside = self.state.parent / 'outside'
        outside.mkdir()
        (outside / 'MERGE_LOCK').write_text('outside')
        (outside / 'index.lock').write_text('outside')
        (self.project / '.orch').symlink_to(outside)
        (self.project / '.git').symlink_to(outside)
        _, status, _ = self.call('status')
        self.assertIn('.orch/MERGE_LOCK', status)
        self.assertNotIn('index.lock', status)

    @requirements('GL-STORE-3')
    def test_owner_project_custody_and_lifetime_obey_store_refusal(self):
        refusal = runner_store.StoreRefused('store_unsafe')
        project_record = dict(v=1, steps=[], reviews=[], runs=[], last_merge_ms=None, usage={})
        for method, args in (
            ('write_project', ['record', 'project ' + json.dumps(project_record), '--project', str(self.project)]),
            ('release_custody', ['release-custody', '--project', str(self.project)]),
        ):
            with self.subTest(method=method), mock.patch.object(runner_store.RunnerStore, method,
                                                               side_effect=refusal, create=True):
                result, _, error = self._call_args(args)
                self.assertEqual(2, result)
                self.assertIn('nothing', error.lower())
        with mock.patch.object(runner, 'runner_refused', return_value=False), \
                mock.patch.object(runner, 'load_policy', return_value={}), \
                mock.patch.object(runner_store.RunnerStore, 'make_lifetime', side_effect=refusal, create=True):
            result, _, error = self._call_args(['run', '--project', str(self.project), '--message', 'go',
                                                '--host-client', 'fixture'])
        self.assertEqual(2, result)
        self.assertIn('nothing', error.lower())

    @requirements('GL-STORE-3')
    def test_store_refusal_explains_next_step(self):
        with mock.patch.object(runner_store.RunnerStore, 'write',
                               side_effect=runner_store.StoreRefused('store_unsafe')):
            result, _, error = self.call('stop')
        self.assertEqual(2, result)
        self.assertIn('inspect', error.lower())

    @requirements('GL-STORE-10')
    def test_planted_lock_is_named_and_stop_still_works(self):
        legacy = self.project / '.orch'
        legacy.mkdir()
        (legacy / 'MERGE_LOCK').write_text('child')
        git = self.project / '.git'
        git.mkdir()
        (git / 'index.lock').write_text('child')
        _, status, _ = self.call('status')
        self.assertIn('.orch/MERGE_LOCK', status)
        self.assertIn('.git/index.lock', status)
        active = object.__new__(runner.Runner)
        active.project = self.project
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        active.policy = {'lock_files': ['.orch/MERGE_LOCK'], 'owner_quiet_s': 0}
        active._git_dir = lambda: (True, git)
        self.assertEqual((False, '.git/index.lock'), active.safe_point())
        (git / 'index.lock').unlink()
        self.assertEqual((False, '.orch/MERGE_LOCK'), active.safe_point())
        self.call('stop')
        self.assertIsNotNone(self.store.read('STOP'))
        self.assertIn('.orch/MERGE_LOCK', self.call('status')[1])

    @requirements('GL-STORE-3', 'GL-STORE-10')
    def test_explicit_bad_state_keeps_unregistered_legacy_route(self):
        other = self.project.parent / 'unregistered-explicit'
        other.mkdir()
        for root in (self.state.parent / 'missing-explicit', self.state.parent / 'empty-explicit'):
            if root.name == 'empty-explicit':
                root.mkdir()
                root.chmod(0o700)
            with self.subTest(root=root):
                rc, _, err = self._call_args(['stop', '--project', str(other), '--state-root', str(root)])
                self.assertEqual(0, rc, err)
                self.assertTrue((other / '.orch' / 'STOP').exists())

    @requirements('GL-STORE-10')
    def test_marker_links_and_unreadable_git_block_safe_point(self):
        git = self.project / '.git'
        git.mkdir()
        active = object.__new__(runner.Runner)
        active.project = self.project
        active.policy = {'lock_files': ['.orch/CUSTOM_LOCK'], 'owner_quiet_s': 0}
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        (git / 'index.lock').symlink_to(self.state)
        self.assertEqual((False, '.git/index.lock'), active.safe_point())
        (git / 'index.lock').unlink()
        (self.project / '.orch').mkdir()
        (self.project / '.orch' / 'CUSTOM_LOCK').symlink_to(self.state)
        self.assertEqual((False, '.orch/CUSTOM_LOCK'), active.safe_point())
        (self.project / '.orch' / 'CUSTOM_LOCK').unlink()
        real_scandir = os.scandir
        def denied(path):
            if Path(path) == git:
                raise PermissionError('denied')
            return real_scandir(path)
        with mock.patch.object(runner.os, 'scandir', side_effect=denied):
            self.assertEqual((False, '.git (cannot check)'), active.safe_point())

    @requirements('GL-STORE-10')
    def test_symlinked_ancestor_keeps_nested_configured_lock(self):
        alias = self.project.parent.parent / ('alias-' + self.project.parent.name)
        self.addCleanup(alias.unlink)
        alias.symlink_to(self.project.parent.parent, target_is_directory=True)
        project = alias / self.project.parent.name / 'project'
        (self.project / '.orch').mkdir()
        (self.project / '.orch' / 'CUSTOM_LOCK').write_text('busy')
        self.assertIn('.orch/CUSTOM_LOCK', runner._safe_point_markers(project, ['.orch/CUSTOM_LOCK'], None))

    @requirements('GL-STORE-10')
    def test_safe_point_uses_real_git_resolver_and_custom_policy(self):
        (self.project / '.git').mkdir()
        (self.project / '.orch').mkdir()
        (self.project / '.orch' / 'CUSTOM_LOCK').write_text('busy')
        active = object.__new__(runner.Runner)
        active.project = self.project
        active.policy = {'lock_files': ['.orch/CUSTOM_LOCK'], 'owner_quiet_s': 0}
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        self.assertEqual((False, '.orch/CUSTOM_LOCK'), active.safe_point())
        # U6b (merge): the custom policy lives in owner state; a caller-selected policy file is refused plainly.
        from codex_agents import runner_policy
        runner_policy.update_owner_policy(self.project, {'lock_files': ['.orch/CUSTOM_LOCK']}, state_root=self.state)
        self.assertIn('.orch/CUSTOM_LOCK', self._call_args(['status', '--project', str(self.project)])[1])
        policy = self.state.parent / 'custom-policy.json'
        policy.write_text('{bad')
        self.assertIn('policy', self._call_args(['status', '--project', str(self.project), '--policy', str(policy)])[1].lower())

    @requirements('GL-STORE-3')
    def test_symlinked_legacy_folder_is_never_probed_or_written(self):
        outside = self.project.parent / 'outside-control'
        outside.mkdir()
        (outside / 'STOP').write_text('private')
        (self.project / '.orch').symlink_to(outside, target_is_directory=True)
        with mock.patch.object(runner.os.path, 'lexists', side_effect=AssertionError('outside probe')):
            with contextlib.redirect_stderr(io.StringIO()) as warning:
                runner._legacy_warnings(self.project)
            self.assertEqual('', warning.getvalue())
        with self.assertRaises(ValueError):
            runner.write_legacy_tombstone(self.project)
        self.assertFalse((outside / 'README').exists())

    @requirements('GL-STORE-3')
    def test_root_registry_and_lookup_refusals_give_next_step(self):
        for code, phrase in (('project_root_invalid', 'Check the project path'),
                             ('state_root_invalid', 'Check the state folder'),
                             ('registry_unreadable', 'Inspect the owner registry'),
                             ('project_not_registered', 'Run setup')):
            with self.subTest(code=code):
                self.assertIn(phrase, str(runner_store.StoreRefused(code)))

    @requirements('GL-STORE-3')
    def test_real_store_refusal_is_plain_for_owner(self):
        self.store.root.chmod(0o755)
        result, _, error = self.call('stop')
        self.assertEqual(2, result)
        self.assertIn('chmod 700', error)
        self.assertNotIn('Traceback', error)

    @requirements('GL-STORE-3')
    def test_unreadable_default_registry_refuses_without_legacy_write(self):
        real_lstat = os.lstat
        database = self.state / runner_store.DATABASE_NAME
        def denied(path, *args, **kwargs):
            if Path(path) == database:
                raise PermissionError('registry denied')
            return real_lstat(path, *args, **kwargs)
        with mock.patch.object(runner_store.os, 'lstat', side_effect=denied):
            result, _, error = self.call('stop')
        self.assertEqual(2, result, error)
        self.assertFalse((self.project / '.orch' / 'STOP').exists())
        with mock.patch.object(runner_store.os, 'lstat', side_effect=denied):
            result, _, error = self._call_args(['stop', '--project', str(self.project), '--state-root',
                                                str(self.project.parent / 'missing-other-root')])
        self.assertEqual(2, result, error)
        self.assertFalse((self.project / '.orch' / 'STOP').exists())

    @requirements('GL-STORE-3')
    def test_invalid_explicit_state_root_refuses_unregistered_project(self):
        other = self.project.parent / 'unregistered-invalid-root'
        other.mkdir()
        linked = self.project.parent / 'linked-root'
        linked.symlink_to(self.state)
        for root in (Path('relative-root'), linked):
            with self.subTest(root=root):
                result, _, error = self._call_args(['stop', '--project', str(other), '--state-root', str(root)])
                self.assertEqual(2, result, error)
                self.assertFalse((other / '.orch' / 'STOP').exists())

    @requirements('GL-STORE-10')
    def test_nested_project_enclosing_git_lock_blocks_status_and_safe_point(self):
        nested = self.project / 'nested'
        nested.mkdir()
        ledger = LearningLedger(LearningState(self.state))
        ledger.register_project(nested, now_ms=2)
        ledger.close()
        git = self.project / '.git'
        git.mkdir()
        (git / 'index.lock').write_text('busy')
        result, status, error = self._call_args(['status', '--project', str(nested)])
        self.assertEqual(0, result, error)
        self.assertIn('index.lock', status)
        active = object.__new__(runner.Runner)
        active.project = nested
        active.policy = {'lock_files': [], 'owner_quiet_s': 0}
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        self.assertIn('index.lock', active.safe_point()[1])

    @requirements('GL-STORE-10')
    def test_absolute_configured_locks_inspect_absence_presence_and_links(self):
        lock = self.project.parent / 'EXTERNAL_LOCK'
        active = object.__new__(runner.Runner)
        active.project = self.project
        active.policy = {'lock_files': [str(lock)], 'owner_quiet_s': 0}
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        self.assertEqual((True, 'ok'), active.safe_point())
        lock.write_text('busy')
        self.assertEqual((False, str(lock)), active.safe_point())
        lock.unlink()
        lock.symlink_to(self.state)
        self.assertEqual((False, str(lock)), active.safe_point())

    @requirements('GL-STORE-10')
    def test_absolute_in_project_lock_with_linked_parent_blocks(self):
        outside = self.project / 'target-locks'
        outside.mkdir()
        (self.project / 'linked-locks').symlink_to(outside, target_is_directory=True)
        name = str(self.project / 'linked-locks' / 'ABSENT_LOCK')
        self.assertEqual([name], runner._safe_point_markers(self.project, [name], None))

    @requirements('GL-STORE-10')
    def test_external_absolute_lock_under_linked_ancestor_checks_final_entry(self):
        outside = self.project.parent / 'outside-locks'
        outside.mkdir()
        alias = self.project.parent / 'outside-alias'
        alias.symlink_to(outside, target_is_directory=True)
        name = str(alias / 'EXTERNAL_LOCK')
        self.assertEqual([], runner._safe_point_markers(self.project, [name], None))
        (outside / 'EXTERNAL_LOCK').write_text('busy')
        self.assertEqual([name], runner._safe_point_markers(self.project, [name], None))

    @requirements('GL-STORE-10')
    def test_linked_project_ancestor_git_walk_for_status_and_safe_point(self):
        alias = self.project.parent / 'alias'
        alias.symlink_to(self.project.parent, target_is_directory=True)
        spelled = alias / self.project.name
        active = object.__new__(runner.Runner)
        active.project = spelled
        active.policy = {'lock_files': [], 'owner_quiet_s': 0}
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        self.assertNotIn('cannot check', runner.cmd_status_store(self.store, spelled))
        result, status, error = self._call_args(['status', '--project', str(spelled)])
        self.assertEqual(0, result, error)
        self.assertNotIn('cannot check', status)
        self.assertEqual((True, 'ok'), active.safe_point())
        git = self.project.parent / '.git'
        git.mkdir()
        (git / 'index.lock').write_text('busy')
        self.assertIn('index.lock', runner.cmd_status_store(self.store, spelled))
        self.assertIn('index.lock', active.safe_point()[1])
        (git / 'index.lock').unlink()
        git.rmdir()
        git.symlink_to(self.state)
        self.assertIn('cannot check', runner.cmd_status_store(self.store, spelled))
        self.assertEqual((False, '.git (cannot check)'), active.safe_point())

    @requirements('GL-STORE-10')
    def test_status_default_policy_matches_run_lock_list(self):
        from codex_agents.runner_policy import DEFAULT_POLICY
        name = DEFAULT_POLICY['lock_files'][0]
        lock = self.project / name
        lock.parent.mkdir(exist_ok=True)
        lock.write_text('busy')
        self.assertIn(name, self.call('status')[1])
        active = object.__new__(runner.Runner)
        active.project = self.project
        active.policy = runner.load_policy()
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        self.assertEqual((False, name), active.safe_point())

    @requirements('GL-STORE-10')
    def test_injected_distinct_case_variant_git_entries(self):
        git = self.project / '.git'
        git.mkdir()
        lower = git / 'index.lock'
        lower.write_text('busy')
        inode = lower.stat().st_ino
        entries = [SimpleNamespace(name='index.lock', inode=lambda: inode),
                   SimpleNamespace(name='Index.lock', inode=lambda: inode + 1)]
        with mock.patch.object(runner.os, 'scandir', return_value=contextlib.nullcontext(entries)):
            status = runner.cmd_status_store(self.store, self.project)
        self.assertIn('.git/index.lock', status)
        self.assertNotIn('.git/Index.lock', status)

    @requirements('GL-STORE-10')
    def test_distinct_case_variant_git_entries_keep_their_own_names(self):
        git = self.project / '.git'
        git.mkdir()
        lower, upper = git / 'index.lock', git / 'Index.lock'
        lower.write_text('lower')
        upper.write_text('upper')
        if lower.samefile(upper):
            self.skipTest('volume cannot hold distinct case variants')
        status = self.call('status')[1]
        self.assertIn('.git/index.lock', status)
        self.assertNotIn('.git/Index.lock', status)

    @requirements('GL-STORE-10')
    def test_case_variant_linked_git_marker_blocks(self):
        # Narrow confirm reviews/040-s26-u7-confirm3-run-20261207-005507: a case-variant marker that is a link must be
        # reported on a case-insensitive volume (compare the entry itself, never what it points to).
        git = self.project / '.git'
        git.mkdir()
        target = self.project / 'elsewhere'
        target.write_text('busy')
        (git / 'Index.lock').symlink_to(target)
        if not os.path.lexists(git / 'index.lock'):
            self.skipTest('volume is case-sensitive: Index.lock is not index.lock here')
        self.assertIn('.git/Index.lock', self.call('status')[1])
        active = object.__new__(runner.Runner)
        active.project = self.project
        active.policy = runner.load_policy()
        active.session = SimpleNamespace(idle=True, adapter_quiet=lambda: True, pending_tools=False, background=False)
        self.assertFalse(active.safe_point()[0])

    @requirements('GL-STORE-3')
    def test_status_policy_error_still_shows_runner_state(self):
        self.store.write('state.json', '{"phase": "waiting"}')
        with mock.patch.object(runner, 'load_policy', side_effect=ValueError('bad policy')):
            result, status, error = self.call('status')
        self.assertEqual(0, result, error)
        self.assertIn('Policy cannot be checked', status)
        self.assertIn('waiting', status)

    @requirements('GL-STORE-3')
    def test_store_refusal_wrapper_preserves_main_metadata_and_guidance(self):
        self.assertEqual('main', runner.main.__name__)
        for code, phrase in (('project_root_invalid', 'Check the project path'),
                             ('state_root_invalid', 'Check the state folder'),
                             ('registry_unreadable', 'Inspect the owner registry'),
                             ('project_not_registered', 'Run setup'),
                             ('name_outside_store', 'Choose a plain record name'),
                             ('name_reserved', 'Choose another record name')):
            with self.subTest(code=code):
                self.assertIn(phrase, str(runner_store.StoreRefused(code)))

    @requirements('GL-STORE-10')
    def test_symlinked_orch_without_marker_still_blocks(self):
        outside = self.project.parent / 'empty-outside'
        outside.mkdir()
        (self.project / '.orch').symlink_to(outside)
        self.assertIn('.orch/MERGE_LOCK', self.call('status')[1])

    @requirements('GL-STORE-10')
    def test_two_alias_levels_preserve_nested_marker(self):
        (self.project / '.orch').mkdir()
        (self.project / '.orch' / 'MERGE_LOCK').write_text('busy')
        first = self.project.parent / 'first-alias'
        second = self.project.parent / 'second-alias'
        first.symlink_to(self.project, target_is_directory=True)
        second.symlink_to(first, target_is_directory=True)
        self.assertIn('.orch/MERGE_LOCK', runner._safe_point_markers(second, ['.orch/MERGE_LOCK'], None))

    @requirements('GL-STORE-10')
    def test_absolute_in_project_lock_accepts_alias_spelling(self):
        (self.project / '.orch').mkdir()
        lock = self.project / '.orch' / 'CUSTOM_LOCK'
        spelling = str(lock)
        if spelling.startswith('/private/tmp/') and os.path.realpath('/tmp') == '/private/tmp':
            spelling = spelling.replace('/private/tmp/', '/tmp/', 1)
        elif spelling.startswith('/private/var/') and os.path.realpath('/var') == '/private/var':
            spelling = spelling.replace('/private/var/', '/var/', 1)
        else:
            self.skipTest('no alternate spelling on this volume')
        self.assertNotIn('cannot check', str(runner._safe_point_markers(self.project, [spelling], None)))
        lock.write_text('busy')
        self.assertEqual([spelling], runner._safe_point_markers(self.project, [spelling], None))


if __name__ == '__main__':
    unittest.main()
