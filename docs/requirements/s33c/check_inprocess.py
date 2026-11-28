"""Run original read/scope assertions with only transport setup replaced; sockets are forbidden."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'scripts'))
sys.path.insert(0, str(root / 'packages/codex-agents'))
from tests.core_api_support import CoreCase, core_api  # noqa: E402

services = {}


def start(self, **options):
    self.service = self.mod.CoreService(self.records, self.socket, clock=self.clock, **self.service_options, **options)
    services[self.socket] = self.service
    self.addCleanup(self.service.stop)
    return self.service


def client(self, scope='read', token=None, handshake=True):
    token = token or (self.mod._mint_token(self.records, scope) if scope else None)
    result = self.mod.in_process(self.service, token)
    self.clients.append(result)
    self.addCleanup(result.close)
    if handshake:
        result.call('initialize', {'protocol': self.mod.PROTOCOL_VERSION})
    return result


def from_environment(cls, project=None, socket=None, token=None, token_file=None, env=None):
    mod = core_api()
    return mod.in_process(services[mod.resolve_socket(socket, env, project)],
                          mod.resolve_token(token, token_file, env))


suite = unittest.TestSuite()
for name in ('tests.test_core_api_reads',
             'tests.test_core_api_terminal',
             'tests.test_core_api_round4.CoverageRound4.test_the_handler_table_equals_the_declared_methods',
             'tests.test_core_api_round4.CoverageRound4.test_every_method_against_every_scope'):
    suite.addTests(unittest.defaultTestLoader.loadTestsFromName(name))
with patch.object(CoreCase, 'start', start), patch.object(CoreCase, 'client', client), \
        patch.object(core_api().CoreClient, 'from_environment', classmethod(from_environment)), \
        patch('socket.socket', side_effect=AssertionError('S33c verification may not open sockets')):
    result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful())
