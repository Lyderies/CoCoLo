"""S26 go-live U9 (GL-LAUNCH-1, GL-LAUNCH-2): the runner-write profile, the sealed launch and the structural native
refusal.

Nothing is switched on. The shipped gates stay; the runner-write route is driven only on a launcher built over the fake
podman (as the S26 dispatch tests do), with the gates set aside inside the test. Runner-session records live in a
private temporary folder, never in the owner's state. No provider client is ever started: process primitives are
sentinels, and the one test that really spawns uses a stand-in script named `codex` inside a temporary folder.
"""
import ast
import contextlib
import copy
from dataclasses import fields, replace
import json
import os
from pathlib import Path
import pickle
import time
import threading
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from tests import golive_native_paths as paths
from tests.s1_launch_structure import PROFILE_SINKS, SINKS
from tests.test_container_launch_journal import BRIDGE, deadline_ms, fake_launcher, write_intent
from codex_agents import child_launch, container_launch, providers
from codex_agents.adapters.codex import CodexAdapter

PACKAGE = ORCHESTRATION_ROOT / 'codex_agents'
LAUNCH_SOURCE = PACKAGE / 'container_launch.py'
SESSION = 'sess-u9-fixture'
PROJECT = 'prj_' + 'a' * 32


def in_image(provider):
    # A placeholder turn as literal prompt data: U17e's provider grammar refuses unknown options (D1210).
    return (f'/usr/local/bin/{provider}', 'fixture-turn')


class LauncherFixture:
    """A launcher over the fake podman with an admitted intent; the shipped gates are set aside only here."""

    def launcher(self, *, config=None):
        launcher = fake_launcher(self)
        # U12 reserves before creating a session record. Keep the synthetic login store
        # beneath an existing private parent, separate from the runner-session records.
        from codex_agents.login_store import LoginStore
        launcher.runtime.state_root = Path(self.workspace).parent / 'state'
        store = LoginStore(launcher.runtime.state_root)
        for provider, name in launcher.config.login_names:
            store.login(provider, name)
        if config is not None:
            launcher = container_launch.ContainerLauncher(launcher.runtime, self.journal, config)
        self.addCleanup(launcher.close)
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        token = write_intent(launcher)
        self.journal.admitted(token, BRIDGE, deadline_ms())
        self.token = token
        return launcher

    def create_args(self):
        [create] = self.podman.commands('create')
        return list(create)

    def deadline(self):
        return time.monotonic_ns() + 60_000_000_000

    def normalised(self, args, token):
        """A create command with its run's own names, deadline and workspace path replaced by placeholders."""
        name = self.journal.entry(token)['container_name']
        out = []
        for arg in args:
            arg = arg.replace(name, 'NAME').replace(token, 'TOKEN')
            if arg.startswith('--timeout='):
                arg = '--timeout'
            if arg.startswith('--security-opt=seccomp='):
                arg = 'SECCOMP'  # the runtime's per-run copy of the same reviewed profile
            if arg.startswith('--volume=') and ':/workspace:' in arg:
                arg = 'WORKSPACE:' + arg.rsplit(':', 1)[1]
            out.append(arg)
        return out


class RunnerWriteProfileTests(LauncherFixture, unittest.TestCase):
    __why_not_scenario__ = 'The real launcher and runtime build the container over an injected fake podman.'

    def setUp(self):
        paths.sessions_root(self)

    @requirements('GL-LAUNCH-1', 'S26-REFUSAL')
    def test_read_only_dispatch_still_refuses_writable_config(self):
        writable = container_launch.ContainerLaunchConfig('image', 'profile', workspace_writable=True)
        with self.assertRaises(ValueError):
            container_launch.read_only_config(writable)
        # Every read-only route refuses a writable launcher configuration before any container exists.
        base = fake_launcher(self)
        launcher = self.launcher(config=replace(base.config, workspace_writable=True))
        with self.assertRaises(container_launch.ContainerLaunchRefused) as plain:
            launcher.start(BRIDGE, ('python3', '-c', 'print(1)'), workspace=self.workspace, run_tag='0' * 32,
                           deadline_ns=self.deadline())
        self.assertEqual('invalid_spec', plain.exception.reason)
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            launcher.start_dispatch(BRIDGE, CodexAdapter(), {'prompt': 'x'}, workspace=self.workspace,
                                    run_tag='0' * 32, deadline_ns=self.deadline())
        with self.assertRaises(ValueError):
            launcher.start_provider(BRIDGE, CodexAdapter(), None, 'reader', request={'prompt': 'x'},
                                    workspace=self.workspace, networked=True, run_tag='0' * 32,
                                    deadline_ns=self.deadline())
        # Nor can the runner-write route start from a writable base: its profile is derived from the read-only one.
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                                  workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline())
        with self.assertRaises(ValueError):
            container_launch.runner_write_config(writable)
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual('intent', self.journal.entry(self.token)['state'])

    @requirements('G4C-1', 'GL-LAUNCH-1')
    def test_precreate_preparation_refusal_retires_runner_session(self):
        from codex_agents.codex_preparation import PreparationError
        launcher = self.launcher()
        # A bound preparation owner rejects this unregistered ordinary workspace.
        with mock.patch.object(container_launch, 'SETTINGS', launcher.config):
            container_launch.bind_preparation_launcher(launcher, launcher.runtime)
            with self.assertRaises(PreparationError):
                launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                    workspace=self.workspace, run_tag='0'*32, deadline_ns=self.deadline(), networked=False)
        self.assertEqual([], self.podman.commands('create'))
        self.assertFalse(child_launch.runner_session_active())

    @requirements('G4C-2', 'GL-LAUNCH-1')
    def test_precreate_fspath_typeerror_retires_runner_receipt_and_writer(self):
        launcher = self.launcher()
        class BadPath:
            def __fspath__(self):
                raise TypeError('invalid workspace')
        with self.assertRaisesRegex(TypeError, 'invalid workspace'):
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                workspace=BadPath(), run_tag='0'*32, deadline_ns=self.deadline(), networked=False)
        self.assertEqual([], self.podman.commands('create'))
        self.assertFalse(child_launch.runner_session_active())
        self.assertNotIn(self.token, launcher._bound)

    @requirements('G4C-2', 'GL-LAUNCH-1')
    def test_runner_login_io_runs_outside_map_lock(self):
        launcher = self.launcher()
        reserve = launcher._reserve_writer
        def checked(*args):
            self.assertFalse(launcher._stops_lock._is_owned())
            return reserve(*args)
        with mock.patch.object(launcher, '_reserve_writer', side_effect=checked):
            launcher.reserve_runner_writer(SESSION, 'codex')

    @requirements('G4C-2')
    def test_slow_login_reservation_does_not_block_unrelated_session(self):
        launcher = self.launcher()
        entered, release, finished = (threading.Event() for _ in range(3))
        errors, providers = [], []
        reserve = launcher._reserve_writer
        def blocked(store, provider, name):
            providers.append(provider)
            if provider == 'codex':
                entered.set()
                if not release.wait(15):
                    raise TimeoutError('reservation barrier')
            return reserve(store, provider, name)
        def reserving(session, provider):
            try:
                launcher.reserve_runner_writer(session, provider)
            except BaseException as error:
                errors.append(error)
            finally:
                if provider == 'claude':
                    finished.set()
        with mock.patch.object(launcher, '_reserve_writer', side_effect=blocked):
            first = threading.Thread(target=reserving, args=(SESSION, 'codex'))
            second = threading.Thread(target=reserving, args=(SESSION + '-other', 'claude'))
            first.start()
            self.assertTrue(entered.wait(5))
            second.start()
            try:
                self.assertTrue(finished.wait(5), 'unrelated session waited on login I/O')
                self.assertIn('claude', providers)
            finally:
                release.set()
                first.join(10)
                second.join(10)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual([], errors)

    @requirements('G4C-2', 'GL-ID-1')
    def test_before_identity_read_runs_outside_map_lock(self):
        from types import SimpleNamespace
        launcher = self.launcher()
        selected = launcher.reserve_runner_writer(SESSION, 'codex')
        fingerprint = 'a'*64
        def checked(*args):
            self.assertFalse(launcher._stops_lock._is_owned())
            return fingerprint
        store = SimpleNamespace(bound_identity=checked)
        launcher._admissions['fixture'] = container_launch._Admission(store, selected, fingerprint)
        launcher.bind_observation('fixture', fingerprint)
        self.assertEqual(fingerprint, launcher._admissions['fixture'].observed)

    @requirements('G4C-2', 'GL-ID-1')
    def test_restore_identity_journal_read_runs_outside_map_lock(self):
        launcher = self.launcher()
        def checked(*args):
            self.assertFalse(launcher._stops_lock._is_owned())
            return None
        with mock.patch.object(launcher.journal, 'entry', side_effect=checked):
            self.assertIsNone(launcher.restore_observation(self.token))

    @requirements('G4C-2', 'GL-ID-1')
    def test_after_identity_journal_consumption_runs_outside_map_lock(self):
        from types import SimpleNamespace
        launcher = self.launcher()
        fingerprint = 'a'*64
        selected = SimpleNamespace(provider='codex', name='fixture')
        store = SimpleNamespace(bound_identity=lambda *args: fingerprint)
        started = container_launch.StartedContainer(self.token, 'fixture-container', '', '')
        launcher._bound[self.token] = (store, selected, fingerprint, started.name)
        def checked(*args):
            self.assertFalse(launcher._stops_lock._is_owned())
        with mock.patch.object(launcher.journal, 'consume_identity_observation', side_effect=checked), \
                mock.patch.object(launcher.journal, 'identity_admitted'):
            self.assertEqual('admitted', launcher.observe_after(started, fingerprint).outcome)

    @requirements('G4C-2', 'GL-LAUNCH-1')
    def test_persistent_journal_read_failure_finishes_runner_writer(self):
        launcher = self.launcher()
        selected = launcher.reserve_runner_writer(SESSION, 'codex')
        with mock.patch.object(selected.writer, 'finish', wraps=selected.writer.finish) as finish, \
                mock.patch.object(launcher.journal, 'container_entry', side_effect=OSError('journal unreadable')):
            with self.assertRaisesRegex(OSError, 'journal unreadable'):
                launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                    workspace=self.workspace, run_tag='0'*32, deadline_ns=self.deadline(), networked=False)
            finish.assert_called_once_with(gone=True)
        self.assertFalse(child_launch.runner_session_active())
        self.assertNotIn(SESSION, launcher._runner_starting)

    @requirements('G4C-2', 'GL-LAUNCH-1')
    def test_postclaim_argument_failure_removes_only_matching_runner_lease(self):
        launcher = self.launcher()
        selected = launcher.reserve_runner_writer(SESSION, 'codex')
        other = object()
        launcher.runtime._login_leases['unrelated'] = other
        with mock.patch.object(launcher.runtime, 'create_arguments', side_effect=ValueError('arguments changed')), \
                mock.patch.object(selected.writer, 'finish', wraps=selected.writer.finish) as finish:
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                    workspace=self.workspace, run_tag='0'*32, deadline_ns=self.deadline(), networked=False)
            finish.assert_called_once_with(gone=True)
        self.assertEqual({'unrelated': other}, launcher.runtime._login_leases)
        self.assertFalse(child_launch.runner_session_active())
        self.assertNotIn(self.token, launcher._create_attempts)
        self.assertNotIn(self.token, launcher._bound)

    @requirements('G4C-1', 'GL-LAUNCH-1')
    def test_postcreate_preparation_error_keeps_runner_session_and_writer(self):
        from codex_agents.codex_preparation import PreparationError
        launcher = self.launcher()
        launch = launcher.runtime.launch
        def uncertain(*args):
            result = launch(*args)
            self.assertNotIsInstance(result, container_launch.Refusal)
            raise PreparationError('preparation_not_authorized')
        with mock.patch.object(launcher.runtime, 'launch', side_effect=uncertain):
            with self.assertRaises(PreparationError):
                launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                    workspace=self.workspace, run_tag='0'*32, deadline_ns=self.deadline(), networked=False)
        self.assertEqual(1, len(self.podman.commands('create')))
        self.assertTrue(child_launch.runner_session_active())
        self.assertIn(self.token, launcher._bound)
        selected = launcher._bound[self.token][1]
        self.assertIsNotNone(selected.writer._container)

    @requirements('GL-LAUNCH-1')
    def test_runner_write_profile_is_the_only_writable_route(self):
        base = container_launch.ContainerLaunchConfig('image', 'profile')
        derived = container_launch.runner_write_config(base)
        # Everything but the workspace matches the read-only profile.
        self.assertTrue(derived.workspace_writable)
        self.assertEqual({field.name: getattr(base, field.name) for field in fields(base)
                          if field.name != 'workspace_writable'},
                         {field.name: getattr(derived, field.name) for field in fields(derived)
                          if field.name != 'workspace_writable'})
        # U11 also labels runner custody explicitly; all other profile differences remain exact.
        launcher = self.launcher()
        launcher.start(BRIDGE, in_image('codex'), workspace=self.workspace, run_tag='0' * 32,
                       deadline_ns=self.deadline())
        second, other = write_intent(launcher), 'brg_' + 'e' * 32
        self.journal.admitted(second, other, deadline_ms())
        launcher.start_runner(other, SESSION, provider='codex', command=in_image('codex'), workspace=self.workspace,
                              run_tag='0' * 32, deadline_ns=self.deadline(), networked=False)
        read_args, write_args = (self.normalised(args, token)
                                 for args, token in zip(self.podman.commands('create'), (self.token, second)))
        self.assertEqual(len(read_args) + 1, len(write_args), (read_args, write_args))
        self.assertEqual(['--env=%s=1' % child_launch.CHILD_SESSION_MARKER,
                          '--label=cocolo.kind=runner', 'WORKSPACE:rw'],
                         sorted(set(write_args) - set(read_args)))
        self.assertEqual(['--label=cocolo.kind=run', 'WORKSPACE:ro'], sorted(set(read_args) - set(write_args)))
        # Statically, the writable workspace is reachable only through the runner-write profile.
        self.assertEqual([('container_launch.py', 'runner_write_config', 'workspace_writable=True'),
                          ('container_launch.py', 'ContainerLauncher.start', 'workspace_writable=profile.workspace_writable')],
                         writable_spec_sites())
        self.assertEqual([('container_launch.py', 'ContainerLauncher.start_runner')],
                         [site[:2] for site in seal_sites() if site[2] == 'seal-runner-write'])


def scopes(tree):
    """{id(node): dotted enclosing scope} for every node of `tree`."""
    found = {}

    def walk(node, scope):
        for child in ast.iter_child_nodes(node):
            found[id(child)] = scope
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = child.name if not scope else scope + '.' + child.name
            walk(child, inner)
    walk(tree, '')
    return found


def writable_spec_sites():
    """Every keyword `workspace_writable=` whose value is not the constant False, in the whole orchestration tree."""
    hits = []
    for path in sorted(ORCHESTRATION_ROOT.rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        scope = scopes(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == 'workspace_writable' and not (
                    isinstance(node.value, ast.Constant) and node.value.value is False):
                hits.append((str(path.relative_to(PACKAGE)) if path.is_relative_to(PACKAGE) else path.name,
                             scope.get(id(node), ''), ast.unparse(node)))
    return hits


SEAL_PRIVATE_NAMES = {'_LAUNCH_SEAL', '_seal_launch', '_open_sealed', '_seal_values', 'SealedLaunch',
                      '_ISSUED_SEALS', '_CONSUMED_SEALS', '_RUNNER_AUTHORIZATIONS', '_SEAL_LOCK'}
SEAL_FIELDS = {'profile', 'provider', '_state', '_command', '_login', '_stdin_data'}


def seal_sites():
    """Every use of the sealed-launch internals in the orchestration tree: (file, scope, form)."""
    hits = []
    for path in sorted(ORCHESTRATION_ROOT.rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        scope = scopes(tree)
        relative = str(path.relative_to(PACKAGE)) if path.is_relative_to(PACKAGE) else path.name
        aliases = {'seal', 'sealed'}
        # Include aliases and function parameters annotated as SealedLaunch.
        for node in ast.walk(tree):
            if isinstance(node, ast.arg) and 'SealedLaunch' in ast.unparse(node.annotation or ast.Constant(None)):
                aliases.add(node.arg)
        for _ in range(len(tree.body) + 1):
            before = len(aliases)
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and (isinstance(node.value, ast.Name) and node.value.id in aliases
                        or isinstance(node.value, ast.Call) and getattr(node.value.func, 'id', None) == '_seal_launch'):
                    aliases.update(target.id for target in node.targets if isinstance(target, ast.Name))
            if len(aliases) == before:
                break
        for node in ast.walk(tree):
            if relative != 'container_launch.py':
                if (isinstance(node, ast.Attribute) and node.attr in SEAL_FIELDS
                        and any(isinstance(part, ast.Name) and part.id in aliases for part in ast.walk(node.value))):
                    hits.append((relative, scope.get(id(node), ''), 'state-access'))
                if (isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', None))
                        in {'getattr', 'setattr', 'delattr', '__getattribute__', '__setattr__', '__delattr__'}
                        and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in aliases):
                    hits.append((relative, scope.get(id(node), ''), 'state-access'))
            if isinstance(node, ast.Call):
                callee = getattr(node.func, 'id', getattr(node.func, 'attr', None))
                if callee == '_seal_launch':
                    profile = node.args[0] if node.args else None
                    form = 'seal-runner-write' if getattr(profile, 'id', None) == 'PROFILE_RUNNER_WRITE' else 'seal'
                    hits.append((relative, scope.get(id(node), ''), form))
                elif callee in ('_open_sealed', 'SealedLaunch'):
                    hits.append((relative, scope.get(id(node), ''), callee))
            elif isinstance(node, (ast.Name, ast.Attribute)) and getattr(node, 'id', getattr(node, 'attr', None)) in SEAL_PRIVATE_NAMES and relative != 'container_launch.py':
                hits.append((relative, scope.get(id(node), ''), 'reference'))
            elif isinstance(node, ast.alias) and node.name in SEAL_PRIVATE_NAMES and \
                    relative != 'container_launch.py':
                hits.append((relative, scope.get(id(node), ''), 'import'))
    return sorted(hits)


class RunnerWriteMountPlanTests(LauncherFixture, unittest.TestCase):
    __why_not_scenario__ = 'H-N09: the real launcher and runtime over an injected fake podman; gates set aside here.'

    def setUp(self):
        paths.sessions_root(self)

    @requirements('GL-LAUNCH-1', 'GL-CON-1')
    def test_every_write_launch_validates_the_separate_runner_write_mount_plan_first(self):
        launcher = self.launcher()
        # A refused plan starts nothing.
        with mock.patch.object(container_launch, 'validate_runner_write_plan', side_effect=ValueError('refused')), \
                self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                                  workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(),
                                  networked=False)
        self.assertEqual('invalid_spec', caught.exception.reason)
        self.assertIn('runner-write mount plan', str(caught.exception))
        self.assertEqual([], self.podman.commands('create'))
        # An accepted plan is checked for this very write launch, with only /workspace writable.
        validate = container_launch.validate_runner_write_plan
        seen = []

        def spy(plan, runtime, spec):
            seen.append((plan, spec.workspace_writable))
            return validate(plan, runtime, spec)

        second, other = write_intent(launcher), 'brg_' + 'e' * 32
        self.journal.admitted(second, other, deadline_ms())
        with mock.patch.object(container_launch, 'validate_runner_write_plan', side_effect=spy):
            launcher.start_runner(other, SESSION + '-2', provider='codex', command=in_image('codex'),
                                  workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(),
                                  networked=False)
        [(plan, writable)] = seen
        self.assertTrue(writable)
        self.assertEqual([target for _, target, rw in plan.mounts if rw], ['/workspace'])
        self.assertEqual(1, len(self.podman.commands('create')))
        # Read-only launches never build or need the write plan.
        third, again = write_intent(launcher), 'brg_' + 'f' * 32
        self.journal.admitted(third, again, deadline_ms())
        with mock.patch.object(container_launch, 'validate_runner_write_plan',
                               side_effect=AssertionError('read-only launches need no write plan')):
            launcher.start(again, in_image('codex'), workspace=self.workspace, run_tag='0' * 32,
                           deadline_ns=self.deadline())

    @requirements('GL-LAUNCH-1', 'GL-CON-1')
    def test_a_networked_write_launch_validates_the_plan_before_its_network_or_container(self):
        launcher = self.launcher()
        seen = []

        def refuse(plan, runtime, spec):
            seen.append((plan.workspace, spec.workspace_writable, [t for _, t, rw in plan.mounts if rw]))
            raise ValueError('refused')

        with mock.patch.object(container_launch, 'validate_runner_write_plan', side_effect=refuse), \
                mock.patch.object(launcher, 'networks_for',
                                  side_effect=AssertionError('no network before the plan is valid')), \
                self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                                  workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(),
                                  networked=True)
        self.assertEqual('invalid_spec', caught.exception.reason)
        self.assertIn('runner-write mount plan', str(caught.exception))
        self.assertEqual([(os.path.realpath(self.workspace), True, ['/workspace'])], seen)
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual([], self.podman.commands('network'))


class ProtectedRootsLauncherTests(LauncherFixture, unittest.TestCase):
    """H-N09 fix round 2 (B1): with the host's private scratch unknown, every launcher path that reaches
    `protected_roots` refuses plainly before any container or network exists, never a crash and never a start."""
    __why_not_scenario__ = 'H-N09: the real launcher and runtime over an injected fake podman; gates set aside here.'

    def setUp(self):
        paths.sessions_root(self)

    @requirements('GL-LAUNCH-1', 'GL-CON-1', 'GL-CON-10', 'GL-STORE-1')
    def test_every_launcher_caller_refuses_plainly_when_the_private_scratch_is_unknown(self):
        launcher = self.launcher()
        self.enterContext(mock.patch('codex_agents.host_paths.host_scratch_base', return_value=None))
        # Runner-write (validate_runner_write_plan): refused before its network or container.
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                                  workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(),
                                  networked=True)
        self.assertEqual('invalid_spec', caught.exception.reason)
        self.assertIn('runner-write mount plan', str(caught.exception))
        # A networked read-only start (networks_for -> networks_for_runtime -> egress_paths): refused plainly.
        token, bridge = write_intent(launcher), 'brg_' + 'e' * 32
        self.journal.admitted(token, bridge, deadline_ms())
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            launcher.start(bridge, in_image('codex'), workspace=self.workspace, run_tag='0' * 32,
                           deadline_ns=self.deadline(), provider='codex')
        self.assertEqual('invalid_spec', caught.exception.reason)
        self.assertIn('run network', str(caught.exception))
        self.assertFalse(caught.exception.may_exist)
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual([], self.podman.commands('network'))
        # A start without a network (the runtime's pre-start read-back, `_child_mount_guard`): refused, never started.
        token, bridge = write_intent(launcher), 'brg_' + 'f' * 32
        self.journal.admitted(token, bridge, deadline_ms())
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            launcher.start(bridge, in_image('codex'), workspace=self.workspace, run_tag='0' * 32,
                           deadline_ns=self.deadline())
        self.assertEqual('start_check_failed', caught.exception.reason)
        self.assertEqual([], self.podman.commands('start'))
        # The release of a reconstructed run's network (`_release_network`): refused, custody retained, never an exception.
        egress = Path(launcher.runtime.state_root) / 'projects' / launcher.runtime.project_id / 'egress'
        egress.mkdir(parents=True, exist_ok=True)
        self.assertIs(False, launcher._release_network('lnc_' + '9' * 32, launcher.runtime))


class SealedLaunchTests(LauncherFixture, unittest.TestCase):
    __why_not_scenario__ = 'The sealed launch is exercised on the real launcher over an injected fake podman.'

    def setUp(self):
        paths.sessions_root(self)

    @requirements('GL-LAUNCH-2')
    def test_a_sealed_launch_is_made_only_by_the_launch_module_and_consumed_once_by_start(self):
        with self.assertRaises(TypeError):
            container_launch.SealedLaunch(object(), profile=container_launch.PROFILE_READ_ONLY, provider=None,
                                          command=in_image('codex'), login=None, stdin_data=None)
        sealed = container_launch._seal_launch(container_launch.PROFILE_READ_ONLY, in_image('codex'))
        for duplicate in (copy.copy, copy.deepcopy, pickle.dumps):
            with self.assertRaises(TypeError):
                duplicate(sealed)
        with self.assertRaises(AttributeError):
            sealed.profile = container_launch.PROFILE_RUNNER_WRITE
        launcher = self.launcher()
        launcher.start(BRIDGE, sealed, workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline())
        self.assertEqual(1, len(self.podman.commands('create')))
        token = write_intent(launcher)
        self.journal.admitted(token, 'brg_' + 'e' * 32, deadline_ms())
        with self.assertRaises(container_launch.ContainerLaunchRefused) as again:
            launcher.start('brg_' + 'e' * 32, sealed, workspace=self.workspace, run_tag='0' * 32,
                           deadline_ns=self.deadline())
        self.assertEqual('invalid_spec', again.exception.reason)
        self.assertIn('already used', str(again.exception))
        self.assertEqual(1, len(self.podman.commands('create')))
        # A sealed launch carries its own login, input and provider: none may be supplied beside it.
        other = container_launch._seal_launch(container_launch.PROFILE_READ_ONLY, in_image('codex'))
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            launcher.start('brg_' + 'e' * 32, other, workspace=self.workspace, run_tag='0' * 32,
                           deadline_ns=self.deadline(), stdin_data=b'x')
        # Statically: only the launch module makes, opens or names a seal; only ContainerLauncher.start opens one.
        self.assertEqual([('container_launch.py', 'ContainerLauncher.start', '_open_sealed'),
                          ('container_launch.py', 'ContainerLauncher.start', 'seal'),
                          ('container_launch.py', 'ContainerLauncher.start_runner', 'seal-runner-write'),
                          ('container_launch.py', '_seal_launch', 'SealedLaunch')], seal_sites())

    @requirements('GL-LAUNCH-2')
    def test_the_runner_write_route_stays_closed_while_any_activation_gate_is_open(self):
        launcher = self.launcher()
        with mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', (('runner_write_profile', 'open'),)):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as refused:
                launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                                      workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline())
        self.assertIn('runner', str(refused.exception))
        self.assertEqual([], self.podman.commands('create'))
        self.assertIsNone(child_launch.runner_session_active())
        # The contained orchestrator's command is the in-image client, never a host path.
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            launcher.start_runner(BRIDGE, SESSION, provider='codex', command=('/opt/homebrew/bin/codex', 'x'),
                                  workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline())
        self.assertEqual([], self.podman.commands('create'))
        self.assertIsNone(child_launch.runner_session_active())


class NativeRefusalTests(unittest.TestCase):
    __why_not_scenario__ = 'Each host sink runs its real function with every process factory replaced by a sentinel.'

    def setUp(self):
        self.root = paths.sessions_root(self)

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_no_provider_executable_is_spawned_on_host_on_any_path(self):
        # Every reviewed host provider spawn has a driver here; a new sink fails until it is gated and listed.
        self.assertEqual(sorted(PROFILE_SINKS), sorted(paths.SINK_PATHS))
        child_launch.register_runner_session(SESSION, PROJECT)
        for sink, (path, provider) in sorted(paths.SINK_PATHS.items()):
            with self.subTest(sink=sink, path=path), contextlib.ExitStack() as stack:
                sentinels = paths.process_sentinels(stack)
                popen = paths.Sentinel('popen argument')
                refusal = paths.refusal_of(sink, paths.drivers(self, popen)[sink])
                self.assertEqual([], popen.calls)
                self.assertEqual({}, {name: s.calls for name, s in sentinels.items() if s.calls})
                text = str(refusal)
                self.assertIn('runner session', text)
                self.assertIn('not a failed start', text)
                if isinstance(refusal, providers.NativeLaunchRefused):
                    self.assertEqual((path, provider), (refusal.path, refusal.provider))
                    self.assertEqual(child_launch.NATIVE_REFUSAL_REASON, refusal.refusal)
        # The refused Codex gate session is closed: the refusal is terminal.
        self.assertEqual([True], self.codex_gate.closed_calls)

    @requirements('GL-LAUNCH-2')
    def test_every_host_sink_checks_the_runner_session_before_it_can_start_a_process(self):
        for sink in sorted(PROFILE_SINKS):
            with self.subTest(sink=sink):
                path, qualified = sink.split(':')
                tree = ast.parse((PACKAGE / path).read_text(encoding='utf-8'))
                function = find_function(tree, qualified)
                gate = [node.lineno for node in ast.walk(function) if isinstance(node, ast.Call)
                        and getattr(node.func, 'id', getattr(node.func, 'attr', None)) in ('refuse_native',
                                                                                             'native_refusal')]
                spawns = [node.lineno for node in ast.walk(function) if isinstance(node, ast.Call)
                          and (getattr(node.func, 'id', getattr(node.func, 'attr', None)) in SINKS | {'run'}
                               or isinstance(node.func, ast.BoolOp))]
                self.assertTrue(gate, f'{sink} never asks whether a runner session exists')
                self.assertTrue(spawns, f'{sink} has no process sink (inventory drifted)')
                self.assertLess(min(gate), min(spawns), f'{sink} can start a process before the check')

    @requirements('GL-LAUNCH-2')
    def test_the_refusal_is_its_own_plain_reason_and_never_a_failed_start(self):
        self.assertIsNone(child_launch.native_refusal('codex', 'bridge'))
        child_launch.register_runner_session(SESSION, PROJECT)
        message = child_launch.native_refusal('codex', 'bridge')
        self.assertIn('runner session', message)
        self.assertIn('not a failed start', message)
        self.assertNotIn('_', message.split('(')[0])  # plain words before the recorded session's name
        with self.assertRaises(providers.NativeLaunchRefused) as raised:
            child_launch.refuse_native('codex', 'bridge')
        refused = raised.exception
        self.assertFalse(refused.counts_as_failed_start)
        self.assertEqual('runner_session_contained_only', refused.refusal)
        # Every observation consumer reads it as an unavailable client here, never as a failed reading.
        self.assertIsInstance(refused, providers.ObservationError)
        self.assertEqual('client_unavailable', providers.observation_failure_reason(refused))
        self.assertEqual(message, str(refused))
        with self.assertRaises(ValueError):
            child_launch.native_refusal('codex', 'somewhere-else')
        # Ending the session lets native children run again.
        child_launch.end_runner_session(SESSION)
        self.assertIsNone(child_launch.native_refusal('codex', 'bridge'))

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_unreadable_or_unsafe_session_records_refuse_and_missing_records_do_not(self):
        self.assertIsNone(child_launch.runner_session_active())  # no folder: no session (native as today)
        self.root.mkdir(mode=0o700)
        self.assertIsNone(child_launch.runner_session_active())  # empty folder: no session
        os.chmod(self.root, 0o755)
        self.assertIsNotNone(child_launch.runner_session_active())  # not private: fail closed
        os.chmod(self.root, 0o700)
        (self.root / 'stray').write_text('')
        self.assertIsNotNone(child_launch.runner_session_active())  # anything recorded: refuse
        (self.root / 'stray').unlink()
        self.root.rmdir()
        self.root.write_text('')
        self.assertIsNotNone(child_launch.runner_session_active())  # not a folder: fail closed
        self.root.unlink()
        for bad in ('', '../x', '.hidden', 'a/b', 'x' * 65, 'sp ace'):
            with self.subTest(session=bad), self.assertRaises(ValueError):
                child_launch.register_runner_session(bad, PROJECT)
        self.assertTrue(child_launch.register_runner_session(SESSION, PROJECT))
        self.assertFalse(child_launch.register_runner_session(SESSION, PROJECT))  # already recorded
        record = self.root / (SESSION + '.json')
        self.assertEqual(0o600, record.stat().st_mode & 0o777)
        self.assertEqual(0o700, self.root.stat().st_mode & 0o777)
        self.assertEqual({'session': SESSION, 'project': PROJECT}, {k: v for k, v in json.loads(
            record.read_text()).items() if k in ('session', 'project')})
        child_launch.end_runner_session(SESSION)
        child_launch.end_runner_session(SESSION)  # idempotent
        self.assertIsNone(child_launch.runner_session_active())


def find_function(tree, qualified):
    parts = qualified.split('.')
    nodes = tree.body
    found = None
    for part in parts:
        found = next(node for node in nodes if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name == part)
        nodes = found.body
    return found


if __name__ == '__main__':
    unittest.main()
