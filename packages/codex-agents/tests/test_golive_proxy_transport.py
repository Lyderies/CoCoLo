"""D1325 Stage C: synthetic transport proof, never a provider or podman call."""
import io
import fcntl
import json
import os
from pathlib import Path
import socket
import signal
import ssl
import tempfile
import threading
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import login_proxy as api, login_store, egress_proxy, container_launch


class TransportTests(unittest.TestCase):
    __why_not_scenario__ = 'Trusted lifecycle and socket doubles; real private files and generated test certificates.'

    def setUp(self):
        self.assertTrue(hasattr(api, 'ProxyTransport'), 'C1-C5 require a trusted proxy transport')
        self.callback_errors = []
        self.addCleanup(self.assert_callback_errors)
        self.thread_errors = []
        self.addCleanup(lambda: self.assertEqual([], self.thread_errors, 'background thread failed'))
        self.enterContext(mock.patch.object(threading, 'excepthook',
            side_effect=lambda args: self.thread_errors.append(args.exc_value)))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / 'workload').mkdir()
        self.store = login_store.LoginStore(self.root / 'state')
        self.login = self.store.reserve('codex', 'primary')
        self.addCleanup(self.login.writer.finish, gone=True)
        # Do not depend on the Stage B bind_identity signature; the store is a trusted fixture here.
        self.store.bound_identity = mock.Mock(return_value='a' * 64)
        self.binding = api.ProxyBinding('project', 'run', 'network-1', self.login, 'a' * 64)
        self.network = mock.Mock()
        self.network.start.return_value = api.NetworkPeer('network-1', '127.0.0.2', '127.0.0.1')
        self.network.stop.return_value = self.network.recover.return_value = True
        self.policy = api.TransportPolicy(frozenset({'api.openai.com'}),
                                          frozenset({('POST', 'api.openai.com', '/v1/responses')}))
        self.upstream = mock.Mock()
        self.upstream.verify.return_value = True
        self.upstream.send.return_value = api.ProxyResponse(200, b'{}')
        self.credential = mock.Mock(return_value='SYNTHETIC')
        self.transport = api.ProxyTransport(self.store, self.binding, self.network, self.root / 'private',
            policy=self.policy, credential=self.credential, upstream_factory=lambda: self.upstream, record=mock.Mock())
        self.addCleanup(self.transport.stop)

    def assert_callback_errors(self):
        self.assertEqual([], self.callback_errors, 'mocked callback assertion failed')

    def capture_callback(self, callback):
        def captured(*args, **kwargs):
            try:
                return callback(*args, **kwargs)
            except AssertionError as error:
                self.callback_errors.append(str(error))
                raise
        return captured

    def start_fake(self):
        self.listener = mock.Mock()
        self.listener.getsockname.return_value = ('127.0.0.1', 4567)
        # No serving thread needed for deterministic acceptor/lifecycle tests.
        with mock.patch.object(api.socket, 'socket', return_value=self.listener), mock.patch.object(api.threading, 'Thread') as thread:
            thread.return_value.is_alive.return_value = False
            self.transport.start(workload_roots=(self.root / "workload",))
        return self.transport

    @requirements('U21C2-R2')
    def test_empty_and_incomplete_roots_refuse_before_start_or_trust(self):
        self.transport.required_roots = (self.root / 'workload', self.root / 'public.pem')
        for roots in ((), (self.root / 'workload',), (self.root / 'workload', self.root / 'missing')):
            with self.assertRaises(api.ProxyRefused):
                self.transport.start(workload_roots=roots)
        self.network.start.assert_not_called()
        self.assertFalse(self.transport.tls_path.exists())
        (self.root / 'public.pem').write_bytes(b'public-only')
        self.transport.required_roots = (self.root / 'workload',)
        self.start_fake()
        with self.assertRaises(api.ProxyRefused):
            self.transport.launch_plan()
        with self.assertRaises(api.ProxyRefused):
            self.transport.launch_plan(workload_roots=(self.root / 'public.pem',))

    def request(self, **changes):
        args = dict(peer='127.0.0.2', host='api.openai.com', method='POST', path='/v1/responses',
                    headers={'content-type': 'application/json'}, body=b'{}')
        return self.transport.forward(**(args | changes))

    def completion_rows(self, rows):
        return [row for row in rows if row[3] == 'provider request completed']

    def capture_records(self):
        rows = []
        @self.capture_callback
        def record(*row, **kwargs):
            if row[3] == 'provider request completed':
                self.assertFalse(self.transport._mutex._is_owned(), 'completion I/O must release lifecycle mutex')
            rows.append(row)
        self.transport.record = record
        return rows

    def double_persistence_failure(self, entry):
        self.start_fake()
        attempts, rows = [], []
        retry_entered, retry_exited = threading.Event(), threading.Event()
        @self.capture_callback
        def record(*row, **kwargs):
            if row[3] == 'provider request completed':
                attempts.append(row)
                try:
                    if len(attempts) == 3:
                        retry_entered.set()
                    raise OSError('both persistence participants fail')
                finally:
                    if len(attempts) == 3:
                        retry_exited.set()
            rows.append(row)
        self.transport.record = record
        try:
            with self.assertRaises(api.ProxyRefused):
                self.request()
            current = self.transport._operation
            current.thread.join(1)
            current.completion_thread.join(1)
            self.assertFalse(current.thread.is_alive())
            self.assertFalse(current.completion_thread.is_alive())
            self.assertEqual(2, len(attempts), 'worker and helper must both attempt persistence')
            self.assertFalse(current.completion_recorded)
            if entry == 'forward':
                sends = self.upstream.send.call_count
                with self.assertRaises(api.ProxyRefused):
                    self.request()
                self.assertIs(current, self.transport._operation, 'unrecorded completion was replaced')
                self.assertEqual(sends, self.upstream.send.call_count)
            elif entry == 'missing recorder':
                self.transport.record = None
                entered, exited = threading.Event(), threading.Event()
                thread_type = threading.Thread
                def observed(*args, **kwargs):
                    target = kwargs['target']
                    def run():
                        entered.set()
                        try:
                            target()
                        finally:
                            exited.set()
                    kwargs['target'] = run
                    return thread_type(*args, **kwargs)
                with mock.patch.object(api.threading, 'Thread', side_effect=observed):
                    self.assertFalse(self.transport.stop(), 'missing recorder released custody')
                self.assertTrue(entered.is_set())
                self.assertTrue(exited.is_set())
                self.assertFalse(current.completion_thread.is_alive())
                self.assertFalse(current.completion_recorded)
                self.assertEqual(2, len(attempts))
            elif entry == 'expired deadline':
                self.transport.record = lambda *row, **kwargs: rows.append(row)
                with mock.patch.object(api.threading, 'Thread', wraps=threading.Thread) as construct:
                    self.assertFalse(self.transport.stop(deadline=time.monotonic() - 1))
                    construct.assert_not_called()
                self.assertEqual([], self.completion_rows(rows))
                self.assertFalse(current.completion_recorded)
            elif entry == 'retry start failure':
                with mock.patch.object(api.threading.Thread, 'start', side_effect=RuntimeError('retry start failed')):
                    self.assertFalse(self.transport.stop())
                self.assertEqual(2, len(attempts))
                self.assertIsNone(current.completion_thread.ident)
            else:
                self.assertFalse(self.transport.stop(deadline=time.monotonic() + 1),
                                 'unrecorded completion released custody')
                self.assertTrue(retry_entered.wait(1))
                self.assertTrue(retry_exited.wait(1))
                current.completion_thread.join(1)
                self.assertFalse(current.completion_thread.is_alive())
                self.assertEqual(3, len(attempts), 'retry must finish before recorder restoration')
            self.assertFalse(current.cleanup_complete(), 'persistence is part of cleanup')
            self.assertIsNotNone(self.transport._lock_file)
            self.assertTrue(self.transport.tls_path.exists())
            self.network.stop.assert_not_called()
        finally:
            self.transport.record = lambda *row, **kwargs: rows.append(row)
            self.assertTrue(self.transport.stop(), 'tracked persistence retry must permit recovery')
        self.assertTrue(current.completion_recorded)
        self.assertEqual(1, len(self.completion_rows(rows)))
        self.assertTrue(current.cleanup_complete())
        self.assertIsNone(self.transport._lock_file)
        self.network.stop.assert_called_once()

    @requirements('U21C2-R3')
    def test_double_persistence_failure_forward_retains_retry_custody(self):
        self.double_persistence_failure('forward')

    @requirements('U21C2-R3')
    def test_double_persistence_failure_stop_retains_retry_custody(self):
        self.double_persistence_failure('stop')

    @requirements('U21C2-R3')
    def test_contained_transport_requires_completion_recorder(self):
        for recorder in (None, False):
            with self.subTest(recorder=recorder), self.assertRaises(api.ProxyRefused):
                api.ProxyTransport(self.store, self.binding, self.network, self.root / 'unrecorded',
                                   record=recorder)
        self.network.start.assert_not_called()
        self.assertFalse((self.root / 'unrecorded').exists())

    @requirements('U21C2-R3')
    def test_missing_retry_recorder_retains_custody(self):
        self.double_persistence_failure('missing recorder')

    @requirements('U21C2-R3')
    def test_expired_stop_budget_does_not_start_retry_or_release(self):
        self.double_persistence_failure('expired deadline')

    @requirements('U21C2-R3')
    def test_retry_start_failure_retains_custody_and_can_retry(self):
        self.double_persistence_failure('retry start failure')

    @requirements('U21C2-R3')
    def test_durable_append_close_errors_do_not_duplicate_completion(self):
        # Exercise the production owner recorder, including its fallback.
        for destination in ('main', 'fallback'):
            for close_target in ('row', 'lock'):
                with self.subTest(destination=destination, close_target=close_target):
                    directory = self.root / (destination + '-' + close_target)
                    directory.mkdir()
                    owner = object.__new__(container_launch.TrustedRunOwner)
                    owner.token, owner.audit_required = 'synthetic', False
                    owner.record_log = egress_proxy.RecordLog(str(directory))
                    path = owner.record_log.path + ('.refused' if destination == 'fallback' else '')
                    target = path + ('.lock' if close_target == 'lock' else '')
                    opened, faults = {}, []
                    real_open, real_close = os.open, os.close
                    def track_open(path, *args, **kwargs):
                        fd = real_open(path, *args, **kwargs)
                        opened[fd] = os.fspath(path)
                        return fd
                    def close(fd):
                        name = opened.pop(fd, None)
                        real_close(fd)
                        if name == target:
                            faults.append(name)
                            raise OSError('close failed after append')
                    # Each attempt calls the same production owner recorder. A
                    # marked durable error must stop retrying, as complete does.
                    completion_id = 'synthetic-completion-' + destination + '-' + close_target
                    attempts = 0
                    with mock.patch.object(egress_proxy.os, 'open', side_effect=track_open), \
                            mock.patch.object(egress_proxy.os, 'close', side_effect=close):
                        with mock.patch.object(owner.record_log, 'lock') as lock:
                            lock.acquire.return_value = destination == 'main'
                            for _ in range(2):
                                attempts += 1
                                try:
                                    owner.record_attempt('peer', 'host', 'allow', 'provider request completed',
                                                         completion_id=completion_id)
                                except OSError as exc:
                                    if getattr(exc, 'completion_recorded', False) is True:
                                        break
                                else:
                                    break
                    self.assertTrue(faults, 'targeted close fault did not fire')
                    self.assertEqual(1, attempts, 'durable close error triggered a retry write')
                    rows = egress_proxy.read_records(str(directory))
                    self.assertEqual(1, len(rows), 'completion appended more than once')
                    self.assertEqual('allow', rows[0]['decision'])

    @requirements('U21C2-R3')
    def test_complete_row_double_fault_retains_custody_and_reconciles_once(self):
        self.start_fake()
        owner = object.__new__(container_launch.TrustedRunOwner)
        owner.token, owner.audit_required = 'synthetic', False
        for destination in ('main', 'fallback'):
            with self.subTest(destination=destination):
                directory = self.root / destination
                directory.mkdir()
                owner.record_log = egress_proxy.RecordLog(str(directory))
                def record(peer, host, decision, reason, **kwargs):
                    if reason == 'provider request completed':
                        return owner.record_attempt(peer, host, decision, reason, **kwargs)
                self.transport.record = record
                fsyncs, rollbacks = [], []
                row_path = Path(owner.record_log.path + ('.refused' if destination == 'fallback' else ''))
                fsync = os.fsync
                def fail_sync(fd):
                    if row_path.exists() and os.path.samestat(os.fstat(fd), row_path.stat()):
                        fsyncs.append(fd)
                        raise OSError('sync failed')
                    return fsync(fd)
                def fail_rollback(fd, size):
                    rollbacks.append(fd)
                    raise OSError('rollback failed')
                with mock.patch.object(owner.record_log, 'lock') as lock:
                    lock.acquire.return_value = destination == 'main'
                    with mock.patch.object(egress_proxy.os, 'fsync', side_effect=fail_sync), \
                            mock.patch.object(egress_proxy.os, 'ftruncate', side_effect=fail_rollback):
                        with self.assertRaises(api.ProxyRefused):
                            self.request()
                        current = self.transport._operation
                        current.thread.join(1)
                        current.completion_thread.join(1)
                        self.assertFalse(current.thread.is_alive())
                        self.assertFalse(current.completion_thread.is_alive())
                        self.assertFalse(self.transport.stop())
                        self.assertFalse(current.completion_recorded)
                        self.assertIsNotNone(self.transport._lock_file)
                        self.assertTrue(self.transport.tls_path.exists())
                        self.network.stop.assert_not_called()
                        rows = [r for r in egress_proxy.read_records(str(directory))
                                if r['reason'] == 'provider request completed']
                        self.assertEqual(1, len(rows))
                        self.assertTrue(rows[0]['completion_id'])
                        self.assertTrue(fsyncs)
                        self.assertTrue(rollbacks)
                    with mock.patch.object(egress_proxy.os, 'fsync', wraps=os.fsync) as sync:
                        self.assertTrue(self.transport.stop())
                        self.assertTrue(sync.called, 'reconciliation must prove persistence')
                    identity = rows[0]['completion_id']
                    # The persisted identity also survives replacement of the writer.
                    replacement = egress_proxy.RecordLog(str(directory))
                    replacement.write(rows[0], completed=True)
                rows = [r for r in egress_proxy.read_records(str(directory))
                        if r['reason'] == 'provider request completed']
                self.assertEqual(1, len(rows))
                self.assertEqual(identity, rows[0]['completion_id'])
                self.assertTrue(current.completion_recorded)
                self.assertIsNone(self.transport._lock_file)
                if destination == 'main':
                    self.network.stop.reset_mock()
                    self.transport = api.ProxyTransport(self.store, self.binding, self.network,
                        self.root / 'private', policy=self.policy, credential=self.credential,
                        upstream_factory=lambda: self.upstream, record=mock.Mock())
                    self.addCleanup(self.transport.stop)
                    self.start_fake()

    @requirements('U21C2-R3')
    def test_stop_expiry_during_cleanup_keeps_custody(self):
        for stage in ('retry publication', 'network', 'tls', 'before_unlock'):
            with self.subTest(stage=stage):
                self.transport = api.ProxyTransport(self.store, self.binding, self.network,
                    self.root / stage, policy=self.policy, credential=self.credential,
                    upstream_factory=lambda: self.upstream, record=mock.Mock())
                self.addCleanup(self.transport.stop)
                self.network.stop.reset_mock()
                self.network.stop.side_effect = None
                self.start_fake()
                clock = [time.monotonic()]
                deadline = clock[0] + 10
                def expire(*args):
                    clock[0] = deadline + 1
                    return True
                before = mock.Mock(side_effect=expire if stage == 'before_unlock' else None)
                with mock.patch.object(api.time, 'monotonic', side_effect=lambda: clock[0]), \
                        mock.patch.object(type(self.network), 'before_unlock', before, create=True), \
                        mock.patch.object(api.shutil, 'rmtree', wraps=api.shutil.rmtree) as delete:
                    if stage == 'retry publication':
                        self.transport._operation = mock.Mock()
                        self.transport._operation.retry_completion.side_effect = expire
                        self.transport._operation.thread.ident = None
                        self.transport._operation.thread.is_alive.return_value = False
                        self.transport._operation.completion_thread = None
                        self.transport._operation.cleanup_complete.return_value = True
                    if stage == 'network':
                        self.network.stop.side_effect = expire
                    if stage == 'tls':
                        def remove(path):
                            delete._mock_wraps(path)
                            expire()
                        delete.side_effect = remove
                    self.assertFalse(self.transport.stop(deadline=deadline))
                    self.assertIsNotNone(self.transport._lock_file)
                    if stage in ('retry publication', 'network'):
                        delete.assert_not_called()
                    if stage != 'before_unlock':
                        before.assert_not_called()
                self.transport._operation = None
                self.network.stop.side_effect = None
                self.assertTrue(self.transport.stop())
                self.network.stop.reset_mock()

    @requirements('U21C2-R3')
    def test_upstream_closer_startup_failure_can_recover(self):
        for stage in ('construction', 'start'):
            with self.subTest(stage=stage):
                upstream = api.VerifiedUpstream()
                connection, sock = mock.Mock(), mock.Mock()
                upstream.connection, upstream._socket = connection, sock
                target = mock.patch.object(api.threading, 'Thread', side_effect=RuntimeError('construction')) \
                    if stage == 'construction' else mock.patch.object(
                        api.threading.Thread, 'start', side_effect=RuntimeError('start'))
                with target:
                    self.assertFalse(upstream.close())
                    self.assertFalse(upstream._closing)
                    self.assertFalse(upstream._closed.is_set())
                    connection.close.assert_not_called()
                self.assertTrue(upstream.close())
                connection.close.assert_called_once()
                sock.close.assert_called_once()

    @requirements('U21C2-R3')
    def test_partial_forward_startup_refuses_and_cleans_safely(self):
        self.start_fake()
        thread_type = threading.Thread
        for phase in ('helper construction', 'helper start', 'worker start'):
            with self.subTest(phase=phase):
                made = []
                def construct(*args, **kwargs):
                    name = kwargs.get('name')
                    if phase == 'helper construction' and name == 'trusted-login-complete':
                        raise RuntimeError('helper construction failed')
                    pending = thread_type(*args, **kwargs)
                    made.append(pending)
                    if ((phase == 'helper start' and name == 'trusted-login-complete')
                            or (phase == 'worker start' and name == 'trusted-login-forward')):
                        pending.start = mock.Mock(side_effect=RuntimeError('thread start failed'))
                    return pending
                with mock.patch.object(api.threading, 'Thread', side_effect=construct):
                    with self.assertRaises(api.ProxyRefused):
                        self.request()
                    self.assertTrue(self.transport.stop())
                for pending in made:
                    self.assertFalse(pending.is_alive())
                self.upstream.send.assert_not_called()
                if phase != 'worker start':
                    self.transport = api.ProxyTransport(self.store, self.binding, self.network,
                        self.root / 'private', policy=self.policy, credential=self.credential,
                        upstream_factory=lambda: self.upstream, record=mock.Mock())
                    self.addCleanup(self.transport.stop)
                    self.start_fake()

    @requirements('U21C2-R3')
    def test_existing_schedule_detects_swallowed_callback_assertion(self):
        # This existing schedule expects refusal and no send. A failing verify
        # assertion also causes refusal, so all its old public assertions pass.
        original_wait = threading.Event.wait
        for capture in (False, True):
            with self.subTest(capture=capture):
                case = TransportTests('test_caller_final_completion_before_sent_prevents_late_admission')
                def wait(event, timeout=None):
                    if threading.current_thread().name == 'trusted-login-forward':
                        return False  # inject failure of the existing verify release assertion
                    return original_wait(event, timeout)
                result = unittest.TestResult()
                with mock.patch.object(threading.Event, 'wait', wait):
                    if capture:
                        case.run(result)
                    else:
                        with mock.patch.object(case, 'capture_callback', side_effect=lambda callback: callback):
                            case.run(result)
                self.assertEqual([], result.errors)
                if capture:
                    self.assertEqual(1, len(result.failures))
                    self.assertIn('mocked callback assertion failed', result.failures[0][1])
                else:
                    self.assertTrue(result.wasSuccessful(), result.failures)

    @requirements('U21C2-R3')
    def test_ordinary_handler_burst_records_every_attempt(self):
        proxy = egress_proxy.EgressProxy.__new__(egress_proxy.EgressProxy)
        proxy.log = egress_proxy.RecordLog(str(self.root))
        proxy.slots = threading.BoundedSemaphore(24)
        proxy.policy_path, proxy.ports = 'synthetic', frozenset({443})
        proxy.resolve = lambda *_: ['203.0.113.1']
        proxy.address_allowed = lambda _: True
        proxy.connect_timeout = 1
        saturated = egress_proxy.EgressProxy.__new__(egress_proxy.EgressProxy)
        saturated.log, saturated.slots = proxy.log, threading.BoundedSemaphore(1)
        saturated.slots.acquire()
        gate = threading.Barrier(24)
        connections, handlers = [], []
        for index in range(24):
            conn = mock.Mock()
            conn.recv.side_effect = [b'CONNECT ' +
                (b'api.openai.com' if index < 8 else b'denied.invalid') + b':443 HTTP/1.1\r\n\r\n', b'']
            connections.append(conn)
            target = saturated if index >= 16 else proxy
            def handle(target=target, conn=conn, index=index):
                gate.wait(5)
                target._handle(conn, f'127.0.0.{index + 2}')
            handlers.append(threading.Thread(target=handle))
        policy = {'runs': [{'run': 'fixture', 'subnets': ['127.0.0.0/8'], 'allow': ['api.openai.com']}]}
        with mock.patch.object(egress_proxy.os, 'fsync', return_value=None), \
                mock.patch.object(egress_proxy, 'load_policy', return_value=policy), \
                mock.patch.object(egress_proxy, '_pipe'), \
                mock.patch.object(egress_proxy.socket, 'create_connection'), \
                mock.patch.object(egress_proxy.sys, 'stderr', new_callable=io.StringIO) as stderr:
            for handler in handlers:
                handler.start()
            end = time.monotonic() + 5
            for handler in handlers:
                handler.join(max(0, end - time.monotonic()))
            self.assertTrue(all(not handler.is_alive() for handler in handlers))
            rows = egress_proxy.read_records(str(self.root))
            self.assertEqual(24, len(rows), stderr.getvalue())
            self.assertEqual({f'127.0.0.{i + 2}' for i in range(24)}, {r['client'] for r in rows})
            for conn in connections[:8]:
                self.assertIn(b'200 Connection established', conn.sendall.call_args.args[0])
            for conn in connections[8:16]:
                self.assertIn(b'403 Forbidden', conn.sendall.call_args.args[0])
            self.assertEqual(8, sum(r.get('reason') == 'too many connections' for r in rows))

    @requirements('U21C2-R3')
    def test_saturated_record_helpers_attempt_independent_fallback(self):
        proxy = egress_proxy.EgressProxy.__new__(egress_proxy.EgressProxy)
        proxy.log = egress_proxy.RecordLog(str(self.root))
        self.assertTrue(proxy.log._handler_slots.acquire(blocking=False))
        self.assertTrue(proxy.log._handler_slots.acquire(blocking=False))
        try:
            self.assertFalse(proxy._record('run', 'peer', 'host', 443, 'deny', 'fixture'))
            self.assertEqual(['peer'], [r['client'] for r in egress_proxy.read_records(str(self.root))])
            self.assertTrue(Path(proxy.log.path + '.refused').exists())
        finally:
            proxy.log._handler_slots.release()
            proxy.log._handler_slots.release()

    @requirements('U21C2-R3')
    def test_waiting_record_admission_uses_released_main_slot(self):
        log = egress_proxy.RecordLog(str(self.root))
        slots = log._handler_slots
        slots.acquire()
        slots.acquire()
        waiting, returned = threading.Event(), threading.Event()
        errors = []
        def acquire(*args, **kwargs):
            waiting.set()
            return slots.acquire(*args, **kwargs)
        admission = mock.Mock()
        admission.acquire.side_effect = acquire
        admission.release.side_effect = slots.release
        def record():
            try:
                log.write({'run': 'waiting'}, deadline=time.monotonic() + 5)
            except Exception as exc:
                errors.append(exc)
            finally:
                returned.set()
        with mock.patch.object(log, '_handler_slots', admission):
            caller = threading.Thread(target=record)
            caller.start()
            try:
                self.assertTrue(waiting.wait(2))
                admission.acquire.assert_called_once_with(timeout=mock.ANY)
                self.assertGreater(admission.acquire.call_args.kwargs['timeout'], 0)
                self.assertFalse(returned.is_set(), 'caller must wait while both slots are held')
                slots.release()  # release before expiry, allowing ordinary main persistence
                self.assertTrue(returned.wait(3))
                self.assertEqual([], errors)
                self.assertEqual(['waiting'], [r['run'] for r in egress_proxy.read_records(str(self.root))])
                self.assertFalse(Path(log.path + '.refused').exists())
            finally:
                slots.release()
                caller.join(6)
                self.assertFalse(caller.is_alive())

    @requirements('U21C2-R3')
    def test_zero_byte_failure_failed_truncate_peer_append_recovers(self):
        for zero_return in (False, True):
            with self.subTest(zero_return=zero_return):
                directory = self.root / f'zero-{zero_return}'
                directory.mkdir()
                log = egress_proxy.RecordLog(str(directory))
                log.write({'run': 'prefix'})
                with mock.patch.object(egress_proxy.os, 'write',
                        **({'return_value': 0} if zero_return else {'side_effect': OSError('zero bytes')})), \
                        mock.patch.object(egress_proxy.os, 'ftruncate', side_effect=OSError('truncate failed')):
                    with self.assertRaises(OSError):
                        log.write({'run': 'failed', 'completion_id': 'zero-failed'})
                egress_proxy.RecordLog(str(directory)).write({'run': 'peer'})
                log.write({'run': 'recovered', 'completion_id': 'zero-failed'})
                self.assertFalse(log._uncertain)
                self.assertEqual(['prefix', 'peer', 'recovered'],
                    [r['run'] for r in egress_proxy.read_records(str(directory))])

    @requirements('U21C2-R3')
    def test_append_fstat_failure_closes_descriptor(self):
        log = egress_proxy.RecordLog(str(self.root))
        real_open = os.open
        with mock.patch.object(egress_proxy.os, 'open', wraps=os.open) as opened, \
                mock.patch.object(egress_proxy.os, 'close', wraps=os.close) as closed, \
                mock.patch.object(egress_proxy.os, 'fstat', side_effect=OSError('inspection failed')):
            # Capture the real descriptor so even a red implementation is cleaned up.
            descriptors = []
            def track_open(*args, **kwargs):
                fd = real_open(*args, **kwargs)
                descriptors.append(fd)
                return fd
            opened.side_effect = track_open
            try:
                with self.assertRaisesRegex(OSError, 'inspection failed'):
                    log._append(log.path, b'{"run": "fixture"}\n')
                self.assertEqual(1, len(descriptors))
                closed.assert_called_once_with(descriptors[0])
            finally:
                for fd in descriptors:
                    try:
                        os.close(fd)
                    except OSError:
                        pass

    @requirements('U21C2-R3')
    def test_completion_waiter_occupies_shared_fallback_slot(self):
        log = egress_proxy.RecordLog(str(self.root))
        entered = threading.Event()
        errors = []
        acquire = log._acquire_flock
        def completion_wait(fd, deadline):
            # The ID-bearing fallback takes the real, held completion flock first.
            entered.set()
            return acquire(fd, deadline)
        def fallback():
            try:
                log.write_refusal({'completion_id': 'waiting'}, deadline=time.monotonic() + 5)
            except Exception as exc:
                errors.append(exc)
        with open(log.path + '.completion.lock', 'w') as completion_lock, \
                mock.patch.object(log, '_acquire_flock', side_effect=completion_wait), \
                mock.patch.object(egress_proxy.sys, 'stderr', new_callable=io.StringIO) as stderr:
            fcntl.flock(completion_lock, fcntl.LOCK_EX)
            caller = threading.Thread(target=fallback)
            caller.start()
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaisesRegex(TimeoutError, 'refusal worker deadline expired'):
                    log.write_refusal({'client': 'idless'}, deadline=time.monotonic() + .05)
                self.assertIn('idless', stderr.getvalue())
                self.assertEqual([], egress_proxy.read_records(str(self.root)))
            finally:
                fcntl.flock(completion_lock, fcntl.LOCK_UN)
                caller.join(6)
                self.assertFalse(caller.is_alive())
            self.assertEqual([], errors)
            self.assertEqual(['waiting'], [r['completion_id'] for r in egress_proxy.read_records(str(self.root))])

    @requirements('U21C2-R3')
    def test_failed_rollback_proof_or_truncate_recovers_after_peer_change(self):
        for truncate_fails in (False, True):
            for rotate in (False, True):
                with self.subTest(truncate_fails=truncate_fails, rotate=rotate):
                    directory = self.root / f'uncertain-{truncate_fails}-{rotate}'
                    directory.mkdir()
                    log = egress_proxy.RecordLog(str(directory), 1024)
                    log.write({'run': 'prefix', 'padding': 'x' * 300})
                    row = {'completion_id': 'recover', 'run': 'failed'}
                    truncate = os.ftruncate
                    row_path = Path(log.path)
                    fsync = os.fsync
                    def fail_sync(fd):
                        if row_path.exists() and os.path.samestat(os.fstat(fd), row_path.stat()):
                            raise OSError('proof failed')
                        return fsync(fd)
                    with mock.patch.object(egress_proxy.os, 'fsync', side_effect=fail_sync), \
                            mock.patch.object(egress_proxy.os, 'ftruncate',
                                side_effect=OSError('truncate failed') if truncate_fails else truncate):
                        with self.assertRaises(OSError):
                            log.write(row)
                    self.assertTrue(log._uncertain)
                    peer = egress_proxy.RecordLog(str(directory), 1024)
                    peer.write({'run': 'peer', 'padding': 'x' * (800 if rotate else 10)})
                    log.write(row)
                    self.assertFalse(log._uncertain)
                    self.assertEqual(1, sum(r.get('completion_id') == 'recover'
                        for r in egress_proxy.read_records(str(directory))))

    @requirements('U21C2-R3')
    def test_stalled_direct_write_is_bounded_and_handlers_remain_bounded(self):
        proxy = egress_proxy.EgressProxy.__new__(egress_proxy.EgressProxy)
        proxy.log = egress_proxy.RecordLog(str(self.root))
        entered, release, returned = threading.Event(), threading.Event(), threading.Event()
        owner = object.__new__(container_launch.TrustedRunOwner)
        owner.token, owner.audit_required, owner.record_log = 'synthetic', False, proxy.log
        errors = []
        fsync = os.fsync
        row_path = Path(proxy.log.path)
        def stall(fd):
            if threading.current_thread().name in ('direct-write', 'egress-record-direct-write') \
                    and row_path.exists() and os.path.samestat(os.fstat(fd), row_path.stat()):
                entered.set()
                release.wait(10)
            return fsync(fd)
        def direct():
            try:
                owner.record_attempt('direct', 'host', 'allow', 'provider request completed',
                                     completion_id='direct-stall')
            except OSError as exc:
                errors.append(exc)
            finally:
                returned.set()
        with mock.patch.object(egress_proxy.os, 'fsync', side_effect=stall), \
                mock.patch.object(egress_proxy.sys, 'stderr', new_callable=io.StringIO):
            caller = threading.Thread(target=direct, name='direct-write')
            caller.start()
            try:
                self.assertTrue(entered.wait(3))
                self.assertTrue(returned.wait(4), 'direct write waited indefinitely for fsync')
                self.assertIsInstance(errors[0], TimeoutError)
                handler = threading.Thread(target=lambda: proxy._record('run', 'peer', 'host', 443, 'deny', 'fixture'))
                handler.start()
                handler.join(4)
                self.assertFalse(handler.is_alive(), 'handler waited indefinitely behind direct write')
                self.assertTrue(owner.audit_required)
                self.assertEqual(['peer'], [r.get('client') for r in
                    egress_proxy.read_records(str(self.root)) if r.get('client') == 'peer'])
                self.assertTrue(Path(proxy.log.path + '.refused').exists())
            finally:
                release.set()
                caller.join(3)
        proxy.log.write({'completion_id': 'direct-stall'}, completed=True)
        self.assertEqual(1, sum(r.get('completion_id') == 'direct-stall'
            for r in egress_proxy.read_records(str(self.root))))

    @requirements('U21C2-R3')
    def test_rollback_then_peer_append_or_rotation_recovers(self):
        for rotate in (False, True):
            with self.subTest(rotate=rotate):
                directory = self.root / str(rotate)
                directory.mkdir()
                log = egress_proxy.RecordLog(str(directory), 1024)
                row = {'completion_id': 'recover', 'run': 'failed'}
                fsync = os.fsync
                failed = []
                def fail_once(fd):
                    if not failed:
                        failed.append(True)
                        raise OSError('synthetic first fsync failure')
                    return fsync(fd)
                with mock.patch.object(egress_proxy.os, 'fsync', side_effect=fail_once):
                    with self.assertRaises(OSError):
                        log.write(row)
                peer = egress_proxy.RecordLog(str(directory), 1024)
                peer.write({'run': 'peer', 'padding': 'x' * (900 if rotate else 10)})
                if rotate:
                    peer.write({'run': 'rotator', 'padding': 'x' * 900})
                log.write(row)
                self.assertEqual(1, sum(r.get('completion_id') == 'recover'
                                       for r in egress_proxy.read_records(str(directory))))

    @requirements('U21C2-R3')
    def test_direct_refusal_is_bounded_during_stalled_fsync_and_recovers(self):
        log = egress_proxy.RecordLog(str(self.root))
        entered, release, returned = threading.Event(), threading.Event(), threading.Event()
        errors = []
        fsync = os.fsync
        def stall(fd):
            entered.set()
            release.wait(3)
            return fsync(fd)
        def attempt():
            try:
                log.write_refusal({'completion_id': 'stalled-fallback'}, completed=True)
            except OSError as exc:
                errors.append(exc)
            finally:
                returned.set()
        with mock.patch.object(egress_proxy.os, 'fsync', side_effect=stall), \
                mock.patch.object(egress_proxy.sys, 'stderr', new_callable=io.StringIO) as stderr:
            caller = threading.Thread(target=attempt)
            caller.start()
            self.assertTrue(entered.wait(1))
            try:
                self.assertTrue(returned.wait(2), 'direct fallback waited for fsync')
                self.assertEqual(1, len(errors))
                self.assertIsInstance(errors[0], TimeoutError)
                self.assertIn('stalled-fallback', stderr.getvalue())
            finally:
                release.set()
                caller.join(2)
        log.write_refusal({'completion_id': 'stalled-fallback'}, completed=True)
        self.assertEqual(1, len(egress_proxy.read_records(str(self.root))))

    @requirements('U21C2-R3')
    def test_busy_completion_flock_has_one_bounded_fallback(self):
        log = egress_proxy.RecordLog(str(self.root))
        fd = os.open(log.path + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            start = time.monotonic()
            with self.assertRaises(TimeoutError) as caught:
                log.write({'completion_id': 'busy'}, deadline=start + .04, completed=True)
            self.assertTrue(caught.exception.completion_recorded)
            self.assertLess(time.monotonic() - start, 2)
        finally:
            os.close(fd)
        self.assertEqual(['busy'], [r.get('completion_id') for r in egress_proxy.read_records(str(self.root))])

    @requirements('U21C2-R3')
    def test_fallback_is_independent_of_main_writer_and_all_locks_expire(self):
        log = egress_proxy.RecordLog(str(self.root))
        held, release = threading.Event(), threading.Event()
        def hold():
            with log._writer:
                held.set()
                release.wait(3)
        holder = threading.Thread(target=hold)
        holder.start()
        self.assertTrue(held.wait(1))
        try:
            start = time.monotonic()
            with self.assertRaises(TimeoutError):
                log.write({'run': 'main-mutex'}, deadline=start + .04)
            self.assertLess(time.monotonic() - start, 2)
            self.assertEqual(['main-mutex'], [r['run'] for r in egress_proxy.read_records(str(self.root))])
        finally:
            release.set()
            holder.join(1)
        for suffix in ('.refused', '.completion'):
            with self.subTest(lock=suffix):
                fd = os.open(log.path + suffix + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                    start = time.monotonic()
                    with mock.patch.object(egress_proxy.sys, 'stderr', new_callable=io.StringIO) as stderr:
                        with self.assertRaises(TimeoutError):
                            log.write_refusal({'completion_id': suffix}, completed=True)
                        self.assertIn(suffix, stderr.getvalue())
                    self.assertLess(time.monotonic() - start, 2)
                finally:
                    os.close(fd)
        # Saturation is temporary: all helpers/locks permit new work afterward.
        log.write({'completion_id': 'after-saturation'})
        self.assertEqual(1, sum(r.get('completion_id') == 'after-saturation'
                               for r in egress_proxy.read_records(str(self.root))))

    @requirements('U21C2-R3')
    def test_idless_proxy_timeout_does_not_repeat_internal_fallback(self):
        proxy = egress_proxy.EgressProxy.__new__(egress_proxy.EgressProxy)
        proxy.log = egress_proxy.RecordLog(str(self.root))
        with mock.patch.object(proxy.log, 'lock') as lock:
            lock.acquire.return_value = False
            self.assertFalse(proxy._record('run', 'peer', 'host', 443, 'deny', 'fixture'))
        self.assertEqual(1, len(egress_proxy.read_records(str(self.root))))

    @requirements('U21C2-R3')
    def test_concurrent_instances_deduplicate_across_destinations(self):
        for mixed in (False, True):
            with self.subTest(mixed=mixed):
                directory = self.root / str(mixed)
                directory.mkdir()
                gate = threading.Barrier(2)
                errors = []
                def run(index):
                    try:
                        log = egress_proxy.RecordLog(str(directory))
                        append = log._append
                        def slow_append(*args):
                            time.sleep(.02)  # expose lookup/insert gap in independent writers
                            return append(*args)
                        log._append = slow_append
                        gate.wait(1)
                        method = log.write_refusal if mixed and index else log.write
                        method({'completion_id': 'shared'}, completed=True)
                    except Exception as exc:
                        errors.append(exc)
                threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(2)
                    self.assertFalse(thread.is_alive())
                self.assertEqual([], errors)
                self.assertEqual(1, len(egress_proxy.read_records(str(directory))))

    @requirements('U21C2-R3')
    def test_two_processes_deduplicate_completion_id(self):
        for mixed in (False, True):
            with self.subTest(mixed=mixed):
                directory = self.root / ('process-' + str(mixed))
                directory.mkdir()
                read, write = os.pipe()
                children = []
                try:
                    for index in range(2):
                        pid = os.fork()
                        if pid == 0:
                            os.close(write)
                            os.read(read, 1)
                            try:
                                log = egress_proxy.RecordLog(str(directory))
                                append = log._append
                                def slow_append(*args):
                                    time.sleep(.02)
                                    return append(*args)
                                log._append = slow_append
                                method = log.write_refusal if mixed and index else log.write
                                method({'completion_id': 'process-shared'}, completed=True)
                            except Exception:
                                os._exit(1)
                            os._exit(0)
                        children.append(pid)
                    os.write(write, b'xx')
                finally:
                    os.close(read)
                    os.close(write)
                    statuses = []
                    deadline = time.monotonic() + 5
                    for pid in children:
                        while True:
                            reaped, status = os.waitpid(pid, os.WNOHANG)
                            if reaped:
                                statuses.append(status)
                                break
                            if time.monotonic() >= deadline:
                                os.kill(pid, signal.SIGKILL)
                                statuses.append(os.waitpid(pid, 0)[1])
                                break
                            time.sleep(.01)
                self.assertEqual([0, 0], statuses)
                self.assertEqual(1, len(egress_proxy.read_records(str(directory))))

    @requirements('U21C2-R3')
    def test_stalled_fsync_never_stalls_competing_proxy_handlers(self):
        proxy = egress_proxy.EgressProxy.__new__(egress_proxy.EgressProxy)
        proxy.log = egress_proxy.RecordLog(str(self.root))
        proxy.slots = threading.BoundedSemaphore(20)
        proxy.policy_path = 'synthetic-policy'
        proxy.ports = frozenset({443})
        proxy.resolve = lambda *_: ['203.0.113.1']
        proxy.address_allowed = lambda _: True
        entered, release = threading.Event(), threading.Event()
        fsync = os.fsync
        row_path = Path(proxy.log.path)
        def stall(fd):
            if threading.current_thread().name == 'egress-record-stalled-record' \
                    and row_path.exists() and os.path.samestat(os.fstat(fd), row_path.stat()):
                entered.set()
                release.wait(10)
            return fsync(fd)
        def hold_writer():
            try:
                proxy.log.write({'run': 'stalled'})
            except TimeoutError:
                pass  # direct callers now have the same bounded wait

        connections = []
        def connection(allowed):
            conn = mock.Mock()
            host = 'api.openai.com' if allowed else 'denied.invalid'
            conn.recv.side_effect = [f'CONNECT {host}:443 HTTP/1.1\r\n\r\n'.encode(), b'']
            connections.append(conn)
            return conn
        policy = {'runs': [{'run': 'fixture', 'subnets': ['127.0.0.0/8'], 'allow': ['api.openai.com']}]}
        with mock.patch.object(egress_proxy.os, 'fsync', side_effect=stall), \
                mock.patch.object(egress_proxy, 'load_policy', return_value=policy), \
                mock.patch.object(egress_proxy.sys, 'stderr', new_callable=io.StringIO) as stderr, \
                mock.patch.object(egress_proxy.socket, 'create_connection') as connect:
            holder = threading.Thread(target=hold_writer, name='stalled-record')
            holder.start()
            self.assertTrue(entered.wait(1))
            handlers = [threading.Thread(target=proxy._handle, args=(connection(i % 2 == 0), f'127.0.0.{i + 2}'))
                        for i in range(12)]
            # A separate saturated proxy shares the stalled log and uses the real refusal entry.
            saturated = egress_proxy.EgressProxy.__new__(egress_proxy.EgressProxy)
            saturated.log, saturated.slots = proxy.log, threading.BoundedSemaphore(1)
            saturated.slots.acquire()
            handlers += [threading.Thread(target=saturated._handle, args=(connection(False), f'127.0.0.{i + 20}'))
                         for i in range(8)]
            start = time.monotonic()
            try:
                for handler in handlers:
                    handler.start()
                for handler in handlers:
                    handler.join(max(0, start + 4 - time.monotonic()))
                self.assertTrue(all(not h.is_alive() for h in handlers), 'handler stalled behind fsync')
                self.assertLess(time.monotonic() - start, 4)
                connect.assert_not_called()
                evidence = egress_proxy.read_records(str(self.root))
                evidence += [json.loads(line) for line in stderr.getvalue().splitlines()]
                self.assertGreaterEqual(len(evidence), len(handlers))
                self.assertTrue({f'127.0.0.{i}' for i in [*range(2, 14), *range(20, 28)]}
                                <= {r.get('client') for r in evidence})
                self.assertEqual(8, sum(r.get('reason') == 'too many connections' or
                    r.get('original_reason') == 'too many connections' for r in evidence))
                self.assertTrue(all(c.sendall.called for c in connections))
            finally:
                release.set()
                holder.join(2)
                for handler in handlers:
                    handler.join(2)

    @requirements('U21C2-R3')
    def test_short_audit_write_keeps_the_complete_json_row(self):
        log = egress_proxy.RecordLog(str(self.root))
        write = os.write
        def short_write(fd, data):
            return write(fd, data[:7])
        with mock.patch.object(egress_proxy.os, 'write', side_effect=short_write):
            log.write({'run': 'short', 'reason': 'complete this record'})
        rows = egress_proxy.read_records(str(self.root))
        self.assertEqual([{'run': 'short', 'reason': 'complete this record'}], rows)
        self.assertEqual(Path(log.path).stat().st_size, log.size)

    @requirements('U21C2-R3')
    def test_zero_audit_write_refuses_instead_of_claiming_success(self):
        log = egress_proxy.RecordLog(str(self.root))
        with mock.patch.object(egress_proxy.os, 'write', return_value=0):
            with self.assertRaises(OSError):
                log.write({'run': 'zero'})

    @requirements('U21C2-R3')
    def test_failed_short_write_does_not_corrupt_the_next_record(self):
        log = egress_proxy.RecordLog(str(self.root))
        log.write({'run': 'before'})
        write = os.write
        def prefix_then_fail(fd, data):
            if write_prefix:
                write_prefix.pop()
                return write(fd, data[:7])
            raise OSError('synthetic disk failure after a prefix')
        write_prefix = [True]
        with mock.patch.object(egress_proxy.os, 'write', side_effect=prefix_then_fail):
            with self.assertRaises(OSError):
                log.write({'run': 'failed'})
        log.write({'run': 'after'})
        self.assertEqual([{'run': 'before'}, {'run': 'after'}], egress_proxy.read_records(str(self.root)))

    @requirements('U21C2-R3')
    def test_completion_oserror_retains_refusal_row_and_marks_owner(self):
        self.start_fake()
        owner = container_launch.TrustedRunOwner.__new__(container_launch.TrustedRunOwner)
        owner.token, owner.audit_required = 'run', False
        owner.record_log = egress_proxy.RecordLog(str(self.root))
        self.transport.record = owner.record_attempt
        write = owner.record_log.write
        def unsafe_completion(row, **kwargs):
            if kwargs.get('completed'):
                Path(owner.record_log.path).unlink()
                Path(owner.record_log.path).symlink_to(self.root / 'untouched')
            return write(row, **kwargs)
        with mock.patch.object(owner.record_log, 'write', side_effect=unsafe_completion):
            with self.assertRaises(api.ProxyRefused):
                self.request()
        self.assertTrue(owner.audit_required)
        refused = json.loads(Path(owner.record_log.path + '.refused').read_text())
        self.assertEqual('run', refused['run'])
        self.assertEqual('allow', refused['decision'])
        self.assertEqual('provider request completed', refused['reason'])
        self.assertTrue(refused['audit_required'])
        self.assertFalse((self.root / 'untouched').exists())

    @requirements('U21C2-R3')
    def test_send_timeout_still_records_completion_under_lifecycle_mutex(self):
        self.start_fake()
        rows = self.capture_records()
        self.upstream.send.side_effect = TimeoutError('synthetic upstream timeout')
        with self.assertRaises(api.ProxyRefused):
            self.request()
        self.assertEqual(1, len(self.completion_rows(rows)))
        self.assertEqual('error', self.completion_rows(rows)[0][2])

    @requirements('U21C2-R3')
    def test_non_2xx_still_records_completion_under_lifecycle_mutex(self):
        self.start_fake()
        rows = self.capture_records()
        self.upstream.send.return_value = api.ProxyResponse(503, b'{}')
        with self.assertRaises(api.ProxyRefused):
            self.request()
        self.assertEqual(1, len(self.completion_rows(rows)))
        self.assertEqual('error', self.completion_rows(rows)[0][2])

    def blocked_send_outcome(self, retire):
        self.start_fake()
        rows = self.capture_records()
        entered, release = threading.Event(), threading.Event()
        results = []
        @self.capture_callback
        def send(**kwargs):
            entered.set()
            self.assertTrue(release.wait(3), "send/recorder release timed out")
            return api.ProxyResponse(200, b'{}')
        self.upstream.send.side_effect = send
        self.upstream.close.side_effect = release.set if retire else None
        def request():
            try:
                self.request()
                results.append('allowed')
            except api.ProxyRefused:
                results.append('refused')
        with mock.patch.object(api, 'FORWARD_TIMEOUT_SECONDS', .15 if not retire else 2):
            worker = threading.Thread(target=request)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                if retire:
                    self.assertTrue(self.transport.stop())
                worker.join(1)
                self.assertFalse(worker.is_alive())
                self.assertEqual(['refused'], results)
                helper = getattr(self.transport._operation, 'completion_thread', None)
                if helper is not None:
                    helper.join(1)
                    self.assertFalse(helper.is_alive())
                self.assertEqual(1, len(self.completion_rows(rows)))
                self.assertEqual('error', self.completion_rows(rows)[0][2])
                operation = self.transport._operation
                if not retire:
                    self.assertTrue(operation.thread.is_alive(), 'caller recorded while worker pending')
                release.set()
                operation.thread.join(1)
                self.assertFalse(operation.thread.is_alive())
                self.assertEqual(1, len(self.completion_rows(rows)))
            finally:
                release.set()
                worker.join(3)

    @requirements('U21C2-R3')
    def test_deadline_cancel_after_send_still_records_completion(self):
        self.blocked_send_outcome(retire=False)

    @requirements('U21C2-R3')
    def test_retirement_racing_inflight_send_keeps_completion(self):
        self.blocked_send_outcome(retire=True)

    @requirements('U21C2-R4')
    def test_retirement_before_send_admission_prevents_send(self):
        self.start_fake()
        verifying, release_verify, retiring, release_stop = (threading.Event() for _ in range(4))
        results = []
        @self.capture_callback
        def verify(host):
            verifying.set()
            self.assertTrue(release_verify.wait(2))
            return True
        @self.capture_callback
        def pause_stop(timeout):
            retiring.set()  # stop has published retirement, before operation.cancel
            self.assertTrue(release_stop.wait(2))
            return True
        def request():
            try:
                self.request()
                results.append('allowed')
            except api.ProxyRefused:
                results.append('refused')
        self.upstream.verify.side_effect = verify
        worker = threading.Thread(target=request)
        stopper = threading.Thread(target=self.transport.stop)
        with mock.patch.object(self.transport._start_done, 'wait', side_effect=pause_stop):
            worker.start()
            try:
                self.assertTrue(verifying.wait(1))
                stopper.start()
                self.assertTrue(retiring.wait(1))
                release_verify.set()
                worker.join(1)
                self.assertFalse(worker.is_alive())
                self.assertEqual(['refused'], results)
                self.upstream.send.assert_not_called()
            finally:
                release_verify.set()
                release_stop.set()
                worker.join(3)
                if stopper.ident is not None:
                    stopper.join(3)

    @requirements('U21C2-R4')
    def test_direct_owner_retirement_uses_the_send_admission_mutex(self):
        entered, finished = threading.Event(), threading.Event()
        def retire():
            entered.set()
            self.transport._retirement.set()  # production owners use this entry too
            finished.set()
        worker = threading.Thread(target=retire)
        try:
            with self.transport._mutex:
                worker.start()
                self.assertTrue(entered.wait(1))
                self.assertFalse(finished.wait(.05), 'retirement bypassed lifecycle admission')
        finally:
            worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertTrue(finished.is_set())

    @requirements('U21C2-R3')
    def test_stop_keeps_completion_before_forward_caller_resumes(self):
        self.start_fake()
        rows = self.capture_records()
        entered, release, caller_paused, resume_caller = (threading.Event() for _ in range(4))
        original = api._Forward
        @self.capture_callback
        def operation(exchange):
            result = original(exchange)
            wait = result.done.wait
            @self.capture_callback
            def paused_wait(timeout):
                complete = wait(timeout)
                caller_paused.set()
                self.assertTrue(resume_caller.wait(3), "caller resume timed out")
                return complete
            result.done.wait = paused_wait
            return result
        @self.capture_callback
        def send(**kwargs):
            entered.set()
            self.assertTrue(release.wait(3), "send/recorder release timed out")
            return api.ProxyResponse(200, b'{}')
        self.upstream.send.side_effect = send
        self.upstream.close.side_effect = release.set
        results = []
        def request():
            try:
                self.request()
                results.append('allowed')
            except api.ProxyRefused:
                results.append('refused')
        worker = threading.Thread(target=request)
        with mock.patch.object(api, '_Forward', side_effect=operation):
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                self.assertTrue(self.transport.stop())
                self.assertTrue(caller_paused.wait(1))
                self.assertEqual(1, len(self.completion_rows(rows)),
                                 'stop must retain evidence before the caller gets CPU again')
            finally:
                release.set()
                resume_caller.set()
                worker.join(3)
                self.assertFalse(worker.is_alive())
                self.assertEqual(['refused'], results)

    @requirements('U21C2-R3')
    def test_failed_rollback_refuses_later_append_including_new_writer(self):
        log = egress_proxy.RecordLog(str(self.root))
        log.write({'run': 'before'})
        write = os.write
        calls = []
        def broken(fd, data):
            if not calls:
                calls.append(True)
                return write(fd, data[:7])
            raise OSError('write failed')
        with mock.patch.object(egress_proxy.os, 'write', side_effect=broken), \
                mock.patch.object(egress_proxy.os, 'ftruncate', side_effect=OSError('rollback failed')):
            with self.assertRaises(OSError):
                log.write({'run': 'broken'})
        prefix = Path(log.path).read_bytes()
        for writer in (log, egress_proxy.RecordLog(str(self.root))):
            with self.assertRaises(OSError):
                writer.write({'run': 'after'})
        self.assertEqual(prefix, Path(log.path).read_bytes())

    @requirements('U21C2-R3', 'U21C2-R4')
    def test_caller_final_completion_before_sent_prevents_late_admission(self):
        self.start_fake()
        original = api._Forward
        for context in ('timeout', 'exception'):
            with self.subTest(context=context):
                verifying, release = threading.Event(), threading.Event()
                attempts = []
                self.upstream.send.reset_mock()
                @self.capture_callback
                def verify(host):
                    verifying.set()
                    self.assertTrue(release.wait(3))
                    return True
                def record(*row, **kwargs):
                    if row[3] == 'provider request completed':
                        attempts.append(row)
                        raise OSError('late worker recorder fails without fallback')
                self.upstream.verify.side_effect = verify
                self.transport.record = record
                @self.capture_callback
                def operation(exchange):
                    current = original(exchange)
                    @self.capture_callback
                    def wait(_):
                        self.assertTrue(verifying.wait(1))
                        self.assertFalse(current.sent)
                        if context == 'exception':
                            raise OSError('caller wait failed before send admission')
                        return False  # force production timeout/cancel branch
                    current.done.wait = wait
                    return current
                with mock.patch.object(api, '_Forward', side_effect=operation):
                    try:
                        with self.assertRaises(api.ProxyRefused):
                            self.request()
                        current = self.transport._operation
                        self.assertFalse(current.sent)
                        cancelled_before_release = current.cancelled.is_set()
                    finally:
                        release.set()
                        current = self.transport._operation
                        current.thread.join(2)
                        helper = getattr(current, 'completion_thread', None)
                        if helper is not None:
                            helper.join(2)
                            self.assertFalse(helper.is_alive())
                self.assertFalse(current.thread.is_alive())
                self.assertTrue(not current.sent or current.completion_recorded,
                                'late worker recorder failure lost the completion after final caller exit')
                self.assertTrue(cancelled_before_release)
                self.upstream.send.assert_not_called()
                self.assertEqual([], attempts, 'cancellation must close late admission')

    @requirements('U21C2-R3')
    def test_stalled_worker_recorder_forced_timeout_respects_caller_deadline(self):
        self.start_fake()
        entered, release = threading.Event(), threading.Event()
        rows, results = [], []
        @self.capture_callback
        def record(*row, **kwargs):
            if row[3] == 'provider request completed':
                entered.set()
                self.assertTrue(release.wait(3))
            rows.append(row)
        self.transport.record = record
        original = api._Forward
        @self.capture_callback
        def operation(exchange):
            current = original(exchange)
            @self.capture_callback
            def timeout(_):
                self.assertTrue(entered.wait(1))
                self.assertTrue(current.successful)
                return False  # directly exercise done.wait() == False, timely branch
            current.done.wait = timeout
            return current
        def request():
            try:
                results.append(self.request())
            except api.ProxyRefused:
                results.append('refused')
        with mock.patch.object(api, '_Forward', side_effect=operation), \
                mock.patch.object(api, 'FORWARD_TIMEOUT_SECONDS', .1):
            caller = threading.Thread(target=request)
            caller.start()
            try:
                self.assertTrue(entered.wait(1))
                caller.join(.5)
                self.assertFalse(caller.is_alive(), 'completion lock exceeded caller deadline')
                self.assertEqual(['refused'], results)
                self.assertFalse(self.transport.stop(deadline=time.monotonic() + .05))
            finally:
                release.set()
                caller.join(2)
                self.transport._operation.thread.join(2)
                helper = getattr(self.transport._operation, 'completion_thread', None)
                if helper is not None:
                    helper.join(2)
                    self.assertFalse(helper.is_alive())
        self.assertEqual(1, len(self.completion_rows(rows)))
        self.assertTrue(self.transport._operation.completion_recorded)

    @requirements('U21C2-R3')
    def test_stalled_caller_recorder_retains_custody_after_worker_exits(self):
        self.start_fake()
        entered, release = threading.Event(), threading.Event()
        rows, attempts, results = [], [], []
        @self.capture_callback
        def record(*row, **kwargs):
            if row[3] == 'provider request completed':
                attempts.append(row)
                if len(attempts) == 1:
                    raise OSError('worker recorder failed without fallback')
                entered.set()
                self.assertTrue(release.wait(3))
            rows.append(row)
        self.transport.record = record
        def request():
            try:
                results.append(self.request())
            except api.ProxyRefused:
                results.append('refused')
        with mock.patch.object(api, 'FORWARD_TIMEOUT_SECONDS', .1):
            caller = threading.Thread(target=request)
            caller.start()
            try:
                self.assertTrue(entered.wait(1))
                caller.join(.5)
                self.assertFalse(caller.is_alive(), 'caller ran the stalled recorder itself')
                self.assertEqual(['refused'], results)
                current = self.transport._operation
                self.assertFalse(current.thread.is_alive())
                self.assertFalse(current.cleanup_complete(), 'helper must retain custody')
                self.assertFalse(self.transport.stop(deadline=time.monotonic() + .05))
                self.assertIsNotNone(self.transport._lock_file)
                sends = self.upstream.send.call_count
                with self.assertRaises(api.ProxyRefused):
                    self.request()
                self.assertEqual(sends, self.upstream.send.call_count)
            finally:
                release.set()
                caller.join(2)
                current = self.transport._operation
                current.thread.join(2)
                helper = getattr(current, 'completion_thread', None)
                if helper is not None:
                    helper.join(2)
                    self.assertFalse(helper.is_alive())
        self.assertEqual(1, len(self.completion_rows(rows)))
        self.assertTrue(current.completion_recorded)
        self.assertTrue(current.cleanup_complete())

    @requirements('U21C2-R3')
    def test_completion_mutex_all_caller_contexts_are_bounded(self):
        self.start_fake()
        original = api._Forward
        for context in ('normal', 'timeout', 'exception'):
            with self.subTest(context=context):
                sent, release = threading.Event(), threading.Event()
                rows, results = [], []
                self.transport.record = lambda *row, **kwargs: rows.append(row)
                @self.capture_callback
                def send(**kwargs):
                    sent.set()
                    self.assertTrue(release.wait(3))
                    return api.ProxyResponse(200, b'{}')
                self.upstream.send.side_effect = send
                @self.capture_callback
                def operation(exchange):
                    current = original(exchange)
                    # The original revision predates this lock; supply the
                    # fixture so that revision still executes the same schedule.
                    if not hasattr(current, 'completion_mutex'):
                        current.completion_mutex = threading.Lock()
                    self.assertTrue(current.completion_mutex.acquire(timeout=1))
                    @self.capture_callback
                    def wait(_):
                        self.assertTrue(sent.wait(1))
                        if context == 'exception':
                            raise OSError('caller wait failed')
                        return context == 'normal'
                    current.done.wait = wait
                    return current
                def request():
                    try:
                        results.append(self.request())
                    except api.ProxyRefused:
                        results.append('refused')
                with mock.patch.object(api, '_Forward', side_effect=operation), \
                        mock.patch.object(api, 'FORWARD_TIMEOUT_SECONDS', .1):
                    caller = threading.Thread(target=request)
                    caller.start()
                    try:
                        self.assertTrue(sent.wait(1))
                        caller.join(.5)
                        self.assertFalse(caller.is_alive(), context + ' waited for completion_mutex')
                        self.assertEqual(['refused'], results)
                    finally:
                        current = self.transport._operation
                        current.completion_mutex.release()
                        release.set()
                        caller.join(2)
                        current.thread.join(2)
                        helper = getattr(current, 'completion_thread', None)
                        if helper is not None:
                            helper.join(2)
                            self.assertFalse(helper.is_alive())
                self.assertFalse(current.thread.is_alive())
                self.assertEqual(1, len(self.completion_rows(rows)))
                self.assertTrue(current.completion_recorded)

    @requirements('U21C2-R3')
    def test_completion_recorder_raises_once_other_participant_retains_one_row(self):
        self.start_fake()
        rows = []
        attempts = []
        def record(*row, **kwargs):
            if row[3] == 'provider request completed':
                attempts.append(row)
                if len(attempts) == 1:
                    raise OSError('first attempt has no durable fallback')
            rows.append(row)
        self.transport.record = record
        with self.assertRaises(api.ProxyRefused):
            self.request()
        self.assertEqual(2, len(attempts))
        self.assertEqual(1, len(self.completion_rows(rows)))
        self.assertTrue(self.transport._operation.completion_recorded)

    @requirements('U21C2-R3')
    def test_completion_evaluation_raises_still_retains_error_row(self):
        self.start_fake()
        rows = self.capture_records()
        remaining = api._Forward.remaining
        def evaluate(current):
            if current.response is not None:
                raise RuntimeError('evaluation failed')
            return remaining(current)
        with mock.patch.object(api._Forward, 'remaining', evaluate):
            with self.assertRaises(api.ProxyRefused):
                self.request()
        self.assertEqual(1, len(self.completion_rows(rows)))
        self.assertEqual('error', self.completion_rows(rows)[0][2])

    @requirements('U21C2-R3')
    def test_durable_completion_fallback_is_not_duplicated(self):
        self.start_fake()
        owner = container_launch.TrustedRunOwner.__new__(container_launch.TrustedRunOwner)
        owner.token, owner.audit_required = 'run', False
        owner.record_log = egress_proxy.RecordLog(str(self.root))
        self.transport.record = owner.record_attempt
        write = owner.record_log.write
        def fail_completion(row, **kwargs):
            if kwargs.get('completed'):
                raise OSError('main completion failed')
            return write(row, **kwargs)
        with mock.patch.object(owner.record_log, 'write', side_effect=fail_completion):
            with self.assertRaises(api.ProxyRefused):
                self.request()
        rows = egress_proxy.read_records(str(self.root))
        completed = [row for row in rows if row['reason'] == 'provider request completed']
        self.assertEqual(1, len(completed))
        self.assertTrue(completed[0]['audit_required'])
        self.assertTrue(owner.audit_required)
        self.assertTrue(self.transport._operation.completion_recorded)

    @requirements('U21C2-R3')
    def test_recordlog_timeout_completion_fallback_retained_exactly_once(self):
        self.start_fake()
        owner = container_launch.TrustedRunOwner.__new__(container_launch.TrustedRunOwner)
        owner.token, owner.audit_required = 'run', False
        owner.record_log = egress_proxy.RecordLog(str(self.root))
        self.transport.record = owner.record_attempt
        append = owner.record_log._append
        def fail_main(path, line):
            if path == owner.record_log.path and b'provider request completed' in line:
                raise TimeoutError('completion lock timeout')
            return append(path, line)
        with mock.patch.object(owner.record_log, '_append', side_effect=fail_main):
            with self.assertRaises(api.ProxyRefused):
                self.request()
        completed = [row for row in egress_proxy.read_records(str(self.root))
                     if row['reason'] == 'provider request completed']
        self.assertEqual(1, len(completed))
        self.assertTrue(completed[0]['audit_required'])
        self.assertTrue(owner.audit_required)

    @requirements('U21C2-R3')
    def test_failed_main_and_fallback_leave_completion_retryable(self):
        self.start_fake()
        owner = container_launch.TrustedRunOwner.__new__(container_launch.TrustedRunOwner)
        owner.token, owner.audit_required = 'run', False
        owner.record_log = egress_proxy.RecordLog(str(self.root))
        self.transport.record = owner.record_attempt
        write = owner.record_log.write
        failed = []
        def fail_once(row, **kwargs):
            if kwargs.get('completed') and not failed:
                failed.append(True)
                raise OSError('main failed once')
            return write(row, **kwargs)
        with mock.patch.object(owner.record_log, 'write', side_effect=fail_once), \
                mock.patch.object(owner.record_log, 'write_refusal', side_effect=OSError('fallback unavailable')):
            with self.assertRaises(api.ProxyRefused):
                self.request()
        completed = [row for row in egress_proxy.read_records(str(self.root))
                     if row['reason'] == 'provider request completed']
        self.assertEqual(1, len(completed))
        self.assertTrue(owner.audit_required)
        self.assertTrue(self.transport._operation.completion_recorded)

    def blocked_completion(self, stop):
        self.start_fake()
        entered, release = threading.Event(), threading.Event()
        rows, results, errors = [], [], []
        @self.capture_callback
        def record(*row, **kwargs):
            if row[3] == 'provider request completed':
                entered.set()
                self.assertTrue(release.wait(3), "send/recorder release timed out")
            rows.append(row)
        self.transport.record = record
        def request():
            try:
                results.append(self.request())
            except api.ProxyRefused:
                results.append('refused')
            except BaseException as exc:
                errors.append(exc)
        # Move the clock only after the operation has reached completion logging.
        clock = time.monotonic
        offset = [0]
        with mock.patch.object(api.time, 'monotonic', side_effect=lambda: clock() + offset[0]):
            worker = threading.Thread(target=request)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                if stop:
                    stopped = []
                    stopper = threading.Thread(target=lambda: stopped.append(self.transport.stop(deadline=clock() + .1)))
                    stopper.start()
                    stopper.join(.5)
                    self.assertFalse(stopper.is_alive(), 'logging must not block stop deadline')
                    self.assertEqual([False], stopped)
                    self.assertTrue(self.transport._retirement.is_set())
                    sends = self.upstream.send.call_count
                    with self.assertRaises(api.ProxyRefused):
                        self.request()
                    self.assertEqual(sends, self.upstream.send.call_count)
                else:
                    offset[0] = api.FORWARD_TIMEOUT_SECONDS + 1
                release.set()
                worker.join(1)
                self.assertFalse(worker.is_alive())
                self.assertEqual([], errors)
                self.assertEqual(1, len(self.completion_rows(rows)))
                self.assertEqual(['refused'], results)
                if not stop:
                    self.assertTrue(self.transport._operation.successful)
                    self.assertEqual('allow', self.completion_rows(rows)[0][2])
            finally:
                release.set()
                worker.join(2)
                if stop and 'stopper' in locals():
                    stopper.join(2)

    @requirements('U21C2-R3', 'U21C2-R4')
    def test_blocked_recorder_does_not_block_retirement_deadline(self):
        self.blocked_completion(stop=True)

    @requirements('U21C2-R3')
    def test_timely_success_survives_logging_across_deadline(self):
        self.blocked_completion(stop=False)

    @requirements('U21-C1', 'GL-CON-2')
    def test_lifecycle_readiness_one_owner_recovery_and_no_leftovers(self):
        self.start_fake()
        self.assertTrue(self.transport.ready)
        self.listener.bind.assert_called_once_with(('127.0.0.1', 0))
        other = api.ProxyTransport(self.store, self.binding, self.network, self.root / 'private', record=mock.Mock())
        with self.assertRaises(api.ProxyRefused):
            other.start(workload_roots=(self.root / "workload",))
        self.assertTrue(self.transport.stop())
        self.assertFalse(self.transport.ready)
        self.listener.close.assert_called()
        self.network.stop.assert_called_once()
        self.assertFalse(self.transport.tls_path.exists())
        self.assertTrue(other.recover())
        self.network.recover.assert_called_once()

    @requirements('U21-C1')
    def test_failed_start_and_incomplete_cleanup_retain_owner_for_retry(self):
        self.network.start.side_effect = RuntimeError('private diagnostic')
        with self.assertRaises(api.ProxyRefused):
            self.transport.start(workload_roots=(self.root / "workload",))
        self.assertFalse(self.transport.ready)
        self.assertFalse(self.transport.tls_path.exists())
        self.network.start.side_effect = None
        self.transport = api.ProxyTransport(self.store, self.binding, self.network, self.root / 'private',
            policy=self.policy, credential=self.credential, upstream_factory=lambda: self.upstream, record=mock.Mock())
        self.addCleanup(self.transport.stop)
        self.start_fake()
        self.network.stop.return_value = False
        self.assertFalse(self.transport.stop())
        self.assertTrue(self.transport.tls_path.exists())
        self.network.stop.return_value = True
        self.assertTrue(self.transport.stop())
        self.assertFalse(self.transport.tls_path.exists())

    @requirements('U21-C2')
    def test_cross_run_header_impersonation_and_retired_connection_refused(self):
        self.start_fake()
        self.assertEqual(200, self.request().status)
        for changes in ({'peer': '127.0.0.3'}, {'headers': {'x-cocolo-run': 'run'}},
                        {'headers': {'authorization': 'child'}}, {'headers': {'Host': 'other'}}):
            self.credential.reset_mock()
            with self.assertRaises(api.ProxyRefused):
                self.request(**changes)
            self.credential.assert_not_called()
        self.transport.stop()
        with self.assertRaises(api.ProxyRefused):
            self.request()

    @requirements('U21-C3', 'GL-CON-11')
    def test_exact_policy_admin_credentials_and_cross_host_redirect_refused(self):
        self.start_fake()
        for changes in ({'host': 'evil.invalid'}, {'method': 'GET'}, {'path': '/admin'},
                        {'path': '/v1/api_keys'}, {'path': '/credentials'},
                        {'path': '/v1/responses?redirect=evil'}, {'path': '/ca.key'}):
            with self.assertRaises(api.ProxyRefused):
                self.request(**changes)
        self.upstream.send.return_value = api.ProxyResponse(302, b'', (('Location', 'https://evil.invalid'),))
        with self.assertRaises(api.ProxyRefused):
            self.request()
        self.assertFalse(self.upstream.send.call_args.kwargs['follow_redirects'])
        self.assertEqual(frozenset(), api.TransportPolicy().hosts)
        self.assertEqual(frozenset(), api.TransportPolicy().endpoints)

    @requirements('U21-C3')
    def test_connect_parser_refuses_impersonation_and_request_smuggling(self):
        self.start_fake()
        self.assertEqual('api.openai.com', self.transport.connect_host('127.0.0.2',
            b'CONNECT api.openai.com:443 HTTP/1.1\r\nHost: api.openai.com:443\r\n\r\n'))
        for wire in (b'GET /admin HTTP/1.1\r\n\r\n',
                     b'CONNECT evil.invalid:443 HTTP/1.1\r\n\r\n',
                     b'CONNECT api.openai.com:443 HTTP/1.1\r\nX-Run: run\r\n\r\n',
                     b'CONNECT api.openai.com:80 HTTP/1.1\r\n\r\n'):
            with self.assertRaises(api.ProxyRefused):
                self.transport.connect_host('127.0.0.2', wire)
        for head in (b'POST /v1/responses HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n',
                     b'POST /v1/responses HTTP/1.1\r\nContent-Length: 0\r\nContent-Length: 2\r\n\r\n',
                     b'POST https://evil.invalid/ HTTP/1.1\r\n\r\n'):
            with self.assertRaises(api.ProxyRefused):
                api.read_request(io.BytesIO(head), 'api.openai.com')

    @requirements('U21-C4', 'GL-CON-10', 'GL-CON-11')
    def test_ca_key_private_certificate_only_launch_plan_and_real_tls(self):
        self.start_fake()
        plan = self.transport.launch_plan(workload_roots=(self.root / "workload",))
        self.assertIn(b'BEGIN CERTIFICATE', plan.certificate)
        self.assertNotIn(b'PRIVATE KEY', plan.certificate)
        self.assertNotIn(str(self.transport.tls_path), repr(plan))
        self.assertEqual(0o700, self.transport.tls_path.stat().st_mode & 0o777)
        self.assertEqual(0o600, (self.transport.tls_path / 'ca.key').stat().st_mode & 0o777)
        self.assertEqual('/run/cocolo-trust/ca.pem', plan.environment['SSL_CERT_FILE'])
        client = ssl.create_default_context(cadata=plan.certificate.decode())
        server = self.transport.server_context('api.openai.com')
        incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        sin, sout = ssl.MemoryBIO(), ssl.MemoryBIO()
        c = client.wrap_bio(incoming, outgoing, server_hostname='api.openai.com')
        s = server.wrap_bio(sin, sout, server_side=True)
        for _ in range(10):
            for endpoint in (c, s):
                try:
                    endpoint.do_handshake()
                except ssl.SSLWantReadError:
                    pass
            sin.write(outgoing.read())
            incoming.write(sout.read())
        self.assertIsNotNone(c.cipher())
        with self.assertRaises(api.ProxyRefused):
            self.transport.server_context('evil.invalid')

    @requirements('U21-C4')
    def test_invalid_upstream_certificate_refused_before_credential_transmission(self):
        self.start_fake()
        self.upstream.verify.side_effect = ssl.SSLCertVerificationError('invalid upstream')
        with self.assertRaises(api.ProxyRefused):
            self.request()
        self.credential.assert_called_once_with(self.login)
        self.upstream.send.assert_not_called()
        with mock.patch.object(api.http.client, 'HTTPSConnection') as connection:
            connection.return_value.connect.side_effect = ssl.SSLCertVerificationError('invalid')
            upstream = api.VerifiedUpstream()
            self.assertFalse(upstream.verify('api.openai.com'))
            self.assertEqual(ssl.CERT_REQUIRED, upstream.context.verify_mode)
            self.assertTrue(upstream.context.check_hostname)
            connection.return_value.request.assert_not_called()

    @requirements('U21-C5')
    def test_default_injection_refuses_and_refresh_failure_has_no_secret_context(self):
        self.start_fake()
        self.transport.credential = api.unavailable_credentials
        with self.assertRaises(api.ProxyRefused):
            self.request()
        self.upstream.send.assert_not_called()
        self.transport.credential = mock.Mock(side_effect=RuntimeError('SECRET'))
        with self.assertRaises(api.ProxyRefused) as caught:
            self.request()
        self.assertIsNone(caught.exception.__context__)
        self.assertNotIn('SECRET', str(caught.exception))

    @requirements('U21-C3')
    def test_oversized_request_does_not_prevent_next_request(self):
        with self.assertRaises(api.ProxyRefused):
            api.read_request(io.BytesIO(b'POST / HTTP/1.1\r\nX: ' + b'a' * 65536 + b'\r\n\r\n'), 'api.openai.com')
        parsed = api.read_request(io.BytesIO(b'POST /v1/responses HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}'), 'api.openai.com')
        self.assertEqual(b'{}', parsed[-1])
        with self.assertRaises(api.ProxyRefused):
            api.read_request(io.BytesIO(b'POST /v1/responses HTTP/1.1\r\nContent-Length: 1048577\r\n\r\n'), 'api.openai.com')
        upstream = api.VerifiedUpstream()
        upstream.connection = mock.Mock()
        upstream.host = 'api.openai.com'
        upstream.connection.getresponse.return_value.status = 200
        upstream.connection.getresponse.return_value.read.return_value = b'x' * 1048577
        kwargs = dict(method='POST', host='api.openai.com', path='/v1/responses', headers={}, body=b'', follow_redirects=False)
        with self.assertRaises(api.ProxyRefused):
            upstream.send(**kwargs)
        upstream.connection.getresponse.return_value.read.return_value = b'{}'
        self.assertEqual(b'{}', upstream.send(**kwargs).body)
        upstream.close()


    @requirements('U21-C1', 'U21-C2', 'U21-C4')
    def test_native_listener_connect_tls_request_and_stop(self):
        # Explicit native proof: no skipping or replacing real sockets in this test.
        self.network.start.return_value = api.NetworkPeer('network-1', '127.0.0.1', '127.0.0.1')
        self.transport.start(workload_roots=(self.root / "workload",))
        plan = self.transport.launch_plan(workload_roots=(self.root / "workload",))
        with socket.create_connection(self.transport.address, timeout=3) as raw:
            raw.sendall(b'CONNECT api.openai.com:443 HTTP/1.1\r\nHost: api.openai.com:443\r\n\r\n')
            self.assertIn(b'200', raw.recv(4096))
            context = ssl.create_default_context(cadata=plan.certificate.decode())
            with context.wrap_socket(raw, server_hostname='api.openai.com') as tls:
                tls.sendall(b'POST /v1/responses HTTP/1.1\r\nHost: api.openai.com\r\nContent-Length: 2\r\n\r\n{}')
                self.assertIn(b'200', tls.recv(4096))
        self.assertTrue(self.transport.stop())
        self.assertFalse(self.transport.tls_path.exists())

    @requirements('U21-C1', 'U21-C4-1')
    def test_active_owner_cannot_recover_itself_and_stale_files_need_recovery(self):
        self.start_fake()
        owner = self.transport._lock_file
        self.assertFalse(self.transport.recover())
        self.assertEqual(owner, self.transport._lock_file)
        self.network.recover.assert_not_called()
        self.assertIsNotNone(self.transport._lock_file)
        self.assertTrue(self.transport.ready)
        self.assertTrue(self.transport.stop())
        self.transport.tls_path.mkdir()
        canary = self.transport.tls_path / 'stale'
        canary.write_text('owned recovery state')
        other = api.ProxyTransport(self.store, self.binding, self.network, self.root / 'private', record=mock.Mock())
        with self.assertRaises(api.ProxyRefused):
            other.start(workload_roots=(self.root / "workload",))
        self.assertTrue(canary.exists(), 'start must not silently erase unreconciled recovery state')
        self.assertTrue(other.recover())
        self.assertFalse(canary.exists())

    @requirements('U21-C4')
    def test_launch_plan_refuses_workload_mount_of_private_keys(self):
        self.start_fake()
        self.assertIn('workload_roots', __import__('inspect').signature(self.transport.launch_plan).parameters,
                      'launch plan must check private path exposure')
        with self.assertRaises(api.ProxyRefused):
            self.transport.launch_plan(workload_roots=(self.root,))

    @requirements('U21-C2-1')
    def test_stop_cancels_response_read_without_partial_response_or_leftovers(self):
        import threading
        import time
        self.start_fake()
        entered, released = threading.Event(), threading.Event()
        connection = mock.Mock()
        connection.sock.shutdown.side_effect = lambda *_: released.set()
        response = connection.getresponse.return_value
        response.status = 200

        @self.capture_callback
        def read(_):
            entered.set()
            self.assertTrue(released.wait(2))
            return b'partial'

        response.read.side_effect = read
        self.transport.upstream_factory = api.VerifiedUpstream
        results = []

        def request():
            try:
                results.append(self.request())
            except api.ProxyRefused:
                results.append('refused')

        with mock.patch.object(api.http.client, 'HTTPSConnection', return_value=connection):
            worker = threading.Thread(target=request)
            stopper = threading.Thread(target=lambda: results.append(self.transport.stop()))
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                started = time.monotonic()
                stopper.start()
                stopper.join(0.5)
                self.assertFalse(self.transport.ready, 'retirement must mark inactive during upstream read')
                self.assertFalse(stopper.is_alive(), 'stop must not wait for the request mutex')
                worker.join(0.5)
                self.assertFalse(worker.is_alive())
                self.assertLess(time.monotonic() - started, 1)
                self.assertCountEqual(['refused', True], results)
                connection.sock.shutdown.assert_called()
                self.listener.shutdown.assert_called()
                self.assertFalse(self.transport.tls_path.exists())
                self.assertIsNone(self.transport._lock_file)
                self.network.stop.assert_called_once()
            finally:
                released.set()
                worker.join(3)
                if stopper.ident is not None:
                    stopper.join(3)

    @requirements('U21-C2-1')
    def test_total_deadline_covers_connect_send_and_read_then_next_request_works(self):
        import threading
        import time
        self.start_fake()
        connection = mock.Mock()
        released = threading.Event()
        connection.sock.shutdown.side_effect = lambda *_: released.set()
        connection.connect.side_effect = lambda: time.sleep(0.04)
        connection.request.side_effect = lambda *a, **kw: time.sleep(0.04)
        response = connection.getresponse.return_value
        response.status = 200
        response.read.side_effect = self.capture_callback(
            lambda _: (self.assertTrue(released.wait(0.5)), b'partial')[1])
        self.transport.upstream_factory = api.VerifiedUpstream
        with mock.patch.object(api, 'FORWARD_TIMEOUT_SECONDS', 0.12, create=True), \
                mock.patch.object(api.http.client, 'HTTPSConnection', return_value=connection):
            started = time.monotonic()
            with self.assertRaises(api.ProxyRefused):
                self.request()
            self.assertLess(time.monotonic() - started, 0.35, 'one deadline, not a fresh timeout per phase')
            self.assertTrue(released.wait(0.1), 'deadline must shut down the upstream socket')
        self.assertTrue(self.transport.ready)
        # Completion may race the refusal; wait for the cancelled worker before reuse.
        operation = getattr(self.transport, '_operation', None)
        if operation is not None:
            operation.thread.join(1)
        self.transport.upstream_factory = lambda: self.upstream
        self.assertEqual(b'{}', self.request().body)

    @requirements('U21-C2-2')
    def test_default_credentials_make_no_upstream_connection(self):
        self.start_fake()
        self.transport.credential = api.unavailable_credentials
        with mock.patch.object(api.http.client, 'HTTPSConnection') as connection:
            self.transport.upstream_factory = api.VerifiedUpstream
            with self.assertRaises(api.ProxyRefused):
                self.request()
            connection.assert_not_called()

    @requirements('U21-C2-1')
    def test_cancellation_shuts_down_socket_owned_by_http_response(self):
        connection = mock.Mock()
        sock = connection.sock
        upstream = api.VerifiedUpstream()
        with mock.patch.object(api.http.client, 'HTTPSConnection', return_value=connection):
            self.assertTrue(upstream.verify('api.openai.com'))
        # HTTPConnection.getresponse clears connection.sock for Connection: close;
        # HTTPResponse's makefile still owns the live descriptor during read().
        connection.sock = None
        upstream.close()
        sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)

    @requirements('U21-C2-1')
    def test_unfinished_connect_retains_custody_and_cannot_inject_after_retirement(self):
        import threading
        self.start_fake()
        entered, release = threading.Event(), threading.Event()
        connection = mock.Mock()

        @self.capture_callback
        def connect():
            entered.set()
            self.assertTrue(release.wait(2))

        connection.connect.side_effect = connect
        self.transport.upstream_factory = api.VerifiedUpstream
        with mock.patch.object(api, 'FORWARD_TIMEOUT_SECONDS', 0.1), \
                mock.patch.object(api, 'STOP_TIMEOUT_SECONDS', 0.1), \
                mock.patch.object(api.http.client, 'HTTPSConnection', return_value=connection):
            try:
                with self.assertRaises(api.ProxyRefused):
                    self.request()
                self.assertTrue(entered.is_set())
                self.credential.assert_called_once_with(self.login)
                calls_before_retirement = self.credential.call_count
                self.assertFalse(self.transport.stop(), 'unfinished worker cannot claim absence')
                self.assertFalse(self.transport.ready)
                self.assertTrue(self.transport.tls_path.exists())
                self.assertIsNotNone(self.transport._lock_file)
                self.network.stop.assert_not_called()
            finally:
                release.set()
                self.transport._operation.thread.join(1)
        self.credential.assert_called_once_with(self.login)
        self.assertEqual(calls_before_retirement, self.credential.call_count)
        connection.request.assert_not_called()
        connection.close.assert_called()
        self.assertTrue(self.transport.stop())
        self.assertFalse(self.transport.tls_path.exists())

    @requirements('U21-C2-1')
    def test_native_stop_interrupts_partial_tls_upstream_response(self):
        import threading
        self.start_fake()
        sent = threading.Event()
        results, errors = [], []
        with socket.socket() as listener:
            listener.settimeout(2)
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            context = self.transport.server_context('api.openai.com')

            def serve():
                try:
                    raw, _ = listener.accept()
                    with raw, context.wrap_socket(raw, server_side=True) as tls:
                        tls.settimeout(2)
                        with tls.makefile('rb') as stream:
                            api.read_request(stream, 'api.openai.com')
                        tls.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 100\r\nConnection: close\r\n\r\n{')
                        sent.set()
                        tls.recv(1)  # shutdown must wake the real peer too
                except Exception as exc:
                    errors.append(exc)

            @self.capture_callback
            def upstream():
                result = api.VerifiedUpstream(addresses={'api.openai.com': '127.0.0.1'})
                result.context = ssl.create_default_context(
                    cadata=self.transport.launch_plan(workload_roots=(self.root / "workload",)).certificate.decode())
                numeric_connect = result._connect_tcp
                @self.capture_callback
                def checked_connect(address, *args, **kwargs):
                    self.assertEqual(('api.openai.com', 443), address)
                    return numeric_connect(address, *args, **kwargs)
                result._connect_tcp = checked_connect
                return result

            def request():
                try:
                    results.append(self.request())
                except api.ProxyRefused:
                    results.append('refused')

            real_connect = socket.socket.connect

            @self.capture_callback
            def local_connect(sock, address):
                self.assertEqual(('127.0.0.1', 443), address)
                return real_connect(sock, listener.getsockname())

            self.transport.upstream_factory = upstream
            server = threading.Thread(target=serve)
            worker = threading.Thread(target=request)
            with mock.patch.object(api.socket.socket, 'connect', new=local_connect):
                server.start()
                worker.start()
                try:
                    self.assertTrue(sent.wait(2))
                    self.assertTrue(self.transport.stop())
                    self.assertFalse(self.transport.ready)
                    worker.join(1)
                    server.join(1)
                    self.assertFalse(worker.is_alive())
                    self.assertFalse(server.is_alive())
                    self.assertEqual(['refused'], results)
                    self.assertEqual([], errors)
                    self.assertFalse(self.transport.tls_path.exists())
                finally:
                    self.transport.stop()
                    worker.join(3)
                    server.join(3)


    def _blocked_establishment(self, phase):
        self.start_fake()
        entered, release = threading.Event(), threading.Event()
        raw, tls = mock.Mock(), mock.Mock()
        results = []
        for sock in (raw, tls):
            sock.shutdown.side_effect = lambda *_: release.set()
        @self.capture_callback
        def block(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(2))
            raise OSError('cancelled synthetic connection')
        raw.connect.side_effect = block if phase == 'connect' else None
        tls.do_handshake.side_effect = block if phase == 'handshake' else None
        def wrap(sock, **kwargs):
            if kwargs.get('do_handshake_on_connect', True) and phase == 'handshake':
                block()
            return tls
        upstream = api.VerifiedUpstream()
        upstream.addresses = {'api.openai.com': '192.0.2.1'}
        upstream.context = mock.Mock()
        upstream.context.wrap_socket.side_effect = wrap
        self.transport.upstream_factory = lambda: upstream
        def legacy_connect(*args, **kwargs):
            if phase == 'connect':
                block()
            return raw
        def request():
            try:
                results.append(self.request())
            except api.ProxyRefused:
                results.append('refused')
        with mock.patch.object(api.socket, 'socket', return_value=raw), \
                mock.patch.object(api.socket, 'create_connection', side_effect=legacy_connect), \
                mock.patch.object(api, 'STOP_TIMEOUT_SECONDS', 0.3), \
                mock.patch.object(api.http.client.HTTPSConnection, 'request') as connection_request:
            worker = threading.Thread(target=request)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                self.credential.assert_called_once_with(self.login)
                calls_before_retirement = self.credential.call_count
                started = time.monotonic()
                self.assertTrue(self.transport.stop(), 'stop must cancel ' + phase + ' and prove absence')
                self.assertLess(time.monotonic() - started, 0.5)
                worker.join(0.5)
                self.assertFalse(worker.is_alive())
                self.assertEqual(['refused'], results)
                self.assertFalse(self.transport.ready)
                self.assertFalse(self.transport.tls_path.exists())
                self.assertIsNone(self.transport._lock_file)
                (raw if phase == 'connect' else tls).close.assert_called()
                self.credential.assert_called_once_with(self.login)
                self.assertEqual(calls_before_retirement, self.credential.call_count)
                connection_request.assert_not_called()
            finally:
                release.set()
                worker.join(3)
                self.transport.stop()

    @requirements('U21-C3-1')
    def test_stop_cancels_blocked_tcp_connect(self):
        self._blocked_establishment('connect')

    @requirements('U21-C3-1')
    def test_stop_cancels_blocked_tls_handshake(self):
        self._blocked_establishment('handshake')

    @requirements('U21-C3-1')
    def test_missing_trusted_addresses_refuses_without_dns(self):
        upstream = api.VerifiedUpstream()
        with mock.patch.object(api.socket, 'getaddrinfo', return_value=[]) as resolver:
            self.assertFalse(upstream.verify('api.openai.com'))
            resolver.assert_not_called()

    @requirements('U21-C3-2')
    def test_two_stops_wait_for_physical_upstream_close(self):
        self.start_fake()
        reading, finish_read, closing, finish_close = (threading.Event() for _ in range(4))
        connection = mock.Mock()
        connection.sock.shutdown.side_effect = lambda *_: finish_read.set()
        @self.capture_callback
        def read(_):
            reading.set()
            self.assertTrue(finish_read.wait(2))
            return b'{}'
        @self.capture_callback
        def close():
            closing.set()
            self.assertTrue(finish_close.wait(2))
        connection.getresponse.return_value.read.side_effect = read
        connection.getresponse.return_value.status = 200
        connection.close.side_effect = close
        self.transport.upstream_factory = api.VerifiedUpstream
        results = []
        def request():
            try:
                self.request()
            except api.ProxyRefused:
                pass
        with mock.patch.object(api.http.client, 'HTTPSConnection', return_value=connection), \
                mock.patch.object(api, 'STOP_TIMEOUT_SECONDS', 0.15):
            worker = threading.Thread(target=request)
            first = threading.Thread(target=lambda: results.append(self.transport.stop()))
            worker.start()
            try:
                self.assertTrue(reading.wait(1))
                first.start()
                self.assertTrue(closing.wait(1))
                started = time.monotonic()
                self.assertFalse(self.transport.stop(), 'physical close is still in progress')
                self.assertLess(time.monotonic() - started, 0.4)
                self.assertIsNotNone(self.transport._lock_file)
                self.assertTrue(self.transport.tls_path.exists())
                first.join(0.4)
                self.assertFalse(first.is_alive(), 'first closer must also respect its bound')
                self.assertEqual([False], results)
            finally:
                finish_read.set()
                finish_close.set()
                worker.join(3)
                if first.ident is not None:
                    first.join(3)
        self.assertTrue(self.transport.stop())
        self.assertFalse(self.transport.tls_path.exists())
        self.assertIsNone(self.transport._lock_file)

    def _stop_during_start(self, phase):
        entered, release = threading.Event(), threading.Event()
        results = []
        original = self.transport._certificates if phase == 'certificates' else self.network.start
        @self.capture_callback
        def blocked(*args):
            entered.set()
            self.assertTrue(release.wait(2))
            return original(*args)
        def start():
            try:
                self.transport.start(workload_roots=(self.root / "workload",))
                results.append('started')
            except api.ProxyRefused:
                results.append('refused')
        target = self.transport if phase == 'certificates' else self.network
        name = '_certificates' if phase == 'certificates' else 'start'
        with mock.patch.object(target, name, side_effect=blocked), \
                mock.patch.object(api.socket, 'socket') as socket_factory, \
                mock.patch.object(api, 'STOP_TIMEOUT_SECONDS', 0.1):
            worker = threading.Thread(target=start)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                started = time.monotonic()
                self.assertFalse(self.transport.stop(), 'pending startup retains custody')
                self.assertLess(time.monotonic() - started, 0.3, 'stop must not wait behind startup I/O')
                self.assertFalse(self.transport.ready)
                release.set()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertEqual(['refused'], results)
                socket_factory.assert_not_called()
                self.assertTrue(self.transport.stop())
                self.assertFalse(self.transport.tls_path.exists())
                self.assertIsNone(self.transport._lock_file)
            finally:
                release.set()
                worker.join(3)

    @requirements('U21-C3-3')
    def test_stop_during_certificate_start_is_bounded_and_cleans_up(self):
        self._stop_during_start('certificates')

    @requirements('U21-C3-3')
    def test_stop_during_network_start_is_bounded_and_cleans_up(self):
        self._stop_during_start('network')

    @requirements('U21-C3-2')
    def test_close_past_worker_budget_keeps_custody_and_blocks_reuse(self):
        self.start_fake()
        closing, release = threading.Event(), threading.Event()
        connection = mock.Mock()
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = b'{}'
        @self.capture_callback
        def close():
            closing.set()
            self.assertTrue(release.wait(2))
        connection.close.side_effect = close
        self.transport.upstream_factory = api.VerifiedUpstream
        with mock.patch.object(api.http.client, 'HTTPSConnection', return_value=connection), \
                mock.patch.object(api, 'STOP_TIMEOUT_SECONDS', 0.05):
            try:
                with self.assertRaises(api.ProxyRefused):
                    self.request()
                self.assertTrue(closing.is_set())
                operation = self.transport._operation
                operation.thread.join(0.2)
                with self.assertRaises(api.ProxyRefused):
                    self.request()
                self.assertIs(operation, self.transport._operation)
                self.assertFalse(self.transport.stop())
                self.assertIsNotNone(self.transport._lock_file)
            finally:
                release.set()
        self.assertTrue(self.transport.stop())
        self.assertFalse(self.transport.tls_path.exists())


    @requirements('U21-C3-1')
    def test_trusted_numeric_policy_preserves_hostname_tls_and_complete_response(self):
        self.start_fake()
        host = 'api.openai.com'
        self.transport.policy = api.TransportPolicy(self.policy.hosts, self.policy.endpoints,
                                                   ((host, '192.0.2.1'),))
        raw, tls, context = mock.Mock(), mock.Mock(), mock.Mock()
        context.wrap_socket.return_value = tls
        tls.makefile.return_value = io.BytesIO(
            b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}')
        self.transport.upstream_factory = api.VerifiedUpstream
        with mock.patch.object(api.socket, 'socket', return_value=raw), \
                mock.patch.object(api.socket, 'getaddrinfo') as resolver, \
                mock.patch.object(api.ssl, 'SSLContext', return_value=context):
            self.assertEqual(b'{}', self.request().body)
        resolver.assert_not_called()
        raw.connect.assert_called_once_with(('192.0.2.1', 443))
        context.wrap_socket.assert_called_once_with(raw, server_hostname=host,
                                                   do_handshake_on_connect=False)
        tls.do_handshake.assert_called_once()
        tls.close.assert_called()
        self.credential.assert_called_once()
        self.assertTrue(self.transport.stop())

    @requirements('U21-C4-1')
    def test_recovery_refuses_admitted_start_before_ownership(self):
        entered, release = threading.Event(), threading.Event()
        results = []
        original_lock = self.transport._lock
        def paused_lock():
            if threading.current_thread() is worker:
                entered.set()
                if not release.wait(2):
                    raise RuntimeError('test did not release startup')
            original_lock()
        def start():
            try:
                self.transport.start(workload_roots=(self.root / "workload",))
                results.append('started')
            except api.ProxyRefused:
                results.append('refused')
        worker = threading.Thread(target=start)
        listener = mock.Mock()
        listener.getsockname.return_value = ('127.0.0.1', 4567)
        with mock.patch.object(self.transport, '_lock', side_effect=paused_lock), \
                mock.patch.object(self.transport, '_accept'), \
                mock.patch.object(api.socket, 'socket', return_value=listener):
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                self.assertTrue(self.transport._starting)
                self.assertIsNone(self.transport._lock_file)
                recovered = self.transport.recover()
                release.set()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertFalse(recovered and self.transport.ready,
                                 'recovery returned True before an admitted start activated')
                self.assertFalse(recovered)
                self.network.recover.assert_not_called()
                self.assertEqual(['started'], results)
                self.assertTrue(self.transport.ready)
                self.assertTrue(self.transport.stop())
                self.assertIsNone(self.transport._lock_file)
                self.assertFalse(self.transport.tls_path.exists())
            finally:
                release.set()
                worker.join(3)

    @requirements('U21-C4-1')
    def test_startup_steps_refuse_terminal_retirement(self):
        original = self.transport._certificates
        def retire_after_certificates():
            original()
            self.transport._retired = True
        with mock.patch.object(self.transport, '_certificates', side_effect=retire_after_certificates), \
                mock.patch.object(self.transport, '_accept'), \
                mock.patch.object(api.socket, 'socket') as listener:
            listener.return_value.getsockname.return_value = ('127.0.0.1', 4567)
            with self.assertRaises(api.ProxyRefused):
                self.transport.start(workload_roots=(self.root / "workload",))
        self.network.start.assert_not_called()
        listener.assert_not_called()
        self.assertFalse(self.transport.ready)
        self.assertIsNone(self.transport._lock_file)
        self.assertFalse(self.transport.tls_path.exists())
        self.assertTrue(self.transport.recover())
        with self.assertRaises(api.ProxyRefused):
            self.transport.start(workload_roots=(self.root / "workload",))

    @requirements('U21-C4-2')
    def test_transient_connection_close_retries_and_stop_completes(self):
        self.start_fake()
        connection = mock.Mock()
        sock = connection.sock
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = b'{}'
        connection.close.side_effect = [OSError('transient close'), None]
        self.transport.upstream_factory = api.VerifiedUpstream
        with mock.patch.object(api.http.client, 'HTTPSConnection', return_value=connection), \
                mock.patch.object(api, 'STOP_TIMEOUT_SECONDS', 0.1):
            with self.assertRaises(api.ProxyRefused):
                self.request()
            operation = self.transport._operation
            operation.thread.join(0.5)
            self.assertFalse(operation.thread.is_alive())
            self.assertFalse(operation.cleanup_complete())
            self.assertIsNotNone(self.transport._lock_file)
            with self.assertRaises(api.ProxyRefused):
                self.request()
            self.assertIs(operation, self.transport._operation)
            sock.close.assert_called_once()
            self.assertTrue(self.transport.stop(), 'transient close failure must remain retryable')
            self.assertEqual(2, connection.close.call_count)
            self.assertTrue(operation.cleanup_complete())
        self.assertFalse(self.transport.ready)
        self.assertFalse(self.transport.tls_path.exists())
        self.assertIsNone(self.transport._lock_file)
        self.network.stop.assert_called_once()

    @requirements('U21-C4-2')
    def test_transient_socket_close_does_not_claim_completion_and_retries(self):
        upstream = api.VerifiedUpstream()
        connection, sock = mock.Mock(), mock.Mock()
        upstream.connection, upstream._socket = connection, sock
        sock.close.side_effect = [OSError('transient raw close'), None]
        with mock.patch.object(api, 'STOP_TIMEOUT_SECONDS', 0.1):
            self.assertFalse(upstream.close())
            self.assertFalse(upstream._closed.is_set())
            self.assertIs(connection, upstream.connection)
            self.assertIs(sock, upstream._socket)
            self.assertTrue(upstream.close(), 'raw close failure must remain retryable')
        self.assertEqual(2, sock.close.call_count)
        self.assertTrue(upstream._closed.is_set())
        self.assertFalse(upstream._closer.is_alive())
        self.assertIsNone(upstream.connection)
        self.assertIsNone(upstream._socket)
