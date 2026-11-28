"""Guard the G0 pending list and missing-behavior failure reasons."""
import importlib.util
from pathlib import Path
import unittest

from tests.goal_pending_support import read_registry, validate_registry


class PendingRegistryTests(unittest.TestCase):
    __requirements__ = ('S36A-REGISTRY',)

    def test_pending_markers_owners_ids_and_source_assertions_match_the_registry(self):
        root = Path(__file__).resolve().parents[3]
        self.assertEqual([], validate_registry(root, read_registry(root)))
        spec = importlib.util.spec_from_file_location('check_s36a_pending', root / 'scripts/check_s36a_pending.py')
        audit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(audit)
        report = audit.check_pending(root, read_registry(root))
        wrong_reasons = [row for row in report['results'] if not row['verified']]
        self.assertTrue(report['all_genuinely_red'], wrong_reasons)
