"""D-UPD-1 U3, busy half: see test_e2e_dupd1_upgrade_journey (one World per module keeps each under the e2e budget)."""
import sys
import unittest

import test_e2e_dupd1_upgrade_journey as journey
from test_e2e_dupd1_upgrade_journey import (
    FROM_VERSION, MAC_ONLY, SCENARIO, arm_held_child, e2e_support, install_from_clone_a, json, listing,
    manifest_version, recovery, release_client_frames, requirements, state_root, update_from_clone_b)
from e2e_checks_update_safety import Ctl, settled


@unittest.skipIf(sys.platform != "darwin", MAC_ONLY)
class BusyUpgradeJourneyTests(unittest.TestCase):
    assert_handed_over = journey.UpgradeJourneyTests.assert_handed_over

    @requirements("DUPD1-U3", "DUPD1-U2", why_not_scenario=SCENARIO)
    def test_busy_service_from_clone_a_is_refused_then_handed_over_once_its_child_ends(self):
        with e2e_support.World() as world:
            clone_a, old_pid = install_from_clone_a(world)
            ctl = Ctl(world, "busy")
            ctl.host("provider-observe", "--provider", "claude", "--billing-probe")
            gate = world.tools / "dupd1-gate"
            run = ctl.child()
            arm_held_child(ctl, run, gate)
            ctl.dispatch_in_background(run, refuses=True)
            running = ctl.wait_running(run)
            release_client_frames(world, run)
            children = [pid for pid, _ in listing(world, "fake_child.py")]
            if not children:
                ctl.finish(run, 5)
            self.assertTrue(children, "the child does not run: " + json.dumps(running)[:600] + " | dispatch "
                            + str(getattr(run, "code", None)) + " " + e2e_support.diagnostic_tail(getattr(run, "text", "") or "", 2500))
            refused = update_from_clone_b(world, refuses=True)
            self.assertNotEqual(0, refused.code)
            self.assertIn("predecessor_unproven", refused.text)
            self.assertTrue(recovery.alive(old_pid), "a refused update stopped the busy service")
            self.assertTrue(all(recovery.alive(pid) for pid in children), "a refused update ended the child")
            self.assertEqual(FROM_VERSION, manifest_version(world), "a refused update installed files")
            self.assertFalse((state_root(world) / "update-takeover.json").exists(), "a refused update left a journal")
            gate.write_text("go\n")
            ctl.finish(run)
            self.assertEqual(0, run.code)
            recovery.record(ctl, run)
            rows = settled(world, 60)
            self.assertTrue(rows and all(row["released_at_ms"] is not None for row in rows), rows)
            updated = update_from_clone_b(world)
            self.assert_handed_over(world, clone_a, old_pid, updated)


if __name__ == "__main__":
    unittest.main()
