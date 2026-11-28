"""Part 2 of the 0.8.76 split of test_setup_update_suw.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_setup_update_suw.py."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_framework import requirements  # noqa: E402
from test_setup_update_suw import SetupUpdateTests as _HomeSetupUpdateTests  # noqa: E402


class SetupUpdateTests(_HomeSetupUpdateTests):
    @requirements("SUW-1", why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_1_update_command_shows_no_unfinished_notice_for_its_own_hand_over(self):
        project = self.installed()
        code, screen = self.update(project, self.takeover_env())
        self.assertEqual(0, code, screen[-1500:])
        self.assert_hand_over_completed(" ".join(screen.split()))


for _name in dir(_HomeSetupUpdateTests):  # every other test of SetupUpdateTests runs in test_setup_update_suw
    if _name.startswith("test") and _name not in vars(SetupUpdateTests):
        setattr(SetupUpdateTests, _name, None)
del _HomeSetupUpdateTests
