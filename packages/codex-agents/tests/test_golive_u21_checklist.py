"""U21 Stage A hand-off completeness; no engine, service or sign-in is started."""
from pathlib import Path
import re
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import container_launch
from codex_agents.contained_arguments import contained_arguments
from tests.test_golive_profiles import in_image

ROOT = Path(__file__).resolve().parents[3]


class ChecklistTests(unittest.TestCase):
    @requirements('U21-A3')
    def test_feature_branch_native_evidence_leaves_release_head_proof_pending(self):
        path = ROOT / 'docs/requirements/s26/U21-CHECKLIST.md'
        text = path.read_text()
        heading = '## Native evidence and release-head follow-up'
        _, found, remainder = text.partition(heading + '\n')
        self.assertTrue(found, 'Document completed native runs and pending release-head proof')
        evidence = remainder.split('\n## ', 1)[0]
        self.assertIn('disabled feature branch at `6ec7e0170`', evidence)
        self.assertIn('Final release-head native evidence is pending.', evidence)
        self.assertIn('Live and owner-live proof remain open.', evidence)
        self.assertIn('Stage C native acceptance (H-U21C-1) is reconciled', evidence)

        for result, expected in (
            ('244 tests passed', (
                '`ResourceWarning`', '`test_lifetime_cap_guard`', '`test_golive_activation`',
                '`test_audit_a4r_runner`', '`test_collector_stale`',
                '`test_container_launch_journal`', '`test_golive_identity_markers`',
                '`test_owned_execution`', '`test_s32_round2`', '`test_s32_runner_socket`',
            )),
            ('198 tests passed', (
                'same commit', '`test_golive_proxy_transport`', '`test_golive_u21_binding`',
                '`test_golive_u21_checklist`', '8 metadata tests passed',
            )),
        ):
            with self.subTest(result=result):
                run = next((line for line in evidence.splitlines() if result in line), '')
                self.assertTrue(run, f'Missing native run result: {result}')
                for detail in expected:
                    self.assertIn(detail, run)

        rows = {}
        for line in text.splitlines():
            if line.startswith('| H-'):
                fields = [part.strip() for part in line.strip('|').split('|')]
                rows[fields[0]] = fields
        link = '(#native-evidence-and-release-head-follow-up)'
        for key in ('H-N06', 'H-N08', 'H-N12', 'H-N18', 'H-N20', 'H-U21C-1'):
            with self.subTest(handoff=key):
                self.assertIn(key, rows)
                self.assertIn(link, rows[key][2])
                if key == 'H-U21C-1':
                    self.assertRegex(rows[key][5], r'^done with evidence: .*Stage C')
                else:
                    self.assertEqual('open', rows[key][5])
        for key, fields in rows.items():
            if key.startswith(('H-GATE-', 'H-LIVE-', 'H-OWNER-', 'H-U21C-')) and key != 'H-U21C-1':
                with self.subTest(handoff=key):
                    self.assertEqual('open', fields[5])
            elif 'live' in fields[3]:
                with self.subTest(handoff=key):
                    self.assertRegex(fields[5], r'^(open$|covered-by )')

    @requirements('U21-A3')
    def test_every_handoff_and_gate_has_an_explicit_receiver_and_proof(self):
        path = ROOT / 'docs/requirements/s26/U21-CHECKLIST.md'
        self.assertTrue(path.is_file(), 'U21 pre-activation checklist is missing')
        rows = {}
        for line in path.read_text().splitlines():
            if not line.startswith('| H-'):
                continue
            fields = [part.strip() for part in line.strip('|').split('|')]
            self.assertEqual(7, len(fields), line)
            key, source, obligation, proof, receiver, status, audit = fields
            self.assertNotIn(key, rows)
            self.assertRegex(source, r'[^ ]+:\d+')
            self.assertTrue(obligation and receiver and audit, line)
            self.assertTrue(set(proof.split(' + ')) <= {'unit', 'native', 'live', 'owner-live', 'review'}, line)
            self.assertRegex(status, r'^(open|covered-by |done with evidence: |disposition: 0\.5\.0)')
            rows[key] = fields
        self.assertTrue({f'H-N{i:02}' for i in range(1, 41)} <= rows.keys())
        for gate, _ in container_launch.ACTIVATION_BLOCKERS:
            self.assertIn('H-GATE-' + gate, rows)
            self.assertEqual('open', rows['H-GATE-' + gate][5])
        for note in ('06', '08', '12', '18', '20'):
            self.assertEqual('open', rows['H-N' + note][5])
        for note in ('04', '05', '23'):
            self.assertEqual('disposition: 0.5.0', rows['H-N' + note][5])
        self.assertIsNone(container_launch.SETTINGS)

    @requirements('U21-A3')
    def test_all_live_steps_and_carried_boundaries_are_listed(self):
        path = ROOT / 'docs/requirements/s26/U21-CHECKLIST.md'
        self.assertTrue(path.is_file(), 'U21 pre-activation checklist is missing')
        text = path.read_text()
        source = (ROOT / 'docs/requirements/s26/GO-LIVE-REQUIREMENTS.md').read_text()
        for step in re.findall(r'`((?:owner-live|probe): [^`]+)`', source):
            self.assertIn(step, text)
        for item in ('H-OWNER-2', 'H-OWNER-4', 'H-OWNER-5', 'H-U17F', 'H-U17A',
                     'AF_VSOCK', 'AF_ALG', 'x86_64', 'native-ABI', 'runner.lock',
                     'D1252', 'wrapped base64', 'source path', 'both platforms'):
            self.assertIn(item, text)


class FixtureGrammarTests(unittest.TestCase):
    @requirements('U21-A2', 'GL-LAUNCH-1', 'GL-LAUNCH-2')
    def test_u9_fixture_uses_the_accepted_provider_grammar(self):
        for provider in ('codex', 'claude'):
            try:
                contained_arguments(provider, in_image(provider)[1:], lambda value, option: value)
            except ValueError as error:
                self.fail(f'U9 fixture violates accepted grammar: {error}')
