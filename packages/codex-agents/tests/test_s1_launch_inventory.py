"""S-1 (S1-1, S1-2): the package-wide structural launch inventory and its negative source controls.

Split from tests.test_s1_child_launch (0.8.86 batch): these tests read and parse every source file of the package (and
re-scan changed copies for each negative control), which is a whole-package scan, not a unit-sized argv contract. They
start no process and open no socket (component layer).
"""
import json
from pathlib import Path
import unittest

from tests.support import ORCHESTRATION_ROOT
from tests.s1_launch_structure import inventory
from test_framework import requirements

PACKAGE = ORCHESTRATION_ROOT / 'codex_agents'


class StructureTests(unittest.TestCase):
    __why_not_scenario__ = 'AST inventory and negative source controls do not execute package code.'

    def sources(self):
        return {str(p.relative_to(PACKAGE)): p.read_text() for p in PACKAGE.rglob('*.py')}

    @requirements('S1-1', 'S1-2')
    def test_package_launch_inventory(self):
        actual, missing = inventory(self.sources())
        expected = json.loads((Path(__file__).parent/'fixtures/s1-launch-inventory.json').read_text())
        self.assertEqual(expected, actual, 'Review every new process sink/provider builder; no implicit exemption.')
        self.assertEqual([], missing, 'Every provider builder must use child_launch.')

    @requirements('S1-2')
    def test_listed_detectors_are_exempt_only_while_they_cannot_launch(self):
        from tests.s1_launch_structure import DETECTORS
        sources = self.sources()
        base, missing = inventory(sources)
        self.assertEqual(sorted(DETECTORS), base['detectors'])
        self.assertEqual([], missing)
        for key, reason in DETECTORS.items():
            self.assertTrue(reason.strip(), key)
            path, qualified = key.split(':')
            method = qualified.rsplit('.', 1)[-1]
            header = '    def %s(self, ' % method
            self.assertEqual(1, sources[path].count(header), key)
            head, rest = sources[path].split(header, 1)
            line_end = rest.index('\n') + 1  # the first body line of the detector
            for sink in ('subprocess.run(["codex", "exec", "-"])\n', 'subprocess.Popen(words)\n'):
                with self.subTest(detector=key, sink=sink):
                    changed = head + header + rest[:line_end] + '        ' + sink + rest[line_end:]
                    launched, unprofiled = inventory({**sources, path: changed})
                    self.assertNotIn(key, launched['detectors'])
                    self.assertIn(key, launched['builders'])
                    self.assertIn(key, unprofiled)

    @requirements('S1-2')
    def test_new_launch_and_bypass_controls(self):
        sources = self.sources()
        base, _ = inventory(sources)
        for source in ('def drift():\n return subprocess.Popen([binary, "exec", "-"])\n',
                       'def drift():\n return subprocess.run(["codex", "exec", "-"])\n',
                       'from subprocess import Popen as start\ndef drift():\n return start([binary, "exec"])\n',
                       'start = subprocess.Popen\ndef drift():\n return start([binary, "exec"])\n',
                       'payload = ' + repr('import subprocess\nsubprocess.Popen([binary, "exec"])') + '\n',
                       'def drift():\n return ["claude", "--print"]\n'):
            changed, missing = inventory({**sources, 'new_path.py': source})
            self.assertTrue(changed != base or missing)
        path = 'adapters/codex_runner.py'
        changed = sources[path].replace('child_launch(', 'bypassed_profile(')
        self.assertNotEqual(sources[path], changed, 'Negative control needs a real profile call.')
        _, missing = inventory({**sources, path: changed})
        self.assertIn(path + ':CodexTransport.argv_for', missing)
        # A decorative profile call must not excuse passing the old raw argv.
        path = 'adapters/app_server.py'
        changed = sources[path].replace('popen(launch.argv,', 'popen(raw_argv,')
        self.assertNotEqual(sources[path], changed)
        _, missing = inventory({**sources, path: changed})
        self.assertIn(path + ':ReadOnlyAppServerSession.__init__:unprofiled-process-argv', missing)


if __name__ == '__main__':
    unittest.main()
