"""CI run 6: tests.support.stop_state_hosts stops every collector/project host under a state root before the folder is removed."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import TEMP_ROOT, stop_state_hosts


class StateHostsCleanupTests(unittest.TestCase):
    __why_not_scenario__ = 'Real stand-in processes whose command line names a state root; nothing of the product runs.'

    def stand_in(self, name, state):
        # A process whose command line reads like a host's and that keeps writing into the state folder.
        code = "import sys, time, pathlib\nwhile True:\n    pathlib.Path(sys.argv[3], 'w.tmp').write_text('x'); time.sleep(0.01)"
        return subprocess.Popen([sys.executable, '-c', code, name + '.py', '--state-root', str(state)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_hosts_under_the_state_root_are_stopped_and_others_are_left_alone(self):
        with tempfile.TemporaryDirectory(dir=TEMP_ROOT) as base:
            state, other = Path(base) / 'state', Path(base) / 'state-other'
            state.mkdir()
            other.mkdir()
            mine = [self.stand_in('collector_host', state), self.stand_in('project_host', state)]
            bystander = self.stand_in('collector_host', other)
            self.addCleanup(lambda: (bystander.kill(), bystander.wait()))
            stop_state_hosts(state, seconds=10)
            self.assertEqual([True, True], [process.wait(10) is not None for process in mine])
            self.assertIsNone(bystander.poll())


if __name__ == '__main__':
    unittest.main()
