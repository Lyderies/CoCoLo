"""S1: one-step update and scripted setup, part update_suw_stopped (split from test_setup_update by test class, decision 423 precedent).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402
from test_framework import requirements  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):

    @requirements("SUW-4", "SUW-5", why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_4_a_stopped_update_command_says_stopped_and_names_the_files(self):
        project = self.planted()
        code, screen = self.update(project)
        self.assertEqual(1, code, screen[-1500:])
        self.assert_stopped_summary(screen, project)


    @requirements("SUW-4", "SUW-5", why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_4_a_stopped_update_from_the_menu_says_stopped_and_names_the_files(self):
        project = self.planted()
        self.start(project, {**REGISTERED})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\r")
        self.assertEqual(1, self.finish(timeout=60))
        self.assert_stopped_summary(self.plain(self.transcript), project)


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
