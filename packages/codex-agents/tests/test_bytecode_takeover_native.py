"""Primary-only S13H-U acceptance: real wizard, archived predecessor and provider child.

Run with a short TMPDIR outside the builder sandbox, after primary refreshes release digests.
"""
import importlib.util
import os
from pathlib import Path
import subprocess
import threading
import unittest

from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements


@unittest.skipIf(os.environ.get('COCOLO_TEST_B4T_SKIP_SOCKETS') == '1',
                 'Primary rerun: native Unix sockets, process inspection and sandbox-exec are unavailable here')
class BytecodeTakeoverNativeTests(unittest.TestCase):
    __why_not_scenario__ = 'Real archived services, real provider child and complete setup update in a disposable World.'

    def start_real_predecessor(self, world, before):
        """Stop the stand-in-launched archived service (by its exact pid, after its arguments name the archived
        entry of this World) and start the same entry with the real launch line. Returns the new process."""
        from codex_agents.process_tree import process_gone
        from codex_agents.takeover_process import Kernel
        from codex_agents.host_paths import PYTHON_ISOLATION_FLAGS
        from tests.test_project_start import wait_for
        (old,) = before.service_pids
        argv = Kernel().identity(old)['argv']
        boot = str(world.home / '.e2e-bin' / 'boot.py')
        self.assertIn(boot, argv)
        arguments = argv[argv.index(boot) + 2:]
        self.assertEqual(['--state-root', '--project-root'], arguments[0::2])
        # The installer starts an installed project's service from its recorded launch copy (decision 372); the
        # stand-in's first start ran the clone's own entry, which no trusted tree of this project names.
        copies = [p for p in (world.home / '.codex/agent-orchestration').glob('*/*')
                  if len(p.name) == 64 and (p / '.codex/orchestration').is_dir()]
        self.assertEqual(1, len(copies), copies)
        entry = copies[0] / '.codex/orchestration/project_host.py'
        self.assertTrue(entry.is_file())
        os.kill(old, 15)
        wait_for(self, lambda: process_gone(old), 35, 'the stand-in service did not stop')
        real = world.real_service(entry, *arguments)
        from codex_agents.collector_paths import CollectorPaths
        from codex_agents.learning_store import LearningState
        from codex_agents.project_host_client import _hinted_host
        import e2e_checks_shared as shared
        paths = CollectorPaths(LearningState(shared.state_dir(world), create=False).root)
        wait_for(self, lambda: (_hinted_host(paths, world.project, any_runtime=True) or (None, None, False))[2], 30,
                 lambda: f'the real-launched service never served: {real.poll()}')
        identity = Kernel().identity(real.pid)['argv']
        self.assertEqual([*PYTHON_ISOLATION_FLAGS], identity[1:1 + len(PYTHON_ISOLATION_FLAGS)])
        self.assertNotIn(boot, identity)
        return real

    def update(self, *, active):
        import e2e_support
        import e2e_checks_update_safety as update
        from codex_agents.process_tree import process_gone
        spec = importlib.util.spec_from_file_location('native_bc', ORCHESTRATION_ROOT / 'bytecode_runtime.py')
        bc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bc)
        with e2e_support.World() as world:
            update.trusted_interpreter_checks(world)
            update.write_patches(world, [])
            clone = update.previous_clone(world)
            update.set_up_previous(world, clone)
            before = update.observe(world, ready=True)
            self.assertTrue(before.service_pids)
            real = None
            if active:
                # Decision 427: the World's stand-in interpreter puts .e2e-bin/boot.py in the service's argument
                # line, which the takeover's exact launch-line proof (A1 I3) rightly refuses. The archived service
                # is therefore replaced here by one started exactly as the installer starts it (the real trusted
                # interpreter, the product's isolation flags, the archived entry, its two arguments, no stand-in).
                real = self.start_real_predecessor(world, before)
                self.addCleanup(lambda: real.poll() is None and real.kill())
                before = update.observe(world, ready=True)
                self.assertEqual([real.pid], before.service_pids)
            copies = [p for p in (world.home / '.codex/agent-orchestration').glob('*/*')
                      if len(p.name) == 64 and (p / '.codex/orchestration').is_dir()]
            self.assertTrue(copies)
            folders = [bc.folder(p / '.codex/orchestration') for p in copies]
            for copy in copies:
                # Legacy interpreters have no loader and must keep using their source.
                # An adjacent versioned folder must neither be borrowed nor removed early.
                bc.build(copy / '.codex/orchestration', include_stdlib=False)
            old_source = {p: p.read_bytes() for copy in copies for p in copy.rglob('*.py')}
            ctl = run = None
            if active:
                ctl = update.Ctl(world, 's13hu')
                ctl.host('provider-observe', '--provider', 'claude', '--billing-probe')
                run = ctl.child()
                update.arm_gated(ctl, run, world.tools / 's13hu-gate')
                ctl.dispatch_in_background(run, refuses=True)
                running = ctl.wait_running(run)
                self.assertFalse(running.get('stop_requested'))
                self.assertTrue(update.listing(world, 'fake_child.py'))
            done, faults = threading.Event(), []
            def watch():
                while not done.wait(0.01):
                    if real is not None:
                        real.poll()  # this test started the service: reap it, or an exited one stays a zombie
                    if any(not folder.exists() for folder in folders):
                        if any(not process_gone(pid) for pid in before.service_pids):
                            faults.append('old bytecode removed while predecessor was alive')
                    for path, data in old_source.items():
                        try:
                            if path.read_bytes() != data:
                                faults.append('launch source changed in place')
                        except FileNotFoundError:
                            pass  # A proven-stopped copy can disappear during this observation.
            thread = threading.Thread(target=watch, daemon=True)
            thread.start()
            try:
                result = update.do_update(world)
            finally:
                done.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            if real is not None:
                real.wait(30)
            self.assertEqual([], faults)
            self.assertEqual(0, result.run.code, result.run.text)
            self.assertTrue(result.after.ready)
            self.assertTrue(all(process_gone(pid) for pid in before.service_pids))
            self.assertTrue(all(not folder.exists() for folder in folders), 'old folder remains after completed update')
            # The World's service interpreter (its stand-in) installed this folder, so its interpreter key
            # is the one that must verify; this test process runs under another executable.
            checked = subprocess.run(
                [str(world.shim), '-I', '-B', '-c',
                 'import sys; sys.path.insert(0, sys.argv[1]); import bytecode_runtime as b; '
                 'print(b.problem(sys.argv[1], check_location=False))', str(world.project / '.codex/orchestration')],
                capture_output=True, text=True, timeout=120)
            self.assertEqual('None', checked.stdout.strip(), checked.stderr)
            if active:
                ctl.finish(run)
                self.assertEqual('run_lost', ctl.status(run, refuses=True).get('reason_code'))

    @requirements('S13H-U2', 'S13H-U3', 'S13H-U4', 'S13H-U6')
    def test_idle_predecessor_update_keeps_old_folder_until_stop(self):
        self.update(active=False)

    @unittest.skipUnless(__import__('sys').platform == 'darwin', 'macOS only: the real-launch interposer is a macOS dylib')
    @requirements('S13H-U2', 'S13H-U3', 'S13H-U4', 'S13H-U6', 'RS-B-B4t-0')
    def test_B4t_0_active_child_update_keeps_old_folder_until_stop(self):
        self.update(active=True)


@unittest.skipIf(os.environ.get('COCOLO_TEST_B4T_SKIP_SOCKETS') == '1',
                 'Primary rerun: real Unix sockets and Seatbelt required')
class BytecodeSecurityNativeTests(unittest.TestCase):
    __why_not_scenario__ = 'Real collector authorization and native Seatbelt filesystem boundary.'

    @requirements('S13H-S1', 'S13H-S2')
    def test_collector_refuses_self_consistent_planted_bytecode_over_socket(self):
        import hashlib
        import json
        import marshal
        from unittest import mock
        import bytecode_runtime as bc
        from tests.test_e2a_launch_record import LaunchAuthorityTests, learning_store_errors
        from tests.test_host_commands import install_package
        from codex_agents import host_commands as hc
        from codex_agents.collector_client import CollectorClient
        fixture = LaunchAuthorityTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        root = fixture.fixture.project_a.resolve()
        home = Path(fixture.fixture.temporary.name).resolve() / 'home'
        home.mkdir()
        install_package(root)
        with mock.patch.object(hc, 'account_home', return_value=home), \
             mock.patch.object(hc, 'temp_roots', return_value=set()), \
             mock.patch.dict(os.environ, {'HOME': str(home)}, clear=False):
            copy, _ = hc.install_runtime_copy(root, {'HOME': str(home)})
            client = CollectorClient(fixture.fixture.state.socket, timeout=2)
            client.record_launch(root, str(copy), copy.name)
            before = fixture.ledger.launch_record(fixture.fixture.project_a_id)
            runtime = copy / '.codex/orchestration'
            cache = bc.folder(runtime)
            manifest = cache / bc.MANIFEST
            record = json.loads(manifest.read_bytes())
            key = 'r:cli.py'
            pyc = cache / (hashlib.sha256(key.encode()).hexdigest() + '.pyc')
            data = pyc.read_bytes()[:16] + marshal.dumps(compile("raise RuntimeError('PLANTED')", str(runtime / 'cli.py'), 'exec'))
            pyc.chmod(0o600)
            pyc.write_bytes(data)
            pyc.chmod(0o400)
            record['entries'][key]['bytecode'] = hashlib.sha256(data).hexdigest()
            manifest.chmod(0o600)
            manifest.write_bytes(json.dumps(record, sort_keys=True, separators=(',', ':')).encode())
            manifest.chmod(0o400)
            path = runtime / 'install-manifest.json'
            record = json.loads(path.read_bytes())
            record['bytecode_digest'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
            path.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
            with self.assertRaises(learning_store_errors()):
                client.record_launch(root, str(copy), copy.name)
            self.assertEqual(before, fixture.ledger.launch_record(fixture.fixture.project_a_id))

    @unittest.skipUnless(__import__('sys').platform == 'darwin', 'macOS Seatbelt boundary')
    @requirements('S13H-S1')
    def test_seatbelt_copy_write_access_cannot_rewrite_external_install_record(self):
        import json
        import subprocess
        import bytecode_runtime as bc
        from tests.test_host_commands import ProtectedCopyTests, expected_copy
        fixture = ProtectedCopyTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.install()
        copy = expected_copy(fixture.codex_home, fixture.project)
        record = bc.install_record_path(copy / '.codex/orchestration')
        before = record.read_bytes()
        # Even granting the historical exploit's copy-write capability cannot
        # grant the sibling trusted install record. Both allow-path controls run.
        profile = ('(version 1)(allow default)(deny file-write*)'
                   '(allow file-write* (subpath ' + json.dumps(str(copy)) + ')'
                   ' (subpath ' + json.dumps(str(fixture.project)) + '))')
        def write(path):
            return subprocess.run(['/usr/bin/sandbox-exec', '-p', profile, '/bin/sh', '-c',
                                   'printf PLANTED > "$1"', '--', str(path)],
                                  capture_output=True, text=True, timeout=10)
        for path in (copy / 'allowed-control', fixture.project / 'allowed-control'):
            done = write(path)
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertEqual(b'PLANTED', path.read_bytes())
        refused = write(record)
        self.assertNotEqual(0, refused.returncode)
        self.assertEqual(before, record.read_bytes())
