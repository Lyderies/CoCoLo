"""S5: the Python wizard's file effects (DESIGN-0.4.0-S5-wizard.md W4.4, W4.5, W4.6, W8.1).

Ported from setup.sh's helper and its routing writer. The original file cases need no processes, sockets or sleeps.
RealWizardMoveTests also reaches the collector check for a disposable legacy database.
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from setup_wizard import effects  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_fixture_state import fixture_spawn_guard_state  # noqa: E402


class SafeReadTests(unittest.TestCase):
    """The profile and routing are read without following a symlink or opening a FIFO."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))

    def test_a_regular_owned_file_is_read_up_to_one_byte_past_the_limit(self) -> None:
        path = self.base / "orchestrator.config.toml"
        path.write_bytes(b"x" * 70000)
        self.assertEqual(effects.PROFILE_READ_LIMIT + 1, len(effects.read_owned_file(path)))
        path.write_bytes(b"network_access = true\n")
        self.assertEqual(b"network_access = true\n", effects.read_owned_file(path))

    def test_a_symlinked_file_or_folder_is_never_followed(self) -> None:
        real = self.base / "real"
        real.mkdir()
        (real / "orchestrator.config.toml").write_text("[sandbox_workspace_write]\nnetwork_access = true\n")
        (self.base / "link.toml").symlink_to(real / "orchestrator.config.toml")
        self.assertIsNone(effects.read_owned_file(self.base / "link.toml"))
        (self.base / "home").symlink_to(real)
        self.assertIsNone(effects.read_owned_file(self.base / "home" / "orchestrator.config.toml"))
        (self.base / "outer").mkdir()
        (self.base / "outer" / "inner").symlink_to(real)
        self.assertIsNone(effects.read_owned_file(self.base / "outer" / "inner" / "orchestrator.config.toml"))
        self.assertIsNotNone(effects.read_owned_file(real / "orchestrator.config.toml"))

    def test_a_fifo_is_never_opened_and_never_hangs(self) -> None:
        fifo = self.base / "orchestrator.config.toml"
        os.mkfifo(fifo)
        started = time.monotonic()
        self.assertIsNone(effects.read_owned_file(fifo))
        self.assertLess(time.monotonic() - started, 5)

    def test_a_missing_file_reads_as_none(self) -> None:
        self.assertIsNone(effects.read_owned_file(self.base / "absent.toml"))

    def test_the_routing_file_is_absent_present_or_refused(self) -> None:
        """W4.5: absent means only Codex is enabled; a symlink or FIFO is refused and never opened."""
        path = self.base / "provider-routing.json"
        self.assertEqual(("absent", None), effects.read_routing(path))
        path.write_text("{}\n")
        self.assertEqual(("present", b"{}\n"), effects.read_routing(path))
        path.unlink()
        path.symlink_to(self.base / "elsewhere.json")
        self.assertEqual(("refused", None), effects.read_routing(path))
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(("refused", None), effects.read_routing(path))


class RoutingWriteTests(unittest.TestCase):
    """W4.4: written atomically, never through a symlink, replacing an earlier regular file."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))

    def test_routing_is_written_atomically_without_leftovers(self) -> None:
        target = self.base / ".codex" / "orchestration"
        target.mkdir(parents=True)
        effects.write_project_routing(self.base, '{"first": 1}\n')
        self.assertEqual(["provider-routing.json"], [p.name for p in target.iterdir()])
        self.assertEqual('{"first": 1}\n', (target / "provider-routing.json").read_text())
        self.assertEqual(0o644, (target / "provider-routing.json").stat().st_mode & 0o777)
        effects.write_project_routing(self.base, '{"second": 2}\n')
        self.assertEqual('{"second": 2}\n', (target / "provider-routing.json").read_text())
        self.assertEqual(["provider-routing.json"], [p.name for p in target.iterdir()])

    def test_a_folder_swapped_for_a_symlink_during_the_write_never_redirects_it(self) -> None:
        """Review 040-s5-wizard (c), high: the checked folders are held open, so swapping one for a
        symlink after the checks cannot send the write outside the project."""
        project = self.base / "project"
        target = project / ".codex" / "orchestration"
        target.mkdir(parents=True)
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        real_open = os.open
        swapped = []

        def swapping_open(path, flags, mode=0o777, *, dir_fd=None):
            if str(path).startswith(".provider-routing") and not swapped:
                os.rename(target, project / ".codex" / "moved")
                os.symlink(elsewhere, target)
                swapped.append(True)
            return real_open(path, flags, mode, dir_fd=dir_fd)
        with mock.patch.object(effects.os, "open", swapping_open):
            effects.write_project_routing(project, "{}\n")
        self.assertEqual([True], swapped)
        self.assertEqual([], list(elsewhere.iterdir()))
        self.assertEqual("{}\n", (project / ".codex" / "moved" / "provider-routing.json").read_text())

    def test_symlinked_routing_destination_is_refused(self) -> None:
        project = self.base / "project"
        (project / ".codex" / "orchestration").mkdir(parents=True)
        victim = self.base / "victim"
        victim.write_text("precious\n")
        link = project / ".codex" / "orchestration" / "provider-routing.json"
        link.symlink_to(victim)
        with self.assertRaises(effects.EffectRefused):
            effects.write_project_routing(project, "{}\n")
        self.assertEqual("precious\n", victim.read_text())
        self.assertTrue(link.is_symlink())
        other = self.base / "other"
        (other / "orchestration").mkdir(parents=True)
        linked = self.base / "linked"
        linked.mkdir()
        (linked / ".codex").symlink_to(other)
        with self.assertRaises(effects.EffectRefused):
            effects.write_project_routing(linked, "{}\n")
        self.assertEqual([], list((other / "orchestration").iterdir()))



class OwnerToolTests(unittest.TestCase):
    """W1.6-W1.8: the owner checks come from this clone's attest.py, loaded by path."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))
        attest = effects.attest()
        for patcher in (mock.patch.object(attest, "SCRATCH_BASE", str(self.base)),
                        mock.patch.object(attest, "temp_roots", lambda: [])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_attest_is_this_clones_own_file(self) -> None:
        self.assertEqual(ROOT / "scripts" / "attest.py", Path(effects.attest().__file__))

    def test_a_project_without_this_release_installed_is_refused(self) -> None:
        """W1.6: owner commands run only once the installed copy is this release byte for byte."""
        project = self.base / "project"
        project.mkdir()
        with fixture_spawn_guard_state():  # D1727: the subject is the project, not a fresh account
            problem = effects.runtime_problem(project)
        self.assertIn("not an exact copy of this setup's version", problem)



class PlanTests(unittest.TestCase):
    """Step 4's per-path plan (setup.sh's `pj plan` and `pj planpaths`), from the preview reply."""

    def test_each_file_is_added_updated_kept_removed_or_local(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(os.path.realpath(directory))
            target, bundle = base / "project", base / "bundle"
            for folder in (target / ".codex" / "orchestration", bundle / ".codex"):
                folder.mkdir(parents=True)
            for name, here, there in (("same", "a", "a"), ("changed", "a", "b"), ("new", None, "n")):
                (bundle / ".codex" / name).write_text(there)
                if here is not None:
                    (target / ".codex" / name).write_text(here)
            (target / ".codex" / "orchestration" / "install-manifest.json").write_text(
                '{"files": {".codex/gone": "x", ".codex/hook": "y", ".codex/same": "z"}}')
            reply = {"codex": {"files": [".codex/same", ".codex/changed", ".codex/new"],
                               "local_files": [".codex/hook"],
                               "project_configuration": {".codex/routing.json": "create <x>"}},
                     "claude": {"changed_paths": [".claude/agents/a.md"]}}
            entries = effects.plan_entries(reply, target, bundle)
            self.assertEqual([("KEEP", ".codex/same"), ("UPDATE", ".codex/changed"), ("ADD", ".codex/new"),
                              ("LOCAL", ".codex/hook"), ("REMOVE", ".codex/gone"), ("UNTRACK", ".codex/hook"),
                              ("ADD", ".claude/agents/a.md"), ("CONFIG", ".codex/routing.json -> create x")], entries)
            self.assertEqual([".claude/agents/a.md", ".codex/changed", ".codex/gone", ".codex/hook", ".codex/new"],
                             effects.plan_paths(entries))

    def test_an_unsafe_name_is_marked_and_refuses_the_path_list(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            entries = effects.plan_entries({"codex": {"files": ["/abs", "a/../b", " edge", "-dash", "ok"]}},
                                           Path(directory), Path(directory))
            self.assertEqual(4, sum(kind == "UNSAFE" for kind, _ in entries))
            self.assertIsNone(effects.plan_paths(entries))



class ProjectListTests(unittest.TestCase):
    """W3.2: the remembered projects file, kept private in the records' installer folder."""

    def test_the_list_is_read_one_per_line_and_written_privately_in_one_step(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(os.path.realpath(directory)) / "setup-projects"
            self.assertEqual([], effects.read_projects(path))
            effects.write_projects(path, ["/p/new", "/p/old"])
            self.assertEqual("/p/new\n/p/old\n", path.read_text())
            self.assertEqual(0o600, path.stat().st_mode & 0o777)
            self.assertEqual(["/p/new", "/p/old"], effects.read_projects(path))
            self.assertEqual(["setup-projects"], [p.name for p in path.parent.iterdir()])
            link = path.parent / "linked"
            link.symlink_to(path)
            self.assertEqual([], effects.read_projects(link))

    def test_the_projects_file_is_only_in_a_private_installer_folder(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = Path(os.path.realpath(directory)) / "state"
            (state / "installer").mkdir(parents=True, mode=0o700)
            with mock.patch.object(effects.attest(), "default_state_root", lambda: state):
                self.assertEqual(state / "installer" / "setup-projects", effects.projects_file())
                (state / "installer").chmod(0o755)
                self.assertIsNone(effects.projects_file())

    def test_an_input_is_snapshotted_only_from_a_regular_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(os.path.realpath(directory))
            (base / "checks.json").write_text("{}\n")
            self.assertTrue(effects.copy_input(base / "checks.json", base / "copy.json"))
            self.assertEqual("{}\n", (base / "copy.json").read_text())
            os.mkfifo(base / "fifo")
            self.assertFalse(effects.copy_input(base / "fifo", base / "copy2.json"))
            self.assertFalse((base / "copy2.json").exists())

    def test_git_is_chosen_by_the_runtime(self) -> None:
        """W1.4: git_plumbing.git_executable, in-process: an absolute path, never the xcrun shim."""
        chosen = effects.git_executable([])
        self.assertTrue(chosen is None or (chosen.startswith("/") and chosen != "/usr/bin/git"
                                           or sys.platform != "darwin"))



class LaterStepEffectTests(unittest.TestCase):
    """Steps 5, 7 and 8: the old records report, the profile file and the temporary-folder check."""

    def test_the_profile_is_created_new_and_private_and_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(os.path.realpath(directory)) / "codex"
            self.assertTrue(effects.create_profile(home, "content"))
            path = home / "orchestrator.config.toml"
            self.assertEqual("content\n", path.read_text())
            self.assertEqual(0o600, path.stat().st_mode & 0o777)
            self.assertEqual(0o700, home.stat().st_mode & 0o777)
            self.assertFalse(effects.create_profile(home, "other"))
            self.assertEqual("content\n", path.read_text())

    def test_the_reports_never_raise(self) -> None:
        with mock.patch.object(effects.attest(), "legacy_state_report", side_effect=OSError):
            self.assertIsNone(effects.legacy_report())
        with mock.patch.object(effects.attest(), "default_state_root", side_effect=OSError):
            self.assertIsNone(effects.owner_key_report())



class ReviewCorrectionTests(unittest.TestCase):
    """Review 040-s5-wizard: (d) routing never truncated, (c) no partial profile, (f) safe plan hashes."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))

    def test_a_large_routing_file_is_read_whole_or_refused_never_truncated(self) -> None:
        path = self.base / "provider-routing.json"
        body = " " * 70000 + '{"providers": {"codex": {"enabled": true}}}\n'
        path.write_text(body)
        status, raw = effects.read_routing(path)
        self.assertEqual("present", status)
        self.assertEqual(body.encode(), raw)
        path.write_text(" " * (effects.ROUTING_READ_LIMIT + 1))
        self.assertEqual(("refused", None), effects.read_routing(path))

    def test_a_profile_write_that_fails_leaves_no_partial_file(self) -> None:
        home = self.base / "codex"

        def failing_fdopen(*args, **kwargs):
            raise OSError("disk full")
        with mock.patch.object(effects.os, "fdopen", failing_fdopen):
            self.assertFalse(effects.create_profile(home, "content"))
        self.assertFalse((home / "orchestrator.config.toml").exists())

    def test_plan_hashes_never_follow_a_link_or_open_a_fifo(self) -> None:
        target, bundle = self.base / "project", self.base / "bundle"
        (target / ".codex").mkdir(parents=True)
        (bundle / ".codex").mkdir(parents=True)
        (bundle / ".codex" / "a").write_text("same")
        (bundle / ".codex" / "b").write_text("same")
        (self.base / "outside").write_text("same")
        (target / ".codex" / "a").symlink_to(self.base / "outside")
        os.mkfifo(target / ".codex" / "b")
        started = time.monotonic()
        entries = effects.plan_entries({"codex": {"files": [".codex/a", ".codex/b"]}}, target, bundle)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual([("UPDATE", ".codex/a"), ("UPDATE", ".codex/b")], entries)



class SecondReviewEffectTests(unittest.TestCase):
    """Review 040-s5-wizard-2 (a): unreadable files count as changed; the profile's folders are private
    and its cleanup survives an interruption; Git's failure always has a reason."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))

    def test_two_unreadable_files_count_as_changed(self) -> None:
        target, bundle = self.base / "project", self.base / "bundle"
        (target / ".codex").mkdir(parents=True)
        (bundle / ".codex").mkdir(parents=True)
        (bundle / ".codex" / "a").symlink_to(self.base / "nowhere")
        (target / ".codex" / "a").symlink_to(self.base / "nowhere")
        self.assertEqual([("UPDATE", ".codex/a")],
                         effects.plan_entries({"codex": {"files": [".codex/a"]}}, target, bundle))

    def test_every_new_profile_folder_is_private(self) -> None:
        home = self.base / "a" / "b" / "codex"
        self.assertTrue(effects.create_profile(home, "content"))
        for folder in (self.base / "a", self.base / "a" / "b", home):
            self.assertEqual(0o700, folder.stat().st_mode & 0o777, folder)

    def test_an_interrupted_profile_write_removes_the_file_and_still_stops(self) -> None:
        home = self.base / "codex"

        def interrupted(*args, **kwargs):
            raise KeyboardInterrupt
        with mock.patch.object(effects.os, "fdopen", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                effects.create_profile(home, "content")
        self.assertFalse((home / "orchestrator.config.toml").exists())

    def test_a_git_that_cannot_run_still_gives_a_reason(self) -> None:
        why = []
        # D1727: the subject is a git that cannot run on an account that is set up, so it holds a prepared owner state.
        with fixture_spawn_guard_state(effects.installer().attest.host_paths), \
                mock.patch.object(effects, "git_helpers", lambda project: []), \
                mock.patch.object(effects.installer(), "project_changes", side_effect=OSError("boom")):
            self.assertIsNone(effects.git_changes(self.base, [".codex"], why))
        self.assertEqual(["Git could not be run"], why)



class ProfileCleanupReportTests(unittest.TestCase):
    """Review 040-s5-wizard-3 (a): a partial profile that cannot be removed is reported, never silent."""

    def test_an_unremovable_partial_profile_is_named(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(os.path.realpath(directory)) / "codex"

            def failing_fdopen(*args, **kwargs):
                raise OSError("disk full")
            with mock.patch.object(effects.os, "fdopen", failing_fdopen), \
                    mock.patch.object(effects.Path, "unlink", side_effect=PermissionError("no")):
                with self.assertRaises(effects.EffectRefused) as refused:
                    effects.create_profile(home, "content")
            self.assertIn("orchestrator.config.toml", str(refused.exception))
            self.assertIn("delete it", str(refused.exception))



class CancellationKeptTests(unittest.TestCase):
    """Review 040-s5-wizard-4 (a): an interrupted profile write whose cleanup fails still stops, and
    names the file it could not remove."""

    def test_the_stop_is_kept_and_the_file_named(self) -> None:
        import io
        with tempfile.TemporaryDirectory() as directory:
            home = Path(os.path.realpath(directory)) / "codex"

            def interrupted(*args, **kwargs):
                raise KeyboardInterrupt
            with mock.patch.object(effects.os, "fdopen", interrupted), \
                    mock.patch.object(effects.Path, "unlink", side_effect=PermissionError("no")), \
                    mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                with self.assertRaises(KeyboardInterrupt):
                    effects.create_profile(home, "content")
            self.assertIn("orchestrator.config.toml", err.getvalue())

    def test_the_warning_shows_no_control_character(self) -> None:
        """Review 040-s5-wizard-5 (b): the named path is stripped of control characters."""
        import io
        with tempfile.TemporaryDirectory() as directory:
            home = Path(os.path.realpath(directory)) / "co\x1b[2Jdex"

            def interrupted(*args, **kwargs):
                raise KeyboardInterrupt
            with mock.patch.object(effects.os, "fdopen", interrupted), \
                    mock.patch.object(effects.Path, "unlink", side_effect=PermissionError("no")), \
                    mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                with self.assertRaises(KeyboardInterrupt):
                    effects.create_profile(home, "content")
            self.assertNotIn("\x1b", err.getvalue())
            self.assertIn("co[2Jdex", err.getvalue())


@unittest.skipUnless(sys.platform == "darwin", "legacy state discovery is macOS-only; keep the real resolver")
class RealWizardMoveTests(unittest.TestCase):
    """094: reviewed wizard moves with the real, stopped runtime and disposable records.

    No registered projects, SSH keys, collector or process fixture. See
    docs/requirements/094/real-move.md for the report seam and platform limit.
    """

    def setUp(self):
        import hashlib
        import io
        import os
        import sqlite3
        import subprocess
        from unittest import mock

        self.os, self.sqlite3 = os, sqlite3
        # Canonical and short enough for the real macOS socket-path check.
        directory = tempfile.TemporaryDirectory(prefix="wm", dir=os.path.realpath("/tmp"))
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))
        self.home, self.project = self.base / "h", self.base / "p"
        self.home.mkdir(mode=0o700)
        self.project.mkdir(mode=0o700)
        (self.project / "README").write_bytes(b"unregistered disposable project\n")
        self.legacy = self.home / "Library" / "Application Support" / "codex-agents"
        self.target = self.home / ".s" / "x" / "codex-agents"
        self.legacy.mkdir(parents=True, mode=0o700)
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(self.home), "XDG_STATE_HOME": str(self.target.parent), "PATH": os.defpath,
        }, clear=True))
        self.enterContext(mock.patch.object(sys, "dont_write_bytecode", True))
        self.processes = self.enterContext(mock.patch.object(
            subprocess, "Popen", side_effect=AssertionError("real wizard move must not launch a process")))
        from setup_wizard import effects, flow, inproc, terminal

        self.inproc, self.terminal = inproc, terminal
        self.enterContext(mock.patch.object(inproc, "sink", None))
        self.moves = []
        self.enterContext(mock.patch.object(inproc, "hook", self.observe))
        # Load the actual source CLI only after HOME/XDG and the process guard exist.
        self.cli = inproc.load_cli()
        from codex_agents import host_paths, learning_store

        self.store = learning_store
        self.assertEqual(self.legacy, host_paths.legacy_state_root())
        self.assertEqual(self.target, learning_store.default_state_root())
        self.shutdowns = self.enterContext(mock.patch.object(
            learning_store.CollectorClient, "shutdown",
            side_effect=AssertionError("the offline fixture must never stop a collector")))
        # A nonempty synthetic database requires these authority files even with
        # no projects. This fixed digest material is public test data, not an SSH key.
        self.write(self.legacy / "digest.key", bytes(range(32)))
        self.write(self.legacy / "owner-allowed-signers", b"")
        self.write(self.legacy / "installer" / "retained-record", b"synthetic installer records\x00\xff\n")
        (self.legacy / "installer" / "empty").mkdir(mode=0o700)
        database = self.legacy / "learning.sqlite3"
        connection = sqlite3.connect(database)
        try:
            with connection:
                connection.execute("CREATE TABLE projects (project_id TEXT PRIMARY KEY, root TEXT)")
                connection.execute("CREATE TABLE fixture_records (content BLOB NOT NULL)")
                connection.execute("INSERT INTO fixture_records VALUES (?)", (b"synthetic legacy row\x00\xff",))
        finally:
            connection.close()
        os.chmod(database, 0o600)
        self.digest = hashlib.sha256(b"").hexdigest()
        self.assertEqual(self.digest, learning_store.legacy_signers_digest(self.legacy))
        # The real report also reads the account's ~/.ssh. Supply the established
        # offline report seam so this test never reads any real credential file.
        self.enterContext(mock.patch.object(effects, "legacy_report", return_value={
            "present": True, "usable": True, "signers_sha256": self.digest,
            "signer_key": None, "current_key": None, "match": None,
        }))
        self.upgrade_answer = 0
        self.change_after_review = False
        self.prompts = []
        term = terminal.Terminal(out=io.StringIO(), read=lambda count, timeout: b"",
                                 colours=terminal.NO_COLOURS, size=lambda: (100, 30))
        self.enterContext(mock.patch.object(term, "menu", side_effect=self.menu))
        self.enterContext(mock.patch.object(term, "pause", return_value=None))
        self.wizard = flow.Wizard(term, start=str(self.project), python=sys.executable,
                                  owner_path=os.defpath, bash_version="fixture")
        self.before = self.snapshot(self.home)
        self.project_before = self.snapshot(self.project)
        self.legacy_before = self.snapshot(self.legacy)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_bytes(data)
        self.os.chmod(path, 0o600)

    def snapshot(self, root):
        """No-follow inventory, including identities and bytes, excluding access time."""
        import stat

        found = {}

        def visit(path):
            info = path.lstat()
            data = (self.os.readlink(path) if stat.S_ISLNK(info.st_mode)
                    else path.read_bytes() if stat.S_ISREG(info.st_mode) else None)
            found[str(path.relative_to(root))] = (
                info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
                info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns, data,
            )
            if stat.S_ISDIR(info.st_mode):
                for child in sorted(path.iterdir()):
                    visit(child)

        visit(root)
        return found

    def observe(self, kind, argv, source):
        args = argv[len(self.inproc.PYF) + 1:]
        self.assertEqual("tool", kind)
        self.assertIs(self.inproc._owner_main, source)
        self.assertEqual(["move-reviewed-state", "--project-root", str(self.project),
                          "--move-legacy-state", self.digest], args[:5])
        self.assertIn(args[5:], ([], ["--upgrade-ledger"]))
        self.moves.append(tuple(args))
        return None  # Execute the real source, guard, admission and runtime migration.

    def menu(self, default, items):
        self.wizard.t.render()
        self.prompts.append(tuple(items))
        if items == ["Yes, move them", "No, leave them where they are"]:
            if self.change_after_review:
                # Change only disposable signer bytes after the report's review.
                self.write(self.legacy / "owner-allowed-signers", b"\n")
                self.before = self.snapshot(self.home)
            return 0
        if items == ["Yes, upgrade them", "No, leave them as they are"]:
            self.assertEqual(self.before, self.snapshot(self.home))
            return self.upgrade_answer
        self.fail(f"unexpected wizard question: {items}")

    def database_contents(self, root):
        connection = self.sqlite3.connect((root / "learning.sqlite3").as_uri() + "?mode=ro", uri=True)
        try:
            self.assertEqual("ok", connection.execute("PRAGMA quick_check").fetchone()[0])
            self.assertEqual([], connection.execute("SELECT * FROM projects").fetchall())
            self.assertEqual([(b"synthetic legacy row\x00\xff",)],
                             connection.execute("SELECT * FROM fixture_records").fetchall())
            return connection.execute("PRAGMA user_version").fetchone()[0], tuple(connection.iterdump())
        finally:
            connection.close()

    def older_schema(self):
        connection = self.sqlite3.connect(self.legacy / "learning.sqlite3")
        try:
            with connection:
                connection.execute("PRAGMA user_version=6")
        finally:
            connection.close()
        self.before = self.snapshot(self.home)
        self.legacy_before = self.snapshot(self.legacy)

    def assert_offline(self):
        self.processes.assert_not_called()
        self.shutdowns.assert_not_called()
        self.assertEqual(self.project_before, self.snapshot(self.project))
        for root in (self.legacy, self.target, *self.legacy.parent.glob("codex-agents.moved-*")):
            self.assertFalse(self.os.path.lexists(root / "collector.sock"))
        self.assertFalse((self.home / ".ssh").exists())

    def assert_moved(self, expected_database):
        import stat

        self.assertTrue(self.wizard.legacy_settled)
        self.assertFalse(self.wizard.legacy_move_uncertain)
        self.assertIs(True, self.wizard.last_reply["ready"])
        aside = Path(self.wizard.last_reply["state_moved"])
        self.assertEqual([aside], list(self.legacy.parent.glob("codex-agents.moved-*")))
        self.assertEqual(self.legacy.parent, aside.parent)
        self.assertRegex(aside.name, r"^codex-agents\.moved-\d{8}T\d{6}Z$")
        self.assertEqual(str(aside), self.wizard.legacy_moved_aside)
        self.assertFalse(self.os.path.lexists(self.legacy))
        # Original data stays in its original inodes; the copy gets fresh ones.
        for relative, original in self.legacy_before.items():
            if original[-1] is not None:
                old, new = aside / relative, self.target / relative
                self.assertEqual(original[-1], old.read_bytes(), relative)
                self.assertEqual(original[:2], (old.stat().st_dev, old.stat().st_ino), relative)
                self.assertNotEqual((old.stat().st_dev, old.stat().st_ino),
                                    (new.stat().st_dev, new.stat().st_ino), relative)
                if relative != "learning.sqlite3":
                    self.assertEqual(original[-1], new.read_bytes(), relative)
        expected_names = set(self.legacy_before)
        self.assertEqual(expected_names, set(self.snapshot(self.target)))
        self.assertEqual(expected_names | {"collector.lock", "collector-runtime.lock"},
                         set(self.snapshot(aside)))
        for relative, entry in self.snapshot(self.target).items():
            self.assertEqual(self.os.geteuid(), entry[3], relative)
            self.assertEqual(0o700 if stat.S_ISDIR(entry[2]) else 0o600,
                             stat.S_IMODE(entry[2]), relative)
        self.assertEqual([], list((self.target / "installer" / "empty").iterdir()))
        self.assertEqual([], list(self.target.parent.glob(".codex-agents.staging-*")))
        self.assertEqual(expected_database, self.database_contents(aside))
        self.assertEqual(expected_database, self.database_contents(self.target))
        self.assert_offline()

    def assert_refused_unchanged(self):
        self.assertFalse(self.wizard.legacy_settled)
        self.assertEqual(self.before, self.snapshot(self.home))
        self.assertFalse(self.os.path.lexists(self.home / ".s"))
        self.assertEqual([], list(self.legacy.parent.glob("codex-agents.moved-*")))
        self.assert_offline()

    def test_reviewed_move_copies_real_runtime_records_without_registration(self):
        expected = self.database_contents(self.legacy)
        self.wizard.settle_legacy_state()
        self.assertEqual(1, len(self.moves))
        self.assertEqual(1, len(self.prompts))
        self.assert_moved(expected)

    def test_mismatched_reviewed_digest_refuses_without_changes(self):
        self.change_after_review = True
        with self.assertRaises(self.terminal.Stop):
            self.wizard.settle_legacy_state()
        self.assertEqual(1, len(self.moves))
        self.assertEqual("legacy_state_move_refused", self.wizard.last_reply["reason_code"])
        self.assertEqual(self.store.LEGACY_CHANGED, self.wizard.last_reply["error"])
        self.assert_refused_unchanged()

    def test_missing_upgrade_approval_preserves_the_synthetic_ledger(self):
        self.older_schema()
        self.upgrade_answer = 1
        with self.assertRaises(self.terminal.Stop):
            self.wizard.settle_legacy_state()
        self.assertEqual(1, len(self.moves))
        self.assertNotIn("--upgrade-ledger", self.moves[0])
        self.assertEqual({"ready": False, "reason_code": "ledger_upgrade_required",
                          "ledger_schema_version": 6, "state_moved": None}, self.wizard.last_reply)
        self.assertEqual(2, len(self.prompts))
        self.assertFalse(self.wizard.legacy_upgrade_approved)
        self.assert_refused_unchanged()

    def test_separate_upgrade_consent_moves_but_does_not_upgrade_or_register(self):
        self.older_schema()
        expected = self.database_contents(self.legacy)
        self.wizard.settle_legacy_state()
        self.assertEqual(2, len(self.moves))
        self.assertNotIn("--upgrade-ledger", self.moves[0])
        self.assertEqual((*self.moves[0], "--upgrade-ledger"), self.moves[1])
        self.assertEqual(2, len(self.prompts))
        self.assertTrue(self.wizard.legacy_upgrade_approved)
        self.assertTrue(self.wizard.ledger_upgrade_approved)
        self.assertEqual(6, expected[0])
        self.assert_moved(expected)


@unittest.skipUnless(sys.platform == "darwin", "legacy state discovery is macOS-only; keep the real resolver")
class RealWizardDisplayMoveTests(unittest.TestCase):
    """094: real public display and real movement in the same disposable entry.

    Reuse the original move assertions, without inheriting or changing its four
    scenarios or installing a sticky component guard that would block migration.
    """

    write = RealWizardMoveTests.write
    snapshot = RealWizardMoveTests.snapshot
    database_contents = RealWizardMoveTests.database_contents
    older_schema = RealWizardMoveTests.older_schema
    assert_moved = RealWizardMoveTests.assert_moved
    assert_refused_unchanged = RealWizardMoveTests.assert_refused_unchanged

    OWNER_SHOWN = "ssh-ed25519 SHA256:lA19YOwnA8sKEBzmWH//YfBfLIamgNX1CzTbbjRJ13M"
    OTHER_SHOWN = "ssh-ed25519 SHA256:ZkAslGjFiUHdGf/WUL8rQvkib4PTvQatUV0OUQSncCA"

    class LaterStepReached(BaseException):
        pass

    @staticmethod
    def public_value(material):
        import base64

        # Canonical SSH wire strings, including the exact 32-byte public field.
        # Serialization only: these fixed public fixtures have no private half.
        fields = (b"ssh-ed25519", material)
        wire = b"".join(len(field).to_bytes(4, "big") + field for field in fields)
        return "ssh-ed25519 " + base64.b64encode(wire).decode("ascii")

    def setUp(self):
        import hashlib
        import io
        import pwd
        import sqlite3
        import subprocess
        from setup_wizard import flow, inproc, terminal

        self.os, self.sqlite3 = os, sqlite3
        self.inproc, self.terminal = inproc, terminal
        directory = tempfile.TemporaryDirectory(prefix="wd", dir=os.path.realpath("/tmp"))
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))
        self.home, self.project = self.base / "h", self.base / "p"
        self.home.mkdir(mode=0o700)
        self.project.mkdir(mode=0o700)
        (self.project / "README").write_bytes(b"unregistered disposable project\n")
        self.legacy = self.home / "Library" / "Application Support" / "codex-agents"
        self.target = self.home / ".s" / "x" / "codex-agents"
        self.legacy.mkdir(parents=True, mode=0o700)
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(self.home), "XDG_STATE_HOME": str(self.target.parent),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_DATA_HOME": str(self.home / ".data"), "PATH": os.defpath,
        }, clear=True))
        account = pwd.struct_passwd(("public-fixture", "*", os.getuid(), os.getgid(),
                                     "Public fixture", str(self.home), "/usr/bin/false"))
        self.enterContext(mock.patch.object(pwd, "getpwuid", return_value=account))
        self.enterContext(mock.patch.object(pwd, "getpwnam", return_value=account))
        self.enterContext(mock.patch.object(sys, "dont_write_bytecode", True))
        # This sentinel only refuses unexpected subprocesses; it supplies no
        # helper result and does not replace an inproc guard or admission check.
        self.processes = self.enterContext(mock.patch.object(
            subprocess, "Popen", side_effect=AssertionError("public display/move must not launch a process")))
        self.enterContext(mock.patch.object(inproc, "sink", None))
        self.moves, self.events, self.prompts = [], [], []
        self.enterContext(mock.patch.object(inproc, "hook", self.observe))
        self.cli = inproc.load_cli()
        from codex_agents import host_paths, learning_store

        self.store = learning_store
        self.attest = effects.attest()
        self.enterContext(mock.patch.object(self.attest, "ACCOUNT_HOME", str(self.home)))
        self.assertEqual(self.home, self.attest.account_home())
        self.assertEqual(self.home, self.attest.host_paths.account_home())
        self.assertEqual(self.legacy, host_paths.legacy_state_root())
        self.assertEqual(self.target, host_paths.default_state_root())
        self.assertEqual(self.legacy, self.attest.default_state_root())
        self.assertEqual(self.target, learning_store.default_state_root())
        self.shutdowns = self.enterContext(mock.patch.object(
            learning_store.CollectorClient, "shutdown",
            side_effect=AssertionError("the offline fixture must never stop a collector")))
        self.owner = self.public_value(b"x" * 32)
        self.other = self.public_value(bytes(range(32)))
        self.signers = self.legacy / "owner-allowed-signers"
        self.public = self.home / ".ssh" / "codex-agents-owner.pub"
        self.write(self.signers, ("codex-agents-owner " + self.owner + "\n").encode("ascii"))
        self.write(self.public, (self.owner + " public fixture comment\n").encode("ascii"))
        self.write(self.legacy / "digest.key", bytes(range(32)))
        self.write(self.legacy / "installer" / "retained-record", b"synthetic installer records\x00\xff\n")
        (self.legacy / "installer" / "empty").mkdir(mode=0o700)
        database = self.legacy / "learning.sqlite3"
        connection = sqlite3.connect(database)
        try:
            with connection:
                connection.execute("CREATE TABLE projects (project_id TEXT PRIMARY KEY, root TEXT)")
                connection.execute("CREATE TABLE fixture_records (content BLOB NOT NULL)")
                connection.execute("INSERT INTO fixture_records VALUES (?)", (b"synthetic legacy row\x00\xff",))
        finally:
            connection.close()
        database.chmod(0o600)
        self.digest = hashlib.sha256(self.signers.read_bytes()).hexdigest()
        self.assertEqual(self.digest, learning_store.legacy_signers_digest(self.legacy))
        self.answer, self.upgrade_answer = 0, 0
        self.change_after_review = False
        self.current_shown, self.matches = self.OWNER_SHOWN, True
        self.output = io.StringIO()
        self.term = terminal.Terminal(out=self.output, read=lambda count, timeout: b"",
                                      colours=terminal.NO_COLOURS, size=lambda: (100, 30))
        self.enterContext(mock.patch.object(self.term, "menu", side_effect=self.menu))
        self.enterContext(mock.patch.object(self.term, "pause", return_value=None))
        self.wizard = flow.Wizard(self.term, start=str(self.project), python=sys.executable,
                                  owner_path=os.defpath, bash_version="fixture")
        self.checks = self.enterContext(mock.patch.object(
            self.wizard, "step_checks", side_effect=self.later_step))
        self.baseline()

    def baseline(self):
        self.before = self.snapshot(self.home)
        self.project_before = self.snapshot(self.project)
        self.legacy_before = self.snapshot(self.legacy)
        self.public_before = self.snapshot(self.home / ".ssh")

    def mismatch(self):
        self.write(self.public, (self.other + " public fixture comment\n").encode("ascii"))
        self.current_shown, self.matches = self.OTHER_SHOWN, False
        self.baseline()

    def assert_display(self):
        shown = self.output.getvalue()
        self.assertIn("Owner key in those records: " + self.OWNER_SHOWN, shown)
        self.assertIn("Your owner key file ~/.ssh/codex-agents-owner.pub: " + self.current_shown, shown)
        self.assertIn("They match: these records name your owner key." if self.matches else
                      "They do not match: these records may not be yours. Choose No unless you know why.", shown)
        self.assertNotIn("public fixture comment", shown)
        self.assertNotIn(self.owner, shown)
        self.assertNotIn(self.other, shown)

    def menu(self, default, items):
        self.term.render()
        self.prompts.append(tuple(items))
        self.assertEqual(0, default)
        self.assert_display()
        self.assertEqual(self.before, self.snapshot(self.home))
        self.assertFalse(os.path.lexists(self.home / ".s"))
        if items == ["Yes, move them", "No, leave them where they are"]:
            self.assertEqual([], self.moves)
            self.checks.assert_not_called()
            self.events.append("displayed-choice")
            if self.answer == "cancel":
                raise self.terminal.Stop(130, "public fixture cancellation")
            if self.change_after_review:
                self.write(self.signers, ("codex-agents-owner " + self.other + "\n").encode("ascii"))
                self.before = self.snapshot(self.home)
                changed = self.snapshot(self.base)
                self.addCleanup(lambda: self.assertEqual(changed, self.snapshot(self.base)))
            return self.answer
        if items == ["Yes, upgrade them", "No, leave them as they are"]:
            self.assertEqual(1, len(self.moves))
            self.events.append("upgrade-choice")
            return self.upgrade_answer
        self.fail(f"unexpected wizard question: {items}")

    def observe(self, kind, argv, source):
        self.assertIn("displayed-choice", self.events)
        self.assertEqual(0, self.answer)
        self.assert_display()
        self.checks.assert_not_called()
        self.events.append("move")
        return RealWizardMoveTests.observe(self, kind, argv, source)

    def later_step(self):
        self.assertTrue(self.wizard.legacy_settled)
        self.assertEqual("move", self.events[-1])
        self.events.append("later-step")
        raise self.LaterStepReached()

    def entry(self):
        # The interactive entry preloads before main. Keep both real, but
        # stop before step_checks can inspect providers, install or activate.
        before = self.snapshot(self.base)
        self.inproc.preload()
        from codex_agents import child_launch

        self.assertTrue(child_launch._GUARD_INSTALLED)
        self.events.append("preloaded")
        report = effects.legacy_report()
        self.assertIsInstance(report, dict)
        self.assertIs(report["present"], True)
        self.assertIs(report["usable"], True)
        self.assertEqual(self.digest, report["signers_sha256"])
        self.assertEqual(self.OWNER_SHOWN, report["signer_key"])
        self.assertEqual(self.current_shown, report["current_key"])
        self.assertIs(report["match"], self.matches)
        self.assertRegex(report["created"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual(before, self.snapshot(self.base))
        self.wizard.main()
        self.fail("entry passed the later-step boundary")

    def assert_offline(self):
        self.processes.assert_not_called()
        self.shutdowns.assert_not_called()
        self.assertEqual(self.project_before, self.snapshot(self.project))
        self.assertEqual(self.public_before, self.snapshot(self.home / ".ssh"))
        self.assertEqual([self.public.name], [path.name for path in self.public.parent.iterdir()])
        for root in (self.legacy, self.target, *self.legacy.parent.glob("codex-agents.moved-*")):
            self.assertFalse(os.path.lexists(root / "collector.sock"))

    def refused_entry(self, code=1):
        with self.assertRaises(self.terminal.Stop) as stopped:
            self.entry()
        self.assertEqual(code, stopped.exception.code)
        self.assertIn("displayed-choice", self.events)
        self.checks.assert_not_called()
        self.assert_refused_unchanged()

    def approved_entry(self):
        expected = self.database_contents(self.legacy)
        with self.assertRaises(self.LaterStepReached):
            self.entry()
        self.checks.assert_called_once_with()
        self.assertEqual(["preloaded", "displayed-choice"], self.events[:2])
        self.assert_moved(expected)

    def test_declined_mismatching_display_preserves_records_and_absent_default(self):
        self.mismatch()
        self.answer = 1
        before = self.snapshot(self.base)
        self.addCleanup(lambda: self.assertEqual(before, self.snapshot(self.base)))
        self.refused_entry()
        self.assertEqual([], self.moves)
        self.assertEqual(1, len(self.prompts))

    def test_cancelled_mismatching_display_preserves_records_and_absent_default(self):
        self.mismatch()
        self.answer = "cancel"
        before = self.snapshot(self.base)
        self.addCleanup(lambda: self.assertEqual(before, self.snapshot(self.base)))
        self.refused_entry(130)
        self.assertEqual([], self.moves)
        self.assertEqual(1, len(self.prompts))

    def test_matching_display_and_approval_move_real_records_before_later_steps(self):
        self.approved_entry()
        self.assertEqual(1, len(self.moves))
        self.assertEqual(1, len(self.prompts))

    def test_mismatching_display_and_explicit_approval_move_real_records(self):
        self.mismatch()
        self.approved_entry()
        self.assertEqual(1, len(self.moves))
        self.assertEqual(1, len(self.prompts))

    def test_signers_changed_after_real_display_refuse_without_migration(self):
        self.change_after_review = True
        self.refused_entry()
        self.assertEqual(1, len(self.moves))
        self.assertEqual("legacy_state_move_refused", self.wizard.last_reply["reason_code"])
        self.assertEqual(self.store.LEGACY_CHANGED, self.wizard.last_reply["error"])

    def test_real_display_then_declined_upgrade_preserves_older_records(self):
        self.older_schema()
        self.upgrade_answer = 1
        before = self.snapshot(self.base)
        self.addCleanup(lambda: self.assertEqual(before, self.snapshot(self.base)))
        self.refused_entry()
        self.assertEqual(1, len(self.moves))
        self.assertNotIn("--upgrade-ledger", self.moves[0])
        self.assertEqual({"ready": False, "reason_code": "ledger_upgrade_required",
                          "ledger_schema_version": 6, "state_moved": None}, self.wizard.last_reply)
        self.assertEqual(2, len(self.prompts))
        self.assertFalse(self.wizard.legacy_upgrade_approved)

    def test_real_display_and_separate_upgrade_approval_move_without_upgrading(self):
        self.older_schema()
        self.approved_entry()
        self.assertEqual(2, len(self.moves))
        self.assertNotIn("--upgrade-ledger", self.moves[0])
        self.assertEqual((*self.moves[0], "--upgrade-ledger"), self.moves[1])
        self.assertEqual(2, len(self.prompts))
        self.assertTrue(self.wizard.legacy_upgrade_approved)
        self.assertTrue(self.wizard.ledger_upgrade_approved)
        self.assertEqual(6, self.database_contents(self.target)[0])


if __name__ == "__main__":
    unittest.main()
