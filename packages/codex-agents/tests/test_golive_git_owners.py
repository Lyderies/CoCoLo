"""GL-STORE-9 Z7/V6: real owner results across recorded session teardown."""
import importlib.util
import json
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT
from tests import golive_native_paths as paths
from codex_agents import bridge, child_launch, git_plumbing, hardened_git, host_paths, learning_engine, routing, spiral_records, write_merge
from codex_agents.contracts import ContractError
from test_framework import requirements


@requirements('GL-STORE-9', why_not_scenario='Six real owner APIs on isolated recorded repositories; no runner or provider enabled.')
class OwnerLifecycleTests(unittest.TestCase):
    __why_not_scenario__ = 'Six real owner APIs on isolated recorded repositories; no runner or provider enabled.'

    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('tests.golive_owner_fixture'),
                             'six-owner real-output lifecycle fixture is missing')
        from tests.golive_owner_fixture import OwnerFixture
        paths.sessions_root(self)
        self.f = OwnerFixture(self)
        self.enterContext(mock.patch.object(host_paths, 'default_state_root', return_value=self.f.state))
        child_launch.register_runner_session('owner-outputs', 'project')
        self.addCleanup(child_launch.end_runner_session, 'owner-outputs')

    def phases(self):
        for active in (True, False):
            if not active:
                child_launch.end_runner_session('owner-outputs')
            with self.subTest(active=active):
                yield active
                self.f.assert_no_helpers(self)

    def test_Z7_V6_merge_library_lands_real_bytes_during_and_after_session(self):
        for active in self.phases():
            self.f.reset_target()
            report = self.f.merge.land(self.f.batches[active])
            self.assertEqual('landed', report.state)
            self.assertEqual(b'ONE\ntwo\nthree\n', (self.f.root / 'a.txt').read_bytes())

    def test_Z7_V6_write_merge_lands_real_bytes_during_and_after_session(self):
        for active in self.phases():
            self.f.reset_target()
            candidate = hardened_git.build_candidate_tree(
                self.f.root, self.f.base / ('store-' + str(active)), self.f.head,
                self.f.patch, executable=self.f.executable)
            self.assertTrue(candidate.ok, candidate)
            result = write_merge.merge_candidate(
                self.f.root, self.f.base / ('merge-state-' + str(active)), candidate,
                task='owner-' + str(active), executable=self.f.executable)
            self.assertTrue(result.ok, result)
            self.assertEqual((('a.txt', 'modified'),), result.changes)
            self.assertEqual(b'ONE\ntwo\nthree\n', (self.f.root / 'a.txt').read_bytes())

    def test_Z7_V6_bridge_exports_committed_bytes_during_and_after_session(self):
        for active in self.phases():
            export = self.f.base / ('export-' + str(active))
            export.mkdir()
            self.f.reset_target(b'child uncommitted bytes\n')
            self.assertEqual(1, bridge.export_committed_paths(self.f.root, ['a.txt'], export))
            self.assertEqual(b'one\ntwo\nthree\n', (export / 'a.txt').read_bytes())
            self.assertEqual(['a.txt'], sorted(p.name for p in export.iterdir()))

    def test_Z7_V6_routing_loads_committed_mapping_during_and_after_session(self):
        for _ in self.phases():
            path = self.f.root / '.codex/orchestration/project-agent-routing.json'
            dirty = path.read_bytes()
            committed = git_plumbing.run_git(self.f.executable, self.f.root, 'cat-file', 'blob',
                self.f.head + ':.codex/orchestration/project-agent-routing.json')
            self.assertEqual(0, committed.returncode)
            self.assertEqual({'version': 1, 'roles': {'coding': 'owner_worker'},
                              'verifiers': {'coding': 'owner_reviewer'}}, json.loads(committed.stdout))
            self.assertNotEqual(committed.stdout, dirty)
            with self.assertRaisesRegex(routing.PolicyError, 'committed and clean'):
                routing.load_effective_policy(self.f.root, ORCHESTRATION_ROOT / 'config/routing-policy.json',
                                              ORCHESTRATION_ROOT / 'config/discovery-policy.json')
            path.write_bytes(committed.stdout)
            policy = routing.load_effective_policy(
                self.f.root, ORCHESTRATION_ROOT / 'config/routing-policy.json',
                ORCHESTRATION_ROOT / 'config/discovery-policy.json')
            self.assertEqual({'coding': 'owner_worker'}, policy['project_agent_roles'])
            self.assertEqual({'coding': 'owner_reviewer'}, policy['project_agent_verifiers'])
            path.write_bytes(dirty)
            dirty = json.loads(dirty)
            self.assertNotEqual(policy['project_agent_roles'], dirty['roles'])
            self.assertNotEqual(policy['project_agent_verifiers'], dirty['verifiers'])
            self.assertEqual(self.f.policy, {key: policy[key] for key in self.f.policy})

    def test_Z7_V6_learning_loads_real_checks_during_and_after_session(self):
        for _ in self.phases():
            path = self.f.root / '.codex/orchestration/operational-checks.json'
            dirty = path.read_bytes()
            committed = git_plumbing.run_git(self.f.executable, self.f.root, 'cat-file', 'blob',
                self.f.head + ':.codex/orchestration/operational-checks.json')
            self.assertEqual(0, committed.returncode)
            self.assertEqual({'version': 1, **self.f.checks}, json.loads(committed.stdout))
            self.assertNotEqual(committed.stdout, dirty)
            with self.assertRaisesRegex(ContractError, 'committed and clean'):
                learning_engine.load_operational_check_configuration(self.f.root)
            path.write_bytes(committed.stdout)
            config = learning_engine.load_operational_check_configuration(self.f.root)
            path.write_bytes(dirty)
            dirty = json.loads(dirty)
            for group in self.f.checks:
                self.assertTrue(self.f.checks[group])
                self.assertNotEqual(self.f.checks[group], dirty[group])
            self.assertEqual(set(self.f.checks), set(config))
            for group, expected in self.f.checks.items():
                self.assertEqual(len(expected), len(config[group]))
                for actual, wanted in zip(config[group], expected):
                    self.assertEqual(wanted, {key: actual[key] for key in wanted})
                    self.assertEqual(wanted['executable_sha256'], actual['executable_identity']['digest'])
            self.assertEqual(['./qa-check'], config['deterministic_checks'][0]['argv'])

    def test_Z7_V6_spiral_reads_real_commit_time_during_and_after_session(self):
        for _ in self.phases():
            self.assertEqual(self.f.commit_ms, spiral_records.git_merge_ms(self.f.root, self.f.branch))


@requirements('GL-STORE-9', why_not_scenario='Static acceptance-map audit against actual test definitions; no runtime activation.')
class AcceptanceMapTests(unittest.TestCase):
    __why_not_scenario__ = 'Static acceptance-map audit against actual test definitions; no runtime activation.'

    def test_X_Y_Z_V_acceptance_map_names_existing_tests_and_evidence(self):
        import ast
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[3]
        status = (root / 'docs/requirements/s26/STATUS-u16.md').read_text()
        heading = '### Consolidated X/Y/Z/V acceptance map (current)'
        self.assertIn(heading, status, 'final acceptance map is missing')
        table = status.split(heading, 1)[1].split('\n### ', 1)[0]
        expected = {f'{prefix}{i}' for prefix, count in [('X', 6), ('Y', 7), ('Z', 9), ('V', 6)] for i in range(1, count + 1)}
        expected.update({'A1-state-root-mismatch', 'A1-missing-root', 'B1-rename', 'A2-stale-witness'})
        rows = {cells[1].strip(): cells for line in table.splitlines()
                if line.startswith('| ') and (cells := line.split('|'))[1].strip() in expected}
        self.assertEqual(expected, set(rows))
        self.assertIn('test_D1_Z3_session_two_still_refuses_child_metadata', rows['Z3'][2])
        for item, cells in rows.items():
            with self.subTest(item=item):
                refs = re.findall(r'`(tests\.test_\w+)\.(\w+)\.(test_\w+)`', cells[2])
                self.assertTrue(refs, 'row needs a fully qualified test')
                self.assertRegex(cells[3], r'PASS|needs native run')
                for module, cls, method in refs:
                    source = root / 'packages/codex-agents' / (module.replace('.', '/') + '.py')
                    tree = ast.parse(source.read_text())
                    self.assertTrue(any(isinstance(c, ast.ClassDef) and c.name == cls and
                                        any(isinstance(m, ast.FunctionDef) and m.name == method for m in c.body)
                                        for c in tree.body), (module, cls, method))

    def test_D2_contained_builders_never_exempt_process_sinks(self):
        from tests.s1_launch_structure import CONTAINED_BUILDERS, REVIEWED_SINK_REASONS, inventory
        package = ORCHESTRATION_ROOT / 'codex_agents'
        sources = {str(path.relative_to(package)): path.read_text() for path in package.rglob('*.py')}
        actual, missing = inventory(sources)
        self.assertEqual([], missing)
        for site, reason in REVIEWED_SINK_REASONS.items():
            self.assertTrue(reason.strip())
            self.assertIn(site, actual['sinks'])
        for key, reason in CONTAINED_BUILDERS.items():
            self.assertTrue(reason.strip())
            self.assertIn(key, actual['builders'])
            self.assertNotIn(key, actual['detectors'])
            path, qualified = key.split(':')
            method = qualified.rsplit('.', 1)[-1]
            source = sources[path]
            header = next(line for line in source.splitlines(True) if line.lstrip().startswith('def ' + method + '('))
            indent = header[:len(header) - len(header.lstrip())] + '    '
            for sink in ('subprocess.Popen(words)', 'subprocess.run(["codex", "exec", "-"])'):
                with self.subTest(builder=key, sink=sink):
                    changed = source.replace(header, header + indent + sink + '\n', 1)
                    _, missing = inventory({**sources, path: changed})
                    self.assertIn(key, missing)
