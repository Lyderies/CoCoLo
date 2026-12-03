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

    def test_B4t_a_predecessor_that_becomes_unverified_is_refused_before_any_write(self):
        # Review r1 MED: the check is repeated right before the installer's --apply (step 4's first write).
        project = self.installed()
        before = self.snapshot(project)
        applies = self.apply_count()  # ONE-4 (U1b): the installer's calls are in ops.log
        code, screen = self.update(project, {**REGISTERED, "FAKE_CHILDREN": self.NOT_REFUSED,
                                             "FAKE_CHILDREN_LATER": self.REFUSED})
        flat = " ".join(screen.split())
        self.assertEqual(1, code, screen[-1500:])
        self.assertIn("predecessor_unverified", flat)
        self.assertIn("the running version could not be confirmed", flat)
        self.assertEqual(before, self.snapshot(project))
        self.assertEqual(applies, self.apply_count())  # the installer never wrote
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
