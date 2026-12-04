"""Part 2 of the 0.8.76 split of test_setup_update_service.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_setup_update_service.py."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_setup_update_service import SetupUpdateTests as _HomeSetupUpdateTests  # noqa: E402


class SetupUpdateTests(_HomeSetupUpdateTests):
    def test_U8_a_service_that_cannot_start_stops_the_update_with_its_reason(self):
        project = self.installed()
        code, screen = self.update(project, {"FAKE_START": '{"ready": false, "reason_code": "project_service_other_version"}'})
        self.assertEqual(1, code)
        self.assertIn("project_service_other_version", screen)
        self.assertEqual(0, self.attested())  # stopped at the collector step


for _name in dir(_HomeSetupUpdateTests):  # every other test of SetupUpdateTests runs in test_setup_update_service
    if _name.startswith("test") and _name not in vars(SetupUpdateTests):
        setattr(SetupUpdateTests, _name, None)
del _HomeSetupUpdateTests
