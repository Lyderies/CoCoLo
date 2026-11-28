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
        self.assertEqual({'rev-parse', 'worktree', 'status', 'log', 'diff'},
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

if __name__ == '__main__':
    unittest.main()
