"""UAB6 proxy regressions; synthetic streams, credentials and private records only."""
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import egress_proxy as ep, login_proxy as lp
from tests import test_golive_proxy_transport as fixtures


class ProxyTests(unittest.TestCase):
    __why_not_scenario__ = 'Synthetic listener protocol and transport callbacks; no provider, container or real sign-in.'
    setUp = fixtures.TransportTests.setUp
    assert_callback_errors = fixtures.TransportTests.assert_callback_errors
    request = fixtures.TransportTests.request

    def activate(self):
        self.transport.peer = self.network.start.return_value
        self.transport._active = True

    @requirements('G4E4A-1')
    def test_inprocess_peer_refused_before_head_read(self):
        self.activate()
        client = mock.MagicMock()
        client.makefile.return_value.__enter__.return_value = io.BytesIO(b'CONNECT api.openai.com:443 HTTP/1.1\r\n\r\n')
        with self.assertRaises(lp.ProxyRefused):
            self.transport._serve(client, 'untrusted')
        client.makefile.assert_not_called()
        self.transport.record.assert_called_once()

    @requirements('G4E4A-2')
    def test_each_forward_refreshes_rotated_then_revoked_credentials(self):
        self.activate()
        self.credential.side_effect = ['FAKE-FIRST', 'FAKE-ROTATED', None]
        self.request()
        self.request()
        with self.assertRaises(lp.ProxyRefused):
            self.request()
        self.assertEqual(3, self.credential.call_count)
        self.assertEqual(['Bearer FAKE-FIRST', 'Bearer FAKE-ROTATED'],
                         [call.kwargs['headers']['authorization'] for call in self.upstream.send.call_args_list])

    @requirements('G4E4A-2')
    def test_success_waits_for_completion_helper_exit_before_next_forward(self):
        self.activate()
        helper_done, release, returned = threading.Event(), threading.Event(), threading.Event()
        results, errors = [], []
        thread_type = threading.Thread
        def thread_factory(*args, **kwargs):
            if kwargs.get('name') == 'trusted-login-complete':
                target, arguments = kwargs['target'], kwargs.get('args', ())
                def finishing():
                    target(*arguments)
                    helper_done.set()
                    if not release.wait(2):
                        errors.append('completion helper not released')
                kwargs['target'], kwargs['args'] = finishing, ()
            return thread_type(*args, **kwargs)
        def request():
            try:
                results.append(self.request())
            except Exception as exc:
                errors.append(type(exc).__name__)
            finally:
                returned.set()
        caller = thread_type(target=request)
        with mock.patch.object(lp.threading, 'Thread', side_effect=thread_factory):
            try:
                caller.start()
                self.assertTrue(helper_done.wait(1))
                self.assertFalse(returned.wait(.03), 'success escaped while its completion helper was still exiting')
            finally:
                release.set()
                caller.join(2)
        self.assertFalse(caller.is_alive())
        self.assertEqual([], errors)
        self.assertEqual(1, len(results))
        self.credential.return_value = 'FAKE-NEXT'
        self.request()
        self.assertEqual('Bearer FAKE-NEXT', self.upstream.send.call_args.kwargs['headers']['authorization'])

    def listener(self, reply, *, malformed=False):
        class Finished(BaseException):
            pass
        client = mock.MagicMock()
        client.makefile.return_value.__enter__.return_value = io.BytesIO(b'bad\r\n\r\n' if malformed else
            b'CONNECT api.openai.com:443 HTTP/1.1\r\n\r\n')
        listener = mock.MagicMock()
        listener.__enter__.return_value = listener
        listener.accept.side_effect = [(client, ('untrusted', 123)), Finished()]
        source = io.BytesIO((json.dumps({'hosts': ['api.openai.com'], 'listen': '127.0.0.1', 'tls': '/synthetic'}) + '\n' +
                               '\n'.join(json.dumps(row) for row in reply) + '\n').encode())
        sink = io.BytesIO()
        context = mock.MagicMock()
        tls = context.wrap_socket.return_value.__enter__.return_value
        tls.makefile.return_value.__enter__.return_value = io.BytesIO(
            b'POST /v1/responses HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}')
        with mock.patch.object(lp.ssl, 'SSLContext', return_value=context), mock.patch('sys.stdin', mock.Mock(buffer=source)), mock.patch('sys.stdout', mock.Mock(buffer=sink)), \
                mock.patch.object(lp.socket, 'socket', return_value=listener):
            with self.assertRaises(Finished):
                lp.listener_worker()
        return client, [json.loads(line) for line in sink.getvalue().splitlines()]

    @requirements('G4E4A-1', 'G4E4A-6')
    def test_listener_peer_refusal_precedes_read_and_is_not_recorded_twice(self):
        client, frames = self.listener([{'refused': True, 'recorded': True}, {}])
        client.makefile.assert_not_called()
        self.assertEqual(['peer'], [row['op'] for row in frames if 'op' in row])
        self.assertIn(b'403 Forbidden', client.sendall.call_args.args[0])

    @requirements('G4E4A-6')
    def test_listener_owner_connect_refusal_is_not_recorded_twice(self):
        _, frames = self.listener([{}, {'refused': True, 'recorded': True}, {}])
        self.assertEqual(['peer', 'connect'], [row['op'] for row in frames if 'op' in row])

    @requirements('G4E4A-6')
    def test_listener_owner_forward_refusal_is_not_recorded_twice(self):
        _, frames = self.listener([{}, {'host': 'api.openai.com'}, {'refused': True, 'recorded': True}, {}])
        self.assertEqual(['peer', 'connect', 'forward'], [row['op'] for row in frames if 'op' in row])

    @requirements('G4E4A-6')
    def test_listener_local_parse_failure_still_records_once(self):
        _, frames = self.listener([{}, {'refused': True}, {}], malformed=True)
        self.assertEqual(1, sum(row.get('op') == 'record' for row in frames))

    @requirements('G4E4A-6')
    def test_malformed_rpc_is_not_falsely_acknowledged_as_recorded(self):
        process = lp.ListenerProcess.__new__(lp.ListenerProcess)
        process.owner = mock.Mock(transport=self.transport)
        for frame in ({'op': 'connect', 'peer': 'peer', 'head': 'not hex'},
                      {'op': 'forward', 'peer': 'peer'}, {'op': 'peer'}):
            with self.subTest(frame=frame):
                reply = process.handle(frame)
                self.assertTrue(reply['refused'])
                self.assertFalse(reply.get('recorded', False))
        self.transport.record.assert_not_called()

    @requirements('G4E4A-6')
    def test_owner_connect_record_oserror_does_not_request_second_refusal(self):
        self.activate()
        owner = fixtures.container_launch.TrustedRunOwner.__new__(fixtures.container_launch.TrustedRunOwner)
        owner.token, owner.audit_required = 'synthetic', False
        owner.record_log = ep.RecordLog(str(self.root))
        self.transport.record = owner.record_attempt
        owner.transport = self.transport
        process = lp.ListenerProcess.__new__(lp.ListenerProcess)
        process.owner = owner
        with mock.patch.object(owner.record_log, '_write', side_effect=OSError('synthetic unsafe main')):
            reply = process.handle({'op': 'connect', 'peer': 'untrusted',
                'head': b'CONNECT api.openai.com:443 HTTP/1.1\r\n\r\n'.hex()})
        self.assertEqual({'refused': True, 'recorded': True}, reply)
        self.assertTrue(owner.audit_required)
        self.assertEqual(1, len(ep.read_records(str(self.root))))

    @requirements('G4E4A-1', 'G4E4A-6')
    def test_production_peer_rpc_records_once_and_marks_refusal(self):
        self.activate()
        process = lp.ListenerProcess.__new__(lp.ListenerProcess)
        process.owner = mock.Mock(transport=self.transport)
        reply = process.handle({'op': 'peer', 'peer': 'untrusted'})
        self.assertEqual({'refused': True, 'recorded': True}, reply)
        self.transport.record.assert_called_once_with('untrusted', '', 'deny', 'CONNECT refused')


class RecordTests(unittest.TestCase):
    __why_not_scenario__ = 'Real temporary synthetic record files and deterministic lock contention; no services.'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    @requirements('G4E4A-3')
    def test_record_limit_valueerror_becomes_one_named_refusal(self):
        log = ep.RecordLog(str(self.root))
        proxy = ep.EgressProxy.__new__(ep.EgressProxy)
        proxy.log = log
        with mock.patch.object(log, '_write', side_effect=ValueError('synthetic record limit')):
            self.assertFalse(proxy._record('run', 'peer', 'host', 443, 'allow', 'policy'))
        rows = ep.read_records(str(self.root))
        self.assertEqual(1, len(rows))
        self.assertEqual('record_limit_invalid', rows[0]['reason_code'])
        self.assertEqual('deny', rows[0]['decision'])


    @requirements('G4E4A-3')
    def test_oversized_record_refuses_once_and_next_record_recovers(self):
        log = ep.RecordLog(str(self.root), 1024)
        proxy = ep.EgressProxy.__new__(ep.EgressProxy)
        proxy.log = log
        self.assertFalse(proxy._record('run', 'peer', 'host', 443, 'allow', 'x' * 2048))
        rows = ep.read_records(str(self.root))
        self.assertEqual(1, len(rows))
        self.assertEqual('record_limit_invalid', rows[0]['reason_code'])
        self.assertEqual('deny', rows[0]['decision'])
        self.assertLessEqual(Path(log.path + '.refused').stat().st_size, 1024)
        self.assertTrue(proxy._record('next', 'peer', 'host', 443, 'deny', 'policy'))
        self.assertEqual(['run', 'next'], [row['run'] for row in ep.read_records(str(self.root))])
        for _ in range(12):
            self.assertTrue(proxy._record('next', 'peer', 'host', 443, 'deny', 'policy'))
        self.assertTrue(Path(log.path + '.1').exists())
        for path in (log.path, log.path + '.1', log.path + '.refused'):
            self.assertLessEqual(Path(path).stat().st_size, 1024)

    @requirements('G4E4A-3', 'G4E4A-6')
    def test_production_owner_marks_audit_and_does_not_duplicate_limit_refusal(self):
        owner = fixtures.container_launch.TrustedRunOwner.__new__(fixtures.container_launch.TrustedRunOwner)
        owner.token, owner.audit_required = 'synthetic', False
        owner.record_log = ep.RecordLog(str(self.root))
        with mock.patch.object(owner.record_log, '_write', side_effect=ValueError('synthetic record limit')):
            with self.assertRaises(OSError) as caught:
                owner.record_attempt('peer', 'host', 'allow', 'policy')
        self.assertTrue(owner.audit_required)
        self.assertTrue(caught.exception.refusal_recorded)
        rows = ep.read_records(str(self.root))
        self.assertEqual(1, len(rows))
        self.assertEqual('record_limit_invalid', rows[0]['reason_code'])

    @requirements('G4E4A-3', 'G4E4A-7')
    def test_limit_refusal_is_bounded_with_escaped_fields_and_never_truncates_identity(self):
        log = ep.RecordLog(str(self.root), 1024)
        row = {key: '\\' * 256 for key in ('time', 'run', 'client', 'host', 'completion_id')}
        row.update(reason='x' * 2048, decision='allow')
        with self.assertRaises(OSError) as caught:
            log.write(row, completed=True)
        self.assertTrue(caught.exception.refusal_recorded)
        self.assertFalse(caught.exception.completion_recorded)
        rows = ep.read_records(str(self.root))
        self.assertEqual(1, len(rows))
        self.assertNotIn('completion_id', rows[0])
        self.assertEqual('record_limit_invalid', rows[0]['reason_code'])
        self.assertLessEqual(Path(log.path + '.refused').stat().st_size, 1024)

    @requirements('G4E4A-3')
    def test_cli_invalid_and_conflicting_record_limits_refuse_without_listener(self):
        for name, limit in (('invalid', '1'), ('conflicting', '4096')):
            with self.subTest(name=name):
                directory = self.root / name
                directory.mkdir()
                writer = ep.RecordLog.shared(str(directory), 2048) if name == 'conflicting' else None
                output = mock.Mock()
                with mock.patch.object(ep.signal, 'signal'), mock.patch.object(ep.socket, 'socket') as socket_factory:
                    self.assertEqual(2, ep.main(['--records', str(directory), '--max-bytes', limit], out=output))
                socket_factory.assert_not_called()
                output.assert_called_once_with('record_limit_invalid')
                rows = ep.read_records(str(directory))
                self.assertEqual(1, len(rows))
                self.assertEqual('record_limit_invalid', rows[0]['reason_code'])
                self.assertEqual('deny', rows[0]['decision'])
                if writer is not None:
                    self.assertIs(writer, ep.RecordLog.shared(str(directory), 2048))

    @requirements('G4E4A-4')
    def test_relative_and_absolute_paths_share_stable_absolute_writer(self):
        relative = os.path.relpath(self.root)
        writer = ep.RecordLog.shared(relative)
        self.assertIs(writer, ep.RecordLog.shared(str(self.root)))
        self.assertEqual(os.path.join(os.path.abspath(relative), ep.RECORD_FILE), writer.path)
        with self.assertRaises(ValueError):
            ep.RecordLog.shared(str(self.root), 2048)

    @requirements('G4E4A-5')
    def test_read_records_keeps_cross_destination_append_order(self):
        log = ep.RecordLog(str(self.root), 1024)
        for n in range(8):
            row = {'run': 'run', 'n': n, 'padding': 'x' * 200, 'time': 'same'}
            if n % 2:
                log.write_refusal(row)
            else:
                log.write(row)
        self.assertTrue(Path(log.path + '.1').exists())
        self.assertTrue(Path(log.path + '.refused.1').exists())
        expected = list(range(8))
        for listing in (list(self.root.iterdir()), list(reversed(list(self.root.iterdir())))):
            with mock.patch.object(ep.os, 'listdir', return_value=[p.name for p in listing]):
                self.assertEqual(expected, [row['n'] for row in ep.read_records(str(self.root))])
                self.assertEqual(expected, [row['n'] for row in ep.read_records(str(self.root), 'run')])
                self.assertEqual([], ep.read_records(str(self.root), 'absent'))

    @requirements('G4E4A-7')
    def test_completion_uses_identity_and_never_reason_or_body_text(self):
        log = ep.RecordLog(str(self.root))
        for n, changes in enumerate(({'reason': 'provider request completed'},
                                     {'body': 'provider request completed'},
                                     {'message': 'provider request completed'},
                                     {'completion_id': 'structured', 'reason': 'changed wording'})):
            row = {'run': str(n), 'decision': 'allow', **changes}
            with mock.patch.object(log, '_write', side_effect=TimeoutError('synthetic')):
                with self.assertRaises(TimeoutError):
                    log.write(row, completed=True)
        rows = ep.read_records(str(self.root))
        self.assertEqual(['deny', 'deny', 'deny', 'allow'], [row['decision'] for row in rows])
        self.assertEqual(4, len(rows))

    @requirements('G4E4A-7', 'G4E4A-9')
    def test_invalid_completion_fields_do_not_deduplicate_ordinary_attempts(self):
        for index, identity in enumerate(('', 0, [], {}, None)):
            with self.subTest(identity=identity):
                directory = self.root / str(index)
                directory.mkdir()
                log = ep.RecordLog(str(directory))
                for n in range(2):
                    with mock.patch.object(log, '_write', side_effect=TimeoutError('synthetic')):
                        with self.assertRaises(TimeoutError):
                            log.write({'run': str(n), 'completion_id': identity, 'decision': 'allow'}, completed=True)
                rows = ep.read_records(str(directory))
                self.assertEqual(['0', '1'], [row['run'] for row in rows])
                self.assertTrue(all(row['decision'] == 'deny' for row in rows))

    @requirements('G4E4A-8')
    def test_record_lock_is_outermost_and_fallback_is_independent(self):
        log = ep.RecordLog(str(self.root))
        events = []
        class Lock:
            def __init__(self, name):
                self.name = name
            def acquire(self, **kwargs):
                events.append(self.name)
                return True
            def release(self):
                events.append('/' + self.name)
        log.lock, log._writer = Lock('record.lock'), Lock('writer')
        with mock.patch.object(log, '_persist', side_effect=lambda *args: events.append('persist')):
            log._write({'run': 'main'})
        self.assertEqual(['record.lock', 'writer', 'persist', '/writer', '/record.lock'], events)
        events.clear()
        log.write_refusal({'run': 'independent'})
        self.assertEqual([], events)

    @requirements('G4E4A-9')
    def test_competing_shared_writer_cannot_append_under_held_outer_lock(self):
        log = ep.RecordLog.shared(str(self.root))
        peer = ep.RecordLog.shared(os.path.relpath(self.root))
        entered, done, errors = threading.Event(), threading.Event(), []
        def compete():
            entered.set()
            try:
                peer.write({'run': 'competitor'})
            except Exception as exc:
                errors.append(exc)
            finally:
                done.set()
        log.lock.acquire()
        worker = threading.Thread(target=compete)
        try:
            worker.start()
            self.assertTrue(entered.wait(1))
            self.assertFalse(done.wait(.03))
            self.assertEqual([], ep.read_records(str(self.root)))
        finally:
            log.lock.release()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual([], errors)
        self.assertEqual(['competitor'], [row['run'] for row in ep.read_records(str(self.root))])

    @requirements('G4E4A-9')
    def test_malformed_and_nonobject_rows_do_not_hide_following_valid_rows(self):
        (self.root / ep.RECORD_FILE).write_text('bad\n[]\nnull\n{"run":"valid"}\n')
        self.assertEqual([{'run': 'valid'}], ep.read_records(str(self.root)))
