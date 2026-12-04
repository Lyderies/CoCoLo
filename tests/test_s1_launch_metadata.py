"""S1 metadata proof through the owner's required named-module wrapper."""
import json
import unittest
import parallel_tests
from test_framework import requirements


class MetadataTests(unittest.TestCase):
    __why_not_scenario__ = 'Read-only inventory validation; no product execution or nested test run.'

    @requirements('S1-2')
    def test_registered_launch_contracts(self):
        found, stages, layers, catalogue, errors = parallel_tests.metadata()
        self.assertIn('codex:tests.test_s1_child_launch', found)
        self.assertEqual('unit', stages['codex:tests.test_s1_child_launch'])
        self.assertEqual('unit', layers['codex:tests.test_s1_child_launch'])
        for number in range(1, 6):
            self.assertTrue(catalogue[f'S1-{number}']['checks'])
        print(json.dumps({'metadata_errors': errors}))
        self.assertEqual([], errors)
