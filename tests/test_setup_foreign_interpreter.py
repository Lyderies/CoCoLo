"""CI 0.8.78 (SETUP-FOREIGN-PY): the in-process setup tests also pass when the test process is NOT the trusted interpreter.

On CI the toolcache Python lies outside the trusted installation folders, so the trusted interpreter (which builds the
project's verified bytecode in subprocess steps) is another file than the test process. This module simulates that on any
machine: the process's bytecode identity differs and the direct driver reports a foreign interpreter."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import wizard_direct_driver  # noqa: E402
import setup_straight_support  # noqa: E402
from test_framework import requirements  # noqa: E402


class ForeignInterpreterSetupTests(setup_straight_support.SetupStraightSupport):
    # A project install on an initialized machine, not a first-use machine.
    established_home_tests = setup_straight_support.SetupStraightSupport.established_home_tests | frozenset({
        "test_a_straight_set_up_installs_and_verifies_when_the_test_process_is_not_the_trusted_interpreter",
    })

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "packages/codex-agents/native-package/.codex/orchestration"))
        import bytecode_runtime
        original = bytecode_runtime._identity

        def other_identity():
            found = original()
            found["version"] += " (toolcache)"
            return found

        for patch in (mock.patch.object(bytecode_runtime, "_identity", other_identity),
                      mock.patch.object(wizard_direct_driver, "foreign_interpreter", lambda: True, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    @requirements('SETUP-FOREIGN-PY', why_not_scenario='A full in-process straight set-up is the scenario.')
    def test_a_straight_set_up_installs_and_verifies_when_the_test_process_is_not_the_trusted_interpreter(self):
        project = self.to_fresh_choice()
        self.send("\r")  # Set up
        self.expect("Codex children")
        self.send(" \r")
        self.expect("Looks right")
        self.send("\r")
        self.expect("Commit now")
        self.send("\r")
        self.expect("Not now")
        self.send("\x1b[B\r")
        code = self.finish(timeout=90)
        screen = self.plain(self.transcript)
        self.assertEqual(0, code, screen[-1500:])
        self.assertNotIn("holds a file, folder or link", screen)
        self.assertNotIn("installed files ignored", screen)
        self.assertTrue((project / ".codex" / "orchestration" / "cli.py").is_file())


OWN = "test_a_straight_set_up_installs_and_verifies_when_the_test_process_is_not_the_trusted_interpreter"
for _name in dir(ForeignInterpreterSetupTests):  # the inherited tests are run by their own modules
    if _name.startswith("test_") and _name != OWN:
        setattr(ForeignInterpreterSetupTests, _name, None)


def load_tests(loader, tests, pattern):
    """Only this module's own test: the inherited terminal tests are run by their own modules."""
    return loader.loadTestsFromName("ForeignInterpreterSetupTests.test_a_straight_set_up_installs_and_verifies_when_the_test_process_is_not_the_trusted_interpreter",
                                    sys.modules[__name__])


if __name__ == "__main__":
    unittest.main()
