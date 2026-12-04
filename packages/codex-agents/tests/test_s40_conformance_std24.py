"""S40 C3 (STD-24): the drift check. Split from test_s40_conformance to fit its time budget; tests moved verbatim."""
import importlib.util
import unittest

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

    def verify(self, number, faults):
        mod = runner()
        check = mod.CHECKS['STD-%d' % number]
        with mod.CoCoLoAdapter() as target:
            self.assertTrue(mod.run_check(check, target)['passed'])
        for fault in faults:
            with self.subTest(fault=fault), mod.FaultyAdapter(fault) as target:
                report = mod.run_check(check, target)
                self.assertFalse(report['passed'], fault)
                self.assertEqual('FAIL', report['outcome'], report)
                self.assertEqual('STD-%d' % number, report['std'])
                self.assertTrue(report['reason'])

    @requirements('STD-24')
    def test_std_24(self):
        self.verify(24, ['stale_schema'])
