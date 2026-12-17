"""U10: real sealed launcher and runtime with a synthetic bidirectional attachment."""
from contextlib import contextmanager
import importlib.util
import json
import os
import queue
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock
from tests.helper_pins import pin_engine

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import container_launch, container_runtime as cr, runner_proc
from tests.golive_native_paths import sessions_root
from tests.test_container_launch_journal import BRIDGE, deadline_ms, fake_launcher, write_intent


REAL_PROC_GROUP = runner_proc.ProcGroup


class Attachment:
    def __init__(self, *args, **kwargs):
        self.lines = queue.Queue()
        self.writes = []
        self.closed = threading.Event()
        self.gone = True
        self.stdout = self.output()

    def output(self):
        while not self.closed.is_set():
            try:
                yield self.lines.get(timeout=.01)
            except queue.Empty:
                pass

    def write(self, text, timeout=None, cancel=None):
        if cancel and cancel():
            raise OSError('cancelled')
        value = json.loads(text)
        self.writes.append(value)
        if value.get('method') == 'initialize':
            self.lines.put(json.dumps({'id': value['id'], 'result': {}}))
        elif value.get('method') == 'thread/start':
            self.lines.put(json.dumps({'id': value['id'], 'result': {'thread': {'id': 'thread-u10'}}}))
        elif value.get('method') == 'turn/start':
            self.lines.put(json.dumps({'id': value['id'], 'result': {'turn': {'id': 'turn-u10'}}}))
            self.lines.put(json.dumps({'method': 'turn/completed', 'params': {
                'threadId': 'thread-u10', 'turn': {'id': 'turn-u10', 'status': 'completed'}}}))
        elif value.get('type') == 'user':
            self.lines.put(json.dumps({'type': 'result', 'is_error': False,
                                       'session_id': value['session_id'], 'structured_output': {
                                           'cocolo_request_id': json.loads(value['message']['content'])['cocolo_request_id'],
                                           'answer': 'done'}}))

    def poll(self):
        return 0 if self.closed.is_set() else None

    def close_stdin(self):
        pass

    def end(self, steps):
        self.closed.set()
        return self.gone


@requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', why_not_scenario='Synthetic engine plus real sealed launcher; pipe tests never launch a provider or touch podman.')
class TransportTests(unittest.TestCase):
    def setUp(self):
        # Low-level transport fixture; the unmocked construction boundary is in test_g4f6_owner.
        self.enterContext(mock.patch('codex_agents.runner._require_contained_construction'))
        self.assertIsNotNone(importlib.util.find_spec('codex_agents.adapters.contained_transport'),
                             'U10 bounded container transport is missing')
        from codex_agents.adapters import contained_transport
        self.mod = contained_transport
        sessions_root(self)
        self.launcher = fake_launcher(self, attach=lambda started: ['fixture-attach', started.container_id])
        self.addCleanup(self.launcher.close)
        # A runner is not a dispatch admission. Use the real scrubber over this
        # fixture's protected login directories without taking a dispatch writer.
        from codex_agents.login_store import LoginStore
        from codex_agents.result_scrubbing import ResultScrubber
        store = LoginStore(self.launcher.runtime.state_root)
        self.enterContext(mock.patch.object(self.launcher, 'result_scrubber',
            side_effect=lambda provider, bridge, **kwargs: ResultScrubber([store.login(provider, 'reader').path])))
        self.token = write_intent(self.launcher)
        self.journal.admitted(self.token, BRIDGE, deadline_ms(2 * cr.MAX_TIMEOUT_SECONDS))
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        self.factory = self.enterContext(mock.patch.object(runner_proc, 'ProcGroup', side_effect=Attachment))
        self.adapter = None

    def start(self, provider='claude', *, seconds=600):
        from dataclasses import replace
        self.launcher.config = replace(self.launcher.config,
            login_names=(('codex', 'reader'), ('claude', 'reader')))
        self.adapter = self.mod.ContainedTransport({}, launcher=self.launcher, bridge_run_id=BRIDGE,
            session_id='u10-session', provider=provider, deadline_ns=time.monotonic_ns() + int(seconds * 1e9),
            networked=False)
        self.addCleanup(self.adapter.close)
        self.adapter.start('model', 'high', self.workspace)
        return self.adapter

    def result(self, adapter):
        end = time.monotonic() + 2
        while time.monotonic() < end:
            event = adapter.poll(.01)
            if event and event['type'] == 'result':
                adapter.consume_usage_result(event)  # no receipt for an idle host-error marker
                return event
        self.fail('no result through attachment')

    def test_multi_turn_delivery_through_the_container(self):
        a = self.start('codex')
        a.send('first')
        self.result(a)
        a.send('second')
        self.result(a)
        self.assertEqual(1, len(self.podman.commands('create')))
        create = self.podman.commands('create')[0]
        self.assertIn('--interactive', create)
        self.assertIn('--log-driver=none', create)
        self.assertTrue(any('CODEX_HOME=/var/cocolo-home/' in x for x in create))
        self.assertFalse(any(':/login' in x for x in create))
        turns = [v['params'] for v in a.proc.writes if v.get('method') == 'turn/start']
        self.assertEqual(['first', 'second'], [v['input'][0]['text'] for v in turns])
        self.assertEqual(['thread-u10'] * 2, [v['threadId'] for v in turns])
        self.assertEqual(1, self.factory.call_count)
        self.assertFalse(any('logs' in call for call in self.podman.calls))

    def test_queued_dispatch_after_stop_pause_or_budget_is_withheld(self):
        a = self.start()
        a.send('first')
        a.send('queued')
        self.result(a)
        for reason in ('stopping', 'paused', 'daily_cap'):
            a.gate = lambda: reason
            a.pump()
            self.assertEqual(1, len(a.proc.writes))
        a.gate = lambda: None
        a.pump()
        self.result(a)
        self.assertEqual('queued', json.loads(a.proc.writes[-1]['message']['content'])['prompt'])

    def test_blocked_stdin_is_cancelled(self):
        a = self.start()
        rfd, wfd = os.pipe()
        self.addCleanup(os.close, rfd)
        stream = os.fdopen(wfd, 'wb', buffering=0)
        self.addCleanup(stream.close)
        group = object.__new__(REAL_PROC_GROUP)
        group._p = SimpleNamespace(stdin=stream)
        group._wlock = threading.Lock()
        group._abandon = threading.Event()
        entered = threading.Event()
        def write(text, timeout, cancel):
            entered.set()
            return group.write('x' * (1 << 20), timeout, cancel)
        a.proc.write = write
        errors = []
        def send():
            try:
                a.send('blocked')
            except OSError as error:
                errors.append(error)
        worker = threading.Thread(target=send)
        worker.start()
        self.assertTrue(entered.wait(1))
        a.gate = lambda: 'stopping'
        worker.join(1)
        self.assertFalse(worker.is_alive(), 'STOP must cancel a blocked write')
        self.assertTrue(errors)
        self.assertEqual('transport_lost', a.end_reason)

    def test_queue_full_reader_is_cancelled_and_bytes_are_released(self):
        q = self.mod.EventBuffer()
        abandoned = threading.Event()
        raw = json.dumps({'type': 'note', 'text': 'x' * 60000})
        for _ in range(17):
            self.assertTrue(q.offer(raw, abandoned))
        worker = threading.Thread(target=lambda: q.offer(raw, abandoned))
        worker.start()
        time.sleep(.03)
        self.assertTrue(worker.is_alive())
        self.assertLessEqual(q.bytes_held, 1 << 20)
        abandoned.set()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertIsNotNone(q.get(.01))
        self.assertTrue(q.offer(raw, threading.Event()))
        self.assertLessEqual(q.bytes_held, 1 << 20)

    def test_event_count_and_line_and_pending_byte_bounds(self):
        q = self.mod.EventBuffer()
        with self.assertRaises(ValueError):
            q.offer('x' * (65536 + 1), threading.Event())
        for _ in range(4096):
            self.assertTrue(q.offer('{}', threading.Event()))
        cancel = threading.Event()
        offered = []
        worker = threading.Thread(target=lambda: offered.append(q.offer('{}', cancel)), daemon=True)
        worker.start()
        try:
            worker.join(.05)
            self.assertTrue(worker.is_alive(), 'uncancelled 4097th offer must block')
            self.assertEqual({}, q.get(.01))
            worker.join(1)
            self.assertEqual([True], offered)
        finally:
            cancel.set()
            worker.join(1)
        cancel.set()
        self.assertFalse(q.offer('{}', cancel))
        self.assertEqual({}, q.get(.01))
        self.assertTrue(q.offer('{}', threading.Event()))
        a = self.start()
        a.gate = lambda: 'paused'
        for _ in range(16):
            a.send('x' * 65536)
        with self.assertRaises(ValueError):
            a.send('past limit')
        self.assertEqual(16, len(a.unsent()))
        a.send('works after drain')

    def test_session_crossing_the_container_deadline_is_rotated_not_counted_as_a_crash(self):
        a = self.start(seconds=2 * cr.MAX_TIMEOUT_SECONDS)
        with self.at_threshold(a):
            a.pump()
        event = a.poll(0)
        self.assertEqual('container_rotation', event['reason'])
        self.assertFalse(event['crash'])
        self.assertFalse(a.is_alive())
        self.assertTrue(a.close())
        self.assertTrue(a.successor_allowed)
        self.assertEqual([], a.proc.writes)

    def test_successor_requires_both_custody_domains_closed(self):
        a = self.start()
        a.proc.gone = False
        self.assertFalse(a.close())
        self.assertFalse(a.successor_allowed)
        with self.assertRaises(OSError):
            a.start('model', 'high', self.workspace)
        a.proc.gone = True
        self.assertTrue(a.close())
        self.assertTrue(a.successor_allowed)

    def test_deadline_classification_uses_finish_time_and_stop_record_not_exit_code(self):
        classify = self.mod.classify_exit
        self.assertEqual('container_deadline', classify(1000, 1001, None, False))
        self.assertEqual('container_exit', classify(1000, 999, None, False))
        self.assertEqual('cancel_requested', classify(1000, 1001, 'cancel_requested', False))
        self.assertEqual('transport_lost', classify(1000, None, None, True))
        self.assertEqual('container_exit', classify(1000, None, None, False))

    def test_attach_arguments_are_bidirectional_and_bound_to_machine(self):
        engine = pin_engine(self)
        runtime = cr.ContainerRuntime('fixture', runner=cr.SubprocessPodman(engine))
        argv = runtime.interactive_attach_arguments('a' * 64)
        self.assertEqual([engine, 'attach', '--sig-proxy=false', 'a' * 64], argv)
        self.assertNotIn('logs', argv)

    def test_interactive_launch_refuses_login_and_file_fed_stdin(self):
        for kwargs in ({'login': object()}, {'stdin_data': b'prompt'}):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.launcher.start_runner(BRIDGE, 'unsafe', provider='codex',
                    command=('/usr/local/bin/codex', 'app-server'), workspace=self.workspace,
                    run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 600_000_000_000,
                    interactive=True, networked=False, **kwargs)
        self.assertEqual([], self.podman.commands('create'))

    def test_deadline_and_attach_loss_do_not_consume_runner_crash_or_failed_start_allowances(self):
        from codex_agents.runner import Runner
        for reason in ('container_rotation', 'container_deadline', 'transport_lost'):
            for responses in (0, 1):
                runner = object.__new__(Runner)
                runner.session = SimpleNamespace(adapter=SimpleNamespace(end_reason=reason), responses=responses)
                runner.crash_times = []
                runner.failed_starts = 0
                runner.log_event = mock.Mock()
                runner.display = mock.Mock()
                runner.end_session = mock.Mock()
                runner.stop_run = mock.Mock()
                runner._replacement_allowed = mock.Mock(return_value=False)
                runner.stopping = mock.Mock(return_value=False)
                runner.paused = mock.Mock(return_value=False)
                runner.session_died()
                self.assertEqual([], runner.crash_times)
                self.assertEqual(0, runner.failed_starts)
                runner.stop_run.assert_called_once()
                self.assertNotIn(mock.call('start_failed', error='process ended before any response'),
                                 runner.log_event.call_args_list)

    def test_stream_line_bound_discards_oversize_then_accepts_next_line(self):
        import tempfile
        with tempfile.TemporaryFile() as stream:
            stream.write(b'x' * 65537 + b'\n{}\n')
            stream.seek(0)
            group = SimpleNamespace(_p=SimpleNamespace(stdout=stream), _abandon=threading.Event(),
                                    exited=lambda: False)
            self.assertEqual(['{}\n'], list(runner_proc._Lines(group, 0, line_limit=65536)))

    def test_protocol_handshake_timeout_closes_custody(self):
        with mock.patch.object(Attachment, 'write', return_value=None), mock.patch.object(self.mod, 'WRITE_SECONDS', .03):
            with self.assertRaisesRegex(OSError, 'handshake'):
                self.start('codex')
        self.assertTrue(self.adapter.successor_allowed)

    def test_finished_at_deadline_is_classified_on_the_adapter(self):
        from datetime import datetime, timezone
        a = self.start()
        a.proc.closed.set()
        info = {'State': {'Status': 'exited', 'FinishedAt': datetime.fromtimestamp(
            (a._deadline_ms + 1) / 1000, timezone.utc).isoformat()}}
        with mock.patch.object(self.launcher.runtime, 'inspect_container', return_value=info), \
                mock.patch.object(a, '_remaining', return_value=-1):
            event = a.poll(0)
        self.assertEqual('container_deadline', event['reason'])
        self.assertFalse(event['crash'])

    def test_container_custody_holds_session_when_helper_is_gone(self):
        a = self.start()
        with mock.patch.object(self.launcher, 'stop', return_value=False):
            self.assertFalse(a.close())
        self.assertFalse(a.successor_allowed)
        from codex_agents.child_launch import runner_session_identity
        self.assertEqual(a._receipt, runner_session_identity(a.session_id))
        self.assertTrue(a.close())

    def test_attach_loss_is_reported_without_claiming_container_death(self):
        a = self.start()
        a.proc.closed.set()
        a.proc.gone = False
        event = a.poll(0)
        self.assertEqual('transport_lost', event['reason'])
        self.assertFalse(event['crash'])
        self.assertFalse(a.close())
        self.assertFalse(a.successor_allowed)
        a.proc.gone = True
        self.assertTrue(a.close())

    def runner_for(self, adapter):
        import io
        from codex_agents.runner import Runner, load_policy
        r = Runner(self.workspace, load_policy(), out=io.StringIO())
        self.addCleanup(r.shutdown)
        r._require_contained_owner = mock.Mock()  # rotation unit fixture; real run in test_golive_routing
        r.session.adapter = adapter
        r.session.provider, r.session.model, r.session.effort = 'claude', 'model', 'high'
        r.session.last_text = 'prior turn state'
        r.records.note_decision('retain prior decision')
        r.log_event = mock.Mock(wraps=r.log_event)
        r.records.snapshot_git = mock.Mock()  # Attachment replaces ProcGroup only for synthetic provider I/O
        return r

    def test_recorded_absolute_deadline_eof_reaches_runner_without_crash(self):
        a = self.start()
        self.journal.stopping(a._started.token, 'absolute_deadline')
        a._eof = True
        event = a.poll(0)
        self.assertEqual('container_deadline', event['reason'])
        self.assertFalse(event['crash'])
        r = self.runner_for(a)
        self.assertFalse(r.session_died())
        self.assertEqual([], r.crash_times)
        self.assertEqual(0, r.failed_starts)
        self.assertFalse(any(c.args[0] == 'start_failed' for c in r.log_event.call_args_list))

    def test_invalid_utf8_line_does_not_end_reader(self):
        a = self.start()
        a.proc.lines.put((b'\xff' * 30000).decode('utf-8', 'replace'))
        a.proc.lines.put('{"type":"result"}')
        self.assertEqual('result', self.result(a)['type'])
        self.assertEqual('transport_lost', a.end_reason)

    def test_codex_malformed_nested_event_is_controlled_loss(self):
        for params in (None, [], {'threadId': 'thread-u10', 'turn': None},
                       {'threadId': 'thread-u10', 'turn': []}):
            with self.subTest(params=params):
                a = self.start('codex') if self.adapter is None else self.adapter
                a.events.offer(json.dumps({'method': 'turn/completed', 'params': params}), a._abandon)
                try:
                    event = a.poll(0)
                except (AttributeError, TypeError) as error:
                    self.fail('nested event escaped poll: ' + str(error))
                self.assertEqual('transport_lost', event['reason'])
                # Each malformed shape exercises parsing independently; no further launch.
                a.end_reason = None
                a._eof_reported = False
                a._abandon.clear()

    def test_codex_unrelated_completion_does_not_release_prompt(self):
        a = self.start('codex')
        with mock.patch.object(a.proc, 'write'):
            a.send('first')
            a.send('queued')
        a.events.offer(json.dumps({'id': a._request, 'result': {'turn': {'id': 'active'}}}), a._abandon)
        a.poll(0)
        a.events.offer(json.dumps({'method': 'turn/completed', 'params': {
            'threadId': a.thread_id, 'turn': {'id': 'unrelated', 'status': 'completed'}}}), a._abandon)
        self.assertIsNone(a.poll(0), 'unrelated completion must not release active turn')
        a.pump()
        self.assertEqual(['queued'], list(a._queued))
        a.events.offer(json.dumps({'method': 'turn/completed', 'params': {
            'threadId': a.thread_id, 'turn': {'id': 'active', 'status': 'completed'}}}), a._abandon)
        self.assertEqual('result', a.poll(0)['type'])

    def test_close_stop_error_still_closes_helper_and_reader(self):
        a = self.start()
        error = OSError('stop failed')
        with mock.patch.object(self.launcher, 'stop', side_effect=error):
            with self.assertRaises(OSError) as caught:
                a.close()
        self.assertIs(error, caught.exception)
        self.assertTrue(a.proc.closed.is_set(), 'helper must close even when container stop raises')
        self.assertFalse(a._reader.is_alive())
        self.assertFalse(a.successor_allowed)

    def test_start_failure_and_request_stop_failure_preserve_original_and_cleanup(self):
        error = OSError('handshake original')
        with mock.patch.object(self.mod.ContainedTransport, '_rpc', side_effect=error), \
                mock.patch.object(self.launcher, 'request_stop', side_effect=OSError('stop secondary')):
            with self.assertRaises(OSError) as caught:
                self.start('codex')
        self.assertIs(error, caught.exception)
        self.assertTrue(self.adapter.proc.closed.is_set())
        self.assertTrue(self.adapter.successor_allowed)

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-7')
    def test_identity_failure_still_closes_container(self):
        with mock.patch.object(self.mod, 'runner_session_identity', side_effect=OSError('identity')):
            with self.assertRaisesRegex(OSError, 'identity'):
                self.start()
        self.assertFalse(self.adapter.successor_allowed, 'missing registration receipt must retain custody')
        self.assertFalse(self.adapter.close())
        from codex_agents.child_launch import runner_session_identity
        self.assertIsNotNone(runner_session_identity(self.adapter.session_id))
        self.assertEqual('gone', self.journal.entry(self.adapter._started.token)['state'])

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-1')
    def test_rotation_runner_closes_then_starts_one_sealed_successor(self):
        self.rotate_successfully()

    def rotate_successfully(self, saturated=False):
        a = self.start(seconds=2 * cr.MAX_TIMEOUT_SECONDS)
        r = self.runner_for(a)
        if saturated:
            r.handoff_times = [r.clock()] * r.policy['max_handoffs_per_day']
            r.handoff_count = r.policy['max_handoffs_per_day']
        previous_handoffs = (list(r.handoff_times), r.handoff_count)
        # A distinct admitted intent is supplied by the provider's sealed route.
        successor_launcher = fake_launcher(self, attach=lambda started: ['fixture-attach', started.container_id])
        self.addCleanup(successor_launcher.close)
        token = write_intent(successor_launcher)
        successor_launcher.journal.admitted(token, BRIDGE, deadline_ms(2 * cr.MAX_TIMEOUT_SECONDS))
        successor_launcher.runtime.workspace_base = a.launcher.runtime.workspace_base
        from dataclasses import replace
        successor_launcher.config = replace(successor_launcher.config,
            login_names=(('claude', 'reader'),))
        from codex_agents.login_store import LoginStore
        from codex_agents.result_scrubbing import ResultScrubber
        store = LoginStore(successor_launcher.runtime.state_root)
        self.enterContext(mock.patch.object(successor_launcher, 'result_scrubber',
            side_effect=lambda provider, bridge, **kwargs: ResultScrubber([store.login(provider, 'reader').path])))
        successor = self.mod.ContainedTransport({}, launcher=successor_launcher, bridge_run_id=BRIDGE,
            session_id='u10-successor', provider='claude', deadline_ns=a.deadline_ns + 999_000_000_000,
            networked=False)
        self.addCleanup(successor.close)
        def open_session(policy):
            self.assertTrue(a.successor_allowed)
            self.assertFalse(a._reader.is_alive())
            return successor
        provider = SimpleNamespace(open_runner_session=mock.Mock(side_effect=open_session))
        with mock.patch.object(type(r.registry), 'resolve_provider', return_value=provider), \
                mock.patch.object(r, 'validate_selection'), self.at_threshold(a):
            self.assertEqual('container_rotation', a.poll(0)['reason'])
            self.assertTrue(r.session_died(), 'planned rotation must hand off the run: ' + repr(r.log_event.call_args_list))
            self.result(successor)
            successor.send('continued after rotation')
            self.result(successor)
        self.assertIs(successor, r.session.adapter)
        self.assertEqual(previous_handoffs, (r.handoff_times, r.handoff_count))
        self.assertEqual(1, getattr(r, 'container_rotation_count', 0))
        provider.open_runner_session.assert_called_once()
        self.assertLessEqual(successor.deadline_ns, a.deadline_ns)
        self.assertEqual(1, len(self.podman.commands('create')))
        self.assertIn('prior turn state', successor.proc.writes[0]['message']['content'])
        self.assertIn('retain prior decision', successor.proc.writes[0]['message']['content'])
        self.assertEqual([], r.crash_times)
        self.assertEqual(0, r.failed_starts)
        self.assertTrue(any(c.kwargs.get('reason') == 'rotated before the container deadline'
                            for c in r.log_event.call_args_list))

    def test_rotation_unproven_custody_never_opens_successor(self):
        a = self.start(seconds=2 * cr.MAX_TIMEOUT_SECONDS)
        r = self.runner_for(a)
        a.proc.gone = False
        with self.at_threshold(a):
            self.assertEqual('container_rotation', a.poll(0)['reason'])
        with mock.patch.object(type(r.registry), 'resolve_provider') as resolve:
            self.assertFalse(r.session_died())
            resolve.assert_not_called()
        self.assertIs(a, r._unretired)
        self.assertEqual('container_rotation_failed', r._stop)
        a.proc.gone = True

    def test_rotation_start_refusal_is_distinct_and_not_failed_start_accounting(self):
        a = self.start(seconds=2 * cr.MAX_TIMEOUT_SECONDS)
        r = self.runner_for(a)
        with self.at_threshold(a):
            self.assertEqual('container_rotation', a.poll(0)['reason'])
        with mock.patch.object(type(r.registry), 'resolve_provider', side_effect=OSError('unavailable')):
            self.assertFalse(r.session_died())
        self.assertEqual('container_rotation_failed', r._stop)
        self.assertEqual([], r.crash_times)
        self.assertEqual(0, r.failed_starts)
        self.assertFalse(any(c.args[0] == 'start_failed' for c in r.log_event.call_args_list))

    def assert_lifetime_registry_preserved(self, current):
        import hashlib
        prefix = current.split(b'  "adapters/contained_transport.py::offer"')[0]
        # The ONLY permitted pre-U10 deletion: U8 removed main() (fecd50b07);
        # fdd7dee00 removed its resurrected registry entry after integration.
        # Reinsert its exact historical bytes only for hash comparison, never
        # rewrite surviving entries or accept a changed entry that still exists.
        allowed_missing = {
            'runner.py::main': (
                b'  "runner.py::main": {\n   "checks": 1,\n   "kind": "validation",\n'
                b'   "ends": "CLI input size validation retains no lifetime count."\n  },\n',
                b'  "runner_archive.py::_files"'),
        }
        allowed_renames = {'egress_proxy.py::_append': 'egress_proxy.py::write'}
        sites = json.loads(current)['sites']
        for name, (historical, following) in allowed_missing.items():
            if name not in sites:
                self.assertEqual(1, prefix.count(following), 'historical insertion anchor missing')
                prefix = prefix.replace(following, historical + following, 1)
        for name, historical_name in allowed_renames.items():
            if name in sites:
                self.assertNotIn(historical_name, sites)
                key = f'  "{name}":'.encode('ascii')
                historical_key = f'  "{historical_name}":'.encode('ascii')
                self.assertEqual(1, prefix.count(key), 'renamed key missing or duplicated in historical prefix')
                # Restore only the key so the pinned hash still checks every body byte.
                prefix = prefix.replace(key, historical_key, 1)
        original = prefix[:-2] + b'\n }\n}\n'
        # Pinned to the registry U10 was merged onto (feat/s26-golive after U6b, U6c, U7, U9; merge D1204). Was the U9 merge's
        # registry (c214d431...) on the U10 branch. Surviving pre-U10 entries stay byte for byte; the hash is unchanged.
        self.assertEqual('0ea85c8f40d5a4f0cbf5c2f18e700087a6d2afd803cc141363ee77e10830e6d2', hashlib.sha256(original).hexdigest())

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U15-B2')
    def test_lifetime_registry_existing_entries_are_byte_preserved(self):
        from pathlib import Path
        self.assert_lifetime_registry_preserved((Path(__file__).parent / 'lifetime_caps.json').read_bytes())

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U15-B2')
    def test_lifetime_registry_rejects_changed_or_unexplained_missing_entry(self):
        from pathlib import Path
        current = (Path(__file__).parent / 'lifetime_caps.json').read_bytes()
        changed = current.replace(b'"adapters/codex_runner.py::_observe_item": {\n   "checks": 2',
                                  b'"adapters/codex_runner.py::_observe_item": {\n   "checks": 3', 1)
        start = current.index(b'  "core_api.py::_changes_view"')
        end = current.index(b'  "runner_core_records.py::_add"', start)
        deleted = current[:start] + current[end:]
        for mutation in (changed, deleted):
            with self.subTest(mutation='changed' if mutation is changed else 'deleted'):
                self.assertNotEqual(current, mutation)
                with self.assertRaises(AssertionError):
                    self.assert_lifetime_registry_preserved(mutation)

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U15-B2')
    def test_lifetime_registry_rejects_changed_body_under_renamed_key(self):
        from pathlib import Path
        current = (Path(__file__).parent / 'lifetime_caps.json').read_bytes()
        self.assert_lifetime_registry_preserved(current)
        entry_start = b'  "egress_proxy.py::_append": {\n   "checks": '
        changed = current.replace(entry_start + b'1', entry_start + b'2', 1)
        self.assertNotEqual(current, changed)
        with self.assertRaises(AssertionError):
            self.assert_lifetime_registry_preserved(changed)

    @contextmanager
    def at_threshold(self, adapter, offset=0):
        advance = adapter._monotonic_end - time.monotonic() - getattr(
            adapter, 'rotation_allowance', adapter.stop_allowance) + offset
        wall, mono, ns = time.time() + advance, time.monotonic() + advance, time.monotonic_ns() + int(advance * 1e9)
        with mock.patch.object(self.mod.time, 'time_ns', return_value=int(wall * 1e9)), \
                mock.patch.object(self.mod.time, 'time', return_value=wall), \
                mock.patch.object(self.mod.time, 'monotonic', return_value=mono), \
                mock.patch.object(self.mod.time, 'monotonic_ns', return_value=ns):
            yield

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-1')
    def test_admission_limited_threshold_is_plain_deadline_without_successor(self):
        a = self.start()
        r = self.runner_for(a)
        with self.at_threshold(a), mock.patch.object(type(r.registry), 'resolve_provider') as resolve:
            event = a.poll(0)
            self.assertEqual('container_deadline', event['reason'])
            self.assertFalse(event['crash'])
            self.assertFalse(r.session_died())
            self.assertEqual('container_deadline', r._stop)
            resolve.assert_not_called()
        self.assertEqual(1, len(self.podman.commands('create')))
        self.assertFalse(any(c.args[0] == 'container_rotation_failed' for c in r.log_event.call_args_list))

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-2')
    def test_malformed_event_stop_request_failure_is_controlled(self):
        a = self.start('codex')
        a.events.offer(json.dumps({'method': 'turn/completed', 'params': None}), a._abandon)
        self.assert_stop_request_failure(a)

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-2')
    def test_deadline_stop_request_failure_is_controlled(self):
        a = self.start()
        with self.at_threshold(a):
            self.assert_stop_request_failure(a)

    def assert_stop_request_failure(self, a):
        error = OSError('original stop request failure')
        with mock.patch.object(self.launcher, 'request_stop', side_effect=error):
            try:
                event = a.poll(0)
            except OSError as caught:
                self.fail('stop request escaped poll: ' + str(caught))
        self.assertEqual('transport_lost', event['reason'])
        self.assertFalse(event['crash'])
        self.assertIs(error, a.stop_error)
        self.assertFalse(a.successor_allowed)

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-3')
    def test_pause_at_rotation_ends_plainly_without_successor(self):
        self.assert_owner_control_at_rotation('PAUSE', 'paused')

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-3')
    def test_stop_at_rotation_preserves_owner_reason(self):
        self.assert_owner_control_at_rotation('STOP', 'stop_file')

    def assert_owner_control_at_rotation(self, marker, reason):
        a = self.start(seconds=2 * cr.MAX_TIMEOUT_SECONDS)
        r = self.runner_for(a)
        (r.state_dir / marker).touch()
        with self.at_threshold(a), mock.patch.object(type(r.registry), 'resolve_provider') as resolve:
            self.assertEqual('container_rotation', a.poll(0)['reason'])
            self.assertFalse(r.session_died())
            self.assertEqual(reason, r._stop)
            resolve.assert_not_called()
        self.assertEqual(1, len(self.podman.commands('create')))

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-4')
    def test_rotation_past_owner_handoff_limit_uses_separate_counter(self):
        self.rotate_successfully(saturated=True)

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-5')
    def test_completion_before_ack_is_held_and_matched(self):
        a = self.start('codex')
        with mock.patch.object(a.proc, 'write'):
            a.send('first')
            a.send('queued')
        completion = {'method': 'turn/completed', 'params': {
            'threadId': a.thread_id, 'turn': {'id': 'active', 'status': 'completed'}}}
        a.events.offer(json.dumps(completion), a._abandon)
        self.assertIsNone(a.poll(0))
        self.assertTrue(a._inflight)
        a.events.offer(json.dumps({'id': a._request, 'result': {'turn': {'id': 'active'}}}), a._abandon)
        event = a.poll(0)
        self.assertIsNotNone(event, 'early completion was dropped')
        self.assertEqual('result', event['type'])
        self.assertFalse(a._inflight)
        self.assertTrue(a.consume_usage_result(event))
        a.pump()
        self.result(a)
        self.assertTrue(a.is_idle())

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-5')
    def test_second_early_completion_is_controlled_loss(self):
        a = self.start('codex')
        with mock.patch.object(a.proc, 'write'):
            a.send('first')
        for identifier in ('one', 'two'):
            a.events.offer(json.dumps({'method': 'turn/completed', 'params': {
                'threadId': a.thread_id, 'turn': {'id': identifier, 'status': 'completed'}}}), a._abandon)
            event = a.poll(0)
        self.assertIsNotNone(event, 'more than one pending completion must end the attempt')
        self.assertEqual('transport_lost', event['reason'])

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-6')
    def test_decoding_expansion_ends_inflight_turn(self):
        a = self.start()
        with mock.patch.object(a.proc, 'write'):
            a.send('first')
        a.proc.lines.put((b'\xff' * 30000).decode('utf-8', 'replace'))
        a.proc.lines.put('{"type":"note","text":"reader passed oversized line"}')
        event = a.poll(.5)
        self.assertIsNotNone(event)
        self.assertEqual('result', event['type'])
        self.assertTrue(event['is_error'])
        self.assertEqual('event too large', event['error'])
        self.assertFalse(a._inflight)

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-R2-1')
    def test_late_container_rotation_without_useful_room_ends_at_deadline(self):
        a = self.start(seconds=2 * cr.MAX_TIMEOUT_SECONDS)
        r = self.runner_for(a)
        # Even a container-limited attempt must decline replacement after a late poll.
        advance = (a.deadline_ns - time.monotonic_ns()) / 1e9 - a.stop_allowance
        with self.at_threshold(a, offset=advance - (a._monotonic_end - time.monotonic()
                               - getattr(a, 'rotation_allowance', a.stop_allowance))), \
                mock.patch.object(type(r.registry), 'resolve_provider') as resolve:
            self.assertEqual('container_deadline', a.poll(0)['reason'])
            self.assertFalse(r.session_died())
            resolve.assert_not_called()

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-A1')
    def test_claude_oversized_line_blocks_queue_and_late_result(self):
        self.assert_oversized_line_blocks_queue_and_late_result('claude')

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-A1')
    def test_codex_oversized_line_blocks_queue_and_late_result(self):
        self.assert_oversized_line_blocks_queue_and_late_result('codex')

    def assert_oversized_line_blocks_queue_and_late_result(self, provider):
        a = self.start(provider)
        with mock.patch.object(a.proc, 'write', side_effect=lambda text, *args, **kw:
                               a.proc.writes.append(json.loads(text))) as write:
            a.send('turn A')
            a.send('turn B')
            a.proc.lines.put((b'\xff' * 30000).decode('utf-8', 'replace'))
            event = a.poll(.5)
            self.assertIsNotNone(event, 'oversized turn must not hang')
            a.pump()
            self.assertEqual(1, write.call_count, 'queued turn reached the busy provider')
            self.assertEqual('transport_lost', a.end_reason)
            late = ({'type': 'result', 'is_error': False} if provider == 'claude' else
                    {'method': 'turn/completed', 'params': {'threadId': a.thread_id,
                     'turn': {'id': 'turn-u10', 'status': 'completed'}}})
            # Already-buffered output must be ignored even if it predates cancellation.
            a.events.offer(json.dumps(late), threading.Event())
            eof = a.poll(0)
            self.assertEqual('transport_lost', eof['reason'])
            self.assertFalse(eof['crash'])
            self.assertIsNone(a.poll(0))
            a.pump()
            self.assertEqual(1, write.call_count)
            self.assertEqual(['turn B'], a.unsent())
        self.assertTrue(a.close())
        self.assertTrue(a.proc.closed.is_set())
        self.assertEqual('gone', self.journal.entry(a._started.token)['state'])

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-A2')
    def test_wall_rollback_keeps_monotonic_deadline_budget(self):
        self.assert_wall_rollback_budget(600, 'container_deadline')

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-A2')
    def test_wall_rollback_keeps_monotonic_rotation_budget(self):
        self.assert_wall_rollback_budget(2 * cr.MAX_TIMEOUT_SECONDS, 'container_rotation')

    def assert_wall_rollback_budget(self, seconds, reason):
        a = self.start(seconds=seconds)
        with mock.patch.object(a.proc, 'write'):
            a.send('active turn')
        wall, mono, ns = time.time(), time.monotonic(), time.monotonic_ns()
        threshold = a._monotonic_end - a.rotation_allowance
        with mock.patch.object(self.mod.time, 'time', return_value=wall - 3600), \
                mock.patch.object(self.mod.time, 'time_ns', return_value=int((wall - 3600) * 1e9)), \
                mock.patch.object(self.mod.time, 'monotonic') as clock, \
                mock.patch.object(self.mod.time, 'monotonic_ns') as clock_ns:
            for instant in (threshold - 1, threshold):
                clock.return_value = instant
                clock_ns.return_value = ns + int((instant - mono) * 1e9)
                self.assertAlmostEqual(a._monotonic_end - instant, a._remaining())
                event = a.poll(0)
                if instant < threshold:
                    self.assertIsNone(event, 'wall rollback must not rotate early')
                    self.assertTrue(a._inflight)
                else:
                    self.assertEqual(reason, event['reason'], 'wall rollback must not postpone rotation')
            clock.return_value = a._monotonic_end + 1
            clock_ns.return_value = ns + int((clock.return_value - mono) * 1e9)
            self.assertEqual(0, a._remaining(), 'expired budget must never become negative')
        self.assertTrue(a.close())

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-A3')
    def test_rotation_custody_failure_wins_over_pause(self):
        self.assert_rotation_custody_failure('PAUSE')

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-A3')
    def test_rotation_custody_failure_wins_over_owner_stop(self):
        self.assert_rotation_custody_failure('STOP')

    def assert_rotation_custody_failure(self, marker):
        a = self.start(seconds=2 * cr.MAX_TIMEOUT_SECONDS)
        r = self.runner_for(a)
        (r.state_dir / marker).touch()
        a.proc.gone = False
        try:
            with self.at_threshold(a), mock.patch.object(type(r.registry), 'resolve_provider') as resolve:
                self.assertEqual('container_rotation', a.poll(0)['reason'])
                self.assertFalse(r.session_died())
                self.assertEqual('container_rotation_failed', r._stop)
                resolve.assert_not_called()
            self.assertTrue(any(c.args[0] == 'container_rotation_failed'
                                and 'custody is unproven' in c.kwargs.get('message', '')
                                for c in r.log_event.call_args_list), 'custody outcome must be reported plainly')
            self.assertIs(a, r._unretired)
            self.assertFalse(a.successor_allowed)
            self.assertEqual([], r.crash_times)
            self.assertEqual(0, r.failed_starts)
        finally:
            a.proc.gone = True
            (r.state_dir / marker).unlink()
            r.shutdown()

    @requirements('GL-LAUNCH-3', 'GL-LAUNCH-4', 'GL-U10-A4')
    def test_pending_completion_registry_counts_static_limit_checks(self):
        from pathlib import Path
        from tests.test_lifetime_cap_guard import cap_sites
        sites = cap_sites(Path(self.mod.__file__).read_text(), 'adapters/contained_transport.py')
        entry = json.loads((Path(__file__).parent / 'lifetime_caps.json').read_text())['sites'][
            'adapters/contained_transport.py::poll']
        self.assertEqual(sites['adapters/contained_transport.py::poll'], entry['checks'])
        self.assertEqual(0, entry['checks'])
        self.assertEqual('test_second_early_completion_is_controlled_loss', entry['test'])
