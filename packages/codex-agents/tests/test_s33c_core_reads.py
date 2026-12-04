"""S33c TERM-8/9/d309: in-process capacity reads, never live services/sockets."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from tests.core_api_support import CoreCase
from test_framework import requirements


class CapacityReadsTests(CoreCase):
    start_service = False
    __why_not_scenario__ = 'In-process dispatch/scopes; replace the service reader to prohibit sockets.'

    def setUp(self):
        super().setUp()
        self.service = self.mod.CoreService(self.records, self.socket, project_root=self.dir, state_root=self.dir / 'state')

    def client(self, scope='read'):
        client = self.mod.in_process(self.service, self.mod._mint_token(self.records, scope))
        self.addCleanup(client.close)
        client.call('initialize', {'protocol': '1.0'})
        return client

    @requirements('TERM-9')
    def test_capacity_all_read_scopes_and_plain_bottleneck(self):
        raw = {'results': {'live': 8, 'limit': 8}, 'orchestrations': {'live': 1, 'limit': 4},
               'run_slots': {'stuck': 1, 'limit': 6, 'cleanup_pending': 0}}
        with patch('codex_agents.client_runtime.capacity_report_client', return_value=raw) as read:
            for scope in self.mod.SCOPES:
                reply = self.client(scope).call('health.get', {'include_capacity': True})
                self.assertEqual(raw, reply['capacity'])
                self.assertIn('results', ' '.join(reply['bottlenecks']))
                self.assertIn('run slot', ' '.join(reply['bottlenecks']))
            self.assertEqual(self.dir, read.call_args.args[1])
        self.assertEqual('read', self.client().call('schema.get')['methods']['health.get']['scope'])

    @requirements('TERM-8', 'TERM-9')
    def test_pending_preparation_warning_persists_then_clears(self):
        raw = {'run_slots': {'stuck': 1, 'limit': 6, 'cleanup_pending': 1}}
        with patch('codex_agents.client_runtime.capacity_report_client', return_value=raw):
            client = self.client()
            for _ in range(2):
                warnings = client.call('health.get', {'include_capacity': True})['warnings']
                self.assertEqual('preparation_cleanup_pending', warnings[0]['code'])
                self.assertIn('retrying', warnings[0]['text'])
                self.assertNotIn(str(self.dir), json.dumps(warnings))
            raw['run_slots']['cleanup_pending'] = 0
            self.assertEqual([], client.call('health.get', {'include_capacity': True})['warnings'])

    @requirements('TERM-9')
    def test_unavailable_or_unbound_is_unknown(self):
        with patch('codex_agents.client_runtime.capacity_report_client', return_value=None):
            reply = self.client().call('health.get', {'include_capacity': True})
            self.assertEqual('unknown', reply['capacity'])
            self.assertEqual('unknown', reply['bottlenecks'])
        self.service.project_root = None
        with patch('codex_agents.client_runtime.capacity_report_client', side_effect=AssertionError('unbound read')):
            self.assertEqual('unknown', self.client().call('health.get', {'include_capacity': True})['capacity'])

    @requirements('TERM-9.R2.STARTUP')
    def test_main_real_argv_reaches_checked_project_and_real_capacity(self):
        (self.dir / 'state').mkdir(mode=0o700)
        from pathlib import Path
        from types import SimpleNamespace
        from codex_agents.collector_paths import _canonical_project_root
        from codex_agents.project_capacity_report import capacity_report
        from tests.test_project_orchestration import ProjectOrchestrationTests
        fixture = ProjectOrchestrationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.opened()
        expected = capacity_report(fixture.store)
        replies = []

        def hint(state, project):
            # Fake routing hint, but keep the real project-root validation that failed in production.
            self.assertEqual(self.dir.resolve(), _canonical_project_root(project))
            return SimpleNamespace(project_id=fixture.scope.project_id,
                                   runtime_digest=fixture.scope.runtime_digest), None, state.root / 'result.sock'

        def started(service):
            c = self.mod.in_process(service, self.mod._mint_token(self.records, 'read'))
            c.call('initialize', {'protocol': '1.0'})
            replies.append(c.call('health.get', {'include_capacity': True}))

        with patch('codex_agents.client_runtime.read_runtime_hint', side_effect=hint), \
                patch('codex_agents.client_runtime.enroll_clients'), \
                patch('codex_agents.history_api.HistoryClient.capacity_report', side_effect=lambda: capacity_report(fixture.store)), \
                patch.object(self.mod.CoreService, 'start', started), \
                patch('threading.Event.wait', return_value=True), patch('signal.signal'), \
                patch('socket.socket', side_effect=AssertionError('no sockets')):
            self.assertEqual(0, self.mod.main(['--records', str(self.records), '--socket', self.socket,
                '--project', str(self.dir), '--state-root', str(self.dir / 'state')]))
        self.assertEqual(expected, replies[0]['capacity'])
        self.assertIsInstance(Path(self.dir), Path)

    @requirements('TERM-9.R2.STARTUP')
    def test_capacity_failure_has_plain_content_free_reason(self):
        (self.dir / 'state').mkdir(mode=0o700)
        with patch('codex_agents.client_runtime.read_runtime_hint', side_effect=OSError('PRIVATE /secret gpt-xyz')):
            reply = self.client().call('health.get', {'include_capacity': True})
        self.assertEqual('unknown', reply['capacity'])
        self.assertIn('project service', reply['capacity_reason'])
        self.assertNotIn('PRIVATE', json.dumps(reply))
        self.assertNotIn('/secret', json.dumps(reply))

    @requirements('TERM-9.R2.CACHE')
    def test_capacity_cache_shared_bounded_and_failures_cached(self):
        self.service = self.mod.CoreService(self.records, self.socket, project_root=self.dir,
            state_root=self.dir / 'state', monotonic=self.clock)
        raw = {'results': {'live': 1, 'limit': 8}}
        clients = [self.client(scope) for scope in ('read', 'owner', 'agent')]
        with patch('codex_agents.client_runtime.capacity_report_client', return_value=raw) as read:
            for _ in range(10):
                for c in clients:
                    self.assertEqual(raw, c.call('health.get', {'include_capacity': True})['capacity'])
            self.assertEqual(1, read.call_count)
            self.clock.advance(7.9)
            clients[0].call('health.get', {'include_capacity': True})
            self.assertEqual(1, read.call_count)
            self.clock.advance(.2)
            read.return_value = None
            self.assertEqual('unknown', clients[1].call('health.get', {'include_capacity': True})['capacity'])
            for c in clients:
                c.call('health.get', {'include_capacity': True})
            self.assertEqual(2, read.call_count)
            self.clock.advance(8)
            read.return_value = raw
            self.assertEqual(raw, clients[2].call('health.get', {'include_capacity': True})['capacity'])
            self.assertEqual(3, read.call_count)

    @requirements('TERM-9.R2.CACHE')
    def test_core_reuses_enrollment_across_refreshes_and_releases_on_stop(self):
        (self.dir / 'state').mkdir(mode=0o700)
        from types import SimpleNamespace
        from codex_agents import service_transport
        self.service = self.mod.CoreService(self.records, self.socket, project_root=self.dir,
            state_root=self.dir / 'state', monotonic=self.clock)
        self.addCleanup(self.service.stop)
        scope = SimpleNamespace(project_id='prj_' + 'a' * 32, runtime_digest='b' * 64)
        # Enroll the real provider with disposable capability and routing data, never a live service.
        endpoint = self.dir / 'state' / 'result.sock'
        raw = {'results': {'live': 1, 'limit': 8}}
        proofs = []

        def exchange(history):
            line, withdraw = service_transport._preamble(endpoint, b'capacity-request')
            self.assertEqual(b'enrolled', line)
            return raw

        def enroll(key, role, label, generation, message, directory, **kw):
            proofs.append(message)
            return b'enrolled'

        scope.supervisor_generation = 1
        with patch('codex_agents.client_runtime.read_runtime_hint', return_value=(scope, None, endpoint)), \
                patch('codex_agents.client_runtime.read_capability', return_value=b'e' * 32), \
                patch('codex_agents.client_runtime.enrollment_preamble', side_effect=enroll), \
                patch('codex_agents.client_runtime.withdraw_proof') as withdraw, \
                patch('codex_agents.client_runtime.enroll_clients', wraps=__import__('codex_agents.client_runtime', fromlist=['enroll_clients']).enroll_clients) as enrollment, \
                patch('codex_agents.history_api.HistoryClient.capacity_report', autospec=True, side_effect=exchange), \
                patch('socket.socket', side_effect=AssertionError('no sockets')):
            for _ in range(5):
                self.assertEqual(raw, self.client().call('health.get', {'include_capacity': True})['capacity'])
            self.assertEqual(1, len(proofs))
            self.clock.advance(8)
            self.assertEqual(raw, self.client().call('health.get', {'include_capacity': True})['capacity'])
            self.assertEqual(1, enrollment.call_count)
            self.assertEqual(2, len(proofs))  # Fresh service exchanges still use single-use proofs.
            self.assertEqual(2, withdraw.call_count)
            self.service.stop()
            self.assertEqual((None, None), service_transport._preamble(endpoint, b'capacity-request'))

    @requirements('TERM-6.R2.SNAPSHOT')
    def test_stopped_runner_projections_are_saved_with_when_and_scope(self):
        import os
        state = self.records / 'state.json'
        state.write_text(json.dumps({'run_counts': {'admitted': 3}, 'usage': {'models': []},
                                    'report_saved_at': 1_000_000}))
        os.utime(state, (2_000_000, 2_000_000))  # Later unrelated record writes do not make reports current.
        c = self.client()
        for method, scope in [('runs.list', 'this orchestration'), ('usage.get', 'whole project')]:
            report = c.call(method)
            self.assertEqual({'kind': 'saved snapshot', 'as_of': '1970-01-12T13:46:40Z', 'scope': scope},
                             report['projection'])

    @requirements('TERM-9.R2.CACHE')
    def test_failed_enrollment_is_retried_after_cache_expiry(self):
        from types import SimpleNamespace
        (self.dir / 'state').mkdir(mode=0o700)
        self.service = self.mod.CoreService(self.records, self.socket, project_root=self.dir,
            state_root=self.dir / 'state', monotonic=self.clock)
        self.addCleanup(self.service.stop)
        scope = SimpleNamespace(project_id='prj_' + 'a' * 32, runtime_digest='b' * 64)
        raw = {'results': {'live': 1, 'limit': 8}}
        with patch('codex_agents.client_runtime.read_runtime_hint', return_value=(scope, None, self.dir / 'result.sock')), \
                patch('codex_agents.client_runtime.enroll_clients') as enroll, \
                patch('codex_agents.history_api.HistoryClient.capacity_report', side_effect=[OSError(), raw]):
            self.assertEqual('unknown', self.client().call('health.get', {'include_capacity': True})['capacity'])
            self.clock.advance(8)
            self.assertEqual(raw, self.client().call('health.get', {'include_capacity': True})['capacity'])
            self.assertEqual(2, enroll.call_count)

    @requirements('TERM-9.R3.FLIGHT')
    def test_concurrent_expiry_refresh_is_single_flight_including_failure(self):
        self.service = self.mod.CoreService(self.records, self.socket, project_root=self.dir,
            state_root=self.dir / 'state', monotonic=self.clock)
        clients = [self.client() for _ in range(8)]
        old = {'results': {'live': 1, 'limit': 8}}
        with patch('codex_agents.client_runtime.capacity_report_client', return_value=old):
            clients[0].call('health.get', {'include_capacity': True})
        for raw in ({'results': {'live': 2, 'limit': 8}}, None):
            with self.subTest(raw=raw):
                self.clock.advance(8)
                start = threading.Barrier(len(clients) + 1)
                entered, all_entered, release = threading.Event(), threading.Event(), threading.Event()
                count_lock = threading.Lock()
                calls = []

                def read(*args, **kwargs):
                    with count_lock:
                        calls.append(1)
                        entered.set()
                        if len(calls) == len(clients):
                            all_entered.set()
                    if not release.wait(2):
                        raise AssertionError('refresh not released')
                    return raw

                def poll(client):
                    start.wait(2)
                    return client.call('health.get', {'include_capacity': True})['capacity']

                with patch('codex_agents.client_runtime.capacity_report_client', side_effect=read), \
                        ThreadPoolExecutor(max_workers=len(clients)) as pool:
                    pending = [pool.submit(poll, c) for c in clients]
                    try:
                        start.wait(2)
                        self.assertTrue(entered.wait(2))
                        all_entered.wait(.15)  # Keep the refresh in flight while the other calls arrive.
                    finally:
                        release.set()
                    replies = [future.result(timeout=2) for future in pending]
                    self.assertEqual(1, len(calls))
                    self.assertEqual([raw if raw is not None else 'unknown'] * len(clients), replies)
                    clients[0].call('health.get', {'include_capacity': True})
                    self.assertEqual(1, len(calls))

    @requirements('TERM-9.R3.FLIGHT')
    def test_waiter_with_short_deadline_gets_previous_capacity(self):
        self.service = self.mod.CoreService(self.records, self.socket, project_root=self.dir,
            state_root=self.dir / 'state', monotonic=self.clock)
        old = {'results': {'live': 1, 'limit': 8}}
        fresh = {'results': {'live': 2, 'limit': 8}}
        with patch('codex_agents.client_runtime.capacity_report_client', return_value=old):
            self.service._capacity(time.monotonic() + 1)
        self.clock.advance(8)
        entered, release = threading.Event(), threading.Event()

        def read(*args, **kwargs):
            entered.set()
            if not release.wait(2):
                raise AssertionError('refresh not released')
            return fresh

        with patch('codex_agents.client_runtime.capacity_report_client', side_effect=read) as reader, \
                ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.service._capacity, time.monotonic() + 2)
            try:
                self.assertTrue(entered.wait(1))
                deadline = time.monotonic() + .1
                self.assertEqual(old, self.service._capacity(deadline)['capacity'])
                self.assertLess(time.monotonic(), deadline + .5)  # returns at its own deadline, never held for the 2 s refresh
                self.assertEqual(1, reader.call_count)
            finally:
                release.set()
            self.assertEqual(fresh, pending.result(timeout=2)['capacity'])

    @requirements('TERM-9.R3.PROOFS')
    def test_each_call_cleans_only_its_own_proofs_with_reused_enrollment(self):
        from types import SimpleNamespace
        from codex_agents import client_runtime, service_transport
        from codex_agents.hosts import OWNER_CLIENT
        (self.dir / 'state').mkdir(mode=0o700)
        endpoint = self.dir / 'state' / 'result.sock'
        scope = SimpleNamespace(project_id='prj_' + 'a' * 32, runtime_digest='b' * 64,
                                supervisor_generation=1)
        session = {'owner': 's33c-proof-isolation'}
        self.addCleanup(service_transport.install_enrollment, None, owner=session['owner'])
        raw = {'results': {'live': 1, 'limit': 8}}
        made, withdrawn = [], []

        def enroll(*args, **kwargs):
            proof = b'proof-' + str(len(made)).encode()
            made.append(proof)
            return proof

        def call():
            return client_runtime.capacity_report_client(self.dir / 'state', self.dir,
                                                        host_client=OWNER_CLIENT, session=session)

        with patch('codex_agents.client_runtime.read_runtime_hint', return_value=(scope, None, endpoint)), \
                patch('codex_agents.client_runtime.read_capability', return_value=b'e' * 32), \
                patch('codex_agents.client_runtime.enrollment_preamble', side_effect=enroll), \
                patch('codex_agents.client_runtime.withdraw_proof', side_effect=lambda directory, line: withdrawn.append(line)), \
                patch('codex_agents.client_runtime.enroll_clients', wraps=client_runtime.enroll_clients) as enrollment, \
                patch('socket.socket', side_effect=AssertionError('no sockets')):
            # The same retained provider is exercised both during first enrollment and on reuse.
            for _ in range(2):
                first_ready, second_ready, finish_first = threading.Event(), threading.Event(), threading.Event()
                finish_second = threading.Event()
                proofs = {}

                def exchange(history):
                    name = threading.current_thread().name
                    proof, _ = service_transport._preamble(endpoint, name.encode())
                    proofs[name] = proof
                    ready, finish = ((first_ready, finish_first) if name == 'first'
                                     else (second_ready, finish_second))
                    ready.set()
                    if not finish.wait(2):
                        raise AssertionError('call not released')
                    return raw

                results = {}
                first = threading.Thread(target=lambda: results.update(first=call()), name='first')
                second = threading.Thread(target=lambda: results.update(second=call()), name='second')
                with patch('codex_agents.history_api.HistoryClient.capacity_report', autospec=True, side_effect=exchange):
                    first.start()
                    try:
                        self.assertTrue(first_ready.wait(1))
                        second.start()
                        self.assertTrue(second_ready.wait(1))
                        finish_first.set()
                        first.join(1)
                        self.assertFalse(first.is_alive())
                        self.assertIn(proofs['first'], withdrawn)
                        self.assertNotIn(proofs['second'], withdrawn)
                    finally:
                        finish_first.set()
                        finish_second.set()
                        first.join(2)
                        if second.ident is not None:
                            second.join(2)
                    self.assertFalse(second.is_alive())
                    self.assertEqual({'first': raw, 'second': raw}, results)
                    self.assertEqual(1, withdrawn.count(proofs['second']))
            self.assertEqual(1, enrollment.call_count)
            self.assertEqual(made, withdrawn)
