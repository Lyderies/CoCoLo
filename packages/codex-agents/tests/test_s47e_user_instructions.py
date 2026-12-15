"""S47e fix1: safe probes and honest evidence for the unresolved user-instruction channel."""
# ruff: noqa: I001 -- support bootstraps the native package import path.
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import sys
from unittest import mock

from tests import support  # noqa: F401
from tests.test_s47e_codex_instructions import codex_model_launches, current_launch_digest, settings
from test_framework import requirements

ROOT = Path(__file__).resolve().parents[3]
WHY = 'Probe helpers use disposable files and synthetic responses; native client evidence is recorded separately.'
DIGEST = 'f85756798c989f4cdaeeb9ac1cbf0ea673bf9896e0099612ab32eca583a0b8af'


def probe_module():
    spec = importlib.util.spec_from_file_location('s47e_probe', ROOT / 'docs/requirements/s47e/live_checks.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProbeSafetyTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47E-U1-PROBE', why_not_scenario=WHY)
    def test_existing_user_file_is_never_overwritten_even_without_exclusive(self):
        probe = probe_module()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'AGENTS.md'
            path.write_text('existing')
            try:
                probe.plant_user(folder, 'tag', ('AGENTS.md',), exclusive=False)
            except (ValueError, FileExistsError):
                pass
            self.assertEqual('existing', path.read_text())

    @requirements('S47E-U1-PROBE', why_not_scenario=WHY)
    def test_invalid_name_is_rejected_before_any_file_is_created(self):
        probe = probe_module()
        with tempfile.TemporaryDirectory() as folder:
            planted = []
            try:
                probe.plant_user(folder, 'tag', ('AGENTS.md', 'auth.json'), exclusive=True, planted=planted)
            except (ValueError, KeyError):
                pass
            self.assertEqual([], list(Path(folder).iterdir()))
            self.assertEqual([], planted)

    @requirements('S47E-U1-PROBE', why_not_scenario=WHY)
    def test_cleanup_preserves_a_replacement_file(self):
        probe = probe_module()
        with tempfile.TemporaryDirectory() as folder:
            planted = probe.plant_user(folder, 'tag', ('AGENTS.md',), exclusive=True)
            path = Path(folder) / 'AGENTS.md'
            path.rename(Path(folder) / 'moved')
            path.write_text('replacement')
            left = probe.remove_user(folder, planted)
            self.assertTrue(path.exists(), 'cleanup removed a file the probe did not create')
            self.assertEqual('replacement', path.read_text())
            self.assertEqual(['AGENTS.md'], left)

    @requirements('S47E-U1-PROBE', why_not_scenario=WHY)
    def test_partial_plant_failure_removes_only_created_names(self):
        probe = probe_module()
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / 'AGENTS.override.md').write_text('existing')
            (home / 'unrelated').write_text('leave alone')
            planted = []
            with self.assertRaises(FileExistsError):
                probe.plant_user(home, 'tag', tuple(probe.USER_SOURCES), exclusive=True, planted=planted)
            self.assertEqual([], probe.remove_user(home, planted))
            self.assertEqual('existing', (home / 'AGENTS.override.md').read_text())
            self.assertEqual('leave alone', (home / 'unrelated').read_text())
            self.assertFalse((home / 'AGENTS.md').exists())

    @requirements('S47E-U1-PROBE', why_not_scenario=WHY)
    def test_a_symlink_is_not_followed_or_removed(self):
        probe = probe_module()
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / 'target').write_text('existing')
            (home / 'AGENTS.md').symlink_to('target')
            planted = []
            with self.assertRaises(FileExistsError):
                probe.plant_user(home, 'tag', ('AGENTS.md',), exclusive=True, planted=planted)
            self.assertEqual([], probe.remove_user(home, planted))
            self.assertTrue((home / 'AGENTS.md').is_symlink())
            self.assertEqual('existing', (home / 'target').read_text())

    @requirements('S47E-U1-PROBE', why_not_scenario=WHY)
    def test_mock_result_checks_every_request_and_child_exit(self):
        probe = probe_module()
        report = getattr(probe, 'mock_report', None)
        self.assertTrue(callable(report), 'mock probe must validate all requests, not just the final request')
        scrub = mock.Mock(text=lambda value, limit: value)
        clean = {'method': 'POST', 'body': json.dumps({'input': []})}
        dirty = {'method': 'POST', 'body': json.dumps({'input': [{'role': 'user', 'content': [
            {'text': 'S47E-USER-root-tag'}]}]})}
        self.assertFalse(report([dirty, clean], 'tag', scrub, 0)['passed'])
        self.assertFalse(report([clean], 'tag', scrub, 1)['passed'])
        self.assertFalse(report([], 'tag', scrub, 0)['passed'])
        self.assertFalse(report([{'method': 'POST', 'body': '[]'}], 'tag', scrub, 0)['passed'])
        self.assertTrue(report([clean], 'tag', scrub, 0)['passed'])

    @requirements('S47E-U1-PROBE', why_not_scenario=WHY)
    def test_missing_host_scratch_refuses_with_native_run_message(self):
        from codex_agents import bridge
        probe = probe_module()
        failure = None
        with mock.patch.object(bridge, 'host_scratch_base', return_value=None), \
                mock.patch.object(sys, 'argv', ['probe', '0.174.0', 'mock-user', '/unused.json']), \
                mock.patch.object(probe, '_s47c') as helpers:
            helpers.return_value.sha256.return_value = probe.EXPECTED['0.174.0']
            try:
                probe.main()
            except BaseException as error:
                failure = error
        self.assertIsInstance(failure, SystemExit)
        self.assertIn('needs native run', str(failure))

    @requirements('S47E-U1-PROBE', why_not_scenario=WHY)
    def test_recorded_diagnostic_is_failed_not_live_evidence(self):
        path = ROOT / 'packages/codex-agents/tests/fixtures/s47e/user-instructions-diagnostic.json'
        self.assertTrue(path.is_file(), 'U1 unresolved diagnostic evidence must be retained')
        records = json.loads(path.read_text())
        self.assertEqual({'0.164.0', '0.169.0', '0.174.0'}, set(records))
        for record in records.values():
            self.assertFalse(record['passed'])
            self.assertFalse(record['production_launch_proven'])
            self.assertEqual(0, record['model_calls'])
            self.assertEqual(DIGEST, record['launch_digest'])
            self.assertTrue(record['cases']['empty_home']['passed'])
            for case, row in record['cases'].items():
                if case != 'empty_home':
                    self.assertEqual(['USER-override' if case.startswith('both+') else 'USER-root'], row['canaries'])
                    self.assertFalse(row['passed'])
                self.assertEqual(0, row['exit_code'])
                self.assertTrue(row['parsed'])
                self.assertTrue(row['workspace_removed'])


class RetainedLaunchTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('S47E-U2', why_not_scenario=WHY)
    def test_runner_and_resume_keep_project_docs_disabled(self):
        rows = {path: argv for path, argv in codex_model_launches()}
        for path in ('runner', 'runner-resume'):
            self.assertIn('project_doc_max_bytes=0', settings(rows[path]))

    @requirements('S47E-U3', why_not_scenario=WHY)
    def test_unchanged_launch_keeps_the_existing_gate_identity(self):
        self.assertEqual(DIGEST, current_launch_digest())
        record = json.loads((ROOT / 'packages/codex-agents/tests/fixtures/s47e/codex-gates.json').read_text())
        for name in ('comparison', 'live', 'baseline_live'):
            self.assertEqual(DIGEST, record[name]['launch_digest'])


if __name__ == '__main__':
    unittest.main()
