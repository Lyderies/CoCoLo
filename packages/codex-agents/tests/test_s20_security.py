"""Decision 486 security regressions: synthetic roots and fake engines only."""
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_container_runtime import RuntimeCase, option_values
from tests.test_run_network import FakeNetPodman
from test_framework import requirements
from codex_agents import container_runtime as cr, login_store as ls, run_network as rn
from codex_agents.adapters.codex import CodexAdapter

IMAGE = 'python@sha256:' + 'a' * 64


class SecurityTests(RuntimeCase):
    __why_not_scenario__ = 'Fake engines and synthetic owner/state trees; no owner credentials or container tools.'

    def setUp(self):
        super().setUp()
        self.owner = Path(self.root) / 'owner'
        self.owner.mkdir()
        self.state = Path(self.root) / 'state'
        self.store = ls.LoginStore(self.state, owner_home=self.owner)
        self.runtime.workspace_base = Path(self.root)
        self.runtime.state_root = self.state
        self.recipe = {'output_image': IMAGE, 'environment': {'PATH': '/usr/bin:/bin'}}
        patch = mock.patch.object(cr, 'reviewed_recipe', return_value=self.recipe, create=True)
        patch.start()
        self.addCleanup(patch.stop)

    @requirements('S20-4a')
    def test_allow_roots_and_real_macos_linux_secret_locations(self):
        self.assertTrue(hasattr(ls, 'paths_overlap'), 'allow-root boundary check missing')
        base = self.owner / 'workspaces'
        base.mkdir()
        good = base / 'project'
        good.mkdir()
        self.assertEqual(good, ls.safe_workspace(good, self.owner, workspace_base=base, state_root=self.state))
        # Synthetic locations only: never inspect real credential stores.
        secrets = ('Library', 'Library/Keychains', 'Library/Application Support', 'Library/Cookies',
                   '.config', '.local/share/keyrings', '.gnupg', '.ssh', '.codex', '.claude',
                   '.aws', '.azure', '.kube', '.docker', '.local/share/containers', '.git-credentials')
        for name in secrets:
            with self.subTest(secret=name), self.assertRaises(ValueError):
                ls.safe_workspace(self.owner / name, self.owner, workspace_base=self.owner, state_root=self.state)
        for path in (self.owner, self.owner.parent, Path('/Library/Keychains'),
                     Path('/run/user') / str(os.getuid()), Path('/private/tmp/com.apple.launchd.fake'),
                     Path(self.root) / 'outside'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                ls.safe_workspace(path, self.owner, workspace_base=base, state_root=self.state)
        for name in ('Library', '.gnupg', '.ssh', '.local/share'):
            with self.subTest(login_root=name), self.assertRaises(ValueError):
                ls.LoginStore(self.owner / name, owner_home=self.owner)
        # U17d (S20 LOW-D, decision 501): a contained Library is ordinary project content (test_golive_s20d).
        for name in ('.gnupg', '.codex', '.ssh'):
            folder = good / name
            folder.mkdir()
            with self.subTest(contained=name), self.assertRaises(ValueError):
                ls.safe_workspace(good, self.owner, workspace_base=base, state_root=self.state)
            folder.rmdir()

    @requirements('S20-4a')
    def test_agent_socket_prefixes_are_case_insensitive(self):
        base = self.owner / 'workspaces'
        base.mkdir()
        with mock.patch.dict(os.environ):
            os.environ.pop('SSH_AUTH_SOCK', None)
            for folder in ('COM.APPLE.LAUNCHD.ABC', 'Com.Apple.Launchd.x', 'SSH-AbC123', 'Ssh-x'):
                with self.subTest(folder=folder):
                    root = base / folder
                    root.mkdir()
                    with self.assertRaises(ValueError):
                        ls.safe_workspace(root, self.owner, workspace_base=base, state_root=self.state)
                    with self.assertRaises(ValueError):
                        ls.safe_workspace(root / 'inner', self.owner, workspace_base=base, state_root=self.state)
                    inner = base / 'proj'
                    (inner / folder).mkdir(parents=True)
                    with self.assertRaises(ValueError):
                        ls.safe_workspace(inner, self.owner, workspace_base=base, state_root=self.state)

    @requirements('S20-6a')
    def test_workspace_cannot_bypass_codex_lock_with_or_without_login(self):
        lease = self.store.start(CodexAdapter(), 'primary', login=True, run=lambda p: p)
        self.addCleanup(lambda: lease.finish(gone=True))
        for workspace in (self.state, self.state.parent, lease.handle.login.path, self.state / 'login-locks'):
            for selected in (None, lease.handle.login):
                with self.subTest(workspace=workspace, login=selected is not None):
                    self.assert_refused(self.launch(self.spec(workspace=str(workspace), login=selected)), 'invalid_spec')
        with self.assertRaises(ls.LoginBusy):
            self.store.start(CodexAdapter(), 'primary', login=True, run=lambda p: None)
        self.assertFalse(self.podman.commands('create'))

    @requirements('S20-6a')
    def test_overlap_uses_device_inode_ancestry_as_well_as_realpath(self):
        self.assertTrue(hasattr(ls, 'paths_overlap'), 'device/inode overlap check missing')
        alias = Path(self.root) / 'alias'
        alias.mkdir()
        original = Path.stat
        def observed(path, *args, **kwargs):
            return original(self.state if path == alias else path, *args, **kwargs)
        with mock.patch.object(Path, 'stat', observed):
            self.assertTrue(ls.paths_overlap(alias, self.state))
            self.assertTrue(ls.paths_overlap(alias / 'nested', self.state))
        link = Path(self.root) / 'link'
        link.symlink_to(self.state)
        self.assertTrue(ls.paths_overlap(link / 'logins', self.state))

    @requirements('S20-1a')
    def test_recipe_null_wrong_image_and_forged_profile_digest_refuse(self):
        self.recipe['output_image'] = None
        result = self.launch()
        self.assert_refused(result, 'invalid_spec')
        self.assertIn('image not reviewed yet', result.message)
        self.recipe['output_image'] = 'localhost/reviewed@sha256:' + 'b' * 64
        self.assert_refused(self.launch(), 'invalid_spec')
        self.recipe['output_image'] = IMAGE
        Path(self.seccomp).write_text('{}')
        self.assert_refused(self.launch(self.spec(seccomp_sha256=hashlib.sha256(b'{}').hexdigest())), 'invalid_spec')
        self.assertFalse(self.podman.commands('create'))

    @requirements('S20-2a')
    def test_engine_consumes_exact_hashed_private_profile_copy(self):
        seen = []
        expected = Path(self.seccomp).read_bytes()
        def swap(args):
            passed = Path(next(v[8:] for v in option_values(args, '--security-opt') if v.startswith('seccomp=')))
            self.assertNotEqual(Path(self.seccomp), passed, 'engine still reads mutable source')
            Path(self.seccomp).write_text('{}')
            seen.append((passed, passed.read_bytes(), passed.stat().st_mode & 0o777, passed.parent.stat().st_mode & 0o777))
        self.podman.on_create = swap
        self.launch()
        self.assertEqual(1, len(seen))
        self.assertEqual((expected, 0o600, 0o700), seen[0][1:])
        self.assertFalse(seen[0][0].exists())

    @requirements('S20-3a')
    def test_effective_init_missing_false_and_malformed_refuse_before_gate(self):
        normal = self.podman.inspect_json
        for bad in (None, False, 'true', 1):
            def inspect(container):
                info = normal(container)
                info['HostConfig']['Init'] = bad
                return info
            with mock.patch.object(self.podman, 'inspect_json', side_effect=inspect):
                result = self.launch()
            self.assert_refused(result, 'start_check_failed')
            self.assertTrue(result.cleanup.gone)
        self.assertFalse(any(c[-2:] == ('touch', cr.GATE_FILE) for c in self.podman.calls))

    @requirements('S20-5a')
    def test_effective_environment_injection_duplicates_missing_and_malformed_refuse(self):
        normal = self.podman.inspect_json
        for extra in ('HTTPS_PROXY=http://user:secret@10.0.0.1:80', 'OPENAI_API_KEY=fake',
                      'SSH_AUTH_SOCK=/agent', 'ALL_PROXY=socks5://owner', 'HOME=/owner'):
            def inspect(container):
                info = normal(container)
                info['Config'].setdefault('Env', []).append(extra)
                return info
            with mock.patch.object(self.podman, 'inspect_json', side_effect=inspect):
                result = self.launch()
            self.assert_refused(result, 'start_check_failed')
            self.assertTrue(result.cleanup.gone)
            self.assertNotIn('user:secret', result.message)
        for env in (None, {}, ['BAD'], ['HOME=/var/cocolo-home'] * 2):
            def inspect(container):
                info = normal(container)
                info['Config']['Env'] = env
                return info
            with mock.patch.object(self.podman, 'inspect_json', side_effect=inspect):
                self.assert_refused(self.launch(), 'start_check_failed')
        self.assertFalse(any(c[-2:] == ('touch', cr.GATE_FILE) for c in self.podman.calls))
        self.assertIn('--http-proxy=false', self.podman.commands('create')[0])

    @requirements('S20-5b', 'S20-1a', 'S20-3a', 'S20-5a')
    def test_proxy_shares_reviewed_builder_and_refuses_null_before_effects(self):
        fake = FakeNetPodman()
        proxy = rn.RunNetworks(self.project, self.workspace, IMAGE, runner=fake)
        self.recipe['output_image'] = None
        result = proxy.ensure_proxy()
        self.assertIsInstance(result, cr.Refusal)
        self.assertIn('image not reviewed yet', result.message)
        self.assertEqual([], fake.calls)
        self.recipe['output_image'] = IMAGE
        self.assertTrue(hasattr(cr, 'reviewed_start_arguments'), 'common start builder missing')
        with mock.patch.object(cr, 'reviewed_start_arguments', wraps=cr.reviewed_start_arguments) as builder:
            args, _ = proxy._proxy_arguments()
            child = self.runtime.create_arguments(self.spec(), self.runtime.identity('run:a'))
        self.assertEqual(2, builder.call_count)
        for argv in (args, child):
            self.assertIn('--init', argv)
            self.assertIn('--pull=never', argv)
            self.assertIn('--http-proxy=false', argv)
            self.assertTrue(any(v.startswith('seccomp=') for v in option_values(argv, '--security-opt')))
        self.assertTrue(hasattr(cr, 'effective_start_problems'))
        self.assertTrue(cr.effective_start_problems({'HostConfig': {'Init': False}}, {}))

    @requirements('S20-3b')
    def test_bundled_profile_allows_the_signalfd_calls_podman_init_needs(self):
        profile = json.loads((Path(cr.__file__).parent / 'child-seccomp.json').read_text())
        self.assertEqual('SCMP_ACT_ERRNO', profile['defaultAction'])
        allowed = {name for rule in profile['syscalls'] if rule['action'] == 'SCMP_ACT_ALLOW' and 'args' not in rule
                   for name in rule['names']}
        self.assertLessEqual({'signalfd', 'signalfd4'}, allowed)
        self.assertEqual(hashlib.sha256((Path(cr.__file__).parent / 'child-seccomp.json').read_bytes()).hexdigest(),
                         cr.BUNDLED_SECCOMP_SHA256)

    @requirements('S9-HM4-4')
    def test_deeply_nested_tmpfs_probe_output_is_refused_plainly(self):
        deep = '[' * 1_000_000 + ']' * 1_000_000
        class DeepProbe(type(self.podman)):
            def __call__(self, args, timeout):
                result = super().__call__(args, timeout)
                if tuple(args)[:1] == ('exec',) and '/proc/self/mountinfo' in tuple(args)[-1]:
                    return cr.PodmanResult(0, deep, '')
                return result
        self.podman = DeepProbe(self.host)
        runtime = self.make_runtime()
        result = runtime.launch(self.spec(), self.record)
        self.assert_refused(result, 'start_check_failed')
        self.assertIn('tmpfs mount type and capacity could not be read', result.message)

    @requirements('S20-4b')
    def test_owner_home_uses_pwd_even_when_home_is_forged(self):
        fake_home = Path(self.root) / 'forged'
        fake_home.mkdir()
        with mock.patch.dict(os.environ, {'HOME': str(fake_home)}), mock.patch('pwd.getpwuid', return_value=SimpleNamespace(pw_dir=str(self.owner))):
            store = ls.LoginStore(Path(self.root) / 'other-state')
            self.assertEqual(self.owner, store.owner_home)

    @requirements('S20-5b', 'S20-5a', 'S20-3a')
    def test_proxy_inspect_rejects_injected_env_and_disabled_init(self):
        for field in ('env', 'init'):
            fake = FakeNetPodman()
            def runner(args, timeout):
                result = fake(args, timeout)
                if args[:2] == ['container', 'inspect'] and result.returncode == 0:
                    rows = json.loads(result.stdout)
                    if field == 'env':
                        rows[0]['Config']['Env'].append('HTTPS_PROXY=http://user:secret@10.0.0.1:80')
                    else:
                        rows[0]['HostConfig']['Init'] = False
                    return cr.PodmanResult(0, json.dumps(rows), '')
                return result
            proxy = rn.RunNetworks(self.project, self.workspace, IMAGE, runner=runner, state_root=self.state)
            result = proxy.ensure_proxy()
            self.assertIsInstance(result, cr.Refusal)
            self.assertIn(proxy.proxy_name, fake.containers)
            self.assertEqual('created', fake.containers[proxy.proxy_name]['status'])
            self.assertFalse(Path(proxy.proxy_record).exists())
            self.assertFalse([call for call in fake.calls if call[0] in ('start', 'exec', 'rm')])
            self.assertNotIn('user:secret', result.message)
            self.assertFalse(any('--check' in call for call in fake.calls))

    @requirements('S20-4a', 'S20-6a')
    def test_missing_allow_root_and_foreign_login_state_refuse(self):
        self.runtime.workspace_base = None
        self.assert_refused(self.launch(), 'invalid_spec')
        self.runtime.workspace_base = Path(self.root)
        foreign = ls.LoginStore(Path(self.root) / 'foreign-state', owner_home=self.owner)
        lease = foreign.start(CodexAdapter(), 'primary', login=True, run=lambda plan: plan)
        self.addCleanup(lambda: lease.finish(gone=True))
        self.assert_refused(self.launch(self.spec(login=lease.handle.login)), 'invalid_spec')
        self.assertFalse(self.podman.commands('create'))

    @requirements('S20-1a', 'S20-2a')
    def test_installed_recipe_matches_review_source_and_null_stays_closed(self):
        from tests.support import REPOSITORY_ROOT
        source = REPOSITORY_ROOT.parents[1] / 'images/child/recipe.json'
        bundled = Path(cr.__file__).with_name('child-image-recipe.json')
        self.assertEqual(source.read_bytes(), bundled.read_bytes())
        self.assertEqual('localhost/cocolo-child@sha256:f0d0305808ad453a79bd97714d6440f7c2fc5a3e0f85496160faa3900886073f', json.loads(bundled.read_bytes())['output_image'])
        self.recipe['output_image'] = None
        self.assert_refused(self.launch(), 'invalid_spec')
        self.assertEqual([], self.podman.calls)

    @requirements('S20-4a')
    def test_custom_provider_homes_and_agent_socket_parent_are_excluded(self):
        base = Path(self.root) / 'base'
        base.mkdir()
        secret = base / 'custom-provider'
        secret.mkdir()
        for variable, value in (('CODEX_HOME', str(secret)), ('CLAUDE_CONFIG_DIR', str(secret)),
                                ('SSH_AUTH_SOCK', str(secret / 'agent.sock')),
                                ('XDG_RUNTIME_DIR', str(secret))):
            with self.subTest(variable=variable), mock.patch.dict(os.environ, {variable: value}):
                with self.assertRaises(ValueError):
                    ls.safe_workspace(secret, self.owner, workspace_base=base, state_root=self.state)
                with self.assertRaises(ValueError):
                    ls.LoginStore(secret, owner_home=self.owner)
