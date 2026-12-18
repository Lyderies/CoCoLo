"""BLK-15: fake-engine output through the fixed contained Claude command and host reader."""
import json
import os
import time
import threading
from types import SimpleNamespace
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import bridge
from codex_agents.adapters.claude import ClaudeAdapter
from tests.test_bridge import init_frame as bridge_init_frame
from tests.test_golive_results import ContainedResultsFixture

INIT_STOP_CODES = {
    'init_memory_present', 'init_permission_mode_mismatch', 'init_plugin_not_allowed',
    'init_plugin_not_disabled', 'init_tool_not_allowed', 'init_mcp_server_loaded',
    'init_api_key_source', 'init_model_mismatch', 'init_additional_directories_present',
    'init_client_unsupported', 'missing_init_frame', 'unparseable_stream',
}

MODEL = 'claude-opus-5-5'
WHY = ('Real adapter command, owned execution, fake engine, stream parser and container stop journal; '
       'consumer effects are disposable files and an in-memory fake ledger, with no service or provider.')


def init_frame(**changes):
    return bridge_init_frame(**{'tools': ['Read', 'Glob', 'Grep'], **changes})


def bad_frames():
    return {
        'init_memory_present': init_frame(memory_paths={'auto': '/fake/memory'}),
        'init_permission_mode_mismatch': init_frame(permissionMode='auto'),
        'init_plugin_not_allowed': init_frame(plugins=[{'name': 'unknown', 'path': 'builtin',
                                                       'source': 'unknown@builtin'}]),
        'init_tool_not_allowed': init_frame(tools=['Write']),
        'init_mcp_server_loaded': init_frame(mcp_servers=[{'name': 'fake-server'}]),
    }


@requirements('G4F5-1', why_not_scenario=WHY)
class ContainedInitTests(ContainedResultsFixture):
    def stream(self, first, *, empty=False):
        # Each stream owns a distinct admitted container and ticket, including parity/control runs.
        self.admit()
        entry = self.journal.container_entry(self.bridge_id)
        self.launcher.admit_dispatch(entry['run_handle'], 'claude')
        registry, ticket = self.ticket()
        request = {'prompt': 'fake contained task', 'sandbox_mode': 'read-only'}
        adapter = ClaudeAdapter()
        ticket.prepare_container(adapter, request, self.root)
        terminal = {'type': 'result', 'subtype': 'success', 'result': 'untrusted-child-result'}
        payload = b'' if empty else first + b'\n' + json.dumps(terminal).encode() + b'\n'
        accepted, ledger = [], []
        self.frames_seen = []
        target = self.root / 'export' / 'accepted-change'
        if target.exists():
            target.unlink()
        def consume(frame):
            self.frames_seen.append(frame)
            if frame.get('type') == 'result':
                accepted.append(frame['result'])
                target.write_text(frame['result'])
                ledger.append({'child_result': frame['result']})
        def create(entry, argv, options):
            self.assertEqual(['fake-engine-attach'], argv)
            # The real launcher constructed the adapter's fixed command, not a bridge-argv plan.
            self.assertTrue(self.podman.commands('create'))
            read, write = os.pipe()
            os.write(write, payload)
            os.close(write)
            return SimpleNamespace(pid=99999999, stdout=os.fdopen(read, 'rb'), stdin=None, returncode=0)
        tree = mock.Mock(identified=True, root_birth=1)
        tree.identify.return_value = True
        tree.root_exited.return_value = True
        def get_tree(_ticket, process):
            tree.run_tag = registry._entry(ticket).tree.run_tag
            return tree
        with mock.patch.object(registry, '_create', side_effect=create), \
                mock.patch.object(registry, 'tree', side_effect=get_tree), \
                mock.patch.object(registry, 'watchdog_container', return_value=None), \
                mock.patch.object(registry, 'watchdog_marker', return_value=None), \
                mock.patch.object(registry, 'bind'), mock.patch.object(registry, 'watched'), \
                mock.patch.object(registry, 'finish'), \
                mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(bridge, 'process_table', return_value={}), \
                mock.patch.object(bridge, '_stop_child'), \
                mock.patch.object(bridge, '_WatchdogOwner') as watchdog, \
                mock.patch.object(self.launcher, 'stop', wraps=self.launcher.stop) as stop:
            watchdog.return_value.reap.return_value = True
            outcome = bridge.run_child(['host-client-must-never-run'], environment={}, cwd=self.root,
                deadline_seconds=5, on_frame=consume, _execution=ticket)
        self.assertTrue(stop.called, 'owned container was not stopped')
        reason = stop.call_args.args[1]
        self.assertEqual(reason, self.journal.container_entry(self.bridge_id)['stop_reason'])
        self.assertEqual('gone', self.journal.container_entry(self.bridge_id)['state'])
        return outcome, reason, accepted, target.exists(), ledger

    def refused(self, reason, frame=None, *, raw=None, empty=False):
        raw = json.dumps(frame).encode() if raw is None else raw
        outcome, stopped, accepted, written, ledger = self.stream(raw, empty=empty)
        self.assertEqual(reason, outcome['abort'])
        self.assertEqual([], self.frames_seen, 'no child frame may reach the consumer before admission')
        self.assertEqual([], accepted)
        self.assertFalse(written)
        self.assertEqual([], ledger)
        self.assertEqual(reason, stopped, 'container stop must retain the init refusal code')

    def test_memory_stops_before_acceptance(self):
        self.refused('init_memory_present', bad_frames()['init_memory_present'])

    def test_permission_stops_before_acceptance(self):
        self.refused('init_permission_mode_mismatch', bad_frames()['init_permission_mode_mismatch'])

    def test_plugin_stops_before_acceptance(self):
        self.refused('init_plugin_not_allowed', bad_frames()['init_plugin_not_allowed'])

    def test_tools_stop_before_acceptance(self):
        self.refused('init_tool_not_allowed', bad_frames()['init_tool_not_allowed'])

    def test_mcp_stops_before_acceptance(self):
        self.refused('init_mcp_server_loaded', bad_frames()['init_mcp_server_loaded'])

    def test_missing_init_stops_before_acceptance(self):
        for empty in (False, True):
            with self.subTest(empty=empty):
                self.refused('missing_init_frame', {'type': 'result', 'result': 'early'}, empty=empty)

    def test_malformed_init_stops_before_acceptance(self):
        for raw in (b'{invalid-json', b'null', b'[]'):
            with self.subTest(raw=raw):
                self.refused('unparseable_stream', raw=raw)

    def test_valid_init_proceeds(self):
        outcome, reason, accepted, written, ledger = self.stream(json.dumps(init_frame()).encode())
        self.assertIsNone(outcome['abort'])
        self.assertEqual(['system', 'result'], [frame['type'] for frame in self.frames_seen])
        self.assertEqual('run_ended', reason)
        self.assertEqual(['untrusted-child-result'], accepted)
        self.assertTrue(written)
        self.assertEqual([{'child_result': 'untrusted-child-result'}], ledger)

    def test_same_verdict_as_bridge_for_each_init_frame(self):
        frames = [init_frame(), *bad_frames().values(), init_frame(apiKeySource='env'),
                  init_frame(model='other-model'), init_frame(plugins=None),
                  init_frame(additional_directories=['/fake/extra']),
                  init_frame(plugins=[{'name': 'cc-plugin-verbs', 'path': 'builtin',
                                       'source': 'cc-plugin-verbs@builtin'}]),
                  {'type': 'system', 'subtype': 'init'}]
        for frame in frames:
            with self.subTest(frame=frame):
                violation = bridge._check_claude_init(frame, MODEL, bridge.CLAUDE_TOOLS)
                expected = None if violation is None else 'init_' + violation
                outcome, stopped, accepted, written, ledger = self.stream(json.dumps(frame).encode())
                self.assertEqual(expected, outcome['abort'])
                self.assertEqual(expected or 'run_ended', stopped)
                self.assertEqual(expected is None, bool(accepted))
                self.assertEqual(expected is None, written)
                self.assertEqual(expected is None, bool(ledger))

    def test_pre_init_ui_limit_and_fresh_valid_stream(self):
        ui = {'type': 'system', 'subtype': 'ui_invalidate', 'event': 'ui.render'}
        line = json.dumps(ui).encode() + b'\n'
        self.refused('missing_init_frame', raw=line * 5 + json.dumps(init_frame()).encode())
        outcome, _, accepted, _, _ = self.stream(line * 4 + json.dumps(init_frame()).encode())
        self.assertIsNone(outcome['abort'])
        self.assertEqual(['untrusted-child-result'], accepted)
        self.refused('missing_init_frame', raw=json.dumps({**ui, 'memory_paths': '/fake/memory'}).encode() + b'\n' + json.dumps(init_frame()).encode())


@requirements('G4F5-1', why_not_scenario=WHY)
class PromptDispatchInitTests(ContainedResultsFixture):
    def dispatch(self, payload, *, keep_open=False, reap=True, seconds=5, cancel=False, fault=False, late_cancel=False, gate_close=None, close_without_poll=False):
        from codex_agents.runner import Runner
        from codex_agents import container_launch
        row = {'kind': 'dispatch', 'payload': {'text': 'fake task', 'sandbox': 'read-only'}}
        runner = object.__new__(Runner)
        if gate_close:
            from tests.test_s32_runner import RunnerTests
            from codex_agents.adapters.contained_transport import ContainedTransport
            fixture = RunnerTests()
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            runner = fixture.runner()
            runner.session.adapter = mock.Mock(spec=ContainedTransport, blocked=None)
            self.addCleanup(setattr, runner.session, 'adapter', None)
        else:
            runner.dispatch_block = lambda: None
        self.runner = runner
        runner.display = mock.Mock()
        runner._child_exchange = mock.Mock()
        runner._child_exchange.peek.return_value = row
        runner._child_exchange.take.return_value = row
        self.accepted, self.ledger = [], []
        target = self.root / 'export' / 'accepted-direct-change'
        original = bridge.run_child
        original_stop = self.launcher.stop
        entered, release, stopped_event = threading.Event(), threading.Event(), threading.Event()
        silent = keep_open and not payload
        self.addCleanup(release.set)
        deadline_probe = silent and not (cancel or gate_close)
        fake_now = [1000.0]
        selector_type = bridge.selectors.DefaultSelector
        class SilentSelector(selector_type):
            def select(self, timeout=None):
                # The real reader has registered its silent open pipe. Hold it
                # here until the control thread has returned and handled gates.
                entered.set()
                if not release.wait(5):
                    raise AssertionError('runner did not release the silent pipe reader')
                if deadline_probe:
                    fake_now[0] += seconds + 1
                    return []
                return super().select(timeout)
        def stop(*args, **kwargs):
            self.assertFalse(self.journal._gate._is_owned(), 'monitor must stop outside the journal gate')
            self.assertFalse(container_launch.NETWORK_LOCK._is_owned(), 'monitor must stop outside policy')
            try:
                return original_stop(*args, **kwargs)
            finally:
                stopped_event.set()
        def create(argv, **options):
            self.assertEqual(['fake-engine-attach'], argv)
            self.assertTrue(self.podman.commands('create'))
            self.assertFalse(self.journal._gate._is_owned())
            # Fresh OS flock: nesting the policy lock would fail immediately.
            with container_launch.network_policy(self.networks, wait=0):
                pass
            read, write = os.pipe()
            os.write(write, payload)
            if keep_open:
                self.addCleanup(os.close, write)
            else:
                os.close(write)
            return SimpleNamespace(pid=99999999, stdout=os.fdopen(read, 'rb'), stdin=None, returncode=0)
        tree = mock.Mock(identified=True, root_birth=1)
        tree.identify.return_value = tree.root_exited.return_value = True
        def child(*args, **kwargs):
            # Only the local attach-process factory is fake. No prepared ticket,
            # fake init verdict, fake monitor or replacement production launcher.
            self.assertNotIn('_execution', kwargs)
            if fault:
                raise RuntimeError('fake-private-exception-material')
            return original(*args, **kwargs, popen=create)
        with mock.patch.object(bridge, 'run_child', side_effect=child), \
                mock.patch.object(self.launcher, 'stop', side_effect=stop), \
                mock.patch.object(bridge, 'ProcessTree', return_value=tree), \
                mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(bridge, 'process_table', return_value={}), \
                mock.patch.object(bridge, '_stop_child'), \
                mock.patch.object(bridge, '_WatchdogOwner') as watchdog:
            watchdog.return_value.reap.return_value = reap
            if deadline_probe:
                self.enterContext(mock.patch.object(bridge, 'time',
                    SimpleNamespace(monotonic=lambda: fake_now[0], sleep=lambda _: None)))
            if silent:
                self.enterContext(mock.patch.object(bridge, 'selectors', SimpleNamespace(
                    DefaultSelector=SilentSelector, EVENT_READ=bridge.selectors.EVENT_READ,
                    EVENT_WRITE=bridge.selectors.EVENT_WRITE)))
            try:
                args = dict(launcher=self.launcher, bridge_run_id=self.bridge_id,
                    adapter=ClaudeAdapter(), request_factory=lambda text, sandbox: {'prompt': text, 'sandbox_mode': sandbox},
                    workspace=self.workspace, run_tag='a' * 32, deadline_ns=time.monotonic_ns() + int(seconds * 1e9))
                if gate_close:
                    runner.session.adapter.child_dispatch = args
                    runner.drain_inbox()
                    result = None
                else:
                    result = runner.dispatch_child_exchange(**args)
                pending = runner._dispatch_monitor
                if silent:
                    # The reader cannot finish until the control thread releases it.
                    # Returning pending proves responsiveness without a speed threshold.
                    self.assertTrue(entered.wait(5))
                    self.assertFalse(pending['done'].is_set())
                    self.assertIsNone(result, 'pending init must not return a trusted handle')
                if gate_close or close_without_poll:
                    try:
                        if close_without_poll:
                            self.assertTrue(pending['done'].wait(5))
                            runner.close_child_exchange()
                        else:
                            if gate_close == 'pause':
                                self.assertEqual('done', runner._perform({'action': 'pause'})[0])
                            elif gate_close == 'STOP':
                                runner._marker('STOP')
                            elif gate_close == 'blocked':
                                runner.session.adapter.blocked = {'reason': 'fake_budget_block'}
                            else:
                                runner.request_stop('fake-owner-stop')
                            runner.drain_inbox()
                        self.assertTrue(pending['cancel'].is_set(), 'production gate/close must cancel init')
                        # No dispatch poll follows this close/gate. The stop component
                        # must act even while a silent reader is still held at the barrier.
                        self.assertTrue(stopped_event.wait(5), 'stop must run without another dispatch poll')
                        self.assertEqual(('gone', 'cancel_requested'), self.entry_state())
                        self.assertTrue(pending['stop_future'].result(timeout=5))
                    finally:
                        release.set()
                        self.assertTrue(pending['done'].wait(5))
                    return 'cancel_requested', target.exists()
                release.set()
                if cancel or late_cancel:
                    if late_cancel:
                        self.assertTrue(runner._dispatch_monitor['done'].wait(2))
                        self.enterContext(mock.patch.object(self.launcher, 'request_stop',
                            side_effect=RuntimeError('fake-private-cleanup-material')))
                    runner.close_child_exchange()
                self.assertTrue(pending['done'].wait(5), 'monitor did not complete')
                result = runner.dispatch_child_exchange(**args)
                self.assertIsNotNone(result, 'monitor did not complete within its deadline')
            except container_launch.ContainerLaunchRefused as error:
                runner._refuse_child_exchange(error)
                return error.reason, target.exists()
        self.accepted.append(result)
        self.ledger.append({'accepted': True})
        target.write_text('accepted valid direct dispatch')
        return None, target.exists()

    def test_failed_watchdog_reap_refuses_valid_init(self):
        stopped, written = self.dispatch(json.dumps(init_frame()).encode() + b'\n', reap=False)
        self.assertEqual('monitor_unavailable', stopped)
        self.assertFalse(written)
        self.assertEqual(('gone', 'monitor_unavailable'), self.entry_state())

    def entry_state(self):
        entry = self.journal.container_entry(self.bridge_id)
        return entry['state'], entry['stop_reason']

    def test_silent_open_pipe_deadline_keeps_controls_responsive(self):
        stopped, written = self.dispatch(b'', keep_open=True, seconds=3)
        self.assertEqual('absolute_deadline', stopped)
        self.assertFalse(written)
        self.assertEqual(('gone', 'absolute_deadline'), self.entry_state())

    def test_silent_open_pipe_exchange_close_cancels(self):
        stopped, written = self.dispatch(b'', keep_open=True, cancel=True, seconds=5)
        self.assertEqual('cancel_requested', stopped)
        self.assertFalse(written)

    def test_production_pause_cancels_pending_monitor_without_poll(self):
        self.assertEqual(('cancel_requested', False), self.dispatch(b'', keep_open=True, gate_close='pause'))

    def test_production_stop_marker_cancels_pending_monitor_without_poll(self):
        self.assertEqual(('cancel_requested', False), self.dispatch(b'', keep_open=True, gate_close='STOP'))

    def test_production_budget_gate_cancels_pending_monitor_without_poll(self):
        self.assertEqual(('cancel_requested', False), self.dispatch(b'', keep_open=True, gate_close='blocked'))

    def test_production_stop_request_cancels_pending_monitor_without_poll(self):
        self.assertEqual(('cancel_requested', False), self.dispatch(b'', keep_open=True, gate_close='request_stop'))

    def test_completed_monitor_close_stops_without_poll(self):
        self.assertEqual(('cancel_requested', False), self.dispatch(
            json.dumps(init_frame()).encode() + b'\n', close_without_poll=True))

    def test_unexpected_monitor_exception_is_fixed_refusal(self):
        stopped, written = self.dispatch(b'', fault=True)
        self.assertEqual('monitor_unavailable', stopped)
        self.assertFalse(written)
        self.assertEqual('Child exchange refused: The contained Claude output was refused; the container is stopped.',
            self.runner.display.on_alert.call_args.args[0])

    def test_late_cancel_cleanup_exception_cannot_escape_to_alerts(self):
        stopped, written = self.dispatch(json.dumps(init_frame()).encode() + b'\n', late_cancel=True)
        self.assertEqual('cancel_requested', stopped)
        self.assertFalse(written)
        self.assertEqual('Child exchange refused: The contained dispatch was cancelled.',
            self.runner.display.on_alert.call_args.args[0])

    def test_direct_route_ui_cap_and_malformed_ui_before_valid_init(self):
        ui = {'type': 'system', 'subtype': 'ui_invalidate', 'event': 'ui.render'}
        for prelude in ([ui] * 5, [{**ui, 'memory_paths': '/fake/memory'}]):
            with self.subTest(prelude=prelude):
                case = PromptDispatchInitTests()
                try:
                    case.setUp()
                    payload = b''.join(json.dumps(frame).encode() + b'\n' for frame in
                        [*prelude, init_frame(), {'type': 'result', 'result': 'untrusted'}])
                    stopped, written = case.dispatch(payload)
                    self.assertEqual('missing_init_frame', stopped)
                    self.assertFalse(written)
                finally:
                    case.doCleanups()

    def test_prompt_command_matches_bridge_policy(self):
        from tests.learning_support import assignment
        adapter = ClaudeAdapter()
        prompt = adapter.container_command({'prompt': 'fake task', 'sandbox_mode': 'read-only'})
        argv, stdin, *_ = adapter.bridge_launch(bridge, route={'model': MODEL, 'effort': 'medium'},
            assignment=assignment(), role_prompt='fake role', export=self.root / 'export',
            control=self.root / 'control', schema=b'{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"],"additionalProperties":false}',
            executable='/host/unused', max_turns=1)
        command = adapter.container_command({'bridge_argv': argv, 'bridge_stdin': stdin,
            'workspace': str(self.root)})
        for option in ('--verbose', '--permission-mode'):
            self.assertIn(option, command)
            self.assertIn(option, prompt)
        self.assertEqual(command[command.index('--permission-mode') + 1],
                         prompt[prompt.index('--permission-mode') + 1])

    def test_production_prompt_route_refuses_each_reason_before_returning_trust(self):
        frames = {**bad_frames(),
            'init_api_key_source': init_frame(apiKeySource='env'),
            'init_model_mismatch': init_frame(model='other-model'),
            'init_additional_directories_present': init_frame(additional_directories=['/fake/extra']),
            'init_plugin_not_disabled': init_frame(plugins=[{'name': 'cc-plugin-verbs', 'path': 'builtin',
                                                             'source': 'cc-plugin-verbs@builtin'}]),
            'missing_init_frame': {'type': 'result', 'result': 'early'}}
        payloads = [(reason, json.dumps(frame).encode() + b'\n') for reason, frame in frames.items()]
        payloads += [('missing_init_frame', b''), ('unparseable_stream', b'{bad\n'),
                     ('unparseable_stream', b'null\n'), ('unparseable_stream', b'[]\n')]
        for reason, payload in payloads:
            with self.subTest(reason=reason, payload=payload):
                case = PromptDispatchInitTests()
                try:
                    case.setUp()
                    stopped, written = case.dispatch(payload + (b'{"type":"result","result":"untrusted"}\n' if payload else b''))
                    self.assertEqual(reason, stopped)
                    self.assertFalse(written)
                    self.assertEqual([], case.accepted)
                    self.assertEqual([], case.ledger)
                    entry = case.journal.container_entry(case.bridge_id)
                    self.assertEqual(('gone', reason), (entry['state'], entry['stop_reason']))
                finally:
                    case.doCleanups()

    def test_production_prompt_route_valid_control(self):
        stopped, written = self.dispatch(json.dumps(init_frame()).encode() + b'\n', keep_open=True)
        self.assertIsNone(stopped)
        self.assertTrue(written)
        self.assertEqual(1, len(self.accepted))
        self.assertEqual([{'accepted': True}], self.ledger)
        entry = self.journal.container_entry(self.bridge_id)
        self.assertEqual(('started', None), (entry['state'], entry['stop_reason']))
        self.assertTrue(self.launcher.stop(self.accepted[0]['started'], 'run_ended'))


@requirements('G4F5-1', why_not_scenario=WHY)
class InitStopRecoveryTests(ContainedResultsFixture):
    def test_all_exact_codes_survive_stop_status_restart_and_recovery(self):
        from codex_agents import launch_journal
        from tests.test_container_recovery import RecoveryCase
        self.assertTrue(INIT_STOP_CODES <= launch_journal.CONTAINER_STOP_REASONS)
        self.assertTrue(INIT_STOP_CODES <= launch_journal.STOP_REASON_WORDS.keys())
        case = RecoveryCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        tokens = {}
        for index, reason in enumerate(sorted(INIT_STOP_CODES)):
            token = case.started('brg_' + format(index + 1, '032x'))
            tokens[reason] = token
            case.podman.stop_does_nothing = case.podman.rm_fails = True
            self.assertFalse(case.earlier.stop(case.started_container(token), reason))
            self.assertEqual(reason, case.entry(token)['stop_reason'])
            status = case.holds()
            self.assertIn(reason, [item['reason'] for item in status['stop_failed']])
            self.assertTrue(any(launch_journal.STOP_REASON_WORDS[reason] in line for line in status['attention']))
        case.crash_earlier()
        case.podman.stop_does_nothing = case.podman.rm_fails = False
        case.later()
        case.sweep()
        for reason, token in tokens.items():
            self.assertEqual(('settled', reason), (case.entry(token)['state'], case.entry(token)['stop_reason']))
        self.assertEqual(set(tokens.values()), set(case.settled_tokens()))


@requirements('G4F5-1', why_not_scenario=WHY)
class FirstStopReasonTests(ContainedResultsFixture):
    def test_cleanup_race_preserves_first_recorded_reason(self):
        self.admit()
        entry = self.journal.container_entry(self.bridge_id)
        from codex_agents.container_launch import StartedContainer
        started = StartedContainer(entry['token'], entry['container_name'], '', '')
        self.launcher._generations[started.token] = started
        self.launcher._stop_record(started, 'cancel_requested', None)
        done = threading.Thread(target=lambda: self.launcher._record_stop(
            started.token, 'monitor_unavailable', True, None))
        done.start()
        done.join(2)
        self.assertFalse(done.is_alive())
        self.assertEqual('cancel_requested', self.journal.container_entry(self.bridge_id)['stop_reason'])
