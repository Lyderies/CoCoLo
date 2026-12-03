"""CANCEL-EFFECTS: a cancel (Stop) injected inside a step of the wizard's run path is never swallowed by a catch-all."""
import io
import os
import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_wizard import effects, engine, inproc, steps  # noqa: E402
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


class StopOutsideTheRunTests(unittest.TestCase):
    __why_not_scenario__ = "Deterministic injection of Stop at the initialize and preload sites; the process-level path is root:test_engine_session."

    CONTAMINATED = "Setup stopped before changing anything: another copy of CoCoLo's code is already loaded (codex_agents.x). Start setup again from a fresh terminal."

    @requirements("CANCEL-1", why_not_scenario="Preload raising Contaminated (a Stop) on the engine's initialize path.")
    def test_a_contaminated_preload_gets_a_protocol_error_reply_not_a_crash(self):
        from test_engine_session import Client
        req_r, req_w = os.pipe()
        rep_r, rep_w = os.pipe()
        for fd in (req_r, req_w, rep_r, rep_w):
            self.addCleanup(lambda fd=fd: os.close(fd) if _open(fd) else None)

        def preload(check=None):
            raise inproc.Contaminated(1, self.CONTAMINATED, stderr=True)
        eng, client = engine.Engine(req_r, rep_w, preload=preload), Client(req_w, rep_r)
        eng.dispatch({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocol": engine.PROTOCOL}})
        reply = client.until(lambda m: m.get("id") == 1)
        self.assertIn("error", reply)
        self.assertEqual("unavailable", reply["error"]["data"]["code"], reply)
        self.assertIn("another copy of CoCoLo's code is already loaded", reply["error"]["message"])
        self.assertEqual("starting", eng.state)

    @requirements("CANCEL-1", why_not_scenario="Preload raising Contaminated in the direct wizard entry.")
    def test_a_contaminated_preload_in_the_direct_wizard_prints_the_plain_message(self):
        from unittest.mock import patch
        namespace = runpy.run_path(str(ROOT / "scripts/setup-wizard.py"), run_name="cancel_effects_entry_test")

        def preload(check=None):
            raise inproc.Contaminated(1, self.CONTAMINATED, stderr=True)
        err = io.StringIO()
        with patch("os.isatty", return_value=True), patch("signal.signal"), patch.object(namespace["flow"], "Wizard"), \
                patch.object(namespace["terminal"], "Terminal"), patch.object(namespace["terminal"], "terminal_colours", return_value={}), \
                patch.object(inproc, "preload", preload), patch("sys.stderr", err):
            status = namespace["main"]([])
        self.assertEqual(1, status)
        self.assertIn("Setup stopped before changing anything: another copy of CoCoLo's code is already loaded", err.getvalue())

    @requirements("CANCEL-1", why_not_scenario="A cancel inside an effects catch-all during an engine-run operation that had begun.")
    def test_a_cancel_in_an_effects_catch_all_reaches_the_engine_as_stopped_with_the_changed_text(self):
        from unittest.mock import patch

        class StubWizard:
            def __init__(self, term, **options):
                self.t, self.project, self.note, self.failed_any, self.providers_chosen = term, options["start"], {}, False, {}

            def main(self):
                effects.git_executable([])  # the catch-all inside must let the cancel through

            def cleanup(self):
                pass

            def changed_state(self):
                return "unknown"  # an operation had begun

            def plan_digest(self):
                return "d"
        req_r, req_w = os.pipe()
        rep_r, rep_w = os.pipe()
        for fd in (req_r, req_w, rep_r, rep_w):
            self.addCleanup(lambda fd=fd: os.close(fd) if _open(fd) else None)
        eng = engine.Engine(req_r, rep_w, preload=lambda check=None: None)
        eng.state, eng.run_id = "running", "r1"
        with patch.object(engine, "EngineWizard", StubWizard), patch.object(effects, "attest", side_effect=Stop(130)):
            result = eng.execute("setup.run", {"project": "/p"})
        self.assertEqual("stopped", result["status"])
        self.assertIn(engine.CHANGED_TEXT, result["summary"])


def _open(fd):
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main()
