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
        self.assertRegex(job, r"trap 'rm -f \"\$RUNNER_TEMP/identifier-denylist.txt\"' EXIT")
        whole = __import__('test_ci_stages').WORKFLOW.read_text()
        self.assertEqual(1, whole.count('secrets.AO_IDENTIFIER_DENYLIST'))
        trusted, head, work = self._ci_fixture()
        result = self._run_ci(work, trusted, head, 'private-canary\n')
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertFalse(self.marker.exists(), 'candidate scanner ran')
        self.assertIn('denylisted-term', result.stderr)
        self.assertIn('raw-evidence', result.stderr)  # the candidate's narrowed policy is ignored
        self.assertNotIn('private-canary', result.stdout + result.stderr)
        self.assertEqual([], list(self.runner_temp.iterdir()), 'secret file left behind')

    @requirements('PG-7')
    def test_pg7_missing_secret_fails_in_repo_and_forks_say_general_only(self):
        trusted, head, work = self._ci_fixture()
        for secret in ('', ' \n\t\n'):
            with self.subTest(empty=repr(secret)):
                result = self._run_ci(work, trusted, head, secret)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertIn('AO_IDENTIFIER_DENYLIST', result.stderr)
                self.assertIn('missing or empty', result.stderr)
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
        self.write('docs/requirements/unit/STATUS.md', 'Ran 12 tests in 3.210s\n')
        self.commit()
        self.assertEqual(0, self.scan(start + '..HEAD').returncode)
        policy = json.loads(self.policy.read_text())
        self.assertTrue(policy['forbidden_added_lines'])
