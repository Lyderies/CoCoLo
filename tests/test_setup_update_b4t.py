"""S1: one-step update and scripted setup, part update_b4t (split from test_setup_update by test class, decision 423 precedent).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):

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
        self.assertIn('that run ends as lost', flat)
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


    def test_B4t_a_predecessor_that_becomes_unverified_is_refused_before_any_write(self):
        # Review r1 MED: the check is repeated right before the installer's --apply (step 4's first write).
        project = self.installed()
        before = self.snapshot(project)
        applies = self.py_full.read_text().count("--apply")
        code, screen = self.update(project, {**REGISTERED, "FAKE_CHILDREN": self.NOT_REFUSED,
                                             "FAKE_CHILDREN_LATER": self.REFUSED})
        flat = " ".join(screen.split())
        self.assertEqual(1, code, screen[-1500:])
        self.assertIn("predecessor_unverified", flat)
        self.assertIn("the running version could not be confirmed", flat)
        self.assertEqual(before, self.snapshot(project))
        self.assertEqual(applies, self.py_full.read_text().count("--apply"))  # the installer never wrote
        calls = (self.base / "register.log").read_text().splitlines()
        self.assertEqual(2, len(calls))  # step 2's check and the one before --apply; nothing registered
        self.assertTrue(all("learning-update-check" in call for call in calls))
        self.assertEqual(0, self.attested())


    def test_B4t_a_failed_service_stop_is_resumable_before_the_installer_writes(self):
        project = self.installed()
        before = self.snapshot(project)
        plan = json.dumps(dict(ready=True, refused=False, children_running=True, would_replace=True,
                               takeover=dict(takeover='planned', records_upgrade=False)))
        reply = json.dumps(dict(ready=False, takeover=True, phase='hint_withdrawn', reason_code='service_stop_failed',
            error="The update stopped partway (service_stop_failed): this project's old service was told to stop, and 1 child run ended as lost. Run ./setup.sh --update to finish."))
        code, screen = self.update(project, {'FAKE_CHILDREN': plan, 'FAKE_TAKEOVER': reply})
        flat = " ".join(screen.split())
        self.assertEqual(1, code, screen[-1500:])
        self.assertIn('service_stop_failed', flat)
        self.assertIn('old service was told to stop, and 1 child run ended as lost', flat)
        self.assertIn('./setup.sh --update', flat)
        self.assertNotIn('nothing was changed', flat)
        self.assertNotIn('Nothing was changed', flat)
        self.assertEqual(before, self.snapshot(project))


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
