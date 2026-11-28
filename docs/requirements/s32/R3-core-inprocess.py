"""Run original core assertions through the real in-process adapter; never open sockets.

From packages/codex-agents:
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=../../scripts $PY -B ../../docs/requirements/s32/R3-core-inprocess.py [--matrix]
Only CoreCase transport construction changes. Test bodies/assertions are untouched.
Socket-specific cases are listed as deferred to primary, not counted as passes.
"""
import argparse
import ast
import importlib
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
        raise RuntimeError('S32 builder forbids sockets: ' + event)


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


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--matrix', action='store_true', help='run the exact reported scope matrix alone')
args = parser.parse_args()
loader = unittest.TestLoader()
suite = unittest.TestSuite()
deferred = []
if args.matrix:
    suite.addTests(loader.loadTestsFromName(
        'tests.test_core_api_round4.CoverageRound4.test_every_method_against_every_scope'))
else:
    for path in sorted((Path.cwd() / 'tests').glob('test_core_api*.py')):
        module = importlib.import_module('tests.' + path.stem)
        for test in cases(loader.loadTestsFromModule(module)):
            if transport_case(test):
                deferred.append(test.id())
            else:
                suite.addTest(test)
    print('Socket-specific cases deferred to primary (' + str(len(deferred)) + '):', flush=True)
    print('\n'.join(deferred), flush=True)
with mock.patch.object(fixture.CoreCase, 'start', start), mock.patch.object(fixture.CoreCase, 'client', client):
    result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful())
