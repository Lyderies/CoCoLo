"""S37-W13: how many times one full set-up run starts COCOLO's Python, counted by the test's stand-in python3.

Target 5 (an expected failure until it is met); today's safe count is pinned so no new start slips in. Every
remaining start and the reason it stays is in docs/requirements/s37i/STATUS.md."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import SetupStraightSupport  # noqa: E402
from setup_update_support import SetupUpdateSupport  # noqa: E402
from test_setup_sh import WizardTerminalTests  # noqa: E402
from test_framework import requirements  # noqa: E402


ROOT = Path(__file__).resolve().parent.parent


class VersionCheckLivesInTheWizardTests(unittest.TestCase):
    """S37-W13: the launcher no longer spends a Python start on the version check; the wizard makes it first."""

    @requirements('S37-W13r', why_not_scenario='The launcher and wizard file are read as text, or run once under an old Python; the full-run count is the scenario test below.')
    def test_the_launcher_starts_python_only_to_run_the_wizard(self):
        launcher = (ROOT / "setup.sh").read_text(encoding="utf-8")
        self.assertNotIn("sys.version_info", launcher)
        self.assertIn('exec "$PY" "${PYF[@]}" "$ROOT_DIR/scripts/setup-wizard.py" "$@"', launcher)

    @requirements('S37-W13r', why_not_scenario='The launcher and wizard file are read as text, or run once under an old Python; the full-run count is the scenario test below.')
    def test_an_older_python_is_refused_plainly_by_the_wizard_before_anything_else_loads(self):
        import subprocess
        old = next((p for p in ("/usr/bin/python3", "/usr/bin/python") if Path(p).exists() and subprocess.run(
            [p, "-I", "-c", "import sys; sys.exit(sys.version_info < (3, 14))"], capture_output=True).returncode == 1), None)
        if old is None:
            self.skipTest("no Python older than 3.14 on this machine")
        done = subprocess.run([old, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null",
                               str(ROOT / "scripts" / "setup-wizard.py")], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertTrue(done.stderr.startswith("CoCoLo needs Python 3.14 or newer; this computer has "), done.stderr)
        self.assertTrue(done.stderr.endswith(". Install Python 3.14, then run setup again.\n"), done.stderr)

    @requirements('PY-MIN', why_not_scenario='The wizard file is run once under an interpreter older than 3.14; the setup scenario tests cover the normal path.')
    def test_an_interpreter_older_than_3_14_is_refused_with_the_minimum_and_its_own_version(self):
        import subprocess
        old = next((p for p in ("/usr/bin/python3", "/usr/bin/python") if Path(p).exists() and subprocess.run(
            [p, "-I", "-c", "import sys; sys.exit(0 if sys.version_info < (3, 14) else 1)"], capture_output=True).returncode == 0), None)
        if old is None:
            self.skipTest("no Python older than 3.14 on this machine")
        have = subprocess.run([old, "-I", "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
                              capture_output=True, text=True).stdout.strip()
        done = subprocess.run([old, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null",
                               str(ROOT / "scripts" / "setup-wizard.py")], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertEqual(f"CoCoLo needs Python 3.14 or newer; this computer has {have}. Install Python 3.14, then run setup again.\n",
                         done.stderr)

    @requirements('PY-MIN', why_not_scenario='Project and workflow files are read as text.')
    def test_every_pyproject_and_workflow_names_python_3_14(self):
        import re
        for path in (ROOT / "pyproject.toml", ROOT / "packages" / "claude-agents" / "pyproject.toml"):
            self.assertIn('requires-python = ">=3.14"', path.read_text(encoding="utf-8"), str(path))
        for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            versions = re.findall(r'python-version:\s*"?([0-9.]+)"?', text)
            if re.search(r'\bpython3?\b', re.sub(r'actions/setup-python', '', text)):  # every workflow that runs Python
                self.assertIn("actions/setup-python", text, path.name)
            self.assertEqual({"3.14"}, set(versions), path.name)
            self.assertEqual(text.count("actions/setup-python"), len(versions), path.name)

    @requirements('PY-MIN', why_not_scenario='Each owner command file is run once under an interpreter older than 3.14.')
    def test_standalone_owner_commands_refuse_an_older_python_before_their_bootstrap(self):
        import subprocess
        old = next((p for p in ("/usr/bin/python3", "/usr/bin/python") if Path(p).exists() and subprocess.run(
            [p, "-I", "-c", "import sys; sys.exit(0 if sys.version_info < (3, 14) else 1)"], capture_output=True).returncode == 0), None)
        if old is None:
            self.skipTest("no Python older than 3.14 on this machine")
        for name in ("attest.py", "install.py"):
            with self.subTest(name):
                done = subprocess.run([old, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", str(ROOT / "scripts" / name)],
                                      capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(1, done.returncode, done.stderr)
                self.assertTrue(done.stderr.startswith("CoCoLo needs Python 3.14 or newer; this computer has "), done.stderr)
                self.assertTrue(done.stderr.endswith(". Install Python 3.14, then run setup again.\n"), done.stderr)

    @requirements('S37-W13r', why_not_scenario='The launcher and wizard file are read as text, or run once under an old Python; the full-run count is the scenario test below.')
    def test_the_version_guard_comes_before_the_bootstrap_in_the_wizard_file(self):
        text = (ROOT / "scripts" / "setup-wizard.py").read_text(encoding="utf-8")
        self.assertLess(text.index("version_info"), text.index("bytecode_runtime.py"))


class SetupPythonStartsTests(WizardTerminalTests):
    """The REAL terminal driver: bash setup.sh in a pty, the stand-in python3 first on PATH logging every real start
    (not the in-process driver, which emulates launches and writes a synthesized launcher log)."""

    to_fresh_choice = SetupStraightSupport.to_fresh_choice
    straight_set_up = SetupStraightSupport.straight_set_up
    plain = SetupUpdateSupport.__dict__["plain"]

    def starts(self):
        """The argument lists of every Python start of one full straight set-up (one entry per start)."""
        project, code, screen = self.straight_set_up()
        self.assertEqual(0, code, screen[-1500:])
        starts = []
        for line in self.py_full.read_text().splitlines():
            if line.startswith("-I -B -S"):  # every start carries the isolation flags (assert_python_isolated)
                starts.append(line)
            elif starts:  # the rest of an inline -c program
                starts[-1] += " " + line
        return starts

    @staticmethod
    def listing(starts):
        keep = lambda text: " ".join(part.rsplit("/", 1)[-1] if part.startswith("/") else part for part in text.split())  # noqa: E731
        return "\n".join(f"{n + 1}: {keep(line.split('exit(module.', 1)[-1])[:130]}" for n, line in enumerate(starts))

    @unittest.expectedFailure  # not tied to the requirement: it stays unmet, see docs/requirements/s37i/STATUS.md
    def test_a_full_straight_set_up_starts_python_at_most_five_times(self):
        starts = self.starts()
        self.assertLessEqual(len(starts), 5, f"{len(starts)} Python starts:\n{self.listing(starts)}")

    @requirements('S37-W13r', why_not_scenario='Measurement of the wizard run in a pty with a counting stand-in python3; the run itself is the scenario.')
    def test_a_full_straight_set_up_starts_python_no_more_often_than_the_measured_floor(self):
        starts = self.starts()
        self.assertLessEqual(len(starts), 17, f"{len(starts)} Python starts:\n{self.listing(starts)}")


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for case in (VersionCheckLivesInTheWizardTests, SetupPythonStartsTests):
        for name in loader.getTestCaseNames(case):
            if name in case.__dict__:
                suite.addTest(case(name))
    return suite


if __name__ == "__main__":
    unittest.main()
