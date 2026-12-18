"""S37-W13: how many times one full set-up run starts COCOLO's Python, counted by the test's stand-in python3.

Target 5 (an expected failure until it is met); today's safe count is pinned so no new start slips in. Every
remaining start and the reason it stays is in docs/requirements/s37i/STATUS.md."""
import contextlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import SetupStraightSupport  # noqa: E402
from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402
from test_setup_sh import WizardTerminalTests  # noqa: E402
from test_framework import requirements  # noqa: E402
from setup_fixture_state import under_fixture_guard_state  # noqa: E402


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:  # After the standard library, as setup-wizard.py adds it.
    sys.path.append(str(ROOT / "scripts"))


@contextlib.contextmanager
def private_account(install):
    """D1727: an install choice prepares the owner state under the account home. These tests run the installer
    transaction in this process with its collaborators recorded; the subject is the transaction, not a fresh account,
    so the product creates its (0700) state in a private temporary account home, never the real one (a CI runner has
    none, and test_setup_sh forbids a test from creating it)."""
    with tempfile.TemporaryDirectory() as account, \
            mock.patch.object(install.attest.host_paths, "account_home", return_value=Path(os.path.realpath(account))), \
            mock.patch.dict(os.environ, {"XDG_STATE_HOME": ""}):
        yield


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
    @under_fixture_guard_state  # D1727: the subject is the interpreter, not the account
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
    @under_fixture_guard_state  # D1727: the subject is the interpreter, not the account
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

    # These scenarios start after machine initialization (a project install, not a first-use machine).
    established_home_tests = WizardTerminalTests.established_home_tests | frozenset({
        "test_a_full_straight_set_up_starts_python_at_most_twice",
        "test_an_update_adds_at_most_one_python_start",
        "test_owner_tools_clone_cli_operations_and_the_path_helper_start_no_python",
    })

    to_fresh_choice = SetupStraightSupport.to_fresh_choice
    straight_set_up = SetupStraightSupport.straight_set_up
    plain = SetupUpdateSupport.__dict__["plain"]
    real_install = SetupUpdateSupport.real_install

    def installed(self):
        """A REAL install, never the run's snapshot (TFAST3-B-2): this test counts Python starts of the update, so the
        project it starts from must be exactly what a wizard install leaves, not a copy rewritten by the snapshot."""
        return self.real_install()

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

    def whole_count(self):
        """Every Python start of the run, through every descendant and any interpreter path (starts.log), services
        excluded by name; a launch that could not be instrumented fails the check."""
        from inproc_shim import count_starts, unknown_starts
        self.assertEqual([], unknown_starts(self.base))
        return count_starts(self.base / "starts.log")

    @requirements('ONE-3', why_not_scenario='Measurement of a whole set-up run in a pty; every Python start logs itself, by any path.')
    def test_a_full_straight_set_up_starts_python_at_most_twice(self):
        """ONE-3 (U1b): the wizard and the fresh-process bytecode proof, nothing else."""
        self.starts()
        found = self.whole_count()
        self.assertLessEqual(len(found), 2, f"{len(found)} Python starts:\n" + (self.base / "starts.log").read_text()[:3000])

    @requirements('ONE-3', why_not_scenario='Measurement of an update run in a pty; every Python start logs itself, by any path.')
    def test_an_update_adds_at_most_one_python_start(self):
        """ONE-3 (U1b): beyond the wizard's own start, an update starts only the bytecode proof."""
        project = self.installed()
        (self.base / "starts.log").unlink()
        self.attest_count = self.base / "attest.count"
        self.start(project, {**REGISTERED, "FAKE_ATTEST": str(self.attest_count)}, argv=["--update", str(project)])
        self.assertEqual(0, self.finish(timeout=90), self.plain(self.transcript)[-1500:])
        found = self.whole_count()
        self.assertLessEqual(len(found) - 1, 1, (self.base / "starts.log").read_text()[:3000])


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


    @requirements('ONE-9a', why_not_scenario='The real CLI step is called under the wrapper with a signal sent to this process.')
    def test_a_cancellation_inside_the_real_collector_start_cannot_let_the_service_start_continue(self):
        import argparse
        import os
        import signal
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop
        module = inproc.load_cli()
        later: list = []
        namespace = argparse.Namespace(state_root=None, project_root=None)

        def interrupted(*_a, **_k):
            os.kill(os.getpid(), signal.SIGTERM)
            signal.pthread_sigmask(signal.SIG_BLOCK, set())

        def cli_path(args):  # learning-start-project-service's order: the collector first, then the service
            module._start_collector_quietly(namespace)  # its own `except Exception: pass` is in the way
            later.append("_start_project_host")
            return 0
        saved = module.ensure_collector, module.CollectorPaths
        module.ensure_collector, module.CollectorPaths = interrupted, lambda root: None
        previous = signal.signal(signal.SIGTERM, lambda signum, frame: (_ for _ in ()).throw(Stop(130)))
        try:
            with self.assertRaises(Stop):
                inproc.guarded(cli_path, [])
            self.assertEqual([], later)
            # nested wrappers, SystemExit and KeyboardInterrupt: still a cancellation, still no later step
            for swallow in ("BaseException", "SystemExit"):
                later.clear()

                def wrapper(args, swallow=swallow):
                    try:
                        module._start_collector_quietly(namespace)
                    except (BaseException if swallow == "BaseException" else SystemExit):
                        pass
                    inproc.checkpoint()  # the checkpoint every later change passes
                    later.append("changed")
                    raise SystemExit(0)
                with self.assertRaises(Stop):
                    inproc.guarded(wrapper, [])
                self.assertEqual([], later, swallow)
            with self.assertRaises(KeyboardInterrupt):
                inproc.guarded(lambda args: (_ for _ in ()).throw(KeyboardInterrupt()), [])
        finally:
            signal.signal(signal.SIGTERM, previous)
            module.ensure_collector, module.CollectorPaths = saved

    @requirements('ONE-9a', why_not_scenario='The wrapper is called directly with a failing setup.')
    def test_a_failure_during_setup_restores_every_descriptor_and_stream(self):
        import os
        import sys
        import tempfile
        from setup_wizard import inproc
        with tempfile.TemporaryDirectory() as folder:
            before = (len(os.listdir("/dev/fd")), tuple((os.fstat(n).st_dev, os.fstat(n).st_ino) for n in (0, 1, 2)), sys.stdin, sys.stdout, sys.stderr)
            with self.assertRaises(OSError):  # the error file cannot be opened, after descriptor 1 was already redirected
                inproc.guarded(lambda args: 0, [], out_path=os.path.join(folder, "out"),
                               err_path=os.path.join(folder, "missing", "err"))
            after = (len(os.listdir("/dev/fd")), tuple((os.fstat(n).st_dev, os.fstat(n).st_ino) for n in (0, 1, 2)), sys.stdin, sys.stdout, sys.stderr)
            self.assertEqual(before, after)

    @requirements('ONE-4', why_not_scenario='The origin check is called directly with planted modules.')
    def test_modules_loaded_from_an_installed_runtime_or_another_checkout_stop_the_call(self):
        import types
        from unittest import mock
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop
        inproc.load_cli()
        inproc.check_origins(record=True)
        self.assertIn("cocolo_clone_cli", inproc.ORIGINS)  # the loaded CLI and its package are recorded
        for where in ("/installed/project/.codex/orchestration/codex_agents/x.py", "/other/checkout/codex_agents/y.py"):
            planted = types.ModuleType("codex_agents.planted")
            planted.__file__ = where
            with mock.patch.dict("sys.modules", {"codex_agents.planted": planted}):
                with self.assertRaises(Stop):
                    inproc.check_origins()

    @requirements('ONE-4', why_not_scenario='The operation boundary is called directly with a recording sink.')
    def test_every_operation_is_logged_once_with_sanitized_argv_outcome_and_duration(self):
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop
        records: list = []
        old = inproc.sink, inproc.hook
        inproc.sink = records.append
        try:
            inproc.hook = None
            inproc.execute("tool", ["nonsense"])
            self.assertEqual(["started", "exit 2"], [r["outcome"] for r in records])
            self.assertEqual("tool nonsense", records[-1]["op"])
            self.assertIsInstance(records[-1]["seconds"], float)
            self.assertEqual("--token *** x", inproc.sanitized(["--token", "abc", "x"]))
            records.clear()

            def die(*_a):
                raise Stop(130)
            inproc.hook = die
            with self.assertRaises(Stop):
                inproc.execute("tool", ["nonsense"])
            self.assertTrue(records[-1]["outcome"].startswith("interrupted"), records)
        finally:
            inproc.sink, inproc.hook = old

    @requirements('ONE-4', why_not_scenario='Three generations of real interpreters are started through the shim.')
    def test_the_start_counter_follows_a_three_generation_launch_chain_by_absolute_path(self):
        import os
        import subprocess
        import tempfile
        from inproc_shim import count_starts
        from test_setup_sh import TRUSTED_PY
        if TRUSTED_PY is None:
            self.skipTest("no trusted Python")
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            flags = "['-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null']"
            (folder / "g3.py").write_text("pass\n")
            (folder / "g2.py").write_text(f"import subprocess, sys\nsubprocess.run([sys.executable, *{flags}, {str(folder / 'g3.py')!r}], check=True)\n")
            (folder / "g1.py").write_text(f"import subprocess, sys\nsubprocess.run([sys.executable, *{flags}, {str(folder / 'g2.py')!r}], check=True)\n")
            env = dict(os.environ, COCOLO_SHIM_BASE=str(folder))
            env.pop("COCOLO_SHIM_GEN", None)
            shim = str(Path(__file__).resolve().parent / "inproc_shim.py")
            subprocess.run([TRUSTED_PY, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", shim, "--audit",
                            str(folder / "g1.py")], check=True, env=env)
            found = count_starts(folder / "starts.log")
            self.assertEqual({1, 2, 3}, {gen for gen, _pid in found}, found)
            self.assertEqual(3, len(found))


    @requirements('ONE-9a', why_not_scenario='The wrapper is called directly with its working folder already removed.')
    def test_a_removed_working_folder_never_leaves_cancellation_signals_blocked(self):
        import os
        import signal
        import tempfile
        from setup_wizard import inproc
        held = lambda: signal.pthread_sigmask(signal.SIG_BLOCK, set())  # noqa: E731
        before, here = held(), os.getcwd()
        folder = tempfile.mkdtemp()
        try:
            os.chdir(folder)
            os.rmdir(folder)
            self.assertEqual(0, inproc.guarded(lambda args: 0, [])[0])
            self.assertEqual(before, held())
        finally:
            os.chdir(here)

    @requirements('ONE-9a', why_not_scenario='The wrapper is called directly with a state it cannot put back.')
    def test_a_restore_that_fails_is_reported_not_a_normal_return(self):
        import os
        import shutil
        import signal
        import tempfile
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop
        held = lambda: signal.pthread_sigmask(signal.SIG_BLOCK, set())  # noqa: E731
        before, here = held(), os.getcwd()
        folder = tempfile.mkdtemp()
        try:
            os.chdir(folder)

            def tool(args):
                os.chdir("/")
                shutil.rmtree(folder)  # the folder to return to is gone
                return 0
            with self.assertRaises(Stop):
                inproc.guarded(tool, [])
            self.assertEqual(before, held())
        finally:
            os.chdir(here)

    @staticmethod
    def start_logs(folder):
        """unknown.log and starts.log, bounded and with the home path scrubbed (run 8 R8-2 diagnostic)."""
        parts = []
        for name in ("unknown.log", "starts.log"):
            try:
                text = (Path(folder) / name).read_text(errors="replace")
            except OSError as exc:
                text = "<unreadable: %s>" % exc.__class__.__name__
            parts.append("--- %s ---\n%s" % (name, text[:3000]))
        return "\n".join(parts).replace(str(Path.home()), "~").replace(str(folder), "<folder>")

    @requirements('ONE-4', why_not_scenario='Real interpreters are started through the shim by every launch call.')
    def test_the_start_counter_counts_each_launch_once_whatever_call_flags_or_path_made_it(self):
        import os
        import subprocess
        import tempfile
        from inproc_shim import count_starts, unknown_starts
        from test_setup_sh import TRUSTED_PY
        if TRUSTED_PY is None:
            self.skipTest("no trusted Python")
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "leaf.py").write_text("pass\n")
            leaf = str(folder / "leaf.py")
            (folder / "g1.py").write_text(
                "import os, subprocess, sys\n"
                f"leaf = {leaf!r}\n"
                "subprocess.Popen([sys.executable, '-I', leaf], close_fds=False).wait()\n"  # posix_spawn inside Popen
                "os.waitpid(os.posix_spawn(sys.executable, [sys.executable, '-I', '-u', leaf], os.environ), 0)\n"
                "os.waitpid(os.posix_spawnp(sys.executable, [sys.executable, '-I', '-S', leaf], os.environ), 0)\n"
                "subprocess.run([sys.executable, '-I', '-m', 'this'], stdout=subprocess.DEVNULL)\n")
            env = dict(os.environ, COCOLO_SHIM_BASE=str(folder))
            env.pop("COCOLO_SHIM_GEN", None)
            shim = str(Path(__file__).resolve().parent / "inproc_shim.py")
            subprocess.run([TRUSTED_PY, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", shim, "--audit",
                            str(folder / "g1.py")], check=True, env=env)
            found = count_starts(folder / "starts.log")
            self.assertEqual(4, len(found), (folder / "starts.log").read_text())  # g1 + three leaves, none twice
            self.assertEqual(1, len(unknown_starts(folder)), self.start_logs(folder))  # `-m` cannot be rewritten: counted as unknown, never missed

    @requirements('ONE-3', why_not_scenario='One audit child with a Popen stand-in that spawns through the wrapped os.posix_spawn, as CPython 3.13+ on Linux does.')
    def test_a_launch_that_passes_through_popen_and_posix_spawn_is_recorded_once(self):
        """Run 9 R8-2: on Linux one `-m` launch is rewritten by the Popen wrapper and again by the posix_spawn wrapper under it."""
        import subprocess
        import tempfile
        from inproc_shim import unknown_starts
        from test_setup_sh import TRUSTED_PY
        if TRUSTED_PY is None:
            self.skipTest("no trusted Python")
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "g1.py").write_text(
                "import os, subprocess, sys\n"
                f"sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})\n"
                "def nested(self, args, *a, **k):\n"  # stands in for Popen's own posix_spawn call
                "    pid = os.posix_spawn(args[0], list(args), os.environ)\n"
                "    os.waitpid(pid, 0)\n"
                "subprocess.Popen.__init__ = nested\n"
                "import inproc_shim\n"
                "inproc_shim.instrument(__import__('pathlib').Path(os.environ['COCOLO_SHIM_BASE']) / 'starts.log', inproc_shim.__file__)\n"
                "with open(os.devnull, 'w') as sink:\n"
                "    sys.stdout = sink\n"
                "    subprocess.Popen([sys.executable, '-I', '-m', 'this'], stdout=subprocess.DEVNULL)\n")
            env = dict(os.environ, COCOLO_SHIM_BASE=str(folder))
            env.pop("COCOLO_SHIM_GEN", None)
            subprocess.run([TRUSTED_PY, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", str(folder / "g1.py")],
                           check=True, env=env)
            self.assertEqual(1, len(unknown_starts(folder)), self.start_logs(folder))


    @requirements('ONE-9b', why_not_scenario='A protected call is run under the wrapper with a signal sent to this process.')
    def test_a_cancellation_inside_a_protected_scope_waits_for_the_writes_then_stops(self):
        import os
        import signal
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop
        written: list = []

        def nested(args):
            os.kill(os.getpid(), signal.SIGTERM)  # arrives in the middle of the transaction
            written.append("second package")
            return 0

        def transaction(args):
            written.append("first package")
            inproc.guarded(nested, [])  # a nested call inherits the protection
            written.append("settings")
            return 0
        previous = signal.signal(signal.SIGTERM, lambda signum, frame: (_ for _ in ()).throw(Stop(130)))
        try:
            with self.assertRaises(Stop):
                inproc.guarded(transaction, [], scope=60.0)
            self.assertEqual(["first package", "second package", "settings"], written)  # nothing was cut short
            written.clear()
            with self.assertRaises(Stop):  # unprotected, the same signal stops the call at once
                inproc.guarded(transaction, [])
            self.assertEqual(["first package"], written)
        finally:
            signal.signal(signal.SIGTERM, previous)

    @requirements('ONE-9b', why_not_scenario='The installer transaction is run with its collaborators replaced and an expired deadline.')
    def test_an_expired_installer_deadline_fails_and_rolls_back_before_the_next_step(self):
        import tempfile
        from unittest import mock
        from setup_wizard import effects
        install = effects.installer()
        calls: list = []

        def run(installer, operation, target, apply, extra):
            calls.append((Path(installer).name, operation, apply))
            return {"result": "ok", "exit_code": 0}
        with tempfile.TemporaryDirectory() as folder, private_account(install), \
                mock.patch.object(install, "check_target"), mock.patch.object(install, "_run", run), \
                mock.patch.object(install, "plan_settings", lambda target, operation: {}), \
                mock.patch.object(install, "_settings_report", lambda plan: {}), \
                mock.patch.object(install, "_snapshot", lambda *a: {}), \
                mock.patch.object(install, "_roll_back", lambda applied, target, *a: calls.append("rolled back") or []), \
                mock.patch.object(install, "DEADLINE_CHECK", lambda: True):
            summary = install.operate("install", Path(folder), apply=True)
        self.assertFalse(summary["ok"])
        self.assertIn("deadline", str(summary))
        self.assertEqual("rolled back", calls[-1])
        self.assertFalse(any(apply for _name, _op, apply in (c for c in calls if isinstance(c, tuple))))  # no write began

    @requirements('ONE-9b', why_not_scenario='The scope table is read.')
    def test_every_protected_scope_has_a_documented_bounded_deadline(self):
        from setup_wizard import inproc
        self.assertEqual({"installer", "git", "handover"}, set(inproc.SCOPES))
        self.assertTrue(all(0 < seconds <= 900 for seconds in inproc.SCOPES.values()))
        text = (ROOT / "docs" / "requirements" / "one-exe-u1b.md").read_text()
        for name, seconds in inproc.SCOPES.items():
            self.assertIn(str(int(seconds)), text, name)


    @requirements('ONE-9a', why_not_scenario='The real hand-over order is run under a protected scope with a signal between its phases.')
    def test_a_cancellation_between_hand_over_phases_lets_the_hand_over_finish_first(self):
        import os
        import signal
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop
        module = inproc.load_cli()
        done: list = []

        def migrate(*a, **k):  # records moved, then the cancellation arrives
            done.append("records moved")
            os.kill(os.getpid(), signal.SIGTERM)
            signal.pthread_sigmask(signal.SIG_BLOCK, set())

        def register(*a, **k):
            done.append("registered")
        saved = module.migrate_legacy_state, module._register_project
        module.migrate_legacy_state, module._register_project = inproc.checkpointed(migrate), inproc.checkpointed(register)

        def hand_over(args):  # the order learning-register has: move first, then register
            module.migrate_legacy_state()
            module._register_project()
            return 0
        previous = signal.signal(signal.SIGTERM, lambda signum, frame: (_ for _ in ()).throw(Stop(130)))
        try:
            with self.assertRaises(Stop):
                inproc.guarded(hand_over, [], scope=60.0)
            self.assertEqual(["records moved", "registered"], done)  # finished, then stopped
            done.clear()
            with self.assertRaises(Stop):  # unprotected the next step is cut off, as before
                inproc.guarded(hand_over, [])
            self.assertEqual(["records moved"], done)
        finally:
            signal.signal(signal.SIGTERM, previous)
            module.migrate_legacy_state, module._register_project = saved

    def _operate(self, flip_after):
        """install.operate over two packages with its collaborators recorded; the deadline passes right after the named
        package step has written (flip_after) - a real partial write, not an already-expired scope."""
        import tempfile
        from unittest import mock
        from setup_wizard import effects
        install = effects.installer()
        calls: list = []
        state = {"expired": False}

        def run(installer, operation, target, apply, extra):
            name = Path(installer).parent.parent.name
            calls.append((name, operation, apply))
            if apply and name == flip_after:
                state["expired"] = True
            return {"result": "ok", "exit_code": 0}
        with tempfile.TemporaryDirectory() as folder, private_account(install), \
                mock.patch.object(install, "check_target"), mock.patch.object(install, "_run", run), \
                mock.patch.object(install, "plan_settings", lambda target, operation: {}), \
                mock.patch.object(install, "_settings_report", lambda plan: {}), \
                mock.patch.object(install, "_snapshot", lambda *a: {}), \
                mock.patch.object(install, "_kept", lambda *a: False), \
                mock.patch.object(install, "_journal_from", lambda *a: {"entries": [1], "created": [], "left": []}), \
                mock.patch.object(install, "_check_journal"), \
                mock.patch.object(install, "apply_settings", lambda *a: calls.append("settings written")), \
                mock.patch.object(install, "_roll_back", lambda applied, target, *a: calls.append("rolled back") or []), \
                mock.patch.object(install, "DEADLINE_CHECK", lambda: state["expired"]):
            summary = install.operate("install", Path(folder), apply=True)
        return summary, calls

    @requirements('ONE-9b', why_not_scenario='The installer transaction runs with its collaborators recorded and the deadline passing after a real partial write.')
    def test_a_deadline_that_passes_after_the_first_package_wrote_stops_before_the_second_and_rolls_back(self):
        from setup_wizard import effects
        install = effects.installer()
        first = Path(install.CODEX_INSTALLER).parent.parent.name
        summary, calls = self._operate(flip_after=first)
        self.assertFalse(summary["ok"])
        applies = [c for c in calls if isinstance(c, tuple) and c[2]]
        self.assertEqual([first], [name for name, _op, _apply in applies])  # the second package never started
        self.assertEqual("rolled back", calls[-1])
        self.assertNotIn("settings written", calls)

    @requirements('ONE-9b', why_not_scenario='The installer transaction runs with its collaborators recorded and the deadline passing during the final phase.')
    def test_a_deadline_that_passes_during_the_final_package_blocks_the_settings_write_and_success(self):
        from setup_wizard import effects
        install = effects.installer()
        last = Path(install.CLAUDE_INSTALLER).parent.parent.name
        summary, calls = self._operate(flip_after=last)
        self.assertFalse(summary["ok"])
        self.assertFalse(summary["applied"])
        self.assertNotIn("settings written", calls)
        self.assertEqual("rolled back", calls[-1])

    @requirements('ONE-9b', why_not_scenario='A real repository is committed to with the deadline already past at the last safe boundary.')
    def test_an_expired_commit_deadline_stops_before_the_branch_moves(self):
        import subprocess
        import tempfile
        from unittest import mock
        from setup_wizard import effects
        install = effects.installer()
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": "/dev/null"}
        with tempfile.TemporaryDirectory() as folder:
            project = Path(os.path.realpath(folder))
            for command in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "start"]):
                subprocess.run(["git", "-C", str(project), *command], check=True, env=env, capture_output=True)
            (project / "a.txt").write_text("a\n")
            before = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
            with mock.patch.object(install, "DEADLINE_CHECK", lambda: True), mock.patch.dict(os.environ, env):
                with self.assertRaises(install.InstallRefused):
                    install.commit_paths(project, "m", "d", ["a.txt"])
            after = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
            self.assertEqual(before, after)  # no ref moved
        self.assertGreater(install.GIT_TIMEOUT_SECONDS, 0)  # and a hung git step is bounded

    @requirements('ONE-9b', why_not_scenario='A cancellation is sent after the first package step wrote, inside the protected scope.')
    def test_a_cancellation_after_the_first_package_wrote_lets_the_transaction_finish_then_stops(self):
        import os
        import signal
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop
        from setup_wizard import effects
        install = effects.installer()
        first = Path(install.CODEX_INSTALLER).parent.parent.name
        written: list = []
        previous = signal.signal(signal.SIGTERM, lambda signum, frame: (_ for _ in ()).throw(Stop(130)))
        try:
            def run(args):
                from unittest import mock
                import tempfile
                state = {"sent": False}

                def fake_run(installer, operation, target, apply, extra):
                    name = Path(installer).parent.parent.name
                    written.append(name) if apply else None
                    if apply and name == first and not state["sent"]:
                        state["sent"] = True
                        os.kill(os.getpid(), signal.SIGTERM)
                        signal.pthread_sigmask(signal.SIG_BLOCK, set())
                    return {"result": "ok", "exit_code": 0}
                with tempfile.TemporaryDirectory() as folder, private_account(install), \
                        mock.patch.object(install, "check_target"), mock.patch.object(install, "_run", fake_run), \
                        mock.patch.object(install, "plan_settings", lambda target, operation: {}), \
                        mock.patch.object(install, "_settings_report", lambda plan: {}), \
                        mock.patch.object(install, "_snapshot", lambda *a: {}), \
                        mock.patch.object(install, "_kept", lambda *a: False), \
                        mock.patch.object(install, "_journal_from", lambda *a: {"entries": [1], "created": [], "left": []}), \
                        mock.patch.object(install, "_check_journal"), \
                        mock.patch.object(install, "apply_settings", lambda *a: written.append("settings")):
                    summary = install.operate("install", Path(folder), apply=True)
                written.append("ok" if summary["ok"] else "failed")
                return 0
            with self.assertRaises(Stop):
                inproc.guarded(run, [], scope=60.0)
        finally:
            signal.signal(signal.SIGTERM, previous)
        self.assertEqual("ok", written[-1])  # the whole transaction completed (both packages and the settings)
        self.assertIn("settings", written)

    @requirements('ONE-3', why_not_scenario='attest.run_cli is called with a recording runner standing in for the CLI.')
    def test_attestation_cli_calls_run_in_process_with_the_grant_on_stdin_and_the_signature_through_a_descriptor(self):
        import json
        from unittest import mock
        from setup_wizard import effects
        attest = effects.attest()
        seen: dict = {}

        def runner(args, stdin_text):
            seen["args"], seen["stdin"] = list(args), stdin_text
            option = args[args.index("--signature") + 1] if "--signature" in args else None
            seen["signature"] = Path(option).read_bytes() if option else None  # the descriptor is readable in this process
            return 0, json.dumps({"ready": True, "records": []}).encode(), b""
        command = lambda project, args: ["/python", *attest.PYTHON_FLAGS, "/clone/cli.py", *args]  # noqa: E731
        with mock.patch.object(attest, "cli_command", command), mock.patch.object(attest, "CLI_RUNNER", runner), \
                mock.patch.object(attest.subprocess, "run", side_effect=AssertionError("a process was started")):
            report = attest.run_cli(Path("/p"), ["learning-record-billing-attestation", "--provider", "claude", "--grant", "-"],
                                    Path("/state"), stdin='{"grant": 1}', files={"--signature": b"SIGNATURE"})
        self.assertTrue(report["ready"])
        self.assertEqual('{"grant": 1}', seen["stdin"])
        self.assertEqual(b"SIGNATURE", seen["signature"])
        self.assertEqual(["--state-root", "/state"], seen["args"][-2:])
        self.assertIn("learning-record-billing-attestation", seen["args"])
        from setup_wizard import inproc
        for name in ("learning-configure-owner-key", "learning-replace-owner-key", "learning-record-billing-attestation",
                     "provider-observe"):
            self.assertIn(name, inproc.CLI_OPS)

    @requirements('ONE-6', why_not_scenario='The preload is run and the CLI, a tool and the installer are called afterwards.')
    def test_after_the_source_preload_no_later_call_imports_an_application_module(self):
        import sys
        from setup_wizard import effects, inproc
        inproc.preload()
        mine = lambda: {name for name in sys.modules if name.split(".")[0] in ("codex_agents", "claude_agents")}  # noqa: E731
        before = mine()
        self.assertIn("codex_agents.core_api", before)  # a module only a lazy import would name
        inproc.real("cli", ["codex-session-scan", "--clone-root", str(ROOT)])
        inproc.real("tool", ["client-ranges"])
        effects.installer().main(["verify", "--target", str(ROOT / "nonexistent-project")])
        self.assertEqual(set(), mine() - before)

    @requirements('ONE-9b', why_not_scenario='Each protected kind is run with a zero-second scope and a recording stand-in for its body.')
    def test_every_protected_kind_receives_the_scope_deadline_at_its_safe_boundaries(self):
        from unittest import mock
        from setup_wizard import effects, inproc
        install = effects.installer()
        seen: dict = {}

        def git_body(args):  # the installer's git check is live inside the scope and gone after it
            seen["git"] = install.DEADLINE_CHECK is not None and bool(install.DEADLINE_CHECK())
            return 0
        with mock.patch.dict(inproc.SCOPES, {"git": 0.0}), mock.patch.object(inproc, "_git_main", git_body):
            inproc.real("git", ["commit", "/p", "m", "d"], scope="git")
        self.assertTrue(seen["git"])
        self.assertIsNone(install.DEADLINE_CHECK)

        calls: list = []  # a CLI hand-over: nothing starts once the deadline has passed, and success is never reported after it

        def cli_body(args):
            calls.append(list(args))
            return 0
        with mock.patch.dict(inproc.SCOPES, {"handover": 0.0}), mock.patch.object(inproc, "_cli_main", cli_body):
            status, _out, err = inproc.real("cli", ["learning-status"], scope="handover")
            self.assertNotEqual(0, status)  # it ran, passed the deadline, so it is a failure, not a success
            self.assertIn(b"time limit", err)
            calls.clear()

            def outer(args):  # the attestation hand-over: every CLI call inside an expired scope is refused before it starts
                result = inproc._hand_off_cli(["learning-status"], "")
                seen["inner"] = result[0]
                return 0
            inproc.guarded(outer, [], scope=0.0)
            self.assertEqual([], calls)
            self.assertNotEqual(0, seen["inner"])

        runs: list = []  # prepare-bytecode (a nested package installer) is checked the same way
        with mock.patch.dict(inproc.SCOPES, {"installer": 0.0}), mock.patch.object(inproc, "run_nested", lambda a: runs.append(a) or 0):
            status, _out, err = inproc.real("nested", ["/x/install.py", "prepare-bytecode"], scope="installer")
        self.assertNotEqual(0, status)
        self.assertIn(b"time limit", err)

        step = inproc.checkpointed(lambda: runs.append("step"))  # a CLI step that follows an earlier one checks the deadline first
        runs.clear()

        def phases(args):
            step()
            return 0
        status, _out, err = inproc.guarded(phases, [], scope=0.0)
        self.assertEqual([], runs)
        self.assertNotEqual(0, status)

    @requirements('ONE-3', why_not_scenario='A child Python runs the real attest.py sign, observe and record path in-process under the self-logging start counter.')
    def test_a_real_billing_hand_off_adds_no_python_start(self):
        import subprocess
        import tempfile
        shim = str(Path(__file__).resolve().parent / "inproc_shim.py")
        driver = str(Path(__file__).resolve().parent / "billing_handoff_driver.py")
        from inproc_shim import count_starts, unknown_starts
        from test_setup_sh import TRUSTED_PY
        if TRUSTED_PY is None:
            self.skipTest("no trusted Python")  # CI's toolcache Python fails attest.trusted_python (run 8 R8-1)
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            base = Path(folder)
            env = {"PATH": os.environ["PATH"], "HOME": folder, "TMPDIR": folder, "COCOLO_SHIM_BASE": folder,
                   "COCOLO_SKIP_REAL_PODMAN": "1"}
            done = subprocess.run([TRUSTED_PY, "-I", "-B", shim, "--audit", driver, folder], env=env,
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(0, done.returncode, done.stdout + done.stderr)
            self.assertIn("attested", done.stdout)
            self.assertEqual([], unknown_starts(base))
            starts = count_starts(base / "starts.log")
            self.assertEqual(1, len(starts), (base / "starts.log").read_text())  # the driver itself, no hand-off start

    @requirements('ONE-6', why_not_scenario='A child Python runs the preload and the persisting operations; the in-process modules are inspected.')
    def test_the_preload_covers_claude_packaging_and_loads_every_application_module_from_source(self):
        import subprocess
        code = (ROOT / "tests" / "preload_probe.py").read_text()
        done = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(ROOT / "scripts"), str(ROOT)],
                              capture_output=True, text=True, timeout=120, cwd=str(ROOT))
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("ok", done.stdout)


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
