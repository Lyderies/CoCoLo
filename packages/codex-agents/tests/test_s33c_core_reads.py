"""S33c TERM-8/9/d309: in-process capacity reads, never live services/sockets."""
import json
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
