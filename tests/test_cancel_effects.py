"""CANCEL-EFFECTS: a cancel (Stop) injected inside a step of the wizard's run path is never swallowed by a catch-all."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_wizard import effects, steps  # noqa: E402
from setup_wizard.terminal import Stop  # noqa: E402
from test_framework import requirements  # noqa: E402


class CancelIsNeverSwallowedTests(unittest.TestCase):
    __why_not_scenario__ = "Deterministic injection of Stop at the exact catch-all sites; the process-level cancel is root:test_engine_session."

    @requirements("CANCEL-1", why_not_scenario="Injects the cancel at the catch-all; engine_session covers the signal path.")
    def test_a_cancel_inside_git_executable_stops_the_step(self):
        with mock.patch.object(effects, "attest", side_effect=Stop(130)):
            with self.assertRaises(Stop):
                effects.git_executable([])

    @requirements("CANCEL-1", why_not_scenario="Injects the cancel at a second catch-all site.")
    def test_a_cancel_inside_projects_file_stops_the_step(self):
        with mock.patch.object(effects, "attest", side_effect=Stop(130)):
            with self.assertRaises(Stop):
                effects.projects_file()

    @requirements("CANCEL-1", why_not_scenario="Injects the cancel at a catch-all in steps.")
    def test_a_cancel_while_reading_a_file_in_steps_stops_the_step(self):
        with mock.patch("json.loads", side_effect=Stop(130)):
            with self.assertRaises(Stop):
                steps.routing_bridges(b"{}")

    @requirements("CANCEL-1", why_not_scenario="Pins the class relation the three sites depend on.")
    def test_stop_is_not_an_ordinary_exception(self):
        self.assertFalse(issubclass(Stop, Exception))
        self.assertTrue(issubclass(Stop, BaseException))


if __name__ == "__main__":
    unittest.main()
