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
            # D1711: before the install choice a read-only summary leaves the account untouched and says why.
            preview = ["/bin/bash", str(setup.e2e_support.SETUP), "--print-uncommitted", str(world.project)]
            home_before = sorted(str(path) for path in world.home.rglob("*"))
            before = world.terminal(preview, label="summary_before_install")
            self.assertIn("CoCoLo is not set up on this account yet", before.text)
            self.assertEqual(home_before, sorted(str(path) for path in world.home.rglob("*")))
            self.assertFalse(state.exists())
            scene.run = world.setup(world.answers())
            self.assertTrue(state.is_dir(), setup.e2e_support.diagnostic_tail(scene.run.text, 600))
            self.assertEqual(0o700, state.stat().st_mode & 0o777)
            # After the install choice the same summary reads Git: it no longer claims the account is not set up.
            after = world.terminal(preview, label="summary_after_install")
            self.assertEqual(0, after.code, setup.e2e_support.diagnostic_tail(after.text, 600))
            self.assertNotIn("not checked", after.text, setup.e2e_support.diagnostic_tail(after.text, 600))
            # D1712: the summary's own success and its exact content, not merely the absence of a refusal.
            status = setup.e2e_support.subprocess.run(
                ["/usr/bin/git", "-C", str(world.project), "status", "--porcelain=v1", "-uall", "-z", "--",
                 ".codex", ".agents", ".claude"], capture_output=True, text=True, env=world.env, check=True)
            expected = sorted(item[3:] for item in status.stdout.split("\0") if item)
            listed = sorted(line.strip() for line in after.text.splitlines() if line.strip())
            self.assertEqual(expected, listed, setup.e2e_support.diagnostic_tail(after.text, 600))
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

    @requirements("L6.1", "L7.1", why_not_scenario="Check each command exit in the shared installed project.")
    def test_cancel_status_and_run_control_exits(self):
        import json
        import re
        from unittest.mock import patch
        import e2e_checks_run_control as control

        self.assertFalse(e2e_core._SCENES)
        self.addCleanup(e2e_core.close_scenes)
        original = control.e2e_support.World.cli
        exits = []

        def label(value):
            return value if isinstance(value, str) and re.fullmatch("[a-z0-9_-]{1,80}", value) else "unavailable"

        def observed(world, *args, **kwargs):
            result = original(world, *args, **kwargs)
            code, reply, _ = result
            if code and not kwargs.get("refuses"):
                exits.append([label(args[0]), code, label((reply or {}).get("reason_code"))])
            return result

        with patch.object(control.e2e_support.World, "cli", observed):
            scene = control.control_scene()
        after = scene.cancel_after
        released = control.released_everywhere(control.project_view(scene.world), scene.cancelled)
        flags = {name: after.get(name) is True for name in ("ready", "cleanup_confirmed", "terminal_observed")}
        print("CONTROL_REPORT", json.dumps(dict(
            exits=exits, status=label(after.get("reason_code")), stop=label(after.get("stop_reason")),
            service=label(released["service"]), ledger=released["ledger"] is True, **flags)), flush=True)
        with self.subTest(command="unexpected_exit"):
            self.assertEqual([], exits)
        with tempfile.TemporaryDirectory() as scratch:
            with self.subTest(command="cancel"):
                control.l7_1_cancel_run_stops_a_running_child_ends_cancelled_capacity_released(
                    e2e_core.Phase("L7.1", Path(scratch)))
            with self.subTest(command="prohibited"):
                control.l6_1_child_calling_a_tool_the_run_does_not_allow_is_stopped_and_result_says_so(
                    e2e_core.Phase("L6.1", Path(scratch)))

    @requirements("L7.1", why_not_scenario="Measure both capacity reads immediately after the first installed status call.")
    def test_cancel_before_record_or_another_task(self):
        import json
        import e2e_checks_run_control as control

        self.assertFalse(e2e_core._SCENES)
        self.addCleanup(e2e_core.close_scenes)
        world = control.e2e_support.World().__enter__()
        scene = e2e_core._SCENES["run_ctl"] = SimpleNamespace(world=world, failed=None)
        control.trusted_interpreter_checks(world)
        control.write_patches(world, control.fault_patches())
        control.set_up(world)
        ctl = scene.ctl = control.Ctl(world, "p")
        ctl.host("provider-observe", "--provider", "claude", "--billing-probe")
        control.child_frames(world, {"wait_for": str(world.tools / "never-opened")})
        child = scene.cancelled = ctl.child()
        ctl.dispatch_in_background(child)
        scene.cancel_before = ctl.wait_running(child)
        scene.cancel_reply = ctl.cancel(child)
        ctl.finish(child)
        control.observe_cancel(scene)
        after, status_step, released = scene.cancel_after, scene.cancel_step, scene.cancel_release
        print("CANCEL_FIRST", json.dumps(dict(
            receipt=scene.cancel_cleanup, status_exit=status_step["code"],
            missing=after.get("reason_code") == "control_attempt_not_found",
            ready=after.get("ready") is True, requested=after.get("stop_reason") == "cancel_requested",
            cleanup=after.get("cleanup_confirmed") is True, terminal=after.get("terminal_observed") is True,
            service=released["service"] == "released", ledger=released["ledger"] is True)), flush=True)
        with self.subTest(boundary="first_status"):
            self.assertEqual("learning-run-status", status_step["step"])
            self.assertTrue(control.cancel_confirmed(status_step["code"], after, scene.cancel_cleanup))
            self.assertEqual("cancelled", scene.cancel_terminal)
            self.assertIsNotNone(scene.cancel_event)
        with self.subTest(boundary="immediate_capacity"):
            self.assertEqual("released", released["service"])
            self.assertIs(released["ledger"], True)
        ctl.record(child)
        with tempfile.TemporaryDirectory() as scratch:
            control.l7_1_cancel_run_stops_a_running_child_ends_cancelled_capacity_released(
                e2e_core.Phase("L7.1", Path(scratch)))


@requirements("L7.1", "CAND1-CANCEL-1", why_not_scenario="Reject incomplete and cross-run cancellation observations.")
class CancelProofTests(unittest.TestCase):
    def test_retired_refusal_and_live_view_require_independent_cleanup(self):
        import e2e_checks_run_control as control

        retired = dict(ready=False, reason_code="control_attempt_not_found", error="run control refused")
        live = dict(ready=True, stop_reason="cancel_requested", cleanup_confirmed=True, terminal_observed=True)
        for code, reply in ((2, retired), (0, live)):
            self.assertTrue(control.cancel_confirmed(code, reply, True))
            self.assertFalse(control.cancel_confirmed(code, reply, False))
            self.assertFalse(control.cancel_confirmed(1, reply, True))
            self.assertFalse(control.cancel_confirmed(2 - code, reply, True))
        for change in (dict(ready=True), dict(error="other"), dict(reason_code="control_unavailable"),
                       dict(reason_code="control_not_authorized"), dict(cleanup_confirmed=True),
                       dict(terminal_observed=True), dict(stop_requested=True)):
            self.assertFalse(control.cancel_confirmed(2, retired | change, True))
        self.assertTrue(control.cancel_confirmed(2, retired | dict(cleanup_confirmed=False), True))
        for missing in (None, {}, {"ready": False}, {"error": "run control refused"}):
            self.assertFalse(control.cancel_confirmed(2, missing, True))
        for field in live:
            self.assertFalse(control.cancel_confirmed(0, {k: v for k, v in live.items() if k != field}, True))
        self.assertFalse(control.cancel_confirmed(0, live | dict(stop_reason="absolute_deadline"), True))

    def test_receipt_must_link_the_same_project_run_and_attempt_to_its_terminal(self):
        import e2e_checks_run_control as control

        target = dict(project_id="p", orchestration_handle="o", run_handle="h", attempt=1, run_id="r")
        execution = dict(binding=target | dict(claim_id="c"))
        receipt = dict(binding=target, grant=execution, delivery=execution, terminal_receipt_digest="a" * 64)
        self.assertTrue(control.cleanup_matches(receipt, target, "c"))
        self.assertFalse(control.cleanup_matches({}, target, "c"))
        self.assertFalse(control.cleanup_matches(receipt, target, "other"))
        self.assertFalse(control.cleanup_matches(receipt | dict(terminal_receipt_digest=""), target, "c"))
        for field in target:
            other = target | {field: 2 if field == "attempt" else "other"}
            for part in ("binding", "grant", "delivery"):
                value = other if part == "binding" else dict(binding=other | dict(claim_id="c"))
                self.assertFalse(control.cleanup_matches(receipt | {part: value}, target, "c"))


@unittest.skipUnless(sys.platform == "darwin", "the full installation journey requires macOS")
class FirstCapacityTests(unittest.TestCase):
    @requirements("L9.1", "L9.2", "L9.3", "G5", why_not_scenario="Use the existing three-project installed worker.")
    def test_shared_capacity_refusals_reuse_and_close(self):
        import e2e_lifecycle as life

        wanted = ("L9.1", "L9.2", "L9.3", "G5")
        registry = {row["id"]: row["checks"] for row in life.requirements()["requirements"]}
        names = [name for key in wanted for name in registry[key]]
        self.assertEqual(len(wanted), len(set(names)))
        self.assertCountEqual(names, [name for name, group in life.CHECK_GROUPS.items() if group == "run_capacity"])
        entries = life._execute_in_processes(names, jobs=1)
        self.assertCountEqual(names, [entry["check"] for entry in entries])
        for entry in entries:
            with self.subTest(check=entry["check"]):
                print("CAPACITY_FLOW", entry["check"], entry["passed"], flush=True)
                self.assertTrue(entry["passed"], (entry["failure"], entry["reasons"]))
