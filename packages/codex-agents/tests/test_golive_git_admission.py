"""GL-STORE-9: first writable admission, using private state and fake engines only."""
import importlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import golive_native_paths as paths
from tests.test_golive_profiles import LauncherFixture, BRIDGE, SESSION, in_image
from codex_agents import child_launch, container_launch, login_store


@requirements('GL-STORE-9', why_not_scenario='Real private files and workspace plans; no provider, container or socket is started.')
class AdmissionTests(unittest.TestCase):
    __why_not_scenario__ = 'Real private files and workspace plans; no provider, container or socket is started.'

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state = self.root / 'state'
        self.state.mkdir(mode=0o700)
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()
        paths.sessions_root(self)

    def api(self):
        name = 'codex_agents.git_admission'
        self.assertIsNotNone(importlib.util.find_spec(name), 'first-start admission implementation is missing')
        return importlib.import_module(name)

    def plan(self):
        return login_store.workspace_plan(self.workspace, workspace_base=self.root, state_root=self.state)

    def test_A2_recovery_preserves_union_and_only_shrinks_shared_permissions(self):
        api = self.api()
        (self.workspace / '.git').mkdir()
        api.record_workspace(self.state, self.plan())
        witness_file = api._anchor_path(self.state) / api.ADMISSION_FILE
        stale = witness_file.read_bytes()
        later = self.root / 'later'
        later.mkdir()
        api.record_workspace(self.state, login_store.workspace_plan(
            later, workspace_base=self.root, state_root=self.state))
        (self.workspace / '.git').rename(self.workspace / 'old-git')
        api.record_workspace(self.state, self.plan())
        witness_file.write_bytes(stale)
        target = self.root / 'retrust-target'
        target.mkdir()
        api.retrust_workspace(self.state, target, workspace_base=self.root)
        data = json.loads((self.state / api.ADMISSION_FILE).read_text())
        self.assertEqual({str(later), str(self.workspace), str(target)}, set(data['workspaces']))
        self.assertEqual([], data['workspaces'][str(self.workspace)]['folders'])
        self.assertEqual(data, json.loads(witness_file.read_text()))

    def test_A2_lost_and_current_witness_recover_from_valid_primary(self):
        api = self.api()
        api.record_workspace(self.state, self.plan())
        witness = api._anchor_path(self.state) / api.ADMISSION_FILE
        for lost in (True, False):
            with self.subTest(lost=lost):
                if lost:
                    witness.unlink()
                try:
                    api.retrust_workspace(self.state, self.workspace, workspace_base=self.root)
                except ValueError as error:
                    self.fail(f'valid primary recovery must succeed: {error}')
                self.assertEqual((self.state / api.ADMISSION_FILE).read_bytes(), witness.read_bytes())

    def test_Y3_Z9_first_record_only_shrinks_and_bounds_refuse_without_eviction(self):
        api = self.api()
        git = self.workspace / '.git'
        git.mkdir()
        first = api.record_workspace(self.state, self.plan())
        self.assertEqual(first['root'], [str(self.workspace), self.workspace.stat().st_dev, self.workspace.stat().st_ino])
        self.assertEqual(first['folders'], [[str(git), git.stat().st_dev, git.stat().st_ino]])
        nested = self.workspace / 'sub' / '.git'
        nested.mkdir(parents=True)
        self.assertEqual(first, api.record_workspace(self.state, self.plan()))
        git.rename(self.workspace / 'old-git')
        git.mkdir()
        self.assertEqual([], api.record_workspace(self.state, self.plan())['folders'])
        self.assertEqual([], api.record_workspace(self.state, self.plan())['folders'])
        with mock.patch.object(api, 'MAX_ADMISSION_FOLDERS', 1):
            with self.assertRaisesRegex(ValueError, 'bound'):
                api.retrust_workspace(self.state, self.workspace, workspace_base=self.root)
        with mock.patch.object(api, 'MAX_ADMISSION_WORKSPACES', 1):
            second = self.root / 'second'
            second.mkdir()
            with self.assertRaisesRegex(ValueError, 'bound'):
                api.record_workspace(self.state, login_store.workspace_plan(
                    second, workspace_base=self.root, state_root=self.state))
            self.assertEqual([], api.record_workspace(self.state, self.plan())['folders'])
        with mock.patch.object(api, 'MAX_ADMISSION_BYTES', 8):
            with self.assertRaisesRegex(ValueError, 'bound'):
                api.record_workspace(self.state, self.plan())
        self.assertEqual([], api.record_workspace(self.state, self.plan())['folders'])
        fresh = self.root / 'fresh-state'
        fresh.mkdir(mode=0o700)
        with mock.patch.object(api, 'MAX_ADMISSION_BYTES', 8):
            with self.assertRaisesRegex(ValueError, 'bound'):
                api.record_workspace(fresh, self.plan())
        self.assertFalse((fresh / api.ADMISSION_FILE).exists())
        self.assertEqual(2, len(api.record_workspace(fresh, self.plan())['folders']))

    def test_Y3_owner_retrust_is_explicit_and_refuses_children_and_active_sessions(self):
        api = self.api()
        api.record_workspace(self.state, self.plan())
        (self.workspace / '.git').mkdir()
        self.assertEqual([], api.record_workspace(self.state, self.plan())['folders'])
        with mock.patch.dict(os.environ, {child_launch.CHILD_SESSION_MARKER: '1'}):
            with self.assertRaisesRegex(ValueError, 'owner'):
                api.retrust_workspace(self.state, self.workspace, workspace_base=self.root)
        child_launch.register_runner_session('admission-test', 'project')
        with self.assertRaisesRegex(ValueError, 'session'):
            api.retrust_workspace(self.state, self.workspace, workspace_base=self.root)
        child_launch.end_runner_session('admission-test')
        result = api.retrust_workspace(self.state, self.workspace, workspace_base=self.root)
        self.assertEqual([str(self.workspace / '.git')], [row[0] for row in result['folders']])
        cli = importlib.import_module('cli')
        args = cli.build_parser().parse_args(['git-retrust', '--workspace', str(self.workspace),
            '--workspace-base', str(self.root), '--state-root', str(self.state)])
        self.assertEqual('git-retrust', args.command)
        (self.workspace / 'sub' / '.git').mkdir(parents=True)
        with mock.patch('sys.argv', ['cli.py', 'git-retrust', '--workspace', str(self.workspace),
                '--workspace-base', str(self.root), '--state-root', str(self.state)]), \
                mock.patch.object(cli, '_print') as output:
            self.assertEqual(0, cli.main())
        self.assertTrue(output.call_args.args[0]['ready'])
        self.assertEqual(2, len(output.call_args.args[0]['admission']['folders']))
        self.assertEqual(2, len(api.record_workspace(self.state, self.plan())['folders']))


@requirements('GL-STORE-9', 'GL-SCOPE-1', 'GL-LAUNCH-2',
              why_not_scenario='Real read-only admission and runner checks in isolated private homes; no process starts.')
class OwnerStateRefusalTests(unittest.TestCase):
    """Fresh-install compatibility must preserve unsafe-state refusals."""

    def setUp(self):
        from codex_agents import git_admission, host_paths
        self.api = git_admission
        self.root = paths.private_folder(self)
        self.home = self.root / 'home'
        self.home.mkdir(mode=0o700)
        self.local_folder = self.home / '.local'
        self.parent = self.local_folder / 'state'
        self.state = self.parent / host_paths.STATE_FOLDER
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir(mode=0o700)
        metadata = self.scratch / '.git'
        (metadata / 'objects' / 'info').mkdir(parents=True)
        (metadata / 'refs').mkdir()
        (metadata / 'HEAD').write_text('ref: refs/heads/main\n')
        (metadata / 'config').write_text('[core]\nrepositoryformatversion = 0\nbare = false\n')
        # Match the account-home fixture convention as well as HOME: default
        # discovery uses the account database when XDG_STATE_HOME is absent.
        self.enterContext(mock.patch.object(host_paths, 'account_home', return_value=self.home))
        self.enterContext(mock.patch.dict(os.environ, {'HOME': str(self.home)}))
        os.environ.pop('XDG_STATE_HOME', None)

    def prepare_state(self):
        for folder in (self.local_folder, self.parent, self.state):
            folder.mkdir(mode=0o700)

    def snapshot(self):
        """Observe names, identities, permissions and bytes without following links.

        Access times are excluded because reads can update them. Unreadable
        nodes retain their lstat identity and the permission-error observation.
        """
        import stat
        result = {}

        def visit(path):
            info = path.lstat()
            identity = (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
                        info.st_gid, info.st_nlink, info.st_size,
                        info.st_mtime_ns, info.st_ctime_ns)
            payload = None
            children = ()
            try:
                if stat.S_ISLNK(info.st_mode):
                    payload = os.readlink(path)
                elif stat.S_ISDIR(info.st_mode):
                    children = tuple(sorted(path.iterdir()))
                    payload = tuple(child.name for child in children)
                elif stat.S_ISREG(info.st_mode):
                    payload = path.read_bytes()
            except PermissionError:
                payload = 'permission denied'
            result[str(path.relative_to(self.root))] = (identity, payload)
            for child in children:
                visit(child)

        visit(self.root)
        return result

    def assert_admission_refuses_without_writes(self):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'git admission'):
            self.api.check_private_cwd(self.scratch)
        self.assertEqual(before, self.snapshot())
        with self.assertRaisesRegex(ValueError, 'git admission'):
            with self.api.checked_repository(self.scratch):
                self.fail('unsafe owner state admitted a repository')
        self.assertEqual(before, self.snapshot())

    def assert_runner_blocks_without_writes(self):
        from codex_agents.providers import NativeLaunchRefused
        before = self.snapshot()
        self.assertIsNotNone(child_launch.runner_session_active())
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                with self.assertRaises(NativeLaunchRefused) as refused:
                    child_launch.refuse_native(provider, 'runner')
                self.assertEqual(provider, refused.exception.provider)
                self.assertEqual('runner', refused.exception.path)
                self.assertEqual(child_launch.NATIVE_REFUSAL_REASON, refused.exception.refusal)
                self.assertFalse(refused.exception.counts_as_failed_start)
                self.assertIn('was not started on this computer', str(refused.exception))
        self.assertEqual(before, self.snapshot())

    def test_existing_private_state_read_only_control(self):
        self.prepare_state()
        before = self.snapshot()
        self.api.check_private_cwd(self.scratch)
        with self.api.checked_repository(self.scratch):
            pass
        self.assertIsNone(child_launch.runner_session_active())
        self.assertIsNone(child_launch.native_refusal('codex', 'runner'))
        self.assertEqual(before, self.snapshot())

    def test_unsafe_owner_paths_refuse_admission_and_runner_checks_read_only(self):
        # A new home per case prevents history, environment or a previous
        # damaged path from supplying the reason for the next refusal.
        for damage in ('group-writable-local', 'world-writable-parent',
                       'file-ancestor', 'symlink-ancestor', 'file-root',
                       'symlink-root', 'public-root'):
            with self.subTest(damage=damage):
                fixture = OwnerStateRefusalTests()
                fixture.setUp()
                try:
                    fixture.prepare_state()
                    if damage == 'group-writable-local':
                        fixture.local_folder.chmod(0o720)
                    elif damage == 'world-writable-parent':
                        fixture.parent.chmod(0o702)
                    elif damage in ('file-ancestor', 'symlink-ancestor',
                                    'file-root', 'symlink-root'):
                        selected = fixture.parent if damage.endswith('ancestor') else fixture.state
                        saved = selected.with_name(selected.name + '-saved')
                        selected.rename(saved)
                        if damage.startswith('file'):
                            selected.write_bytes(b'not a directory\n')
                        else:
                            selected.symlink_to(saved, target_is_directory=True)
                    else:
                        fixture.state.chmod(0o755)
                    fixture.assert_admission_refuses_without_writes()
                    fixture.assert_runner_blocks_without_writes()
                finally:
                    fixture.doCleanups()

    @unittest.skipIf(os.geteuid() == 0, 'root can read mode-000 owner state')
    def test_unreadable_owner_state_refuses_admission_and_runner_checks_read_only(self):
        self.prepare_state()
        self.state.chmod(0o000)
        self.addCleanup(self.state.chmod, 0o700)
        # Establish a real permission failure; do not inject an I/O exception.
        with self.assertRaises(PermissionError):
            list(self.state.iterdir())
        self.assert_admission_refuses_without_writes()
        # Parent metadata alone cannot prove the session folder is absent.
        self.assert_runner_blocks_without_writes()

    @unittest.skipIf(os.geteuid() == 0, 'root can read mode-000 runner records')
    def test_unreadable_runner_records_still_block_without_writes(self):
        self.prepare_state()
        sessions = self.state / child_launch.RUNNER_SESSIONS_FOLDER
        sessions.mkdir(mode=0o700)
        (sessions / 'preserved.json').write_bytes(b'preserve unreadable custody\n')
        sessions.chmod(0o000)
        self.addCleanup(sessions.chmod, 0o700)
        with self.assertRaises(PermissionError):
            list(sessions.iterdir())
        self.assert_runner_blocks_without_writes()

    def test_active_runner_record_remains_blocking_without_writes(self):
        self.prepare_state()
        receipt = child_launch.register_runner_session('state-regression', 'fixture-project')
        self.assertIsInstance(receipt, tuple)
        record = self.state / child_launch.RUNNER_SESSIONS_FOLDER / 'state-regression.json'
        self.assertEqual('state-regression', json.loads(record.read_bytes())['session'])
        self.assert_runner_blocks_without_writes()
        self.assertIn('state-regression', child_launch.runner_session_active())

    def test_missing_primary_with_existing_witness_refuses_without_writes(self):
        self.prepare_state()
        workspace = self.root / 'workspace'
        workspace.mkdir(mode=0o700)
        self.api.record_workspace(self.state, login_store.workspace_plan(
            workspace, workspace_base=self.root, state_root=self.state))
        witness = self.api._anchor_path(self.state) / self.api.ADMISSION_FILE
        self.assertTrue(witness.is_file())
        (self.state / self.api.ADMISSION_FILE).unlink()
        # Even the preview missing-state policy cannot discard surviving history.
        for allow_missing in (False, True):
            with self.subTest(allow_missing=allow_missing):
                with self.api.admission_authority(self.state, allow_missing=allow_missing):
                    self.assert_admission_refuses_without_writes()
        self.assertFalse((self.state / self.api.ADMISSION_FILE).exists())

    def test_missing_state_directory_with_existing_witness_refuses_without_writes(self):
        self.prepare_state()
        workspace = self.root / 'workspace'
        workspace.mkdir(mode=0o700)
        self.api.record_workspace(self.state, login_store.workspace_plan(
            workspace, workspace_base=self.root, state_root=self.state))
        witness = self.api._anchor_path(self.state) / self.api.ADMISSION_FILE
        self.assertTrue(witness.is_file())
        self.state.rename(self.state.with_name('saved-state'))
        for allow_missing in (False, True):
            with self.subTest(allow_missing=allow_missing):
                with self.api.admission_authority(self.state, allow_missing=allow_missing):
                    self.assert_admission_refuses_without_writes()
        self.assertFalse(self.state.exists())

    def test_missing_explicit_authority_still_refuses_without_writes(self):
        self.local_folder.mkdir(mode=0o700)
        self.parent.mkdir(mode=0o700)
        self.assertFalse(self.state.exists())
        # Explicit authority keeps its default fail-closed missing-state policy.
        # This makes no positive claim about an unbound fresh-install preview.
        with self.api.admission_authority(self.state):
            self.assert_admission_refuses_without_writes()
        self.assertFalse(self.state.exists())


@requirements('GL-STORE-9', 'GL-LAUNCH-1', why_not_scenario='Real start_runner and workspace walk over fake podman, with private owner state.')
class AdmissionLaunchTests(LauncherFixture, unittest.TestCase):
    __why_not_scenario__ = 'Real start_runner and workspace walk over fake podman, with private owner state.'

    def setUp(self):
        paths.sessions_root(self)

    def test_A1_nondefault_authority_launch_route_teardown_and_retrust(self):
        from codex_agents import git_admission as api, git_plumbing as git
        self.assertTrue(hasattr(api, 'admission_authority'), 'trusted admission authority is missing')
        launcher = self.launcher()
        root = Path(self.workspace)
        metadata = root / '.git'
        (metadata / 'objects').mkdir(parents=True)
        (metadata / 'refs').mkdir()
        (metadata / 'HEAD').write_text('ref: refs/heads/main\n')
        with api.admission_authority(launcher.runtime.state_root):
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(), networked=False)
            for active in (True, False):
                if not active:
                    child_launch.end_runner_session(SESSION)
                result = git.run_git(git.git_executable(), root, 'rev-parse', '--show-toplevel', text=True)
                self.assertEqual(str(root), result.stdout.strip())
                with self.assertRaisesRegex(ValueError, 'recorded workspace'):
                    root.chmod(0o700)
                    api.check_private_cwd(root)
                (metadata / 'config').write_text('[include]\npath = child-config\n')
                with self.assertRaisesRegex(ValueError, 'git admission'):
                    git.run_git(git.git_executable(), root, 'rev-parse', '--show-toplevel')
                (metadata / 'config').unlink()
            api.retrust_workspace(launcher.runtime.state_root, root, workspace_base=root.parent)
            self.assertEqual(str(root), git.run_git(git.git_executable(), root,
                'rev-parse', '--show-toplevel', text=True).stdout.strip())
        # Real entry bindings: the CLI's selected state and the host's worker
        # thread must see the same authority, without patching default_state_root.
        import cli
        from codex_agents import project_service
        from concurrent.futures import ThreadPoolExecutor
        def route_in_worker(*args, **kwargs):
            with ThreadPoolExecutor(max_workers=1) as workers:
                return workers.submit(lambda: git.run_git(git.git_executable(), root,
                    'rev-parse', '--show-toplevel', text=True).stdout.strip()).result()
        with mock.patch.object(project_service, '_serve_project', side_effect=route_in_worker):
            self.assertEqual(str(root), project_service.serve_project(launcher.runtime.state_root, root))
        def cli_output(report):
            self.assertTrue(report['ready'])
            self.assertEqual(str(root), route_in_worker())
        with mock.patch('sys.argv', ['cli.py', 'git-retrust', '--workspace', str(root),
                '--workspace-base', str(root.parent), '--state-root', str(launcher.runtime.state_root)]), \
                mock.patch.object(cli, '_print', side_effect=cli_output) as output:
            self.assertEqual(0, cli.main())
            output.assert_called_once()

    def test_D1_state_root_mismatch_refuses_before_admission_or_create(self):
        from types import SimpleNamespace
        from codex_agents import git_admission as api
        launcher = self.launcher()
        other = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        other.chmod(0o700)
        spec = SimpleNamespace(workspace=self.workspace, workspace_writable=True)
        with api.admission_authority(other), mock.patch.object(api, 'record_workspace') as record:
            with self.assertRaisesRegex(ValueError, 'differs from runtime state root'):
                launcher.runtime._workspace_plan(spec)
            record.assert_not_called()
        self.assertEqual([], self.podman.commands('create'))

    def test_A1_missing_or_unresolved_authority_refuses_before_spawn(self):
        from codex_agents import git_admission as api, git_plumbing as git
        self.assertTrue(hasattr(api, 'admission_authority'), 'trusted admission authority is missing')
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        root.chmod(0o700)
        for state in (root / 'missing', Path('relative-state')):
            with self.subTest(state=state), mock.patch.object(git.subprocess, 'run') as spawn:
                with self.assertRaisesRegex(ValueError, 'git admission'):
                    with api.admission_authority(state):
                        git.run_git(git.git_executable(), root, 'rev-parse', '--show-toplevel')
                spawn.assert_not_called()
                with self.assertRaisesRegex(ValueError, 'git admission'):
                    with api.admission_authority(state):
                        api.check_private_cwd(root)

    def test_V3_Z6_linked_plan_records_all_metadata_before_fake_create(self):
        from codex_agents import git_admission, git_plumbing, host_paths
        from tests.test_golive_s20d import Layouts
        launcher = self.launcher()
        main, private = Layouts.linked_worktree(Path(self.workspace), Path(self.workspace).parent)
        common = main / '.git'
        original = self.podman.__class__.__call__
        observed = []
        def engine(engine_self, args, timeout):
            if 'create' in args:
                record = json.loads((Path(launcher.runtime.state_root) / git_admission.ADMISSION_FILE).read_text())
                rows = record['workspaces'][str(self.workspace)]['folders']
                self.assertTrue({str(common), str(private), str(Path(self.workspace) / '.git')} <=
                                {row[0] for row in rows})
                with mock.patch.object(host_paths, 'default_state_root', return_value=Path(launcher.runtime.state_root)):
                    result = git_plumbing.run_git(git_plumbing.git_executable(), Path(self.workspace),
                                                  'rev-parse', '--show-toplevel', text=True)
                self.assertEqual(0, result.returncode)
                self.assertEqual(str(self.workspace), result.stdout.strip())
                observed.append(True)
            return original(engine_self, args, timeout)
        with mock.patch.object(self.podman.__class__, '__call__', engine):
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(), networked=False)
        self.assertEqual([True], observed)
        child_launch.end_runner_session(SESSION)

    def test_Y3_Z6_start_runner_records_before_create_and_retires_on_record_failure(self):
        self.assertIsNotNone(importlib.util.find_spec('codex_agents.git_admission'), 'admission boundary is missing')
        api = importlib.import_module('codex_agents.git_admission')
        launcher = self.launcher()
        (Path(self.workspace) / '.git').mkdir()
        original = self.podman.__class__.__call__
        observed = []

        def engine(engine_self, args, timeout):
            if 'create' in args:
                record = json.loads((Path(launcher.runtime.state_root) / api.ADMISSION_FILE).read_text())
                observed.append(record['workspaces'][str(self.workspace)]['folders'])
            return original(engine_self, args, timeout)

        with mock.patch.object(self.podman.__class__, '__call__', engine):
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(), networked=False)
        self.assertEqual(1, len(observed))
        self.assertEqual(str(Path(self.workspace) / '.git'), observed[0][0][0])
        child_launch.end_runner_session(SESSION)
        # A new launcher provides a fresh admitted intent; an I/O refusal must never create.
        launcher = self.launcher()
        with mock.patch.object(api, 'record_workspace', side_effect=OSError('injected admission failure')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                    workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(), networked=False)
        self.assertEqual([], self.podman.commands('create'))
        self.assertIsNone(child_launch.runner_session_active())


@requirements('GL-STORE-9', why_not_scenario='Real recorded metadata and route calls; hostile paths are stopped before a fake process sentinel.')
class PerCallAdmissionTests(unittest.TestCase):
    api = AdmissionTests.api
    plan = AdmissionTests.plan
    __why_not_scenario__ = AdmissionTests.__why_not_scenario__
    def setUp(self):
        AdmissionTests.setUp(self)
        from codex_agents import git_plumbing, host_paths
        self.git = git_plumbing
        self.enterContext(mock.patch.object(host_paths, 'default_state_root', return_value=self.state))
        self.gitdir = self.workspace / '.git'
        (self.gitdir / 'objects/info').mkdir(parents=True)
        (self.gitdir / 'refs').mkdir()
        (self.gitdir / 'HEAD').write_text('ref: refs/heads/main\n')
        self.config = self.gitdir / 'config'
        self.config.write_text('[core]\nrepositoryformatversion = 0\nbare = false\n')
        self.api().record_workspace(self.state, self.plan())

    def call(self, root=None):
        return self.git.run_git(self.git.git_executable(), root or self.workspace,
                               'rev-parse', '--show-toplevel', text=True)

    def refused(self, root=None):
        with mock.patch.object(self.git.subprocess, 'run') as spawn:
            with self.assertRaisesRegex(ValueError, 'git admission'):
                self.call(root)
            spawn.assert_not_called()

    def test_J1_fanout_alias_expansions_are_bounded_per_walk(self):
        import shutil
        import time
        owner = self.root / 'owner'
        shutil.copytree(self.gitdir, owner / '.git')
        # L0 expands 63 links, even though only six identities are active.
        for level in range(6):
            target = '.' if level == 5 else f'L{level + 1}/L{level + 1}'
            (self.root / f'L{level}').symlink_to(target, target_is_directory=True)
        started = time.monotonic()
        with mock.patch.object(self.git.subprocess, 'run') as spawn:
            with self.assertRaisesRegex(ValueError, 'git admission ancestor alias cycle is refused'):
                self.call(self.root / 'L0' / 'owner')
            spawn.assert_not_called()
        self.assertLess(time.monotonic() - started, 5.0, 'fan-out refusal must be bounded')
        # A failed walk must not consume the next call's budget (15 expansions).
        result = self.call(self.root / 'L2' / 'owner')
        self.assertEqual(0, result.returncode)
        self.assertEqual(str(owner), result.stdout.strip())

    def test_J1_exact_expansion_limit_preserves_legitimate_owner_chain(self):
        import shutil
        owner = self.root / 'owner'
        shutil.copytree(self.gitdir, owner / '.git')
        (self.root / 'again').symlink_to('.', target_is_directory=True)
        for count in (39, 40, 41):
            selector = self.root.joinpath(*(['again'] * count), 'owner')
            with self.subTest(expansions=count):
                if count > 40:
                    with mock.patch.object(self.git.subprocess, 'run') as spawn:
                        with self.assertRaisesRegex(ValueError, 'git admission ancestor alias cycle is refused'):
                            self.call(selector)
                        spawn.assert_not_called()
                else:
                    try:
                        with self.api().checked_repository(selector) as selected:
                            self.assertEqual(owner / '.git', selected)
                    except ValueError as error:
                        self.fail(f'legitimate chain within the expansion cap must work: {error}')

    def test_I1_repeated_completed_relative_alias_returns_owner_output(self):
        import shutil
        owner = self.root / 'owner'
        shutil.copytree(self.gitdir, owner / '.git')
        alias = self.root / 'again'
        alias.symlink_to('.', target_is_directory=True)
        for selector in (alias / 'again' / 'owner', alias / 'again' / 'again' / 'owner'):
            with self.subTest(selector=selector):
                try:
                    result = self.call(selector)
                except ValueError as error:
                    self.fail(f'completed relative alias may be traversed again: {error}')
                self.assertEqual(0, result.returncode)
                self.assertEqual(str(owner), result.stdout.strip())

    def test_I1_absolute_target_reusing_completed_alias_returns_owner_output(self):
        import shutil
        private = self.root / 'private' / 'var'
        owner = private / 'safe' / 'owner'
        shutil.copytree(self.gitdir, owner / '.git')
        alias = self.root / 'var'
        alias.symlink_to('private/var', target_is_directory=True)
        (private / 'later').symlink_to(alias / 'safe', target_is_directory=True)
        try:
            result = self.call(alias / 'later' / 'owner')
        except ValueError as error:
            self.fail(f'absolute target may reuse a completed var-style alias: {error}')
        self.assertEqual(0, result.returncode)
        self.assertEqual(str(owner), result.stdout.strip())

        # A nested expansion that has not finished is still a genuine cycle.
        (private / 'first').symlink_to('second', target_is_directory=True)
        (private / 'second').symlink_to(alias / 'first', target_is_directory=True)
        self.refused(alias / 'first' / 'owner')

    def test_H1_owner_alias_cannot_exit_recorded_workspace_through_child_link(self):
        import shutil
        outside = self.root / 'outside'
        shutil.copytree(self.gitdir, outside / 'repo' / '.git')
        middle = self.workspace / 'middle'
        middle.mkdir()
        alias = self.root / 'owner-alias'
        alias.symlink_to(middle, target_is_directory=True)
        middle.rmdir()
        middle.symlink_to(outside, target_is_directory=True)
        self.refused(alias / 'repo')

    def test_H1_nested_aliases_cannot_hide_recorded_boundary(self):
        import shutil
        outside = self.root / 'outside'
        shutil.copytree(self.gitdir, outside / 'repo' / '.git')
        (self.workspace / 'exit').symlink_to(outside, target_is_directory=True)
        first = self.root / 'first'
        second = self.root / 'second'
        first.symlink_to('second', target_is_directory=True)
        second.symlink_to('workspace/exit', target_is_directory=True)
        self.refused(first / 'repo')

    def test_H1_owner_alias_controls_keep_safe_prefixes_and_refuse_slots(self):
        import shutil
        owner = self.root / 'private' / 'var' / 'owner'
        shutil.copytree(self.gitdir, owner / '.git')
        alias = self.root / 'var'
        alias.symlink_to('private/var', target_is_directory=True)
        nested = self.root / 'nested'
        nested.symlink_to('var', target_is_directory=True)
        for prefix in (alias, nested):
            with self.subTest(prefix=prefix):
                try:
                    result = self.call(prefix / 'owner')
                except ValueError as error:
                    self.fail(f'safe var-style ancestor alias must work: {error}')
                self.assertEqual(0, result.returncode)
                self.assertEqual(str(owner), result.stdout.strip())
        slot = self.root / 'slot'
        slot.symlink_to(self.workspace, target_is_directory=True)
        (self.workspace / 'below').mkdir()
        self.refused(slot / 'below')
        self.refused(slot)
        loop = self.root / 'loop'
        loop.symlink_to('loop', target_is_directory=True)
        self.refused(loop / 'owner')

    def test_H3_alias_targeting_owner_repository_or_inside_refuses(self):
        import shutil
        owner = self.root / 'owner'
        outside = self.root / 'outside'
        shutil.copytree(self.gitdir, owner / '.git')
        shutil.copytree(self.gitdir, outside / 'repo' / '.git')
        shutil.copytree(self.gitdir, owner / 'inside' / 'below' / '.git')
        for target in (owner, owner / 'inside'):
            with self.subTest(target=target):
                alias = self.root / 'alias'
                alias.symlink_to(target, target_is_directory=True)
                try:
                    self.refused(alias / 'inside' / 'below' if target == owner else alias / 'below')
                finally:
                    alias.unlink()
        # A repository boundary must be noticed before an internal link exits it.
        (owner / 'inside' / 'exit').symlink_to(outside, target_is_directory=True)
        (self.root / 'escape').symlink_to(owner / 'inside' / 'exit', target_is_directory=True)
        self.refused(self.root / 'escape' / 'repo')

    def test_G1_recorded_workspace_symlink_descendant_refuses(self):
        import shutil
        outside = self.root / 'outside'
        shutil.copytree(self.gitdir, outside / 'below' / '.git')
        self.workspace.rename(self.root / 'saved-workspace')
        self.workspace.symlink_to(outside, target_is_directory=True)
        self.refused(self.workspace / 'below')

    def test_G1_recorded_folder_symlink_descendant_refuses(self):
        import shutil
        # A recorded metadata directory outside the workspace is also a boundary.
        folder = self.root / 'metadata'
        shutil.copytree(self.gitdir, folder)
        other = self.root / 'other-workspace'
        other.mkdir()
        # Exercise the admission record's external-folder contract directly.
        plan = login_store.WorkspacePlan(other, binds=(('common', str(folder)),))
        self.api().record_workspace(self.state, plan)
        rows = self.api()._load(self.state)['workspaces'][str(other)]['folders']
        self.assertIn(str(folder), [row[0] for row in rows])
        outside = self.root / 'outside'
        shutil.copytree(folder, outside / 'below' / '.git')
        folder.rename(self.root / 'saved-metadata')
        folder.symlink_to(outside, target_is_directory=True)
        self.refused(folder / 'below')

    def test_G1_internal_swap_between_check_and_walk_refuses(self):
        import shutil
        middle = self.workspace / 'middle'
        shutil.copytree(self.gitdir, middle / 'below' / '.git')
        self.api().retrust_workspace(self.state, self.workspace, workspace_base=self.root)
        outside = self.root / 'outside'
        shutil.copytree(self.gitdir, outside / 'below' / '.git')
        original = os.stat
        swapped = []
        def swap_after_check(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            selected = Path(path) == middle
            if kwargs.get('dir_fd') is not None and os.fspath(path) == middle.name:
                parent = os.fstat(kwargs['dir_fd'])
                owner = original(self.workspace)
                selected = (parent.st_dev, parent.st_ino) == (owner.st_dev, owner.st_ino)
            if selected and not swapped:
                swapped.append(True)
                middle.rename(self.workspace / 'saved-middle')
                middle.symlink_to(outside, target_is_directory=True)
            return info
        with mock.patch.object(os, 'stat', side_effect=swap_after_check):
            self.refused(middle / 'below')
        self.assertEqual([True], swapped, 'the deterministic check-to-walk swap must fire')

    def test_F1_repository_ancestor_alias_works_but_internal_alias_refuses(self):
        import shutil
        owner = self.root / 'owner'
        shutil.copytree(self.gitdir, owner / '.git')
        alias = self.root / 'parent-alias'
        alias.symlink_to(self.root, target_is_directory=True)
        for root in (alias / 'owner', alias / 'workspace'):
            with self.subTest(root=root):
                try:
                    result = self.call(root)
                except ValueError as error:
                    self.fail(f'a repository under an ancestor alias must work: {error}')
                self.assertEqual(0, result.returncode)
                self.assertEqual(str(root.resolve()), result.stdout.strip())
        # A symlink below either repository boundary never becomes a trusted ancestor.
        for root in (owner, self.workspace):
            nested = root / 'nested'
            shutil.copytree(self.gitdir, nested / '.git')
            (root / 'inside-alias').symlink_to(nested, target_is_directory=True)
            (nested / 'below').mkdir()
            shutil.copytree(self.gitdir, nested / 'below' / '.git')
            self.refused(root / 'inside-alias' / 'below')
        (owner / '.git').rename(owner / 'saved-git')
        (owner / '.git').symlink_to(owner / 'saved-git', target_is_directory=True)
        self.refused(alias / 'owner')

    def test_D1_Z3_session_two_still_refuses_child_metadata(self):
        import shutil
        from codex_agents import child_launch
        session = 'second-session-admission'
        self.addCleanup(child_launch.end_runner_session, session)
        child_launch.register_runner_session(session, 'project')
        nested = self.workspace / 'child-created'
        nested.mkdir()
        shutil.copytree(self.gitdir, nested / '.git')
        self.refused(nested)
        child_launch.end_runner_session(session)
        self.api().record_workspace(self.state, self.plan())
        child_launch.register_runner_session(session, 'project')
        self.assertEqual(str(self.workspace), self.call().stdout.strip())
        self.refused(nested)
        child_launch.end_runner_session(session)
        self.refused(nested)

    def test_B1_rename_preserves_metadata_and_retrust_reconciles_one_identity(self):
        import shutil
        api = self.api()
        old = self.workspace
        moved = self.root / 'renamed-workspace'
        old.rename(moved)
        try:
            result = self.call(moved)
        except ValueError as error:
            self.fail(f'admitted identity must survive rename: {error}')
        self.assertEqual(str(moved), result.stdout.strip())
        planted = moved / 'nested'
        shutil.copytree(moved / '.git', planted / '.git')
        self.refused(planted)
        plan = login_store.workspace_plan(moved, workspace_base=self.root, state_root=self.state)
        record = api.record_workspace(self.state, plan)
        self.assertEqual([str(moved / '.git')], [row[0] for row in record['folders']])
        self.refused(planted)
        api.retrust_workspace(self.state, moved, workspace_base=self.root)
        self.assertEqual(str(moved), self.call(moved).stdout.strip())
        self.assertEqual(str(planted), self.call(planted).stdout.strip())
        data = json.loads((self.state / api.ADMISSION_FILE).read_text())
        self.assertEqual(1, len(data['workspaces']), 'rename must not duplicate admission history')
        self.assertEqual({(moved.stat().st_dev, moved.stat().st_ino)},
                         {tuple(entry['root'][1:]) for entry in data['workspaces'].values()})
        # Later starts still cannot widen permissions, including after another rename.
        later = moved / 'later'
        shutil.copytree(moved / '.git', later / '.git')
        again = self.root / 'renamed-again'
        moved.rename(again)
        # Re-trust at a new path reconciles the rename but cannot widen it.
        api.retrust_workspace(self.state, again, workspace_base=self.root)
        self.refused(again / 'later')
        self.assertEqual(str(again), self.call(again).stdout.strip())
        self.assertEqual(str(again / 'nested'), self.call(again / 'nested').stdout.strip())
        (again / '.git').rename(again / 'old-git')
        shutil.copytree(again / 'old-git', again / '.git')
        self.refused(again)

    def test_B1_renamed_history_recovery_intersects_stale_witness(self):
        api = self.api()
        witness = api._anchor_path(self.state) / api.ADMISSION_FILE
        stale = witness.read_bytes()
        moved = self.root / 'renamed-workspace'
        self.workspace.rename(moved)
        (moved / '.git').rename(moved / 'retired-git')
        api.record_workspace(self.state, login_store.workspace_plan(
            moved, workspace_base=self.root, state_root=self.state))
        witness.write_bytes(stale)
        target = self.root / 'retrust-target'
        target.mkdir()
        api.retrust_workspace(self.state, target, workspace_base=self.root)
        data = json.loads((self.state / api.ADMISSION_FILE).read_text())
        roots = [entry for entry in data['workspaces'].values()
                 if entry['root'][1:] == [moved.stat().st_dev, moved.stat().st_ino]]
        self.assertEqual(1, len(roots), 'recovery duplicated the renamed root identity')
        self.assertEqual([], roots[0]['folders'], 'stale witness widened metadata permission')
        self.assertEqual((self.state / api.ADMISSION_FILE).read_bytes(), witness.read_bytes())

    def test_B1_relative_and_linked_metadata_survive_root_rename(self):
        for linked in (False, True):
            with self.subTest(linked=linked):
                fixture = PerCallAdmissionTests()
                fixture.setUp()
                try:
                    _common, private = fixture.linked_layout(linked)
                    moved = fixture.root / 'renamed'
                    fixture.workspace.rename(moved)
                    try:
                        result = fixture.call(moved)
                    except ValueError as error:
                        self.fail(f'renamed linked metadata must stay admitted: {error}')
                    self.assertEqual(str(moved), result.stdout.strip())
                    if linked:
                        # Model the owner's worktree move/repair of its back-link.
                        (private / 'gitdir').write_text(str(moved / '.git') + '\n')
                    fixture.api().retrust_workspace(fixture.state, moved, workspace_base=fixture.root)
                    self.assertEqual(str(moved), fixture.call(moved).stdout.strip())
                finally:
                    fixture.doCleanups()

    def test_E1_missing_owner_metadata_is_plain_layout_refusal(self):
        owner = self.root / 'no-metadata'
        owner.mkdir()
        with mock.patch.object(self.git.subprocess, 'run') as spawn:
            try:
                problem = self.git.repository_layout_problem(self.git.git_executable(), owner)
            except ValueError as error:
                self.fail(f'layout caller must report the admission refusal: {error}')
            self.assertEqual('the project repository is unavailable', problem)
            spawn.assert_not_called()

    def owner_redirect_fixture(self):
        import shutil
        owner = self.root / 'owner'
        shutil.copytree(self.workspace, owner)
        child = owner / 'child'
        child.mkdir()
        self.api().record_workspace(self.state, login_store.workspace_plan(
            child, workspace_base=self.root, state_root=self.state))
        shutil.copytree(self.gitdir, child / 'metadata')
        (child / 'below').mkdir()
        (owner / 'alias').symlink_to(child / 'below', target_is_directory=True)
        self.assertEqual(str(owner), self.call(owner).stdout.strip())
        return owner, child

    def test_E1_gitdir_symlink_parent_redirect_refuses_before_spawn(self):
        owner, _child = self.owner_redirect_fixture()
        (owner / '.git').rename(owner / 'saved-git')
        (owner / '.git').write_text('gitdir: alias/../metadata\n')
        self.refused(owner)

    def test_E1_commondir_symlink_parent_redirect_refuses_before_spawn(self):
        owner, child = self.owner_redirect_fixture()
        (owner / '.git' / 'alias').symlink_to(child / 'below', target_is_directory=True)
        # Lexical target exists, so the old validator checks the wrong config.
        import shutil
        shutil.copytree(self.gitdir, owner / '.git' / 'metadata')
        (owner / '.git' / 'commondir').write_text('alias/../metadata\n')
        self.refused(owner)

    def test_E1_include_symlink_parent_redirect_refuses_before_spawn(self):
        owner, child = self.owner_redirect_fixture()
        (owner / '.git' / 'alias').symlink_to(child / 'below', target_is_directory=True)
        (owner / '.git' / 'config').write_text('[include]\npath = alias/../metadata/config\n')
        self.refused(owner)

    def test_E1_symlink_config_relative_include_refuses_before_spawn(self):
        owner, child = self.owner_redirect_fixture()
        # Git resolves this relative to owner/.git/config, not external/config.
        external = self.root / 'external'
        external.mkdir()
        (external / 'config').write_text('[include]\npath = ../child/metadata/config\n')
        config = owner / '.git' / 'config'
        config.unlink()
        config.symlink_to(external / 'config')
        self.assertTrue((config.parent / '../child/metadata/config').resolve().is_relative_to(child))
        self.refused(owner)

    def test_E2_readonly_preview_missing_state_never_creates_or_loses_history(self):
        api = self.api()
        self.assertIn('allow_missing', __import__('inspect').signature(api.admission_authority).parameters,
                      'read-only preview needs an explicit missing-state policy')
        missing = self.root / 'preview-state'
        with api.admission_authority(missing, allow_missing=True):
            self.assertEqual(str(self.workspace), self.call().stdout.strip())
        self.assertFalse(missing.exists())
        self.assertFalse(api._anchor_path(missing).exists())
        # Once recorded, deleting the primary must still refuse a preview.
        api.record_workspace(missing, self.plan())
        import shutil
        shutil.rmtree(missing)
        with api.admission_authority(missing, allow_missing=True):
            self.refused()
        self.assertFalse(missing.exists())

    def preview_home(self, *, local=True, state=True):
        """An account home whose owner state folder never existed; optionally without ~/.local or ~/.local/state."""
        from codex_agents import host_paths
        home = self.root / 'fresh-home'
        home.mkdir(mode=0o700)
        if local:
            (home / '.local').mkdir(mode=0o700)
            if state:
                (home / '.local' / 'state').mkdir(mode=0o700)
        self.enterContext(mock.patch.object(host_paths, 'account_home', return_value=home))
        self.enterContext(mock.patch.dict(os.environ, {'XDG_STATE_HOME': ''}))
        return home, home / '.local' / 'state' / 'codex-agents'

    def check_preview_is_empty_history(self, local):
        api = self.api()
        home, owner = self.preview_home(local=local, state=False)
        before = sorted(home.rglob('*'))
        with api.admission_authority(owner, allow_missing=True):
            self.assertEqual(str(self.workspace), self.call().stdout.strip())
        self.assertEqual(before, sorted(home.rglob('*')), 'a read-only preview must create nothing')
        self.assertFalse(api._anchor_path(owner).exists())

    def test_D1709_preview_with_missing_dot_local_state_is_empty_history(self):
        self.check_preview_is_empty_history(local=True)

    def test_D1709_preview_with_missing_dot_local_is_empty_history(self):
        self.check_preview_is_empty_history(local=False)

    def test_D1709_without_preview_a_missing_dot_local_is_refused(self):
        api = self.api()
        home, owner = self.preview_home(local=False)
        with api.admission_authority(owner):
            self.refused()
        self.assertFalse((home / '.local').exists())

    def test_D1709_preview_with_lost_primary_and_present_witness_is_refused_under_a_missing_parent(self):
        api = self.api()
        home, owner = self.preview_home(state=False)
        witness = api._anchor_path(owner)
        witness.parent.mkdir(mode=0o700)
        witness.mkdir(mode=0o700)
        (witness / api.ADMISSION_FILE).write_text('{"version": 1, "workspaces": {}}')
        (witness / api.ADMISSION_FILE).chmod(0o600)
        with api.admission_authority(owner, allow_missing=True):
            self.refused()

    def test_D1709_preview_with_a_symlinked_dot_local_is_refused(self):
        api = self.api()
        home, owner = self.preview_home(local=False)
        elsewhere = self.root / 'elsewhere'
        elsewhere.mkdir(mode=0o700)
        (home / '.local').symlink_to(elsewhere, target_is_directory=True)
        with api.admission_authority(owner, allow_missing=True):
            self.refused()

    def test_B2_owner_redirects_into_child_metadata_refuse_before_spawn(self):
        import shutil
        owner = self.root / 'owner'
        shutil.copytree(self.workspace, owner)
        child = owner / 'child'
        child.mkdir()
        self.api().record_workspace(self.state, login_store.workspace_plan(
            child, workspace_base=self.root, state_root=self.state))
        shutil.copytree(owner / '.git', child / 'created-metadata')
        hostile = child / 'created-metadata'
        config = owner / '.git' / 'config'
        baseline = config.read_text()
        # Ordinary owner output is retained, with no history write from the route.
        self.assertEqual(str(owner), self.call(owner).stdout.strip())
        for mode in ('git-file', 'git-symlink', 'common', 'include', 'includeIf', 'nested-include', 'include-bom'):
            with self.subTest(mode=mode):
                if mode.startswith('git-'):
                    (owner / '.git').rename(owner / 'saved-git')
                    if mode == 'git-file':
                        (owner / '.git').write_text('gitdir: child/created-metadata\n')
                    else:
                        (owner / '.git').symlink_to(hostile, target_is_directory=True)
                elif mode == 'common':
                    (owner / '.git' / 'commondir').write_text('../child/created-metadata\n')
                else:
                    section = 'includeIf "gitdir:**"' if mode == 'includeIf' else 'include'
                    target = hostile / 'config'
                    if mode == 'nested-include':
                        target = owner / 'safe-include'
                        target.write_text(f'[include]\npath = {hostile / "config"}\n')
                    config.write_text(('\ufeff' if mode == 'include-bom' else baseline) +
                                      f'[{section}]\npath = {target}\n')
                try:
                    self.refused(owner)
                finally:
                    if mode.startswith('git-'):
                        (owner / '.git').unlink()
                        (owner / 'saved-git').rename(owner / '.git')
                    elif mode == 'common':
                        (owner / '.git' / 'commondir').unlink()
                    else:
                        config.write_text(baseline)
        # Safe owner include remains supported, and aliases into renamed history refuse.
        safe = owner / 'safe-include'
        safe.write_text('[core]\nbare = false\n')
        config.write_text(baseline + f'[include]\npath = {safe}\n')
        self.assertEqual(str(owner), self.call(owner).stdout.strip())
        with mock.patch.object(self.api(), 'MAX_ADMISSION_BYTES', len(baseline.encode())):
            # Patch history read only to isolate the new per-call configuration budget.
            data = json.loads(
                (self.state / self.api().ADMISSION_FILE).read_text())
            with mock.patch.object(self.api(), '_read_history', return_value=data):
                self.refused(owner)
        self.assertEqual(str(owner), self.call(owner).stdout.strip())
        moved = self.root / 'renamed-child'
        child.rename(moved)
        alias = owner / 'alias'
        alias.symlink_to(moved, target_is_directory=True)
        config.write_text(baseline + f'[include]\npath = {alias / "created-metadata/config"}\n')
        self.refused(owner)
        # External recorded metadata also belongs to history, outside the work tree.
        common, private = self.linked_layout(True)
        config.write_text(baseline + f'[include]\npath = {common / "config"}\n')
        self.refused(owner)

    def test_B3_repository_independent_commands_pass_no_repository(self):
        (self.gitdir / 'config').write_text('[include]\npath = ../child-config\n')
        stage = self.root / 'merge-stage'
        stage.mkdir(mode=0o700)
        inputs = [stage / name for name in ('owner', 'base', 'child')]
        for path in inputs:
            path.write_text('same\n')
        real = self.git.subprocess.Popen
        observed = []
        def spawn(argv, **kwargs):
            self.assertFalse(any(arg.startswith(('--git-dir', '--work-tree')) for arg in argv),
                             'repository-independent command carries unchecked selectors')
            self.assertNotIn('GIT_DIR', kwargs['env'])
            self.assertNotIn('GIT_WORK_TREE', kwargs['env'])
            self.assertFalse(Path(kwargs['cwd']).is_relative_to(self.workspace))
            observed.append(True)
            return real(argv, **kwargs)
        for arguments in (('version',), ('merge-file', '-p', *map(str, inputs))):
            for bounded in (None, 65536):
                with self.subTest(command=arguments[0], bounded=bounded), \
                        mock.patch.object(self.git.subprocess, 'Popen', side_effect=spawn):
                    result = self.git.run_git(self.git.git_executable(), self.workspace, *arguments,
                        max_output_bytes=bounded,
                        **({'process_cwd': stage} if arguments[0] == 'merge-file' else {}))
                    self.assertEqual(0, result.returncode)
                    if arguments[0] == 'version':
                        self.assertTrue(result.stdout.startswith(b'git version '))
                    else:
                        self.assertEqual(b'same\n', result.stdout)
        self.assertEqual(4, len(observed))

    def test_Y4_owner_repository_outside_history_runs_until_recorded(self):
        import shutil
        outside = self.root / 'workspace-sibling'
        shutil.copytree(self.workspace, outside)
        try:
            result = self.call(outside)
        except ValueError as error:
            self.fail(f'owner repository outside admission history must run: {error}')
        self.assertEqual(0, result.returncode)
        self.assertEqual(str(outside), result.stdout.strip())
        self.api().record_workspace(self.state, login_store.workspace_plan(
            outside, workspace_base=self.root, state_root=self.state))
        self.assertEqual(str(outside), self.call(outside).stdout.strip())
        nested = outside / 'nested'
        shutil.copytree(self.workspace, nested)
        self.refused(nested)
        # Identity scope survives renames; the recorded pathname is not the boundary.
        moved = outside.with_name('moved-workspace')
        outside.rename(moved)
        self.refused(moved / 'nested')

    def test_Y4_Z2_recorded_identity_and_unrecorded_folders_refuse(self):
        self.assertEqual(str(self.workspace), self.call().stdout.strip())
        alias = self.root / 'workspace-alias'
        alias.symlink_to(self.workspace, target_is_directory=True)
        self.refused(alias)
        self.refused(alias / '..' / 'workspace')
        self.refused(self.workspace / '..' / 'workspace')
        self.state.chmod(0o777)
        try:
            self.refused()
        finally:
            self.state.chmod(0o700)
        old = self.workspace / 'old-git'
        self.gitdir.rename(old)
        self.gitdir.mkdir()
        self.refused()
        self.gitdir.rmdir()
        old.rename(self.gitdir)
        nested = self.workspace / 'nested'
        (nested / '.git').mkdir(parents=True)
        self.refused(nested)
        empty = self.root / 'empty'
        empty.mkdir()
        self.api().record_workspace(self.state, login_store.workspace_plan(
            empty, workspace_base=self.root, state_root=self.state))
        (empty / '.git').mkdir()
        self.refused(empty)
        unrecorded = self.root / 'unrecorded'
        (unrecorded / '.git').mkdir(parents=True)
        self.refused(unrecorded)
        moved = self.root / 'old-workspace'
        self.workspace.rename(moved)
        (self.workspace / '.git').mkdir(parents=True)
        self.refused()

    def test_Y4_Z3_config_forms_and_includes_refuse(self):
        original = self.config.read_bytes()
        included = self.workspace / 'included'
        for header in ('include', 'includeIf "gitdir:**"', 'INCLUDE.path'):
            payload = f'[{header}]\npath = {included}\n'
            with self.subTest(payload=payload):
                self.config.write_text(payload)
                self.refused()
                included.write_text('[core]\nfsmonitor = hostile\n')
                self.refused()
                included.unlink()
        self.config.unlink()
        target = self.root / 'config-target'
        target.write_bytes(original)
        self.config.symlink_to(target)
        self.refused()
        self.config.unlink()
        os.link(target, self.config)
        self.refused()
        self.config.unlink()
        self.config.mkdir()
        self.refused()
        self.config.rmdir()
        os.mkfifo(self.config)
        self.refused()
        self.config.unlink()
        from codex_agents.runner_git import MAX_REF_BYTES
        self.config.write_bytes(b'#' * (MAX_REF_BYTES + 1))
        self.refused()
        self.config.write_bytes(original)
        self.assertEqual(str(self.workspace), self.call().stdout.strip())

    def test_Y4_Z4_alternates_and_commondir_escapes_refuse(self):
        for filename in ('objects/info/alternates', 'commondir'):
            for target in (self.workspace / 'child-metadata', self.root / 'outside-metadata'):
                with self.subTest(filename=filename, target=target):
                    target.mkdir(exist_ok=True)
                    path = self.gitdir / filename
                    path.write_text(str(target) + '\n')
                    self.refused()
                    path.unlink()
        objects = self.gitdir / 'objects'
        objects.rename(self.gitdir / 'old-objects')
        objects.symlink_to(self.gitdir / 'old-objects', target_is_directory=True)
        self.refused()

    def test_V4_lost_corrupt_and_rolled_back_state_never_retrusts(self):
        import shutil
        for damage in ('deleted', 'corrupt', 'older-copy', 'directory-deleted', 'directory-restored'):
            with self.subTest(damage=damage):
                fixture = PerCallAdmissionTests()
                fixture.setUp()
                try:
                    api = fixture.api()
                    state_file = fixture.state / api.ADMISSION_FILE
                    older = state_file.read_bytes()
                    backup = fixture.root / 'state-backup'
                    shutil.copytree(fixture.state, backup)
                    later = fixture.root / 'later-workspace'
                    later.mkdir()
                    plan = login_store.workspace_plan(later, workspace_base=fixture.root, state_root=fixture.state)
                    api.record_workspace(fixture.state, plan)
                    shutil.copytree(fixture.gitdir, later / '.git')
                    if damage == 'deleted':
                        state_file.unlink()
                    elif damage == 'corrupt':
                        state_file.write_text('{corrupt')
                    elif damage == 'older-copy':
                        state_file.write_bytes(older)
                    else:
                        shutil.rmtree(fixture.state)
                        if damage == 'directory-restored':
                            shutil.copytree(backup, fixture.state)
                    with self.subTest(operation='route'):
                        fixture.refused(later)
                    with self.subTest(operation='launch-record'):
                        with self.assertRaisesRegex(ValueError, 'git admission'):
                            api.record_workspace(fixture.state, login_store.workspace_plan(
                                later, workspace_base=fixture.root, state_root=fixture.state))
                    if damage == 'directory-restored':
                        import subprocess
                        import sys
                        code = """import tests.support
from pathlib import Path
from codex_agents import git_admission, login_store
import sys
state, workspace, base = map(Path, sys.argv[1:])
try:
    git_admission.record_workspace(state, login_store.workspace_plan(workspace, workspace_base=base, state_root=state))
except ValueError:
    print('history refused in fresh interpreter')
else:
    raise AssertionError('fresh interpreter silently re-trusted metadata')
"""
                        result = subprocess.run([sys.executable, '-B', '-c', code, str(fixture.state),
                            str(later), str(fixture.root)], capture_output=True, text=True, check=False)
                        self.assertEqual(0, result.returncode, result.stderr)
                        self.assertEqual('history refused in fresh interpreter', result.stdout.strip())
                    # Only explicit idle owner recovery may restore the primary;
                    # other workspace histories survive that targeted re-trust.
                    api.retrust_workspace(fixture.state, later, workspace_base=fixture.root)
                    self.assertEqual(str(later), fixture.call(later).stdout.strip())
                    self.assertEqual({str(later), str(fixture.workspace)},
                                     set(json.loads(state_file.read_text())['workspaces']))
                finally:
                    fixture.doCleanups()

    def linked_layout(self, linked):
        if linked:
            common = self.root / 'main' / '.git'
            common.parent.mkdir()
            self.gitdir.rename(common)
            private = common / 'worktrees' / 'linked'
            private.mkdir(parents=True)
            (private / 'HEAD').write_text('ref: refs/heads/linked\n')
            (private / 'commondir').write_text('../..\n')
            (private / 'gitdir').write_text(str(self.gitdir) + '\n')
            self.gitdir.write_text('gitdir: ' + str(private) + '\n')
        else:
            common = private = self.workspace / 'metadata'
            self.gitdir.rename(common)
            self.gitdir.write_text('gitdir: metadata\n')
        self.api().retrust_workspace(self.state, self.workspace, workspace_base=self.root)
        return common, private

    def test_V3_linked_and_relative_readonly_layouts_return_real_output(self):
        # Independent fixture instances prevent one layout's history authorizing another.
        for linked in (False, True):
            with self.subTest(linked=linked):
                fixture = PerCallAdmissionTests()
                fixture.setUp()
                try:
                    common, private = fixture.linked_layout(linked)
                    common.joinpath('config').write_text(
                        '[core]\nrepositoryformatversion = 0\nbare = true\n[extensions]\nworktreeConfig = true\n')
                    private.joinpath('config.worktree').write_text('[core]\nbare = false\n')
                    plan = fixture.plan()
                    self.assertIn(str(common), [source for _, source in plan.binds])
                    self.assertIn(str(private), [source for _, source in plan.binds])
                    for active in (True, False):
                        if active:
                            child_launch.register_runner_session('linked-admission', 'project')
                        else:
                            child_launch.end_runner_session('linked-admission')
                        for bounded in (None, 65536):
                            try:
                                result = fixture.git.run_git(fixture.git.git_executable(), fixture.workspace,
                                    'rev-parse', '--show-toplevel', text=True, max_output_bytes=bounded)
                            except ValueError as error:
                                self.fail(f'recorded read-only linked layout must run: {error}')
                            self.assertEqual(0, result.returncode)
                            self.assertEqual(str(fixture.workspace), result.stdout.strip())
                finally:
                    child_launch.end_runner_session('linked-admission')
                    fixture.doCleanups()

    def test_V3_every_linked_config_source_and_replaced_link_refuse(self):
        common, private = self.linked_layout(True)
        try:
            self.assertEqual(str(self.workspace), self.call().stdout.strip())
        except ValueError as error:
            self.fail(f'linked positive control must run: {error}')
        for directory in (common, private):
            for name in ('config', 'config.worktree'):
                config = directory / name
                original = config.read_bytes() if config.exists() else None
                for header in ('include', 'includeIf "gitdir:**"'):
                    config.write_text(f'[{header}]\npath = {self.workspace / "child-config"}\n')
                    self.refused()
                config.unlink()
                config.symlink_to(self.config)
                self.refused()
                config.unlink()
                if original is not None:
                    config.write_bytes(original)
        self.gitdir.rename(self.workspace / 'old-link')
        self.gitdir.write_text('gitdir: ' + str(private) + '\n')
        self.refused()

    def test_V2_child_uses_descriptor_and_checks_relative_git_before_exec(self):
        import shutil
        real_popen = self.git.subprocess.Popen
        for bounded in (False, True):
            for selected in (self.workspace, self.root, self.gitdir):
                with self.subTest(bounded=bounded, swapped=selected):
                    moved = selected.with_name(selected.name + '-bound')
                    injected = []
                    def late_spawn(argv, **kwargs):
                        self.assertTrue(callable(kwargs.get('preexec_fn')), 'child binding is missing')
                        self.assertTrue(kwargs.get('pass_fds'), 'validated descriptor is not inherited')
                        self.assertEqual(['--git-dir=.git', '--work-tree=.'], argv[1:3])
                        selected.rename(moved)
                        selected.mkdir()
                        injected.append(True)
                        # This runs after the parent's final check. Only the
                        # descriptor and child-side check can protect execution.
                        return real_popen(argv, **kwargs)
                    try:
                        with mock.patch.object(self.git.subprocess, 'Popen', late_spawn):
                            def call():
                                return self.git.run_git(self.git.git_executable(), self.workspace,
                                    'config', '--get', 'core.bare', text=True,
                                    max_output_bytes=65536 if bounded else None)
                            if selected == self.gitdir:
                                with self.assertRaisesRegex(ValueError, 'git admission'):
                                    call()
                            else:
                                result = call()
                                self.assertEqual(0, result.returncode)
                                self.assertEqual('false', result.stdout.strip())
                        self.assertEqual([True], injected)
                    finally:
                        if injected:
                            shutil.rmtree(selected)
                            moved.rename(selected)

    def test_V2_swap_after_validation_refuses_before_execution(self):
        import shutil
        import subprocess

        for selected in (self.gitdir, self.workspace, self.root):
            with self.subTest(swapped=selected):
                moved = selected.with_name(selected.name + '-checked-object')
                injected = []

                def after_validation(execute, argv, cwd):
                    selected.rename(moved)
                    selected.mkdir()
                    injected.append(True)
                    return execute()

                try:
                    with mock.patch.object(self.git.subprocess, 'run',
                            return_value=subprocess.CompletedProcess([], 0, 'unchecked execution')) as spawn:
                        with self.assertRaisesRegex(ValueError, 'git admission'):
                            self.git.run_git(self.git.git_executable(), self.workspace,
                                'rev-parse', '--show-toplevel', text=True, _io=after_validation)
                        self.assertEqual([True], injected)
                        spawn.assert_not_called()
                finally:
                    if injected:
                        shutil.rmtree(selected)
                        moved.rename(selected)
