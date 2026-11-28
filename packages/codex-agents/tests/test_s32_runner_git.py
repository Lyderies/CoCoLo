"""Decision 669 (S32-GIT-HARDENED): the runner reads a repository's changes without running its helpers.

A real git repository whose own configuration names a hostile fsmonitor, pager, hooks, external diff,
textconv and clean filter: every runner git call (CoreRecords' change view, Records.snapshot_git and
Runner._git_dir) still answers, and none of those programs runs.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import tests.support  # noqa: F401
from codex_agents import git_plumbing
from codex_agents.runner import Runner
from codex_agents.runner_core_records import CoreRecords
from codex_agents.runner_records import Records
from test_framework import requirements


class RunnerGitHardeningTests(unittest.TestCase):
    __why_not_scenario__ = 'Real git and a real hostile repository; the runner functions are called directly, no runner process or session is needed.'

    def setUp(self):
        self.git = git_plumbing.git_executable()
        if self.git is None:
            self.skipTest('no trusted git on this machine')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.project, self.markers = base / 'project', base / 'markers'
        self.project.mkdir()
        self.markers.mkdir()

        def plain(*args):
            subprocess.run([self.git, '-C', str(self.project), *args], check=True, capture_output=True,
                           env={'PATH': os.defpath, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'})

        self.plain, self.base = plain, base
        plain('init', '-q', '-b', 'main')
        plain('config', 'user.email', 'fixture@example.invalid')
        plain('config', 'user.name', 'fixture')
        (self.project / 'a.txt').write_text('one\n')
        (self.project / '.gitattributes').write_text('*.txt diff=hostile filter=hostile\n')
        plain('add', 'a.txt', '.gitattributes')
        plain('commit', '-q', '-m', 'first')
        hooks = self.project / '.git' / 'hooks'
        for name, setting in (('fsmonitor', 'core.fsmonitor'), ('pager', 'core.pager'),
                              ('external', 'diff.external'), ('textconv', 'diff.hostile.textconv'),
                              ('clean', 'filter.hostile.clean'), ('gpg', 'gpg.program')):
            script = base / ('hostile-' + name)
            script.write_text('#!/bin/sh\ntouch %s\ncat\n' % (self.markers / name))
            script.chmod(0o755)
            plain('config', setting, str(script))
        plain('config', 'log.showSignature', 'true')
        plain('config', 'diff.hostile.command', str(base / 'hostile-external'))
        for hook in ('post-checkout', 'post-index-change', 'reference-transaction'):
            (hooks / hook).write_text('#!/bin/sh\ntouch %s\n' % (self.markers / hook))
            (hooks / hook).chmod(0o755)
        (self.project / 'a.txt').write_text('two\n')       # a changed file: status and diff must read it
        (self.project / 'new.txt').write_text('new\n')

    def ran(self):
        return sorted(path.name for path in self.markers.iterdir())

    @requirements('S32-GIT-HARDENED')
    def test_the_runners_change_view_runs_none_of_the_repositorys_helpers(self):
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        self.assertTrue(records.sync_changes(self.project))
        changes = json.loads((records.dir / 'changes.json').read_text())
        tree = changes['worktrees'][0]
        self.assertEqual('main', tree['branch'])
        self.assertEqual(['first'], [commit['summary'] for commit in tree['commits']])
        self.assertEqual({'a.txt': 'M', 'new.txt': '?'}, {f['path']: f['status'] for f in tree['files']})
        diffs = [json.loads(line) for line in (records.dir / 'diffs.jsonl').read_text().splitlines()]
        self.assertEqual(['a.txt'], [row['path'] for row in diffs])
        self.assertIn('+two', diffs[0]['diff'])
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_the_runners_branch_and_git_dir_reads_run_none_of_the_repositorys_helpers(self):
        records = Records(Path(self.tmp.name) / 'records')
        records.snapshot_git(self.project)
        self.assertEqual('main', records.state()['branch'])
        runner = object.__new__(Runner)
        runner.project, runner.policy = self.project, {}
        self.assertEqual((True, (self.project / '.git').resolve()), runner._git_dir())
        outside = Path(self.tmp.name) / 'not-a-repository'
        outside.mkdir()
        runner.project = outside
        self.assertEqual((True, None), runner._git_dir())
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_every_runner_git_call_uses_the_plumbing_executable_options_and_environment(self):
        calls = []
        from codex_agents import runner_proc
        original = runner_proc.run

        def recording(argv, **options):
            calls.append((argv, options.get('env')))
            return original(argv, **options)

        from unittest import mock
        with mock.patch.object(runner_proc, 'run', side_effect=recording):
            CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1).sync_changes(self.project)
            Records(Path(self.tmp.name) / 'records').snapshot_git(self.project)
            runner = object.__new__(Runner)
            runner.project, runner.policy = self.project, {}
            runner._git_dir()
        self.assertTrue(calls)
        for argv, env in calls:
            self.assertEqual(self.git, argv[0])
            self.assertEqual(list(git_plumbing.GIT_OPTIONS), argv[1:1 + len(git_plumbing.GIT_OPTIONS)])
            self.assertLessEqual(git_plumbing.GIT_ENVIRONMENT.items(), env.items())
        self.assertEqual({'rev-parse', 'ls-tree', 'ls-files', 'cat-file', 'rev-list'},  # decision 678 (was 669's porcelain set)
                         {argv[argv.index('-C') + 2] for argv, _ in calls})


    def hostile(self, name):
        script = self.base / ('hostile-' + name)
        script.write_text('#!/bin/sh\ntouch %s\ncat\n' % (self.markers / name))
        script.chmod(0o755)
        return str(script)

    def read_everything(self):
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        self.assertTrue(records.sync_changes(self.project))
        Records(Path(self.tmp.name) / 'records').snapshot_git(self.project)
        runner = object.__new__(Runner)
        runner.project, runner.policy = self.project, {}
        self.assertTrue(runner._git_dir()[0])
        diffs = [json.loads(line) for line in (records.dir / 'diffs.jsonl').read_text().splitlines()]
        self.assertEqual(['a.txt'], [row['path'] for row in diffs])
        self.assertIn('+two', diffs[0]['diff'])

    @requirements('S32-GIT-HARDENED')
    def test_drivers_named_in_the_git_dirs_info_attributes_never_run(self):
        # Decision 672: $GIT_DIR/info/attributes is read whatever the attribute source; its drivers must not run.
        (self.project / '.git' / 'info').mkdir(exist_ok=True)
        (self.project / '.git' / 'info' / 'attributes').write_text(
            '*.txt filter=infoclean diff=infodiff\n*.md filter=infoprocess\n')
        self.plain('config', 'filter.infoclean.clean', self.hostile('info-clean'))
        self.plain('config', 'filter.infoclean.smudge', self.hostile('info-smudge'))
        self.plain('config', 'filter.infoclean.required', 'true')
        self.plain('config', 'diff.infodiff.textconv', self.hostile('info-textconv'))
        self.plain('config', 'diff.infodiff.command', self.hostile('info-command'))
        self.read_everything()
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_a_long_running_filter_process_never_runs(self):
        (self.project / '.git' / 'info').mkdir(exist_ok=True)
        (self.project / '.git' / 'info' / 'attributes').write_text('*.txt filter=longrunning\n')
        self.plain('config', 'filter.longrunning.process', self.hostile('process'))
        self.plain('config', 'filter.longrunning.required', 'true')
        self.read_everything()
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_a_credential_helper_and_pager_settings_never_run(self):
        self.plain('config', 'credential.helper', self.hostile('credential'))
        self.plain('config', 'core.askPass', self.hostile('askpass'))
        for command in ('status', 'log', 'diff', 'worktree'):
            self.plain('config', 'pager.' + command, self.hostile('pager-' + command))
        self.read_everything()
        self.assertEqual([], self.ran())

    # Decision 674: driver names are read as raw bytes and fail closed; a repository whose drivers cannot all be
    # switched off exactly shows a plain reason instead of its changes, and nothing runs.
    UNSAFE = 'CoCoLo cannot show changes for this repository safely'

    def raw_config(self, key, value):
        with open(self.project / '.git' / 'config', 'ab') as stream:
            section, name, variable = key
            stream.write(b'[%s "%s"]\n\t%s = %s\n' % (section, name, variable, value))

    def refused(self):
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        self.assertTrue(records.sync_changes(self.project))
        self.assertEqual({'worktrees': 'unknown', 'reason': self.UNSAFE},
                         json.loads((records.dir / 'changes.json').read_text()))
        self.assertEqual('', (records.dir / 'diffs.jsonl').read_text())
        return records

    @requirements('S32-GIT-HARDENED')
    def test_a_filter_name_with_a_non_ascii_byte_fails_closed_with_a_plain_reason(self):
        (self.project / '.git' / 'info').mkdir(exist_ok=True)
        (self.project / '.git' / 'info' / 'attributes').write_bytes(b'*.txt filter=bad\xffname\n')
        self.raw_config((b'filter', b'bad\xffname', b'clean'), self.hostile('nonascii').encode())
        self.refused()
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_a_filter_name_with_an_equals_sign_fails_closed_with_a_plain_reason(self):
        (self.project / '.git' / 'info').mkdir(exist_ok=True)
        (self.project / '.git' / 'info' / 'attributes').write_text('*.txt filter=a=b\n')
        self.raw_config((b'filter', b'a=b', b'clean'), self.hostile('equals').encode())
        self.refused()
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_a_filter_defined_in_an_included_file_never_runs(self):
        (self.project / '.git' / 'info').mkdir(exist_ok=True)
        (self.project / '.git' / 'info' / 'attributes').write_text('*.txt filter=included\n')
        extra = self.base / 'extra.cfg'
        extra.write_text('[filter "included"]\n\tclean = %s\n\trequired = true\n' % self.hostile('included'))
        self.plain('config', 'include.path', str(extra))
        self.read_everything()
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_inherited_git_config_environment_settings_never_reach_a_runner_git_call(self):
        from unittest import mock
        (self.project / '.git' / 'info').mkdir(exist_ok=True)
        (self.project / '.git' / 'info' / 'attributes').write_text('*.txt filter=inherited\n')
        inherited = {'GIT_CONFIG_COUNT': '2', 'GIT_CONFIG_KEY_0': 'filter.inherited.clean',
                     'GIT_CONFIG_VALUE_0': self.hostile('inherited'), 'GIT_CONFIG_KEY_1': 'filter.inherited.required',
                     'GIT_CONFIG_VALUE_1': 'true',
                     'GIT_CONFIG_PARAMETERS': "'filter.inherited.smudge'='%s'" % self.hostile('parameters')}
        with mock.patch.dict(os.environ, inherited):
            self.read_everything()
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_a_filter_defined_after_every_check_still_never_runs(self):
        # Decision 676: a check followed by a porcelain read is a race (an include written in between defines
        # filter.late.clean and info/attributes activates it); the change view reads helper-free plumbing only.
        from unittest import mock
        from codex_agents import runner_proc
        (self.project / '.git' / 'info').mkdir(exist_ok=True)
        (self.project / '.git' / 'info' / 'attributes').write_text('*.txt filter=late diff=late\n')
        late = self.base / 'late.cfg'
        late.write_text('')
        self.plain('config', 'include.path', str(late))
        original = getattr(runner_proc, '_drivers_off', None)

        def check_then_change(*args, **options):
            answer = original(*args, **options) if original else ()
            late.write_text('[filter "late"]\n\tclean = %s\n\tprocess = %s\n[diff "late"]\n\ttextconv = %s\n'
                            % (self.hostile('late-clean'), self.hostile('late-process'), self.hostile('late-textconv')))
            return answer

        with mock.patch.object(runner_proc, '_drivers_off', side_effect=check_then_change, create=True):
            records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
            self.assertTrue(records.sync_changes(self.project))
        self.assertEqual([], self.ran())
        changes = json.loads((records.dir / 'changes.json').read_text())
        self.assertEqual({'a.txt': 'M', 'new.txt': '?'}, {f['path']: f['status'] for f in changes['worktrees'][0]['files']})
        self.assertEqual('Contents are shown without git filters.', changes['note'])


class RunnerChangeViewEquivalenceTests(unittest.TestCase):
    """Decision 676: on a normal repository the plumbing-only change view equals S32's porcelain one."""
    __why_not_scenario__ = 'Real git on a fixture repository; the runner function and git porcelain are compared directly.'

    def setUp(self):
        self.git = git_plumbing.git_executable()
        if self.git is None:
            self.skipTest('no trusted git on this machine')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name).resolve() / 'project'
        self.project.mkdir()
        for args in (('init', '-q', '-b', 'main'), ('config', 'user.email', 'fixture@example.invalid'),
                     ('config', 'user.name', 'fixture')):
            self.porcelain(*args)
        files = {'staged.txt': 'one\ntwo\nthree\n', 'unstaged.txt': 'alpha\nbeta\n', 'both.txt': 'x\ny\nz\n',
                 'deleted.txt': 'gone\n', 'staged-delete.txt': 'bye\n', 'clean.txt': 'same\n',
                 'noeol.txt': 'last line', 'dir/inner.txt': 'inner\n', 'bin.dat': 'a\0b\n'}
        for name, text in files.items():
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_text(text)
        self.porcelain('add', '.')
        self.porcelain('commit', '-q', '-m', 'first commit')
        (self.project / 'clean.txt').write_text('same\nmore\n')
        self.porcelain('commit', '-q', '-am', 'second: a longer subject line')
        (self.project / 'staged.txt').write_text('one\nTWO\nthree\n')
        (self.project / 'both.txt').write_text('x\nY\nz\n')
        self.porcelain('add', 'staged.txt', 'both.txt')
        (self.project / 'both.txt').write_text('x\nY\nz\nw\n')
        (self.project / 'unstaged.txt').write_text('alpha\nbeta\ngamma\n')
        (self.project / 'noeol.txt').write_text('last line changed')
        (self.project / 'dir' / 'inner.txt').write_text('inner\nnew\n')
        (self.project / 'bin.dat').write_text('a\0c\n')
        (self.project / 'deleted.txt').unlink()
        self.porcelain('rm', '-q', 'staged-delete.txt')
        (self.project / 'added.txt').write_text('fresh\n')
        self.porcelain('add', 'added.txt')
        (self.project / 'untracked.txt').write_text('u\n')
        (self.project / 'newdir').mkdir()
        (self.project / 'newdir' / 'a.txt').write_text('a\n')
        (self.project / '.gitignore').write_text('ignored.txt\n')
        (self.project / 'ignored.txt').write_text('i\n')

    def porcelain(self, *args):
        return subprocess.run([self.git, '-C', str(self.project), *args], check=True, capture_output=True,
                              env={'PATH': os.defpath, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1',
                                   'LC_ALL': 'C.UTF-8'}).stdout.decode('utf-8', 'replace')

    def s32_view(self):
        """S32's change view (runner_core_records at c64317c4), computed with git porcelain."""
        from codex_agents.runner_core_records import DIFF_MAX, MAX_COMMITS, MAX_DIFFS, MAX_FILES
        out = self.porcelain('status', '--porcelain', '-z')
        files, parts, i = [], out.split('\0'), 0
        while i < len(parts):
            e = parts[i]
            i += 1
            if len(e) < 4:
                continue
            x, y, path = e[0], e[1], e[3:]
            if x in 'RC':
                i += 1
            files.append({'path': path, 'status': '?' if x == '?' else (x if x != ' ' else y)})
        files = files[:MAX_FILES]
        commits = []
        for line in self.porcelain('log', '-n', str(MAX_COMMITS), '--format=%h%x09%s').splitlines():
            cid, _, summary = line.partition('\t')
            commits.append({'id': cid, 'summary': summary[:200]})
        branch = self.porcelain('rev-parse', '--abbrev-ref', 'HEAD').strip()
        diffs = []
        for f in files[:MAX_DIFFS]:
            if f['status'] != '?':
                d = self.porcelain('diff', 'HEAD', '--', f['path'])
                if d:
                    diffs.append({'path': f['path'], 'diff': d.encode()[:DIFF_MAX].decode('utf-8', 'ignore')})
        return {'name': 'project', 'branch': branch, 'files': files, 'commits': commits}, diffs

    @requirements('S32-GIT-HARDENED')
    def test_the_plumbing_change_view_equals_s32s_for_staged_unstaged_untracked_diff_and_log(self):
        expected, expected_diffs = self.s32_view()
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        self.assertTrue(records.sync_changes(self.project))
        changes = json.loads((records.dir / 'changes.json').read_text())
        self.assertEqual([expected], changes['worktrees'])
        diffs = [json.loads(line) for line in (records.dir / 'diffs.jsonl').read_text().splitlines()]
        self.assertEqual(expected_diffs, [{'path': row['path'], 'diff': row['diff']} for row in diffs])
        self.assertGreater(len(expected['files']), 8)          # the fixture covers every kind of change

    @requirements('S32-GIT-HARDENED')
    def test_hashing_past_its_budget_says_so_and_a_later_update_completes_the_view(self):
        from unittest import mock
        from codex_agents import runner_core_records
        expected, _ = self.s32_view()
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        updates = []
        with mock.patch.object(runner_core_records, 'HASH_BUDGET_BYTES', 12):
            for _ in range(40):
                self.assertTrue(records.sync_changes(self.project))
                changes = json.loads((records.dir / 'changes.json').read_text())
                updates.append(changes.get('reason'))
                if isinstance(changes['worktrees'], list):
                    break
        self.assertEqual(CoreRecords.STILL_READING, updates[0])
        self.assertGreater(len(updates), 2)
        self.assertEqual([expected], changes['worktrees'])

    @requirements('S32-GIT-HARDENED')
    def test_a_file_past_the_diff_read_bound_is_listed_without_diff_text(self):
        from codex_agents.runner_core_records import DIFF_MAX
        big = self.project / 'big.txt'
        big.write_text('line\n' * (DIFF_MAX * 4 // 5 + 10))
        self.porcelain('add', 'big.txt')
        self.porcelain('commit', '-q', '-m', 'big', '--', 'big.txt')  # only big.txt; the fixture's staged changes stay
        big.write_text('changed\n' + big.read_text())
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        self.assertTrue(records.sync_changes(self.project))
        files = json.loads((records.dir / 'changes.json').read_text())['worktrees'][0]['files']
        self.assertIn({'path': 'big.txt', 'status': 'M'}, files)
        diffs = [json.loads(line)['path'] for line in (records.dir / 'diffs.jsonl').read_text().splitlines()]
        self.assertNotIn('big.txt', diffs)
        self.assertIn('staged.txt', diffs)

    @requirements('S32-GIT-HARDENED')
    def test_linked_worktrees_are_listed_as_s32_listed_them(self):
        other = Path(self.tmp.name).resolve() / 'linked'
        self.porcelain('worktree', 'add', '-q', '-b', 'side', str(other))
        (other / 'side.txt').write_text('s\n')
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        self.assertTrue(records.sync_changes(self.project))
        trees = json.loads((records.dir / 'changes.json').read_text())['worktrees']
        expected = [line[9:] for line in self.porcelain('worktree', 'list', '--porcelain').splitlines()
                    if line.startswith('worktree ')]
        self.assertEqual([Path(p).name for p in expected], [t['name'] for t in trees])
        self.assertEqual(['main', 'side'], [t['branch'] for t in trees])
        self.assertEqual([{'path': 'side.txt', 'status': '?'}], trees[1]['files'])

if __name__ == '__main__':
    unittest.main()
