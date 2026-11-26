"""Primary-only S13H-U acceptance: real wizard, archived predecessor and provider child.

Run with a short TMPDIR outside the builder sandbox, after primary refreshes release digests.
"""
import importlib.util
import os
from pathlib import Path
import threading
import unittest

from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements


@unittest.skipIf(os.environ.get('COCOLO_TEST_B4T_SKIP_SOCKETS') == '1',
                 'Primary rerun: native Unix sockets, process inspection and sandbox-exec are unavailable here')
class BytecodeTakeoverNativeTests(unittest.TestCase):
    __why_not_scenario__ = 'Real archived services, real provider child and complete setup update in a disposable World.'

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
            self.assertEqual([], faults)
            self.assertEqual(0, result.run.code, result.run.text)
            self.assertTrue(result.after.ready)
            self.assertTrue(all(process_gone(pid) for pid in before.service_pids))
            self.assertTrue(all(not folder.exists() for folder in folders), 'old folder remains after completed update')
            self.assertIsNone(bc.problem(world.project / '.codex/orchestration', check_location=False))
            if active:
                ctl.finish(run)
                self.assertEqual('run_lost', ctl.status(run, refuses=True).get('reason_code'))

    @requirements('S13H-U2', 'S13H-U3', 'S13H-U4', 'S13H-U6')
    def test_idle_predecessor_update_keeps_old_folder_until_stop(self):
        self.update(active=False)

    @requirements('S13H-U2', 'S13H-U3', 'S13H-U4', 'S13H-U6', 'RS-B-B4t-0')
    def test_B4t_0_active_child_update_keeps_old_folder_until_stop(self):
        self.update(active=True)
