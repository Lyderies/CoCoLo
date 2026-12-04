"""S40 C3 (L20.1): every seeded fault exits nonzero. Split from test_s40_conformance to fit its time budget; tests moved verbatim."""
import importlib.util
import io
import unittest
from contextlib import redirect_stdout

from tests import support
from test_framework import requirements


def runner():
    path = support.REPOSITORY_ROOT.parent.parent / 'scripts/cocolo_conformance.py'
    spec = importlib.util.spec_from_file_location('cocolo_conformance', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ConformanceTests(unittest.TestCase):
    __why_not_scenario__ = 'In-process adapter fixtures only; no socket, subprocess, provider or container.'

    @requirements('L20.1')
    def test_l20_1_conformance_passes_and_every_fault_exits_nonzero(self):
        mod = runner()
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(0, mod.main([]))
        self.assertEqual(33, output.getvalue().count('PASS STD-'))
        for case in ('SC-01', 'SC-03', 'SC-04', 'SC-05', 'SC-06', 'SC-09', 'SC-11',
                     'SC-12', 'SC-14', 'SC-15', 'SC-17'):
            self.assertIn(case, output.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, mod.main(['--verify-seeded-faults']))
        for fault, std in mod.FAULTS.items():
            with self.subTest(fault=fault), redirect_stdout(io.StringIO()):
                self.assertEqual(1, mod.main(['--seeded-fault', fault, '--std', std]))
