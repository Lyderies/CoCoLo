"""Run the original lock assertions through the real in-process core, without sockets.

From packages/codex-agents: PYTHONPATH=../../scripts $PY -B ../../docs/requirements/s32/R2-lock-regressions.py [baseline-source]
Only fixture transport construction changes; original test bodies/assertions are untouched.
"""
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path.cwd()))
from tests import core_api_support as fixture  # noqa: E402

if len(sys.argv) > 1:
    name = 'codex_agents.core_api'
    module = types.ModuleType(name)
    module.__file__ = str(fixture.support.ORCHESTRATION_ROOT / 'codex_agents/core_api.py')
    module.__package__ = 'codex_agents'
    exec(compile(Path(sys.argv[1]).read_text(), module.__file__, 'exec'), module.__dict__)
    sys.modules[name] = module
    import codex_agents
    codex_agents.core_api = module


def start(self, **options):
    opts = {'clock': self.clock, **self.service_options, **options}
    self.service = self.mod.CoreService(self.records, 'unused', **opts)
    self.service._seq = self.service._last_seq_in_file()
    return self.service


def client(self, scope='read', token=None, handshake=True):
    token = token or self.mod._mint_token(self.records, scope)
    c = self.mod.in_process(self.service, token)
    if handshake:
        c.call('initialize', {'protocol': self.mod.PROTOCOL_VERSION})
    return c


suite = unittest.TestSuite()
for module, cls, method in (
    ('round3', 'LimitsRound3', 'test_a_held_lock_times_out_instead_of_waiting_forever'),
    ('round4', 'DeadlineRound4', 'test_a_lock_wait_is_bounded_by_the_remaining_method_time'),
):
    kind = getattr(importlib.import_module('tests.test_core_api_' + module), cls)
    suite.addTest(kind(method))
with mock.patch.object(fixture.CoreCase, 'start', start), mock.patch.object(fixture.CoreCase, 'client', client):
    result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful())
