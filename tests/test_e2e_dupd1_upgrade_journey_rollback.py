"""D-UPD-1 / B4t. Fail the second installer after the first applies, then retry from clone B."""
import sys
import unittest

import test_e2e_dupd1_upgrade_journey as journey
from e2e_checks_shared import write_patches
from e2e_checks_update_safety import FORCED_FAILURE, managed_snapshot
from test_framework import requirements


def git_state(world):
    def read(*args):
        result = world.git(*args)
        result.check_returncode()
        return result.stdout
    return read("rev-parse", "HEAD"), read("status", "--porcelain", "--untracked-files=all")


@unittest.skipIf(sys.platform != "darwin", journey.MAC_ONLY)
class RollbackJourneyTests(unittest.TestCase):
    assert_handed_over = journey.UpgradeJourneyTests.assert_handed_over

    @requirements("RS-B-B4t-10", "RS-B-B4t-1", why_not_scenario=journey.SCENARIO)
    def test_partial_install_restores_project_and_retry_finishes(self):
        with journey.e2e_support.World() as world:
            clone_a, old_pid = journey.install_from_clone_a(world)
            before = managed_snapshot(world.project)
            git_before = git_state(world)
            module = world.project / ".codex/orchestration/codex_agents/__init__.py"
            stamp = module.stat().st_mtime_ns
            # Observe the actual fault site even if setup sanitizes the installer error.
            marker = world.tools / "second-installer-reached"
            patch, = FORCED_FAILURE
            fault = '            _fail("e2e_forced_failure")'
            self.assertEqual(1, patch["new"].count(fault))
            marked = patch["new"].replace(fault, f"            Path({str(marker)!r}).touch()\n" + fault)
            write_patches(world, [{**patch, "new": marked}])
            try:
                failed = journey.update_from_clone_b(world, refuses=True)
            finally:
                write_patches(world, [])
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            with self.subTest(check="reached second installer"):
                self.assertTrue(marker.is_file(), "update failed before the intended fault")
            with self.subTest(check="first installer rewrote its module"):
                self.assertNotEqual(stamp, module.stat().st_mtime_ns)
            with self.subTest(check="managed files"):
                after = managed_snapshot(world.project)
                changes = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
                self.assertEqual(0, len(changes), changes[:3])
            with self.subTest(check="git"):
                self.assertEqual(git_before, git_state(world))
            self.assertEqual(journey.FROM_VERSION, journey.manifest_version(world))
            updated = journey.update_from_clone_b(world)
            self.assert_handed_over(world, clone_a, old_pid, updated)
