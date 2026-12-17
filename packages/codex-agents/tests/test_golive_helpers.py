"""GL-STORE-12/13: fixed helper provenance and project execution refusal."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import runner, runner_proc, container_runtime
from test_framework import requirements


class HostHelperTests(unittest.TestCase):
    __why_not_scenario__ = 'Fake processes and planted project executables test selection without an engine or live helper.'

    @requirements('GL-STORE-12')
    def test_helper_selection_is_fixed_installed_and_digest_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            planted = Path(tmp).resolve() / 'podman'
            planted.write_text('#!/bin/sh\nexit 0\n')
            planted.chmod(0o755)
            client = container_runtime.SubprocessPodman(str(planted))
            with self.assertRaises((OSError, ValueError)):
                client.path()

    @requirements('GL-STORE-13')
    def test_children_check_never_executes_project_content(self):
        from tests.helper_pins import pin_helpers
        pin_helpers(self)
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            sentinel = project / 'executed'
            (project / 'sitecustomize.py').write_text('open(' + repr(str(sentinel)) + ', "w").close()')
            instance = object.__new__(runner.Runner)
            instance.project, instance._settings_root = project, None
            instance.policy = {'children_check': runner.CHILDREN_CHECK_FORMS[0]}
            def run(argv, **kwargs):
                self.assertNotEqual(project, kwargs['cwd'], 'helper cwd must be its fixed installed directory')
                return runner_proc.Result(0, b'{"unreadable":false,"children_running":false}', b'', False, False)
            with mock.patch.object(runner_proc, 'run', side_effect=run):
                result = instance.gather_children()
            self.assertEqual('none open', result)
            self.assertFalse(sentinel.exists())

    @requirements('GL-STORE-12')
    def test_recorded_digest_refuses_tampering_and_path_environment(self):
        import hashlib
        import os
        from codex_agents import installed_helpers
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            installed, project = base / 'installed', base / 'project'
            installed.mkdir()
            project.mkdir()
            helper = installed / 'cli.py'
            helper.write_text('trusted helper')
            (project / 'cli.py').write_text('planted helper')
            digest = hashlib.sha256(helper.read_bytes()).hexdigest()
            with mock.patch.object(installed_helpers, 'RUNTIME_ROOT', installed), \
                    mock.patch.object(installed_helpers, 'HELPER_DIGESTS', {'cli.py': digest}), \
                    mock.patch.dict(os.environ, {'PATH': str(project), 'PYTHONPATH': str(project)}):
                self.assertEqual(helper, installed_helpers.checked_helper('cli.py', project))
                helper.write_text('tampered helper')
                with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                    installed_helpers.checked_helper('cli.py', project)

    @requirements('GL-STORE-12', 'GL-STORE-13')
    def test_review_helper_ignores_project_cli(self):
        from codex_agents import review_runner
        from tests import test_dupd1_service_launch as fixtures
        fixture = fixtures.ServiceLaunchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        project = fixture.installed()
        copy = fixture.protected(project)
        planted = project / 'cli.py'
        planted_body = 'raise AssertionError("project helper executed")'
        planted.write_text(planted_body)
        with fixture.located(), mock.patch.object(runner_proc, 'run') as run:
            run.return_value = runner_proc.Result(0, b'{}', b'', False, False)
            self.assertEqual({}, review_runner.project_cli(project)('learning-update-check'))
        run.assert_called_once()
        argv = run.call_args.args[0]
        self.assertEqual(str(copy / '.codex/orchestration/cli.py'), argv[6])
        self.assertNotEqual(project, run.call_args.kwargs['cwd'])
        self.assertEqual(planted_body, planted.read_text())

    @requirements('GL-STORE-12', 'GL-STORE-13')
    def test_review_helper_refuses_mutated_installed_cli_before_spawn(self):
        from tests.helper_pins import pin_helpers
        pin_helpers(self)
        from codex_agents import review_runner, installed_helpers
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            with installed_helpers.protected_helper('cli.py', project):
                pass  # provision a valid install and protected copy before corruption
            installed = project / '.codex/orchestration/cli.py'
            installed.write_text('raise AssertionError("mutated installed helper executed")')
            with mock.patch.object(runner_proc, 'run') as run:
                with self.assertRaisesRegex(ValueError, "runtime copy differs from the project's installed files"):
                    review_runner.project_cli(project)('learning-update-check')
            run.assert_not_called()

    @requirements('GL-STORE-12')
    def test_watchdog_digest_is_checked_before_spawn(self):
        from codex_agents import bridge, installed_helpers
        with mock.patch.object(installed_helpers, 'protected_helper', side_effect=ValueError('digest mismatch')), \
                mock.patch.object(bridge.subprocess, 'Popen') as spawn, \
                mock.patch.object(bridge, 'await_ready', return_value=True):
            refused = False
            try:
                bridge._WatchdogOwner().start(123, 'birth', 1.0)
            except (ValueError, bridge._Abort):
                refused = True
            self.assertTrue(refused, 'watchdog must refuse a mismatched recorded digest')
            spawn.assert_not_called()

    @requirements('GL-STORE-12', 'GL-STORE-13')
    def test_project_host_never_selects_planted_project_entry(self):
        from codex_agents import project_host_client, installed_helpers
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            planted = project / '.codex/orchestration/project_host.py'
            planted.parent.mkdir(parents=True)
            planted.write_text('raise AssertionError("project code executed")')
            with project_host_client._service_entry(planted, project) as chosen:
                self.assertIsNone(chosen)
            from tests import test_dupd1_service_launch as fixtures
            fixture = fixtures.ServiceLaunchTests()
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            installed = fixture.installed()
            fixture.protected(installed)
            with fixture.located(), mock.patch.object(installed_helpers, 'checked_runtime_helper',
                    side_effect=ValueError('digest mismatch')) as checked:
                with project_host_client._service_entry(planted, installed) as chosen:
                    self.assertIsNone(chosen)
                checked.assert_called_once()

    @requirements('GL-STORE-13')
    def test_children_check_body_ignores_project_script_sentinels(self):
        import cli
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            project, state = base / 'project', base / 'state'
            project.mkdir()
            state.mkdir()
            sentinel = base / 'executed'
            script = 'open(' + repr(str(sentinel)) + ', "w").close()\n'
            for name in ('sitecustomize.py', 'project_host.py', 'cli.py', 'children_check.py'):
                (project / name).write_text(script)
            with mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('spawn forbidden')):
                report = cli._update_check_report(state, project)
            self.assertFalse(report['unreadable'])
            self.assertFalse(report['children_running'])
            self.assertFalse(sentinel.exists())

    @requirements('GL-STORE-12')
    def test_helper_project_boundary_resolves_both_path_spellings(self):
        import hashlib
        from codex_agents import installed_helpers
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            project = base / 'project'
            project.mkdir()
            helper = project / 'cli.py'
            helper.write_text('project content')
            alias = base / 'alias'
            alias.symlink_to(project, target_is_directory=True)
            for installed, root in ((alias, project), (project, alias)):
                with self.subTest(installed=installed, project=root), \
                        mock.patch.object(installed_helpers, 'RUNTIME_ROOT', installed), \
                        mock.patch.object(installed_helpers, 'HELPER_DIGESTS',
                                          {'cli.py': hashlib.sha256(helper.read_bytes()).hexdigest()}):
                    with self.assertRaises((OSError, ValueError)) as refused:
                        installed_helpers.checked_helper('cli.py', root)
                    self.assertIsInstance(refused.exception, ValueError)
                    self.assertIn('inside child-writable project', str(refused.exception))


@requirements('GL-STORE-12', why_not_scenario='Real installer copies with recorded process calls; no service or engine starts.')
class RemainingCallerTests(unittest.TestCase):
    def setUp(self):
        from tests import test_dupd1_service_launch as fixtures
        from codex_agents import installed_helpers
        from tests.support import ORCHESTRATION_ROOT
        self.assertEqual(ORCHESTRATION_ROOT, installed_helpers.RUNTIME_ROOT)
        self.fixture = fixtures.ServiceLaunchTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.enterContext(self.fixture.located())
        self.project = self.fixture.installed()
        self.copy = self.fixture.protected(self.project)
        self.runtime = self.copy / '.codex/orchestration'

    def invoke(self, caller, start, *, bound=True):
        from codex_agents import bridge, host_commands, review_runner
        if caller == 'children':
            instance = object.__new__(runner.Runner)
            instance.project, instance._settings_root = self.project, None
            instance.policy = {'children_check': runner.CHILDREN_CHECK_FORMS[0]}
            with mock.patch.object(runner_proc, 'run', side_effect=start):
                return instance.gather_children()
        if caller == 'review':
            with mock.patch('subprocess.run', side_effect=start), \
                    mock.patch.object(runner_proc, 'run', side_effect=start):
                return review_runner.project_cli(self.project)('learning-update-check')
        # Only supply the binding a protected caller has; do not replace RUNTIME_ROOT
        # or the selector. All copy selection, full verification and locking are real.
        with mock.patch.object(host_commands, 'bound_project_root', return_value=self.project if bound else None) as binding, \
                mock.patch.object(bridge.subprocess, 'Popen', side_effect=start), \
                mock.patch.object(bridge, 'await_ready', return_value=True):
            try:
                owner = bridge._WatchdogOwner()
                owner.start(123, 'birth', 1.0)
                return owner
            finally:
                if binding.called:
                    from codex_agents import installed_helpers
                    binding.assert_called_once_with(installed_helpers.RUNTIME_ROOT)

    def test_three_callers_refuse_source_without_protected_authority(self):
        import shutil
        from codex_agents import bridge
        shutil.rmtree(self.copy)
        for caller in ('children', 'review', 'watchdog'):
            with self.subTest(caller=caller):
                started = mock.Mock(return_value=runner_proc.Result(0, b'{}', b'', False, False))
                try:
                    self.invoke(caller, started, bound=False)
                except (ValueError, bridge._Abort):
                    pass
                started.assert_not_called()

    def test_three_callers_pin_protected_copy_through_execution_and_block_replacement(self):
        import os
        from codex_agents import host_commands, bridge
        for caller in ('children', 'review', 'watchdog'):
            with self.subTest(caller=caller):
                seen = []
                def start(command, **options):
                    seen.append(command)
                    expected = self.runtime / ('codex_agents/process_tree.py' if caller == 'watchdog' else 'cli.py')
                    self.assertEqual(str(expected), command[6])
                    container = host_commands._copy_container(self.copy)
                    try:
                        held = host_commands._lock_copy(container, self.copy.name, exclusive=True)
                        if held is not None:
                            os.close(held)
                        self.assertIsNone(held, 'execution lost the protected copy pin')
                    finally:
                        os.close(container)
                    before = expected.stat().st_ino
                    with self.assertRaisesRegex(host_commands.HostCommandError, 'in use'):
                        host_commands.install_runtime_copy(self.project, clone_root=self.fixture.base / 'replacement')
                    self.assertEqual(before, expected.stat().st_ino)
                    if caller == 'watchdog':
                        return mock.Mock()
                    return runner_proc.Result(0, b'{"unreadable":false,"children_running":false}', b'', False, False)
                try:
                    result = self.invoke(caller, start)
                    if caller == 'watchdog':
                        result._process.wait.side_effect = TimeoutError('still running')
                        self.assertFalse(result.reap())
                        container = host_commands._copy_container(self.copy)
                        try:
                            held = host_commands._lock_copy(container, self.copy.name, exclusive=True)
                            if held is not None:
                                os.close(held)
                            self.assertIsNone(held, 'unreaped watchdog lost pin')
                        finally:
                            os.close(container)
                        result._process.wait.side_effect = None
                        result._process.wait.return_value = 0
                        self.assertTrue(result.reap())
                except (ValueError, bridge._Abort) as error:
                    self.fail(f'{caller} refused valid protected runtime: {error}')
                self.assertEqual(1, len(seen), 'valid protected helper must run')
                container = host_commands._copy_container(self.copy)
                try:
                    held = host_commands._lock_copy(container, self.copy.name, exclusive=True)
                    self.assertIsNotNone(held, 'completed execution leaked pin')
                    os.close(held)
                finally:
                    os.close(container)

    def test_three_callers_refuse_transitive_tampering(self):
        from codex_agents import bridge
        transitive = self.runtime / 'codex_agents/container_runtime.py'
        transitive.write_text(transitive.read_text() + '\n# tampered\n')
        for caller in ('children', 'review', 'watchdog'):
            with self.subTest(caller=caller):
                start = mock.Mock(return_value=runner_proc.Result(0, b'{}', b'', False, False))
                try:
                    self.invoke(caller, start)
                except (ValueError, bridge._Abort):
                    pass
                start.assert_not_called()

    @requirements('GL-ID-3', 'S26-REFUSAL')
    def test_review_open_busy_cli_exit_keeps_plain_retry(self):
        import contextlib
        import io
        import json
        from types import SimpleNamespace
        from tests.test_bridge import cli
        from tests.test_review_runner import ReviewRunnerTests, FakeCli
        from codex_agents import review_runner
        case = ReviewRunnerTests('runTest')
        self.addCleanup(case.doCleanups)
        case.setUp()
        route = {'provider': 'codex', 'dispatch': 'host'}
        args = SimpleNamespace(command='learning-open-host-run', host_client='codex-host-v1',
            project_root=self.project, state_root=case.state, task='task', route='route',
            assignment='assignment', parent_grant=None, fallback_receipt=None)
        refusal = cli.RuntimeOpenError('cocolo_login_busy', message='The selected login is busy. Please retry later.')
        out = io.StringIO()
        with mock.patch.object(cli, 'build_parser') as parser, \
                mock.patch.object(cli, '_require_protected_runtime'), mock.patch.object(cli, '_require_own_roots'), \
                mock.patch.object(cli, '_json_input', side_effect=[{}, route, {}, None]), \
                mock.patch.object(cli, 'validate_assignment'), mock.patch.object(cli, 'load_effective_policy'), \
                mock.patch.object(cli, '_installed_route', return_value=route), \
                mock.patch.object(cli, '_start_project_host'), mock.patch.object(cli, 'api_keys_present', return_value=False), \
                mock.patch.object(cli, 'open_routed_task', side_effect=refusal) as opened, \
                contextlib.redirect_stdout(out):
            parser.return_value.parse_args.return_value = args
            rc = cli.main()
        opened.assert_called_once()
        self.assertEqual(2, rc)
        reply = json.loads(out.getvalue())
        self.assertIs(reply['ready'], False)
        self.assertEqual('cocolo_login_busy', reply['reason_code'])
        other = FakeCli()
        def invoke(name, *values):
            if name == 'learning-open-host-run':
                return review_runner.project_cli(self.project)(name, *values)
            return other(name, *values)
        done = runner_proc.Result(rc, out.getvalue().encode(), b'', False, False)
        with mock.patch.object(runner_proc, 'run', return_value=done) as run, \
                self.assertRaises(review_runner.ReviewError) as caught:
            case.run_step('worker', invoke)
        run.assert_called_once()
        self.assertEqual('learning-open-host-run', run.call_args.args[0][7])
        self.assertNotIn('dispatch', other.calls)
        self.assertEqual('cocolo_login_busy', caught.exception.reason_code)
        self.assertRegex(str(caught.exception), 'busy.*retry')

    @requirements('GL-STORE-11', 'GL-ID-3')
    def test_busy_label_does_not_accept_other_failed_process_replies(self):
        import contextlib
        from codex_agents import installed_helpers, refusal_steps, review_runner
        busy = b'{"ready":false,"reason_code":"cocolo_login_busy","error":"busy","next_step":"retry"}'
        name = 'learning-open-host-run'
        cases = [(name, 1, busy, False, False), ('dispatch', 2, busy, False, False),
                 (name, 2, busy, True, False), (name, 2, busy, False, True)]
        for raw in (busy.replace(b'false', b'true'), busy.replace(b'false', b'0'),
                    busy + b'{}', busy.replace(b'"ready":', b'"ready":true,"ready":'),
                    busy.replace(b'login_busy', b'login_unknown'), busy[:-1] + b',"run_handle":"unexpected"}'):
            cases.append((name, 2, raw, False, False))
        for command, code, raw, timeout, cut in cases:
            with self.subTest(command=command, code=code, raw=raw, timeout=timeout, cut=cut), \
                    mock.patch.object(installed_helpers, 'protected_helper',
                                      return_value=contextlib.nullcontext(self.runtime / 'cli.py')), \
                    mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(code, raw, b'', timeout, cut)):
                self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable'},
                                 review_runner.project_cli(self.project)(command))
        unavailable = busy.replace(b'login_busy', b'login_unavailable')
        with mock.patch.object(installed_helpers, 'protected_helper',
                               return_value=contextlib.nullcontext(self.runtime / 'cli.py')), \
                mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(2, unavailable, b'', False, False)):
            self.assertEqual({'ready': False, 'reason_code': 'cocolo_login_unavailable', 'step': name,
                              'next_step': refusal_steps.next_step('cocolo_login_unavailable')},
                             review_runner.project_cli(self.project)(name))

    @requirements('GL-STORE-11')
    def test_review_reply_bounds_refuse_and_recover(self):
        from codex_agents import review_runner
        for raw in (b'{"x":NaN}', b'[' * 65 + b'0' + b']' * 65, b' ' * (1048576 + 1)):
            with self.subTest(raw_size=len(raw)), \
                    mock.patch('subprocess.run', return_value=mock.Mock(stdout=raw)), \
                    mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(0, raw, b'', False, len(raw) > 1048576)):
                self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable'},
                                 review_runner.project_cli(self.project)('learning-update-check'))
        with mock.patch('subprocess.run', return_value=mock.Mock(stdout=b'{"ready":true}')), \
                mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(0, b'{"ready":true}', b'', False, False)) as run:
            self.assertEqual({'ready': True}, review_runner.project_cli(self.project)('learning-update-check'))
            self.assertIsNotNone(run.call_args, 'review capture must be bounded')
            self.assertEqual((15, 1048576), (run.call_args.kwargs['timeout'], run.call_args.kwargs['limit']))


@requirements('GL-STORE-12', why_not_scenario='Explicit fixture authority with recorded launches; no engine or provider.')
class WatchdogFixtureTests(unittest.TestCase):
    def test_deadline_fixture_authorizes_the_real_watchdog_selection(self):
        from codex_agents import bridge
        from tests.test_bridge_deadline_delivery import BufferedDeadlineTests
        from codex_agents import installed_helpers
        case = BufferedDeadlineTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        owner = bridge._WatchdogOwner()
        with mock.patch.object(bridge.subprocess, 'Popen') as spawn, \
                mock.patch.object(bridge, 'await_ready', return_value=True):
            try:
                owner.start(123, 'birth', 1.0)
            except bridge._Abort as error:
                self.fail(f'fixture watchdog selection refused: {error.__cause__}')
            self.assertEqual(str(installed_helpers.RUNTIME_ROOT / 'codex_agents/process_tree.py'), spawn.call_args.args[0][6])
            spawn.return_value.wait.return_value = 0
            self.assertTrue(owner.reap())



@requirements('GL-STORE-12', why_not_scenario='Fixed digest table and strict source refusal; no process starts.')
class AcceptanceProvenanceTests(unittest.TestCase):
    def test_every_legacy_helper_digest_matches_its_file(self):
        import hashlib
        from codex_agents import installed_helpers
        for name, expected in installed_helpers.HELPER_DIGESTS.items():
            with self.subTest(helper=name):
                self.assertEqual(expected, hashlib.sha256((installed_helpers.RUNTIME_ROOT / name).read_bytes()).hexdigest())

    def test_helper_digest_history_keeps_the_recorded_0896_cli_digest(self):
        from codex_agents import installed_helpers
        history = installed_helpers.HELPER_DIGEST_HISTORY
        self.assertIn('1343ef5a4f5c4e7dc0d97130a3e59fc56289be1c2bfe4c82c2802f336ee9d5d4', history['cli.py'])
        for name, older in history.items():
            self.assertNotIn(installed_helpers.HELPER_DIGESTS[name], older)

    def test_unbound_source_watchdog_refuses_with_plain_reason(self):
        from codex_agents import bridge, host_commands, installed_helpers
        from tests.support import ORCHESTRATION_ROOT
        self.assertEqual(ORCHESTRATION_ROOT, installed_helpers.RUNTIME_ROOT)
        self.assertIsNone(host_commands.bound_project_root(ORCHESTRATION_ROOT))
        owner = bridge._WatchdogOwner()
        with mock.patch.object(bridge.subprocess, 'Popen') as spawn:
            with self.assertRaises(bridge._Abort) as refused:
                owner.start(123, 'birth', 1.0)
            self.assertEqual('watchdog_unavailable', str(refused.exception))
            self.assertEqual('no trusted protected runtime copy', str(refused.exception.__cause__))
            spawn.assert_not_called()
        self.assertTrue(owner.reap())


@requirements('GL-STORE-12', why_not_scenario='Real installation and selection with disposable owner paths; no process launch.')
class FixtureSelectionTests(unittest.TestCase):
    def test_pin_cleanup_respects_each_callers_own_overrides(self):
        from codex_agents import host_paths, installed_helpers, project_host_client
        from tests.helper_pins import pin_helper_processes

        original = (host_paths.account_home, project_host_client._service_entry, installed_helpers.RUNTIME_ROOT)
        for _ in range(2):
            home, entry = mock.Mock(), mock.Mock()
            with mock.patch.object(host_paths, 'account_home', home), \
                    mock.patch.object(project_host_client, '_service_entry', entry):
                case = unittest.TestCase()
                try:
                    pin_helper_processes(case)
                    self.assertIsNot(home, host_paths.account_home)
                    self.assertIsNot(entry, project_host_client._service_entry)
                finally:
                    case.doCleanups()
                self.assertIs(home, host_paths.account_home)
                self.assertIs(entry, project_host_client._service_entry)
            self.assertEqual(original, (host_paths.account_home, project_host_client._service_entry,
                                        installed_helpers.RUNTIME_ROOT))

    def test_nested_pin_keeps_outer_files_and_restores_its_selection(self):
        from codex_agents import host_commands, host_paths, installed_helpers, project_host_client
        from tests.helper_pins import pin_helper_processes

        outer = unittest.TestCase()
        self.addCleanup(outer.doCleanups)
        first = pin_helper_processes(outer)
        folder = host_commands.account_home()
        self.assertTrue(folder.is_relative_to(Path(tempfile.gettempdir()).resolve()))
        marker = folder / 'outer-only'
        marker.write_bytes(b'outer')
        home, entry = host_paths.account_home, project_host_client._service_entry
        for _ in range(2):
            nested = unittest.TestCase()
            try:
                second = pin_helper_processes(nested)
                self.assertTrue(marker.is_file(), 'outer home was replaced while in use')
                self.assertNotEqual(first, second)
                self.assertNotEqual(folder, host_commands.account_home())
                self.assertFalse((host_commands.account_home() / marker.name).exists())
                with installed_helpers.protected_helper('cli.py') as selected:
                    self.assertEqual(second / 'cli.py', selected)
            finally:
                nested.doCleanups()
            self.assertIs(home, host_paths.account_home)
            self.assertIs(entry, project_host_client._service_entry)
            self.assertEqual(first, installed_helpers.RUNTIME_ROOT)
            self.assertEqual(b'outer', marker.read_bytes())
            with installed_helpers.protected_helper('cli.py') as selected:
                self.assertEqual(first / 'cli.py', selected)

    def test_fixture_reset_restores_project_home_and_state_contents(self):
        from codex_agents import host_commands
        from codex_agents.collector_paths import default_state_root
        from tests.helper_pins import pin_helpers

        case = unittest.TestCase()
        try:
            runtime = pin_helpers(case)
            project = host_commands.bound_project_root(runtime)
            roots = (project, host_commands.account_home(), default_state_root())
            self.assertEqual(3, len(set(roots)))
            for path in roots:
                self.assertTrue(path.is_relative_to(Path(tempfile.gettempdir()).resolve()))
                (path / 'case-only').write_bytes(b'from first case')
            manifest = project / host_commands.MANIFEST_RELATIVE
            original = manifest.read_bytes()
            manifest.write_bytes(b'changed')
        finally:
            case.doCleanups()
        fresh = pin_helpers(self)
        self.assertEqual(roots, (host_commands.bound_project_root(fresh), host_commands.account_home(),
                                 default_state_root()))
        self.assertEqual(original, manifest.read_bytes())
        for path in roots:
            self.assertFalse((path / 'case-only').exists())

    def test_fixture_cache_isolates_tampering_and_account_paths(self):
        from codex_agents import host_commands, installed_helpers
        from codex_agents.collector_paths import default_state_root
        from tests.helper_pins import pin_helpers

        first = unittest.TestCase()
        try:
            runtime = pin_helpers(first)
            first_project = host_commands.bound_project_root(runtime)
            first_home = host_commands.account_home()
            first_state = default_state_root()
            helper = runtime / 'cli.py'
            original = helper.read_bytes()
            helper.write_bytes(original + b'\n# tampered fixture\n')
            with self.assertRaises(ValueError), installed_helpers.protected_helper('cli.py'):
                self.fail('tampered copy accepted')
            copy = runtime.parents[1]
            pin_path = copy.parent / host_commands.PINS / (copy.name + '.lock')
            pin_path.unlink()
        finally:
            first.doCleanups()

        second = unittest.TestCase()
        try:
            restored = pin_helpers(second)
            second_project = host_commands.bound_project_root(restored)
            second_home = host_commands.account_home()
            second_state = default_state_root()
            self.assertEqual(runtime, restored)
            self.assertEqual(first_project, second_project)
            self.assertEqual(first_home, second_home)
            self.assertEqual(first_state, second_state)
            self.assertTrue(all(path.is_relative_to(Path(tempfile.gettempdir()).resolve()) for path in
                                (first_project, first_home, first_state,
                                 second_project, second_home, second_state)))
            self.assertEqual(original, (restored / 'cli.py').read_bytes())
            self.assertTrue(pin_path.is_file(), 'restored copy needs a pin before concurrent selection')
            import bytecode_runtime
            project = host_commands.bound_project_root(restored)
            self.assertIsNone(bytecode_runtime.fresh_problem(
                lambda: host_commands.runtime_copy_problem(restored.parents[1], project)))
            with installed_helpers.protected_helper('cli.py') as chosen:
                self.assertEqual(restored / 'cli.py', chosen)
        finally:
            second.doCleanups()

    def test_fixture_keeps_real_selector_and_refusal_controls(self):
        from codex_agents import installed_helpers, host_commands
        from tests.helper_pins import pin_helpers
        from tests.support import ORCHESTRATION_ROOT
        selector = installed_helpers.protected_helper
        root = pin_helpers(self)
        self.assertIs(selector, installed_helpers.protected_helper, 'fixture substitutes the selector')
        with selector('cli.py') as chosen:
            self.assertEqual(root / 'cli.py', chosen)
            self.assertNotEqual(ORCHESTRATION_ROOT / 'cli.py', chosen)
        with mock.patch.object(installed_helpers, 'RUNTIME_ROOT', ORCHESTRATION_ROOT):
            with self.assertRaises(ValueError), selector('cli.py'):
                self.fail('source accepted')
        binding = root.parent.parent / host_commands.BINDING_RELATIVE
        raw = binding.read_bytes()
        binding.unlink()
        with self.assertRaises(ValueError), selector('cli.py'):
            self.fail('unbound copy accepted')
        binding.write_bytes(raw)
        helper = root / 'cli.py'
        helper.write_bytes(helper.read_bytes() + b'\n# changed digest\n')
        with self.assertRaises(ValueError), selector('cli.py'):
            self.fail('changed digest accepted')
