"""S1: one-step update and scripted setup, part update_service (split from test_setup_update by test class, decision 423 precedent).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):


    # S1-U8 ------------------------------------------------------------------------------------------

    def test_U8_the_update_starts_the_projects_new_service_once_the_collector_is_ready(self):
        project = self.installed()
        code, screen = self.update(project)
        self.assertEqual(0, code, screen[-1500:])
        calls = (self.base / "register.log").read_text().splitlines()
        started = [i for i, line in enumerate(calls) if "learning-start-project-service" in line]
        registered = [i for i, line in enumerate(calls) if "learning-register" in line]
        self.assertEqual(1, len(started))
        self.assertLess(registered[-1], started[0])  # after the collector is registered and ready
        self.assertIn(str(project), calls[started[0]])


    def test_U8_a_service_that_cannot_start_stops_the_update_with_its_reason(self):
        project = self.installed()
        code, screen = self.update(project, {"FAKE_START": '{"ready": false, "reason_code": "project_service_other_version"}'})
        self.assertEqual(1, code)
        self.assertIn("project_service_other_version", screen)
        self.assertEqual(0, self.attested())  # stopped at the collector step


    def test_B4t_unverified_predecessor_is_refused_before_anything_is_installed(self):
        project = self.installed()
        before = self.snapshot(project)
        code, screen = self.update(project, {**REGISTERED, "FAKE_CHILDREN": self.REFUSED})
        flat = " ".join(screen.split())
        self.assertEqual(1, code, screen[-1500:])
        self.assertIn("predecessor_unverified", flat)
        for words in ("the running version could not be confirmed", "nothing was changed"):
            self.assertIn(words, flat)
        self.assertEqual(before, self.snapshot(project))  # no file written, nothing committed
        self.assertNotIn("Installing", screen)  # the installer never ran
        self.assertEqual(0, self.attested())
        calls = (self.base / "register.log").read_text().splitlines()
        self.assertEqual(1, len(calls))  # only the read-only check: nothing was registered or started
        self.assertIn("learning-update-check", calls[0])
        self.assertIn(str(project), calls[0])


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
