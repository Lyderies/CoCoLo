"""Stage C: protected provenance and real helper bodies against project sentinels."""
import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import tests.support  # noqa: F401
from tests import test_dupd1_service_launch as service_fixture
from codex_agents import installed_helpers
from test_framework import requirements


@requirements('GL-STORE-12', 'GL-STORE-13',
              why_not_scenario='Real protected-copy bodies; service spawns recorded, no socket or engine.')
class ProtectedHelperTests(unittest.TestCase):
    __why_not_scenario__ = 'Real protected copies and subprocess bodies; service spawning is recorded separately, with no sockets or engine.'

    def setUp(self):
        self.fixture = service_fixture.ServiceLaunchTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.project = self.fixture.installed()
        self.copy = self.fixture.protected(self.project)
        self.runtime = self.copy / '.codex/orchestration'
        self.enterContext(self.fixture.located())
        self.enterContext(mock.patch.object(installed_helpers, 'RUNTIME_ROOT', self.runtime))
        self.sentinel = self.fixture.base / 'EXECUTED'
        script = 'from pathlib import Path\nPath(' + repr(str(self.sentinel)) + ').touch()\nraise SystemExit(91)\n'
        for relative in ('sitecustomize.py', 'usercustomize.py', 'cli.py', 'project_host.py',
                         'collector_host.py', 'bytecode_runtime.py', 'children_check.py',
                         'codex_agents/__init__.py', 'codex_agents/container_runtime.py',
                         'codex_agents/signature_process.py', 'codex_agents/process_tree.py'):
            path = self.project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(script)
        self.environment = {**os.environ, 'PATH': str(self.project), 'PYTHONPATH': str(self.project),
                            'PYTHONHOME': str(self.project)}

    def selected(self, name):
        select = getattr(installed_helpers, 'protected_helper', None)
        self.assertTrue(callable(select), 'protected helper selection must verify and pin the full runtime')
        return select(name, self.project)

    def run_body(self, command, expected=0):
        done = subprocess.run(command, cwd=self.project, env=self.environment,
                              capture_output=True, timeout=15)
        self.assertEqual(expected, done.returncode, done.stderr.decode(errors='replace'))
        self.assertFalse(self.sentinel.exists(), 'project sentinel executed/imported')
        return done

    def python(self, code, *arguments):
        return [sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                '-c', code, str(self.runtime), *map(str, arguments)]

    def test_protected_helpers_verify_transitive_files_and_hold_pin(self):
        from codex_agents import host_commands
        names = ('cli.py', 'collector_host.py', 'project_host.py',
                 'codex_agents/signature_process.py', 'codex_agents/process_tree.py')
        for name in names:
            with self.subTest(helper=name), self.selected(name) as helper:
                self.assertEqual(self.runtime / name, helper)
                container = host_commands._copy_container(self.copy)
                try:
                    self.assertIsNone(host_commands._lock_copy(container, self.copy.name, exclusive=True))
                finally:
                    os.close(container)
        transitive = self.runtime / 'codex_agents/container_runtime.py'
        transitive.write_text(transitive.read_text() + '\n# tamper\n')
        for name in names:
            with self.subTest(tampered=name), self.assertRaises((OSError, ValueError, host_commands.HostCommandError)):
                with self.selected(name):
                    self.fail('tampered transitive runtime accepted')

    def test_signature_launch_selects_protected_runtime(self):
        from codex_agents import signature_execution as execution
        context = SimpleNamespace(sample=lambda: None, scratch=self.fixture.base,
                                  limits=SimpleNamespace(max_rows=1, max_field_bytes=100))
        def stop(factory, command, options):
            self.assertIn(str(self.runtime), command, 'signature must use the protected runtime')
            raise OSError('stop before spawn')
        with mock.patch.object(execution, 'create_child', side_effect=stop):
            with self.assertRaisesRegex(OSError, 'stop before spawn'):
                try:
                    execution._exchange(context, b'P')
                finally:
                    pin = getattr(context, 'runtime_pin', None)
                    if pin is not None:
                        pin.__exit__(None, None, None)

    def test_collector_launch_ignores_caller_entry(self):
        from codex_agents import collector_runtime as collector
        def stop(command, **options):
            self.assertEqual(str(self.runtime / 'cli.py'), command[6], 'collector must use protected CLI')
            raise OSError('stop before spawn')
        with mock.patch.object(collector, 'require_authorized_collector_runtime'), \
                mock.patch.object(collector.CollectorClient, 'health', side_effect=collector.CollectorError('offline')), \
                mock.patch.object(collector.subprocess, 'Popen', side_effect=stop):
            with self.assertRaisesRegex(OSError, 'stop before spawn'):
                collector._start_collector_locked(self.fixture.state, self.project / 'cli.py',
                                                  project_root=self.project, timeout=0)

    def test_container_watchdog_selects_protected_runtime(self):
        from codex_agents import bridge
        owner = bridge._WatchdogOwner()
        def stop(command, **options):
            self.assertEqual(str(self.runtime / 'codex_agents/process_tree.py'), command[6],
                             'container watchdog must use the protected runtime')
            raise OSError('stop before spawn')
        with mock.patch.object(bridge.subprocess, 'Popen', side_effect=stop):
            with self.assertRaises(bridge._Abort):
                owner.start(123, 'birth', 1.0, container={
                    'argument': json.dumps({'project': 'prj_fixture'}), 'environment': {}})

    def test_children_check_real_body_ignores_project_sentinels(self):
        with self.selected('cli.py'):
            code = ('import sys,json; from pathlib import Path; sys.path.insert(0,sys.argv[1]); import cli; '
                    'print(json.dumps(cli._update_check_report(Path(sys.argv[2]),Path(sys.argv[3]))))')
            done = self.run_body(self.python(code, self.fixture.state.root, self.project))
            self.assertFalse(json.loads(done.stdout)['children_running'])

    def test_review_cli_real_body_ignores_project_sentinels(self):
        with self.selected('cli.py') as helper:
            self.run_body([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null', str(helper), '--help'])

    def test_collector_real_body_ignores_project_sentinels(self):
        with self.selected('collector_host.py'):
            code = ('import sys; sys.path.insert(0,sys.argv[1]); '
                    'import collector_host; collector_host.main(["--help"])')
            self.run_body(self.python(code))

    def test_project_host_real_body_ignores_project_sentinels(self):
        with self.selected('project_host.py'):
            code = ('import sys; sys.path.insert(0,sys.argv[1]); '
                    'import project_host; project_host.main(["--help"])')
            self.run_body(self.python(code))

    def test_signature_real_body_ignores_project_sentinels(self):
        from codex_agents.signature_execution import _BOOTSTRAP
        with self.selected('codex_agents/signature_process.py'):
            self.run_body(self.python(_BOOTSTRAP, 'invalid'), expected=2)

    def test_container_watcher_real_body_ignores_project_sentinels(self):
        config = dict(project='prj_fixture', prefix='test-', podman='/nonexistent/podman',
                      name='test-' + 'a' * 32, grace=0, cgroup=None, parent=123,
                      run='sentinel', record=None, **{'global': []})
        with self.selected('codex_agents/process_tree.py'):
            code = ('import sys; sys.path.insert(0,sys.argv[1]); '
                    'from codex_agents.process_tree import container_watcher; '
                    'print(type(container_watcher(sys.argv[2])).__name__)')
            done = self.run_body(self.python(code, json.dumps(config)))
            self.assertEqual(b'_ContainerWatch\n', done.stdout)

    def test_attach_shell_real_body_ignores_project_sentinels(self):
        from codex_agents.container_runtime import _ATTACH_SCRIPT
        fake = self.fixture.base / 'trusted-engine'
        fake.write_text('#!/bin/sh\ncase "$1" in logs) exit 0;; wait) echo 0;; *) exit 93;; esac\n')
        fake.chmod(0o700)
        self.run_body(['/bin/sh', '-c', _ATTACH_SCRIPT, 'cocolo-attach', str(fake), 'fixture'])

    def test_guard_real_body_ignores_project_sentinels(self):
        # Exercise the actual guard and its bounded cleanup in a separate isolated interpreter.
        with self.selected('codex_agents/process_tree.py'):
            code = ('import sys; sys.path.insert(0,sys.argv[1]); '
                    'from codex_agents.container_runtime import run_guarded; '
                    'r=run_guarded(["/bin/echo","guard-body"],timeout=3); '
                    'assert r.returncode == 0, r; print(r.stdout,end="")')
            done = self.run_body(self.python(code))
            self.assertEqual(b'guard-body\n', done.stdout)

    def test_project_starter_verifies_recorded_copy_before_spawn(self):
        from codex_agents import host_commands, project_start
        manifest = json.loads((self.runtime / 'install-manifest.json').read_text())
        claim = SimpleNamespace(copy=str(self.copy), root=str(self.project), digest=self.copy.name,
                                bytecode_digest=manifest['bytecode_digest'])
        starter = object.__new__(project_start.ProjectStarter)
        starter._pre_start = lambda claim: None
        starter._settle = mock.Mock()
        def spawned(claim, entry):
            self.assertEqual(self.runtime / 'project_host.py', entry)
            container = host_commands._copy_container(self.copy)
            try:
                self.assertIsNone(host_commands._lock_copy(container, self.copy.name, exclusive=True))
            finally:
                os.close(container)
            return ('failed', 'fixture-ended', None)
        starter._spawn = mock.Mock(side_effect=spawned)
        starter._attempt(claim)
        starter._spawn.assert_called_once()
        starter._spawn.reset_mock()
        helper = self.runtime / 'project_host.py'
        helper.write_text(helper.read_text() + '\n# tamper\n')
        starter._attempt(claim)
        starter._spawn.assert_not_called()
        starter._settle.assert_called_with(claim, 'install_changed')

    def test_watchdog_real_body_ignores_project_sentinels(self):
        with self.selected('codex_agents/process_tree.py') as helper:
            self.run_body([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                           str(helper), '2147483647', 'no-such-birth', '0.0'])


    def test_fixture_bootstrap_pins_process_tree(self):
        import subprocess
        import sys
        from tests import helper_pins
        self.assertTrue(hasattr(helper_pins, 'helper_bootstrap'), 'detached bridge fixtures need literal helper pins')
        code = helper_pins.helper_bootstrap() + (
            "\nfrom codex_agents import installed_helpers\n"
            "with installed_helpers.protected_helper('codex_agents/process_tree.py') as helper:\n"
            " assert helper == installed_helpers.RUNTIME_ROOT / 'codex_agents/process_tree.py'\n"
            " from codex_agents import host_commands\n"
            " assert host_commands.bound_project_root(installed_helpers.RUNTIME_ROOT) is not None\n"
            " print('verified protected watchdog')\n")
        result = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', code], capture_output=True, text=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('verified protected watchdog', result.stdout.strip())


    def test_installer_bound_copy_starts_real_ordinary_watchdog(self):
        import time
        from codex_agents import bridge, host_commands, process_tree
        # setUp uses install_runtime_copy; this is the real binding reader, never patched.
        self.assertEqual(self.project, host_commands.bound_project_root(self.runtime))
        self.assertIsNone(host_commands.launch_target_problem(self.copy, self.project))
        child = subprocess.Popen([sys.executable, '-I', '-B', '-S', '-c', 'import time; time.sleep(15)'],
                                 start_new_session=True)
        owner = bridge._WatchdogOwner()
        try:
            table = process_tree.process_table()
            record = process_tree.process_record(child.pid)
            birth = record[2] if record is not None else 'unavailable-in-sandbox'
            try:
                owner.start(child.pid, birth, time.monotonic() + 10)
            except bridge._Abort as error:
                self.fail(f'real bound watchdog did not acknowledge: cause={error.__cause__}; process_table={table is not None}')
            self.assertEqual(str(self.runtime / 'codex_agents/process_tree.py'), owner._process.args[6])
            self.assertIsNone(owner._process.poll())
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)
            owner.reap()
        self.assertFalse(self.sentinel.exists())

    def test_installer_bound_copy_executes_signature_end_to_end(self):
        import threading
        import time
        from tests import test_signature_inputs as capture
        from codex_agents import signature_execution as execution
        from codex_agents.signature_input_wire import SignatureWireLimits
        from codex_agents import host_commands
        self.assertEqual(self.project, host_commands.bound_project_root(self.runtime))
        self.assertIsNone(host_commands.launch_target_problem(self.copy, self.project))
        strict = installed_helpers.protected_helper
        fixture = capture.SignatureInputOwnerTests('runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        with mock.patch.object(installed_helpers, 'protected_helper', strict):
            try:
                result = execution._execute_signature_job(fixture.capture(), SignatureWireLimits(8, 65536),
                    time.monotonic_ns() + 30_000_000_000, threading.Event(), 10_000_000, 5_000_000_000)
            except execution.SignatureExecutionUnconfirmed as error:
                context = error.context
                diagnostic = (f'installed signature custody unconfirmed: helper={context.helper_root}, '
                              f'process_started={context.process is not None}, tree={context.tree}, '
                              f'guarded={context.guarded}, reaped={context.reaped}')
                # Release the already-reaped no-fork child's pin/scratch through
                # the production proof path, without treating it as completion.
                self.addCleanup(execution.unproven_children, context)
                self.fail(diagnostic)
        self.assertEqual(('signature_execution_completed', (0,), 2, False),
                         (result.reason, result.indices, result.roots_reaped, result.no_process_started))

    def test_installer_bound_copy_runs_collector_end_to_end(self):
        import time
        from codex_agents.learning_store import authorize_collector_runtime
        from codex_agents.collector_client import CollectorClient
        from codex_agents.collector_contracts import CollectorError
        from tests.learning_support import generate_test_owner_key
        state = self.fixture.state
        from codex_agents import host_commands
        self.assertEqual(self.project, host_commands.bound_project_root(self.runtime))
        self.assertIsNone(host_commands.launch_target_problem(self.copy, self.project))
        authorize_collector_runtime(state, self.runtime / 'cli.py')
        _, public = generate_test_owner_key(self.fixture.base)
        state.install_owner_public_key(public)
        # Only the account-location fixture is injected. Code, binding, manifest,
        # selection, collector server and account workers are the installed bodies.
        code = ('import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); '
                'from codex_agents import host_commands; '
                'host_commands.account_home=lambda:Path(sys.argv[2]); '
                'host_commands.temp_roots=lambda:set(); '
                'import collector_host; collector_host.main(["--state-root",sys.argv[3]])')
        with self.selected('collector_host.py'):
            process = subprocess.Popen(self.python(code, self.fixture.home, state.root), cwd='/',
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                client = CollectorClient(state.socket)
                health = None
                end = time.monotonic() + 5
                while process.poll() is None and time.monotonic() < end:
                    try:
                        health = client.health()
                        if health.get('account_services') == 'running':
                            break
                    except CollectorError:
                        pass
                    time.sleep(.02)
                if health is None and process.poll() is not None:
                    _, stderr = process.communicate(timeout=2)
                    self.fail('installed collector exited before serving: ' + stderr.decode(errors='replace'))
                self.assertIsNotNone(health, 'installed collector never served (native socket run required)')
                self.assertEqual('running', health.get('account_services'), health)
                client.shutdown()
                self.assertEqual(0, process.wait(timeout=10))
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                process.communicate(timeout=2)


@requirements('GL-STORE-12', why_not_scenario='Real fixed worker and explicit trusted fixture pins; no provider or engine.')
class HelperRegressionTests(unittest.TestCase):
    __why_not_scenario__ = 'Exercises fixed workers and protected runtime installation without live providers.'

    def test_explicit_fixture_pin_starts_signature_and_keeps_source_untrusted(self):
        from tests import helper_pins
        from tests.support import ORCHESTRATION_ROOT
        pin = getattr(helper_pins, 'pin_helpers', None)
        self.assertTrue(callable(pin), 'source fixtures need explicit trusted path/digest pins')
        with mock.patch.object(installed_helpers, 'RUNTIME_ROOT', ORCHESTRATION_ROOT):
            with self.assertRaisesRegex(ValueError, 'no trusted protected runtime copy'):
                with installed_helpers.protected_helper('codex_agents/signature_process.py'):
                    self.fail('unbound source tree trusted')
        pin(self)
        with installed_helpers.protected_helper('codex_agents/signature_process.py') as helper:
            self.assertEqual(installed_helpers.RUNTIME_ROOT / 'codex_agents/signature_process.py', helper)
            self.assertNotEqual(ORCHESTRATION_ROOT / 'codex_agents/signature_process.py', helper)

    def test_refused_selection_returns_no_start_and_drains_worker_capacity(self):
        import threading
        import time
        from tests import test_signature_inputs as capture
        from tests.support import ORCHESTRATION_ROOT
        from codex_agents.signature_job_intake import SignatureJobIntake, SignatureIntakeLimits
        from codex_agents.signature_worker_pool import SignatureWorkerPool, SignatureWorkerLimits
        fixture = capture.SignatureInputOwnerTests('runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        intake = SignatureJobIntake(fixture.views, SignatureIntakeLimits(2, 1, 8, 65536, 2))
        pool = SignatureWorkerPool(intake, SignatureWorkerLimits(1, 4 * 1048576, 30_000_000_000, 10_000_000, 5_000_000_000))
        pool.bootstrap()
        handle = intake.capture(fixture.projects[0], 'codex', fixture.work_limits)
        # Explicitly restore production selection even when the capture fixture pins helpers.
        import importlib.util
        spec = importlib.util.spec_from_file_location('codex_agents._strict_helpers', installed_helpers.__file__)
        strict = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(strict)
        from codex_agents import signature_execution
        scratch = []
        make_scratch = signature_execution.tempfile.mkdtemp
        def capture_scratch(*args, **kwargs):
            from pathlib import Path
            path = make_scratch(*args, **kwargs)
            scratch.append(Path(path))
            return path
        try:
            with mock.patch.object(signature_execution.tempfile, 'mkdtemp', side_effect=capture_scratch), \
                    mock.patch.object(installed_helpers, 'protected_helper', strict.protected_helper), \
                    mock.patch.object(strict, 'RUNTIME_ROOT', ORCHESTRATION_ROOT), \
                    mock.patch('codex_agents.signature_execution.create_child', side_effect=AssertionError('refusal spawned')):
                pool.offer_next()
                end = time.monotonic() + 3
                while handle not in pool._returned and not pool.unknown_handles() and time.monotonic() < end:
                    pool.poll()
                    time.sleep(.002)
                self.assertIn(handle, pool._returned, 'known helper-selection refusal must not retain unknown custody')
                result = pool.result(handle)
                self.assertEqual(('signature_execution_worker_failed', True, 0),
                                 (result.reason, result.no_process_started, result.roots_reaped))
                pool.discard(handle)
                pool.request_close()
                while not pool.snapshot()['closed'] and time.monotonic() < end:
                    pool.poll()
                    time.sleep(.002)
                self.assertEqual(0, pool.snapshot()['intake_jobs'])
                self.assertEqual(0, pool.snapshot()['active_protocol_bytes'])
                self.assertEqual([], [s.thread for s in pool._slots if s.thread.is_alive()])
                self.assertFalse(any(t in [s.thread for s in pool._slots] for t in threading.enumerate()))
                self.assertTrue(scratch, 'refusal must exercise allocated scratch')
                self.assertTrue(all(not path.exists() for path in scratch), 'refusal leaked scratch directory')
        finally:
            # Test rescue only: red evidence must not itself strand idle daemon workers.
            for slot in pool._slots:
                slot.stop.set()
                slot.thread.join(timeout=2)

    def test_refused_protected_validation_releases_pin_before_any_spawn(self):
        from codex_agents import host_commands
        fixture = service_fixture.ServiceLaunchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        project = fixture.installed()
        copy = fixture.protected(project)
        with fixture.located(), mock.patch.object(installed_helpers, 'checked_runtime_helper', side_effect=ValueError('bad digest')):
            with self.assertRaisesRegex(ValueError, 'bad digest'):
                with installed_helpers.protected_helper('cli.py', project):
                    self.fail('invalid helper selected')
        container = host_commands._copy_container(copy)
        try:
            held = host_commands._lock_copy(container, copy.name, exclusive=True)
            self.assertIsNotNone(held, 'refused validation retained runtime pin')
            os.close(held)
        finally:
            os.close(container)


@requirements('GL-STORE-12', why_not_scenario='Isolated fixture interpreters exercise literal pins without sockets or providers.')
class CollectorFixturePinTests(unittest.TestCase):
    __why_not_scenario__ = 'Test-only subprocess authority, real isolated interpreters, no service sockets.'

    def test_fixture_cli_and_exec_children_keep_explicit_pins(self):
        from tests import helper_pins
        from tests.support import ORCHESTRATION_ROOT
        pin = getattr(helper_pins, 'pin_helper_processes', None)
        self.assertTrue(callable(pin), 'collector fixture pins must reach isolated CLI and exec children')
        pin(self)
        command = [sys.executable, '-I', '-B', '-S', str(ORCHESTRATION_ROOT / 'collector_host.py'), '--help']
        done = subprocess.run(command, capture_output=True, timeout=10)
        # collector_host's __main__ finally exits 2 even for argparse --help.
        self.assertEqual(2, done.returncode, done.stderr.decode())
        self.assertIn(b'--state-root', done.stdout)
        bootstrap = helper_pins.helper_process_command(command)
        code = ('import os,sys; os.execv(sys.executable, ' + repr(bootstrap) + ')')
        done = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', code], capture_output=True, timeout=10)
        self.assertEqual(2, done.returncode, done.stderr.decode())
        self.assertIn(b'--state-root', done.stdout)

    def test_fixture_process_pins_are_literal_and_do_not_authorize_other_entries(self):
        from tests import helper_pins
        from tests.support import ORCHESTRATION_ROOT
        pin = getattr(helper_pins, 'pin_helper_processes', None)
        self.assertTrue(callable(pin), 'subprocess fixtures need explicit captured path/digest pins')
        pin(self)
        command = [sys.executable, '-I', '-B', '-S', str(ORCHESTRATION_ROOT / 'cli.py'), '--help']
        wrapped = helper_pins.helper_process_command(command)
        self.assertIn('-c', wrapped)
        self.assertIn(str(ORCHESTRATION_ROOT / 'cli.py'), wrapped)
        unknown = [sys.executable, '/tmp/untrusted/cli.py', '--help']
        self.assertEqual(unknown, helper_pins.helper_process_command(unknown))
        bad = helper_pins.helper_process_command(command, digests={'cli.py': '0' * 64})
        done = subprocess.run(bad, capture_output=True, timeout=10)
        self.assertNotEqual(0, done.returncode)
        self.assertIn(b'digest mismatch', done.stderr)
        self.assertNotIn(b'usage:', done.stdout)

    def test_bare_service_fixture_has_explicit_project_helper_pin(self):
        from pathlib import Path
        import tempfile
        from tests import helper_pins
        from tests.support import ORCHESTRATION_ROOT
        from codex_agents import project_host_client
        helper_pins.pin_helper_processes(self)
        with tempfile.TemporaryDirectory() as directory:
            with project_host_client._service_entry(ORCHESTRATION_ROOT / 'project_host.py', Path(directory)) as chosen:
                with installed_helpers.protected_helper('project_host.py', Path(directory)) as expected:
                    self.assertEqual(expected, chosen,
                                     'bare service fixture must explicitly pin its project helper too')
                self.assertNotEqual(ORCHESTRATION_ROOT / 'project_host.py', chosen)

            output = Path(directory) / 'help.txt'
            descriptor = os.open(output, os.O_CREAT | os.O_WRONLY, 0o600)
            try:
                pid = os.posix_spawn(sys.executable,
                    [sys.executable, '-I', '-B', '-S', str(ORCHESTRATION_ROOT / 'project_host.py'), '--help'],
                    {'PATH': os.defpath}, file_actions=[(os.POSIX_SPAWN_DUP2, descriptor, 1)])
            finally:
                os.close(descriptor)
            _, status = os.waitpid(pid, 0)
            self.assertEqual(2, os.waitstatus_to_exitcode(status))
            self.assertIn('--project-root', output.read_text())
