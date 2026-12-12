"""S5: the Python wizard's steps, tested as pure decisions (DESIGN-0.4.0-S5-wizard.md).

Each test ports today's table for its requirement, so the new wizard decides exactly as setup.sh does.
No process, socket or sleep: unit stage.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATION = ROOT / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(1, str(ORCHESTRATION))

from setup_wizard import steps  # noqa: E402
from test_framework import requirements  # noqa: E402


class EarlyOwnerStateTests(unittest.TestCase):
    """D1413: the real startup flow settles old records before a guarded effect.

    The observer models the move's reply, not its implementation. See
    docs/requirements/094/early-move.md for the effect protocol and coverage limits.
    """

    class GuardedEffectReached(BaseException):
        pass

    class RegistrationReached(BaseException):
        pass

    def setUp(self):
        import hashlib
        import io
        import os
        import subprocess
        from unittest import mock
        from setup_wizard import effects, flow, inproc, terminal

        self.os, self.hashlib = os, hashlib
        self.flow, self.effects, self.inproc, self.terminal = flow, effects, inproc, terminal
        directory = tempfile.TemporaryDirectory(prefix="early-owner-")
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))
        self.home = self.base / "home"
        self.home.mkdir(mode=0o700)
        self.project = self.base / "project"
        self.project.mkdir(mode=0o700)
        (self.project / "README").write_bytes(b"keep this project\n")
        self.legacy = self.home / "Library" / "Application Support" / "codex-agents"
        self.target = self.home / ".local" / "state" / "codex-agents"
        self.scratch = self.base / "scratch"
        self.scratch.mkdir(mode=0o700)
        self.events = []
        self.prompts = []
        self.move_calls = []
        self.moved = False
        self.behind = False
        self.move_answer = self.upgrade_answer = 0
        self.cancel_move = self.change_signer = False
        self.report_override = None
        self.before_move = None
        self.attempted_registration = False
        self.fresh_operation = None
        self.install_answer = 0
        self.allow_guarded = False
        self.output = io.StringIO()
        self.term = terminal.Terminal(out=self.output, read=lambda count, timeout: b"",
                                      colours=terminal.NO_COLOURS, size=lambda: (100, 30))
        # The real run_inproc writes only the fixture's logs; no source operation
        # is allowed to fall through the established observer to a live effect.
        patchers = (
            mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.target.parent),
                                         "PATH": os.defpath}, clear=True),
            mock.patch.object(inproc, "sink", None),
            mock.patch.object(inproc, "hook", self.observe),
            mock.patch.object(effects, "legacy_report", self.legacy_report),
            mock.patch.object(effects, "git_executable", return_value="/usr/bin/git"),
            mock.patch.object(self.term, "menu", side_effect=self.menu),
            mock.patch.object(self.term, "pause", return_value=None),
            mock.patch.object(self.term, "call", side_effect=self.guarded_effect),
            mock.patch.object(self.term, "run_cmd", side_effect=self.guarded_effect),
            mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected real subprocess")),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.wizard = flow.Wizard(self.term, start=str(self.project), python=sys.executable,
                                  owner_path=os.defpath, bash_version="fixture")

    def snapshot(self, root):
        """No-follow inventory, including empty folders and identity, excluding atime."""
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

    def plant_legacy(self):
        self.legacy.mkdir(parents=True, mode=0o700)
        # Public fixture text, not a usable key or a credential. Fingerprint and
        # safety classification are the legacy-report effect's supplied reply.
        (self.legacy / "owner-allowed-signers").write_bytes(b"fixture reviewed signer\n")
        (self.legacy / "retained-record").write_bytes(b"keep old records\n")
        self.digest = self.hashlib.sha256((self.legacy / "owner-allowed-signers").read_bytes()).hexdigest()

    def legacy_report(self):
        self.events.append("report")
        if self.report_override is not None:
            return dict(self.report_override)
        if not self.legacy.exists():
            return {"present": False}
        return {"present": True, "usable": True, "created": "2026-01-01 00:00",
                "signer_key": "ssh-ed25519 SHA256:fixture-reviewed",
                "current_key": "ssh-ed25519 SHA256:fixture-current", "match": False,
                "signers_sha256": self.digest}

    def menu(self, default, items):
        self.term.render()
        self.prompts.append(tuple(items))
        if items == ["Yes, move them", "No, leave them where they are"]:
            self.events.append("move-choice")
            shown = self.output.getvalue()
            self.assertIn("ssh-ed25519 SHA256:fixture-reviewed", shown)
            self.assertIn("ssh-ed25519 SHA256:fixture-current", shown)
            self.assertIn("They do not match", shown)
            if self.cancel_move:
                raise self.terminal.Stop(130, "fixture cancellation")
            if self.change_signer:
                (self.legacy / "owner-allowed-signers").write_bytes(b"changed after review\n")
                # This deliberate outside change is the new preservation baseline.
                self.before_move = self.snapshot(self.home)
            return self.move_answer
        if items == ["Yes, upgrade them", "No, leave them as they are"]:
            self.events.append("upgrade-choice")
            self.assertEqual(self.before_move, self.snapshot(self.home))
            return self.upgrade_answer
        if self.attempted_registration and items[0] == "Register now":
            return 0
        if self.fresh_operation == "install" and items[0] == "Install now":
            self.events.append("install-choice")
            return self.install_answer
        # A refusal may return to a menu; stop there rather than choosing another
        # project or implicitly consenting to anything else.
        raise self.terminal.Stop(0, "fixture menu boundary")

    @staticmethod
    def reply(data, status=0):
        return status, json.dumps(data).encode(), b""

    def observe(self, kind, argv, source):
        import shutil

        # observer_argv includes interpreter flags and this clone's script path.
        args = argv[len(self.flow.PYF) + 1:]
        if "--move-legacy-state" in args:
            self.events.append("move-effect")
            self.assertIn("move-choice", self.events)
            self.assertEqual(0, self.move_answer)
            digest = args[args.index("--move-legacy-state") + 1]
            self.assertEqual(self.digest, digest)
            self.move_calls.append(tuple(args))
            current = self.hashlib.sha256((self.legacy / "owner-allowed-signers").read_bytes()).hexdigest()
            if current != digest:
                return self.reply({"ready": False, "reason_code": "legacy_state_changed"}, 2)
            if self.behind and "--upgrade-ledger" not in args:
                self.assertEqual(self.before_move, self.snapshot(self.home))
                return self.reply({"ready": False, "reason_code": "ledger_upgrade_required",
                                   "ledger_schema_version": 6, "state_moved": None}, 2)
            if self.behind:
                self.assertIn("upgrade-choice", self.events)
                self.assertEqual(0, self.upgrade_answer)
            # Model only the durable effect's success; the production migration's
            # locks, SQLite backup and rollback are deliberately not reimplemented.
            self.target.parent.mkdir(parents=True, mode=0o700)
            shutil.copytree(self.legacy, self.target)
            self.aside = self.legacy.with_name("codex-agents.moved-fixture")
            self.legacy.rename(self.aside)
            self.moved = True
            return self.reply({"ready": True, "state_moved": str(self.aside), "state_root": str(self.target)})
        if kind == "tool" and args == ["scratch", "setup-"]:
            return 0, str(self.scratch).encode(), b""
        if kind == "tool" and args == ["client-ranges"]:
            return self.reply({"clients": []})
        if self.fresh_operation is not None and kind == "installer":
            self.assertEqual(self.before_move, self.snapshot(self.home))
            self.assertEqual(self.project_before, self.snapshot(self.project))
            if "--apply" in args:
                self.assertEqual("install", self.fresh_operation)
                self.assertIn("install-choice", self.events)
                self.assertEqual(0, self.install_answer)
                # The effect stand-in uses the existing real owner-state writer.
                # It does not emulate the rest of installer application.
                state = self.effects.installer().OwnerState(create=True)
            else:
                self.assertNotIn("install-choice", self.events)
                state = self.effects.installer().OwnerState(create=False)
            state.close()
            self.events.append("fresh-installer-effect")
            raise self.GuardedEffectReached()
        if self.fresh_operation == "status" and kind == "cli" and args[:1] == ["learning-status"]:
            self.events.append("status-effect")
            return self.reply({"ready": True})
        if self.attempted_registration and kind == "cli" and args[:1] == ["learning-register"]:
            self.events.append("register")
            raise self.RegistrationReached()
        # Sign-in checks and scans can themselves reach guarded project/provider
        # subprocesses. Stop at their request, before invoking their source.
        if ((kind == "tool" and args[:1] == ["client-status"])
                or (kind == "cli" and args[:1] == ["codex-session-scan"])
                or kind in ("installer", "git", "nested", "handoff")):
            return self.guarded_effect(kind, args)
        self.fail(f"unexpected in-process operation: {kind} {args}")

    def guarded_effect(self, *args, **kwargs):
        self.events.append("guarded-effect")
        if not self.allow_guarded:
            self.fail("a guarded project/provider effect was requested before early records were settled")
        raise self.GuardedEffectReached()

    def assert_refusal_preserved(self):
        with self.assertRaises(self.terminal.Stop):
            self.wizard.run_steps(str(self.project))
        self.assertEqual(self.before_move, self.snapshot(self.home))
        self.assertEqual(self.project_before, self.snapshot(self.project))
        self.assertFalse(self.os.path.lexists(self.home / ".local"))
        self.assertNotIn("guarded-effect", self.events)
        self.assertFalse(self.moved)

    def legacy_baseline(self):
        self.plant_legacy()
        self.before_move = self.snapshot(self.home)
        self.project_before = self.snapshot(self.project)

    def test_approved_move_precedes_the_first_guarded_project_or_provider_effect(self):
        self.legacy_baseline()
        self.allow_guarded = True
        with self.assertRaises(self.GuardedEffectReached):
            self.wizard.run_steps(str(self.project))
        self.assertTrue(self.moved)
        self.assertEqual(1, len(self.move_calls))
        self.assertLess(self.events.index("move-choice"), self.events.index("move-effect"))
        self.assertLess(self.events.index("move-effect"), self.events.index("guarded-effect"))
        self.assertEqual(self.project_before, self.snapshot(self.project))
        self.assertFalse(self.legacy.exists())
        self.assertEqual(b"keep old records\n", (self.target / "retained-record").read_bytes())
        self.assertEqual(b"keep old records\n", (self.aside / "retained-record").read_bytes())

    def test_declining_early_move_leaves_both_locations_and_project_untouched(self):
        self.legacy_baseline()
        self.move_answer = 1
        self.assert_refusal_preserved()
        self.assertIn("move-choice", self.events)
        self.assertEqual([], self.move_calls)

    def test_cancelling_early_move_leaves_both_locations_and_project_untouched(self):
        self.legacy_baseline()
        self.cancel_move = True
        self.assert_refusal_preserved()
        self.assertIn("move-choice", self.events)
        self.assertEqual([], self.move_calls)

    def test_unsafe_records_and_invalid_signer_digests_refuse_before_guarded_effects(self):
        self.legacy_baseline()
        for usable, digest in ((False, self.digest), (True, "bad-digest")):
            with self.subTest(usable=usable, digest=digest):
                self.events.clear()
                self.report_override = {"present": True, "usable": usable, "signers_sha256": digest}
                self.assert_refusal_preserved()
                self.assertIn("report", self.events)
                self.assertNotIn("move-choice", self.events)
                self.assertEqual([], self.move_calls)

    def test_signer_changed_after_consent_refuses_without_a_competing_folder(self):
        self.legacy_baseline()
        self.change_signer = True
        self.assert_refusal_preserved()
        self.assertEqual(1, len(self.move_calls))
        self.assertNotIn("upgrade-choice", self.events)

    def test_declining_required_upgrade_keeps_the_approved_move_undone(self):
        self.legacy_baseline()
        self.behind = True
        self.upgrade_answer = 1
        self.assert_refusal_preserved()
        self.assertEqual(1, len(self.move_calls))
        self.assertNotIn("--upgrade-ledger", self.move_calls[0])
        self.assertLess(self.events.index("move-choice"), self.events.index("upgrade-choice"))

    def test_required_upgrade_is_approved_before_move_and_before_guarded_effects(self):
        self.legacy_baseline()
        self.behind = self.allow_guarded = True
        with self.assertRaises(self.GuardedEffectReached):
            self.wizard.run_steps(str(self.project))
        self.assertTrue(self.moved)
        self.assertEqual(2, len(self.move_calls))
        self.assertNotIn("--upgrade-ledger", self.move_calls[0])
        self.assertIn("--upgrade-ledger", self.move_calls[1])
        self.assertLess(self.events.index("upgrade-choice"), self.events.index("guarded-effect"))
        self.assertEqual(self.project_before, self.snapshot(self.project))

    def test_successful_early_move_is_not_offered_again_at_collector_registration(self):
        self.legacy_baseline()
        self.allow_guarded = True
        with self.assertRaises(self.GuardedEffectReached):
            self.wizard.run_steps(str(self.project))
        self.assertTrue(self.moved)
        # An unpacked native package exercises the real byte comparison without
        # requiring Git to enumerate tracked files in this no-process test.
        import shutil
        from unittest import mock

        attest = self.effects.attest()
        package = self.scratch / "native-package"
        shutil.copytree(attest.NATIVE_PACKAGE, package, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", ".cocolo-bytecode"))
        self.enterContext(mock.patch.object(attest, "NATIVE_PACKAGE", package))
        for relative, data in attest._runtime_bundle().items():
            path = self.project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        manifest = self.project / attest.MANIFEST_RELATIVE
        manifest.write_text(json.dumps({"version": (attest.NATIVE_PACKAGE / "VERSION").read_text().strip()}))
        self.wizard.project = str(self.project)
        self.wizard.logdir = self.scratch
        self.attempted_registration = True
        before = self.snapshot(self.home)
        with self.assertRaises(self.RegistrationReached):
            self.wizard.step_collector()
        self.assertEqual(1, self.events.count("move-choice"))
        self.assertEqual(1, len(self.move_calls))
        self.assertEqual(before, self.snapshot(self.home))

    def test_fresh_startup_without_a_setup_choice_creates_no_private_state(self):
        self.before_move = self.snapshot(self.home)
        self.project_before = self.snapshot(self.project)
        self.allow_guarded = True
        with self.assertRaises(self.GuardedEffectReached):
            self.wizard.run_steps(str(self.project))
        self.assertEqual(self.before_move, self.snapshot(self.home))
        self.assertEqual(self.project_before, self.snapshot(self.project))
        self.assertFalse(self.os.path.lexists(self.home / ".local"))
        self.assertEqual([], self.move_calls)

    def fresh_baseline(self, operation):
        self.fresh_operation = operation
        self.wizard.project = str(self.project)
        self.wizard.logdir = self.scratch
        self.before_move = self.snapshot(self.home)
        self.project_before = self.snapshot(self.project)

    def assert_fresh_unchanged(self):
        self.assertEqual(self.before_move, self.snapshot(self.home))
        self.assertEqual(self.project_before, self.snapshot(self.project))
        self.assertFalse(self.os.path.lexists(self.home / ".local"))

    def test_fresh_explicit_install_choice_can_create_private_state_at_the_installer_effect(self):
        import stat

        self.fresh_baseline("install")
        with self.assertRaises(self.GuardedEffectReached):
            self.wizard.step_install()
        self.assertIn("fresh-installer-effect", self.events)
        self.assertLess(self.events.index("install-choice"), self.events.index("fresh-installer-effect"))
        for path in (self.home / ".local", self.target.parent, self.target, self.target / "installer"):
            info = path.lstat()
            self.assertTrue(stat.S_ISDIR(info.st_mode))
            self.assertEqual(0o700, stat.S_IMODE(info.st_mode))
            self.assertEqual(self.os.geteuid(), info.st_uid)
        self.assertEqual(["installer"], sorted(path.name for path in self.target.iterdir()))
        self.assertEqual(self.project_before, self.snapshot(self.project))

    def test_fresh_install_preview_does_not_create_private_state(self):
        self.fresh_baseline("preview")
        with self.assertRaises(self.GuardedEffectReached):
            self.wizard.run_installer("Previewing the install", "install", "--target", str(self.project))
        self.assertIn("fresh-installer-effect", self.events)
        self.assert_fresh_unchanged()

    def test_fresh_verify_does_not_create_private_state(self):
        self.fresh_baseline("verify")
        with self.assertRaises(self.GuardedEffectReached):
            self.wizard.verify_install()
        self.assertIn("fresh-installer-effect", self.events)
        self.assert_fresh_unchanged()

    def test_fresh_install_cancellation_does_not_create_private_state(self):
        self.fresh_baseline("install")
        self.install_answer = 3  # Quit at the real install preview question.
        with self.assertRaises(self.terminal.Stop):
            self.wizard.step_install()
        self.assertIn("install-choice", self.events)
        self.assertNotIn("fresh-installer-effect", self.events)
        self.assert_fresh_unchanged()

    def test_fresh_plain_status_does_not_create_private_state(self):
        self.fresh_baseline("status")
        self.assertTrue(self.wizard.wait_collector_ready())
        self.assertEqual(1, self.events.count("status-effect"))
        self.assert_fresh_unchanged()


class FreshEntryTests(unittest.TestCase):
    """Ordinary interactive entry must obtain install intent before fresh preparation.

    These are deliberately red entry-order regressions, not an installer emulator.
    See docs/requirements/094/fresh-entry.md for the boundary and expected failures.
    """

    class FirstGuardedCheck(BaseException):
        pass

    class InstallApplyReached(BaseException):
        pass

    snapshot = EarlyOwnerStateTests.snapshot

    def setUp(self):
        import io
        import os
        import pwd
        import subprocess
        from unittest import mock
        from setup_wizard import effects, flow, inproc, terminal

        self.os, self.flow, self.effects, self.terminal = os, flow, effects, terminal
        directory = tempfile.TemporaryDirectory(prefix="fresh-entry-")
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))
        self.home = self.base / "home"
        self.home.mkdir(mode=0o700)
        # An empty candidate, never a real Git project or installed runtime.
        self.project = self.base / "candidate"
        self.project.mkdir(mode=0o700)
        self.scratch = self.base / "scratch"
        self.scratch.mkdir(mode=0o700)
        self.target = self.home / ".local" / "state" / "codex-agents"
        self.legacy = self.home / "Library" / "Application Support" / "codex-agents"
        self.events, self.prompts = [], []
        self.route = "setup"
        self.install_choice = "Install now"
        self.cancel = False
        self.cancel_install = False
        self.existing_home = False
        self.expect_prepared = True
        self.after_boundary = False
        self.read_only = None
        self.output = io.StringIO()
        self.term = terminal.Terminal(out=self.output, read=lambda count, timeout: b"",
                                      colours=terminal.NO_COLOURS, size=lambda: (100, 30))
        for patcher in (
            # No inherited credentials, XDG override, account, or owner state.
            mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": os.defpath}, clear=True),
            mock.patch.object(pwd, "getpwuid", return_value=pwd.struct_passwd(
                ("fixture", "x", os.getuid(), os.getgid(), "fixture", str(self.home), "/bin/false"))),
            mock.patch.object(inproc, "sink", None),
            mock.patch.object(inproc, "hook", self.observe),
            mock.patch.object(flow.platform, "system", return_value="Darwin"),
            mock.patch.object(effects, "git_executable", return_value="/usr/bin/git"),
            mock.patch.object(self.term, "menu", side_effect=self.menu),
            mock.patch.object(self.term, "pause", return_value=None),
            mock.patch.object(self.term, "call", side_effect=self.first_guarded_check),
            mock.patch.object(self.term, "run_cmd", side_effect=self.first_guarded_check),
            mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected real subprocess")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.install = effects.installer()
        self.attest = self.install.attest
        self.assertEqual(self.target, self.attest.host_paths.default_state_root())
        self.assertEqual({"present": False}, effects.legacy_report())
        # Wrap the real directory writer; never replace preparation with a reply
        # or create state on the wizard's behalf in the effect observer.
        self.prepare = self.enterContext(mock.patch.object(
            self.attest.host_paths, "prepare_default_state_root",
            wraps=self.attest.host_paths.prepare_default_state_root))
        self.wizard = flow.Wizard(self.term, start=str(self.project), python=sys.executable,
                                  owner_path=os.defpath, bash_version="fixture")
        self.baseline()

    def baseline(self):
        self.home_before = self.snapshot(self.home)
        self.project_before = self.snapshot(self.project)

    def menu(self, default, items):
        self.term.render()
        self.prompts.append(tuple(items))
        setup = next((i for i, item in enumerate(items) if item.startswith("Set up")), None)
        if setup is not None:
            self.events.append("entry-choice")
            self.assertEqual(self.home_before, self.snapshot(self.home))
            if self.cancel:
                raise self.terminal.Stop(130, "fixture cancellation")
            if self.route == "quit":
                return items.index("Quit")
            if self.route == "configure":
                return next(i for i, item in enumerate(items) if item.startswith("Configure"))
            shown = self.output.getvalue().lower()
            self.assertIn("private", shown)
            self.assertIn("folder", shown)
            self.assertIn("prepar", shown)
            self.assertIn("remain", shown)
            self.assertIn("no learning records", shown)
            self.events.append("setup-intent")
            return setup
        if items[0] == "Install now":
            self.assertEqual("configure", self.route,
                             "Set up already supplied install intent; do not ask again")
            self.assertEqual(self.home_before, self.snapshot(self.home))
            shown = self.output.getvalue().lower()
            self.assertIn("private", shown)
            self.assertIn("prepar", shown)
            self.events.append("install-choice")
            if self.cancel_install:
                raise self.terminal.Stop(130, "fixture cancellation")
            if self.install_choice == "Install now":
                self.events.append("install-intent")
            return items.index(self.install_choice)
        if items == ["Continue", "Quit"]:
            return 0
        self.fail(f"unexpected additional question (including folder consent): {items!r}")

    def assert_private_empty_state(self):
        import stat

        for path in (self.home / ".local", self.target.parent, self.target):
            info = path.lstat()
            self.assertTrue(stat.S_ISDIR(info.st_mode))
            self.assertEqual(0o700, stat.S_IMODE(info.st_mode))
            self.assertEqual(self.os.geteuid(), info.st_uid)
        self.assertEqual([], list(self.target.iterdir()), "preparation must create no records")
        self.assertFalse(self.os.path.lexists(self.legacy))
        state = self.install.OwnerState(create=False)
        try:
            self.assertIsNone(state.fd, "preparation must not create installer records")
        finally:
            state.close()

    def first_guarded_check(self, *args, **kwargs):
        self.events.append("first-guarded-check")
        if not self.existing_home:
            self.assertIn("entry-choice", self.events,
                          "ordinary fresh entry must offer its action before guarded checks")
        if self.expect_prepared:
            self.assertTrue("setup-intent" in self.events or "install-intent" in self.events,
                            "fresh preparation requires explicit installation intent")
            self.assert_private_empty_state()
            self.assertEqual(1, self.prepare.call_count)
        else:
            self.assert_unchanged()
        self.assertEqual(self.project_before, self.snapshot(self.project))
        raise self.FirstGuardedCheck()

    def observe(self, kind, argv, source):
        args = argv[len(self.flow.PYF) + 1:]
        if self.after_boundary and self.read_only is not None:
            if self.read_only == "status":
                self.assertEqual("cli", kind)
                self.assertEqual("learning-status", args[0])
            else:
                self.assertEqual("installer", kind)
                self.assertEqual("verify" if self.read_only == "verify" else "install", args[0])
                self.assertNotIn("--apply", args)
            self.assert_unchanged()
            state = self.install.OwnerState(create=False)
            try:
                self.assertIsNone(state.fd)
            finally:
                state.close()
            self.events.append("read-only-effect")
            return 0, b'{"ready": true}', b""
        if self.after_boundary and kind == "installer":
            self.assertIn("--apply", args)
            self.events.append("install-apply")
            raise self.InstallApplyReached()
        if kind == "tool" and args == ["client-ranges"]:
            return 0, b'{"clients": []}', b""
        # Includes Git, sign-in/session scans, scratch requests and previews.
        # Never execute source or claim that a production admission check passed.
        return self.first_guarded_check(kind, args)

    def enter(self):
        # Real ordinary interactive entry: no straight/update/answers flags, no
        # mocked run_steps, step_checks, step_project, or preparation helper.
        self.wizard.run_main()

    def assert_unchanged(self):
        self.assertEqual(self.home_before, self.snapshot(self.home))
        self.assertEqual(self.project_before, self.snapshot(self.project))
        self.assertEqual(0, self.prepare.call_count)

    def test_set_up_prepares_private_state_before_first_guarded_check_once(self):
        self.assertFalse(self.os.path.lexists(self.target))
        with self.assertRaises(self.FirstGuardedCheck):
            self.enter()
        self.assertEqual(1, self.events.count("setup-intent"))
        self.assertNotIn("install-choice", self.events)
        self.assertLess(self.events.index("setup-intent"), self.events.index("first-guarded-check"))

    def separate_account_home(self):
        # A non-account HOME cannot activate a launch copy. Keep the whole-home
        # equality tests for this mode and verify the account-home mode below.
        from unittest import mock
        alternate = self.base / "alternate-home"
        alternate.mkdir(mode=0o700)
        before = self.snapshot(alternate)
        self.addCleanup(lambda: self.assertEqual(before, self.snapshot(alternate)))
        self.enterContext(mock.patch.dict(self.os.environ, {"HOME": str(alternate)}))
        self.assertEqual(self.target, self.attest.host_paths.default_state_root())
        self.assertIsNone(self.flow.bytecode_records().record_home())

    def test_set_up_does_not_repeat_install_consent_or_preparation_at_install(self):
        self.separate_account_home()
        with self.assertRaises(self.FirstGuardedCheck):
            self.enter()
        prepared = self.snapshot(self.home)
        # Beyond the boundary, supply only the preview UI data; stop before apply.
        self.after_boundary = True
        self.wizard.project = str(self.project)
        self.wizard.logdir = self.scratch
        self.wizard.plan = []
        with self.assertRaises(self.InstallApplyReached):
            self.wizard.step_install()
        self.assertEqual(1, self.events.count("setup-intent"))
        self.assertNotIn("install-choice", self.events)
        self.assertEqual(1, self.prepare.call_count)
        self.assertEqual(prepared, self.snapshot(self.home))
        self.assertEqual(self.project_before, self.snapshot(self.project))

    def test_configure_requires_explicit_install_before_preparation(self):
        self.route = "configure"
        with self.assertRaises(self.FirstGuardedCheck):
            self.enter()
        self.assertNotIn("setup-intent", self.events)
        self.assertEqual(1, self.events.count("install-intent"))
        self.assertLess(self.events.index("entry-choice"), self.events.index("install-intent"))
        self.assertLess(self.events.index("install-intent"), self.events.index("first-guarded-check"))

    def test_quitting_entry_does_not_initialize(self):
        self.route = "quit"
        with self.assertRaises(self.terminal.Stop):
            self.enter()
        self.assertIn("entry-choice", self.events)
        self.assertNotIn("first-guarded-check", self.events)
        self.assert_unchanged()

    def test_cancelling_entry_does_not_initialize(self):
        self.cancel = True
        with self.assertRaises(self.terminal.Stop):
            self.enter()
        self.assertIn("entry-choice", self.events)
        self.assertNotIn("first-guarded-check", self.events)
        self.assert_unchanged()

    def test_configure_declining_install_does_not_initialize(self):
        self.route, self.install_choice = "configure", "Skip the install"
        self.expect_prepared = False
        with self.assertRaises((self.terminal.Stop, self.FirstGuardedCheck)):
            self.enter()
        self.assertIn("install-choice", self.events)
        self.assertNotIn("install-intent", self.events)
        self.assert_unchanged()

    def test_configure_quitting_install_does_not_initialize(self):
        self.route, self.install_choice = "configure", "Quit"
        with self.assertRaises(self.terminal.Stop):
            self.enter()
        self.assertIn("install-choice", self.events)
        self.assertNotIn("first-guarded-check", self.events)
        self.assert_unchanged()

    def test_configure_cancelling_install_does_not_initialize(self):
        self.route, self.cancel_install = "configure", True
        with self.assertRaises(self.terminal.Stop):
            self.enter()
        self.assertIn("install-choice", self.events)
        self.assertNotIn("first-guarded-check", self.events)
        self.assert_unchanged()

    def test_status_with_account_home_records_only_the_required_safety_marker(self):
        self.account_marker("status")

    def test_apply_with_account_home_records_only_the_required_safety_marker(self):
        self.account_marker("apply")

    def account_marker(self, operation):
        import stat
        from unittest import mock
        records = self.flow.bytecode_records()
        self.assertEqual(self.home, records.record_home())
        if operation == "apply":
            with self.assertRaises(self.FirstGuardedCheck):
                self.enter()
        else:
            self.route, self.expect_prepared = "configure", False
            self.install_choice = "Skip the install"
            with self.assertRaises(self.terminal.Stop):
                self.enter()
            self.assert_unchanged()
            self.route, self.expect_prepared = "setup", True
        self.wizard.project = str(self.project)
        self.wizard.logdir = self.scratch
        self.wizard.plan = []
        before = self.snapshot(self.home)
        marker = records.unproven_marker(self.project, self.home)
        self.assertFalse(self.os.path.lexists(marker))

        def observed(kind, argv, source):
            if operation == "apply":
                self.assertEqual("installer", kind)
                self.assertIn("--apply", argv)
            else:
                self.assertEqual("cli", kind)
                self.assertIn("learning-status", argv)
            self.assertTrue(records.unproven_recorded(self.project, self.home))
            raise self.InstallApplyReached()

        from setup_wizard import inproc
        with mock.patch.object(inproc, "hook", observed), self.assertRaises(self.InstallApplyReached):
            if operation == "apply":
                self.wizard.step_install()
            else:
                self.wizard.wait_collector_ready()
        current = self.snapshot(self.home)
        paths = set()
        item = marker
        while item != self.home:
            paths.add(str(item.relative_to(self.home)))
            mode = item.lstat().st_mode
            self.assertEqual(0o600 if item == marker else 0o700, stat.S_IMODE(mode))
            self.assertTrue(stat.S_ISREG(mode) if item == marker else stat.S_ISDIR(mode))
            item = item.parent
        self.assertEqual(set(before) | paths, set(current))
        for name in before:
            if name != "." and name not in paths:
                self.assertEqual(before[name], current[name])
        self.assertEqual({"format": 1, "project_root": str(self.project)}, json.loads(marker.read_bytes()))
        self.assertEqual(self.project_before, self.snapshot(self.project))
        self.assertEqual(int(operation == "apply"), self.prepare.call_count)
        if operation == "status":
            self.assertFalse(self.os.path.lexists(self.target))

    def read_only_entry(self, operation):
        if operation == "status":
            self.separate_account_home()
        self.route, self.expect_prepared = "configure", False
        self.install_choice = "Skip the install"
        with self.assertRaises((self.terminal.Stop, self.FirstGuardedCheck)):
            self.enter()
        self.assertIn("entry-choice", self.events)
        self.assertIn("install-choice", self.events)
        self.assertNotIn("setup-intent", self.events)
        self.assertNotIn("install-intent", self.events)
        self.after_boundary, self.read_only = True, operation
        self.wizard.project = str(self.project)
        self.wizard.logdir = self.scratch
        if operation == "preview":
            self.assertEqual(0, self.wizard.run_installer(
                "Previewing the install", "install", "--target", str(self.project)))
        elif operation == "verify":
            self.assertTrue(self.wizard.verify_install())
        else:
            self.assertTrue(self.wizard.wait_collector_ready())
        self.assertEqual(1, self.events.count("read-only-effect"))
        self.assert_unchanged()

    def test_configure_preview_does_not_initialize(self):
        self.read_only_entry("preview")

    def test_configure_verify_does_not_initialize(self):
        self.read_only_entry("verify")

    def test_configure_status_does_not_initialize(self):
        self.read_only_entry("status")

    def test_existing_private_home_is_preserved_at_first_guarded_check(self):
        self.install._prepare_owner_state()
        (self.target / "retained-record").write_bytes(b"public fixture record\n")
        self.prepare.reset_mock()
        self.baseline()
        self.expect_prepared, self.existing_home = False, True
        with self.assertRaises(self.FirstGuardedCheck):
            self.enter()
        self.assert_unchanged()

    def assert_unsafe_entry_refused(self):
        self.baseline()
        with self.assertRaises((self.terminal.Stop, self.install.InstallRefused)):
            self.enter()
        self.assertNotIn("first-guarded-check", self.events)
        self.assert_unchanged()

    def test_symlinked_private_parent_refuses_without_initializing(self):
        outside = self.base / "outside"
        outside.mkdir(mode=0o700)
        (outside / "keep").write_bytes(b"public untouched fixture\n")
        before = self.snapshot(outside)
        (self.home / ".local").symlink_to(outside, target_is_directory=True)
        self.assert_unsafe_entry_refused()
        self.assertEqual(before, self.snapshot(outside))

    def test_non_directory_private_parent_refuses_without_initializing(self):
        (self.home / ".local").write_bytes(b"keep this obstruction\n")
        self.assert_unsafe_entry_refused()

    def test_writable_private_parent_refuses_without_initializing(self):
        parent = self.home / ".local"
        parent.mkdir(mode=0o700)
        parent.chmod(0o777)
        self.assert_unsafe_entry_refused()

    def test_symlinked_state_root_refuses_without_initializing(self):
        outside = self.base / "outside-state"
        outside.mkdir(mode=0o700)
        (outside / "keep").write_bytes(b"public untouched fixture\n")
        before = self.snapshot(outside)
        (self.home / ".local").mkdir(mode=0o700)
        self.target.parent.mkdir(mode=0o700)
        self.target.symlink_to(outside, target_is_directory=True)
        self.assert_unsafe_entry_refused()
        self.assertEqual(before, self.snapshot(outside))


@unittest.skipUnless(sys.platform == "darwin", "legacy display uses the real macOS resolver")
class LegacyDisplayTests(unittest.TestCase):
    """094: real early report, public bytes only, with the process guard in force.

    These are regression expectations, not expected failures. See
    docs/requirements/094/legacy-display.md for the known pre-consent failure.
    """

    # Existing serialization fixtures: cocolo_conformance_reference.key (x * 32)
    # and test_owner_key_contracts.public_value (bytes(range(32))). No private half.
    OWNER = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4"
    OTHER = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f"
    OWNER_SHOWN = "ssh-ed25519 SHA256:lA19YOwnA8sKEBzmWH//YfBfLIamgNX1CzTbbjRJ13M"
    OTHER_SHOWN = "ssh-ed25519 SHA256:ZkAslGjFiUHdGf/WUL8rQvkib4PTvQatUV0OUQSncCA"

    class MoveBoundary(BaseException):
        pass

    @classmethod
    def setUpClass(cls):
        from test_worker import Guard

        # The real sticky audit guard is installed before loading/reporting.
        # Component restrictions forbid every process and socket. Never remove,
        # patch, clear violations from, or grant an exception to this guard.
        cls.process_guard = Guard("component", __name__ + ".LegacyDisplayTests")
        cls.process_guard.install()

    def setUp(self):
        import hashlib
        import io
        import os
        import pwd
        from unittest import mock

        self.os, self.hashlib, self.mock = os, hashlib, mock
        directory = tempfile.TemporaryDirectory(prefix="ld", dir=os.path.realpath("/tmp"))
        self.addCleanup(directory.cleanup)
        self.base = Path(os.path.realpath(directory.name))
        self.home, self.project = self.base / "home", self.base / "project"
        self.home.mkdir(mode=0o700)
        self.project.mkdir(mode=0o700)
        (self.project / "README").write_bytes(b"public disposable project\n")
        self.legacy = self.home / "Library" / "Application Support" / "codex-agents"
        self.target = self.home / ".local" / "state" / "codex-agents"
        self.legacy.mkdir(parents=True, mode=0o700)
        self.signers = self.legacy / "owner-allowed-signers"
        self.write(self.signers, ("codex-agents-owner " + self.OWNER + "\n").encode())
        self.write(self.legacy / "retained-record", b"public old records\x00\xff\n")
        self.public = self.home / ".ssh" / "codex-agents-owner.pub"
        self.write(self.public, (self.OWNER + " public fixture\n").encode())
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(self.home), "XDG_STATE_HOME": str(self.target.parent),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"), "PATH": os.defpath,
        }, clear=True))
        # Do not consult the real account database even to construct the reply.
        account = pwd.struct_passwd(("public-fixture", "*", os.getuid(), os.getgid(),
                                     "Public fixture", str(self.home), "/usr/bin/false"))
        self.enterContext(mock.patch.object(pwd, "getpwuid", return_value=account))
        self.enterContext(mock.patch.object(pwd, "getpwnam", return_value=account))
        self.enterContext(mock.patch.object(sys, "dont_write_bytecode", True))
        from setup_wizard import effects, flow, terminal

        self.effects, self.flow, self.terminal = effects, flow, terminal
        self.enterContext(mock.patch.object(effects, "_ATTEST", None))
        self.attest = effects.attest()
        self.enterContext(mock.patch.object(self.attest, "ACCOUNT_HOME", str(self.home)))
        self.assertEqual(self.home, self.attest.account_home())
        self.assertEqual(self.home, self.attest.host_paths.account_home())
        self.assertEqual(self.legacy, self.attest.host_paths.legacy_state_root())
        self.assertEqual(self.target, self.attest.host_paths.default_state_root())
        self.events = []
        real_ssh = self.attest.ssh

        def observe_ssh(*args, **kwargs):
            self.events.append("report-process-request")
            return real_ssh(*args, **kwargs)

        # Observes, then executes the real helper; it cannot supply fingerprints
        # or intercept/bypass the real subprocess audit guard.
        self.ssh = self.enterContext(mock.patch.object(self.attest, "ssh", side_effect=observe_ssh))
        self.violation_start = len(self.process_guard.violations)
        self.output = io.StringIO()
        self.term = terminal.Terminal(out=self.output, read=lambda count, timeout: b"",
                                      colours=terminal.NO_COLOURS, size=lambda: (100, 30))
        self.wizard = flow.Wizard(self.term, start=str(self.project), python=sys.executable,
                                  owner_path=os.defpath, bash_version="fixture")

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_bytes(data)
        path.chmod(0o600)

    def snapshot(self, root):
        """No-follow identities, modes, owners, timestamps and bytes; excludes atime."""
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

    def preserve_fixture(self):
        # Registered after each test's deliberate input changes. Cleanups run on
        # assertion failures too, while HOME/account isolation is still in force.
        before = self.snapshot(self.base)
        self.addCleanup(lambda: self.assertEqual(before, self.snapshot(self.base)))

    def assert_report(self, current, match):
        report = self.effects.legacy_report()
        self.assertIsInstance(report, dict, "real legacy report failed before consent")
        self.assertIs(report["present"], True)
        self.assertIs(report["usable"], True)
        self.assertEqual(self.hashlib.sha256(self.signers.read_bytes()).hexdigest(), report["signers_sha256"])
        self.assertEqual(self.OWNER_SHOWN, report["signer_key"])
        self.assertEqual(current, report["current_key"])
        self.assertIs(report["match"], match)
        self.assertRegex(report["created"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual([], self.events, "public-key display requested a process")
        self.assertEqual([], self.process_guard.violations[self.violation_start:])
        return report

    def test_real_report_displays_exact_matching_public_fingerprints(self):
        self.preserve_fixture()
        self.assert_report(self.OWNER_SHOWN, True)

    def test_real_report_displays_exact_mismatching_public_fingerprints(self):
        self.write(self.public, (self.OTHER + " public fixture\n").encode())
        self.preserve_fixture()
        self.assert_report(self.OTHER_SHOWN, False)

    def test_malformed_type_fields_are_safe_and_do_not_request_a_process(self):
        self.write(self.signers, b"codex-agents-owner \x1b[31mevil AAAA\n")
        self.write(self.public, b"\x1b[31mevil AAAA\n")
        self.preserve_fixture()
        report = self.effects.legacy_report()
        self.assertIsInstance(report, dict)
        self.assertIs(report["present"], True)
        self.assertIs(report["usable"], True)
        self.assertEqual(self.hashlib.sha256(self.signers.read_bytes()).hexdigest(), report["signers_sha256"])
        for field in ("signer_key", "current_key", "match"):
            self.assertIsNone(report[field])
        self.assertNotIn("\x1b", json.dumps(report, ensure_ascii=False))
        self.assertNotIn("evil", json.dumps(report))
        self.ssh.assert_not_called()
        self.assertEqual([], self.process_guard.violations[self.violation_start:])

    def test_malformed_ed25519_blob_stays_safe_without_a_process(self):
        self.write(self.signers, b"codex-agents-owner ssh-ed25519 !!!\n")
        self.write(self.public, b"ssh-ed25519 !!!\n")
        self.preserve_fixture()
        report = self.effects.legacy_report()
        self.assertIsInstance(report, dict)
        self.assertIs(report["present"], True)
        self.assertIs(report["usable"], True)
        self.assertEqual(self.hashlib.sha256(self.signers.read_bytes()).hexdigest(), report["signers_sha256"])
        for field in ("signer_key", "current_key", "match"):
            self.assertIsNone(report[field])
        self.assertEqual([], self.process_guard.violations[self.violation_start:])

    def test_real_report_does_not_attempt_spawn_with_real_guard_already_in_force(self):
        self.preserve_fixture()
        report = self.effects.legacy_report()
        # An earlier worker audit hook can reject the launch before this class's
        # hook sees it. The forwarding observer still records the helper request.
        self.assertEqual([], self.events, "legacy display requested ssh before any guarded wizard step")
        self.assertEqual([], self.process_guard.violations[self.violation_start:],
                         "legacy display attempted a process before any guarded wizard step")
        self.assertIsInstance(report, dict)
        self.assertEqual(self.OWNER_SHOWN, report["signer_key"])

    def early_choice(self, answer):
        self.write(self.public, (self.OTHER + " public fixture\n").encode())
        self.preserve_fixture()
        real_report = self.effects.legacy_report

        def report():
            self.events.append("report")
            return real_report()

        def menu(default, items):
            self.term.render()
            self.assertEqual(["Yes, move them", "No, leave them where they are"], items)
            self.events.append("move-choice")
            shown = self.output.getvalue()
            self.assertIn(self.OWNER_SHOWN, shown)
            self.assertIn(self.OTHER_SHOWN, shown)
            self.assertIn("They do not match", shown)
            if answer == "cancel":
                raise self.terminal.Stop(130, "public fixture cancellation")
            return answer

        def move(*args, **kwargs):
            self.events.append("move-boundary")
            self.assertEqual(0, answer)
            self.assertIn("move-choice", self.events)
            self.assertEqual(("move-reviewed-state", "--project-root", str(self.project),
                              "--move-legacy-state", self.hashlib.sha256(self.signers.read_bytes()).hexdigest()), args)
            raise self.MoveBoundary()

        self.enterContext(self.mock.patch.object(self.effects, "legacy_report", side_effect=report))
        self.enterContext(self.mock.patch.object(self.term, "menu", side_effect=menu))
        checks = self.enterContext(self.mock.patch.object(
            self.wizard, "step_checks", side_effect=AssertionError("unexpected first guarded step")))
        self.enterContext(self.mock.patch.object(self.wizard, "owner_tool", side_effect=move))
        try:
            self.wizard.run_steps(str(self.project))
        except self.terminal.Stop as stopped:
            self.assertNotEqual(0, answer, "approval failed before the move boundary: " + repr(self.events))
            self.assertEqual(130 if answer == "cancel" else 1, stopped.code, repr(self.events))
        except self.MoveBoundary:
            self.assertEqual(0, answer)
        else:
            self.fail("early legacy choice did not stop at the fixture boundary")
        finally:
            checks.assert_not_called()
        self.assertIn("move-choice", self.events, repr(self.events))
        self.assertLess(self.events.index("report"), self.events.index("move-choice"))
        self.assertEqual(answer == 0, "move-boundary" in self.events)
        self.assertNotIn("report-process-request", self.events, repr(self.events))
        self.assertEqual([], self.process_guard.violations[self.violation_start:])

    def test_ordinary_approval_displays_real_report_before_move(self):
        self.early_choice(0)

    def test_ordinary_decline_displays_real_report_and_preserves_directories(self):
        self.early_choice(1)

    def test_ordinary_cancellation_displays_real_report_and_preserves_directories(self):
        self.early_choice("cancel")


class BillingCurrentTests(unittest.TestCase):
    """S4-3 (DESIGN-0.4.0-S4-straight.md revision 2): an update skips the attestation only when every
    enabled provider was observed and the status says its current account is attested."""

    ROUTING = steps.provider_routing("off", "on", "claude-sonnet-5-5", "off")
    BOTH = steps.provider_routing("on", "on", "claude-sonnet-5-5", "off")

    @staticmethod
    def status(codex="present", claude="present", **extra):
        return {"ready": True, "provider_attestations": {"codex": {"state": codex}, "claude": {"state": claude}},
                **extra}

    def test_S4_3_only_a_complete_current_answer_skips(self) -> None:
        ok = {"codex": True, "claude": True}
        cases = [
            ("every enabled provider present", self.BOTH, ok, self.status(), True),
            ("a disabled provider does not count", self.ROUTING, {"claude": True}, self.status(codex="missing"), True),
            ("one missing", self.BOTH, ok, self.status(codex="missing"), False),
            ("identity missing", self.BOTH, ok, self.status(claude="identity_missing"), False),
            ("unavailable", self.BOTH, ok, self.status(claude="unavailable"), False),
            ("an observe failed", self.BOTH, {"codex": True, "claude": False}, self.status(), False),
            ("an enabled provider not observed", self.BOTH, {"claude": True}, self.status(), False),
            ("status not ready", self.BOTH, ok, self.status(ready=False), False),
            ("status malformed", self.BOTH, ok, {"ready": True, "provider_attestations": []}, False),
            ("status entry malformed", self.BOTH, ok,
             {"ready": True, "provider_attestations": {"codex": "present", "claude": {"state": "present"}}}, False),
            ("no status", self.BOTH, ok, None, False),
            ("routing unreadable", "{", ok, self.status(), False),
            ("routing with nothing enabled", '{"version": 1, "providers": {}}', ok, self.status(), False),
        ]
        for name, routing, observed, status, expected in cases:
            with self.subTest(name):
                self.assertIs(expected, steps.billing_current(routing, observed, status))

    def test_S4_3_only_the_exact_present_state_counts_and_an_empty_routing_never_skips(self) -> None:
        # Review 040-screens-r1 MED-1 and LOW (owner decision 37): an expired, replaced-key, changed-statement or
        # unknown state is not "present", and with nothing enabled the check is not vacuously true.
        ok = {"codex": True, "claude": True}
        for state in ("expired", "stale", "replaced", "changed", "Present", "present ", "", None, True, "missing"):
            with self.subTest(state=state):
                self.assertIs(False, steps.billing_current(self.BOTH, ok, self.status(claude=state)))
        for routing in ('{"version": 1, "providers": {}}',
                        '{"version": 1, "providers": {"codex": {"enabled": false}, "claude": {"enabled": false}}}'):
            with self.subTest(routing=routing):
                self.assertIs(False, steps.billing_current(routing, {}, self.status()))
                self.assertIs(False, steps.billing_current(routing, ok, self.status()))
        self.assertIs(False, steps.billing_current(self.BOTH, {}, self.status()))
        self.assertIs(False, steps.billing_current(self.BOTH, {"codex": 1, "claude": "yes"}, self.status()))


class HomeMarkerTests(unittest.TestCase):
    """W3.1: leading home markers are expanded; everything else is left alone."""

    def test_leading_home_markers_are_expanded(self) -> None:
        home = "/Users/<you>"
        cases = {
            "~": home,
            "~/Code/app": f"{home}/Code/app",
            "~/my app": f"{home}/my app",
            "$HOME": home,
            "$HOME/Code/app": f"{home}/Code/app",
            "${HOME}/Code/app": f"{home}/Code/app",
            "  ~/Code/app  ": f"{home}/Code/app",
            "'~/Code/app'": f"{home}/Code/app",
            '"$HOME/Code/app"': f"{home}/Code/app",
            "/Code/app": "/Code/app",
            "Code/app": "Code/app",
            "~other/Code": "~other/Code",
            "/a/~/b": "/a/~/b",
            "$HOMEWORK/x": "$HOMEWORK/x",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(expected, steps.expand_home(value, home))


class RoutingChoiceTests(unittest.TestCase):
    """W4.1-W4.3: four choices make a routing the router's own validator accepts."""

    def test_four_choices_are_required(self) -> None:
        with self.assertRaises(steps.ChoiceError):
            steps.provider_routing("on", "on")

    def test_invalid_provider_choices_are_refused(self) -> None:
        for case in (
            ("off", "off", "-", "off"),
            ("on", "on", "-", "off"),
            ("on", "off", "-", "on"),
            ("on", "on", "bad model", "off"),
            ("maybe", "on", "claude-haiku-5-5", "off"),
        ):
            with self.subTest(case=case), self.assertRaises(steps.ChoiceError):
                steps.provider_routing(*case)

    def test_routing_matches_the_router_validator(self) -> None:
        from codex_agents.routing import load_policy, validate_provider_routing
        policy = load_policy(ORCHESTRATION / "config" / "routing-policy.json")
        models = "claude-opus-5-5,claude-sonnet-5-5,claude-haiku-5-5"
        for case in (
            ("on", "on", models, "off"),
            ("on", "on", "claude-haiku-5-5", "on"),
            ("on", "off", "-", "off"),
            ("off", "on", "claude-sonnet-5-5,claude-opus-5-5", "off"),
        ):
            with self.subTest(case=case):
                raw = steps.provider_routing(*case)
                with tempfile.TemporaryDirectory() as directory:
                    validate_provider_routing(Path(directory), raw.encode(), policy)
                config = json.loads(raw)
                self.assertEqual(case[0] == "on", config["providers"]["codex"]["enabled"])
                self.assertEqual(case[1] == "on", config["providers"]["claude"]["enabled"])
                self.assertEqual(case[3] == "on", config["codex_primary_may_bridge_to_claude"])
                if case[1] == "on":
                    self.assertEqual(case[2].split(","), config["providers"]["claude"]["models"])
                else:
                    self.assertNotIn("models", config["providers"]["claude"])

    def test_routing_is_the_same_as_setup_sh_writes(self) -> None:
        """Byte for byte what today's `setup.sh --print-provider-routing` writes (captured 2026-11-19), so
        an installed routing file does not change."""
        today = {
            ("on", "on", "claude-haiku-5-5", "on"):
                '{\n  "version": 1,\n  "providers": {\n    "codex": {"enabled": true},\n'
                '    "claude": {"enabled": true, "models": ["claude-haiku-5-5"]}\n  },\n'
                '  "codex_primary_may_bridge_to_claude": true\n}\n',
            ("on", "off", "-", "off"):
                '{\n  "version": 1,\n  "providers": {\n    "codex": {"enabled": true},\n'
                '    "claude": {"enabled": false}\n  },\n  "codex_primary_may_bridge_to_claude": false\n}\n',
        }
        for case, expected in today.items():
            with self.subTest(case=case):
                self.assertEqual(expected, steps.provider_routing(*case))



class ProfileTests(unittest.TestCase):
    """W8.1 and W4.6: the orchestrator profile, decided from its bytes (the safe read is an effect)."""

    def test_profile_compares_effective_settings_not_bytes(self) -> None:
        header = "# written by hand SECRET\n\n"
        same = (header + 'sandbox_mode = "workspace-write"  # keep\n\n'
                "[sandbox_workspace_write]\nnetwork_access = true\n")
        self.assertEqual("same", steps.profile_difference(same.encode()))
        self.assertEqual("same", steps.profile_difference((same + 'writable_roots = ["x"]\n').encode()))
        self.assertEqual("network_access", steps.profile_difference(same.replace("= true", "= false").encode()))
        self.assertEqual("sandbox_mode", steps.profile_difference(same.replace("workspace-write", "read-only").encode()))
        self.assertEqual("network_access", steps.profile_difference(b'sandbox_mode = "workspace-write"\n'))
        self.assertEqual("unreadable", steps.profile_difference(b"this is [not toml"))
        self.assertEqual("unreadable", steps.profile_difference(None))

    def test_profile_larger_than_the_read_limit_is_unreadable(self) -> None:
        good = 'sandbox_mode = "workspace-write"\n[sandbox_workspace_write]\nnetwork_access = true\n'
        padded = good + "# pad\n" * 12000 + "network_access = false\n"
        self.assertGreater(len(padded), 65536)
        self.assertEqual("unreadable", steps.profile_difference(padded.encode()))
        self.assertEqual("same", steps.profile_difference((good + "# pad\n" * 100).encode()))

    def test_network_follows_the_last_setting_in_its_own_table(self) -> None:
        secret = "# SECRET\nmodel = \"x\"\n"
        enabled = (secret + 'sandbox_mode = "workspace-write"\n\n[other]\nnetwork_access = false\n\n'
                   "[sandbox_workspace_write]  # allow network\nnetwork_access   =   true # yes\n")
        self.assertTrue(steps.profile_network_on(enabled.encode()))
        for name, profile in {
            "network off": secret + "[sandbox_workspace_write]\nnetwork_access = false\n",
            "setting in another table": secret + "[other]\nnetwork_access = true\n",
            "setting before any table": "network_access = true\n",
            "last assignment wins": "[sandbox_workspace_write]\nnetwork_access = true\nnetwork_access = false\n",
            "commented out": "[sandbox_workspace_write]\n# network_access = true\n",
        }.items():
            with self.subTest(profile=name):
                self.assertFalse(steps.profile_network_on(profile.encode()))
        self.assertFalse(steps.profile_network_on(None))

    def test_codex_hint(self) -> None:
        """W4.6: `codex -p orchestrator` only when the profile turns network on, or is ready; else why."""
        for wanted, ready, network in ((True, False, True), (False, False, True), (True, True, True), (True, True, False)):
            with self.subTest(wanted=wanted, ready=ready, network=network):
                self.assertEqual("codex -p orchestrator", steps.codex_hint(wanted, ready, network)[0])
        command, why = steps.codex_hint(True, False, False)
        self.assertEqual("codex", command)
        self.assertIn("network_access = true", why)
        self.assertIn("missing", why)
        command, why = steps.codex_hint(False, False, False)
        self.assertEqual("codex", command)
        self.assertIn("not chosen", why)


class CodexPrimaryTests(unittest.TestCase):
    """W4.5: whether a Codex session may orchestrate, from the routing file's bytes."""

    def test_codex_primary_follows_the_provider_configuration(self) -> None:
        self.assertTrue(steps.codex_primary(None))  # No file: only Codex is enabled.
        for choices, expected in (
            (("on", "off", "-", "off"), True),
            (("off", "on", "claude-opus-5-5", "on"), True),
            (("on", "on", "claude-opus-5-5", "off"), True),
            (("off", "on", "claude-opus-5-5", "off"), False),
        ):
            with self.subTest(choices=choices):
                self.assertEqual(expected, steps.codex_primary(steps.provider_routing(*choices).encode()))
        self.assertFalse(steps.codex_primary(b"{"))



class RegistrationOutcomeTests(unittest.TestCase):
    """W6.5 and W6.2: what the collector step says after learning-register, one fixed sentence each."""

    def lines(self, reply, moved=None):
        return " ".join(steps.registration_outcome(reply, moved)[1])

    def test_each_failure_says_how_far_it_got_and_never_the_misleading_sentence(self) -> None:
        for reason, said, never in (
            ("ledger_upgrade_failed", "Your records were not upgraded: they are as the earlier version left them.",
             "were upgraded, but"),
            ("registration_incomplete_after_upgrade", "Your records were upgraded, but registering this project did not",
             "as the earlier version left them"),
            ("collector_not_started_after_registration", "This project is registered, but the collector",
             "did not finish"),
            ("ledger_upgrade_unknown", "could not be read afterwards. Delete nothing", "as the earlier version left them"),
        ):
            with self.subTest(reason=reason):
                reply = {"ready": False, "reason_code": reason, "ledger_copy": "/kept/old ledger",
                         "state_moved": "/somewhere/old copy"}
                ok, lines = steps.registration_outcome(reply, None)
                text = " ".join(lines)
                self.assertFalse(ok)
                self.assertIn("Collector registration failed", text)
                self.assertIn(said, text)
                self.assertNotIn(never, text)
                self.assertIn("A copy of the records as they were before the upgrade is at /kept/old ledger", text)
                self.assertIn("stay there; the old copy is at /somewhere/old copy", text)

    def test_a_failed_upgrade_names_its_cause_without_control_characters(self) -> None:
        text = self.lines({"ready": False, "reason_code": "ledger_upgrade_failed", "cause": "disk\x1b[2J full"})
        self.assertIn("What stopped it: disk[2J full.", text)
        self.assertNotIn("\x1b", text)

    def test_success_names_the_kept_copy_and_the_move_without_control_characters(self) -> None:
        ok, lines = steps.registration_outcome({"ready": True, "ledger_copy": "/kept/old ledger"}, "/old\x7f copy")
        text = " ".join(lines)
        self.assertTrue(ok)
        self.assertIn("Upgraded your orchestrator records. A copy of them as they were is at /kept/old ledger", text)
        self.assertIn("Moved your orchestrator records once to a protected folder", text)
        self.assertIn("/old copy", text)
        self.assertNotIn("\x7f", text)

    def test_no_move_no_records_sentence(self) -> None:
        self.assertNotIn("Moved your orchestrator records", self.lines({"ready": True}))



class ProjectChoiceTests(unittest.TestCase):
    """W3.2 and W3.4: which projects are offered, how the list is kept, and what a bad path says."""

    def test_projects_set_up_before_are_offered_and_this_folder_once(self) -> None:
        installed = {"/p/first", "/p/second"}
        lines = ["/p/first", "/p/second", "/p/gone", "relative/is-skipped", "/p/bad\x1bname"]
        paths, items = steps.project_choices(lines, "/p/second", "/orchestrator",
                                             installed.__contains__, lambda path: True)
        self.assertEqual(["/p/first", "/p/second"], paths)
        self.assertEqual(["/p/first", "/p/second", "Another folder...", "Quit"], items)  # This folder listed already.
        paths, items = steps.project_choices(["/p/first"], "/p/other", "/orchestrator",
                                             installed.__contains__, lambda path: True)
        self.assertEqual(["/p/first", "/p/other"], paths)
        self.assertEqual("/p/other (this folder)", items[1])
        self.assertEqual(([], []), steps.project_choices([], "/p/other", "/orchestrator",
                                                         installed.__contains__, lambda path: True))

    def test_the_orchestrator_and_a_folder_outside_git_are_never_offered_as_this_folder(self) -> None:
        installed = {"/p/first"}
        for default, is_git in (("/orchestrator", True), ("/p/plain", False)):
            with self.subTest(default=default):
                paths, _ = steps.project_choices(["/p/first"], default, "/orchestrator",
                                                 installed.__contains__, lambda path, git=is_git: git)
                self.assertEqual(["/p/first"], paths)

    def test_a_chosen_project_goes_first_and_the_list_keeps_ten(self) -> None:
        lines = [f"/p/{n}" for n in range(12)]
        kept = steps.remembered(lines, "/p/5")
        self.assertEqual("/p/5", kept[0])
        self.assertEqual(10, len(kept))
        self.assertEqual(1, kept.count("/p/5"))
        self.assertIsNone(steps.remembered(lines, "relative"))
        self.assertIsNone(steps.remembered(lines, "/p/bad\x01"))

    def test_a_path_that_cannot_be_opened_is_reported_exactly(self) -> None:
        lines = steps.cannot_open("/Code/proj", "/Code/proj", "/Users/<you>/Code/proj")
        self.assertEqual("Cannot open: [/Code/proj]", lines[0])
        self.assertNotIn("You typed", " ".join(lines))
        self.assertIn("Type the full path, for example /Users/<you>/projects/app. Tab completes paths.", lines)
        self.assertIn("That path does not exist, but this one does: /Users/<you>/Code/proj", lines)
        lines = steps.cannot_open("/Users/<you>/Code/nowhere", "~/Code/nowhere", None)
        self.assertIn("You typed: [~/Code/nowhere]", lines)
        self.assertFalse(any("but this one does" in line for line in lines))



class FailureSummaryTests(unittest.TestCase):
    """W10.4 and W5.5: the summary and the installer's refusals hold fixed text only, never output."""

    def test_a_failure_line_holds_the_step_label_exit_code_and_hint(self) -> None:
        self.assertEqual("step 4 (Install): The install failed | exit code 2 | Press ? to see what ran",
                         steps.failure_line(4, "Install", "The install failed", 2, "Press ? to see what ran"))
        self.assertEqual("COCOLO setup: what failed\nstep 4 (Install): x | exit code 2 | y\n",
                         steps.summary_text(["step 4 (Install): x | exit code 2 | y"]))

    def test_a_known_installer_refusal_becomes_its_fixed_message_and_never_echoes(self) -> None:
        secret = "SECRET-TOKEN user@example.invalid"
        for raw, expected in (
            (f"{secret}: Managed paths have uncommitted changes", "Managed paths (.codex, .agents, .claude)"),
            (f"error {secret}: rebase in progress", "A Git operation (merge, rebase, cherry-pick or similar)"),
            (f"{secret} holds files the orchestrator does not install", "holds files the orchestrator does not install"),
            (f"{secret}: not a usable git checkout", "The path is not the top folder of a Git working tree."),
            (f"{secret}: target differs", "collides with a managed file"),
        ):
            with self.subTest(expected=expected):
                message, known = steps.installer_refusal(raw, "python3 install.py install --target /p")
                self.assertTrue(known)
                self.assertIn(expected, message)
                self.assertNotIn("SECRET", message)
                self.assertNotIn("user@example.invalid", message)

    @requirements('SUW-5', why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_5_the_unexpected_files_are_listed_and_no_installer_command_is_offered(self) -> None:
        reply = {"error": "/p/.codex/orchestration holds files the orchestrator does not install: "
                          "socket.py, Mixed.PYC and more; remove them and run ./setup.sh again"}
        self.assertEqual("socket.py, Mixed.PYC and more", steps.unexpected_files(reply))
        message, known = steps.installer_refusal(steps.raw(reply), "python3 install.py install --target /p",
                                                 files=steps.unexpected_files(reply))
        self.assertTrue(known)
        self.assertIn("socket.py, Mixed.PYC and more", message)
        self.assertNotIn("install.py", message)
        self.assertEqual("", steps.unexpected_files({"error": "x holds files the orchestrator does not install"}))

    def test_an_unknown_refusal_points_to_the_manual_command_and_never_echoes(self) -> None:
        message, known = steps.installer_refusal("SECRET-TOKEN something new", "python3 install.py install --target /p")
        self.assertFalse(known)
        self.assertEqual("The installer refused: run it manually to see why:", message)

    def test_a_summary_destination_with_a_control_character_is_refused(self) -> None:
        self.assertIsNotNone(steps.summary_destination_refusal("/x/sum\x01mary.txt"))
        self.assertIsNone(steps.summary_destination_refusal("/x/summary.txt"))



class ChangedPathTests(unittest.TestCase):
    """W5.1 and W5.2: which paths need a commit, from Git's change records (None when Git failed)."""

    def test_only_candidates_that_really_changed_and_renames_count_both_names(self) -> None:
        records = [".codex/a", ".codex/new", ".codex/old", "elsewhere"]
        self.assertEqual([".codex/a", ".codex/new", ".codex/old"],
                         steps.changed_paths(records, [".codex/a", ".codex/b", ".codex/new", ".codex/old"]))
        self.assertEqual([], steps.changed_paths([], [".codex/a"]))
        self.assertEqual([], steps.changed_paths(records, []))

    def test_when_git_cannot_answer_every_candidate_counts(self) -> None:
        self.assertEqual([".codex/a", ".codex/b"], steps.changed_paths(None, [".codex/a", ".codex/b"]))

    def test_uncommitted_list_for_display_removes_control_characters(self) -> None:
        self.assertEqual(".codex/a\n.claude/b[2J", steps.uncommitted_display([".codex/a", ".claude/b\x1b[2J"], True))
        self.assertEqual("(not checked: Git could not read the project)", steps.uncommitted_display(None, True))
        self.assertEqual("(not checked: the project's Git settings name programs that Git would run)",
                         steps.uncommitted_display([".codex/a"], False))



class CommitOutcomeTests(unittest.TestCase):
    """W5.3, W5.4, W5.7 and W10.5: the commit screen, the state after it and the summary's commit line."""

    def test_the_commit_screen_names_the_count_and_plumbing_only(self) -> None:
        text = steps.commit_body(3)
        self.assertIn("Only these 3 paths are committed, nothing is pushed.", text)
        self.assertIn("Setup commits with Git's plumbing commands only", text)

    def test_long_lists_show_ten_then_how_many_more(self) -> None:
        paths = [f".codex/{n}" for n in range(13)]
        self.assertEqual(paths[:10] + ["... and 3 more"], steps.first_ten(paths))
        self.assertEqual(paths[:10], steps.first_ten(paths[:10]))
        self.assertEqual("  ... and 3 more", steps.first_ten(paths, "  ")[-1])  # setup.sh: n - shown.

    def test_each_commit_state_has_its_summary_line(self) -> None:
        for state, note in (("committed", "committed"), ("nothing", "nothing to commit"),
                            ("not_committed", "not committed (you chose to commit yourself)"),
                            ("failed", "commit failed")):
            with self.subTest(state=state):
                self.assertEqual((state, note), steps.commit_outcome(state, "", 0))

    def test_a_commit_that_left_files_or_ignored_files_has_failed(self) -> None:
        self.assertEqual(("failed", "commit failed"), steps.commit_outcome("committed", ".codex/a", 0))
        self.assertEqual(("failed", "installed files ignored or could not be checked"),
                         steps.commit_outcome("committed", "", 2))
        self.assertEqual(("failed", "installed files ignored or could not be checked"),
                         steps.commit_outcome("not_committed", "", 1))
        self.assertEqual(("not_committed", "not committed (you chose to commit yourself)"),
                         steps.commit_outcome("not_committed", ".codex/a", 0))

    def test_the_summary_lists_what_is_left_only_when_not_committed(self) -> None:
        self.assertEqual(["Left uncommitted in the project:", "  .codex/a", "  .claude/b"],
                         steps.left_uncommitted(".codex/a\n.claude/b\n", "not_committed"))
        self.assertEqual([], steps.left_uncommitted(".codex/a", "committed"))
        self.assertEqual([], steps.left_uncommitted("", "failed"))
        lines = steps.left_uncommitted("\n".join(f"p{n}" for n in range(12)), "failed")
        self.assertEqual("  ... and 2 more", lines[-1])
        self.assertEqual(12, len(lines))

    def test_git_refusing_names_the_identity(self) -> None:
        self.assertIn("Git identity (user.name and user.email)", steps.COMMIT_REFUSED_HINT)



class SessionWarningTests(unittest.TestCase):
    """W2.1-W2.4: the warnings from the runtime's Codex session scan, never Codex's files themselves."""

    ADVICE = ("Open Codex on the project itself: never on a folder that contains a set-up project, this setup "
              "folder, your home folder, a folder above it or /.")

    def test_each_warning_names_the_date_folder_and_why_with_the_advice_once(self) -> None:
        scan = {"warnings": [
            {"date": "2026-11-18", "holds": "clone", "folder": "/Users/<you>/Code", "message": ""},
            {"date": "2026-11-17", "holds": "state", "folder": "/Users/<you>/.local", "message": ""},
            {"date": "2026-11-16", "holds": "project", "folder": "/Users/<you>/work", "message": ""},
            {"date": "2026-11-15", "holds": "home", "folder": "/Users/<you>", "message": ""},
        ]}
        lines = steps.session_warnings(scan)
        self.assertEqual("A Codex session on 2026-11-18 could write to /Users/<you>/Code. Codex was opened on a "
                         "folder that holds this setup folder.", lines[0])
        self.assertIn("holds the orchestrator's learning state.", lines[1])
        self.assertIn("contains a set-up project.", lines[2])
        self.assertIn("holds your home folder.", lines[3])
        self.assertEqual(self.ADVICE, lines[-1])
        self.assertEqual(1, lines.count(self.ADVICE))

    def test_the_runtimes_own_message_is_used_without_control_characters(self) -> None:
        scan = {"warnings": [{"date": "2026-11-18", "holds": "project", "folder": "/p/demo\x1b[2J",
                              "message": "Its own\x07 reason"}]}
        line = steps.session_warnings(scan)[0]
        self.assertEqual("A Codex session on 2026-11-18 could write to /p/demo[2J. Its own reason.", line)

    def test_no_warning_or_a_failed_scan_warns_about_nothing(self) -> None:
        for scan in ({"warnings": []}, None, {"warnings": "x"}, [], {"warnings": [{"folder": ""}, "x"]}):
            with self.subTest(scan=scan):
                self.assertEqual([], steps.session_warnings(scan))



class CommandsRuleTests(unittest.TestCase):
    """W8.2, W8.4-W8.6: what the commands-rule screen and verify say about the rule."""

    def test_the_screen_says_what_the_rule_does_and_never_root_only(self) -> None:
        text = " ".join(steps.commands_body("/Users/<you>/.codex/rules/x.rules", "missing"))
        self.assertIn("Every Codex session on this machine loads this rule from /Users/<you>/.codex/rules/x.rules "
                      "(mode 0600).", text)
        self.assertIn("Never open Codex on the orchestrator clone", text)
        self.assertIn("To undo it later, use the remove command shown at the end of setup.", text)
        self.assertNotIn("root folder", text)
        self.assertNotIn("already exists and differs", text)
        self.assertIn("already exists and differs", " ".join(steps.commands_body("/r", "stale")))

    def test_an_unknown_status_is_no_status(self) -> None:
        for status in ("installed", "missing", "stale", "unsupported"):
            self.assertEqual(status, steps.rule_status(status))
        for status in ("", "weird", None, 3):
            self.assertEqual("", steps.rule_status(status))

    def test_verify_reports_the_rule_without_writing_it(self) -> None:
        self.assertEqual(("ok", "installed", ["Codex commands rule: installed"]), steps.verify_rule("installed", ""))
        mark, note, lines = steps.verify_rule("missing", "")
        self.assertEqual(("skip", "missing"), (mark, note))
        self.assertEqual("Codex commands rule: missing", lines[0])
        self.assertIn("Codex sessions cannot reach the orchestrator without it.", lines[1])
        self.assertEqual(("skip", "stale"), steps.verify_rule("stale", "")[:2])
        mark, note, lines = steps.verify_rule("", "")
        self.assertEqual(("fail", "not checked"), (mark, note))
        self.assertIn("may be older than this check", " ".join(lines))

    def test_an_unsupported_home_is_explained_with_its_fix_never_may_be_older(self) -> None:
        mark, note, lines = steps.verify_rule("unsupported", "HOME is not this account's home folder\x1b")
        text = " ".join(lines)
        self.assertEqual(("fail", "Codex home unsupported"), (mark, note))
        self.assertIn("cannot be used with this Codex setup", text)
        self.assertIn("Reason: HOME is not this account's home folder ", text)
        self.assertIn("run setup with HOME set to your own home folder", text)
        self.assertNotIn("may be older", text)
        self.assertNotIn("\x1b", text)
        self.assertLessEqual(len(steps.unsupported_home("x" * 500)[1]), len("Reason: ") + 200)



class ReplyTests(unittest.TestCase):
    """setup.sh's JSON helper (get, reason, raw, verifyclass, claude), as pure functions over replies."""

    def test_get_walks_dotted_keys_and_formats_like_the_helper(self) -> None:
        reply = {"a": {"b": True, "c": False, "n": 3, "l": [1, 2], "s": "x"}}
        self.assertEqual(["true", "false", "3", "2", "x", "", ""],
                         [steps.get(reply, f"a.{key}") for key in ("b", "c", "n", "l", "s", "missing", "s.deeper")])
        self.assertEqual("", steps.get(None, "a"))

    def test_reason_shows_a_plain_code_and_a_fixed_message_only_when_asked(self) -> None:
        reply = {"reason_code": "claude_backend_not_subscription", "error": "Plan <SECRET>\n is wrong"}
        self.assertEqual("(claude_backend_not_subscription)", steps.reason(reply, fixed=False))
        self.assertEqual("Plan SECRET is wrong (claude_backend_not_subscription)", steps.reason(reply, fixed=True))
        self.assertEqual("(code)", steps.reason({"account_reason_code": "code", "reason_code": "Not Plain"}, False))
        self.assertEqual("", steps.reason({"reason_code": "x" * 70}, False))
        self.assertEqual("", steps.reason([], True))

    def test_raw_gathers_every_refusal_text_lowercased_on_one_line(self) -> None:
        reply = {"refused": "Top\nLevel", "codex": {"project_errors": ["Managed Paths"], "error": "E"},
                 "claude_settings": {"required_action": "Act"}, "codex_rule": {"errors": [3, "Rule"]}}
        self.assertEqual("top level managed paths e act rule", steps.raw(reply))
        self.assertEqual("", steps.raw(None))

    def test_verify_class(self) -> None:
        limited = {"codex": {"package_ready": True,
                             "project_errors": ["operational check sandbox preflight failed: x"]},
                   "claude": {"result": "verified"}, "claude_settings": {"ready": True}}
        self.assertEqual("linux-limited", steps.verify_class(limited))
        self.assertEqual("ready", steps.verify_class({"ready": True}))
        limited["codex"]["project_errors"].append("other")
        self.assertEqual("failed", steps.verify_class(limited))
        self.assertEqual("failed", steps.verify_class(None))

    def test_claude_login_keeps_only_plain_words(self) -> None:
        self.assertEqual((True, "max", "claude.ai"),
                         steps.claude_login(b'{"loggedIn": true, "subscriptionType": "max", "authMethod": "claude.ai"}'))
        self.assertEqual((True, "unknown", "x"), steps.claude_login(b'{"loggedIn": true, "authMethod": "<x>"}'))
        self.assertEqual((False, "", ""), steps.claude_login(b'{"loggedIn": false}'))
        self.assertEqual((False, "", ""), steps.claude_login(b"not json"))

    def test_shell_quote_matches_bash_printf_q(self) -> None:
        for value, quoted in (("my proj;x", "my\\ proj\\;x"), ("a=b", "a=b"), ("~/x", "~/x"), ("", "''"),
                              ("a,b.c_d+e:f@g%h/i-j", "a\\,b.c_d+e:f@g%h/i-j"), ("it's", "it\\'s"),
                              ("#x", "\\#x"), ("x#y", "x#y"), ("a!b{c}[d]^e*f?$g", "a\\!b\\{c\\}\\[d\\]\\^e\\*f\\?\\$g"),
                              ("a\nb", "$'a\\nb'")):
            with self.subTest(value=value):
                self.assertEqual(quoted, steps.shell_quote(value))



class OwnerKeyNoticeTests(unittest.TestCase):
    """W7.3: the main menu's owner key notice, from the records' owner key report."""

    def test_a_mismatch_or_a_replacement_is_noticed(self) -> None:
        self.assertEqual("mismatch", steps.owner_key_notice({"state": "mismatch", "replacements": 2}))
        import datetime
        when = datetime.datetime(2026, 11, 19, 14, 5)
        line = steps.owner_key_notice({"replacements": 1, "last_replaced_at_ms": when.timestamp() * 1000})
        self.assertEqual("2026-11-19 14:05", line)
        for report in ({"state": "ok"}, {"replacements": 0}, None, "x", {"replacements": 1}):
            with self.subTest(report=report):
                self.assertEqual("", steps.owner_key_notice(report))



class CommitStatusTests(unittest.TestCase):
    """Review 040-s5-wizard-2 (verifier): the git tool's exit status, including a commit made whose index
    update failed, which is committed (with what to do), never reported as not committed."""

    def test_each_exit_status_has_its_commit_state(self) -> None:
        self.assertEqual(("committed", ""), steps.commit_status(0))
        self.assertEqual(("nothing", ""), steps.commit_status(3))
        state, line = steps.commit_status(4)
        self.assertEqual("committed", state)
        self.assertIn("Git could not update the project's index", line)
        self.assertIn("git status", line)
        for status in (1, 2, 130):
            self.assertEqual(("failed", ""), steps.commit_status(status))



class CommitOutcomeAfterReviewTests(unittest.TestCase):
    """Review 040-s5-wizard-3 (a): a commit made with a stale index stays committed in the summary, with
    what to do; nothing to commit is not a failure."""

    def test_a_commit_with_a_stale_index_is_reported_as_committed(self) -> None:
        state, note = steps.commit_outcome("committed_stale", ".codex/a", 0)
        self.assertEqual("committed_stale", state)
        self.assertIn("committed", note)
        self.assertIn("git status", note)
        self.assertEqual([], steps.left_uncommitted(".codex/a", "committed_stale"))

    def test_the_tools_nothing_is_not_a_failure(self) -> None:
        self.assertEqual(("nothing", "nothing to commit"), steps.commit_outcome("nothing", "", 0))


if __name__ == "__main__":
    unittest.main()


class RoutingBridgeTests(unittest.TestCase):
    """Review 040-s1-update: bridging is read from the routing JSON, whatever its whitespace."""

    def test_bridging_is_read_as_json(self):
        for raw, expected in ((b'{"codex_primary_may_bridge_to_claude": true}', True),
                              (b'{"codex_primary_may_bridge_to_claude":\n\ttrue}', True),
                              (b'{"codex_primary_may_bridge_to_claude": false}', False),
                              (b'{"note": "\\"codex_primary_may_bridge_to_claude\\": true"}', False),
                              (b'not json', False)):
            with self.subTest(raw=raw):
                self.assertIs(expected, steps.routing_bridges(raw))


class StatusWarningTests(unittest.TestCase):
    @requirements('PREPCLEAN-3')
    def test_PREPCLEAN_3_status_warning_list(self):
        warning = ('A preparation folder could not be removed. The project service keeps retrying in the '
                   'background and holds its slot until removal is confirmed.')
        self.assertEqual([warning], steps.status_warnings({'project_service': {'warnings': [warning]}}))
        self.assertEqual([], steps.status_warnings({'project_service': {'warnings': []}}))
        self.assertEqual([], steps.status_warnings({}))

    @requirements('PREPCLEAN-3')
    def test_PREPCLEAN_3_status_warning_reaches_terminal_list(self):
        from unittest import mock
        from setup_wizard import flow
        wizard = object.__new__(flow.Wizard)
        wizard.t = mock.Mock()
        wizard.project = 'fixture-project'
        wizard.collector_ready_seconds = 1
        wizard.last_reply = {'ready': True, 'project_service': {'warnings': ['Preparation cleanup warning.']}}
        wizard.run_owner_cli = mock.Mock()
        self.assertTrue(wizard.wait_collector_ready())
        wizard.t.list_add.assert_called_once_with('warn', 'Preparation cleanup warning.')
