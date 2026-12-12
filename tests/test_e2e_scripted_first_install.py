"""First use of setup --answers in disposable accounts with stand-in clients."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import e2e_checks_setup as setup  # noqa: E402
import e2e_core  # noqa: E402
from test_framework import requirements  # noqa: E402


@unittest.skipUnless(sys.platform == "darwin", "the full installation journey requires macOS")
@requirements("L1.1", why_not_scenario="Real scripted setups on disposable homes using the existing lifecycle judge.")
class FirstInstallTests(unittest.TestCase):
    def test_invalid_file_leaves_private_state_absent(self):
        with setup.e2e_support.World() as world:
            state = world.home / ".local/state/codex-agents"
            self.assertFalse(state.exists())
            run = world.setup(world.answers(move_records=None), refuses=True)
            self.assertFalse(run.timed_out)
            self.assertEqual(2, run.code)
            self.assertIn("answers file: move_records", run.text)
            self.assertFalse(state.exists())
            self.assertFalse((world.project / ".codex").exists())

    def test_valid_file_prepares_private_state_and_completes_every_setup_check(self):
        self.assertFalse(e2e_core._SCENES)
        self.addCleanup(e2e_core.close_scenes)
        with tempfile.TemporaryDirectory() as scratch:
            # Check the setup result before taking the lifecycle snapshot. A
            # failed first install may have no ledger for the snapshot to read.
            world = setup.e2e_support.World().__enter__()
            scene = e2e_core._SCENES["fresh"] = SimpleNamespace(world=world)
            state = world.home / ".local/state/codex-agents"
            self.assertFalse(state.exists())
            scene.run = world.setup(world.answers())
            self.assertTrue(state.is_dir(), setup.e2e_support.diagnostic_tail(scene.run.text, 600))
            self.assertEqual(0o700, state.stat().st_mode & 0o777)
            self.assertEqual(0, scene.run.code, setup.e2e_support.diagnostic_tail(scene.run.text, 600))
            scene.snapshot = world.snapshot()
            phase = e2e_core.Phase("L1.1", Path(scratch))
            setup.l1_fresh_install_scripted_setup(phase)
            self.assertGreater(phase.expectations, 0)
