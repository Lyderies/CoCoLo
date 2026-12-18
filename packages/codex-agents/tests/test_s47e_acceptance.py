"""ACCEPT-2: real adapters, disposable homes, intercepted process boundaries."""
# ruff: noqa: I001 -- support bootstraps the native package.
import os
import importlib.util
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock
from tests import support
from tests.learning_support import assignment
from tests.test_s1_child_launch import isolated_owner_state
from test_framework import requirements
from codex_agents import bridge, child_launch, providers
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.adapters.codex_runner import CodexTransport

WHY = 'Public adapters run until an intercepted process boundary; no provider, socket or container starts.'
REASON = 'codex_personal_instructions_present'
SETTING = 'project_doc_max_bytes=0'


class BoundaryReached(Exception):
    pass


class AcceptanceTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(isolated_owner_state(self.root))
        self.clean, self.unsafe = self.root / 'clean', self.root / 'unsafe'
        for home in (self.clean, self.unsafe):
            (home / '.codex').mkdir(parents=True)
        (self.unsafe / '.codex/AGENTS.md').write_text('private')
        self.enterContext(mock.patch.dict(os.environ, self.env(self.clean)))
        self.enterContext(mock.patch.object(child_launch.pwd, 'getpwuid',
            return_value=SimpleNamespace(pw_dir=str(self.clean), pw_name='fixture')))

    def env(self, home):
        return {'HOME': str(home), 'CODEX_HOME': str(home / '.codex')}

    @requirements('S47E-C1', why_not_scenario=WHY)
    def test_observation_and_billing_zero_budget(self):
        for path, tail in (('observation', ['app-server', '--listen', 'stdio://']),
                           ('billing', ['exec', '--json', '-'])):
            with self.subTest(path=path):
                launch = child_launch.child_launch('codex', ['/fake/codex', *tail], self.env(self.clean), path=path)
                self.assertIn(SETTING, launch.argv)
                self.assertEqual(launch, child_launch.child_launch('codex', launch.argv, launch.environment, path=path))
                for override in (['-c', 'project_doc_max_bytes=1'], ['--config=project_doc_max_bytes=1'],
                                 ['-cproject_doc_max_bytes=1']):
                    with self.assertRaises(ValueError):
                        child_launch.child_launch('codex', [*launch.argv[:2], *override, *launch.argv[2:]],
                                                  launch.environment, path=path)

    @requirements('S47E-C2', why_not_scenario=WHY)
    def test_runner_checks_transport_environment_before_diagnostic(self):
        from tests.test_s32_runner import RunnerTests
        RunnerTests.setUp(self)
        runner = RunnerTests.runner(self)
        with mock.patch.object(CodexTransport, 'env', return_value=self.env(self.unsafe)), \
                mock.patch.object(runner, 'codex_unavailable_reason', return_value='boundary') as diagnostic:
            self.assertFalse(runner.begin_session('codex', 'gpt-6.1-sol', 'high', 'task'))
            self.assertEqual(REASON, runner._stop)
            diagnostic.assert_not_called()
        self.assertEqual([], runner.crash_times)

    @requirements('S47E-C3', why_not_scenario=WHY)
    def test_codex_home_must_be_real_owned_directory(self):
        for kind in ('missing', 'file', 'symlink', 'foreign-owner'):
            with self.subTest(kind=kind):
                home = self.root / kind
                if kind == 'file':
                    home.touch()
                elif kind == 'symlink':
                    home.symlink_to(self.clean / '.codex', target_is_directory=True)
                elif kind == 'foreign-owner':
                    home.mkdir()
                original = os.lstat
                def inspect(path, *args, **kwargs):
                    info = original(path, *args, **kwargs)
                    if kind == 'foreign-owner' and Path(path) == home:
                        return SimpleNamespace(st_mode=info.st_mode, st_uid=os.getuid() + 1)
                    return info
                with mock.patch.object(child_launch.os, 'lstat', side_effect=inspect):
                    with self.assertRaises(child_launch.CodexPersonalInstructionsRefused) as caught:
                        child_launch.check_codex_personal_instructions({'CODEX_HOME': str(home)})
                self.assertIn(str(home), caught.exception.message)

    @requirements('S47E-C3', 'S47E-C4', why_not_scenario=WHY)
    def test_container_preparation_refuses_unnamed_mount(self):
        from codex_agents.owned_execution import ExecutionTicket
        ticket = object.__new__(ExecutionTicket)
        for process_home in (self.clean, self.unsafe):
            with self.subTest(process_home=process_home.name), mock.patch.dict(os.environ, self.env(process_home)), \
                    mock.patch.object(ExecutionTicket, 'container_enabled', return_value=True), \
                    mock.patch.object(ExecutionTicket, 'prepare_container') as prepare:
                with self.assertRaises(child_launch.CodexPersonalInstructionsRefused):
                    CodexAdapter().prepare_container_bridge(ticket, ['/fake/codex', 'exec'], b'task', self.root)
                prepare.assert_not_called()

    @requirements('S47E-C4', why_not_scenario=WHY)
    def test_public_adapters_use_child_home_before_first_process(self):
        from tests.test_gate_server import server
        for path in ('bridge', 'gate', 'runner-start', 'runner-resume', 'observation'):
            for unsafe_child in (True, False):
                with self.subTest(path=path, unsafe_child=unsafe_child):
                    child = self.unsafe if unsafe_child else self.clean
                    parent = self.clean if unsafe_child else self.unsafe
                    env = self.env(child)
                    boundary = mock.Mock(side_effect=BoundaryReached)
                    with mock.patch.dict(os.environ, self.env(parent)), \
                            mock.patch.object(providers, '_home', return_value=str(child)), \
                            mock.patch.object(providers, 'resolve_client', return_value=('/fake/codex', '0'*64)), \
                            mock.patch.object(bridge, 'run_child', boundary), \
                            mock.patch('codex_agents.adapters.codex_runner.orch_proc.ProcGroup', boundary):
                        error = None
                        report = None
                        try:
                            if path == 'bridge':
                                _, report = CodexAdapter().bridge_run_codex(bridge, ledger=None, project_id='fixture',
                                    route={'model': 'fixture', 'effort': 'high'}, assignment=assignment(),
                                    export=self.root, control=self.root, schema=b'{"type":"object"}', environ=env,
                                    deadline_seconds=1, executable='/fake/codex', worker_result_path=None,
                                    role_prompt='task', _execution=None, raw_answer=None)
                            elif path == 'gate':
                                gate, _ = server('codex')
                                env = {'CODEX_HOME': str(child / '.codex')}
                                child_launch.pwd.getpwuid.return_value.pw_dir = str(self.root / 'account')
                                CodexAdapter().open_gate_session(gate, executable='/fake/codex', cwd=gate.policy.workspace,
                                    environ={'CODEX_HOME': env['CODEX_HOME']}, model='fixture', effort='high',
                                    prompt='task', popen=boundary)
                            elif path.startswith('runner'):
                                transport = CodexTransport({})
                                if path == 'runner-resume':
                                    transport.start('fixture', 'high', self.root, self.env(self.clean))
                                    transport.thread_id = '00000000-0000-4000-8000-000000000001'
                                    transport._env = env
                                else:
                                    transport.start('fixture', 'high', self.root, env)
                                transport.send('task')
                            else:
                                CodexAdapter().observe(digest_key=b'k'*32, observed_at_ms=1, project_root=self.root,
                                    tmpdir=self.root, environ=env, popen=boundary)
                        except (ValueError, BoundaryReached) as caught:
                            error = caught
                        if unsafe_child:
                            boundary.assert_not_called()
                            self.assertEqual(REASON, report['outcome'] if report else getattr(error, 'reason_code', None))
                        else:
                            self.assertEqual(1, boundary.call_count)
                        child_launch.pwd.getpwuid.return_value.pw_dir = str(self.clean)

    @requirements('S47E-C1', 'S47E-C2', 'S47E-C5', why_not_scenario=WHY)
    def test_documentation_states_coverage_and_probe_limits(self):
        root = support.ORCHESTRATION_ROOT.parents[4]
        evidence = (root / 'docs/requirements/s47e/EVIDENCE.md').read_text()
        self.assertIn('Live and mock probes covered the bridge path only', evidence)
        self.assertIn('fallback filenames are excluded by the zero budget', evidence)
        self.assertIn('Fallback-named files were not probed', evidence)
        for name in ('CHANGELOG.md', 'docs/security-model.md', 'docs/requirements/s47e/EVIDENCE.md'):
            self.assertIn('observation and billing', (root / name).read_text())
        security = (root / 'docs/security-model.md').read_text()
        self.assertIn('Fixed non-model exemptions', security)

    @requirements('S47E-C6', 'S47E-D3', why_not_scenario=WHY)
    def test_brief_and_status_have_no_owner_paths(self):
        root = support.ORCHESTRATION_ROOT.parents[4] / 'docs/requirements/s47e'
        tracked = subprocess.check_output(['git', 'ls-files', '-z', '--', '*.md', '*.py'], cwd=root).decode().split('\0')
        self.assertIn('live_checks.py', tracked)
        self.assertIn('gate_checks.py', tracked)
        for name in filter(None, tracked):
            with self.subTest(name=name):
                text = (root / name).read_text()
                self.assertNotRegex(text, r'/Users/[^/\s]+|/home/[^/\s]+|~/Code/temp/|/tmp/claude-\d+|/(?:private/)?var/folders/|live-homes')

    def _selected_container_home(self, reserved):
        from tests.test_container_launch_journal import fake_launcher, write_intent, deadline_ms
        from tests.login_identity_support import PLACEHOLDER, fixture_bind_identity
        from codex_agents.adapters import codex
        from codex_agents.login_store import LoginStore
        from codex_agents.owned_execution import OwnedExecutionKey, OwnedExecutionRegistry
        launcher = fake_launcher(self)
        self.addCleanup(launcher.close)
        launcher.config = replace(launcher.config, login_names=(('codex', 'reader'),))
        store = LoginStore(launcher.runtime.state_root, owner_home=self.root / 'owner')
        selected = store.login('codex', 'reader')
        fixture_bind_identity(store, 'codex', 'reader', PLACEHOLDER)
        self.assertEqual(PLACEHOLDER, store.bound_identity('codex', 'reader'))
        token = write_intent(launcher)
        bridge_id = 'brg_' + token[4:]
        launcher.journal.admitted(token, bridge_id, deadline_ms())
        intent = launcher.journal.container_entry(bridge_id)
        if reserved:
            launcher.admit_dispatch(intent['run_handle'], 'codex', account_fingerprint=PLACEHOLDER)
            selected = launcher._admissions[intent['run_handle']].selected
            # A later config change must not replace the already reserved login.
            launcher.config = replace(launcher.config, login_names=(('codex', 'other'),))
            other = store.login('codex', 'other')
            self.assertNotEqual(selected.path, other.path)
            self.assertEqual('other', dict(launcher.config.login_names)['codex'])
        identity = ('codex', 'reader', store.root / 'logins/codex/reader')
        self.assertEqual(identity, (selected.provider, selected.name, selected.path))
        adapter = CodexAdapter()
        for unsafe_child in (True, False):
            with self.subTest(reserved=reserved, unsafe_child=unsafe_child):
                (selected.path / 'AGENTS.md').write_text('private' if unsafe_child else '')
                parent = self.clean if unsafe_child else self.unsafe
                registry = OwnedExecutionRegistry()
                registry.container_launch = launcher
                ticket = registry.issue(OwnedExecutionKey('prj_' + 'a'*32, 'b'*64,
                    'run:' + 'c'*64, bridge_id), deadline_ns=time.monotonic_ns() + 60_000_000_000)
                original_request = deepcopy({'bridge_argv': ('/fake/codex', 'exec'),
                    'bridge_stdin': b'task', 'workspace': str(self.workspace)})
                boundary = mock.Mock(return_value='inert-handle')
                with mock.patch.dict(os.environ, self.env(parent)), \
                        mock.patch.object(registry, 'prepare_container', wraps=registry.prepare_container) as prepare, \
                        mock.patch.object(codex, 'check_codex_personal_instructions',
                                          wraps=child_launch.check_codex_personal_instructions) as check:
                    if unsafe_child:
                        with self.assertRaises(child_launch.CodexPersonalInstructionsRefused) as caught:
                            adapter.prepare_container_bridge(ticket, original_request['bridge_argv'],
                                original_request['bridge_stdin'], self.workspace)
                        self.assertIn(str(selected.path / 'AGENTS.md'), caught.exception.message)
                        prepare.assert_not_called()
                        self.assertIsNone(registry._entry(ticket).provider_container)
                        boundary.assert_not_called()
                    else:
                        result = None
                        try:
                            result = adapter.prepare_container_bridge(ticket, original_request['bridge_argv'],
                                original_request['bridge_stdin'], self.workspace)
                        except child_launch.CodexPersonalInstructionsRefused as error:
                            result = error
                        self.assertIs(result, True)
                        prepare.assert_called_once_with(ticket, adapter, original_request, self.workspace)
                    check.assert_called_once_with({'CODEX_HOME': str(selected.path)})
                    if not unsafe_child:
                        request = registry._entry(ticket).provider_container[1]
                        self.assertNotIn('_codex_home', request)
                        self.assertEqual({'bridge_argv', 'bridge_stdin', 'workspace'}, set(request))
                        self.assertNotIn('prompt', request)
                        self.assertEqual(original_request, request)
                        self.assertIs(type(request['bridge_stdin']), bytes)
                        with mock.patch.object(adapter, 'container_command', wraps=adapter.container_command) as command:
                            lease = store.start(adapter, selected.name, request=request, run=boundary,
                                                reserved=selected if reserved else None)
                            try:
                                command.assert_called_once_with(request, container_home=selected.path)
                                boundary.assert_called_once()
                                plan = boundary.call_args.args[0]
                                self.assertEqual(identity, (plan.login.provider, plan.login.name, plan.login.path))
                                self.assertIsNone(plan.mount)
                                self.assertIn(SETTING, plan.command)
                                self.assertEqual(original_request['bridge_stdin'], plan.stdin_data)
                                self.assertEqual(original_request, request)
                            finally:
                                lease.finish(gone=True)
                            self.assertFalse(lease.active)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('S47E-D1', why_not_scenario=WHY)
    def test_reserved_container_preparation_checks_the_mounted_home(self):
        self._selected_container_home(True)

    @requirements('S47E-D1', why_not_scenario=WHY)
    def test_configured_container_preparation_checks_the_mounted_home(self):
        self._selected_container_home(False)

    @requirements('S47E-D2', why_not_scenario=WHY)
    def test_container_command_refuses_non_dict_plainly(self):
        for request in (None, [], 'task', 7):
            with self.subTest(request=request):
                error = None
                try:
                    CodexAdapter().container_command(request)
                except Exception as caught:
                    error = caught
                self.assertIsInstance(error, ValueError)
                self.assertEqual('a nonempty contained prompt is required', str(error))

    @requirements('S47E-D3', why_not_scenario=WHY)
    def test_live_probes_require_explicit_sign_in_location(self):
        root = support.ORCHESTRATION_ROOT.parents[4] / 'docs/requirements/s47e'
        for script, mode, variable in (('live_checks', 'live', 'S47E_LIVE_CODEX_HOME'),
                                       ('live_checks', 'live-user', 'S47E_LIVE_CODEX_HOME'),
                                       ('gate_checks', 'a', 'S47E_LIVE_HOMES')):
            with self.subTest(script=script, mode=mode):
                spec = importlib.util.spec_from_file_location(script, root / (script + '.py'))
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                with mock.patch.dict(os.environ, {}, clear=True), \
                        mock.patch.object(sys, 'argv', [script, '0.174.0', mode, '/unused.json']), \
                        mock.patch.object(module.importlib.util, 'spec_from_file_location', side_effect=BoundaryReached):
                    error = None
                    try:
                        module.main()
                    except BaseException as caught:
                        error = caught
                self.assertIsInstance(error, SystemExit)
                self.assertEqual('refused: set ' + variable + ' to the disposable sign-in location', str(error))

    @requirements('S47E-D3', why_not_scenario=WHY)
    def test_probe_locations_come_from_the_explicit_environment(self):
        from tests.test_s47e_user_instructions import probe_module
        probe = probe_module()
        location = self.root / 'disposable-sign-in'
        with mock.patch.dict(os.environ, {'S47E_LIVE_CODEX_HOME': str(location)}), \
                mock.patch.object(sys, 'argv', ['probe', '0.174.0', 'live', '/unused.json']), \
                mock.patch.object(probe, '_s47c', side_effect=BoundaryReached):
            with self.assertRaises(BoundaryReached):
                probe.main()
        path = support.ORCHESTRATION_ROOT.parents[4] / 'docs/requirements/s47e/gate_checks.py'
        spec = importlib.util.spec_from_file_location('gate_checks', path)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        inherited = SimpleNamespace(main=mock.Mock())
        with mock.patch.dict(os.environ, {'S47E_LIVE_HOMES': str(location)}), \
                mock.patch.object(sys, 'argv', ['probe', '0.174.0', 'a', '/unused.json']), \
                mock.patch.object(gate.importlib.util, 'spec_from_file_location') as loader, \
                mock.patch.object(gate.importlib.util, 'module_from_spec', return_value=inherited):
            gate.main()
            loader.return_value.loader.exec_module.assert_called_once_with(inherited)
            inherited.main.assert_called_once_with()
            self.assertEqual(location, inherited.LIVE)

    @requirements('S47E-D4', why_not_scenario=WHY)
    def test_billing_inventory_and_observation_evidence_are_honest(self):
        from tests.test_s47e_codex_instructions import codex_model_launches
        paths = {path for path, _ in codex_model_launches()}
        self.assertIn('billing-profile-on-runner-argv', paths)
        root = support.ORCHESTRATION_ROOT.parents[4] / 'docs/requirements/s47e'
        self.assertIn('Billing inventory uses runner argv', (root / 'EVIDENCE.md').read_text())
        self.assertIn('observation allowlist rejects first', (root / 'assertions.md').read_text())

    @requirements('S47E-C3', 'S47E-C4', why_not_scenario=WHY)
    def test_container_login_mount_wins_over_process_home(self):
        from codex_agents.adapters import codex
        from codex_agents.login_store import LoginStore
        store = LoginStore(self.root / 'state', owner_home=self.root / 'owner')
        selected = store.login('codex', 'fixture')
        identity = ('codex', 'fixture', store.root / 'logins/codex/fixture')
        self.assertEqual(identity, (selected.provider, selected.name, selected.path))
        adapter = CodexAdapter()
        for unsafe_child in (True, False):
            file = selected.path / 'AGENTS.md'
            file.write_text('private' if unsafe_child else '')
            parent = self.clean if unsafe_child else self.unsafe
            boundary = mock.Mock(return_value='inert-handle')
            request = {'prompt': 'task'}
            original_request = deepcopy(request)
            with self.subTest(unsafe_child=unsafe_child), mock.patch.dict(os.environ, self.env(parent)), \
                    mock.patch.object(adapter, 'container_command', wraps=adapter.container_command) as command, \
                    mock.patch.object(codex, 'check_codex_personal_instructions',
                                      wraps=child_launch.check_codex_personal_instructions) as check:
                if unsafe_child:
                    with self.assertRaises(child_launch.CodexPersonalInstructionsRefused) as caught:
                        store.start(adapter, 'fixture', request=request, run=boundary)
                    self.assertIn(str(file), caught.exception.message)
                    boundary.assert_not_called()
                else:
                    lease = store.start(adapter, 'fixture', request=request, run=boundary)
                    try:
                        boundary.assert_called_once()
                        plan = boundary.call_args.args[0]
                        self.assertEqual(identity, (plan.login.provider, plan.login.name, plan.login.path))
                        self.assertIsNone(plan.mount)
                        self.assertIn(SETTING, plan.command)
                        self.assertEqual(bridge.prompt_stdin(original_request['prompt']), plan.stdin_data)
                    finally:
                        lease.finish(gone=True)
                    self.assertFalse(lease.active)
                command.assert_called_once_with(request, container_home=selected.path)
                check.assert_called_once_with({'CODEX_HOME': str(selected.path)})
                self.assertNotIn('_codex_home', request)
                self.assertEqual({'prompt'}, set(request))
                self.assertEqual(original_request, request)

    @requirements('S47E-C2', why_not_scenario=WHY)
    def test_runner_clean_transport_ignores_unsafe_process_home(self):
        from tests.test_s32_runner import RunnerTests
        RunnerTests.setUp(self)
        runner = RunnerTests.runner(self)
        with mock.patch.dict(os.environ, self.env(self.unsafe)), \
                mock.patch.object(CodexTransport, 'env', return_value=self.env(self.clean)), \
                mock.patch.object(runner, 'codex_unavailable_reason', return_value='boundary') as diagnostic:
            self.assertFalse(runner.begin_session('codex', 'gpt-6.1-sol', 'high', 'task'))
            diagnostic.assert_called_once_with()
            self.assertIsNone(runner._stop)


@requirements('S47E-1', 'S47E-2', 'S47E-3', why_not_scenario=WHY)
class GateHarnessWatchdogTests(unittest.TestCase):
    """The live gate probes run the production bridge with an armed watchdog from a verified protected copy."""

    def gate(self):
        path = support.ORCHESTRATION_ROOT.parents[4] / 'docs/requirements/s47e/gate_checks.py'
        spec = importlib.util.spec_from_file_location('gate_checks', path)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        return gate

    def test_gate_probe_reaches_client_launch_with_protected_watchdog(self):
        from codex_agents import installed_helpers
        gate = self.gate()
        source = support.ORCHESTRATION_ROOT.resolve()
        seen = {}

        def probe_main():
            # What the probe's bridge run does first: arm the watchdog, then launch the client.
            with mock.patch.object(bridge.subprocess, 'Popen', side_effect=BoundaryReached) as spawn:
                try:
                    bridge._WatchdogOwner().start(123, 'birth', 1.0)
                except bridge._Abort as refused:
                    seen['outcome'] = str(refused)
                except BoundaryReached:
                    seen['outcome'] = 'client_launch_reached'
                seen['argv'] = spawn.call_args.args[0] if spawn.call_args else None
            seen['runtime'] = installed_helpers.RUNTIME_ROOT

        inherited = SimpleNamespace(main=probe_main)
        with tempfile.TemporaryDirectory() as location, \
                mock.patch.dict(os.environ, {'S47E_LIVE_HOMES': location}), \
                mock.patch.object(sys, 'argv', ['probe', '0.177.3', 'a', '/unused.json']), \
                mock.patch.object(gate.importlib.util, 'spec_from_file_location'), \
                mock.patch.object(gate.importlib.util, 'module_from_spec', return_value=inherited):
            gate.main()
        self.assertEqual('client_launch_reached', seen['outcome'])
        helper = Path(next(a for a in seen['argv'] if a.endswith('process_tree.py'))).resolve()
        self.assertFalse(helper.is_relative_to(source), 'watchdog helper came from the source tree')
        self.assertTrue(helper.is_relative_to(Path(seen['runtime']).resolve()))
        self.assertEqual(source, Path(installed_helpers.RUNTIME_ROOT).resolve(), 'fixture selection not restored after the run')
