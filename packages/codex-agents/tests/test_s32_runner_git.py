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

    def unavailable(self, records):
        # Decisions 680, 697: the git change view is off; the record is an empty format-2 list (files come only from agent actions), never a diff.
        self.assertEqual({'v': 2, 'agents': [], 'dropped_agents': {
            'count': 0, 'files': 0, 'commands': 0, 'outside': 0, 'unreadable': 0}},
                         json.loads((records.dir / 'changes.json').read_text()))
        self.assertEqual('', (records.dir / 'diffs.jsonl').read_text())

    @requirements('S32-GIT-HARDENED')
    def test_the_change_view_is_off_and_reads_nothing_from_a_hostile_repository(self):
        import subprocess as processes
        from unittest import mock
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        records.dir.mkdir(parents=True)
        (records.dir / 'changes.json').write_text(json.dumps({'worktrees': [{'name': 'stale', 'files': []}]}))
        (records.dir / 'diffs.jsonl').write_text(json.dumps({'path': 'a.txt', 'diff': '+stale', 'ts': 1}) + '\n')
        with mock.patch.object(processes, 'Popen', side_effect=AssertionError('a process was started')), \
                mock.patch('os.open', wraps=os.open) as opened:
            self.assertTrue(records.sync_changes(self.project))
        self.assertFalse([c for c in opened.call_args_list if str(self.project) in str(c.args[0])])
        self.unavailable(records)                  # the stale list and diff from an earlier version are gone
        self.assertEqual([], self.ran())

    @requirements('S32-GIT-HARDENED')
    def test_the_runner_refuses_every_git_subcommand_but_rev_parse(self):
        from codex_agents import runner_proc
        for subcommand in ('status', 'diff', 'log', 'ls-files', 'ls-tree', 'cat-file', 'rev-list', 'worktree'):
            with self.subTest(subcommand=subcommand), self.assertRaises(ValueError):
                runner_proc.git(self.project, subcommand)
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
        self.assertEqual({'rev-parse'},  # decision 680 (was 678's plumbing set; the change view is off)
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
        self.unavailable(records)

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

    # Decision 674 hostile names, kept as guards after decision 680: nothing runs and the fixed reason shows.

    def raw_config(self, key, value):
        with open(self.project / '.git' / 'config', 'ab') as stream:
            section, name, variable = key
            stream.write(b'[%s "%s"]\n\t%s = %s\n' % (section, name, variable, value))

    def refused(self):
        records = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: 1)
        self.assertTrue(records.sync_changes(self.project))
        self.unavailable(records)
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

    @requirements('S32-GIT-HARDENED', 'A4R-9')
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
        original = runner_proc.run
        injected = []

        def check_then_change(*args, **options):
            # A4R-9: injected at runner_proc.run (it exists): after every check, right before each git call runs.
            late.write_text('[filter "late"]\n\tclean = %s\n\tprocess = %s\n[diff "late"]\n\ttextconv = %s\n'
                            % (self.hostile('late-clean'), self.hostile('late-process'), self.hostile('late-textconv')))
            injected.append(True)
            return original(*args, **options)

        with mock.patch.object(runner_proc, 'run', side_effect=check_then_change):
            self.read_everything()
        self.assertTrue(injected, 'the race was never injected')
        self.assertEqual([], self.ran())



class ChangeViewUpgradeTests(unittest.TestCase):
    """Decision 682: lists and diffs persisted by an earlier version never outlive the runner's start."""
    __why_not_scenario__ = 'The packaged runner start is stopped right after it takes its lock; no session or provider starts.'

    @requirements('S32-GIT-HARDENED')
    def test_an_upgraded_runner_replaces_persisted_lists_and_diffs_before_it_can_pause(self):
        from unittest import mock
        from tests.goal_runner_support import base_policy
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / 'project'
            records = project / '.orch' / 'records'
            records.mkdir(parents=True)
            (records / 'changes.json').write_text(json.dumps(
                {'worktrees': [{'name': 'old', 'branch': 'main', 'files': [{'path': 'secret.txt', 'status': 'M'}],
                                'commits': []}]}))
            (records / 'diffs.jsonl').write_text(json.dumps({'path': 'secret.txt', 'diff': '+old', 'ts': 1}) + '\n')
            runner = Runner(project, base_policy())
            seen = {}

            class Paused(Exception):
                pass

            def paused(*_):          # the runner stops here, as a paused or not yet working runner would
                seen['changes'] = json.loads((records / 'changes.json').read_text())
                seen['diffs'] = (records / 'diffs.jsonl').read_text()
                raise Paused()

            with mock.patch.object(runner, 'load_state', side_effect=paused):
                with self.assertRaises(Paused):
                    runner.run()
            runner.shutdown()
        self.assertEqual({'v': 2, 'agents': [], 'dropped_agents': {
            'count': 0, 'files': 0, 'commands': 0, 'outside': 0, 'unreadable': 0}},
                         seen['changes'])
        self.assertEqual('', seen['diffs'])

if __name__ == '__main__':
    unittest.main()
