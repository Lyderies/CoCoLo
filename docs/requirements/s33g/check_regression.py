"""Named pure/fake regressions with process and socket boundaries forbidden."""
from pathlib import Path
import sys
import unittest
from unittest import mock
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'scripts'))
sys.path.insert(0, str(root / 'packages/codex-agents'))
names = ['tests.test_s17c_provider_adapters', 'tests.test_s17c_installed_catalogue',
         'tests.test_s32_runner_records', 'tests.test_s36b_goal_records']
with mock.patch('socket.socket', side_effect=AssertionError('S33g forbids sockets')), \
     mock.patch('subprocess.Popen', side_effect=AssertionError('S33g fake-only regression forbids processes')):
    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(names))
raise SystemExit(not result.wasSuccessful())
