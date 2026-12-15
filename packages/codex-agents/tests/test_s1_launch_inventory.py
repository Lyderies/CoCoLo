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
            # A method detector (class body) or a module-level function detector (D1215); same injected sinks.
            header, indent = (('    def %s(self, ' % method, '        ') if '.' in qualified
                              else ('\ndef %s(' % method, '    '))
            self.assertEqual(1, sources[path].count(header), key)
            head, rest = sources[path].split(header, 1)
            line_end = rest.index('\n') + 1  # the first body line of the detector
            for sink in ('subprocess.run(["codex", "exec", "-"])\n', 'subprocess.Popen(words)\n'):
                with self.subTest(detector=key, sink=sink):
                    changed = head + header + rest[:line_end] + indent + sink + rest[line_end:]
                    launched, unprofiled = inventory({**sources, path: changed})
                    self.assertNotIn(key, launched['detectors'])
                    self.assertIn(key, launched['builders'])
                    self.assertIn(key, unprofiled)

    @requirements('S1-2')
    def test_contained_builders_and_attach_sinks_lose_their_exemption_when_misused(self):
        """D1216: a contained builder that starts a process, or an attach sink fed anything but the engine attach
        argv (for example the provider argv), is reported as missing."""
        from tests.s1_launch_structure import ATTACH_SINKS, CONTAINED_BUILDERS
        sources = self.sources()
        self.assertEqual([], inventory(sources)[1])
        for key in CONTAINED_BUILDERS:
            path, qualified = key.split(':')
            header = '    def %s(self, ' % qualified.rsplit('.', 1)[-1]
            self.assertEqual(1, sources[path].count(header), key)
            head, rest = sources[path].split(header, 1)
            line_end = rest.index('\n') + 1
            changed = head + header + rest[:line_end] + '        subprocess.Popen(words)\n' + rest[line_end:]
            with self.subTest(builder=key):
                self.assertIn(key, inventory({**sources, path: changed})[1])
        for key in ATTACH_SINKS:
            path = key.split(':')[0]
            attach = 'argv = self.launcher.interactive_attach_arguments(self._started)'
            self.assertEqual(1, sources[path].count(attach), key)
            for replacement in ('argv = self.argv_for(model, effort)',
                                attach + '\n            argv = self.argv_for(model, effort)'):
                with self.subTest(sink=key, replacement=replacement):
                    changed = sources[path].replace(attach, replacement)
                    self.assertIn(key + ':unattached-process-argv', inventory({**sources, path: changed})[1])

    @requirements('S1-2', 'GL-STORE-9')
    def test_F2_contained_builder_profile_call_cannot_hide_unrelated_process(self):
        from tests.s1_launch_structure import CONTAINED_BUILDERS
        for key in CONTAINED_BUILDERS:
            path, qualified = key.split(':')
            cls, method = qualified.split('.')
            source = (f'class {cls}:\n    def {method}(self, spec, argv):\n'
                      '        child_launch(spec)\n        subprocess.Popen(argv)\n'
                      '        return ["codex", "exec", "-"]\n')
            with self.subTest(builder=key):
                actual, missing = inventory({path: source})
                self.assertIn(key + ':Popen', actual['sinks'])
                self.assertIn(key, missing, 'a profile call cannot excuse a contained process sink')

    @requirements('S1-2', 'GL-STORE-9')
    def test_G2_contained_builder_without_launch_literals_rejects_process(self):
        from tests.s1_launch_structure import CONTAINED_BUILDERS
        for key in CONTAINED_BUILDERS:
            path, qualified = key.split(':')
            cls, method = qualified.split('.')
            for profile in ('', '        child_launch(spec)\n'):
                source = (f'class {cls}:\n    def {method}(self, spec, argv):\n'
                          + profile + '        subprocess.Popen(argv)\n        return argv\n')
                with self.subTest(builder=key, profile=bool(profile)):
                    actual, missing = inventory({path: source})
                    self.assertIn(key + ':Popen', actual['sinks'])
                    self.assertIn(key, missing, 'contained membership alone must enforce the sink rule')
                    self.assertIn(key, actual['builders'])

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
