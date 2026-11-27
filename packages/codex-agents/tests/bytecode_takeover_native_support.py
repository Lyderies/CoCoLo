"""Shared helpers of the native bytecode takeover acceptance tests (split by test, decision 423 precedent)."""
import importlib.util
import os
import subprocess
import threading

from tests.support import ORCHESTRATION_ROOT




class TakeoverNativeSupport:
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
