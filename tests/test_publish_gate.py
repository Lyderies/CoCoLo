"""PG: real temporary git histories and hook invocations, with synthetic identifiers."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_framework import requirements

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/check_identifiers.py'
HOOK = ROOT / '.githooks/pre-push'
ZERO = '0' * 40
SECRET = '/' + 'Users' + '/privateperson/work'
TEMP_SECRET = '/' + 'var/folders/ab/' + 'q' * 24


class PublishGateTests(unittest.TestCase):
    __why_not_scenario__ = 'Exercises the publishing boundary through real git histories and hooks.'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        self.repo.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.denylist = Path(self.temp.name) / 'private-terms'
        self.denylist.write_text('private-canary\n')
        self.env.update(AO_IDENTIFIER_DENYLIST=str(self.denylist), GIT_CONFIG_NOSYSTEM='1',
                        GIT_CONFIG_GLOBAL=os.devnull)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Example')
        self.git('config', 'user.email', 'noreply@github.com')
        self.write('safe.md', 'initial\n')
        self.base = self.commit()
        self.policy = ROOT / 'scripts/publish-policy.json'
        if self.policy.exists():
            self.write('scripts/publish-policy.json', self.policy.read_text())

    def git(self, *args, check=True):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, capture_output=True,
                              text=True, check=check, timeout=20)

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture', '--allow-empty')
        return self.git('rev-parse', 'HEAD').stdout.strip()

    def scan(self, revision=None):
        return subprocess.run([sys.executable, '-B', str(SCRIPT), '--range', revision or self.base + '..HEAD'],
                              cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=30)

    def hook(self, lines):
        if not HOOK.exists():
            self.fail('PG-3 pre-push hook missing')
        self.write('scripts/check_identifiers.py', SCRIPT.read_text())
        return subprocess.run([str(HOOK), 'origin', 'unused'], input=lines, cwd=self.repo,
                              env=self.env, capture_output=True, text=True, timeout=30)

    @requirements('PG-1')
    def test_pg1_intermediate_commit_is_scanned_without_values(self):
        self.write('evidence.md', SECRET + '\n' + TEMP_SECRET + '\nprivate-canary\n')
        bad = self.commit()
        self.write('evidence.md', 'scrubbed\n')
        self.commit()
        result = self.scan()
        self.assertEqual(1, result.returncode, result.stderr)
        for category in ('home-path', 'macos-temp-path', 'denylisted-term'):
            self.assertIn(category, result.stderr)
        self.assertIn(bad, result.stderr)
        self.assertIn('evidence.md', result.stderr)
        for value in (SECRET, TEMP_SECRET, 'private-canary', str(self.repo)):
            self.assertNotIn(value, result.stdout + result.stderr)

    @requirements('PG-1')
    def test_pg1_added_lines_only_and_allowlists(self):
        self.write('old.md', SECRET + '\nkeep\n')
        old = self.commit()
        self.write('old.md', SECRET + '\nkeep\nadded\n')
        self.write('allowed.md', '\n'.join(('/' + 'Users/example/file', 'noreply@github.com', 'events.local', '')))
        self.commit()
        self.assertEqual(0, self.scan(old + '..HEAD').returncode)
        self.assertEqual(0, self.scan('HEAD..HEAD').returncode)

    @requirements('PG-1')
    def test_pg1_unlistable_and_malformed_ranges_refuse_without_echo(self):
        for revision in ('missing..HEAD', 'HEAD', 'HEAD...HEAD', SECRET + '..HEAD', '--all..HEAD'):
            with self.subTest(kind=revision.split('..')[0] == 'missing'):
                result = self.scan(revision)
                self.assertEqual(2, result.returncode)
                self.assertIn('REFUSED:', result.stderr)
                self.assertNotIn(SECRET, result.stderr)

    @requirements('PG-1')
    def test_pg1_merge_resolution_and_nonfirst_parent_are_scanned(self):
        branch = self.git('branch', '--show-current').stdout.strip()
        self.git('checkout', '-qb', 'side')
        self.write('side.md', SECRET + '\n')
        side = self.commit()
        self.git('checkout', branch)
        self.write('main.md', 'clean\n')
        before = self.commit()
        self.git('merge', '--no-ff', '--no-commit', 'side')
        self.write('resolution.md', 'private-canary\n')
        merge = self.commit()
        result = self.scan(before + '..HEAD')
        self.assertEqual(1, result.returncode)
        self.assertIn(side, result.stderr)
        self.assertIn(merge, result.stderr)

    @requirements('PG-1')
    def test_pg1_hostile_path_is_redacted_and_rename_is_scanned(self):
        path = 'notes/private-canary\nname.md'
        self.write(path, SECRET + '\n')
        self.commit()
        result = self.scan()
        self.assertEqual(1, result.returncode)
        self.assertIn('[redacted]', result.stderr)
        self.assertNotIn('private-canary', result.stderr)
        self.assertNotIn(SECRET, result.stderr)
        self.git('mv', path, 'renamed.md')
        old = self.git('rev-parse', 'HEAD').stdout.strip()
        self.commit()
        self.assertEqual(1, self.scan(old + '..HEAD').returncode)

    @requirements('PG-1')
    def test_pg1_truncated_git_output_refuses(self):
        import test_check_identifiers
        check = test_check_identifiers.check
        self.assertTrue(hasattr(check, 'scan_range'), 'PG-1 range scanner missing')
        with patch.object(check, '_run_git', return_value=(0, b'', True)):
            with self.assertRaises(check.ScanRefused):
                check.scan_range(self.base + '..HEAD', ())

    @requirements('PG-1')
    def test_pg1_literal_pathspec_cannot_hide_content(self):
        self.write(':(exclude)*', SECRET + '\n')
        self.commit()
        result = self.scan()
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn('home-path', result.stderr)

    @requirements('PG-1')
    def test_pg1_binary_and_oversize_files_are_not_skipped(self):
        self.write('binary.dat', '\0' + SECRET + '\n')
        self.write('large.md', 'x' * (2 * 1024 * 1024 + 1) + '\n' + SECRET + '\n')
        self.commit()
        result = self.scan()
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn('binary.dat', result.stderr)
        self.assertIn('large.md', result.stderr)

    @requirements('PG-1')
    def test_pg1_shallow_history_refuses(self):
        self.commit()
        shallow = Path(self.temp.name) / 'shallow'
        subprocess.run(['git', 'clone', '-q', '--depth', '1', self.repo.as_uri(), str(shallow)],
                       env=self.env, check=True, capture_output=True, timeout=20)
        (shallow / 'scripts').mkdir(exist_ok=True)
        (shallow / 'scripts/publish-policy.json').write_text(self.policy.read_text())
        result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--range', ZERO + '..HEAD'],
                                cwd=shallow, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(2, result.returncode)
        self.assertIn('REFUSED:', result.stderr)

    @requirements('PG-3')
    def test_pg3_hook_scans_all_refs_and_blocks_intermediate_leak(self):
        safe = self.commit()
        self.write('bad.md', SECRET + '\n')
        bad = self.commit()
        self.write('bad.md', 'scrubbed\n')
        head = self.commit()
        lines = f'refs/heads/safe {safe} refs/heads/safe {self.base}\n'
        lines += f'refs/heads/main {head} refs/heads/main {self.base}\n'
        result = self.hook(lines)
        self.assertNotEqual(0, result.returncode)
        self.assertIn(bad, result.stderr)
        self.assertNotIn(SECRET, result.stderr)

    @requirements('PG-3')
    def test_pg3_new_refs_scan_history_deletions_skip_and_missing_base_refuses(self):
        self.write('bad.md', SECRET + '\n')
        head = self.commit()
        self.assertNotEqual(0, self.hook(f'refs/heads/new {head} refs/heads/new {ZERO}\n').returncode)
        self.assertEqual(0, self.hook(f'(delete) {ZERO} refs/heads/old {head}\n').returncode)
        self.assertEqual(0, self.hook('').returncode)
        self.assertNotEqual(0, self.hook(f'refs/heads/a {head} refs/heads/a {"f" * 40}\n').returncode)
        self.assertNotEqual(0, self.hook('malformed\n').returncode)

    @requirements('PG-3')
    def test_pg3_last_ref_without_newline_is_still_scanned(self):
        self.write('bad.md', SECRET + '\n')
        head = self.commit()
        result = self.hook(f'refs/heads/main {head} refs/heads/main {self.base}')
        self.assertEqual(1, result.returncode)
        self.assertIn('home-path', result.stderr)

    @requirements('PG-4')
    def test_pg4_policy_blocks_raw_additions_even_if_later_removed(self):
        forbidden = ('docs/batch-timings.json', 'docs/deep/raw.run.json',
                     'docs/requirements/unit/raw.log', 'docs/requirements/unit/red.txt',
                     'docs/requirements/unit/green-tests.txt', 'docs/requirements/unit/test-run.json',
                     'docs/requirements/unit/red.md', 'docs/requirements/unit/green.out',
                     'docs/requirements/unit/run')
        for path in forbidden:
            self.write(path, 'scrubbed raw record\n')
        bad = self.commit()
        for path in forbidden:
            (self.repo / path).unlink()
        self.commit()
        result = self.scan()
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn(bad, result.stderr)
        self.assertIn('raw-evidence', result.stderr)
        for path in forbidden:
            self.assertIn(path, result.stderr)

    @requirements('PG-4')
    def test_pg4_known_exceptions_are_complete_and_never_allow_readdition(self):
        self.assertTrue(self.policy.exists(), 'PG-4 policy missing')
        policy = json.loads(self.policy.read_text())
        from fnmatch import fnmatchcase
        tracked = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True,
                                 check=True, timeout=20).stdout.decode().split('\0')
        expected = sorted(p for p in tracked if any(fnmatchcase(p, pattern) for pattern in policy['forbidden_additions']))
        self.assertEqual(expected, policy['known_exceptions'])
        self.assertTrue(expected)
        self.write(expected[0], 'clean but raw\n')
        self.commit()
        self.assertEqual(1, self.scan().returncode)
        self.write('docs/requirements/unit/STATUS.md', 'short scrubbed summary\n')
        self.write('data/run.json', '{}\n')
        old = self.git('rev-parse', 'HEAD').stdout.strip()
        self.commit()
        self.assertEqual(0, self.scan(old + '..HEAD').returncode)

    @requirements('PG-4')
    def test_pg4_missing_or_malformed_policy_refuses_and_guidance_keeps_raw_outside(self):
        self.write('scripts/publish-policy.json', '{broken')
        self.assertEqual(2, self.scan().returncode)
        (self.repo / 'scripts/publish-policy.json').unlink()
        self.assertEqual(2, self.scan().returncode)
        for path in ('scripts/parallel_tests.py', 'docs/requirements/publish-gate/BUILDER.md', 'TESTING-framework.md'):
            text = (ROOT / path).read_text()
            self.assertIn('outside the repo', text)
            self.assertIn('short scrubbed summaries', text)

    @requirements('PG-5')
    def test_pg5_both_hooks_documented_and_precommit_still_blocks(self):
        guide = (ROOT / 'CONTRIBUTING.md').read_text()
        for phrase in ('pre-commit', 'pre-push', '--range', 'core.hooksPath .githooks'):
            self.assertIn(phrase, guide)
        self.write('scripts/check_identifiers.py', SCRIPT.read_text())
        self.write('bad.md', SECRET + '\n')
        self.git('add', '.')
        result = subprocess.run([str(ROOT / '.githooks/pre-commit')], cwd=self.repo, env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(1, result.returncode)
        self.assertIn('home-path', result.stderr)
        self.write('bad.md', 'safe\n')
        self.git('add', '.')
        result = subprocess.run([str(ROOT / '.githooks/pre-commit')], cwd=self.repo, env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stderr)
        self.git('config', 'user.email', 'person' + '@' + 'mailhost.io')
        result = subprocess.run([str(ROOT / '.githooks/pre-commit')], cwd=self.repo, env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(1, result.returncode)
        self.assertIn('non-noreply-email', result.stderr)
