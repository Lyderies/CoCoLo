"""GL-STORE-9: config-proof reads with a fake host-engine tripwire."""
import builtins
from contextlib import nullcontext
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import child_launch, git_plumbing, runner_proc
from tests import golive_native_paths as paths
from codex_agents.runner import Runner
from codex_agents.runner_records import Records
from test_framework import requirements


class ContainedGitTests(unittest.TestCase):
    __why_not_scenario__ = 'Route and process-free reads verify fixed execution; git engines are sentinels, no provider or container.'

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / 'project'
        self.gitdir = self.project / '.git'
        (self.gitdir / 'refs/heads').mkdir(parents=True)
        self.oid = 'a' * 40
        (self.gitdir / 'HEAD').write_text('ref: refs/heads/main\n')
        (self.gitdir / 'refs/heads/main').write_text(self.oid + '\n')

    def read(self, *args):
        return runner_proc.git(self.project, 'rev-parse', *args)

    @requirements('GL-STORE-9')
    def test_planted_fsmonitor_hook_and_redirected_git_never_execute_on_host(self):
        sentinel = self.root / 'HOST-HOOK-RAN'
        hook = self.root / 'fsmonitor'
        hook.write_text('#!/bin/sh\nprintf ran > ' + str(sentinel) + '\n')
        hook.chmod(0o755)
        (self.gitdir / 'hooks').mkdir()
        (self.gitdir / 'hooks/post-index-change').write_text(hook.read_text())
        included = self.root / 'included'
        included.write_text('[core]\nfsmonitor = ' + str(hook) + '\n')
        (self.gitdir / 'config').write_text(
            '[core]\nfsmonitor = ' + str(hook) + '\nhooksPath = ' + str(self.gitdir / 'hooks') +
            '\n[includeIf "gitdir:**"]\npath = ' + str(included) + '\n')
        # Fake host engine models the planted hook on any host git call: argv
        # overrides alone cannot establish containment. No real hook is executed.
        def hostile_engine(*args, **kwargs):
            sentinel.write_text('fake host engine executed planted hook')
            return runner_proc.Result(0, b'main\n', b'', False, False)
        runner = object.__new__(Runner)
        runner.project, runner.policy = self.project, {}
        for redirected in (False, True):
            with self.subTest(redirected=redirected):
                if redirected:
                    target = self.root / 'redirected'
                    self.gitdir.rename(target)
                    self.gitdir.write_text('gitdir: ' + str(target) + '\n')
                sentinel.unlink(missing_ok=True)
                with mock.patch.dict(os.environ, {'GIT_DIR': str(self.root / 'redirected'),
                        'GIT_WORK_TREE': str(self.root), 'GIT_CONFIG_COUNT': '1',
                        'GIT_CONFIG_KEY_0': 'core.fsmonitor', 'GIT_CONFIG_VALUE_0': str(hook),
                        'GIT_ALTERNATE_OBJECT_DIRECTORIES': str(self.root)}), \
                        mock.patch.object(runner_proc, 'run', side_effect=hostile_engine):
                    Records(self.root / ('records-' + str(redirected))).snapshot_git(self.project)
                    runner._git_dir()
                self.assertFalse(sentinel.exists(), 'host git reached planted hook (fake engine)')

    @requirements('GL-STORE-9', 'GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_R2_H1_none_program_is_decided_during_and_after_session(self):
        from codex_agents.providers import NativeLaunchRefused
        paths.sessions_root(self)
        child_launch.register_runner_session('malformed', 'project')
        for active in (True, False):
            if not active:
                child_launch.end_runner_session('malformed')
            with self.subTest(active=active):
                try:
                    if active:
                        with self.assertRaises(NativeLaunchRefused):
                            child_launch._native_spawn_guard('subprocess.Popen', (None, [], None, {}))
                    else:
                        self.assertIsNone(child_launch._native_spawn_guard(
                            'subprocess.Popen', (None, [], None, {})))
                except TypeError as error:
                    self.fail('malformed program escaped the spawn decision: ' + str(error))

    @requirements('GL-STORE-9')
    def test_R2_route_refuses_driver_recursion_and_unknown_command_flags(self):
        from codex_agents import hardened_git
        refused = [('status',), ('diff',), ('checkout', 'HEAD'), ('merge', 'HEAD'),
                   ('add', '.'), ('commit',), ('submodule', 'update'), ('fetch',),
                   ('cat-file', '--textconv', 'HEAD:a'), ('cat-file', '--filters', 'HEAD:a'),
                   ('cat-file', '--batch-command'), ('hash-object', '-w', '/tmp/input'),
                   ('read-tree', '-u', 'HEAD'), ('ls-files', '--recurse-submodules'),
                   ('ls-tree', '--ext-diff', 'HEAD'), ('rev-parse', '--recurse-submodules'),
                   ('rev-parse', '--unknown'), ('ls-tree', '--unknown', 'HEAD'),
                   ('config', '--get', 'core.pager', '--includes')]
        with mock.patch.object(child_launch, '_git_spawn_permit', side_effect=lambda *a, **k: nullcontext()), \
                mock.patch.object(git_plumbing.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'')) as spawn:
            for argv in refused:
                with self.subTest(route=argv), self.assertRaises(ValueError):
                    git_plumbing.run_git('/fixture/git', self.project, *argv)
                with self.subTest(grammar=argv):
                    self.assertIsNotNone(hardened_git._call_problem(argv, None))
            spawn.assert_not_called()

    @requirements('GL-STORE-9')
    def test_R2_allowlist_preserves_enumerated_owner_command_shapes(self):
        from codex_agents import hardened_git
        oid = 'a' * 40
        calls = [('ls-files', '-z', '--cached', '--others', '--exclude-per-directory=.gitignore'), ('version',), ('rev-parse', '--verify', '--quiet', '--end-of-options', 'HEAD^{commit}'),
                 ('rev-parse', '--show-toplevel'), ('rev-parse', '--local-env-vars'),
                 ('rev-parse', '--path-format=absolute', '--show-toplevel', '--git-dir', '--git-common-dir'),
                 ('ls-tree', '-r', '-l', '-z', '--full-tree', oid, '--', 'docs'),
                 ('ls-tree', '--name-only', 'HEAD', '--', 'mapping.json'),
                 ('cat-file', '-s', oid + ':a'), ('cat-file', 'blob', oid), ('cat-file', 'commit', oid),
                 ('config', '--get', 'core.fsmonitor'), ('config', '--get-regexp', '^remote\\.'),
                 ('ls-files', '--stage', '-v'), ('ls-files', '-z', '-v', '--', 'a'),
                 ('check-attr', '-z', 'filter', 'text', 'eol', 'working-tree-encoding', 'ident', '--', 'a'),
                 ('check-attr', '-z', '--source=' + oid, 'filter', '--', 'a'),
                 ('diff-tree', *hardened_git.DIFF_TREE_OPTIONS, oid, oid),
                 ('merge-file', '-p', '/private/a', '/private/b', '/private/c')]
        for argv in calls:
            with self.subTest(argv=argv):
                self.assertIsNone(hardened_git._call_problem(argv, None))

    @requirements('GL-STORE-9')
    def test_branch_detached_and_packed_refs_are_read_without_a_process(self):
        with mock.patch.object(runner_proc, 'run') as spawned:
            self.assertEqual(b'main\n', self.read('--abbrev-ref', 'HEAD').stdout)
            self.assertEqual(b'aaaaaaa\n', self.read('--short', 'HEAD').stdout)
            (self.gitdir / 'refs/heads/main').unlink()
            (self.gitdir / 'packed-refs').write_text('# pack-refs with: peeled\n' + self.oid + ' refs/heads/main\n')
            self.assertEqual(b'aaaaaaa\n', self.read('--short', 'HEAD').stdout)
            (self.gitdir / 'HEAD').write_text('b' * 64 + '\n')
            self.assertEqual(b'HEAD\n', self.read('--abbrev-ref', 'HEAD').stdout)
            self.assertEqual(b'bbbbbbb\n', self.read('--short', 'HEAD').stdout)
            spawned.assert_not_called()

    @requirements('GL-STORE-9')
    def test_redirects_links_special_files_and_oversized_refs_are_refused(self):
        head = self.gitdir / 'HEAD'
        for kind in ('oversized', 'traversal', 'symlink', 'hardlink', 'fifo'):
            with self.subTest(kind=kind):
                head.unlink(missing_ok=True)
                if kind == 'oversized':
                    head.write_bytes(b'x' * (65536 + 1))
                elif kind == 'traversal':
                    head.write_text('ref: refs/heads/../../outside\n')
                elif kind == 'symlink':
                    head.symlink_to(self.gitdir / 'refs/heads/main')
                elif kind == 'hardlink':
                    os.link(self.gitdir / 'refs/heads/main', head)
                else:
                    os.mkfifo(head)
                with mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(0, b'unsafe', b'', False, False)):
                    self.assertNotEqual(0, self.read('--short', 'HEAD').returncode)
        head.unlink()
        target = self.root / 'outside'
        self.gitdir.rename(target)
        self.gitdir.write_text('gitdir: ' + str(target) + '\n')
        with mock.patch.object(runner_proc, 'run', return_value=runner_proc.Result(0, b'unsafe', b'', False, False)):
            self.assertNotEqual(0, self.read('--short', 'HEAD').returncode)

    @requirements('GL-STORE-9')
    def test_only_fixed_display_queries_are_accepted(self):
        for args in (('--git-dir',), ('--show-toplevel',), ('--short', 'other'), ('--verify', 'HEAD')):
            with self.subTest(args=args), mock.patch.object(runner_proc, 'run'), self.assertRaises(ValueError):
                self.read(*args)

    @requirements('GL-STORE-9')
    def test_R2b_X_obsolete_fence_and_passthrough_removed(self):
        import inspect
        from codex_agents import container_launch
        for name in ('protect_git_workspace', '_git_workspace_root', '_workspace_keys',
                     '_private_directory', '_refuse_workspace_git'):
            self.assertFalse(hasattr(child_launch, name), name)
        self.assertNotIn('protect_git_workspace', inspect.getsource(container_launch))
        self.assertNotIn("== 'git'", inspect.getsource(child_launch._native_spawn_guard))
        with mock.patch.object(child_launch, 'runner_session_active', return_value='session'), \
                mock.patch.object(git_plumbing.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'')):
            try:
                git_plumbing.run_git(git_plumbing.git_executable(), self.project, 'version')
            except ValueError as error:
                self.fail('route must replace global refusal: ' + str(error))
        with self.assertRaises((TypeError, ValueError)):
            git_plumbing.run_git('/fixture/git', self.project, 'version', config=('include.path=/bad',))

    @requirements('GL-STORE-9')
    def test_F3_every_packed_record_is_validated(self):
        (self.gitdir / 'refs/heads/main').unlink()
        good = self.oid + ' refs/heads/main\n'
        invalid = [good + self.oid + ' refs/heads/../bad\n',
                   '^' + self.oid + '\n' + good,
                   good + '^' + self.oid + '\n^' + self.oid + '\n',
                   good + '^bogus\n',
                   good + 'b' * 64 + ' refs/tags/mixed\n',
                   good + '^' + 'b' * 64 + '\n',
                   good + '# misplaced comment\n',
                   '# arbitrary comment\n' + good,
                   good + self.oid + ' refs/heads/.hidden\n',
                   good + self.oid + ' refs/heads/lock.lock\n',
                   good + self.oid + ' refs/heads/main\n']
        for contents in invalid:
            with self.subTest(contents=contents):
                (self.gitdir / 'packed-refs').write_text(contents)
                self.assertNotEqual(0, self.read('--short', 'HEAD').returncode, 'malformed packed refs accepted')
        for width in (40, 64):
            (self.gitdir / 'packed-refs').write_text('# pack-refs with: peeled fully-peeled sorted \n' +
                'a' * width + ' refs/heads/main\n' + 'b' * width + ' refs/tags/v1\n^' + 'c' * width + '\n')
            self.assertEqual(b'aaaaaaa\n', self.read('--short', 'HEAD').stdout)

    @requirements('GL-STORE-9')
    def test_R2b_Z5_route_argv_env_fixed(self):
        executable = git_plumbing.git_executable()
        captured = []
        def spawn(argv, **kw):
            captured.append((argv, kw))
            self.assertNotIn('-C', argv)
            self.assertFalse(any(arg.startswith(('--git-dir', '--work-tree')) for arg in argv))
            cwd = Path(kw['cwd']) if kw.get('cwd') else self.project
            self.assertNotEqual(self.project, cwd, 'route needs a private empty cwd')
            self.assertEqual([], list(cwd.iterdir()))
            self.assertEqual(0o700, cwd.stat().st_mode & 0o777)
            home = Path(kw['env']['HOME'])
            self.assertEqual([], list(home.iterdir()))
            hooks = next(x.split('=', 1)[1] for x in reversed(argv) if x.startswith('core.hooksPath='))
            self.assertEqual([], list(Path(hooks).iterdir()))
            self.assertEqual([executable, *git_plumbing.GIT_OPTIONS,
                              '-c', 'core.hooksPath=' + hooks, 'version'], argv)
            self.assertEqual({**git_plumbing.GIT_ENVIRONMENT, 'HOME': str(home),
                              'GIT_CEILING_DIRECTORIES': str(cwd.parent)}, kw['env'])
            for setting in ('core.attributesFile=/dev/null', 'submodule.recurse=false',
                            'diff.ignoreSubmodules=all', 'protocol.allow=never', 'core.ignorecase=false'):
                self.assertIn(setting, argv)
            return subprocess.CompletedProcess(argv, 0, b'git version fixture\n')
        with mock.patch.dict(os.environ, {'GIT_DIR': '/bad', 'GIT_EXEC_PATH': '/bad',
                'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'include.path', 'GIT_CONFIG_VALUE_0': '/bad'}), \
                mock.patch.object(git_plumbing.subprocess, 'run', side_effect=spawn):
            git_plumbing.run_git(executable, self.project, 'version')
        self.assertEqual(1, len(captured))
        for key in ('config', 'env'):
            with self.assertRaises((TypeError, ValueError)):
                git_plumbing.run_git(executable, self.project, 'version', **{key: ('include.path=/bad',)})
        alias = self.root / 'git-alias'
        alias.symlink_to(executable)
        with self.assertRaisesRegex(ValueError, 'pin'):
            git_plumbing.run_git(str(alias), self.project, 'version')
    @requirements('GL-STORE-9', 'GL-LAUNCH-2')
    def test_R2b_V1_exact_one_shot_permit(self):
        import threading
        from codex_agents import providers
        self.assertTrue(callable(getattr(child_launch, '_consume_git_permit', None)), 'exact permit missing')
        paths.sessions_root(self)
        executable = git_plumbing.git_executable()
        for active in (True, False):
            if active:
                child_launch.register_runner_session('permit', 'project')
            else:
                child_launch.end_runner_session('permit')
            def capture(argv, **kw):
                event = (argv[0], argv, kw['cwd'], kw['env'])
                with self.assertRaises(ValueError):
                    with child_launch._git_spawn_permit(argv, kw['env'], cwd=kw['cwd']):
                        pass
                altered = [('/bin/false', *event[1:]),
                           (argv[0], [*argv, '--evil'], *event[2:]),
                           (*event[:2], str(self.root), event[3]),
                           (*event[:3], {**event[3], 'GIT_DIR': '/bad'})]
                for changed in altered:
                    with self.subTest(active=active, changed=changed), self.assertRaises(providers.NativeLaunchRefused):
                        child_launch._native_spawn_guard('subprocess.Popen', changed)
                with mock.patch.object(child_launch.os, 'getpid', return_value=-1):
                    self.assertFalse(child_launch._consume_git_permit('subprocess.Popen', event))
                results = []
                thread = threading.Thread(target=lambda: results.append(
                    child_launch._consume_git_permit('subprocess.Popen', event)))
                thread.start()
                thread.join()
                self.assertEqual([False], results)
                self.assertTrue(child_launch._consume_git_permit('subprocess.Popen', event))
                self.assertFalse(child_launch._consume_git_permit('subprocess.Popen', event), 'permit replay')
                with self.assertRaises(providers.NativeLaunchRefused):
                    child_launch._native_spawn_guard('subprocess.Popen', event)
                return subprocess.CompletedProcess(argv, 0, b'git version fixture\n')
            with mock.patch.object(git_plumbing.subprocess, 'run', side_effect=capture):
                git_plumbing.run_git(executable, self.project, 'version')
            done = git_plumbing.run_git(executable, self.project, 'version')
            self.assertEqual(0, done.returncode)
            self.assertTrue(done.stdout.startswith(b'git version '))

    @requirements('GL-STORE-9')
    def test_F2_missing_reader_fails_closed_with_plain_reason(self):
        original = builtins.__import__
        def missing(name, *args, **kwargs):
            if name == 'runner_git':
                raise ModuleNotFoundError('missing reader')
            return original(name, *args, **kwargs)
        with mock.patch.object(builtins, '__import__', side_effect=missing):
            try:
                result = self.read('--short', 'HEAD')
            except ImportError as error:
                self.fail('reader import escaped: ' + str(error))
        self.assertNotEqual(0, result.returncode)
        self.assertEqual(b'git display unavailable', result.stderr)
