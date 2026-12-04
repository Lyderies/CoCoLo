"""GEN-1..3: the requirement catalogue generator is a no-op on the committed tree."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from test_framework import requirements  # noqa: E402

COMMITTED = ROOT / 'scripts/test-requirements.json'


def generate(directory, name):
    out = Path(directory) / name
    subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/generate_test_metadata.py'), '--catalogue', '--output', str(out)],
                   cwd=ROOT / 'scripts', check=True, capture_output=True, timeout=120)
    return out.read_bytes()


class GeneratorTests(unittest.TestCase):
    __why_not_scenario__ = 'The generator is exercised as a subprocess against the committed catalogue; no product flow is involved.'

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.first, cls.second = generate(cls.temp.name, 'a.json'), generate(cls.temp.name, 'b.json')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @requirements('GEN-3')
    def test_review_l1_retired_rows_have_no_checks_and_x2_is_active(self):
        catalogue = json.loads(self.first)
        for name, row in catalogue.items():
            if row.get('status') == 'retired':
                self.assertEqual([], row['checks'], name)
        witness = 'root:test_assertion_diff.AssertionDiffTests.test_owner_977_collection_detects_none_shadow_and_load_tests_filter'
        self.assertIn(witness, catalogue['TF-3']['checks'])

    @requirements('GEN-3')
    def test_review_l4_no_evidence_source_links_resolve(self):
        document = ROOT / 'docs/requirements/phase-a/NO-EVIDENCE.md'
        destinations = re.findall(r'\[[^\]]+\]\(([^)]+)\)', document.read_text())
        self.assertTrue(destinations)
        for destination in destinations:
            with self.subTest(destination=destination):
                self.assertNotRegex(destination, r'\s')
                self.assertTrue((document.parent / destination.split('#', 1)[0]).is_file())

    @requirements('GEN-3')
    def test_owner_977_unsupported_speed_claims_are_not_evidence(self):
        catalogue = json.loads(self.first)
        for name in ('S13C-1', 'S13C-3', 'TESTSPEED2-1', 'TESTSPEED2-3', *(f'TESTSPEED-{n}' for n in range(1, 7))):
            self.assertEqual([], catalogue[name]['checks'], name)
        self.assertTrue(catalogue['L2.2']['lifecycle_checks'])
        for name, state in (('TF-20', 'planned'), ('TF-23', 'retired'), ('S37-W13', 'superseded'), ('O0C-U4-3', 'deferred')):
            self.assertEqual(state, catalogue[name]['status'])

    @requirements('S36B-LOW5')
    def test_record_proofs_do_not_pass_requirements_with_pending_engine_tests(self):
        catalogue = json.loads(self.first)
        pending = json.loads((ROOT / 'tests/requirements/s36a.json').read_text())['pending_tests']
        for requirement in ('GL-19', 'GL-26'):
            with self.subTest(requirement=requirement):
                if any(requirement in row['gl_ids'] for row in pending):
                    self.assertEqual([], catalogue[requirement]['checks'])
                else:
                    self.assertTrue(catalogue[requirement]['checks'])
                self.assertTrue(catalogue[requirement + '.G1']['checks'])

    @requirements('GEN-1')
    def test_regenerating_is_a_noop_and_keeps_hand_registered_checks(self):
        self.assertEqual(COMMITTED.read_bytes(), self.first)
        catalogue = json.loads(self.first)
        for name in ('L14.1', 'L15.1'):
            self.assertTrue(any(c.startswith('codex:') and '_' + name.replace('.', '_') + '_' in c for c in catalogue[name]['checks']), name)

    @requirements('GEN-1')
    def test_L8_3_hand_registered_check_is_preserved(self):
        catalogue = json.loads(self.first)
        self.assertIn('codex:tests.test_refusal_steps.RefusalStepTests.test_L8_3_an_unfinished_orchestration_close_names_the_runs_status_not_a_service_restart',
                      catalogue['L8.3']['checks'])

    @requirements('GEN-2')
    def test_output_is_deterministic_and_sorted(self):
        self.assertEqual(self.first, self.second)
        catalogue = json.loads(self.first)
        self.assertEqual(sorted(catalogue), list(catalogue))
        for row in catalogue.values():
            self.assertEqual(sorted(row['checks']), row['checks'])
        self.assertEqual(json.dumps(catalogue, indent=1, sort_keys=True) + '\n', self.first.decode())

    @requirements('GEN-3')
    def test_requirement_json_sources_are_included(self):
        catalogue = json.loads(self.first)
        seen = 0
        for path in sorted((ROOT / 'tests/requirements').glob('*.json')):
            for row in json.loads(path.read_text())['requirements']:
                seen += 1
                self.assertEqual({'statement': row['statement'], 'source': 'tests/requirements/' + path.name + '#' + row['id']},
                                 {k: catalogue[row['id']][k] for k in ('statement', 'source')})
        self.assertGreater(seen, 50)
        for name in ('AP3', 'S15-B0-2'):
            self.assertIn(name, catalogue)


if __name__ == '__main__':
    unittest.main()
