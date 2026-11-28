"""Part 2 of the 0.8.76 split of test_setup_update_failures.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_setup_update_failures.py."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_setup_update_failures import SetupUpdateTests as _HomeSetupUpdateTests  # noqa: E402


class SetupUpdateTests(_HomeSetupUpdateTests):
    def test_U6_a_client_that_is_not_signed_in_stops_the_update_and_changes_nothing(self):
        project = self.installed()
        manifest = project / ".codex" / "orchestration" / "install-manifest.json"
        before = manifest.read_bytes()
        (self.fakes / "claude").write_text(
            '#!/bin/sh\necho \'{"loggedIn": false, "subscriptionType": "max", "authMethod": "x"}\'\n')
        code, screen = self.update(project)
        self.assertEqual(1, code)
        self.assertIn("claude: installed but not signed in", screen)
        self.assertEqual(before, manifest.read_bytes())
        self.assertEqual(0, self.attested())

    def test_U6_the_update_stops_at_the_first_failed_step_and_runs_nothing_after_it(self):
        project = self.installed()
        self.make_newer(project)
        commits = self.commit_count(project)
        code, screen = self.update(project, {"FAKE_FAIL": "1"})  # the install's apply fails
        self.assertEqual(1, code)
        self.assertIn("The update stopped", screen)
        self.assertNotIn('Update the install and walk through every step', screen)
        self.assertEqual(0, self.attested())  # no billing, profile or commands after the failure
        self.assertNotRegex(screen, r"OK\s+\d\. Collector:")
        self.assertEqual(commits, self.commit_count(project))


for _name in dir(_HomeSetupUpdateTests):  # every other test of SetupUpdateTests runs in test_setup_update_failures
    if _name.startswith("test") and _name not in vars(SetupUpdateTests):
        setattr(SetupUpdateTests, _name, None)
del _HomeSetupUpdateTests
