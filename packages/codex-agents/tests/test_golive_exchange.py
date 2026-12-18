"""S26 go-live (GL-STORE-6, unit part, U9): the contained orchestrator always carries the COCOLO_CHILD_SESSION marker,
is an untrusted child, and the primary-host commands are refused from inside its container.

U13 adds the child-scoped exchange (GL-STORE-5, GL-STORE-8) to this module. The live half
(`probe: primary-command-refused-in-container`) is U19/U21's. Nothing is switched on: the runner-write route runs on a
launcher over the fake podman with the gates set aside inside the test, and the CLI rule is called directly.
"""
import argparse
import os
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import golive_native_paths as paths
from tests.test_container_launch_journal import deadline_ms, fake_launcher, write_intent
from codex_agents import child_launch, container_launch, login_store
from codex_agents.host_commands import PRIMARY_HOST_COMMANDS


class ContainedOrchestratorTests(unittest.TestCase):
    __why_not_scenario__ = 'The real launcher builds the container over a fake podman; the CLI rule is called directly.'

    def setUp(self):
        paths.sessions_root(self)
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))

    def start_runner(self, provider):
        launcher = fake_launcher(self)
        self.addCleanup(launcher.close)
        token = write_intent(launcher)
        bridge_id = 'brg_' + token[4:]
        self.journal.admitted(token, bridge_id, deadline_ms())
        launcher.start_runner(bridge_id, 'sess-' + provider, provider=provider,
                              command=(f'/usr/local/bin/{provider}', '-'), workspace=self.workspace,
                              run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000, networked=False)
        [create] = self.podman.commands('create')
        return list(create)

    @requirements('GL-STORE-6')
    def test_contained_orchestrator_carries_child_marker_and_primary_commands_refuse(self):
        marker = child_launch.CHILD_SESSION_MARKER
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                create = self.start_runner(provider)
                self.assertEqual([f'--env={marker}=1'], [arg for arg in create if arg.startswith(f'--env={marker}')])
        # The marker is a lifecycle marker that grants nothing, and only '1' is accepted for it.
        login_store.validate_extra_environment({marker: '1'})
        for value in ('', '0', 'primary'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                login_store.validate_extra_environment({marker: value})
        # Inside the container, with the marker, the project's own (unprotected) CLI refuses every primary-host
        # command, the same plain refusal the protected copy gives a child session.
        import cli
        with mock.patch.dict(os.environ, {marker: '1'}), mock.patch.object(cli, 'PROTECTED_RUNTIME', False), \
                mock.patch.object(cli, '_inside_container', return_value=True):
            for command in PRIMARY_HOST_COMMANDS:
                with self.subTest(command=command), self.assertRaises(cli.HostCommandError) as raised:
                    cli._require_protected_runtime(argparse.Namespace(command=command))
                self.assertIn('child session', str(raised.exception))
            # The project's own CLI also refuses 'orch' here (0.8.94; owner D1681).
            with self.assertRaises(cli.HostCommandError):
                cli._require_protected_runtime(argparse.Namespace(command='orch'))
            # A command that is not refused by this rule.
            self.assertIsNone(cli._require_protected_runtime(argparse.Namespace(command='status')))
        # On the host nothing changes: an unprotected copy outside any container keeps today's behaviour.
        with mock.patch.dict(os.environ, {marker: '1'}), mock.patch.object(cli, 'PROTECTED_RUNTIME', False), \
                mock.patch.object(cli, '_inside_container', return_value=False):
            for command in PRIMARY_HOST_COMMANDS:
                self.assertIsNone(cli._require_protected_runtime(argparse.Namespace(command=command)))
        environment = {key: value for key, value in os.environ.items() if key != marker}
        with mock.patch.dict(os.environ, environment, clear=True), mock.patch.object(cli, 'PROTECTED_RUNTIME', False), \
                mock.patch.object(cli, '_inside_container', return_value=True):
            # A tool can remove an environment marker; that must not grant host authority.
            for command in PRIMARY_HOST_COMMANDS:
                with self.subTest(stripped_marker=command), self.assertRaises(cli.HostCommandError):
                    cli._require_protected_runtime(argparse.Namespace(command=command))
        # The container test reads podman's own container file and nothing the child's environment names.
        self.assertEqual(('/run/.containerenv',), cli.CONTAINER_ENGINE_FILES)
        with mock.patch.object(cli.os.path, 'exists', side_effect=lambda path: path == '/run/.containerenv'):
            self.assertTrue(cli._inside_container())
        with mock.patch.object(cli.os.path, 'exists', return_value=False):
            self.assertFalse(cli._inside_container())


@requirements('GL-STORE-5', 'GL-STORE-8',
              why_not_scenario='Unit boundary tests use fake dispatch and disposable runner records; no sockets or engine.')
class ChildExchangeTests(unittest.TestCase):
    __why_not_scenario__ = 'Unit boundary tests use fake dispatch and disposable runner records; no sockets or engine.'

    def runner(self):
        from tests.test_s32_runner import RunnerTests
        fixture = RunnerTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        return fixture.runner()

    def opened(self):
        r = self.runner()
        self.assertTrue(hasattr(r, 'open_child_exchange'), 'GL-STORE-5: runner has no child-scoped exchange')
        x = r.open_child_exchange('project-a', 'session-a', 'child-a')
        return r, x

    def row(self, x, seq=1, kind='note', **payload):
        return {'project': 'project-a', 'session': 'session-a', 'request': x.request,
                'seq': seq, 'kind': kind, 'payload': payload or {'text': 'hello'}}

    def test_forged_owner_fields_and_stale_requests_are_refused(self):
        import json
        r, x = self.opened()
        with self.assertRaisesRegex(ValueError, 'identity'):
            r.open_child_exchange('x' * 161, 'session-a', 'child-a')
        for key in ('owner', 'by', 'role', 'provenance', 'action'):
            row = self.row(x)
            row[key] = 'owner'
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'schema'):
                x.accept(json.dumps(row).encode())
        for field in ('project', 'session', 'request'):
            row = self.row(x)
            row[field] = 'forged'
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'stale|scope'):
                x.accept(json.dumps(row).encode())
        for kind in ('stop', 'resume', 'approve', 'policy', 'answer'):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'schema'):
                x.accept(json.dumps(self.row(x, kind=kind)).encode())
        for payload in ({'text': 'x', 'owner': True}, {'text': {'by': 'owner'}}):
            with self.assertRaisesRegex(ValueError, 'schema'):
                x.accept(json.dumps(self.row(x, **payload)).encode())
        for raw in (b'{', b'[]', b'{"seq":1,"seq":2}', b'[' * 2000):
            with self.assertRaises(ValueError):
                x.accept(raw)
        for seq, kind in enumerate(('note', 'question', 'goal_proposal', 'phase_hint'), 1):
            raw = json.dumps(self.row(x, seq, kind)).encode()
            x.accept(raw)
            with self.assertRaisesRegex(ValueError, 'replay'):
                x.accept(raw)
            item = x.take()
            self.assertEqual(('child-a', 'project-a', 'session-a', x.request),
                             (item['child'], item['project'], item['session'], item['request']))
            self.assertEqual(kind, item['kind'])
        r.session = type(r.session)(r.clock())
        with self.assertRaisesRegex(ValueError, 'stale'):
            x.accept(json.dumps(self.row(x, 5)).encode())
        fresh = r.open_child_exchange('project-a', 'session-a', 'child-a')
        self.assertNotEqual(x.request, fresh.request)
        with self.assertRaisesRegex(ValueError, 'stale'):
            fresh.accept(json.dumps(self.row(x, 5)).encode())

    def test_dispatch_request_scope_follows_od2(self):
        import json
        r, x = self.opened()
        for mode in ('workspace-write', 'danger-full-access', None, True):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'read-only'):
                x.accept(json.dumps(self.row(x, kind='dispatch', text='inspect', sandbox=mode)).encode())
        launcher = mock.Mock(spec=container_launch.ContainerLauncher)
        args = dict(launcher=launcher, bridge_run_id='host-bridge', adapter=object(),
                    request_factory=lambda text, sandbox: {'prompt': text, 'sandbox_mode': sandbox}, workspace=r.project,
                    run_tag='0' * 32, deadline_ns=123)
        x.accept(json.dumps(self.row(x, kind='dispatch', text='inspect', sandbox='read-only')).encode())
        for reason in ('stopping', 'paused', 'daily_cap', 'context_hard_limit'):
            with mock.patch.object(r, 'dispatch_block', return_value=reason):
                self.assertEqual(reason, r.dispatch_child_exchange(**args))
                launcher.start_dispatch.assert_not_called()
        with mock.patch.object(r, 'dispatch_block', return_value=None):
            r.dispatch_child_exchange(**args)
        launcher.start_dispatch.assert_called_once_with('host-bridge', args['adapter'], {'prompt': 'inspect', 'sandbox_mode': 'read-only'},
            workspace=r.project, run_tag='0' * 32, deadline_ns=123)
        with self.assertRaisesRegex(ValueError, 'replay'):
            x.accept(json.dumps(self.row(x, kind='dispatch', text='inspect', sandbox='read-only')).encode())
        # The real launcher retains its closed activation gate; no explicit settings seam is introduced.
        self.assertIsNone(container_launch.SETTINGS)
        self.assertTrue(container_launch.ACTIVATION_BLOCKERS)

    def test_floods_and_oversized_inputs_are_bounded_and_owner_stop_still_works(self):
        import json
        import queue
        from codex_agents import runner_handoff
        from codex_agents.adapters import runner_transport
        r, x = self.opened()
        for n in range(x.MAX_PENDING):
            x.accept(json.dumps(self.row(x, n + 1)).encode())
        with self.assertRaisesRegex(ValueError, 'quota'):
            x.accept(json.dumps(self.row(x, x.MAX_PENDING + 1)).encode())
        x.take()
        x.accept(json.dumps(self.row(x, x.MAX_PENDING + 1)).encode())
        with self.assertRaisesRegex(ValueError, 'limit'):
            x.accept(b'x' * (65536 + 1))
        y = r.open_child_exchange('project-a', 'session-a', 'child-a')
        for n in range(16):
            y.accept(json.dumps(self.row(y, n + 1, text='x' * 64000)).encode())
        with self.assertRaisesRegex(ValueError, 'quota'):
            y.accept(json.dumps(self.row(y, 17, text='x' * 64000)).encode())
        y.take()
        y.accept(json.dumps(self.row(y, 17, text='x' * 64000)).encode())
        r._marker('STOP', 'owner stop')
        self.assertEqual('stopping', r.dispatch_block())
        self.assertIsInstance(r.status_line(), str)
        self.assertEqual(1 << 20, runner_transport.EVENT_BYTES_MAX)
        adapter = runner_transport.Adapter({})
        adapter.events = runner_transport.EventQueue()
        event = {'type': 'note', 'text': 'x' * 60000}
        count = 0
        try:
            while count < 100:
                adapter.events.put_nowait(event)
                count += 1
        except queue.Full:
            pass
        self.assertLess(count, 100)
        adapter.events.get_nowait()
        adapter.events.put_nowait(event)
        self.assertLessEqual(adapter.events.bytes_pending, 1 << 20)
        # The handoff ceiling is bytes, even if owner policy raises the token allowance.
        p = r.project / 'handoff-bound.txt'
        p.write_text('é' * 5000)
        self.assertIsNone(runner_handoff.read_handoff(p, {'max_handoff_tokens': 99999})[1])
        p.write_text('é' * 5000 + 'x')
        self.assertIsNotNone(runner_handoff.read_handoff(p, {'max_handoff_tokens': 99999})[1])

    def test_helper_and_event_bounds_cannot_be_raised_by_policy(self):
        from tests.helper_pins import pin_helpers
        pin_helpers(self)
        from codex_agents import runner, runner_proc
        from types import SimpleNamespace
        r = self.runner()
        from codex_agents.adapters.contained_transport import EVENT_LINE_BYTES
        self.assertEqual(65536, EVENT_LINE_BYTES, 'GL-STORE-8: contained event lines exceed 64 KiB')
        self.assertEqual(8 << 20, runner_proc.LINE_MAX)
        r.policy['children_check'] = list(runner.CHILDREN_CHECK_FORMS[0])
        r.policy['children_check_timeout_s'] = 999
        with mock.patch.object(runner.orch_proc, 'run', return_value=SimpleNamespace(
                timed_out=True, returncode=None, cut=True)) as run:
            self.assertIn('timed out', r.gather_children())
        self.assertIsNotNone(run.call_args, 'installed helper must execute')
        self.assertEqual(15, run.call_args.kwargs['timeout'])
        self.assertEqual(65536, run.call_args.kwargs['limit'])

    def test_generated_codex_event_fits_queue_without_losing_all_text(self):
        from codex_agents.adapters.codex_runner import CodexTransport
        import json
        t = CodexTransport({})
        from codex_agents.adapters.runner_transport import EventQueue
        t.events = EventQueue()
        t._emit_assistant(['\x00' * 60000, 'z' * 60000], 1, {})
        self.assertFalse(t.events.empty(), 'bounded queue must retain a bounded assistant answer')
        event = t.events.get_nowait()
        self.assertEqual('assistant', event['type'])
        self.assertTrue(event['message']['content'][0]['text'])
        self.assertLessEqual(len(json.dumps(event, ensure_ascii=False).encode()), 65536)

    def test_exchange_feed_and_dispatch_recheck_do_not_grant_owner_authority(self):
        import json
        r, x = self.opened()
        r.feed({'type': 'child_exchange', 'data': json.dumps(self.row(x))})
        self.assertEqual('child-a', x.take()['child'])
        r.display = mock.Mock()
        r.feed({'type': 'child_exchange', 'data': json.dumps(self.row(x, 2, kind='stop'))})
        r.display.on_alert.assert_called_once()
        self.assertIn('schema', r._exchange_refusal)
        self.assertIsNone(r._stop)
        x.accept(json.dumps(self.row(x, 2, kind='dispatch', text='inspect', sandbox='read-only')).encode())
        launcher = mock.Mock(spec=container_launch.ContainerLauncher)
        def prepare(text, sandbox):
            r._marker('STOP', 'owner stop during preparation')
            return text
        self.assertEqual('stopping', r.dispatch_child_exchange(launcher=launcher, bridge_run_id='host',
            adapter=object(), request_factory=prepare, workspace=r.project, run_tag='0' * 32, deadline_ns=123))
        launcher.start_dispatch.assert_not_called()
        self.assertEqual(0, x.bytes_pending)
        with self.assertRaisesRegex(ValueError, 'stale'):
            x.peek()


@requirements('GL-STORE-5', 'GL-STORE-8',
              why_not_scenario='Real runner gates and bounded readers with synthetic helper/transport custody.')
class FixRoundOneTests(unittest.TestCase):
    runner = ChildExchangeTests.runner
    opened = ChildExchangeTests.opened
    row = ChildExchangeTests.row
    # Reuse fixtures only, not the inherited test suite.
    def args(self, r, factory):
        return dict(launcher=mock.Mock(spec=container_launch.ContainerLauncher), bridge_run_id='host',
                    adapter=object(), request_factory=factory, workspace=r.project,
                    run_tag='0' * 32, deadline_ns=123)

    @requirements('GL-U13-R1')
    def test_built_request_is_read_only_before_consumption(self):
        import json
        for bad in ({'sandbox_mode': 'workspace-write'}, {'write_mounts': ['/workspace']},
                    {'profile': 'runner-write'}, {'bridge_argv': ['--sandbox', 'workspace-write']}):
            r, x = self.opened()
            x.accept(json.dumps(self.row(x, kind='dispatch', text='inspect', sandbox='read-only')).encode())
            factory = mock.Mock(return_value={'prompt': 'inspect', 'sandbox_mode': 'read-only', **bad})
            args = self.args(r, factory)
            try:
                result = r.dispatch_child_exchange(**args)
            except ValueError as error:
                result = str(error)
            self.assertIn('read-only', str(result), 'writable built request must refuse plainly')
            factory.assert_called_once_with('inspect', sandbox='read-only')
            args['launcher'].start_dispatch.assert_not_called()
            self.assertIsNone(x.peek(), 'refused built request is disposed, never retried')

    @requirements('GL-U13-R3')
    def test_serialization_stops_at_bounded_prefix(self):
        import json
        from codex_agents.adapters import runner_transport as rt
        from codex_agents.adapters.codex_runner import CodexTransport
        original = json.dumps
        def guarded(value, *args, **kwargs):
            def walk(v):
                if isinstance(v, str):
                    self.assertLessEqual(len(v), 2048, 'whole oversized string reached serializer')
                elif isinstance(v, dict):
                    for k, x in v.items():
                        walk(k)
                        walk(x)
                elif isinstance(v, (list, tuple)):
                    for x in v:
                        walk(x)
            walk(value)
            return original(value, *args, **kwargs)
        with mock.patch.object(json, 'dumps', side_effect=guarded):
            with self.assertRaisesRegex(ValueError, '64 KiB'):
                rt.EventQueue().put({'text': '\x00' * 1000000})
            def texts():
                yield '\x00' * 1000000
                self.fail('assistant consumed text past its bounded prefix')
            a = CodexTransport({})
            a.events = rt.EventQueue()
            a._emit_assistant(texts(), 1, {})
        event = a.events.get_nowait()
        self.assertIn('[truncated]', event['message']['content'][0]['text'])
        self.assertLessEqual(len(original(event).encode()), 65536)

    @requirements('GL-U13-R4')
    def test_offer_distinguishes_too_large_from_abandoned(self):
        import threading
        from codex_agents.adapters import runner_transport as rt
        with self.assertRaisesRegex(ValueError, '64 KiB'):
            rt.offer(rt.EventQueue(), {'text': 'x' * 65537})
        cancelled = threading.Event()
        cancelled.set()
        self.assertFalse(rt.offer(rt.EventQueue(), {'text': 'small'}, cancelled))

    @requirements('GL-U13-R5')
    def test_reader_bounds_are_scoped_to_contained_transport(self):
        import tempfile
        import threading
        from types import SimpleNamespace
        from codex_agents import runner_proc
        from codex_agents.adapters.contained_transport import EVENT_LINE_BYTES
        raw = b'x' * 65537 + b'\n' + b'{}\n'
        def read(limit=None):
            f = tempfile.TemporaryFile()
            f.write(raw)
            f.seek(0)
            group = SimpleNamespace(_p=SimpleNamespace(stdout=f), _abandon=threading.Event(), exited=lambda: True)
            return list(runner_proc._Lines(group, 0, limit))
        self.assertEqual([raw[:-3].decode(), '{}\n'], read(), 'ordinary provider must retain its 8 MiB bound')
        self.assertEqual(['{}\n'], read(EVENT_LINE_BYTES))
        self.assertEqual(8 << 20, runner_proc.LINE_MAX)

    @requirements('GL-U13-R2')
    def test_queue_bounds_and_stop_release_blocked_producer(self):
        import queue
        import threading
        from codex_agents.adapters import runner_transport as rt
        r = self.runner()
        r.session.adapter = a = rt.Adapter({})
        a.events = rt.EventQueue()
        a.gate = r.dispatch_block
        q = a.events
        with self.assertRaisesRegex(ValueError, '64 KiB'):
            q.put({'text': 'x' * 65537})
        # Exact 1 MiB, then one item past it. Separate exact item-count boundary.
        for _ in range(16):
            q.put_nowait({'x': 'a' * (65536 - 9)})
        self.assertEqual(1 << 20, q.bytes_pending)
        with self.assertRaises(queue.Full):
            q.put_nowait({})
        entered = threading.Event()
        done = threading.Event()
        result = []
        original = q.not_full.wait
        def waiting(timeout=None):
            entered.set()
            return original(timeout)
        def producer():
            try:
                q.put({'x': 'blocked'})
                result.append('queued')
            except ValueError:
                result.append('cancelled')
            finally:
                done.set()
        with mock.patch.object(q.not_full, 'wait', side_effect=waiting):
            worker = threading.Thread(target=producer, daemon=True)
            worker.start()
            try:
                self.assertTrue(entered.wait(1), 'producer must actually block in put')
                r._marker('STOP', 'owner stop')
                self.assertEqual('stopping', r.dispatch_block())
                status = r.status_line()
                self.assertIn('0 responses', status)
                self.assertIn('GREEN', status)
                a.close()
                self.assertTrue(done.wait(.3), 'STOP/close must cancel the same runner queue producer')
                self.assertEqual(['cancelled'], result)
            finally:
                if not done.is_set():
                    q.get_nowait()
                worker.join(1)
        q = rt.EventQueue()
        for _ in range(rt.EVENTS_MAX):
            q.put_nowait({})
        with self.assertRaises(queue.Full):
            q.put_nowait({})
        q.get_nowait()
        q.put_nowait({})

    @requirements('GL-U13-R2')
    def test_helper_past_time_and_output_limits_cleans_up(self):
        FixRoundTwoTests.helper_limit(self, True)
        FixRoundTwoTests.helper_limit(self, False)

    @requirements('GL-U13-R6')
    def test_real_gates_stop_discards_pending_dispatch(self):
        import json
        r, x = self.opened()
        x.accept(json.dumps(self.row(x, kind='dispatch', text='inspect', sandbox='read-only')).encode())
        factory = mock.Mock(return_value={'prompt': 'inspect', 'sandbox_mode': 'read-only'})
        args = self.args(r, factory)
        r._marker('PAUSE', 'pause')
        self.assertEqual('paused', r.dispatch_child_exchange(**args))
        (r.state_dir / 'PAUSE').unlink()
        r.policy['daily_budget_usd'] = 0
        self.assertEqual('daily_cap', r.dispatch_child_exchange(**args))
        r.policy['daily_budget_usd'] = 50
        r._marker('STOP', 'stop')
        self.assertEqual('stopping', r.dispatch_child_exchange(**args))
        self.assertIsNone(getattr(r, '_child_exchange', None), 'STOP must discard queued child dispatch')
        factory.assert_not_called()
        args['launcher'].start_dispatch.assert_not_called()
        self.assertEqual(0, x.bytes_pending)
        with self.assertRaisesRegex(ValueError, 'stale'):
            x.peek()

    def transport_fixture(self, provider='codex', seconds=600):
        from tests.test_golive_transport import TransportTests
        fixture = TransportTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        a = fixture.start(provider, seconds=seconds)
        r = fixture.runner_for(a)
        a.gate = r.dispatch_block
        return fixture, r, a

    @requirements('GL-U13-R6', 'GL-U13-F5')
    def test_u10_rotation_clears_exchange_storage(self):
        from codex_agents import container_runtime as cr
        import json
        fixture, r, a = self.transport_fixture('claude', 2 * cr.MAX_TIMEOUT_SECONDS)
        x = r.open_child_exchange('project-a', 'session-a', 'child-a')
        x.accept(json.dumps(self.row(x)).encode())
        with fixture.at_threshold(a):
            self.assertEqual('container_rotation', a.poll(0)['reason'])
        # Exercise the runner's actual rotation handler and verify predecessor custody.
        with mock.patch.object(r, 'begin_session', return_value=True) as begin:
            self.assertTrue(r.session_died())
        self.assertIs(a, begin.call_args.kwargs['contained_predecessor'])
        self.assertEqual(1, r.container_rotation_count)
        self.assertEqual([], r.crash_times)
        self.assertTrue(a.proc.closed.is_set())
        self.assertFalse(a._reader.is_alive())
        self.assertIsNone(getattr(r, '_child_exchange', None), 'rotation retains old exchange')
        self.assertEqual(0, x.bytes_pending)
        with self.assertRaisesRegex(ValueError, 'stale'):
            x.peek()

    @requirements('GL-U13-R7')
    def test_contained_wire_event_reaches_exchange_and_dispatch(self):
        import json
        fixture, r, a = self.transport_fixture()
        x = r.open_child_exchange('project-a', 'session-a', 'child-a')
        factory = mock.Mock(return_value={'prompt': 'inspect', 'sandbox_mode': 'read-only'})
        a.child_dispatch = self.args(r, factory)
        raw = json.dumps(self.row(x, kind='dispatch', text='inspect', sandbox='read-only'))
        a.proc.lines.put(json.dumps({'type': 'child_exchange', 'data': raw}))
        event = a.poll(.5)
        self.assertIsNotNone(event, 'real contained reader dropped child_exchange')
        r.feed(event)
        a.child_dispatch['launcher'].start_dispatch.assert_called_once()
        self.assertIsNone(x.peek())
        self.assertTrue(a.close())
        self.assertTrue(a.proc.closed.is_set())
        self.assertFalse(a._reader.is_alive())


    @requirements('GL-U13-R2')
    def test_contained_runner_full_queue_preserves_owner_control(self):
        import json
        import threading
        fixture, r, a = self.transport_fixture('claude')
        q = a.events
        raw = json.dumps({'x': 'a' * (65536 - 9)})
        for _ in range(16):
            self.assertTrue(q.offer(raw, a._abandon))
        self.assertEqual(1 << 20, q.bytes_held)
        entered = threading.Event()
        original = q._condition.wait
        def waiting(timeout=None):
            entered.set()
            return original(timeout)
        with mock.patch.object(q._condition, 'wait', side_effect=waiting):
            a.proc.lines.put(raw)
            self.assertTrue(entered.wait(1), 'the runner attachment producer must block')
            r._marker('STOP', 'owner stop')
            self.assertEqual('stopping', r.dispatch_block())
            self.assertIn('claude model high', r.status_line())
            self.assertIn('0 responses', r.status_line())
            self.assertTrue(a.close())
        self.assertFalse(a._reader.is_alive())
        self.assertTrue(a.proc.closed.is_set())
        self.assertEqual('gone', fixture.journal.entry(a._started.token)['state'])

    @requirements('GL-U13-R7', 'GL-U15-C1')
    def test_provider_answer_produces_child_exchange_event(self):
        import json
        for provider in ('claude', 'codex'):
            with self.subTest(provider=provider):
                fixture, r, a = self.transport_fixture(provider)
                x = r.open_child_exchange('project-a', 'session-a', 'child-a')
                wrapper = {'type': 'child_exchange', 'data': json.dumps(self.row(x))}
                text = json.dumps(wrapper)
                value = ({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
                         if provider == 'claude' else {'method': 'item/completed', 'params': {
                             'threadId': a.thread_id, 'item': {'type': 'agentMessage', 'text': text}}})
                if provider == 'claude':
                    # Suppress the fixture's automatic reply, then supply the real wire shape.
                    with mock.patch.object(a.proc, 'write'):
                        a.send('host request')
                    value = {'type': 'result', 'subtype': 'success', 'session_id': a.claude_session_id,
                             'structured_output': {'cocolo_request_id': a._claude_request_id, 'answer': text}}
                a.proc.lines.put(json.dumps(value))
                event = a.poll(.5)
                self.assertEqual(value, event, 'provider event must remain intact beside exchange extraction')
                r.feed(event)
                self.assertEqual('child-a', x.take()['child'])
                if provider == 'claude':
                    self.assertIsNone(x.take(), 'exchange must be taken only once')
                self.assertTrue(a.close())



@requirements('GL-STORE-5', 'GL-STORE-8',
              why_not_scenario='Real runner and transport loops with synthetic process custody; no live provider.')
class FixRoundTwoTests(unittest.TestCase):
    runner = ChildExchangeTests.runner
    opened = ChildExchangeTests.opened
    row = ChildExchangeTests.row
    args = FixRoundOneTests.args
    transport_fixture = FixRoundOneTests.transport_fixture

    @requirements('GL-U13-F1', 'GL-U15-C1')
    def test_exchange_adds_to_assistant_preserving_accounting(self):
        import json
        for admitted in (False, True):
            fixture, r, a = self.transport_fixture('claude')
            x = r.open_child_exchange('project-a', 'session-a', 'child-a') if admitted else None
            data = json.dumps(self.row(x)) if x else '{}'
            r.display = mock.Mock()
            extract = mock.patch.object(a, '_child_exchange_event', wraps=a._child_exchange_event)
            extracted = extract.start()
            self.addCleanup(extract.stop)
            for text in ('ordinary answer', json.dumps({'type': 'child_exchange', 'data': data})):
                with mock.patch.object(a.proc, 'write'):
                    a.send('host request')
                value = {'type': 'assistant', 'session_id': a.claude_session_id, 'parent_tool_use_id': None,
                         'accounting_metadata': {'source': 'provider'},
                         'message': {'id': text, 'role': 'assistant', 'usage': {'input_tokens': 123,
                                     'output_tokens': 7}, 'content': [{'type': 'text', 'text': text}]}}
                a.proc.lines.put(json.dumps(value))
                event = a.poll(.5)
                self.assertEqual(dict(value, message=dict(value['message'], content=[])), event,
                                 'only uncorrelated text is stripped; usage and metadata remain intact')
                before = r.session.responses
                r.feed(event)
                r.display.on_text.assert_not_called()
                self.assertEqual(before + 1, r.session.responses)
                self.assertEqual(123, r.session.ctx)
                self.assertIn(text, r.session.seen)
                if text == 'ordinary answer':
                    r.feed(event)
                    self.assertEqual(before + 1, r.session.responses, 'same usage id must not count twice')
                terminal = {'type': 'result', 'subtype': 'success', 'session_id': a.claude_session_id,
                            'usage': value['message']['usage'],
                            'structured_output': {'cocolo_request_id': a._claude_request_id, 'answer': text}}
                a.proc.lines.put(json.dumps(terminal))
                event = a.poll(.5)
                self.assertEqual(terminal, event, 'correlated terminal answer must remain intact')
                r.feed(event)
                r.feed(event)
                self.assertEqual(before + 1, r.session.responses)
                self.assertEqual(123, r.session.ctx)
                self.assertIn(text, r.session.seen)
                r.display.on_text.assert_called_once_with(text)
                r.display.on_text.reset_mock()
            if admitted:
                self.assertEqual('child-a', x.take()['child'])
                self.assertIsNone(x.take(), 'exchange must be taken only once')
            else:
                # Acceptance correction (D1212): without an admitted exchange nothing is extracted or refused.
                extracted.assert_not_called()
                r.display.on_alert.assert_not_called()
            self.assertTrue(a.close())

    @requirements('GL-U13-F1')
    def test_noncontained_exchange_shaped_answer_is_ordinary(self):
        import json
        from codex_agents.adapters.claude_runner import ClaudeTransport
        r, x = self.opened()
        r.session.adapter = a = ClaudeTransport({})
        value = {'type': 'assistant', 'message': {'id': 'ordinary', 'usage': {'input_tokens': 42},
                 'content': [{'type': 'text', 'text': json.dumps({'type': 'child_exchange',
                                                               'data': json.dumps(self.row(x))})}]}}
        a.events.put(value)
        self.assertEqual(value, a.poll(0))
        r.feed(value)
        self.assertIsNone(x.peek())
        self.assertEqual(42, r.session.ctx)

    def helper_limit(self, over_time):
        from tests.helper_pins import pin_helpers
        pin_helpers(self)
        import tempfile
        from types import SimpleNamespace
        from codex_agents import runner, runner_proc
        r = self.runner()
        r.policy['children_check'] = list(runner.CHILDREN_CHECK_FORMS[0])
        f = tempfile.TemporaryFile()
        self.addCleanup(f.close)
        raw = b'{"unreadable":false,"children_running":false}'
        f.write(raw if over_time else raw + b' ' * 65537)
        f.seek(0)
        group = SimpleNamespace(_p=SimpleNamespace(stdout=f, stderr=None), released=True, returncode=0,
                                end=mock.Mock(return_value=True), exited=lambda: False)
        ticks = iter([0, 16])
        with mock.patch.object(runner_proc, 'ProcGroup', return_value=group), \
                mock.patch.object(runner_proc.time, 'monotonic', side_effect=(
                    lambda: next(ticks, 16)) if over_time else lambda: 0):
            result = r.gather_children()
        group.end.assert_called_once()
        self.assertTrue(f.closed)
        self.assertEqual('unknown (children check timed out)' if over_time else
                         'unknown (children check output exceeds 64 KiB)', result)

    @requirements('GL-U13-F2')
    def test_helper_timeout_with_small_output_cleans_up(self):
        self.helper_limit(True)

    @requirements('GL-U13-F2')
    def test_helper_fast_output_overflow_cleans_up(self):
        self.helper_limit(False)

    @requirements('GL-U13-F3', 'GL-STORE-11')
    def test_ordinary_large_event_and_answer_survive_contained_refuses(self):
        import json
        import tempfile
        import threading
        from types import SimpleNamespace
        from codex_agents import runner_proc
        from codex_agents.adapters.claude_runner import ClaudeTransport
        from codex_agents.adapters.codex_runner import CodexTransport
        from codex_agents.adapters.contained_transport import EventBuffer
        value = {'type': 'assistant', 'message': {'id': 'large', 'usage': {'input_tokens': 42},
                 'content': [{'type': 'text', 'text': 'x' * 100000}]}}
        raw = json.dumps(value)
        with tempfile.TemporaryFile() as f:
            f.write(raw.encode() + b'\n')
            f.seek(0)
            group = SimpleNamespace(_p=SimpleNamespace(stdout=f), _abandon=threading.Event(), exited=lambda: True)
            group.stdout = runner_proc._Lines(group, 0)
            a = ClaudeTransport({})
            a._read(group, a.events)
        self.assertEqual(value, a.poll(0), 'ordinary event over 64 KiB was lost between reader and poll')
        r = self.runner()
        r.feed(value)
        self.assertEqual('x' * 100000, r.session.last_text)
        c = CodexTransport({})
        c._emit_assistant(['x' * 100000], 1, {})
        self.assertEqual('x' * 100000, c.poll(0)['message']['content'][0]['text'])
        with self.assertRaises(ValueError):
            EventBuffer().offer(raw, threading.Event())

    @requirements('GL-STORE-11')
    def test_ordinary_claude_line_limit_refuses_excess_and_recovers(self):
        import queue
        from types import SimpleNamespace
        from codex_agents import runner_proc
        from codex_agents.adapters.claude_runner import ClaudeTransport
        prefix, suffix = '{"text":"', '"}\n'
        at_limit = prefix + 'x' * (runner_proc.LINE_MAX - len(prefix + suffix)) + suffix
        q = queue.Queue()
        ClaudeTransport._read(SimpleNamespace(stdout=[at_limit]), q)
        self.assertEqual({'text': 'x' * (runner_proc.LINE_MAX - len(prefix + suffix))}, q.get_nowait())
        self.assertEqual({'type': '_eof'}, q.get_nowait())
        for raw in (at_limit[:-1] + ' \n', '{"value":NaN}\n', '[' * 80 + '0' + ']' * 80):
            with self.subTest(input=raw[:30]):
                q = queue.Queue()
                ClaudeTransport._read(SimpleNamespace(stdout=[raw]), q)
                self.assertEqual({'type': '_eof'}, q.get_nowait())
                self.assertTrue(q.empty())
        q = queue.Queue()
        ClaudeTransport._read(SimpleNamespace(stdout=['{"value":1}\n']), q)
        self.assertEqual({'value': 1}, q.get_nowait())
        self.assertEqual({'type': '_eof'}, q.get_nowait())

    @requirements('GL-U13-F4')
    def test_refused_built_request_is_disposed_once(self):
        import json
        fixture, r, a = self.transport_fixture('claude')
        x = r.open_child_exchange('project-a', 'session-a', 'child-a')
        factory = mock.Mock(return_value={'prompt': 'bad', 'sandbox_mode': 'workspace-write'})
        a.child_dispatch = self.args(r, factory)
        r.display = mock.Mock()
        r.feed({'type': 'child_exchange', 'data': json.dumps(self.row(x, kind='dispatch',
                text='inspect', sandbox='read-only'))})
        self.assertIsNone(x.peek(), 'refused built request must be disposed')
        r.pump_child_exchange()
        factory.assert_called_once()
        a.child_dispatch['launcher'].start_dispatch.assert_not_called()
        r.display.on_alert.assert_called_once()
        self.assertIn('read-only', r.display.on_alert.call_args.args[0])

    @requirements('GL-U13-F4')
    def test_exchange_errors_cannot_skip_adapter_pump_or_escape(self):
        fixture, r, a = self.transport_fixture('claude')
        a.child_dispatch = self.args(r, mock.Mock())
        r.display = mock.Mock()
        with mock.patch.object(r, 'dispatch_child_exchange', side_effect=RuntimeError('exchange failure')), \
                mock.patch.object(a, 'pump') as pump:
            try:
                r.drain_inbox()
                r.flush_held()
                r.pump_child_exchange()
            except Exception as error:
                self.fail('exchange error escaped: ' + str(error))
            pump.assert_called_once()
        self.assertIn('exchange failure', r.display.on_alert.call_args.args[0])

    @requirements('GL-U13-F1')
    def test_codex_completed_items_pass_whole_and_admitted_answer_adds_exchange(self):
        """Acceptance correction (D1212): Codex item/completed frames are returned complete; only an
        admitted agentMessage carrying the envelope adds an exchange row; other items change nothing.
        Contained Codex usage is accounted on the turn result (known False), not on items."""
        import json
        fixture, r, a = self.transport_fixture('codex')
        x = r.open_child_exchange('project-a', 'session-a', 'child-a')
        r.display = mock.Mock()
        envelope = json.dumps({'type': 'child_exchange', 'data': json.dumps(self.row(x))})
        frames = [{'method': 'item/completed', 'params': {'threadId': a.thread_id,
                   'item': {'type': 'commandExecution', 'id': 'c1', 'command': 'ls'}}},
                  {'method': 'item/completed', 'params': {'threadId': a.thread_id,
                   'item': {'type': 'agentMessage', 'id': 'm1', 'text': 'plain answer'}}},
                  {'method': 'item/completed', 'params': {'threadId': a.thread_id,
                   'item': {'type': 'agentMessage', 'id': 'm2', 'text': envelope}}}]
        for frame in frames:
            a.proc.lines.put(json.dumps(frame))
            event = a.poll(.5)
            self.assertEqual(frame, event, 'a completed item must pass whole')
            r.feed(event)
            if frame['params']['item']['id'] != 'm2':
                self.assertIsNone(x.peek(), 'only an admitted envelope answer adds an exchange row')
        self.assertEqual('child-a', x.take()['child'])
        r.display.on_alert.assert_not_called()
        self.assertTrue(a.close())

    @requirements('GL-U13-F4')
    def test_throwing_request_factory_disposes_and_pumping_continues(self):
        """Acceptance correction (D1212): preparation failure: one preparation, row disposed,
        one alert, no launch, and the next request still dispatches."""
        import json
        fixture, r, a = self.transport_fixture('claude')
        x = r.open_child_exchange('project-a', 'session-a', 'child-a')
        calls = []

        def factory(text, sandbox):
            calls.append(text)
            if text == 'first':
                raise ValueError('preparation failed')
            return {'prompt': text, 'sandbox_mode': sandbox}
        a.child_dispatch = self.args(r, factory)
        r.display = mock.Mock()
        r.feed({'type': 'child_exchange', 'data': json.dumps(self.row(x, 1, 'dispatch', text='first',
                sandbox='read-only'))})
        self.assertEqual(['first'], calls)
        self.assertIsNone(x.peek(), 'failed preparation must dispose of the request')
        a.child_dispatch['launcher'].start_dispatch.assert_not_called()
        r.display.on_alert.assert_called_once()
        self.assertIn('preparation failed', r.display.on_alert.call_args.args[0])
        r.feed({'type': 'child_exchange', 'data': json.dumps(self.row(x, 2, 'dispatch', text='second',
                sandbox='read-only'))})
        self.assertEqual(['first', 'second'], calls)
        a.child_dispatch['launcher'].start_dispatch.assert_called_once()

    @requirements('GL-U13-F5')
    def test_non_dispatch_rows_do_not_block_dispatch(self):
        import json
        r, x = self.opened()
        kinds = ('note', 'question', 'goal_proposal', 'phase_hint')
        for seq, kind in enumerate(kinds, 1):
            x.accept(json.dumps(self.row(x, seq, kind)).encode())
        args = self.args(r, lambda text, sandbox: {'prompt': text, 'sandbox_mode': sandbox})
        x.accept(json.dumps(self.row(x, 5, 'dispatch', text='inspect', sandbox='read-only')).encode())
        result = r.dispatch_child_exchange(**args)
        self.assertIsInstance(result, dict, 'non-dispatch rows must not starve dispatch')
        args['launcher'].start_dispatch.assert_called_once()
        self.assertEqual(list(kinds), [x.take()['kind'] for _ in kinds])
        self.assertEqual(0, x.bytes_pending)

    @requirements('GL-U13-F5')
    def test_closed_event_queue_cannot_be_reused(self):
        from codex_agents.adapters.runner_transport import EventQueue, offer
        q = EventQueue()
        q.put({'text': 'old'})
        q.close()
        self.assertEqual({'text': 'old'}, q.get_nowait())
        with self.assertRaisesRegex(ValueError, 'abandoned'):
            q.put_nowait({'text': 'new'})
        self.assertFalse(offer(q, {'text': 'new'}))
        self.assertTrue(q.empty())

if __name__ == '__main__':
    unittest.main()
