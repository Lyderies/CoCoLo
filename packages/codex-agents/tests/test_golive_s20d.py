"""S26 go-live U17d (GL-CON-3, S20 LOW-D, decisions 501/502): podman-added environment read-back, a bounded workspace
walk, and ordinary repositories mounted read-only without a host path the child can read.

Fake engines and synthetic folders only (tests.test_container_runtime's FakePodman): no container, image, socket or
host git is used. Repository layouts are written as plain files exactly as git 2.53 writes them (a linked worktree's
`.git` file and back-link hold absolute host paths), so the child's view can be rebuilt from the create arguments and
searched for the host path.
"""
import json
import os
from pathlib import Path
import tempfile
from unittest import mock

from tests.support import SHORT_TMP
from tests.test_container_runtime import FakePodman, RuntimeCase, option_values
from test_framework import requirements
from codex_agents import container_runtime as cr, login_store as ls

ENGINE_NAMES = ['container', 'HOSTNAME', 'HOME']


class EnginePodman(FakePodman):
    """podman as it really behaves: it adds `container=podman` and HOSTNAME (the container's own host name) to Env."""

    def __init__(self, host, added=None):
        super().__init__(host)
        self.added = added

    def inspect_json(self, container):
        info = super().inspect_json(container)
        info['Config']['Hostname'] = container.id[:12]
        added = (['container=podman', 'HOSTNAME=' + container.id[:12]] if self.added is None
                 else [entry.replace('{hostname}', container.id[:12]) for entry in self.added])
        info['Config']['Env'] = info['Config']['Env'] + added
        return info


def child_view(args):
    """Every regular file the child can read through the create arguments' binds, with the masks applied:
    {container path: bytes}."""
    mounts = []
    for value in option_values(args, '--volume'):
        source, target, mode = value.rsplit(':', 2)
        mounts.append((target, source, mode))
    for value in option_values(args, '--tmpfs'):
        mounts.append((value.split(':', 1)[0], None, 'tmpfs'))

    def owner(path):
        covering = [m for m in mounts if path == m[0] or path.startswith(m[0].rstrip('/') + '/')]
        return max(covering, key=lambda m: len(m[0])) if covering else None

    view = {}
    for target, source, _mode in mounts:
        if source is None or source == '/dev/null':
            continue
        if os.path.isfile(source):
            if owner(target)[0] == target:
                view[target] = Path(source).read_bytes()
            continue
        if not os.path.isdir(source):
            continue
        for folder, dirs, files in os.walk(source):
            for name in files + [name for name in dirs if os.path.islink(os.path.join(folder, name))]:
                host = os.path.join(folder, name)
                inside = target + '/' + os.path.relpath(host, source) if host != source else target
                if owner(inside)[0] == target:
                    view[inside] = os.fsencode(os.readlink(host)) if os.path.islink(host) else Path(host).read_bytes()
    return view


class Layouts:
    """Synthetic repository layouts under the test's workspace_base."""

    @staticmethod
    def write(path, text):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    @classmethod
    def git_dir(cls, folder):
        cls.write(folder / 'HEAD', 'ref: refs/heads/main\n')
        cls.write(folder / 'config', '[core]\n\trepositoryformatversion = 0\n\tbare = false\n')
        (folder / 'objects/pack').mkdir(parents=True)
        (folder / 'refs/heads').mkdir(parents=True)

    @classmethod
    def plain(cls, workspace):
        cls.git_dir(workspace / '.git')
        cls.write(workspace / 'README.md', 'hello\n')
        # S20 LOW-D: ordinary project files that S20 refused.
        cls.write(workspace / '.npmrc', 'registry=https://registry.npmjs.org/\n')
        cls.write(workspace / '.config/tool.toml', 'x = 1\n')
        cls.write(workspace / 'Library/Unity.asset', 'asset\n')
        cls.write(workspace / 'docs/ssh-setup.md', 'notes\n')

    @classmethod
    def main_with_other_worktrees(cls, workspace, root):
        cls.git_dir(workspace / '.git')
        cls.write(workspace / '.git/worktrees/other/gitdir', f'{root}/other/.git\n')
        cls.write(workspace / '.git/worktrees/other/commondir', '../..\n')

    @classmethod
    def submodules(cls, workspace, root):
        cls.git_dir(workspace / '.git')
        cls.write(workspace / '.gitmodules', '[submodule "lib"]\n\tpath = lib\n\turl = ../lib.git\n')
        cls.git_dir(workspace / '.git/modules/lib')
        cls.write(workspace / '.git/modules/lib/config', '[core]\n\tworktree = ../../../lib\n')
        cls.write(workspace / 'lib/.git', 'gitdir: ../.git/modules/lib\n')
        cls.write(workspace / 'lib/code.py', 'x = 1\n')
        # An old-style absolute submodule link: its host path must never reach the child.
        cls.git_dir(workspace / '.git/modules/old')
        cls.write(workspace / 'old/.git', f'gitdir: {workspace}/.git/modules/old\n')

    @classmethod
    def linked_worktree(cls, workspace, root, name='workspace'):
        main = Path(root) / 'main'
        cls.git_dir(main / '.git')
        cls.write(main / 'README.md', 'main\n')
        private = main / '.git/worktrees' / name
        cls.write(private / 'HEAD', 'ref: refs/heads/feat\n')
        cls.write(private / 'gitdir', f'{workspace}/.git\n')
        cls.write(private / 'commondir', '../..\n')
        cls.write(main / '.git/worktrees/other/gitdir', f'{root}/other/.git\n')
        cls.write(main / '.git/worktrees/other/commondir', '../..\n')
        cls.write(workspace / '.git', f'gitdir: {private}\n')
        cls.write(workspace / 'code.py', 'x = 1\n')
        return main, private


class EnvironmentReadBackTests(RuntimeCase):
    __why_not_scenario__ = 'Fake engine inspect rows; the real podman variables are a U19/U21 live probe.'

    def setUp(self):
        super().setUp()
        self.fake_recipe['engine_environment'] = list(ENGINE_NAMES)

    def engine(self, added=None):
        self.podman = EnginePodman(self.host, added)
        self.runtime = self.make_runtime()

    @requirements('GL-CON-3a')
    def test_podman_added_environment_is_read_back_and_refused(self):
        # The variables podman really adds pass only because the recipe lists them and their values are read back.
        self.engine()
        launched = self.launch()
        self.assertIsInstance(launched, cr.Launched, launched)
        refused = {
            'not allowlisted': ['container=podman', 'HOSTNAME={hostname}', 'LD_PRELOAD=/tmp/x.so'],
            'proxy injected': ['container=podman', 'HTTPS_PROXY=http://user:secret@10.0.0.1:80'],
            'wrong engine value': ['container=docker'],
            'hostname not read back': ['HOSTNAME=elsewhere'],
            'malformed hostname': ['HOSTNAME=bad host'],
            'home overrides the profile': ['container=podman', 'HOME=/'],
        }
        for case, added in refused.items():
            with self.subTest(case=case):
                self.engine(added)
                result = self.launch(self.spec(run_id='run:' + case.replace(' ', '-')))
                self.assert_refused(result, 'start_check_failed')
                self.assertIn('environment', result.message)
                self.assertNotIn('secret', result.message)
                self.assertNotIn('x.so', result.message)
                self.assertFalse(self.podman.containers, 'a refused container is removed')
                self.assertFalse([call for call in self.podman.commands('exec') if cr.GATE_FILE in call],
                                 'the start gate never opens')
        # Without the reviewed list the comparison stays exact: podman's own variables refuse.
        del self.fake_recipe['engine_environment']
        self.engine()
        self.assert_refused(self.launch(self.spec(run_id='run:strict')), 'start_check_failed')
        # The proxy (no passwd entry) shows HOME=/; the same rule reads it back.
        info = {'HostConfig': {'Init': True}, 'Config': {'Hostname': 'abc', 'Env': [
            'PATH=/usr/bin:/bin', 'container=podman', 'HOME=/', 'HOSTNAME=abc']}}
        self.fake_recipe['engine_environment'] = list(ENGINE_NAMES)
        self.assertEqual([], cr.effective_start_problems(info, {}))
        info['Config']['Env'][2] = 'HOME=/root'
        self.assertTrue(cr.effective_start_problems(info, {}))

    @requirements('GL-CON-3a')
    def test_engine_names_are_reviewed_in_the_recipe_and_unknown_names_refuse_before_create(self):
        bundled = json.loads(Path(cr.__file__).with_name('child-image-recipe.json').read_bytes())
        self.assertEqual(ENGINE_NAMES, bundled['engine_environment'])
        self.assertEqual('localhost/cocolo-child@sha256:f0d0305808ad453a79bd97714d6440f7c2fc5a3e0f85496160faa3900886073f', bundled['output_image'], 'the approved image (IMG-1)')
        for listed in (['container', 'PATH'], ['HTTPS_PROXY'], 'container', ['container', 'container'], [1]):
            with self.subTest(listed=listed):
                self.fake_recipe['engine_environment'] = listed
                self.assertEqual(['the reviewed image environment is invalid'],
                                 cr.reviewed_image_problems(self.fake_recipe['output_image']))
                self.assert_refused(self.launch(), 'invalid_spec')
                self.assertFalse(self.podman.commands('create'))


class TraversalBoundTests(RuntimeCase):
    __why_not_scenario__ = 'Synthetic folders with small injected bounds; the walk reads only names.'

    def limits(self, **changes):
        values = dict(depth=3, entries=40, name_bytes=10_000)
        values.update(changes)
        return mock.patch.object(ls, 'WALK_LIMITS', ls.WalkLimits(**values))

    def assert_plain(self, launch, needle):
        before = len(self.podman.commands('create'))
        result = launch()
        self.assert_refused(result, 'invalid_spec')
        self.assertIn(needle, result.message)
        self.assertNotIn(self.root, result.message)
        self.assertEqual(before, len(self.podman.commands('create')), 'nothing is created past the bound')

    @requirements('GL-CON-3b')
    def test_workspace_traversal_bound_refuses_plainly(self):
        workspace = Path(self.workspace)
        (workspace / 'a/b/c').mkdir(parents=True)
        with self.limits():
            self.assertIsInstance(self.launch(), cr.Launched)
            (workspace / 'a/b/c/d').mkdir()
            self.assert_plain(lambda: self.launch(self.spec(run_id='run:deep')), 'deeper than 3 folders')
        (workspace / 'a/b/c/d').rmdir()
        for index in range(37):  # a, b, c and 37 files: exactly 40 entries
            (workspace / f'f{index:02d}').write_text('')
        with self.limits():
            self.assertIsInstance(self.launch(self.spec(run_id='run:forty')), cr.Launched)
            (workspace / 'one-more').write_text('')
            self.assert_plain(lambda: self.launch(self.spec(run_id='run:many')), 'more than 40 entries')
        with self.limits(entries=1000, name_bytes=100):  # a, b, c, f00..f36 and one-more: 122 bytes of names
            self.assert_plain(lambda: self.launch(self.spec(run_id='run:bytes')), 'more than 100 bytes of names')
        with self.assertRaises(ls.WorkspaceRefused):
            with self.limits(entries=10):
                ls.safe_workspace(workspace, Path(self.root) / 'owner', workspace_base=Path(self.root),
                                  state_root=Path(self.root) / 'state')

    @requirements('GL-CON-3b')
    def test_the_walk_stops_at_the_bound_without_listing_the_rest(self):
        big = Path(self.workspace) / 'big'
        big.mkdir()
        for index in range(2000):
            (big / f'n{index:04d}').write_text('')
        listed = []
        real = os.scandir

        class Counting:
            def __init__(self, path):
                self.inner = real(path)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.inner.close()

            def __iter__(self):
                for entry in self.inner:
                    listed.append(entry.name)
                    yield entry

            def close(self):
                self.inner.close()

        with self.limits(depth=8, entries=50), mock.patch.object(ls.os, 'scandir', Counting):
            with self.assertRaises(ls.WorkspaceRefused):
                ls.safe_workspace(Path(self.workspace), Path(self.root) / 'owner', workspace_base=Path(self.root),
                                  state_root=Path(self.root) / 'state')
        self.assertLessEqual(len(listed), 51)

    @requirements('GL-CON-3b')
    def test_one_budget_covers_the_workspace_and_its_outside_git_folders(self):
        workspace = Path(self.workspace)
        Layouts.linked_worktree(workspace, self.root)
        for index in range(30):
            (Path(self.root) / 'main/.git/objects' / f'o{index:02d}').write_text('')
        with self.limits(depth=8, entries=40):
            self.assert_plain(lambda: self.launch(), 'more than 40 entries')
        with self.limits(depth=8, entries=400):
            self.assertIsInstance(self.launch(self.spec(run_id='run:fits')), cr.Launched)


class OrdinaryRepositoryTests(RuntimeCase):
    __why_not_scenario__ = 'Repository layouts written as plain files; the child view is rebuilt from create arguments.'

    def setUp(self):
        super().setUp()
        self.owner = Path(self.root) / 'owner'
        self.owner.mkdir()

    def launched_args(self, run_id):
        result = self.launch(self.spec(run_id=run_id))
        self.assertIsInstance(result, cr.Launched, result)
        return list(self.podman.commands('create')[-1])

    def assert_no_host_path(self, args):
        env = option_values(args, '--env')
        self.assertFalse([value for value in env if self.root in value], 'host path in the environment')
        command = args[args.index(self.spec().image):]
        self.assertFalse([part for part in command if self.root in part], 'host path in the command')
        self.assertFalse([part for part in option_values(args, '--entrypoint') if self.root in part])
        leaks = sorted(path for path, raw in child_view(args).items() if self.root.encode() in raw)
        self.assertEqual([], leaks, 'files the child can read hold a host path')

    def assert_read_only(self, args):
        for value in option_values(args, '--volume'):
            self.assertTrue(value.endswith(':ro'), value)
        for value in option_values(args, '--tmpfs'):
            target = value.split(':', 1)[0]
            if target not in ('/tmp', cr.CONTAINER_HOME):
                self.assertIn('ro', value.split(':', 1)[1].split(','), value)

    @requirements('GL-CON-3c')
    def test_ordinary_repository_layouts_mount_read_only(self):
        workspace = Path(self.workspace)
        Layouts.plain(workspace)
        args = self.launched_args('run:plain')
        self.assertEqual([f'{workspace}:{cr.WORKSPACE_TARGET}:ro', '/dev/null:/.cocolo-contained:ro',
                          f'{workspace}/.git:{cr.WORKSPACE_TARGET}/.git:ro'], option_values(args, '--volume'))
        self.assert_read_only(args)
        self.assert_no_host_path(args)
        self.assertIn(cr.WORKSPACE_TARGET + '/.npmrc', child_view(args))
        self.assertIn(cr.WORKSPACE_TARGET + '/Library/Unity.asset', child_view(args))

    @requirements('GL-CON-3c')
    def test_other_worktrees_of_a_main_repository_are_hidden(self):
        Layouts.main_with_other_worktrees(Path(self.workspace), self.root)
        args = self.launched_args('run:main')
        self.assertIn(cr.WORKSPACE_TARGET + '/.git/worktrees', [v.split(':', 1)[0] for v in option_values(args, '--tmpfs')])
        self.assert_read_only(args)
        self.assert_no_host_path(args)
        self.assertIn(cr.WORKSPACE_TARGET + '/.git/HEAD', child_view(args))

    @requirements('GL-CON-3c')
    def test_submodules_mount_read_only_and_absolute_links_are_masked(self):
        workspace = Path(self.workspace)
        Layouts.submodules(workspace, self.root)
        args = self.launched_args('run:submodules')
        view = child_view(args)
        self.assertEqual(b'gitdir: ../.git/modules/lib\n', view[cr.WORKSPACE_TARGET + '/lib/.git'])
        self.assertIn(cr.WORKSPACE_TARGET + '/.git/modules/lib/HEAD', view)
        self.assertNotIn(cr.WORKSPACE_TARGET + '/old/.git', view)
        self.assertIn(f'/dev/null:{cr.WORKSPACE_TARGET}/old/.git:ro', option_values(args, '--volume'))
        self.assert_read_only(args)
        self.assert_no_host_path(args)

    @requirements('GL-CON-3c')
    def test_linked_worktree_mounts_its_git_folders_read_only_without_host_paths(self):
        workspace = Path(self.workspace)
        main, private = Layouts.linked_worktree(workspace, self.root)
        args = self.launched_args('run:linked')
        volumes = option_values(args, '--volume')
        self.assertIn(f'{main / ".git"}:{cr.GIT_COMMON_TARGET}:ro', volumes)
        self.assertIn(f'{private}:{cr.GIT_DIR_TARGET}:ro', volumes)
        for masked in (cr.WORKSPACE_TARGET + '/.git', cr.GIT_DIR_TARGET + '/gitdir'):
            self.assertIn(f'/dev/null:{masked}:ro', volumes)
        self.assertIn(cr.GIT_COMMON_TARGET + '/worktrees', [v.split(':', 1)[0] for v in option_values(args, '--tmpfs')])
        env = dict(value.split('=', 1) for value in option_values(args, '--env'))
        self.assertEqual({'GIT_DIR': cr.GIT_DIR_TARGET, 'GIT_COMMON_DIR': cr.GIT_COMMON_TARGET,
                          'GIT_WORK_TREE': cr.WORKSPACE_TARGET},
                         {key: env.get(key) for key in ('GIT_DIR', 'GIT_COMMON_DIR', 'GIT_WORK_TREE')})
        view = child_view(args)
        self.assertEqual(b'ref: refs/heads/feat\n', view[cr.GIT_DIR_TARGET + '/HEAD'])
        self.assertIn(cr.GIT_COMMON_TARGET + '/HEAD', view)
        self.assertNotIn(cr.GIT_COMMON_TARGET + '/worktrees/other/gitdir', view)
        self.assert_read_only(args)
        self.assert_no_host_path(args)
        # The writable profile still gets read-only git folders.
        writable = self.launch(self.spec(run_id='run:linked-rw', workspace_writable=True))
        self.assertIsInstance(writable, cr.Launched, writable)
        volumes = option_values(list(self.podman.commands('create')[-1]), '--volume')
        self.assertIn(f'{workspace}:{cr.WORKSPACE_TARGET}:rw', volumes)
        self.assertEqual([], [v for v in volumes if not v.startswith(str(workspace) + ':') and not v.endswith(':ro')])

    @requirements('GL-CON-3c')
    def test_a_missing_git_mount_or_mask_is_refused_by_the_start_check(self):
        Layouts.linked_worktree(Path(self.workspace), self.root)

        class DropsMask(cr.ContainerRuntime):
            def create_arguments(self, spec, identity):
                return [a for a in super().create_arguments(spec, identity) if not a.startswith('--volume=/dev/null:')]

        class DropsTmpfs(cr.ContainerRuntime):
            def create_arguments(self, spec, identity):
                return [a for a in super().create_arguments(spec, identity)
                        if not a.startswith('--tmpfs=' + cr.GIT_COMMON_TARGET)]

        for runtime_class, needle in ((DropsMask, 'mounts'), (DropsTmpfs, 'tmpfs')):
            with self.subTest(runtime=runtime_class.__name__):
                result = self.launch(runtime=self.make_runtime(runtime_class))
                self.assert_refused(result, 'start_check_failed')
                self.assertIn(needle, result.message)
                self.assertFalse(self.podman.containers)

    @requirements('GL-CON-3c')
    def test_a_layout_changed_after_create_fails_the_start_check(self):
        workspace = Path(self.workspace)
        Layouts.plain(workspace)

        def relink(args):  # after the arguments were built: the workspace becomes a linked worktree
            for path in sorted((workspace / '.git').rglob('*'), reverse=True):
                path.rmdir() if path.is_dir() else path.unlink()
            (workspace / '.git').rmdir()
            Layouts.linked_worktree(workspace, self.root)

        self.podman.on_create = relink
        result = self.launch()
        self.assert_refused(result, 'start_check_failed')
        self.assertNotIn(self.root, result.message)
        self.assertFalse(self.podman.containers)
        self.assertFalse([call for call in self.podman.commands('exec') if cr.GATE_FILE in call])

    @requirements('GL-CON-3c')
    def test_unsafe_repository_links_refuse_plainly(self):
        workspace = Path(self.workspace)
        outside = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(outside.cleanup)
        elsewhere = Path(os.path.realpath(outside.name))
        Layouts.git_dir(elsewhere / 'repo.git')
        state = Path(self.root) / 'state'
        state.mkdir(mode=0o700, exist_ok=True)
        Layouts.git_dir(state / 'stolen.git')
        (workspace / 'real.git').mkdir()
        cases = {
            'symlink': lambda: (workspace / '.git').symlink_to(workspace / 'real.git'),
            'malformed': lambda: Layouts.write(workspace / '.git', 'not a link\n'),
            'oversized': lambda: Layouts.write(workspace / '.git', 'gitdir: ' + 'x' * 5000 + '\n'),
            'outside the allow root': lambda: Layouts.write(workspace / '.git', f'gitdir: {elsewhere}/repo.git\n'),
            'state root': lambda: Layouts.write(workspace / '.git', f'gitdir: {state}/stolen.git\n'),
            'not a folder': lambda: Layouts.write(workspace / '.git', f'gitdir: {workspace}/README\n'),
        }
        Layouts.write(workspace / 'README', 'x\n')
        for case, make in cases.items():
            with self.subTest(case=case):
                make()
                try:
                    result = self.launch(self.spec(run_id='run:' + case.replace(' ', '-')))
                    self.assert_refused(result, 'invalid_spec')
                    self.assertIn('repository', result.message)
                    self.assertNotIn(self.root, result.message)
                    self.assertFalse(self.podman.commands('create'))
                finally:
                    (workspace / '.git').unlink()

    @requirements('GL-CON-3c')
    def test_credential_and_socket_folders_inside_a_repository_still_refuse(self):
        workspace = Path(self.workspace)
        Layouts.plain(workspace)
        for name in ('.ssh', '.gnupg', '.codex', '.aws', 'ssh-AbC123', 'com.apple.launchd.x', '.local/share'):
            with self.subTest(name=name):
                folder = workspace / 'sub' / name
                folder.mkdir(parents=True)
                with self.assertRaises(ValueError):
                    ls.safe_workspace(workspace, self.owner, workspace_base=Path(self.root),
                                      state_root=Path(self.root) / 'state')
                folder.rmdir()
        self.assertEqual(workspace, ls.safe_workspace(workspace, self.owner, workspace_base=Path(self.root),
                                                      state_root=Path(self.root) / 'state'))
