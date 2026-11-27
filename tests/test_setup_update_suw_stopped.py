"""S1: one-step update and scripted setup, part update_suw_stopped (split from test_setup_update by test class, decision 423 precedent).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402
from test_framework import requirements  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):

    @requirements("SUW-2", "SUW-3", why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_2_a_hand_over_left_between_installed_and_complete_says_so_with_a_working_command(self):
        import shlex
        project = self.installed()
        failed = json.dumps(dict(ready=False, takeover=True, phase='installed', reason_code='service_stop_failed',
                                 error="The update stopped partway (service_stop_failed)."))
        code, screen = self.update(project, self.takeover_env(FAKE_TAKEOVER_COMPLETE=failed))
        flat = " ".join(screen.split())
        self.assertEqual(1, code, screen[-1500:])
        self.assertIn("Update hand-over not finished.", flat)
        self.assertIn(f"Run ./setup.sh --update {shlex.quote(str(project))} to finish.", flat)


    @requirements("SUW-3", why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_3_the_wizards_own_rerun_command_quotes_a_path_with_spaces(self):
        import shlex
        from setup_wizard import steps
        command = steps.update_command("/tmp/my project/it's")
        self.assertEqual(["./setup.sh", "--update", "/tmp/my project/it's"], shlex.split(command))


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
