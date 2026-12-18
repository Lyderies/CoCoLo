"""UAB6 proxy regressions; synthetic streams, credentials and private records only."""
import io
import json
import os
import stat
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
        boundary = threading.Event()
        joins = []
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
            thread = thread_type(*args, **kwargs)
            if kwargs.get('name') == 'trusted-login-complete':
                original_join = thread.join
                def join(timeout=None):
                    joins.append(thread)
                    boundary.set()
                    return original_join(timeout)
                thread.join = join
            return thread
        def request():
            try:
                results.append(self.request())
            except Exception as exc:
                errors.append(type(exc).__name__)
            finally:
                returned.set()
                boundary.set()
        caller = thread_type(target=request)
        with mock.patch.object(lp.threading, 'Thread', side_effect=thread_factory):
            try:
                caller.start()
                self.assertTrue(helper_done.wait(1))
                self.assertTrue(boundary.wait(1))
                self.assertTrue(joins, 'caller must join the held completion helper before returning')
                self.assertFalse(returned.is_set())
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

    @requirements('G4E4A-6')
    def test_forward_acknowledges_only_durable_initial_record(self):
        self.activate()
        process = lp.ListenerProcess.__new__(lp.ListenerProcess)
        process.owner = mock.Mock(transport=self.transport)
        frame = {'op': 'forward', 'peer': 'untrusted', 'host': 'api.openai.com',
                 'method': 'POST', 'path': '/v1/responses', 'headers': {}, 'body': ''}
        for durable in (False, True):
            with self.subTest(durable=durable):
                error = OSError('synthetic recorder failure')
                error.refusal_recorded = durable
                self.transport.record = mock.Mock(side_effect=error)
                reply = process.handle(frame)
                self.assertTrue(reply['refused'])
                self.assertEqual(durable, reply.get('recorded', False))
        self.transport.record = None
        self.assertFalse(process.handle(frame).get('recorded', False))

    @requirements('G4E4A-6')
    def test_peer_and_connect_rpc_retry_unless_recorder_is_durable(self):
        self.activate()
        process = lp.ListenerProcess.__new__(lp.ListenerProcess)
        process.owner = mock.Mock(transport=self.transport)
        for operation in ('peer', 'connect'):
            for outcome in ('missing', 'failed', 'durable-error', 'success'):
                with self.subTest(operation=operation, outcome=outcome):
                    error = OSError('synthetic recorder failure')
                    error.refusal_recorded = outcome == 'durable-error'
                    self.transport.record = (None if outcome == 'missing' else
                        mock.Mock(side_effect=error if outcome != 'success' else None))
                    frame = {'op': operation, 'peer': 'untrusted',
                             'head': b'CONNECT api.openai.com:443 HTTP/1.1\r\n\r\n'.hex()}
                    reply = process.handle(frame)
                    durable = outcome in ('durable-error', 'success')
                    self.assertEqual({'refused': True, **({'recorded': True} if durable else {})}, reply)
                    # Feed the actual owner RPC reply through the production listener.
                    replies = ([{}] if operation == 'connect' else []) + [reply, {}]
                    client, frames = self.listener(replies)
                    expected = (['peer', 'connect'] if operation == 'connect' else ['peer'])
                    self.assertEqual(expected + ([] if durable else ['record']),
                                     [row['op'] for row in frames if 'op' in row])
                    if operation == 'peer':
                        client.makefile.assert_not_called()



class RecordTests(unittest.TestCase):
    __why_not_scenario__ = 'Real temporary synthetic record files and deterministic lock contention; no services.'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    @requirements('G4E4A-5')
    def test_rotation_directory_contract_without_listener(self):
        # The rotation contract needs only synthetic storage; run the original
        # assertions without LocalProxyCase's unrelated socket setup.
        from tests.test_run_network import RecordTests
        contract = RecordTests('test_the_record_is_bounded_by_rotation')
        contract.records = str(self.root)
        contract.test_the_record_is_bounded_by_rotation()

    @requirements('G4E4A-6')
    def test_main_oserror_marks_only_durable_refusal_fallback(self):
        for failed in (False, True):
            with self.subTest(failed=failed), tempfile.TemporaryDirectory() as directory:
                log = ep.RecordLog(directory)
                with mock.patch.object(log, '_write', side_effect=OSError('synthetic main error')), \
                        mock.patch.object(log, 'write_refusal', wraps=log.write_refusal,
                                          side_effect=OSError('synthetic fallback error') if failed else None):
                    with self.assertRaises(OSError) as caught:
                        log.write({'run': 'refused'})
                self.assertEqual(not failed, getattr(caught.exception, 'refusal_recorded', False))
                self.assertEqual(0 if failed else 1, len(ep.read_records(directory)))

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
        self.assertEqual(expected, [row['n'] for row in ep.read_records(str(self.root))])
        self.assertEqual(expected, [row['n'] for row in ep.read_records(str(self.root), 'run')])
        self.assertEqual([], ep.read_records(str(self.root), 'absent'))
        self.assertEqual(expected, [row['n'] for row in ep.read_records(str(self.root))])

    @requirements('G4E4A-5')
    def test_equal_clocks_and_restart_keep_strict_cross_destination_order(self):
        for clocks in ((100, 100, 100, 100), (100000, 100001, 1, 2)):
            with self.subTest(clocks=clocks), tempfile.TemporaryDirectory() as directory:
                with mock.patch.object(ep.time, 'monotonic_ns', side_effect=clocks):
                    for n in range(4):
                        # Distinct writer instances model restart: no instance counter survives.
                        log = ep.RecordLog(directory)
                        (log.write_refusal if n % 2 else log.write)({'run': 'run', 'n': n})
                rows = ep.read_records(directory)
                self.assertEqual(list(range(4)), [row['n'] for row in rows])
                sequences = []
                for name in (ep.RECORD_FILE, ep.RECORD_FILE + '.refused'):
                    sequences.extend(json.loads(line)['_record_sequence'] for line in
                                     Path(directory, name).read_text().splitlines())
                self.assertEqual(4, len(set(sequences)))

    @requirements('G4E4A-5')
    def test_retained_rows_recover_stale_or_missing_counter_after_restart(self):
        for counter in (None, b'00000000000000000000000000000001\n'):
            with self.subTest(counter=counter), tempfile.TemporaryDirectory() as directory:
                # Existing clock-only format is also the recovery source after a
                # crash loses a counter rename but retains an fsynced row.
                Path(directory, ep.RECORD_FILE).write_text(
                    json.dumps({'run': 'old', '_record_sequence': 9000}) + '\n')
                if counter is not None:
                    Path(directory, ep.RECORD_FILE + '.sequence').write_bytes(counter)
                with mock.patch.object(ep.time, 'monotonic_ns', return_value=1):
                    ep.RecordLog(directory).write_refusal({'run': 'new'})
                self.assertEqual(['old', 'new'], [row['run'] for row in ep.read_records(directory)])
                row = json.loads(Path(directory, ep.RECORD_FILE + '.refused').read_text())
                self.assertEqual(9001, row['_record_sequence'])

    @requirements('G4E4A-5')
    def test_invalid_and_unreadable_counters_recover_on_both_destinations(self):
        for counter in (b'', b'garbage', b'0000000000000000', 'unreadable'):
            with self.subTest(counter=counter), tempfile.TemporaryDirectory() as directory:
                path = Path(directory, ep.RECORD_FILE)
                path.write_text(json.dumps({'run': 'old', '_record_sequence': 9000}) + '\n')
                Path(str(path) + '.sequence').write_bytes(counter if isinstance(counter, bytes) else b'')
                pread = os.pread
                def read(fd, size, offset):
                    if counter == 'unreadable' and os.fstat(fd).st_ino == Path(str(path) + '.sequence').stat().st_ino:
                        raise OSError('synthetic unreadable counter')
                    return pread(fd, size, offset)
                with mock.patch.object(ep.time, 'monotonic_ns', return_value=1):
                    with mock.patch.object(ep.os, 'pread', side_effect=read):
                        ep.RecordLog(directory).write({'run': 'main'})
                    ep.RecordLog(directory).write_refusal({'run': 'refusal'})
                self.assertEqual(['old', 'main', 'refusal'], [r['run'] for r in ep.read_records(directory)])
                self.assertEqual(9002, int(Path(str(path) + '.sequence').read_bytes()))

    @requirements('G4E4A-5')
    def test_counter_is_synced_before_rename_and_directory_before_append(self):
        log = ep.RecordLog(str(self.root))
        events = []
        sync, replace, append = os.fsync, os.replace, log._append
        def fsync(fd):
            events.append('temp-sync' if Path(log.path + '.sequence.pending').exists() else 'dir-sync')
            return sync(fd)
        def rename(source, destination):
            events.append('rename')
            return replace(source, destination)
        def row(path, data):
            events.append('append')
            return append(path, data)
        with mock.patch.object(ep.os, 'fsync', side_effect=fsync), \
                mock.patch.object(ep.os, 'replace', side_effect=rename), \
                mock.patch.object(log, '_append', side_effect=row):
            log.write({'run': 'healthy'})
        self.assertEqual(['temp-sync', 'rename', 'dir-sync', 'append'], events[:4])

    @requirements('G4E4A-5', 'G4E4A-9')
    def test_fifo_recovery_scan_never_blocks_main_or_refusal(self):
        for suffix in ('.1', '.refused.1'):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as directory:
                log = ep.RecordLog(directory)
                fifo = log.path + suffix
                os.mkfifo(fifo, 0o600)
                self.assert_fifo_safe(fifo, lambda: (
                    log.write({'run': 'main'}), log.write_refusal({'run': 'refusal'})))
                self.assertEqual('main', json.loads(Path(log.path).read_text())['run'])
                self.assertEqual('refusal', json.loads(Path(log.path + '.refused').read_text())['run'])

    def assert_fifo_safe(self, fifo, operation):
        # Fail at the unsafe boundary BEFORE calling a potentially blocking API.
        # The event proves the FIFO was encountered, rather than inferring safety
        # from a wall-clock wait. All permitted opens still use the real FIFO.
        encountered = threading.Event()
        opened, fdopen, builtin_open = os.open, os.fdopen, open
        def safe_open(path, flags, *args, **kwargs):
            if os.fspath(path) == fifo:
                encountered.set()
                self.assertTrue(flags & os.O_NONBLOCK, 'FIFO open must be nonblocking')
                self.assertTrue(flags & os.O_NOFOLLOW, 'retained open must not follow symlinks')
            return opened(path, flags, *args, **kwargs)
        def safe_fdopen(fd, *args, **kwargs):
            self.assertTrue(stat.S_ISREG(os.fstat(fd).st_mode), 'non-regular fd reached a read')
            return fdopen(fd, *args, **kwargs)
        def safe_builtin_open(path, *args, **kwargs):
            self.assertNotEqual(fifo, os.fspath(path), 'retained FIFO bypassed safe open')
            return builtin_open(path, *args, **kwargs)
        done, errors = threading.Event(), []
        def run():
            try:
                operation()
            except Exception as exc:
                errors.append(exc)
            finally:
                done.set()
        worker = threading.Thread(target=run, daemon=True)
        with mock.patch.object(ep.os, 'open', side_effect=safe_open), \
                mock.patch.object(ep.os, 'fdopen', side_effect=safe_fdopen), \
                mock.patch('builtins.open', side_effect=safe_builtin_open):
            worker.start()
            worker.join(2)  # cleanup guard only; boundary assertions prove safety
        self.assertFalse(worker.is_alive())
        self.assertTrue(done.is_set())
        self.assertEqual([], errors)
        self.assertTrue(encountered.is_set(), 'retained FIFO was not examined')

    @requirements('G4E4A-5', 'G4E4A-9')
    def test_completion_write_skips_retained_fifo_on_both_destinations(self):
        for refusal in (False, True):
            with self.subTest(refusal=refusal), tempfile.TemporaryDirectory() as directory:
                log = ep.RecordLog(directory)
                fifo = log.path + '.1'
                os.mkfifo(fifo, 0o600)
                write = log.write_refusal if refusal else log.write
                self.assert_fifo_safe(fifo, lambda: write({'run': 'healthy', 'completion_id': 'synthetic-id'}))
                path = log.path + ('.refused' if refusal else '')
                self.assertEqual('synthetic-id', json.loads(Path(path).read_text())['completion_id'])

    @requirements('G4E4A-5', 'G4E4A-9')
    def test_read_records_skips_retained_fifo_without_blocking(self):
        log = ep.RecordLog(str(self.root))
        fifo = log.path + '.1'
        os.mkfifo(fifo, 0o600)
        log.write({'run': 'healthy'})
        rows = []
        self.assert_fifo_safe(fifo, lambda: rows.extend(ep.read_records(str(self.root))))
        self.assertEqual(['healthy'], [row['run'] for row in rows])

    @requirements('G4E4A-5', 'G4E4A-9')
    def test_completion_write_skips_recursive_retained_json_on_both_destinations(self):
        for refusal in (False, True):
            with self.subTest(refusal=refusal), tempfile.TemporaryDirectory() as directory:
                log = ep.RecordLog(directory)
                nested_line = '[' * 2000 + '0' + ']' * 2000 + '\n'
                Path(log.path + '.1').write_text(nested_line)
                loads, observed = json.loads, []
                def decode(line):
                    if line == nested_line or line == nested_line.encode():
                        observed.append(True)
                        raise RecursionError('synthetic nested JSON decoder limit')
                    return loads(line)
                with mock.patch.object(ep.json, 'loads', side_effect=decode):
                    write = log.write_refusal if refusal else log.write
                    write({'run': 'healthy', 'completion_id': 'synthetic-id'})
                    self.assertEqual(['healthy'], [row['run'] for row in ep.read_records(directory)])
                self.assertTrue(observed)
                path = log.path + ('.refused' if refusal else '')
                self.assertEqual('synthetic-id', loads(Path(path).read_text())['completion_id'])

    @requirements('G4E4A-5', 'G4E4A-9')
    def test_nested_json_recovery_line_does_not_stop_healthy_write(self):
        log = ep.RecordLog(str(self.root))
        depth = 2000
        Path(log.path).write_text('[' * depth + '0' + ']' * depth + '\n' +
                                  json.dumps({'run': 'old', '_record_sequence': 9000}) + '\n')
        loads = json.loads
        nested = []
        def decode(line):
            if line.startswith((b'[' if isinstance(line, bytes) else '[') * depth):
                nested.append(True)
                # Python 3.14's iterative decoder can accept this fixture;
                # model the recursion failure on supported recursive decoders.
                raise RecursionError('synthetic nested JSON decoder limit')
            return loads(line)
        with mock.patch.object(ep.time, 'monotonic_ns', return_value=1), \
                mock.patch.object(ep.json, 'loads', side_effect=decode):
            log.write({'run': 'main'})
            log.write_refusal({'run': 'refusal'})
            self.assertEqual(['old', 'main', 'refusal'], [r['run'] for r in ep.read_records(str(self.root))])
        self.assertTrue(nested)
        self.assertEqual(9002, int(Path(log.path + '.sequence').read_bytes()))

    @requirements('G4E4A-5', 'G4E4A-6')
    def test_counter_sync_failure_before_row_refuses_then_recovers(self):
        for target in ('temp', 'directory'):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                log = ep.RecordLog(directory)
                sync = os.fsync
                faults = []
                def fail_metadata(fd):
                    if ((target == 'directory' and stat.S_ISDIR(os.fstat(fd).st_mode)) or
                            (target == 'temp' and Path(log.path + '.sequence.pending').exists())):
                        faults.append(target)
                        raise OSError('synthetic reservation sync failure')
                    return sync(fd)
                with mock.patch.object(ep.os, 'fsync', side_effect=fail_metadata), \
                        mock.patch.object(ep.sys, 'stderr', new_callable=io.StringIO):
                    with self.assertRaises(OSError) as caught:
                        log.write({'run': 'failed'})
                self.assertTrue(faults)
                self.assertFalse(getattr(caught.exception, 'refusal_recorded', False))
                self.assertEqual([], ep.read_records(directory))
                ep.RecordLog(directory).write({'run': 'main'})
                ep.RecordLog(directory).write_refusal({'run': 'refusal'})
                self.assertEqual(['main', 'refusal'], [r['run'] for r in ep.read_records(directory)])
                self.assertFalse(Path(log.path + '.sequence.pending').exists())

    @requirements('G4E4A-5', 'G4E4A-8')
    def test_row_sync_stall_keeps_independent_refusal_persistence(self):
        log = ep.RecordLog(str(self.root))
        entered, release = threading.Event(), threading.Event()
        sync = os.fsync
        errors = []
        def stall_row(fd):
            if Path(log.path).exists() and os.fstat(fd).st_ino == Path(log.path).stat().st_ino:
                entered.set()
                if not release.wait(2):
                    raise OSError('synthetic row sync was not released')
            return sync(fd)
        def persist():
            try:
                log._write({'run': 'main'})
            except Exception as exc:
                errors.append(exc)
        worker = threading.Thread(target=persist)
        with mock.patch.object(ep.os, 'fsync', side_effect=stall_row):
            try:
                worker.start()
                self.assertTrue(entered.wait(1))
                ep.RecordLog(str(self.root)).write_refusal({'run': 'refusal'})
                self.assertFalse(release.is_set())
                self.assertEqual('refusal', json.loads(Path(log.path + '.refused').read_text())['run'])
            finally:
                release.set()
                worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual([], errors)
        self.assertEqual(['main', 'refusal'], [r['run'] for r in ep.read_records(str(self.root))])

    @requirements('G4E4A-5', 'G4E4A-6', 'G4E4A-9')
    def test_row_sync_and_rollback_failure_reconciles_one_completion(self):
        for destination in ('main', 'refusal'):
            with self.subTest(destination=destination), tempfile.TemporaryDirectory() as directory:
                log = ep.RecordLog(directory)
                path = log.path + ('.refused' if destination == 'refusal' else '')
                row = {'run': 'completed', 'completion_id': 'synthetic-completion', 'decision': 'allow'}
                sync = os.fsync
                faults = []
                def fail_row(fd):
                    if Path(path).exists() and os.fstat(fd).st_ino == Path(path).stat().st_ino:
                        faults.append(True)
                        raise OSError('synthetic row sync failure')
                    return sync(fd)
                with mock.patch.object(ep.os, 'fsync', side_effect=fail_row), \
                        mock.patch.object(ep.os, 'ftruncate', side_effect=OSError('synthetic rollback failure')), \
                        mock.patch.object(ep.sys, 'stderr', new_callable=io.StringIO):
                    with self.assertRaises(OSError):
                        (log._write if destination == 'main' else log.write_refusal)(row)
                self.assertTrue(faults)
                self.assertTrue(log._uncertain)
                self.assertEqual(1, len(ep.read_records(directory)))
                (log._write if destination == 'main' else log.write_refusal)(row)
                self.assertFalse(log._uncertain)
                ep.RecordLog(directory).write(row)
                rows = ep.read_records(directory)
                self.assertEqual(1, len(rows))
                self.assertEqual('synthetic-completion', rows[0]['completion_id'])
                self.assertEqual('allow', rows[0]['decision'])

    @requirements('G4E4A-5', 'G4E4A-9')
    def test_short_sequence_reservation_refuses_then_next_writer_recovers(self):
        log = ep.RecordLog(str(self.root))
        write = os.pwrite
        with mock.patch.object(ep.os, 'pwrite', side_effect=lambda fd, data, offset: write(fd, data[:7], offset)):
            with self.assertRaises(OSError):
                log.write({'run': 'failed'})
        self.assertEqual([], ep.read_records(str(self.root)))
        ep.RecordLog(str(self.root)).write({'run': 'healthy'})
        self.assertEqual(['healthy'], [row['run'] for row in ep.read_records(str(self.root))])
        self.assertFalse(Path(log.path + '.sequence.pending').exists())
        self.assertEqual(33, Path(log.path + '.sequence').stat().st_size)

    @requirements('G4E4A-5', 'G4E4A-6')
    def test_counter_sync_failure_does_not_invalidate_durable_row(self):
        log = ep.RecordLog(str(self.root))
        sync = os.fsync
        failed = []
        def fail_counter(fd):
            if Path(log.path + '.sequence').exists() and os.fstat(fd).st_ino == os.stat(log.path + '.sequence').st_ino:
                failed.append(True)
                raise OSError('synthetic counter metadata sync failure')
            return sync(fd)
        with mock.patch.object(ep.os, 'fsync', side_effect=fail_counter):
            log.write({'run': 'durable'})
        self.assertTrue(failed)
        with mock.patch.object(ep.time, 'monotonic_ns', return_value=1):
            ep.RecordLog(str(self.root)).write_refusal({'run': 'next'})
        self.assertEqual(['durable', 'next'], [row['run'] for row in ep.read_records(str(self.root))])

    @requirements('G4E4A-3', 'G4E4A-7')
    def test_timeout_refusal_maximum_escaped_summary_fits(self):
        log = ep.RecordLog(str(self.root), 1024)
        row = {key: '\\' * 256 for key in ('time', 'run', 'client', 'host')}
        row.update(completion_id='\\' * 127, reason='x' * 2048, decision='allow')
        with mock.patch.object(log, '_write', side_effect=TimeoutError('synthetic')):
            with self.assertRaises(TimeoutError) as caught:
                log.write(row)
        self.assertTrue(caught.exception.refusal_recorded)
        rows = ep.read_records(str(self.root))
        self.assertEqual(1, len(rows))
        self.assertEqual(row['completion_id'], rows[0]['completion_id'])
        self.assertEqual('record_limit_invalid', rows[0]['reason_code'])
        self.assertLessEqual(Path(log.path + '.refused').stat().st_size, 1024)

    @requirements('G4E4A-3', 'G4E4A-8')
    def test_main_timeout_refusal_overflow_is_bounded_and_durable(self):
        for padding in (850, 2048):
            with self.subTest(padding=padding), tempfile.TemporaryDirectory() as directory:
                log = ep.RecordLog(directory, 1024)
                row = {'run': 'synthetic', 'reason': 'x' * padding, 'decision': 'allow'}
                if padding == 850:
                    self.assertLess(len(json.dumps(row)) + 80, 1024)
                log.lock.acquire()
                try:
                    with self.assertRaises(TimeoutError) as caught:
                        log.write(row, deadline=ep.time.monotonic() + .02)
                finally:
                    log.lock.release()
                self.assertTrue(caught.exception.refusal_recorded)
                rows = ep.read_records(directory)
                self.assertEqual(1, len(rows))
                self.assertEqual('record_limit_invalid', rows[0]['reason_code'])
                self.assertTrue(rows[0]['audit_required'])
                self.assertEqual('deny', rows[0]['decision'])
                self.assertLessEqual(Path(log.path + '.refused').stat().st_size, 1024)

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
        boundary, done, errors = threading.Event(), threading.Event(), []
        raw_lock = log.lock
        blocked = []
        class ObservedLock:
            def acquire(self, **kwargs):
                if raw_lock.acquire(blocking=False):
                    return True
                blocked.append(True)
                boundary.set()
                return raw_lock.acquire(**kwargs)
            def release(self):
                raw_lock.release()
        log.lock = ObservedLock()
        original_persist = log._persist
        def persist(*args):
            boundary.set()
            return original_persist(*args)
        log._persist = persist
        def compete():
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
            self.assertTrue(boundary.wait(1))
            self.assertEqual([True], blocked, 'competitor must encounter the held outer lock')
            self.assertFalse(done.is_set())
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
