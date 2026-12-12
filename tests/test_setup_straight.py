"""S4 straight set-up tests, part setup_straight (split from test_setup_straight by test class, decision 423 precedent; split again by test in 0.8.75, decision 490).

See setup_straight_support.py for the shared helpers; this module runs only the tests defined here.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import REGISTERED, SetupStraightSupport  # noqa: E402


class SetupStraightTests(SetupStraightSupport):



    def test_S4_1_an_installed_project_offers_update_configure_and_quit_and_configure_keeps_the_menu(self):
        project = self.installed()
        self.start(project, REGISTERED)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        screen = self.plain(self.transcript)
        order = [screen.rindex(label) for label in ("Update this project (recommended)", "Configure", "Quit")]
        self.assertEqual(sorted(order), order)
        self.send("\x1b[B\r")  # Configure
        self.expect("Verify the install only")  # today's eight-entry menu, unchanged
        self.expect("Replace a lost owner key")


    def test_S4_2_declining_the_commit_in_set_up_leaves_the_install_uncommitted(self):
        import subprocess
        project = self.set_up_to_commit()
        self.send("\x1b[B\r")  # I will commit myself
        self.expect("Not now")  # E1 (decision 112 A): the login-start question, once
        self.send("\x1b[B\r")  # Not now
        # Not the exit status: an uncommitted install is not verified, which setup already counts as a
        # failure on every path (a leftover recorded in PLAN S4, not an S4 change).
        self.finish(timeout=90)
        tracked = subprocess.run(["git", "-C", str(project), "ls-files", ".codex/orchestration/cli.py"],
                                 capture_output=True, text=True, env=self.env).stdout
        self.assertEqual("", tracked)  # the owner's choice was kept: nothing committed
        self.assertTrue((project / ".codex" / "orchestration" / "cli.py").is_file())


    def test_S4_2_set_up_asks_the_profile_and_the_commands_rule_and_declining_writes_neither(self):
        project, checks = self.make_project(base=self.non_temporary_base())
        self.start(project, {**REGISTERED, "FAKE_ATTEST": str(self.base / "attest.count"), "FAKE_RULE": "missing"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("Set up (recommended)")
        self.send("\r")
        self.expect("Codex children")
        self.send("\x1b[B" * 5 + " \r")  # bridging on, Codex and Claude children kept on
        self.expect("Looks right")
        self.send("\r")
        self.expect("Commit now")
        self.send("\r")
        self.expect("Not now")  # E1 (decision 112 A): the login-start question, once
        self.send("\x1b[B\r")  # Not now
        self.expect("Create the profile")  # asked
        self.send("\x1b[B\r")  # Skip
        self.expect("No, not now")  # the commands rule, asked, refusal first
        self.send("\r")
        self.finish(timeout=90)
        self.assertFalse((self.home / ".codex" / "orchestrator.config.toml").exists())
        self.assertNotIn("install-codex-rule", self.rule_log.read_text() if self.rule_log.exists() else "")


    @unittest.skipUnless(sys.platform == "darwin", "the old records folder was macOS's")
    def test_S4_2_set_up_asks_before_moving_earlier_records(self):
        import os
        import stat

        def snapshot(root):
            """No-follow inventory of bytes, links, empty folders and metadata, excluding atime."""
            found = {}

            def visit(path):
                info = path.lstat()
                data = (os.readlink(path) if stat.S_ISLNK(info.st_mode)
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

        self.plant_legacy_records()
        moved = '{"ready": true, "state_moved": "/somewhere/old copy", "state_root": "/x"}'
        project, _ = self.make_project()
        home_before = snapshot(self.home)
        project_before = snapshot(project)
        self.assertFalse(os.path.lexists(self.home / ".local"))
        self.start(project, {"FAKE_REGISTER": moved, "FAKE_ATTEST": str(self.base / "attest.count")})
        # D1413: the real startup review precedes checks and all project/provider effects.
        warning = "They do not match: these records may not be yours. Choose No unless you know why."
        self.expect(warning)
        self.expect("Move these records to the protected folder?")  # asked, not implied
        self.expect("No, leave them where they are")
        self.assertEqual(home_before, snapshot(self.home))
        self.assertEqual(project_before, snapshot(project))
        self.assertFalse(os.path.lexists(self.home / ".local"))
        self.send("\x1b[B\r")  # No
        self.expect("Setup stopped: old records were not moved.")
        self.assertEqual(1, self.finish(timeout=90))
        screen = self.plain(self.transcript)
        self.assertIn("The old records were not moved, so the collector was not registered.", screen)
        self.assertIn("Setup stopped: old records were not moved.", screen)
        self.assertLess(screen.index(warning), screen.index("The old records were not moved"))
        for later in ("Everything looks good", "Project path", "Path to operational-checks.json",
                      "Set up (recommended)", "Codex children", "Looks right", "Commit now"):
            self.assertNotIn(later, screen)
        self.assertEqual(home_before, snapshot(self.home))  # source records and their bytes stay in place
        self.assertEqual(project_before, snapshot(project))  # including Git: no install, writes or commit
        self.assertFalse(os.path.lexists(self.home / ".local"))  # no destination or partial parent chain
        operations = "\n".join(self.ops_lines())
        self.assertNotIn("move-reviewed-state", operations)
        self.assertNotIn("learning-register", operations)
        # Nothing was registered or moved: the only CLI call allowed in the log is the straight billing step's
        # provider-observe (the current-signature check, decision 37).
        log = self.base / "register.log"
        check = (r"-I -B -S -X pycache_prefix=/dev/null \S+/cli\.py provider-observe "
                 r"--provider claude --project-root " + re.escape(str(project)))
        for line in (log.read_text().splitlines() if log.exists() else []):
            self.assertRegex(line, "^" + check + "$")  # only the current-signature check; any other call fails here


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(SetupStraightTests):
        if name in SetupStraightTests.__dict__:
            suite.addTest(SetupStraightTests(name))
    return suite


if __name__ == "__main__":
    unittest.main()
