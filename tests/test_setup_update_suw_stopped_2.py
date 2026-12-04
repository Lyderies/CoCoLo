"""Part 2 of the 0.8.76 split of test_setup_update_suw_stopped.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_setup_update_suw_stopped.py."""

import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_framework import requirements  # noqa: E402
from test_setup_update_suw_stopped import SetupUpdateTests as _HomeSetupUpdateTests  # noqa: E402


class SetupUpdateTests(_HomeSetupUpdateTests):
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


for _name in dir(_HomeSetupUpdateTests):  # every other test of SetupUpdateTests runs in test_setup_update_suw_stopped
    if _name.startswith("test") and _name not in vars(SetupUpdateTests):
        setattr(SetupUpdateTests, _name, None)
del _HomeSetupUpdateTests
