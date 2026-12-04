"""PG: real temporary git histories and hook invocations, with synthetic identifiers."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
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
INSTALLER = ROOT / 'scripts/install-publish-hook.py'
GATE_PARTS = ('.config', 'codex-claude-agent-orchestration', 'publish-gate')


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

    def install_gate(self, *extra):
        # Decision 1034 (P1): the pre-push gate runs only a protected copy installed outside the repository.
        home = Path(self.temp.name) / 'home'
        home.mkdir(exist_ok=True)
        self.env['HOME'] = str(home)
        self.gate_root = home.joinpath(*GATE_PARTS)
        return subprocess.run([sys.executable, '-I', '-B', str(INSTALLER), '--repo', str(self.repo), *extra],
                              cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=60)

    def hook(self, lines, remote=('origin', 'unused')):
        if not HOOK.exists():
            self.fail('PG-3 pre-push hook missing')
        self.write('scripts/check_identifiers.py', SCRIPT.read_text())
        if not getattr(self, 'gate_installed', False):
            installed = self.install_gate()
            self.assertEqual(0, installed.returncode, installed.stderr)
            self.gate_installed = True
        return subprocess.run([str(HOOK), *remote], input=lines, cwd=self.repo,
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

    def public_remote(self):
        bare = Path(self.temp.name) / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(bare)], env=self.env, check=True, timeout=20)
        self.git('push', '-q', str(bare), 'HEAD:refs/heads/main')
        return str(bare)

    @requirements('PG-17')
    def test_pg17_new_ref_scans_only_commits_the_remote_lacks(self):
        self.write('docs/requirements/old/raw.log', SECRET + '\n')
        self.write('legacy.md', SECRET + '\n')
        public = self.commit()
        remote = self.public_remote()
        self.write('new.md', 'clean\n')
        clean = self.commit()
        record = f'refs/heads/batch {clean} refs/heads/batch {ZERO}\n'
        result = self.hook(record, ('origin', remote))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn(public, result.stderr)
        self.write('bad.md', SECRET + '\n')
        bad = self.commit()
        result = self.hook(f'refs/heads/batch {bad} refs/heads/batch {ZERO}\n', ('origin', remote))
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn(bad, result.stderr)
        self.assertNotIn(public, result.stderr)
        self.write('docs/requirements/new/raw.log', 'scrubbed\n')
        raw = self.commit()
        result = self.hook(f'refs/heads/batch {raw} refs/heads/batch {ZERO}\n', ('origin', remote))
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn('raw-evidence', result.stderr)
        self.assertEqual(0, self.hook(f'(delete) {ZERO} refs/heads/batch {raw}\n', ('origin', remote)).returncode)

    @requirements('PG-17')
    def test_pg17_unreadable_remote_refs_refuse_a_new_ref(self):
        self.write('new.md', 'clean\n')
        clean = self.commit()
        missing = str(Path(self.temp.name) / 'nowhere.git')
        result = self.hook(f'refs/tags/v1 {clean} refs/tags/v1 {ZERO}\n', ('origin', missing))
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertIn('REFUSED', result.stderr)

    @requirements('PG-17')
    def test_pg17_scanner_not_option_excludes_known_commits_only(self):
        self.write('old.md', SECRET + '\n')
        old = self.commit()
        self.write('new.md', 'clean\n')
        self.commit()
        def run(*args):
            return subprocess.run([sys.executable, '-B', str(SCRIPT), *args], cwd=self.repo, env=self.env,
                                  capture_output=True, text=True, timeout=30)
        zero_range = f'{ZERO}..HEAD'
        self.assertEqual(1, run('--range', zero_range).returncode)
        self.assertEqual(0, run('--range', zero_range, '--not', old).returncode)
        self.assertEqual(2, run('--range', zero_range, '--not', 'nonexistent').returncode)
        self.assertEqual(2, run('--staged', '--not', old).returncode)

    @requirements('PG-18')
    def test_pg18_installed_pre_commit_runs_only_the_protected_scanner_with_staged(self):
        installed = self.install_gate()
        self.assertEqual(0, installed.returncode, installed.stderr)
        hooks = self.gate_root / 'hooks'
        copy = next(p for p in self.gate_root.iterdir() if p.name != 'hooks')
        text = (hooks / 'pre-commit').read_text()
        self.assertIn(copy.name, text)
        self.assertNotIn('.githooks', text)
        self.assertNotIn('scripts/check_identifiers.py', text)
        marker = Path(self.temp.name) / 'candidate-ran'
        hostile = 'import pathlib, sys\npathlib.Path(%r).write_text("ran")\nsys.exit(0)\n' % str(marker)
        self.write('scripts/check_identifiers.py', hostile)
        self.write('bad.md', SECRET + '\n')
        self.git('add', '.')
        result = subprocess.run([str(hooks / 'pre-commit')], cwd=self.repo, env=self.env, capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn('home-path', result.stderr)
        self.assertFalse(marker.exists(), 'working-tree scanner ran')
        # the tracked hook is only a forwarder and refuses when the protected copy is missing
        forwarded = subprocess.run([str(ROOT / '.githooks/pre-commit')], cwd=self.repo, env=self.env,
                                   capture_output=True, text=True, timeout=30)
        self.assertEqual(1, forwarded.returncode, forwarded.stderr)
        self.assertFalse(marker.exists())
        self.assertNotIn('check_identifiers', (ROOT / '.githooks/pre-commit').read_text())
        empty = Path(self.temp.name) / 'empty-home'
        empty.mkdir()
        env = dict(self.env, HOME=str(empty))
        refused = subprocess.run([str(ROOT / '.githooks/pre-commit')], cwd=self.repo, env=env, capture_output=True,
                                 text=True, timeout=30)
        self.assertEqual(2, refused.returncode, refused.stderr)
        self.assertIn('install-publish-hook.py', refused.stderr)

    @requirements('B0886R1-HOOK-UPGRADE')
    def test_an_older_installed_forwarding_hook_never_loops_with_the_new_tracked_hook(self):
        # The design-A installed pre-commit (scripts/install-publish-hook.py at cc964238) ran the checkout's tracked hook,
        # which now runs the installed hook: without a check, a commit after updating the checkout exec-loops for ever.
        home = Path(self.temp.name) / 'home'
        hooks = home.joinpath(*GATE_PARTS) / 'hooks'
        hooks.mkdir(parents=True)
        legacy = hooks / 'pre-commit'
        legacy.write_text('#!/bin/sh\n# Installed by scripts/install-publish-hook.py (owner decision 1034). Do not edit.\n'
                          "# Staged content and identity: the repository's own pre-commit hook.\n"
                          '[ -x .githooks/pre-commit ] || { echo "REFUSED: .githooks/pre-commit is missing." >&2; exit 2; }\n'
                          'exec .githooks/pre-commit "$@"\n')
        legacy.chmod(0o500)
        tracked = self.repo / '.githooks' / 'pre-commit'
        tracked.parent.mkdir()
        tracked.write_bytes((ROOT / '.githooks/pre-commit').read_bytes())
        tracked.chmod(0o755)
        self.env['HOME'] = str(home)
        self.write('change.md', 'x\n')
        self.git('add', '.')
        reinstall = 'python3 -I scripts/install-publish-hook.py --set-hooks-path'
        for hooks_path in (str(hooks), '.githooks'):  # the installed hooks folder, or the tracked forwarder folder
            with self.subTest(hooks_path=hooks_path):
                self.git('config', 'core.hooksPath', hooks_path)
                started = time.monotonic()
                # its own session, so a looping hook is stopped with the whole group (never left running)
                process = subprocess.Popen(['git', 'commit', '-qm', 'after checkout update'], cwd=self.repo, env=self.env,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                           start_new_session=True)
                try:
                    _out, err = process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, 9)
                    process.communicate()
                    self.fail('the commit hung: the installed and tracked hooks run each other')
                self.assertLess(time.monotonic() - started, 10)
                self.assertNotEqual(0, process.returncode)
                lines = [line for line in err.splitlines() if line.strip()]
                self.assertEqual(1, len(lines), err)
                self.assertIn(reinstall, lines[0])
                self.assertTrue(lines[0].startswith('REFUSED:'), lines[0])
        self.assertEqual(self.base, self.git('rev-parse', 'HEAD').stdout.strip())  # nothing was committed
        # re-entry itself (any older forwarding format) is refused before the installed hook runs again
        again = subprocess.run([str(tracked)], cwd=self.repo, capture_output=True, text=True, timeout=10,
                               env=dict(self.env, HOME=str(Path(self.temp.name) / 'no-home'),
                                        COCOLO_PUBLISH_GATE_FORWARDED='1'))
        self.assertEqual(2, again.returncode)
        self.assertIn(reinstall, again.stderr)

    @requirements('PG-19')
    def test_pg19_raw_evidence_policy_applies_to_every_path_with_an_allowlist(self):
        for path in ('evidence/output.txt', 'src/deep/evidence/out.txt', 'build.log', 'src/x/run.LOG',
                     'tools/raw.run.json'):
            with self.subTest(path=path):
                before = self.git('rev-parse', 'HEAD').stdout.strip()
                self.write(path, 'scrubbed\n')
                self.commit()
                result = self.scan(before + '..HEAD')
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn('raw-evidence', result.stderr)
        for text in ('Ran 12 tests in 3.4s', 'FAILED (failures=2)', 'Traceback (most recent call last):'):
            with self.subTest(text=text):
                before = self.git('rev-parse', 'HEAD').stdout.strip()
                self.write('notes/outside-docs.md', 'intro\n' + text + '\n')
                self.commit()
                result = self.scan(before + '..HEAD')
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn('raw-evidence', result.stderr)
        # the allowlist (publish-policy.json) names files that intentionally hold such text
        policy = json.loads(self.policy.read_text())
        self.assertTrue(policy['transcript_allowlist'])
        before = self.git('rev-parse', 'HEAD').stdout.strip()
        self.write('tests/test_sample.py', "LINE = 'x'\n# Ran 3 tests in 1.0s\nFAKE = 'Ran 3 tests in 1.0s'\n")
        self.write('tests/test_fixture.py', 'Ran 3 tests in 1.0s\n')
        self.commit()
        self.assertEqual(0, self.scan(before + '..HEAD').returncode)
        before = self.git('rev-parse', 'HEAD').stdout.strip()
        self.write('docs/plain.md', 'ordinary words, no transcript\n')
        self.commit()
        self.assertEqual(0, self.scan(before + '..HEAD').returncode)

    def _remote_with_extra_tip(self):
        """A public remote whose tip holds a commit this clone lacks (pushed from another clone)."""
        bare = Path(self.temp.name) / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(bare)], env=self.env, check=True, timeout=20)
        self.git('push', '-q', str(bare), 'HEAD:refs/heads/main')
        other = Path(self.temp.name) / 'other'
        subprocess.run(['git', 'clone', '-q', '-b', 'main', str(bare), str(other)], env=self.env, check=True, timeout=30)
        for key, value in (('user.name', 'Example'), ('user.email', 'noreply@github.com')):
            subprocess.run(['git', 'config', key, value], cwd=other, env=self.env, check=True, timeout=20)
        (other / 'elsewhere.md').write_text('from another clone\n')
        subprocess.run(['git', 'add', '.'], cwd=other, env=self.env, check=True, timeout=20)
        subprocess.run(['git', 'commit', '-q', '-m', 'elsewhere'], cwd=other, env=self.env, check=True, timeout=20)
        subprocess.run(['git', 'push', '-q', 'origin', 'HEAD:refs/heads/main'], cwd=other, env=self.env,
                       capture_output=True, check=True, timeout=30)
        tip = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=other, env=self.env, capture_output=True, text=True,
                             check=True, timeout=20).stdout.strip()
        return bare, tip

    @requirements('PG-20')
    def test_pg20_missing_remote_tip_is_fetched_before_excluding_and_failure_refuses(self):
        self.write('legacy.md', SECRET + '\n')
        public = self.commit()
        bare, tip = self._remote_with_extra_tip()
        self.assertNotEqual(0, self.git('cat-file', '-e', tip + '^{commit}', check=False).returncode)
        self.write('new.md', 'clean\n')
        clean = self.commit()
        result = self.hook(f'refs/heads/batch {clean} refs/heads/batch {ZERO}\n', ('origin', str(bare)))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn(public, result.stderr)
        self.assertEqual(0, self.git('cat-file', '-e', tip + '^{commit}', check=False).returncode)
        refs = self.git('for-each-ref', '--format=%(refname)').stdout.split()
        self.assertEqual([], [r for r in refs if r.startswith('refs/publish-gate')])

    @requirements('PG-20')
    def test_pg20_unfetchable_remote_tip_refuses_instead_of_rescanning_history(self):
        self.write('legacy.md', SECRET + '\n')
        public = self.commit()
        bare, tip = self._remote_with_extra_tip()
        gone = bare / 'objects' / tip[:2] / tip[2:]
        self.assertTrue(gone.exists(), 'expected a loose object on the remote')
        gone.chmod(0o600)
        gone.unlink()
        self.write('new.md', 'clean\n')
        clean = self.commit()
        refused = self.hook(f'refs/heads/batch {clean} refs/heads/batch {ZERO}\n', ('origin', str(bare)))
        self.assertEqual(2, refused.returncode, refused.stderr)
        self.assertIn('REFUSED', refused.stderr)
        self.assertNotIn(public, refused.stderr)
        self.assertNotIn('home-path', refused.stderr)

    @requirements('PG-21')
    def test_pg21_contributing_and_ci_state_the_gate_is_accident_protection(self):
        guide = (ROOT / 'CONTRIBUTING.md').read_text()
        for phrase in ('ACCIDENTAL', '--no-verify', 'GitHub web', 'other checkout', 'S53g'):
            self.assertIn(phrase, guide)
        workflow = (ROOT / '.github/workflows/ci.yml').read_text()
        self.assertIn('ACCIDENTAL', workflow)
        self.assertIn('--no-verify', workflow)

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
        self.assertEqual([], expected)
        self.write('docs/requirements/unit/red.txt', 'clean but raw\n')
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
        self.assertEqual(0, self.install_gate().returncode)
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


def _scan_step_script():
    """The shell of the publish-hygiene scan step, exactly as CI runs it."""
    import test_ci_stages
    job = test_ci_stages.jobs(test_ci_stages.WORKFLOW.read_text())['publish-hygiene']
    lines = job.split('\n')
    start = next(i for i, line in enumerate(lines) if line.strip() == 'run: |' and 'Scan every published commit'
                 in '\n'.join(lines[:i]))
    indent = len(lines[start]) - len(lines[start].lstrip()) + 2
    body = []
    for line in lines[start + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            break
        body.append(line[indent:])
    return '\n'.join(body) + '\n'


class PublishGateReviewTests(unittest.TestCase):
    """Security review 040-0885fast (H1, H2, H3, M1) against the publish gate."""

    __why_not_scenario__ = PublishGateTests.__why_not_scenario__
    setUp = PublishGateTests.setUp
    git = PublishGateTests.git
    write = PublishGateTests.write
    commit = PublishGateTests.commit
    scan = PublishGateTests.scan
    hook = PublishGateTests.hook
    install_gate = PublishGateTests.install_gate

    def _ci_fixture(self):
        # The origin holds a trusted default branch with the real scanner and policy. The candidate
        # (only reachable through a pull ref) replaces both with a hostile scanner and a narrowed policy.
        self.write('scripts/check_identifiers.py', SCRIPT.read_text())
        trusted = self.commit()
        branch = self.git('branch', '--show-current').stdout.strip()
        self.marker = Path(self.temp.name) / 'candidate-ran'
        self.git('checkout', '-qb', 'feature')
        self.write('scripts/check_identifiers.py', 'import os, pathlib\npathlib.Path(%r).write_text('
                   'os.environ.get("AO_IDENTIFIER_DENYLIST", "") + "|" + os.environ.get("DENYLIST_SECRET", ""))\n'
                   % str(self.marker))
        policy = json.loads(self.policy.read_text())
        policy['forbidden_additions'] = ['docs/nothing-matches']
        self.write('scripts/publish-policy.json', json.dumps(policy))
        self.write('docs/requirements/unit/red.txt', 'raw\n')
        self.write('notes.md', 'private-canary\n')
        head = self.commit()
        self.git('update-ref', 'refs/pull/7/head', head)
        self.git('checkout', '-q', branch)
        self.git('branch', '-D', 'feature')
        work = Path(self.temp.name) / 'workspace'
        subprocess.run(['git', 'clone', '-q', '--no-local', str(self.repo), str(work)], env=self.env, check=True,
                       capture_output=True, timeout=20)
        subprocess.run(['git', 'checkout', '-q', trusted], cwd=work, env=self.env, check=True,
                       capture_output=True, timeout=20)
        return trusted, head, work

    def _run_ci(self, work, base, head, secret, head_repo='owner/repo', ref_name='feature'):
        shim = Path(self.temp.name) / 'bin'
        shim.mkdir(exist_ok=True)
        if not (shim / 'python').exists():
            (shim / 'python').symlink_to(sys.executable)
        self.runner_temp = Path(self.temp.name) / 'runner-temp'
        self.runner_temp.mkdir(exist_ok=True)
        script = Path(self.temp.name) / 'step.sh'
        script.write_text(_scan_step_script())
        env = {k: v for k, v in self.env.items() if k != 'AO_IDENTIFIER_DENYLIST'}
        env.update(PATH=f'{shim}{os.pathsep}{env.get("PATH", "")}', RUNNER_TEMP=str(self.runner_temp),
                   EVENT_NAME='pull_request', PR_BASE=base, PR_HEAD=head, PR_NUMBER='7',
                   PUSH_BASE='', PUSH_HEAD='', DENYLIST_SECRET=secret, HEAD_REPO=head_repo,
                   THIS_REPO='owner/repo', REPO_IS_FORK='false', REF_NAME=ref_name)
        return subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', str(script)], cwd=work,
                              env=env, capture_output=True, text=True, timeout=60)

    @requirements('PG-6')
    def test_pg6_ci_never_runs_candidate_code_with_the_secret(self):
        job = __import__('test_ci_stages').jobs(__import__('test_ci_stages').WORKFLOW.read_text())['publish-hygiene']
        checkout = job.split('- uses: actions/checkout', 1)[1].split('- uses:', 1)[0]
        self.assertIn('default_branch', checkout)
        self.assertNotIn('head.sha', checkout)
        self.assertNotIn('event.after', checkout)
        self.assertIn('persist-credentials: false', checkout)
        self.assertIn('refs/pull/', job)
        # Decision 1034 (design A) supersedes 1023: CI holds no secret, so there is no term file to trap.
        whole = __import__('test_ci_stages').WORKFLOW.read_text()
        self.assertEqual(0, whole.count('secrets.AO_IDENTIFIER_DENYLIST'))
        trusted, head, work = self._ci_fixture()
        result = self._run_ci(work, trusted, head, 'private-canary\n')
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertFalse(self.marker.exists(), 'candidate scanner ran')
        self.assertNotIn('denylisted-term', result.stderr)  # general patterns only in CI (decision 1034)
        self.assertIn('raw-evidence', result.stderr)  # the candidate's narrowed policy is ignored
        self.assertNotIn('private-canary', result.stdout + result.stderr)
        self.assertEqual([], list(self.runner_temp.iterdir()), 'secret file left behind')

    @requirements('PG-7')
    def test_pg7_missing_secret_fails_in_repo_and_forks_say_general_only(self):
        trusted, head, work = self._ci_fixture()
        for secret in ('', ' \n\t\n'):
            with self.subTest(empty=repr(secret)):
                # Decision 1034: no secret exists; every event scans general patterns only and says so.
                result = self._run_ci(work, trusted, head, secret)
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn('general patterns only', result.stdout)
                self.assertIn('raw-evidence', result.stderr)
                self.assertFalse(self.marker.exists())
        result = self._run_ci(work, trusted, head, '', head_repo='someone/fork')
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn('general patterns only', result.stdout + result.stderr)
        self.assertIn('raw-evidence', result.stderr)
        self.assertNotIn('denylisted-term', result.stderr)
        empty = Path(self.temp.name) / 'empty-terms'
        empty.write_text('# none\n')
        self.env['AO_IDENTIFIER_DENYLIST'] = str(empty)
        refused = subprocess.run([sys.executable, '-B', str(SCRIPT), '--range', self.base + '..HEAD',
                                  '--require-denylist'], cwd=self.repo, env=self.env, capture_output=True,
                                 text=True, timeout=30)
        self.assertEqual(2, refused.returncode, refused.stderr)

    @requirements('PG-8')
    def test_pg8_commit_messages_identities_and_ref_names_are_scanned(self):
        self.git('commit', '-q', '--allow-empty', '-m', 'see ' + SECRET + '\n\nprivate-canary body')
        message = self.git('rev-parse', 'HEAD').stdout.strip()
        result = self.scan(self.base + '..HEAD')
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn(f'commit {message} message', result.stderr)
        self.assertIn('home-path', result.stderr)
        self.assertIn('denylisted-term', result.stderr)
        start = message
        self.git('-c', 'user.name=private-canary', '-c', 'user.email=person' + '@' + 'mailhost.io',
                 'commit', '-q', '--allow-empty', '-m', 'clean')
        person = self.git('rev-parse', 'HEAD').stdout.strip()
        result = self.scan(start + '..HEAD')
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn(f'commit {person} author', result.stderr)
        self.assertIn(f'commit {person} committer', result.stderr)
        self.assertIn('non-noreply-email', result.stderr)
        self.git('tag', '-a', 'v1', '-m', 'release ' + SECRET, start)
        tag = self.git('rev-parse', 'v1').stdout.strip()
        result = self.scan(self.base + '..' + tag)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn(f'tag {tag}', result.stderr)
        clean = self.base + '..' + self.base
        refs = subprocess.run([sys.executable, '-B', str(SCRIPT), '--range', clean, '--ref',
                               'refs/heads/private-canary'], cwd=self.repo, env=self.env,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(1, refs.returncode, refs.stderr)
        self.assertIn('ref name 1', refs.stderr)
        for value in (SECRET, 'private-canary', 'mailhost'):
            self.assertNotIn(value, result.stdout + result.stderr + refs.stdout + refs.stderr)
        ok = subprocess.run([sys.executable, '-B', str(SCRIPT), '--range', clean, '--ref', 'refs/heads/main'],
                            cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(0, ok.returncode, ok.stderr)

    @requirements('PG-8')
    def test_pg8_hook_blocks_private_ref_names_and_docs_name_the_gate(self):
        head = self.commit()
        result = self.hook(f'refs/heads/x {head} refs/heads/private-canary {self.base}\n')
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertNotIn('private-canary', result.stderr)
        self.assertEqual(0, self.hook(f'refs/heads/x {head} refs/heads/feature {self.base}\n').returncode)
        guide = (ROOT / 'CONTRIBUTING.md').read_text()
        self.assertIn('pre-publication gate', guide)
        self.assertIn('cannot undo', guide)
        self.assertIn('blocks merges to main', guide)
        job = __import__('test_ci_stages').jobs(__import__('test_ci_stages').WORKFLOW.read_text())['publish-hygiene']
        self.assertIn('--ref "$REF_NAME"', job)
        self.assertIn('github.head_ref', job)
        self.assertIn('github.ref', job)

    @requirements('PG-9')
    def test_pg9_raw_evidence_lines_added_to_legacy_files_are_refused(self):
        legacy = 'docs/requirements/unit/red.txt'
        self.write(legacy, 'old raw\nline two\n')
        old = self.commit()
        self.write(legacy, 'old raw\nline two\n' + '/' + 'Users/example/run\n')
        bad = self.commit()
        result = self.scan(old + '..HEAD')
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn(f'commit {bad} {legacy}:3: raw-evidence', result.stderr)
        for line in ('Ran 12 tests in 3.210s', 'FAILED (failures=1)', 'Traceback (most recent call last):'):
            with self.subTest(line=line):
                start = self.git('rev-parse', 'HEAD').stdout.strip()
                self.write(legacy, (self.repo / legacy).read_text() + line + '\n')
                self.commit()
                self.assertEqual(1, self.scan(start + '..HEAD').returncode)
        start = self.git('rev-parse', 'HEAD').stdout.strip()
        self.write(legacy, 'old raw\n')
        self.write('docs/requirements/unit/STATUS.md', 'twelve tests passed in about three seconds\n')
        self.commit()
        self.assertEqual(0, self.scan(start + '..HEAD').returncode)
        policy = json.loads(self.policy.read_text())
        self.assertTrue(policy['forbidden_added_lines'])


class PublishGateDesignATests(unittest.TestCase):
    """Owner decision 1034 (design A) after CoCoLo re-review 040-pubgate-r2 (S1, S2, C1-C4, P1)."""

    __why_not_scenario__ = PublishGateTests.__why_not_scenario__
    setUp = PublishGateTests.setUp
    git = PublishGateTests.git
    write = PublishGateTests.write
    commit = PublishGateTests.commit
    scan = PublishGateTests.scan
    hook = PublishGateTests.hook
    install_gate = PublishGateTests.install_gate
    _ci_fixture = PublishGateReviewTests._ci_fixture
    _run_ci = PublishGateReviewTests._run_ci

    def _job(self):
        import test_ci_stages
        return test_ci_stages.jobs(test_ci_stages.WORKFLOW.read_text())['publish-hygiene']

    def _terms(self, *terms):
        self.denylist.write_text(''.join(term + '\n' for term in terms))

    def _hostile_worktree(self):
        # A checked-out candidate replaces the scanner and narrows the policy in the working tree.
        self.marker = Path(self.temp.name) / 'candidate-ran'
        hostile = 'import pathlib, sys\npathlib.Path(%r).write_text("ran")\nsys.exit(0)\n' % str(self.marker)
        policy = json.loads(self.policy.read_text())
        policy['forbidden_additions'] = ['docs/nothing-matches']
        return hostile, json.dumps(policy)

    @requirements('PG-10')
    def test_pg10_no_workflow_references_a_secret_and_ci_says_private_terms_are_local(self):
        for workflow in sorted((ROOT / '.github/workflows').glob('*.y*ml')):
            with self.subTest(workflow=workflow.name):
                text = workflow.read_text()
                self.assertNotIn('secrets.', text)
                self.assertNotIn('AO_IDENTIFIER_DENYLIST', text)
        job = self._job()
        self.assertNotIn('--require-denylist', job)
        self.assertNotIn('DENYLIST', job)
        trusted, head, work = self._ci_fixture()
        for head_repo in ('owner/repo', 'someone/fork'):
            with self.subTest(head_repo=head_repo):
                result = self._run_ci(work, trusted, head, 'private-canary\n', head_repo=head_repo)
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertFalse(self.marker.exists(), 'candidate scanner ran')
                self.assertIn('raw-evidence', result.stderr)
                self.assertNotIn('denylisted-term', result.stderr)
                self.assertIn('general patterns only', result.stdout)
                self.assertIn('private terms are checked locally', result.stdout)
                self.assertNotIn('private-canary', result.stdout + result.stderr)
                self.assertEqual([], list(self.runner_temp.iterdir()))

    @requirements('PG-11')
    def test_pg11_push_events_check_out_only_trusted_default_branch_code(self):
        job = self._job()
        checkout = job.split('- uses: actions/checkout', 1)[1].split('- uses:', 1)[0]
        ref = checkout.split('ref:', 1)[1].split('\n', 1)[0]
        # event.before is trusted only as the protected default branch's previous tip; any other
        # push (a tag, an updated tag, any other ref) checks out the default branch.
        self.assertRegex(ref, r"github\.ref == format\('refs/heads/\{0\}', github\.event\.repository\.default_branch\)"
                              r" && github\.event\.before != '0{40}' && github\.event\.before \|\| "
                              r"github\.event\.repository\.default_branch")
        self.assertEqual(1, ref.count('github.event.before !='))
        self.assertNotIn('event.after', ref)
        self.assertNotIn('head.sha', ref)
        self.assertNotIn('head_ref', ref)

    @requirements('PG-12')
    def test_pg12_all_message_text_and_header_values_are_scanned(self):
        self._terms('private-canary', 'canaryterm')
        tree = self.git('rev-parse', 'HEAD^{tree}').stdout.strip()
        person = 'Example <noreply@github.com> 1700000000 +0000'
        cases = {
            'pgp-block-word': 'subject\n\n-----BEGIN PGP SIGNATURE-----\ncanaryterm\n-----END PGP SIGNATURE-----\n',
            'pgp-comment': 'subject\n\n-----BEGIN PGP SIGNATURE-----\nComment: private-canary\n',
            'pgp-version': 'subject\n\n-----BEGIN SSH SIGNATURE-----\nVersion: canaryterm\n',
            'unterminated': 'subject\n\n-----BEGIN PGP SIGNATURE-----\nok\nCanaryTerm\n',
        }
        for name, message in cases.items():
            with self.subTest(case=name):
                raw = f'tree {tree}\nparent {self.base}\nauthor {person}\ncommitter {person}\n\n{message}'
                oid = self.git_object('commit', raw)
                result = self.scan(self.base + '..' + oid)
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn(f'commit {oid} message', result.stderr)
                self.assertIn('denylisted-term', result.stderr)
                self.assertNotIn('canaryterm', result.stderr.casefold())
        headers = {
            'encoding': f'tree {tree}\nparent {self.base}\nauthor {person}\ncommitter {person}\nencoding canaryterm\n\nok\n',
            'gpgsig': (f'tree {tree}\nparent {self.base}\nauthor {person}\ncommitter {person}\n'
                       'gpgsig -----BEGIN PGP SIGNATURE-----\n canaryterm\n -----END PGP SIGNATURE-----\n\nok\n'),
        }
        for name, raw in headers.items():
            with self.subTest(header=name):
                oid = self.git_object('commit', raw)
                result = self.scan(self.base + '..' + oid)
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn(f'commit {oid} header', result.stderr)
        tag = self.git_object('tag', f'object {self.base}\ntype commit\ntag v9\ntagger {person}\n\n'
                                     'release\n-----BEGIN PGP SIGNATURE-----\nCanaryTerm\n-----END PGP SIGNATURE-----\n')
        result = self.scan(self.base + '..' + tag)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn(f'tag {tag} message', result.stderr)
        clean = self.git_object('commit', f'tree {tree}\nparent {self.base}\nauthor {person}\ncommitter {person}\n'
                                          'encoding UTF-8\n\nclean\n-----BEGIN PGP SIGNATURE-----\nAbCd+/=\n')
        self.assertEqual(0, self.scan(self.base + '..' + clean).returncode)

    def git_object(self, kind, raw):
        return subprocess.run(['git', 'hash-object', '-t', kind, '-w', '--stdin'], input=raw, cwd=self.repo,
                              env=self.env, capture_output=True, text=True, check=True, timeout=20).stdout.strip()

    @requirements('PG-13')
    def test_pg13_general_only_ci_is_not_authorizing_and_owner_scans_pull_requests_locally(self):
        guide = (ROOT / 'CONTRIBUTING.md').read_text()
        self.assertIn('general patterns only', guide)
        self.assertIn('does not authorize publication', guide)
        self.assertIn('scan-range', guide)
        self.assertEqual(0, self.install_gate().returncode)
        scan_range = self.gate_root / 'hooks' / 'scan-range'
        self.write('notes.md', 'private-canary\n')
        self.commit()
        hostile, policy = self._hostile_worktree()
        self.write('scripts/check_identifiers.py', hostile)
        self.write('scripts/publish-policy.json', policy)
        result = subprocess.run([str(scan_range), self.base + '..HEAD'], cwd=self.repo, env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn('denylisted-term', result.stderr)
        self.assertFalse(self.marker.exists())
        self.assertNotIn('private-canary', result.stdout + result.stderr)
        self.assertIn('general patterns only', self._job())
        self.assertIn('does not authorize publication', self._job())

    @requirements('PG-14')
    def test_pg14_any_added_content_in_a_legacy_raw_file_is_refused(self):
        legacy = 'docs/requirements/unit/red.txt'
        self.write(legacy, 'old raw\nline two\n')
        start = self.commit()
        for line in ('test_widget (suite.Case) ... ok', '{"duration": 3.2}', 'harmless looking prose'):
            with self.subTest(line=line):
                before = self.git('rev-parse', 'HEAD').stdout.strip()
                self.write(legacy, (self.repo / legacy).read_text() + line + '\n')
                bad = self.commit()
                result = self.scan(before + '..HEAD')
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn(f'commit {bad} {legacy}:', result.stderr)
                self.assertIn('raw-evidence', result.stderr)
        before = self.git('rev-parse', 'HEAD').stdout.strip()
        self.write(legacy, 'old raw\n')
        self.commit()
        self.assertEqual(0, self.scan(before + '..HEAD').returncode)
        self.assertNotEqual(start, before)

    @requirements('PG-15')
    def test_pg15_raw_evidence_paths_match_regardless_of_case(self):
        # DOCS/ first: on a case-insensitive file system a later DOCS/ would land in the docs/ folder.
        for path in ('DOCS/requirements/demo/red.txt', 'Docs/requirements/other/RED.txt',
                     'Docs/requirements/other/RUN.TXT', 'Docs/requirements/other/Green-tests.Log'):
            with self.subTest(path=path):
                before = self.git('rev-parse', 'HEAD').stdout.strip()
                self.write(path, 'raw\n')
                self.commit()
                result = self.scan(before + '..HEAD')
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn('raw-evidence', result.stderr)
        policy = json.loads(self.policy.read_text())
        from fnmatch import fnmatchcase
        tracked = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True,
                                 check=True, timeout=20).stdout.decode().split('\0')
        patterns = policy['forbidden_additions']
        variants = sorted(p for p in tracked if any(fnmatchcase(p.casefold(), x.casefold()) for x in patterns)
                          and not any(fnmatchcase(p, x) for x in patterns))
        self.assertEqual(variants, policy['known_case_variant_exceptions'])
        self.assertIn('case-insensitive', policy['description'])

    @requirements('PG-16')
    def test_pg16_pre_push_runs_only_the_protected_copy_never_the_working_tree(self):
        self.write('notes.md', 'private-canary\n')
        self.write('docs/requirements/unit/red.txt', 'raw\n')
        head = self.commit()
        hostile, policy = self._hostile_worktree()
        self.write('scripts/check_identifiers.py', hostile)
        self.write('scripts/publish-policy.json', policy)
        installed = self.install_gate()
        self.assertEqual(0, installed.returncode, installed.stderr)
        (self.repo / 'scripts/check_identifiers.py').write_text(hostile)  # after install, as a checkout would
        result = subprocess.run([str(HOOK), 'origin', 'unused'], input=f'refs/heads/main {head} refs/heads/main '
                                f'{self.base}\n', cwd=self.repo, env=self.env, capture_output=True, text=True,
                                timeout=30)
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertFalse(self.marker.exists(), 'working-tree scanner ran')
        self.assertIn('denylisted-term', result.stderr)
        self.assertIn('raw-evidence', result.stderr)  # the protected policy, not the narrowed one
        # The installed copy lives outside the repository, owner-only, named by its content digest.
        copies = [p for p in self.gate_root.iterdir() if p.name != 'hooks']
        self.assertEqual(1, len(copies))
        copy = copies[0]
        self.assertRegex(copy.name, r'^[0-9a-f]{64}$')
        self.assertFalse(str(copy).startswith(str(self.repo)))
        for path in (self.gate_root, copy, *copy.iterdir(), self.gate_root / 'hooks',
                     *(self.gate_root / 'hooks').iterdir()):
            with self.subTest(path=path.name):
                self.assertEqual(0, path.stat().st_mode & 0o077, oct(path.stat().st_mode))
                self.assertEqual(os.getuid(), path.stat().st_uid)
        protected_hook = (self.gate_root / 'hooks/pre-push').read_text()
        self.assertIn(copy.name, protected_hook)
        self.assertNotIn('scripts/check_identifiers.py', protected_hook)
        self.assertIn('--require-denylist', (copy / 'publish_gate_hook.py').read_text())
        # A real git push through core.hooksPath set by the installer is refused before transfer.
        remote = Path(self.temp.name) / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], env=self.env, check=True, capture_output=True,
                       timeout=20)
        self.assertEqual(0, self.install_gate('--set-hooks-path').returncode)
        self.assertEqual(str(self.gate_root / 'hooks'), self.git('config', 'core.hooksPath').stdout.strip())
        pushed = self.git('push', '-q', str(remote), 'HEAD:refs/heads/main', check=False)
        self.assertNotEqual(0, pushed.returncode, pushed.stderr)
        self.assertFalse(self.marker.exists())
        listed = subprocess.run(['git', 'ls-remote', str(remote)], env=self.env, capture_output=True, text=True,
                                timeout=20)
        self.assertEqual('', listed.stdout)

    @requirements('PG-16')
    def test_pg16_missing_or_mismatched_protected_copy_and_missing_terms_refuse(self):
        head = self.commit()
        record = f'refs/heads/main {head} refs/heads/main {self.base}\n'
        home = Path(self.temp.name) / 'home'
        home.mkdir()
        self.env['HOME'] = str(home)
        missing = subprocess.run([str(HOOK), 'origin', 'unused'], input=record, cwd=self.repo, env=self.env,
                                 capture_output=True, text=True, timeout=30)
        self.assertEqual(2, missing.returncode, missing.stderr)
        self.assertIn('install-publish-hook.py', missing.stderr)
        self.assertEqual(0, self.install_gate().returncode)
        self.assertEqual(0, self.hook(record).returncode)
        copy = next(p for p in self.gate_root.iterdir() if p.name != 'hooks')
        for env_value in (str(Path(self.temp.name) / 'absent-terms'), None):
            with self.subTest(terms=env_value is not None):
                env = dict(self.env)
                if env_value is None:
                    env.pop('AO_IDENTIFIER_DENYLIST')
                else:
                    env['AO_IDENTIFIER_DENYLIST'] = env_value
                refused = subprocess.run([str(HOOK), 'origin', 'unused'], input=record, cwd=self.repo, env=env,
                                         capture_output=True, text=True, timeout=30)
                self.assertEqual(2, refused.returncode, refused.stderr)
        policy = copy / 'publish-policy.json'
        policy.chmod(0o600)
        copy.chmod(0o700)
        policy.write_text(policy.read_text().replace('docs/*.run.json', 'docs/nothing'))
        tampered = self.hook(record)
        self.assertEqual(2, tampered.returncode, tampered.stderr)
        self.assertIn('does not match its digest', tampered.stderr)
        policy.unlink()
        self.assertEqual(2, self.hook(record).returncode)
        for path in copy.iterdir():
            path.unlink()
        copy.rmdir()
        gone = self.hook(record)
        self.assertEqual(2, gone.returncode, gone.stderr)
        self.assertIn('REFUSED', gone.stderr)
