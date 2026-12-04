"""Affected existing core tests, with in-process transport and a hard socket guard."""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'scripts'))
sys.path.insert(0, str(root / 'packages/codex-agents'))
from tests.core_api_support import CoreCase  # noqa: E402


def start(self, **options):
    merged = {'clock': self.clock, 'expected_uid': os.getuid(), **self.service_options, **options}
    self.service = self.mod.CoreService(self.records, self.socket, **merged)
    self.addCleanup(self.service.stop)
    return self.service


def client(self, scope='read', token=None, handshake=True):
    token = token or (self.mod._mint_token(self.records, scope) if scope else None)
    result = self.mod.in_process(self.service, token)
    self.addCleanup(result.close)
    if handshake:
        result.call('initialize', {'protocol': self.mod.PROTOCOL_VERSION})
    return result


names = [
    'tests.test_core_api_reads',
    'tests.test_core_api_round4.CoverageRound4.test_the_handler_table_equals_the_declared_methods',
    'tests.test_core_api_round4.CoverageRound4.test_every_method_against_every_scope',
]
with mock.patch.object(CoreCase, 'start', start), mock.patch.object(CoreCase, 'client', client), \
     mock.patch('socket.socket', side_effect=AssertionError('S33g forbids sockets')):
    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(names))
raise SystemExit(not result.wasSuccessful())
