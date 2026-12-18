"""Part 2 of the 0.8.76 split of test_setup_update_b4t.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_setup_update_b4t.py."""

import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_update_support import REGISTERED  # noqa: E402
from test_setup_update_b4t import SetupUpdateTests as _HomeSetupUpdateTests  # noqa: E402


class SetupUpdateTests(_HomeSetupUpdateTests):
    def test_B4t_the_busy_takeover_finishes_before_install_and_completes_after_service_start(self):
        project = self.installed()
        plan = json.dumps(dict(ready=True, children_running=True, would_replace=True, refused=False,
            takeover=dict(takeover='planned', children=1, other_children=0, service_version='0.8.66',
                          records_upgrade=False)))
        reply = json.dumps(dict(ready=True, takeover=True, phase='account_done', predecessor_version='0.8.66',
                                successor_version='0.8.67', runs=1, lost=1, finished_kept=2, killed=False))
        code, screen = self.update(project, {**REGISTERED, 'FAKE_CHILDREN': plan, 'FAKE_TAKEOVER': reply})
        self.assertEqual(0, code, screen[-1500:])
        flat = ' '.join(screen.split())
        self.assertIn('The update may end up to 1 child run as lost, including runs that replace those currently '
                      'running', flat)
        self.assertNotIn('that run ends as lost', flat)
        self.assertIn('Finished results are kept and can still be recorded', flat)
        self.assertIn('1 child run ended (lost, ended by the update). 2 finished results kept.', flat)
        self.assertNotIn('try again when none is running', flat)
        calls = (self.base / 'register.log').read_text().splitlines()
        stops = [i for i, call in enumerate(calls) if 'learning-update-takeover' in call]
        self.assertEqual(3, len(stops), calls)
        self.assertIn('--action run', calls[stops[0]])
        self.assertIn('--action installed', calls[stops[1]])
        self.assertIn('--action complete', calls[stops[2]])
        self.assertLess(stops[0], next(i for i, call in enumerate(calls) if 'learning-register' in call))
        self.assertLess(next(i for i, call in enumerate(calls) if 'learning-start-project-service' in call), stops[2])

    def test_UPDFIX_3_a_refused_project_is_not_remembered(self):
        project = self.installed()
        listed = self.home / ".local" / "state" / "codex-agents" / "installer" / "setup-projects"
        listed.write_text("")
        code, _ = self.update(project, {**REGISTERED, "FAKE_CHILDREN": self.REFUSED})
        self.assertEqual(1, code)
        self.assertEqual("", listed.read_text())


for _name in dir(_HomeSetupUpdateTests):  # every other test of SetupUpdateTests runs in test_setup_update_b4t
    if _name.startswith("test") and _name not in vars(SetupUpdateTests):
        setattr(SetupUpdateTests, _name, None)
del _HomeSetupUpdateTests
