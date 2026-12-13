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


@unittest.skipUnless(sys.platform == "darwin", "the full installation journey requires macOS")
@requirements("L5.1", "L5.2", "L5.3", why_not_scenario="Run the actual installed workflow in a fresh disposable home.")
class FirstTaskTests(unittest.TestCase):
    def check_first_task(self, primary):
        import re
        import e2e_checks_run as run

        self.assertFalse(e2e_core._SCENES)
        self.addCleanup(e2e_core.close_scenes)
        scene = run.lifecycle_scene(primary)
        self.assertEqual(scene.setup.code, 0)
        for label, (code, reply) in scene.steps.items():
            if label.startswith("initial_") or label.endswith("observe"):
                kind = (reply or {}).get("probe")
                if kind not in ("launched", "reused", None):
                    kind = "other"
                print("OBSERVATION", primary, label, code, kind, flush=True)
        for label, (code, reply) in scene.steps.items():
            reason = (reply or {}).get("reason_code") or "no_reason"
            if not isinstance(reason, str) or not re.fullmatch("[a-z0-9_]{1,80}", reason):
                reason = "unknown_reason"
            failed = code != 0 or reply is None or reply.get("ready") is False or reply.get("valid") is False
            self.assertFalse(failed, f"{primary} {label} exited {code} ({reason})")
        self.assertIsNone(scene.failed)
        with tempfile.TemporaryDirectory() as scratch:
            phase = e2e_core.Phase(primary, Path(scratch))
            run.lifecycle_preflights(phase, scene)
            run.lifecycle_worker_recorded(phase, scene)
            run.lifecycle_verified_and_closed(phase, scene)
            self.assertGreater(phase.expectations, 0)

    def test_first_claude_task_and_verification(self):
        self.check_first_task("claude")

    def test_first_codex_task_and_verification(self):
        self.check_first_task("codex")


@unittest.skipUnless(sys.platform == "darwin", "the full installation journey requires macOS")
class FirstRunControlTests(unittest.TestCase):
    @requirements("L4.1", "L4.2", "L6.1", "L6.2", "L7.1", "L7.2", "L7.3",
                  why_not_scenario="Run the registered lifecycle workers in separate disposable homes.")
    def test_fresh_routing_containment_and_stops(self):
        """Keep the existing lifecycle checks, group ownership, exit and private-output judgments."""
        import e2e_lifecycle as life

        wanted = {"L4.1", "L4.2", "L6.1", "L6.2", "L7.1", "L7.2", "L7.3"}
        registered = {row["id"]: row["checks"] for row in life.requirements()["requirements"]
                      if row["id"] in wanted}
        self.assertEqual(wanted, set(registered))
        self.assertTrue(all(registered.values()))
        names = sorted({name for group in registered.values() for name in group})
        self.assertEqual({"route_claude", "route_codex", "run_ctl", "run_silence"},
                         {life.CHECK_GROUPS[name] for name in names})
        entries = life._execute_in_processes(names, jobs=4)
        self.assertCountEqual(names, [entry["check"] for entry in entries])
        for entry in entries:
            with self.subTest(check=entry["check"]):
                print("CURRENT_FLOW", entry["check"], entry["passed"], flush=True)
                self.assertTrue(entry["passed"], (entry["failure"], entry["reasons"]))
