"""Guard the G0 pending list separately from proof of any goal-loop behavior."""
from pathlib import Path
import unittest

from tests.goal_pending_support import read_registry, validate_registry


class PendingRegistryTests(unittest.TestCase):
    __requirements__ = ('S36A-REGISTRY',)

    def test_pending_markers_owners_ids_and_source_assertions_match_the_registry(self):
        root = Path(__file__).resolve().parents[3]
        self.assertEqual([], validate_registry(root, read_registry(root)))
