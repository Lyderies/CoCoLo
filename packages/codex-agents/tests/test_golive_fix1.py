"""U9 fix1 regressions; fake engines and private session state only."""
import os
import shutil
import subprocess
import sys
import threading
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import golive_native_paths as paths
from tests.test_golive_profiles import LauncherFixture, in_image, SESSION, PROJECT
from tests.test_container_launch_journal import BRIDGE
from codex_agents import child_launch, container_launch, providers


class GuardFixTests(unittest.TestCase):
    __why_not_scenario__ = 'Audit events are injected; an isolated interpreter checks import behavior. No provider runs.'

    def setUp(self):
        self.root = paths.sessions_root(self)

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1', 'PS-PATH-1')
    def test_H1_unknown_executables_shells_wrappers_and_parse_failures_refuse(self):
        child_launch.register_runner_session(SESSION, PROJECT)
        folder = self.root.parent
        client = folder / 'codex'
        client.write_text('#!/bin/sh\nexit 0\n')
        client.chmod(0o700)
        copied, linked, hard = folder / 'git', folder / 'ps', folder / 'getconf'
        shutil.copyfile(client, copied)
        linked.symlink_to(client)
        os.link(client, hard)
        commands = [':; codex', 'command codex', 'bash -lc codex', 'codex; true', 'FOO=1 codex',
                    'cd x && codex', 'env -u VAR codex', "'unterminated"]
        events = [('os.system', (command,)) for command in commands]
        events += [('subprocess.Popen', (program, [program], None, None)) for program in
                   (str(client), str(copied), str(linked), str(hard), sys.executable, '/bin/sh', '/usr/bin/env',
                    '/usr/bin/perl', '/usr/bin/ruby', '/usr/bin/osascript', 'node', 'command', 'exec', None)]
        events += [('os.exec', (str(copied), [str(copied)], {})),
                   ('os.posix_spawn', (str(linked), [str(linked)], {}))]
        for event, args in events:
            with self.subTest(event=event, args=args), self.assertRaises(providers.NativeLaunchRefused):
                child_launch._native_spawn_guard(event, args)
        # H1 R2: git always needs the hardened plumbing permit; ps is the minimal native tool.
        ps = os.path.realpath('/bin/ps')
        self.assertIsNone(child_launch._native_spawn_guard('subprocess.Popen', (ps, [ps], None, {})))
        with self.assertRaises(providers.NativeLaunchRefused):
            child_launch._native_spawn_guard('subprocess.Popen', ('/usr/bin/git', ['/usr/bin/git'], None, {}))
        child_launch.end_runner_session(SESSION)
        for event, args in events:
            self.assertIsNone(child_launch._native_spawn_guard(event, args))

    @requirements('GL-SCOPE-1')
    def test_H3_unknown_owner_root_and_unsafe_ancestors_refuse(self):
        for root in (None, self.root.parent / 'missing-parent' / 'runner-sessions'):
            with self.subTest(root=root), mock.patch.object(child_launch, 'runner_sessions_root', return_value=root):
                self.assertIsNotNone(child_launch.runner_session_active())
        with mock.patch.object(child_launch, 'runner_sessions_root', side_effect=PermissionError('unreadable')):
            try:
                active = child_launch.runner_session_active()
            except OSError:
                self.fail('unreadable owner state must yield a plain refusal, not an exception')
            self.assertIsNotNone(active)
        os.chmod(self.root.parent, 0o777)
        try:
            self.assertIsNotNone(child_launch.runner_session_active())
        finally:
            os.chmod(self.root.parent, 0o700)
        link = self.root.parent / 'alias'
        link.symlink_to(self.root.parent, target_is_directory=True)
        with mock.patch.object(child_launch, 'runner_sessions_root', return_value=link / 'runner-sessions'):
            self.assertIsNotNone(child_launch.runner_session_active())
        with mock.patch.object(child_launch.os, 'scandir', side_effect=PermissionError('unreadable')):
            self.root.mkdir(mode=0o700)
            self.assertIsNotNone(child_launch.runner_session_active())
        self.root.rmdir()
        self.assertIsNone(child_launch.runner_session_active())

    @requirements('GL-LAUNCH-2')
    def test_L1_import_installs_a_permanent_hook(self):
        from tests.support import ORCHESTRATION_ROOT
        script = ('import sys; sys.path.insert(0, sys.argv[1]); '
                  'from codex_agents import child_launch; '
                  'assert child_launch._GUARD_INSTALLED, "import omitted the permanent hook"')
        done = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ORCHESTRATION_ROOT)],
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(0, done.returncode, done.stderr)


class SealFixTests(LauncherFixture, unittest.TestCase):
    __why_not_scenario__ = 'Real consuming boundary over a fake engine, including concurrent starts.'

    def setUp(self):
        self.root = paths.sessions_root(self)

    def start(self, launcher, seal):
        return launcher.start(BRIDGE, seal, workspace=self.workspace, run_tag='0' * 32,
                              deadline_ns=self.deadline())

    @requirements('GL-LAUNCH-2')
    def test_H2_forged_mutated_reset_and_foreign_process_seals_refuse(self):
        self.launcher()
        for kind in ('forged', 'subclass', 'mutated', 'reset', 'foreign'):
            with self.subTest(kind=kind):
                seal = container_launch._seal_launch(container_launch.PROFILE_READ_ONLY, in_image('codex'))
                if kind in ('forged', 'subclass'):
                    issued_seal = seal
                    issued_hash = hash(issued_seal)
                    class Impostor(container_launch.SealedLaunch):
                        __slots__ = ()
                        def __hash__(self):
                            return issued_hash
                        def __eq__(self, other):
                            return True
                    forged = object.__new__(Impostor if kind == 'subclass' else container_launch.SealedLaunch)
                    for name in container_launch.SealedLaunch.__slots__:
                        if name != '__weakref__':
                            object.__setattr__(forged, name, getattr(seal, name))
                    seal = forged
                elif kind == 'mutated':
                    object.__setattr__(seal, '_command', in_image('claude'))
                elif kind == 'reset':
                    container_launch._open_sealed(seal)
                    object.__setattr__(seal, '_state', {'used': False, 'lock': threading.Lock()})
                with mock.patch.object(container_launch.os, 'getpid', return_value=-1) if kind == 'foreign' else mock.patch.dict({}, {}):
                    try:
                        with self.assertRaises(container_launch.ContainerLaunchRefused):
                            container_launch._open_sealed(seal)
                    except (AttributeError, KeyError) as error:
                        self.fail(f'seal must fail with a typed refusal: {error}')
        self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-LAUNCH-2')
    def test_M1_direct_runner_seal_requires_authorization_at_consumption(self):
        self.root.mkdir(mode=0o700)
        for blockers, command in (((('closed', 'fixture'),), in_image('codex')), ((), in_image('codex')),
                                  ((), ('/host/codex',))):
            launcher = self.launcher()
            with self.subTest(blockers=blockers, command=command), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', blockers):
                seal = container_launch._seal_launch(container_launch.PROFILE_RUNNER_WRITE, command)
                with self.assertRaises(container_launch.ContainerLaunchRefused):
                    self.start(launcher, seal)
                self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_H4_existing_record_cannot_be_shared_by_interleaved_starts(self):
        launcher = self.launcher()
        entered, release = threading.Event(), threading.Event()
        results = []
        def fail_start(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(5))
            raise container_launch.ContainerLaunchRefused('invalid_spec', 'fixture start refused')
        def attempt():
            try:
                launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                                      workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(),
                                      networked=False)
            except container_launch.ContainerLaunchRefused as error:
                results.append(str(error))
        with mock.patch.object(launcher, 'start', side_effect=fail_start) as start:
            thread = threading.Thread(target=attempt)
            thread.start()
            self.assertTrue(entered.wait(5))
            try:
                # Duplicate fails immediately, before entering the first attempt's consuming boundary.
                with mock.patch.object(launcher, 'start', return_value='shared'):
                    attempt()
                self.assertEqual(1, len(results), 'duplicate runner reused the active record')
                self.assertIn('already active', results[0])
                self.assertTrue((self.root / (SESSION + '.json')).exists())
            finally:
                release.set()
                thread.join(5)
            self.assertEqual(1, start.call_count)
        self.assertFalse((self.root / (SESSION + '.json')).exists())

    @requirements('GL-STORE-6')
    def test_M3_container_identity_survives_missing_engine_file_and_environment(self):
        import cli
        from codex_agents import container_runtime
        launcher = self.launcher()
        launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                              workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(), networked=False)
        create = self.podman.commands('create')[0]
        self.assertIn('--hostname=cocolo-contained', create)
        self.assertIn('--cap-drop=ALL', create)
        self.assertIn('--security-opt=no-new-privileges', create)
        self.assertIn('--read-only', create)
        self.assertEqual((1000, 1000), container_runtime.CONTAINER_USER)
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(cli.os.path, 'exists', return_value=False), \
                mock.patch.object(cli.os, 'uname', return_value=mock.Mock(nodename='cocolo-contained')):
            self.assertTrue(cli._inside_container())
        with mock.patch.object(cli.os.path, 'exists', return_value=False), \
                mock.patch.object(cli.os, 'uname', return_value=mock.Mock(nodename='ordinary-host')):
            self.assertFalse(cli._inside_container())


class SealInventoryTests(unittest.TestCase):
    __why_not_scenario__ = 'Static scan over synthetic source; no runtime launch.'

    @requirements('GL-LAUNCH-2')
    def test_H2_static_scan_flags_seal_state_access_outside_issuer(self):
        from tests import test_golive_profiles as profiles
        folder = paths.private_folder(self)
        source = folder / 'caller.py'
        snippets = ('sealed._state["used"] = False', 'seal._command',
                    'object.__setattr__(sealed, "_state", {})',
                    'container_launch._ISSUED_SEALS.clear()',
                    'from .container_launch import _CONSUMED_SEALS')
        for snippet in snippets:
            source.write_text(snippet)
            with self.subTest(snippet=snippet), mock.patch.object(profiles, 'ORCHESTRATION_ROOT', folder):
                self.assertTrue(profiles.seal_sites(), 'seal state escaped the static inventory')
