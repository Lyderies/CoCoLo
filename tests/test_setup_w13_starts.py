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
if str(ROOT / "scripts") not in sys.path:  # After the standard library, as setup-wizard.py adds it.
    sys.path.append(str(ROOT / "scripts"))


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

    @requirements('ONE-4', why_not_scenario='Measurement of the wizard run in a pty with a counting stand-in python3; the run itself is the scenario.')
    def test_owner_tools_clone_cli_operations_and_the_path_helper_start_no_python(self):
        """ONE-4 (U1a): none of them is a Python start; each ran inside the wizard (ops.log, with its callable)."""
        starts = self.starts()
        clone_cli = str(ROOT / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration" / "cli.py") + " "
        own = [line[:150] for line in starts if "attest.py client-" in line or "attest.py scratch" in line
               or clone_cli in line or "setup-wizard.py --helper" in line]
        self.assertEqual([], own)
        ops = (self.base / "ops.log").read_text().splitlines()
        for needle in ("attest.py scratch setup-", "attest.py client-status", "attest.py client-ranges",
                       "cli.py learning-register", "cli.py learning-status", "setup-wizard.py --helper paths"):
            self.assertTrue(any(needle in line for line in ops), (needle, ops))
        sources = (self.base / "ops-sources.log").read_text().splitlines()
        self.assertTrue(all(str(ROOT) in line for line in sources), sources)  # every callable is this clone's

    @requirements('ONE-4', why_not_scenario='Measurement of the wizard run in a pty with a counting stand-in python3 and an audit hook in every process it starts.')
    def test_the_true_start_count_includes_launches_only_an_audit_hook_sees(self):
        """ONE-3 acceptance check (U1a): the stand-in python3 counts only launches that go through PATH. An audit hook
        sees only its own process, so each process the stand-in starts logs the Python launches IT makes (any
        interpreter path). The true count is the stand-in's plus every audited launch it did not see (nested package
        installers, U1b). Ratchet: no launch is added; U1b brings this to 2."""
        from collections import Counter
        starts = self.starts()
        launches = [(line.split(" ", 3) + [""] * 4)[3] for line in (self.base / "launches.log").read_text().splitlines()]
        key = lambda text: next((Path(part).name for part in text.split() if part.endswith(".py")), "-c")  # noqa: E731
        seen = Counter(key(start) for start in starts)
        unseen = Counter(key(launch) for launch in launches)
        extra = sum(max(0, count - seen[name]) for name, count in unseen.items())
        self.assertLessEqual(len(starts) + extra, 16, f"{len(starts)} counted + {extra} unseen:\n{launches}")

    @requirements('S37-W13r', why_not_scenario='Measurement of the wizard run in a pty with a counting stand-in python3; the run itself is the scenario.')
    def test_a_full_straight_set_up_starts_python_no_more_often_than_the_measured_floor(self):
        starts = self.starts()
        self.assertLessEqual(len(starts), 7, f"{len(starts)} Python starts:\n{self.listing(starts)}")


class InProcessOperationTests(unittest.TestCase):
    """ONE-4, ONE-6, ONE-9a: the wrapper and the pre-effect gate of the operations that run in the wizard's process."""

    @requirements('ONE-9a', why_not_scenario='The wrapper is called directly with a signal sent to this process; the pty runs prove the rest.')
    def test_a_cancellation_during_a_call_is_never_an_ordinary_return_or_a_next_step(self):
        import os
        import signal
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop

        def engine_handler(signum, frame):
            raise Stop(130)

        def swallowing_tool(args):
            try:
                os.kill(os.getpid(), signal.SIGTERM)
                signal.pthread_sigmask(signal.SIG_BLOCK, set())
            except Exception:  # a tool that catches everything
                pass
            return 0  # and returns normally
        previous = signal.signal(signal.SIGTERM, engine_handler)
        try:
            with self.assertRaises(Stop):
                inproc.guarded(swallowing_tool, [])
            self.assertIs(engine_handler, signal.getsignal(signal.SIGTERM))  # the engine's handler is back, unchanged
        finally:
            signal.signal(signal.SIGTERM, previous)

    @requirements('ONE-4', why_not_scenario='The wrapper is called directly; the pty runs prove the wizard uses it.')
    def test_a_call_keeps_its_exit_status_its_streams_and_leaves_no_state_behind(self):
        import os
        import sys
        from setup_wizard import inproc
        before = (dict(os.environ), os.getcwd(), list(sys.argv), sys.stdout, sys.stderr)

        def tool(args):
            os.environ["ONE4_LEAK"] = "1"
            os.chdir("/")
            sys.argv.append("x")
            print("out", *args)
            print("err", file=sys.stderr)
            sys.exit(3)
        self.assertEqual((3, b"out a b\n", b"err\n"), inproc.guarded(tool, ["a", "b"]))
        self.assertEqual(before, (dict(os.environ), os.getcwd(), list(sys.argv), sys.stdout, sys.stderr))
        self.assertEqual((2, b"", b"unknown owner tool\n"), inproc.real("tool", ["nonsense"]))  # the process's own reply
        with self.assertRaises(ValueError):  # learning-serve replaces its process (execv): never in-process
            inproc.execute("cli", ["learning-serve"])

    @requirements('ONE-6', why_not_scenario='The wizard method is called directly with its marking and its terminal replaced.')
    def test_the_project_is_marked_unproven_before_an_in_process_cli_call_or_the_call_does_not_start(self):
        from setup_wizard import flow
        from setup_wizard.terminal import Stop
        order = []

        class Screen:
            last_out = None

            def run_inproc(self, *args, **kwargs):
                order.append("call")
                return 0
        wizard = flow.Wizard.__new__(flow.Wizard)
        wizard.t, wizard.project, wizard.py, wizard.bytecode_unproven, wizard.logdir = Screen(), "/p", "/py", set(), None
        wizard.record_unproven = lambda project: order.append("mark " + project)
        wizard.run_owner_cli("Registering", "learning-register", "--project-root", "/p")
        self.assertEqual(["mark /p", "call"], order)

        def refuse(project):
            raise Stop(1, "could not mark")
        wizard.record_unproven = refuse
        order.clear()
        with self.assertRaises(Stop):
            wizard.run_owner_cli("Registering", "learning-register", "--project-root", "/p")
        self.assertEqual([], order)  # the call never started


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for case in (VersionCheckLivesInTheWizardTests, InProcessOperationTests, SetupPythonStartsTests):
        for name in loader.getTestCaseNames(case):
            if name in case.__dict__:
                suite.addTest(case(name))
    return suite


if __name__ == "__main__":
    unittest.main()
