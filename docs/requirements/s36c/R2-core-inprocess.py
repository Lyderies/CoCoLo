"""Run round4 with the S32 R3 fixture-only in-process transport (no sockets).

From packages/codex-agents; optional args select individual round4 tests:
COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=../../scripts ~/Code/temp/cocolo-tfvenv/bin/python -B ../../docs/requirements/s36c/R2-core-inprocess.py
Test bodies are unchanged; socket-specific cases are deferred to primary.
"""
import ast
import inspect
from pathlib import Path
import sys
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, str(Path.cwd()))
from tests import core_api_support as fixture  # noqa: E402


def no_sockets(event, args):
    if event.startswith('socket.'):
        raise RuntimeError('S36c builder forbids sockets: ' + event)


sys.addaudithook(no_sockets)


def start(self, **options):
    opts = {'clock': self.clock, **self.service_options, **options}
    self.service = self.mod.CoreService(self.records, 'unused', **opts)
    self.service._check_records_folder()
    self.service._seq = self.service._last_seq_in_file()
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


def transport_case(test):
    # These classes depend on listener lifecycle or a core subprocess. The other
    # exclusions directly exercise raw sockets or construct the socket client.
    if type(test).__name__ in ('StaleSocketTests', 'SocketTests', 'SeparateProcessTests'):
        return True
    tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(type(test), test._testMethodName))))
    return any((isinstance(node, ast.Name) and node.id in ('socket', 'raw')) or
               (isinstance(node, ast.Attribute) and node.attr in ('CoreClient', 'from_environment'))
               for node in ast.walk(tree))


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


loader = unittest.TestLoader()
suite = unittest.TestSuite()
deferred = []
for name in sys.argv[1:] or ['tests.test_core_api_round4']:
    if not name.startswith('tests.test_core_api_round4'):
        raise SystemExit('Only the affected round4 module is allowed')
    for test in cases(loader.loadTestsFromName(name)):
        if transport_case(test):
            deferred.append(test.id())
        else:
            suite.addTest(test)
print('Socket-specific cases deferred to primary (' + str(len(deferred)) + '):', flush=True)
print('\n'.join(deferred), flush=True)
with mock.patch.object(fixture.CoreCase, 'start', start), mock.patch.object(fixture.CoreCase, 'client', client):
    result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful())
