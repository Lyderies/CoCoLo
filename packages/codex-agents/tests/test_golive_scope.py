"""S26 go-live U9 (GL-SCOPE-1, unit part): while any runner session exists, every model child path is either contained
or refused with a plain reason; no path silently falls back to a provider process on this computer.

The live half (`probe: no-native-model-process-during-runner-session`) is U19/U21's. Here each host sink runs its real
function with every process factory replaced by a sentinel; the contained route runs the real launcher over the fake
podman. Runner-session records live in a private temporary folder, never in the owner's state. Nothing is switched on.
"""
import contextlib
import io
import json
import os
import sys
from types import SimpleNamespace
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import golive_native_paths as paths
from tests.test_container_launch_journal import BRIDGE, deadline_ms, fake_launcher, write_intent
from codex_agents import bridge, child_launch, client_runtime, container_launch, providers

SESSION = 'sess-u9-scope'
PROJECT = 'prj_' + 'a' * 32
SCOPE_PATHS = {'runner', 'restricted', 'bridge', 'gate', 'observation', 'billing'}
# All thirteen reviewed host sinks must retain native compatibility without a session.
REACHABLE_WITHOUT_SESSION = tuple(paths.SINK_PATHS)


def bridge_dispatch(ledger, root, provider='codex'):
    return bridge.dispatch(
        ledger, PROJECT, project_root=root, bundle_root=root, task={}, parent_grant={}, run_handle='hrn_fixture',
        route={'dispatch': 'bridge', 'provider': provider, 'sandbox_mode': 'read-only'},
        assignment={'permissions': {'network': False, 'filesystem': ['marker.txt:read']}}, result_schema=b'{}',
        environ={})


class ScopeTests(unittest.TestCase):
    __why_not_scenario__ = 'Host sinks run with sentinel process factories; the contained route uses a fake podman.'

    def setUp(self):
        paths.sessions_root(self)

    @requirements('GL-SCOPE-1', 'GL-LAUNCH-2')
    def test_installed_provider_names_keep_native_dispatch_without_a_runner_session(self):
        # The installed adapter registry admits providers beyond the two bundled clients.
        # The session gate must not replace that registry with its own builtin-only allowlist.
        ledger, root = mock.Mock(), paths.private_folder(self)
        reached = RuntimeError('existing assignment validation reached')
        with mock.patch.object(bridge, 'provider_adapter', return_value=mock.Mock()), \
                mock.patch.object(bridge, 'validate_assignment', side_effect=reached) as validate:
            try:
                with self.assertRaises(RuntimeError) as raised:
                    bridge_dispatch(ledger, root, provider='installed-provider')
            except ValueError as error:
                self.fail(f'no-session dispatch was newly refused: {error}')
            self.assertIs(reached, raised.exception)
            self.assertEqual(1, validate.call_count)
            validate.reset_mock()
            child_launch.register_runner_session(SESSION, PROJECT)
            with self.assertRaises(bridge.BridgeRefused) as refused:
                bridge_dispatch(ledger, root, provider='installed-provider')
            self.assertIn('installed-provider', str(refused.exception))
            self.assertIn('runner session', str(refused.exception))
            validate.assert_not_called()
        self.assertEqual([], ledger.mock_calls)

    @requirements('GL-SCOPE-1')
    def test_every_model_child_path_is_contained_or_refused_while_a_runner_session_exists(self):
        self.assertEqual(SCOPE_PATHS, set(child_launch.MODEL_CHILD_PATHS))
        self.assertEqual(SCOPE_PATHS, {path for path, _ in paths.SINK_PATHS.values()})
        child_launch.register_runner_session(SESSION, PROJECT)
        outcome = {path: set() for path in SCOPE_PATHS}
        # Every host sink of every path refuses plainly and starts nothing.
        for sink, (path, provider) in sorted(paths.SINK_PATHS.items()):
            with self.subTest(sink=sink), contextlib.ExitStack() as stack:
                sentinels = paths.process_sentinels(stack)
                popen = paths.Sentinel('popen argument')
                refusal = paths.refusal_of(sink, paths.drivers(self, popen)[sink])
                started = [name for name, sentinel in sentinels.items() if sentinel.calls] + (
                    ['popen argument'] if popen.calls else [])
                self.assertEqual([], started)
                self.assertIn('runner session', str(refusal))
                self.assertIn(provider, str(refusal))
                outcome[path].add('refused')
        # The bridge refuses the whole dispatch before its intent, admission or any provider reading is recorded.
        ledger = mock.Mock()
        with contextlib.ExitStack() as stack:
            sentinels = paths.process_sentinels(stack)
            with self.assertRaises(bridge.BridgeRefused) as refused:
                bridge_dispatch(ledger, paths.private_folder(self))
            self.assertEqual([], [name for name, sentinel in sentinels.items() if sentinel.calls])
        self.assertEqual([], ledger.mock_calls)
        self.assertIn('runner session', str(refused.exception))
        self.assertIn('not a failed start', str(refused.exception))
        # The runner path's model child is contained: the orchestrator starts only in its container, during the
        # session, through the sealed runner-write route (never a host provider process).
        launcher = fake_launcher(self)
        self.addCleanup(launcher.close)
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        token = write_intent(launcher)
        self.journal.admitted(token, BRIDGE, deadline_ms())
        with contextlib.ExitStack() as stack:
            sentinels = paths.process_sentinels(stack)
            started = launcher.start_runner(BRIDGE, SESSION + '-contained', provider='codex', command=('/usr/local/bin/codex', '-'),
                                            workspace=self.workspace, run_tag='0' * 32,
                                            deadline_ns=time.monotonic_ns() + 60_000_000_000, networked=False)
            self.assertEqual([], [name for name, sentinel in sentinels.items() if sentinel.calls])
        self.assertEqual(token, started.token)
        [create] = self.podman.commands('create')
        self.assertIn('/usr/local/bin/codex', create)
        outcome['runner'].add('contained')
        self.assertEqual({path: True for path in SCOPE_PATHS},
                         {path: bool(kinds) and kinds <= {'refused', 'contained'} for path, kinds in outcome.items()})

    @requirements('GL-SCOPE-1')
    def test_without_a_runner_session_every_native_path_works_as_today(self):
        self.assertIsNone(child_launch.runner_session_active())
        for path in sorted(SCOPE_PATHS):
            for provider in ('codex', 'claude'):
                self.assertIsNone(child_launch.native_refusal(provider, path))
        self.enterContext(mock.patch.object(providers, 'resolve_client', return_value=('/fixture/bin/codex', 'f' * 64)))
        self.assertEqual(set(paths.SINK_PATHS), set(REACHABLE_WITHOUT_SESSION))
        for sink in REACHABLE_WITHOUT_SESSION:
            with self.subTest(sink=sink), contextlib.ExitStack() as stack:
                sentinels = paths.process_sentinels(stack)
                popen = paths.Sentinel('popen argument')
                try:
                    paths.drivers(self, popen)[sink]()
                except (AssertionError, providers.NativeLaunchRefused):
                    pass  # a sentinel was asked to start the provider: the native path reached its spawn
                started = [name for name, sentinel in sentinels.items() if sentinel.calls] + (
                    ['popen argument'] if popen.calls else [])
                self.assertTrue(started, f'{sink} no longer reaches its native spawn without a runner session')
        # A session that has ended leaves nothing behind.
        child_launch.register_runner_session(SESSION, PROJECT)
        self.assertIsNotNone(child_launch.native_refusal('codex', 'bridge'))
        child_launch.end_runner_session(SESSION)
        self.assertIsNone(child_launch.native_refusal('codex', 'bridge'))


class BillingScopeTests(unittest.TestCase):
    __why_not_scenario__ = 'Real scope entry points with process and setup sentinels; private session records only.'

    def setUp(self):
        self.sessions = paths.sessions_root(self)
        self.folder = paths.private_folder(self)
        from codex_agents.learning_store import LearningLedger, LearningState
        ledger = LearningLedger(LearningState(self.sessions.parent))
        ledger.register_project(self.folder, now_ms=1)
        ledger.close()
        self.enterContext(mock.patch.dict(os.environ, {}, clear=True))
        self.enterContext(mock.patch.object(os, 'uname', return_value=SimpleNamespace(sysname=os.uname().sysname, nodename='fixture-host')))
        original_exists = os.path.exists
        self.enterContext(mock.patch.object(os.path, 'exists', side_effect=lambda path:
            False if path in ('/run/.containerenv', '/.cocolo-contained') else original_exists(path)))

    def calls(self):
        return {
            'execution': lambda: bridge._run_claude_billing_probe(
                ['/fixture/claude', '-p'], environment={}, cwd=self.folder, deadline_seconds=1),
            'public': lambda: bridge.claude_billing_probe({}, project_root=self.folder),
            'account-client': lambda: client_runtime.billing_probe_client(self.folder, self.folder),
        }

    def assert_blocked(self):
        for name, call in self.calls().items():
            with self.subTest(entry=name), contextlib.ExitStack() as stack:
                sentinels = paths.process_sentinels(stack)
                setup = stack.enter_context(mock.patch.object(bridge, 'private_workspace'))
                collector = stack.enter_context(mock.patch.object(client_runtime, 'CollectorPaths'))
                # An unsafe implementation must fail an assertion without performing setup or a live call.
                setup.side_effect = AssertionError('billing setup reached during a runner session')
                collector.side_effect = AssertionError('account access reached during a runner session')
                with self.assertRaises((providers.NativeLaunchRefused, bridge.BridgeRefused)) as raised:
                    call()
                message = str(raised.exception)
                self.assertIn('Billing checks are unavailable', message)
                self.assertIn('runner session', message)
                self.assertIn('host or container', message)
                self.assertIn('once no runner session remains', message)
                self.assertEqual([], [key for key, sentinel in sentinels.items() if sentinel.calls])
                setup.assert_not_called()
                collector.assert_not_called()

    @requirements('GL-SCOPE-2')
    def test_billing_probe_follows_od4_while_a_runner_session_exists(self):
        child_launch.register_runner_session(SESSION, PROJECT)
        self.assert_blocked()

    @requirements('GL-SCOPE-2')
    def test_stale_or_unreadable_session_records_keep_billing_unavailable(self):
        self.sessions.mkdir(mode=0o700)
        record = self.sessions / 'stale.json'
        for content in ('{"pid": 999999999, "ended": true}', 'unreadable JSON'):
            with self.subTest(record=content):
                record.write_text(content)
                self.assert_blocked()
        self.release_record(record)
        with mock.patch.object(child_launch.os, 'scandir', side_effect=PermissionError('unreadable')):
            self.assert_blocked()

    @requirements('GL-SCOPE-2')
    def test_container_cannot_bypass_billing_scope_without_host_records(self):
        self.assertIsNone(child_launch.runner_session_active())
        # An environment marker is sufficient; G1 also covers immutable and ambiguous containment evidence.
        with mock.patch.dict(os.environ, {child_launch.CHILD_SESSION_MARKER: '1'}):
            self.assert_blocked()

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F1')
    def test_f1_hostname_collision_consults_inventory(self):
        with mock.patch.object(os, 'uname', return_value=SimpleNamespace(sysname=os.uname().sysname, nodename='cocolo-contained')), \
                mock.patch.object(child_launch, 'runner_session_active', wraps=child_launch.runner_session_active) as inventory:
            self.assertIsNone(child_launch.billing_refusal())
            inventory.assert_called_once()
            child_launch.register_runner_session(SESSION, PROJECT)
            self.assert_blocked()

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F1', 'GL-SCOPE-2-F2')
    def test_f1_f2_unrelated_engine_marker_consults_inventory(self):
        original = os.path.exists
        with mock.patch.object(os.path, 'exists', side_effect=lambda path: path == '/run/.containerenv' or original(path)), \
                mock.patch.object(child_launch, 'runner_session_active', wraps=child_launch.runner_session_active) as inventory:
            self.assertTrue(os.path.exists('/run/.containerenv'))
            self.assertIsNone(child_launch.billing_refusal())
            inventory.assert_called_once()
            child_launch.register_runner_session(SESSION, PROJECT)
            self.assert_blocked()

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F2')
    def test_f2_fixture_isolates_engine_marker_on_podman_hosts(self):
        original = os.path.exists
        with mock.patch.object(os.path, 'exists', side_effect=lambda path: path == '/run/.containerenv' or original(path)):
            fixture = BillingScopeTests()
            try:
                fixture.setUp()
                self.assertFalse(os.path.exists('/run/.containerenv'))
            finally:
                fixture.doCleanups()

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F1')
    def test_f1_ambiguous_child_marker_names_supported_way_out(self):
        for value in ('', '0', 'unknown'):
            with self.subTest(value=value), mock.patch.dict(os.environ, {child_launch.CHILD_SESSION_MARKER: value}):
                message = child_launch.billing_refusal()
                self.assertIsNotNone(message)
                self.assertIn('ambiguous COCOLO_CHILD_SESSION', message)
                self.assertIn('host shell', message)
                self.assertIn('once no runner session remains', message)

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F3')
    def test_f3_refusal_names_session_or_record_and_release_path(self):
        child_launch.register_runner_session(SESSION, PROJECT)
        message = child_launch.billing_refusal()
        self.assertIn(SESSION, message)
        self.assertIn('End the session', message)
        self.assertIn('release-custody', message)
        child_launch.end_runner_session(SESSION)
        record = self.sessions / 'not a session.json'
        record.write_text('unreadable JSON')
        message = child_launch.billing_refusal()
        self.assertIn('an unrecognised/unreadable record', message)
        self.assertIn(str(record), message)
        self.assertIn('release-custody', message)
        self.release_record(record)
        with mock.patch.object(child_launch.os, 'scandir', side_effect=PermissionError('unreadable')):
            message = child_launch.billing_refusal()
        self.assertIn(str(self.sessions), message)
        self.assertIn('could not be read', message)

    @requirements('GL-SCOPE-2-G1')
    def test_g1_identity_rows_and_removed_environment_marker(self):
        marker_path = '/.cocolo-contained'
        for hostname, engine, planted, marker, blocked in (
                ('host', False, False, None, False),
                ('cocolo-contained', False, False, None, False),
                ('toolbox', True, False, None, False),
                ('cocolo-contained', True, False, None, True),
                ('host', False, True, None, True),
                ('host', False, False, '1', True),
                ('host', False, False, '', True)):
            with self.subTest(row=(hostname, engine, planted, marker)):
                env = {} if marker is None else {child_launch.CHILD_SESSION_MARKER: marker}
                with mock.patch.dict(os.environ, env, clear=True), \
                        mock.patch.object(os, 'uname', return_value=SimpleNamespace(sysname=os.uname().sysname, nodename=hostname)), \
                        mock.patch.object(os.path, 'exists', side_effect=lambda p:
                            planted if p == marker_path else engine if p == '/run/.containerenv' else False):
                    message = child_launch.billing_refusal()
                    self.assertEqual(blocked, message is not None)
                    if blocked:
                        self.assert_blocked()
                        self.assertNotIn('without an inherited', message)
                        self.assertNotIn('remove', message.lower())
                        self.assertNotIn('unset', message.lower())

    @requirements('GL-SCOPE-2-G2')
    def test_g2_all_blockers_project_and_bounded_printable_diagnosis(self):
        for index in range(12):
            child_launch.register_runner_session(f'sess-{index:02}', f'project-{index:02}')
        message = child_launch.billing_refusal()
        for index in range(10):
            self.assertIn(f'sess-{index:02}', message)
            self.assertIn(f'project-{index:02}', message)
        self.assertIn('2 more', message)
        self.assertNotIn('sess-10', message)
        self.assertNotIn('identity is ambiguous', message)
        for index in range(12):
            child_launch.end_runner_session(f'sess-{index:02}')
        (self.sessions / ('bad\n\x1b' + 'x' * 180)).write_text('broken')
        message = child_launch.billing_refusal()
        self.assertTrue(message.isprintable())
        self.assertNotIn('x' * 121, message)
        self.assertIn('project unknown', message)
        oversized = self.sessions / 'oversized.json'
        oversized.write_text(json.dumps({'session': 'oversized', 'project': 'over-limit-project',
                                         'padding': 'x' * 4097}))
        message = child_launch.billing_refusal()
        self.assertIn('unrecognised/unreadable record: ' + str(oversized), message)
        self.assertNotIn('over-limit-project', message)
        self.assert_blocked()

    @requirements('GL-SCOPE-2-G2')
    def test_g2_private_folder_refusal_supported_repair_then_success(self):
        self.sessions.mkdir(mode=0o755)
        self.sessions.chmod(0o755)
        message = child_launch.billing_refusal()
        self.assertIn(str(self.sessions), message)
        self.assertIn('0700', message)
        self.assertIn(str(os.geteuid()), message)
        self.sessions.chmod(0o700)
        self.assertIsNone(child_launch.billing_refusal())

    @requirements('GL-SCOPE-2-G1')
    def test_g1_marker_lookup_error_refuses_without_inventory(self):
        # U17g acceptance (D1234): a lookup error on the launcher marker is not absence.
        original = os.lstat

        def denied(path, *args, **kwargs):
            if str(path) == child_launch.CHILD_CONTAINMENT_FILE:
                raise PermissionError('denied')
            return original(path, *args, **kwargs)
        with mock.patch.object(child_launch.os, 'lstat', side_effect=denied), \
                mock.patch.object(child_launch, 'runner_session_active', return_value=None) as inventory:
            message = child_launch.billing_refusal()
        self.assertIsNotNone(message)
        self.assertIn('absence cannot be confirmed', message)
        inventory.assert_not_called()

    def release_fixture(self):
        from codex_agents import runner_store
        from codex_agents.learning_store import LearningLedger, LearningState
        state = self.sessions.parent
        ledger = LearningLedger(LearningState(state))
        ledger.register_project(self.folder, now_ms=1)
        ledger.close()
        store = runner_store.open_store(self.folder, state)
        self.sessions.mkdir(mode=0o700, exist_ok=True)
        record = self.sessions / 'stale.json'
        record.write_text('unreadable JSON')
        return state, store, record

    @requirements('GL-SCOPE-2-G2')
    def test_g2_release_refuses_when_project_custody_cannot_be_looked_up(self):
        # U17g acceptance (D1234): a project folder without search permission is unknown custody, never absence.
        from codex_agents import runner
        state, store, record = self.release_fixture()
        project = store.root.parent
        project.chmod(0o600)
        self.addCleanup(project.chmod, 0o700)
        with mock.patch('codex_agents.collector_paths.default_state_root', return_value=state):
            code, text = runner.release_billing_record(store, record.name)
        self.assertEqual(1, code)
        self.assertTrue(record.exists(), 'the billing record was released without custody proof')
        self.assertIn('Nothing was released: PermissionError', text)

    @requirements('GL-SCOPE-2-G2')
    def test_g2_release_never_reads_unknown_custody_as_absence(self):
        # U17g decision 2 (D1250): a null custody.json, or a legacy state.json that cannot be read or has the wrong shape
        # while no current custody supersedes it, is unknown custody: the release refuses and keeps the record.
        from codex_agents import runner, runner_store
        state, store, record = self.release_fixture()
        folder = store.root.parent / runner_store.STORE_FOLDER
        cases = {'null custody': ('custody.json', 'null', 0o600),
                 'corrupt legacy': ('state.json', '{not json', 0o600),
                 'legacy wrong shape': ('state.json', '{"unfinished_groups": "123"}', 0o600),
                 'legacy not an object': ('state.json', '[1, 2]', 0o600),
                 'legacy unreadable': ('state.json', '{"unfinished_groups": []}', 0o000),
                 # U17g decision 3 (D1252): a pid no runner could own, or a missing or null list, is unknown too.
                 'legacy pid 0': ('state.json', '{"unfinished_groups": [0]}', 0o600),
                 'legacy negative pid': ('state.json', '{"unfinished_groups": [-7]}', 0o600),
                 'legacy pid 1': ('state.json', '{"unfinished_groups": [1]}', 0o600),
                 'legacy list missing': ('state.json', '{}', 0o600),
                 'legacy list null': ('state.json', '{"unfinished_groups": null}', 0o600)}
        for label, (name, text, mode) in cases.items():
            with self.subTest(label):
                record.write_text('unreadable JSON')   # each case starts with the record present
                path = folder / name
                path.write_text(text)
                path.chmod(mode)
                try:
                    with mock.patch('codex_agents.collector_paths.default_state_root', return_value=state):
                        code, message = runner.release_billing_record(store, record.name)
                finally:
                    path.chmod(0o600)
                    path.unlink()
                self.assertEqual(1, code, message)
                self.assertTrue(record.exists(), 'released with unknown custody: ' + label)
        # Control: a readable legacy state with no unfinished groups is proven-empty custody and releases.
        record.write_text('unreadable JSON')
        (folder / 'state.json').write_text('{"unfinished_groups": []}')
        with mock.patch('codex_agents.collector_paths.default_state_root', return_value=state):
            code, message = runner.release_billing_record(store, record.name)
        self.assertEqual(0, code, message)
        self.assertFalse(record.exists())
        # Control (D1252): a runner-written list naming a real pid (a finished process, proven gone) still releases.
        import subprocess
        import sys
        ended = subprocess.Popen([sys.executable, '-c', 'pass'])
        ended.wait()
        record.write_text('unreadable JSON')
        (folder / 'state.json').write_text('{"unfinished_groups": [%d]}' % ended.pid)
        with mock.patch('codex_agents.collector_paths.default_state_root', return_value=state):
            code, message = runner.release_billing_record(store, record.name)
        self.assertEqual(0, code, message)
        self.assertFalse(record.exists())

    @requirements('GL-SCOPE-2-G2')
    def test_g2_release_with_unresolved_state_is_a_plain_refusal(self):
        from codex_agents import runner
        state, store, record = self.release_fixture()
        with mock.patch.object(child_launch, 'runner_sessions_root', return_value=None):
            code, text = runner.release_billing_record(store, record.name)
        self.assertEqual(1, code)
        self.assertIn('unresolved', text)   # already refused by the session lock; the release guard backs it up
        self.assertTrue(record.exists())
        with mock.patch.object(child_launch, 'runner_session_lock', side_effect=RuntimeError('bad\x1b[2Jname' + 'x' * 400)):
            code, text = runner.release_billing_record(store, record.name)
        self.assertEqual(1, code)
        self.assertNotIn('\x1b', text)
        self.assertLess(len(text), 320)
        with mock.patch.object(child_launch, 'runner_session_lock', side_effect=BlockingIOError()):
            code, text = runner.release_billing_record(store, record.name)
        self.assertEqual(1, code)
        self.assertIn('still holds its lock', text)   # D1244: a busy runner is named plainly
        self.assertTrue(record.exists())

    def recheck_propagates(self, boundary):
        message = 'Billing checks are unavailable: fixture late refusal'
        sequence = [None, None, message] if boundary == 'health' else [None, None, None, message]
        with mock.patch.object(child_launch, 'billing_refusal', side_effect=sequence), \
                mock.patch.object(client_runtime, 'CollectorPaths'), \
                mock.patch.object(client_runtime, 'CollectorClient') as collector, \
                mock.patch.object(client_runtime, '_account_target', return_value=(PROJECT, 'fixture')) as target, \
                mock.patch.object(client_runtime, 'enroll_clients'), \
                mock.patch.object(client_runtime, 'AccountClient') as account:
            collector.return_value.health.return_value = {}
            try:
                client_runtime.billing_probe_client(self.folder, self.folder, request_id='late-refusal')
            except Exception as error:
                self.assertIs(type(error), bridge.BridgeRefused)
                self.assertEqual(message, str(error))
            else:
                self.fail('late refusal did not reach the caller')
            account.assert_not_called()
            if boundary == 'health':
                target.assert_not_called()

    @requirements('GL-SCOPE-2-G3')
    def test_g3_health_recheck_reaches_caller_as_bridge_refused(self):
        self.recheck_propagates('health')

    @requirements('GL-SCOPE-2-G3')
    def test_g3_enrollment_recheck_reaches_caller_as_bridge_refused(self):
        self.recheck_propagates('enrollment')

    def release_record(self, record):
        from codex_agents import runner, runner_store
        from codex_agents.learning_store import LearningLedger, LearningState
        state = self.sessions.parent
        ledger = LearningLedger(LearningState(state))
        ledger.register_project(self.folder, now_ms=1)
        ledger.close()
        runner_store.open_store(self.folder, state)
        with mock.patch('codex_agents.collector_paths.default_state_root', return_value=state), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, runner.main(['release-custody', record.name, '--project', str(self.folder)]))
        self.assertFalse(record.exists())

    def cli_billing(self, identity=None, host='codex-host-v1'):
        import cli
        out, err = io.StringIO(), io.StringIO()
        argv = ['cli.py', 'provider-observe', '--host-client', host, '--provider', 'claude', '--billing-probe',
                '--state-root', str(self.folder), '--project-root', str(self.folder)]
        if identity is not None:
            argv += ['--request-id', identity]
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(cli, '_require_protected_runtime'), \
                mock.patch.object(cli, '_require_own_roots'), mock.patch.object(cli, '_start_collector_quietly'), \
                mock.patch.dict(os.environ, {'CODEX_THREAD_ID': 'fixture'} if host == 'codex-host-v1' else
                    {'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'fixture'}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main()
        self.assertEqual('', err.getvalue())
        self.assertNotIn('Traceback', out.getvalue())
        return code, json.loads(out.getvalue())

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F4')
    def test_f4_cli_billing_refusal_is_plain_for_both_hosts(self):
        child_launch.register_runner_session(SESSION, PROJECT)
        with mock.patch.object(client_runtime, 'CollectorPaths', side_effect=AssertionError('account reached')) as access:
            for host in ('codex-host-v1', 'claude-host-v1'):
                for identity in (None, 'lost-reply'):
                    with self.subTest(host=host, identity=identity):
                        code, report = self.cli_billing(identity, host)
                        self.assertEqual(2, code)
                        self.assertFalse(report['ready'])
                        self.assertEqual('billing probe unavailable', report['error'])
                        self.assertIn('Billing checks are unavailable', report['reason'])
                        self.assertIn('once no runner session remains', report['reason'])
            access.assert_not_called()

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F4')
    def test_f4_lost_reply_recovery_waits_for_last_session(self):
        from codex_agents.client_runtime import AccountError
        result = {'probe': 'completed', 'reason_code': None, 'records': [], 'known': True}
        account = mock.Mock()
        account.billing_probe.side_effect = [AccountError('probe_unavailable'), result]
        with mock.patch.object(client_runtime, 'CollectorPaths'), \
                mock.patch.object(client_runtime, 'CollectorClient') as collector, \
                mock.patch.object(client_runtime, '_account_target', return_value=(PROJECT, 'fixture')), \
                mock.patch.object(client_runtime, 'enroll_clients'), \
                mock.patch.object(client_runtime, 'AccountClient', return_value=account):
            collector.return_value.health.return_value = {}
            code, failed = self.cli_billing()
            self.assertEqual(2, code)
            identity = failed['request_id']
            child_launch.register_runner_session(SESSION, PROJECT)
            child_launch.register_runner_session(SESSION + '-other', PROJECT)
            for session in (SESSION, SESSION + '-other'):
                code, refused = self.cli_billing(identity)
                self.assertEqual(2, code)
                self.assertEqual('billing probe unavailable', refused['error'])
                self.assertIn('once no runner session remains', refused['reason'])
                self.assertEqual(1, account.billing_probe.call_count)
                child_launch.end_runner_session(session)
            code, recovered = self.cli_billing(identity)
            self.assertEqual(0, code)
            self.assertTrue(recovered['known'])
            self.assertEqual(identity, recovered['request_id'])
            self.assertEqual([mock.call(request_id=identity)] * 2, account.billing_probe.call_args_list)

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F4')
    def test_f4_usage_recheck_keeps_snapshot_when_billing_is_refused(self):
        import cli
        from codex_agents.admission_metadata import ProviderStateSnapshot
        snapshot = ProviderStateSnapshot(PROJECT, 1000, {
            'codex': {'state': 'ample'},
            'claude': {'state': 'exhausted', 'recheck_due_at_ms': 999, 'account_fingerprint': 'a' * 64}})
        child_launch.register_runner_session(SESSION, PROJECT)
        with mock.patch.object(cli, '_reserve_usage_recheck', return_value=True), \
                mock.patch.object(cli, '_host_client', return_value='codex-host-v1'), \
                mock.patch.object(cli, 'provider_state_snapshot_client', return_value=snapshot), \
                mock.patch.object(client_runtime, 'CollectorPaths', side_effect=AssertionError('account reached')):
            try:
                actual = cli._usage_recheck(self.folder, self.folder, snapshot)
            except bridge.BridgeRefused as error:
                self.fail(f'automatic CLI usage recheck leaked billing refusal: {error}')
        self.assertEqual(snapshot.providers, actual.providers)
        self.assertEqual({'claude': {'outcome': 'failed:BridgeRefused', 'observed_at_ms': None}}, actual.recheck)

    @requirements('GL-SCOPE-2', 'GL-SCOPE-2-F5')
    def test_f5_session_starting_during_identity_or_account_setup_refuses(self):
        def begin(*args, **kwargs):
            child_launch.register_runner_session(SESSION, PROJECT)
            return 'a' * 32
        for boundary in ('identity', 'health', 'enrollment'):
            with self.subTest(boundary=boundary), contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(client_runtime.secrets, 'token_hex',
                    side_effect=begin if boundary == 'identity' else None, return_value='a' * 32))
                collector_paths = stack.enter_context(mock.patch.object(client_runtime, 'CollectorPaths'))
                collector = stack.enter_context(mock.patch.object(client_runtime, 'CollectorClient'))
                collector.return_value.health.side_effect = begin if boundary == 'health' else None
                collector.return_value.health.return_value = {}
                target = stack.enter_context(mock.patch.object(client_runtime, '_account_target', return_value=(PROJECT, 'fixture')))
                stack.enter_context(mock.patch.object(client_runtime, 'enroll_clients',
                    side_effect=begin if boundary == 'enrollment' else None))
                account = stack.enter_context(mock.patch.object(client_runtime, 'AccountClient',
                    side_effect=AssertionError('account probe reached after a new session')))
                try:
                    with self.assertRaises(bridge.BridgeRefused):
                        client_runtime.billing_probe_client(self.folder, self.folder)
                    account.assert_not_called()
                    if boundary == 'identity':
                        collector_paths.assert_not_called()
                    if boundary != 'enrollment':
                        target.assert_not_called()
                finally:
                    child_launch.end_runner_session(SESSION)

    @requirements('GL-SCOPE-2')
    def test_billing_returns_only_after_the_last_runner_session_ends(self):
        child_launch.register_runner_session(SESSION, PROJECT)
        child_launch.register_runner_session(SESSION + '-other', 'prj_' + 'b' * 32)
        child_launch.end_runner_session(SESSION)
        self.assert_blocked()
        child_launch.end_runner_session(SESSION + '-other')
        # The exact existing execution boundary becomes reachable; no provider is started.
        with mock.patch.object(bridge, 'run_child', return_value={'abort': 'fixture-reached'}) as run:
            self.assertEqual(([], 'fixture-reached'), self.calls()['execution']())
            run.assert_called_once()
        for name, owner, attribute in (('public', bridge, 'private_workspace'),
                                       ('account-client', client_runtime, 'CollectorPaths')):
            with self.subTest(entry=name), mock.patch.object(owner, attribute,
                    side_effect=RuntimeError('existing path reached')) as setup:
                with self.assertRaisesRegex(RuntimeError, 'existing path reached'):
                    self.calls()[name]()
                setup.assert_called_once()

    @requirements('GL-SCOPE-2')
    def test_prepared_billing_arguments_are_rechecked_at_execution(self):
        launch = child_launch.child_launch('claude', ['/fixture/claude', '-p'], {}, path='billing')
        child_launch.register_runner_session(SESSION, PROJECT)
        with mock.patch.object(bridge, 'run_child') as run:
            with self.assertRaises(providers.NativeLaunchRefused) as raised:
                bridge._run_claude_billing_probe(launch.argv, environment=launch.environment,
                                                cwd=self.folder, deadline_seconds=1)
            self.assertIn('Billing checks are unavailable', str(raised.exception))
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
