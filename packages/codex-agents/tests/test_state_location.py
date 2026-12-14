from __future__ import annotations

# ruff: noqa: I001 -- tests.support bootstraps the native package import path.

import contextlib
import errno
import io
import json
import os
import pwd
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from tests.learning_support import generate_test_owner_key
from tests.test_s1_child_launch import isolated_owner_state

from codex_agents import host_paths, learning_store
from codex_agents.host_paths import STATE_PARENT_UNSAFE, XDG_STATE_REFUSED
from codex_agents.learning_store import (
    BOTH_STATES,
    LINKED_STATE,
    STATE_MOVE_FAILED,
    STATE_SOCKET_TOO_LONG,
    UNMOVED_STATE,
    CollectorClient,
    CollectorError,
    LearningLedger,
    LearningState,
    StateError,
    authorize_collector_runtime,
    default_state_root,
    ensure_collector,
    LEGACY_CHANGED,
    LEGACY_NOT_REVIEWED,
    legacy_signers_digest,
    migrate_legacy_state,
    registered_project_roots,
)
from cli import main as cli_main

CLI = ORCHESTRATION_ROOT / "cli.py"
_REAL_ACCOUNT = pwd.getpwuid(os.getuid())


def _account(home: Path) -> pwd.struct_passwd:
    real = _REAL_ACCOUNT
    return pwd.struct_passwd((real.pw_name, "x", real.pw_uid, real.pw_gid, "", str(home), "/bin/sh"))


class DefaultStateRootTests(unittest.TestCase):
    """The default learning state: the account database's home, or a hidden XDG folder."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(os.path.realpath(self.temporary.name))
        self.account = self.base / "account"
        self.account.mkdir()
        self.other = self.base / "other-home"
        self.other.mkdir()

    @contextlib.contextmanager
    def environment(self, platform: str = sys.platform, **environ: str):
        environment = {k: v for k, v in os.environ.items() if k != "XDG_STATE_HOME"}
        environment.update(HOME=str(self.other), **environ)
        with mock.patch.object(host_paths.pwd, "getpwuid", lambda _uid: _account(self.account)), \
                mock.patch.object(host_paths.sys, "platform", platform), \
                mock.patch.dict(os.environ, environment, clear=True):
            yield

    def resolve(self, platform: str = sys.platform, **environ: str) -> tuple[Path, Path | None]:
        with self.environment(platform, **environ):
            return default_state_root(), host_paths.legacy_state_root()

    def assert_xdg_refused(self, value: str) -> None:
        with self.environment(XDG_STATE_HOME=value):
            with self.assertRaises(StateError) as caught:
                default_state_root()
            self.assertEqual(XDG_STATE_REFUSED, str(caught.exception))
            with self.assertRaises(StateError):
                LearningState()

    def test_macos_and_linux_use_the_account_homes_local_state(self) -> None:
        for platform in ("darwin", "linux"):
            with self.subTest(platform=platform):
                default, _legacy = self.resolve(platform)
                # Never the overridden HOME, and the same hidden folder on both.
                self.assertEqual(self.account / ".local" / "state" / "codex-agents", default)

    def test_a_hidden_xdg_folder_in_home_is_accepted(self) -> None:
        # How the tests isolate a scratch home: HOME and XDG_STATE_HOME under it.
        for platform in ("darwin", "linux"):
            with self.subTest(platform=platform):
                default, _ = self.resolve(
                    platform, XDG_STATE_HOME=str(self.other / ".local" / "state")
                )
                self.assertEqual(self.other / ".local" / "state" / "codex-agents", default)
        # A relative value is ignored, as the XDG specification says.
        default, _ = self.resolve(XDG_STATE_HOME="relative/state")
        self.assertEqual(self.account / ".local" / "state" / "codex-agents", default)

    def test_a_non_hidden_or_outside_xdg_folder_is_refused(self) -> None:
        for value in (
            self.other / "State",  # a folder a permitted session may be opened on
            self.other / ".local",  # the hidden folder itself, not inside it
            self.base / "elsewhere" / ".state" / "x",  # outside HOME
            self.account / ".local" / "state",  # the account home is not HOME here
            self.other,
        ):
            with self.subTest(value=value):
                self.assert_xdg_refused(str(value))
        with self.environment(XDG_STATE_HOME=str(self.other / ".local" / "state")), \
                mock.patch.dict(os.environ, {"HOME": "relative"}):
            with self.assertRaisesRegex(StateError, "XDG_STATE_HOME must be inside"):
                default_state_root()

    def test_a_symlinked_xdg_folder_is_refused(self) -> None:
        real = self.other / ".real-local"
        (real / "state").mkdir(parents=True)
        (self.other / ".local").symlink_to(real)
        self.assert_xdg_refused(str(self.other / ".local" / "state"))
        # Also a link further down, and one written through a symlinked HOME.
        (self.other / ".data").mkdir()
        (self.other / ".data" / "state").symlink_to(real / "state")
        self.assert_xdg_refused(str(self.other / ".data" / "state"))

    def test_unsafe_folders_above_the_state_are_refused(self) -> None:
        local = self.account / ".local"
        local.mkdir(mode=0o700)
        os.chmod(local, 0o777)
        with self.environment():
            with self.assertRaises(StateError) as caught:
                LearningState()
            self.assertEqual(STATE_PARENT_UNSAFE, str(caught.exception))
        os.chmod(local, 0o755)
        (local / "state").symlink_to(self.base / "elsewhere")
        with self.environment(), self.assertRaisesRegex(StateError, "symbolic link"):
            default_state_root()

    def test_missing_folders_above_the_state_are_created_owner_only(self) -> None:
        with self.environment():
            state = LearningState()
        self.assertEqual(self.account / ".local" / "state" / "codex-agents", state.root)
        for folder in (self.account / ".local", self.account / ".local" / "state", state.root):
            self.assertEqual(0, stat.S_IMODE(folder.stat().st_mode) & 0o077, folder)

    def test_only_macos_has_an_old_state_folder(self) -> None:
        _default, legacy = self.resolve("darwin")
        # Where the pre-0.8.10 code put it: HOME's Library/Application Support.
        self.assertEqual(self.other / "Library" / "Application Support" / "codex-agents", legacy)
        self.assertIsNone(self.resolve("linux")[1])


class HardLinkTests(unittest.TestCase):
    """No state file may have a second hard link that something else could write."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(os.path.realpath(self.temporary.name))
        self.state = LearningState(self.base / "state")
        # D1718: ssh-keygen is a started process, and the spawn guard judges it by the owner state, which a CI runner lacks.
        with isolated_owner_state(self.base / "owner-home"):
            _key, public = generate_test_owner_key(self.base)
        self.state.install_owner_public_key(public)

    def test_a_hard_linked_signer_or_key_is_refused(self) -> None:
        self.state.owner_allowed_signers()
        os.link(self.state.allowed_signers_path, self.base / "linked-signer")
        with self.assertRaisesRegex(StateError, "hard link|unsafe"):
            self.state.owner_allowed_signers()
        os.unlink(self.base / "linked-signer")
        self.state.owner_allowed_signers()
        os.link(self.state.key_path, self.base / "linked-key")
        with self.assertRaisesRegex(StateError, "hard link|unsafe"):
            self.state.digest_key()


class OversizedSignerTests(unittest.TestCase):
    """The allowed-signers file is checked whole: ssh-keygen reads every line."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(os.path.realpath(self.temporary.name))
        with isolated_owner_state(self.base / "owner-home"):  # D1718: as in HardLinkTests.setUp
            _key, public = generate_test_owner_key(self.base)
        self.content = self.oversized(public)

    @staticmethod
    def oversized(public: str) -> bytes:
        # A first line that matches the canonical form and is exactly 4097 bytes,
        # then a second, real key line.
        prefix = b"codex-agents-owner ssh-ed25519 "
        first = prefix + b"A" * (4096 - len(prefix)) + b"\n"
        assert len(first) == 4097
        kind, key = public.split()[:2]
        return first + f"codex-agents-owner {kind} {key}\n".encode("ascii")

    def test_an_over_long_first_line_hiding_a_second_key_is_refused(self) -> None:
        state = LearningState(self.base / "state")
        state.allowed_signers_path.write_bytes(self.content)
        with self.assertRaisesRegex(StateError, "exactly one owner key"):
            state.owner_allowed_signers()
        # The old check passed on the first 4097 bytes alone.
        self.assertIsNotNone(
            learning_store.OWNER_SIGNER_LINE.fullmatch(self.content[:4097])
        )


class LegacyStateMoveTests(unittest.TestCase):
    """The one-time, owner-driven copy of the pre-0.8.10 macOS state folder."""

    def setUp(self) -> None:
        from tests.helper_pins import pin_helper_processes
        pin_helper_processes(self)
        # Short: the collector's socket path is limited to about 100 bytes.
        self.base = Path(tempfile.mkdtemp(prefix="mv-", dir=os.path.realpath("/tmp")))
        self.addCleanup(shutil.rmtree, self.base, True)
        self.home = self.base / "h"
        self.home.mkdir()
        self.legacy = self.home / "Library" / "Application Support" / "codex-agents"
        self.target = self.home / ".local" / "state" / "codex-agents"
        self.project = self.base / "p"
        self.project.mkdir()
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        # Everything this test touches lies in its own scratch folder.
        for path in (self.legacy, self.target):
            self.assertTrue(str(path).startswith(str(self.base) + os.sep))
        # Generate disposable material while the pinned fixture's prepared home
        # is selected. The migration home below must keep its destination absent.
        _key, self.owner_public = generate_test_owner_key(self.base)
        attacker = self.base / "attacker"
        attacker.mkdir()
        _key, self.attacker_public = generate_test_owner_key(attacker)
        for patcher in (
            mock.patch.dict(os.environ, {
                "HOME": str(self.home), "XDG_STATE_HOME": str(self.target.parent),
            }),
            mock.patch.object(host_paths, "legacy_state_root", lambda: self.legacy),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.stop_collectors)

    def pin_migration_runtime(self) -> None:
        from tests.test_dupd1_service_launch import ServiceLaunchTests
        from tests.test_host_commands import install_package
        from codex_agents import installed_helpers

        # Keep the short migration paths, but give their HOME a genuine protected
        # copy and the same disposable account location in parent and helpers.
        # pin_helpers would also create the migration destination here.
        owner = ServiceLaunchTests()
        owner.setUp()
        self.addCleanup(owner.doCleanups)
        owner.home = self.home
        install_package(self.project)
        copy = owner.protected(self.project)
        self.enterContext(owner.located())
        self.enterContext(mock.patch.object(host_paths, "account_home", lambda: owner.home))
        self.enterContext(mock.patch.object(
            installed_helpers, "RUNTIME_ROOT", copy / ".codex" / "orchestration"
        ))

    def stop_collectors(self) -> None:
        for root in (self.legacy, self.target):
            client = CollectorClient(root / "collector.sock", timeout=0.2)
            try:
                client.shutdown()
            except CollectorError:
                continue
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                try:
                    client.health()
                except CollectorError:
                    break
                time.sleep(0.02)

    def old_state(self, *, register: bool = True) -> LearningState:
        self.legacy.parent.mkdir(parents=True)
        state = LearningState(self.legacy)
        authorize_collector_runtime(state, CLI)
        state.install_owner_public_key(self.owner_public)
        # The installer's records live here too; a large file is copied in chunks.
        installer = state.root / "installer"
        installer.mkdir(mode=0o700)
        (installer / "claude-settings-0123.json").write_bytes(b"x" * 3_000_000)
        os.chmod(installer / "claude-settings-0123.json", 0o600)
        if register:
            ledger = LearningLedger(state)
            try:
                ledger.register_project(self.project, now_ms=1)
            finally:
                ledger.close()
        return state

    def run_cli(self, *arguments: str, expected: int = 0) -> dict:
        stdout = io.StringIO()
        with mock.patch.object(sys, "argv", ["cli.py", *arguments]), \
                contextlib.redirect_stdout(stdout):
            code = cli_main()
        self.assertEqual(expected, code, stdout.getvalue())
        return json.loads(stdout.getvalue())

    def approval(self) -> str:
        """What the wizard passes once the owner approved the old folder's signer file."""

        return legacy_signers_digest(self.legacy)

    def moved_aside(self) -> list[Path]:
        return sorted(self.legacy.parent.glob("codex-agents.moved-*"))

    def assert_nothing_staged(self) -> None:
        parent = self.target.parent
        self.assertEqual([], list(parent.glob(".codex-agents.staging-*")) if parent.exists() else [])
        self.assertFalse(os.path.lexists(self.target))

    def test_only_the_old_folder_refuses_every_other_use(self) -> None:
        self.old_state()
        for create in (True, False):
            with self.subTest(create=create):
                with self.assertRaisesRegex(StateError, "old macOS folder"):
                    LearningState(create=create)
        self.assertFalse(os.path.lexists(self.target))
        refused = self.run_cli("learning-status", "--project-root", str(self.project), expected=2)
        self.assertEqual({"ready": False, "error": UNMOVED_STATE}, refused)
        self.assertIn("./setup.sh (collector step)", UNMOVED_STATE)
        self.assertFalse(os.path.lexists(self.target))
        # An explicitly named state root is not the default and is not checked.
        LearningState(self.legacy, create=False)

    def test_old_records_of_an_earlier_version_move_only_once_the_upgrade_is_approved_too(self) -> None:
        from tests.test_account_launch_claims import downgrade_ledger_to_six

        self.pin_migration_runtime()
        state = self.old_state()
        ledger = LearningLedger(state)
        downgrade_ledger_to_six(ledger)
        ledger.close()
        before = (self.legacy / "learning.sqlite3").read_bytes()
        # The owner approved the old folder as theirs; the records in it also need the
        # upgrade. Both answers are wanted before either is acted on: nothing moves yet.
        refused = self.run_cli("learning-register", "--project-root", str(self.project),
                               "--move-legacy-state", self.approval(), expected=2)
        self.assertEqual(("ledger_upgrade_required", 6, None, False), (
            refused["reason_code"], refused["ledger_schema_version"], refused["state_moved"], refused["ready"]))
        self.assertEqual(before, (self.legacy / "learning.sqlite3").read_bytes())
        self.assertEqual([], self.moved_aside())
        self.assert_nothing_staged()
        # With both, the records are moved, copied as they were, and upgraded.
        report = self.run_cli("learning-register", "--project-root", str(self.project),
                              "--move-legacy-state", self.approval(), "--upgrade-ledger")
        self.assertEqual((True, 6), (report["ready"], report["ledger_upgraded_from"]))
        self.assertEqual(str(self.moved_aside()[0]), report["state_moved"])
        self.assertEqual(self.target.resolve() / "ledger-before-upgrade", Path(report["ledger_copy"]).parent)
        self.assertFalse(os.path.lexists(self.legacy))

    def test_legacy_only_cold_start_preserves_session_refusal_without_a_second_store(self) -> None:
        from codex_agents.providers import NativeLaunchRefused

        self.pin_migration_runtime()
        state = self.old_state()
        database = state.database.read_bytes()
        signer_digest = self.approval()
        with self.assertRaises(CollectorError) as caught:
            ensure_collector(state, CLI, project_root=self.project)
        self.assertIsInstance(caught.exception.__cause__, NativeLaunchRefused)
        self.assertIn("cannot rule out a session", str(caught.exception.__cause__))
        self.assertEqual(database, state.database.read_bytes())
        self.assertEqual(signer_digest, self.approval())
        self.assertFalse(os.path.lexists(state.socket))
        self.assert_nothing_staged()
        self.assertEqual([], self.moved_aside())

    def test_registration_stops_the_collector_copies_and_sets_the_old_folder_aside(self) -> None:
        # Supply a genuinely running old collector. Exercise the same production
        # CollectorServer and Unix socket as the health-contention fixtures.
        import threading
        from concurrent.futures import ThreadPoolExecutor

        self.pin_migration_runtime()
        state = self.old_state()
        started = threading.Event()
        finished = threading.Event()

        def serve_old_ledger():
            ledger = LearningLedger(state)
            try:
                server = learning_store.CollectorServer(ledger)
                server.start()
                try:
                    started.set()
                    # Only a real shutdown request may end this wait successfully.
                    if not server.wait(20):
                        raise AssertionError("old server did not stop after registration")
                finally:
                    server.stop()
            finally:
                ledger.close()
                finished.set()

        with ThreadPoolExecutor(max_workers=1) as host:
            serving = host.submit(serve_old_ledger)
            if not started.wait(6):
                serving.result(timeout=1)
                self.fail("old server did not become ready")
            try:
                ensure_collector(state, CLI, project_root=self.project)
                self.assert_running_collector_move()
                self.assertTrue(finished.is_set())
                serving.result(timeout=2)
            finally:
                if not finished.is_set():
                    self.stop_collectors()

    def assert_running_collector_move(self) -> None:
        CollectorClient(self.legacy / "collector.sock").health()
        before = {
            name: (self.legacy / name).read_bytes()
            for name in ("digest.key", "owner-allowed-signers", "collector-authorization.json")
        }
        old_inode = os.stat(self.legacy / "owner-allowed-signers").st_ino
        real_backup = learning_store._backup_state_database
        stopped: list[bool] = []

        def checking_backup(old, staged):
            # The old collector answers no more when the ledger is copied.
            with self.assertRaises(CollectorError):
                CollectorClient(self.legacy / "collector.sock", timeout=0.2).health()
            stopped.append(True)
            return real_backup(old, staged)

        with mock.patch.object(learning_store, "_backup_state_database", checking_backup):
            report = self.run_cli("learning-register", "--project-root", str(self.project),
                                  "--move-legacy-state", self.approval())
        self.assertEqual([True], stopped)
        self.assertTrue(report["ready"])
        # The old folder is renamed aside, inert, and the report names it.
        aside = self.moved_aside()
        self.assertEqual(1, len(aside))
        self.assertEqual(str(aside[0]), report["state_moved"])
        self.assertRegex(aside[0].name, r"^codex-agents\.moved-\d{8}T\d{6}Z$")
        self.assertFalse(os.path.lexists(self.legacy))
        # The same state, in fresh files, owner-only, with the collector running there.
        for name, content in before.items():
            self.assertEqual(content, (self.target / name).read_bytes(), name)
        self.assertNotEqual(old_inode, os.stat(self.target / "owner-allowed-signers").st_ino)
        self.assertEqual(
            3_000_000,
            (self.target / "installer" / "claude-settings-0123.json").stat().st_size,
        )
        self.assertEqual(0o700, stat.S_IMODE(self.target.stat().st_mode))
        self.assertEqual([], list(self.target.parent.glob(".codex-agents.staging-*")))
        moved = LearningState()
        self.assertEqual(self.target, moved.root)
        # The registration the old ledger held is still there.
        CollectorClient(moved.socket).health(self.project)
        self.assertEqual([self.project.resolve()], registered_project_roots())
        # Only once: a later registration finds the new folder alone.
        again = self.run_cli("learning-register", "--project-root", str(self.project))
        self.assertIsNone(again["state_moved"])

    def test_registration_with_a_stopped_old_collector_publishes_before_any_subprocess(self) -> None:
        # Fixture installation and old-ledger creation precede the observation
        # window. In particular, do not start an old collector to arrange a stop.
        self.pin_migration_runtime()
        state = self.old_state()
        self.assert_nothing_staged()
        self.assertFalse(os.path.lexists(state.socket))
        with self.assertRaises(CollectorError):
            CollectorClient(state.socket, timeout=0.2).health()

        def project_rows(root):
            connection = sqlite3.connect(root / "learning.sqlite3")
            try:
                return connection.execute(
                    "SELECT project_id,canonical_root,root_digest,status,created_at_ms,deleted_at_ms "
                    "FROM projects ORDER BY project_id"
                ).fetchall()
            finally:
                connection.close()

        original_rows = project_rows(self.legacy)
        self.assertEqual(1, len(original_rows))
        self.assertEqual(str(self.project.resolve()), original_rows[0][1])
        original_root = self.legacy.stat()
        original_files = {
            path.relative_to(self.legacy): (path.read_bytes(), path.stat())
            for path in self.legacy.rglob("*") if path.is_file()
        }
        for name in ("digest.key", "owner-allowed-signers", "collector-authorization.json",
                     "learning.sqlite3", "installer/claude-settings-0123.json"):
            self.assertIn(Path(name), original_files)
        approved = self.approval()
        events: list[str] = []
        staged_paths: list[Path] = []
        real_acquire = learning_store.CollectorMaintenance.acquire
        real_copy = learning_store._copy_state_tree
        real_backup = learning_store._backup_state_database
        real_validate = learning_store._validate_staged_state
        real_rename = os.rename
        real_register = LearningLedger.register_project
        real_shutdown = CollectorClient.shutdown
        # These include the existing fixture's process wrappers. Delegating to
        # them retains its protected-helper bootstrap and all production guards.
        real_popen, real_spawn, real_execv = subprocess.Popen, os.posix_spawn, os.execv

        def observe_acquire(old, *args, **kwargs):
            result = real_acquire(old, *args, **kwargs)
            self.assertFalse(result.restart)
            if old.root == self.legacy:
                self.assertEqual([], events)
                self.assertFalse(os.path.lexists(self.target))
                events.append("old-maintained")
            else:
                self.assertEqual(self.target, old.root)
                self.assertIn("archived", events)
                events.append("target-maintained")
            return result

        def observe_copy(source, target, *, top):
            if top:
                self.assertEqual(["old-maintained"], events)
                self.assertFalse(os.path.lexists(self.target))
                events.append("copy")
            result = real_copy(source, target, top=top)
            if top:
                self.assertFalse(os.path.lexists(self.target))
                events.append("copied")
            return result

        def observe_backup(old, staged):
            self.assertEqual(self.legacy, old.root)
            self.assertEqual(["old-maintained", "copy", "copied"], events)
            self.assertFalse(os.path.lexists(self.target))
            self.assertFalse(os.path.lexists(state.socket))
            with self.assertRaises(CollectorError):
                CollectorClient(state.socket, timeout=0.2).health()
            # Runtime locks must not follow the durable files into staging.
            for lock in ("collector.lock", "collector-runtime.lock", "collector-client-health.lock"):
                self.assertFalse(os.path.lexists(staged / lock), lock)
            staged_paths.append(staged)
            events.append("backup")
            result = real_backup(old, staged)
            self.assertFalse(os.path.lexists(self.target))
            self.assertEqual(original_rows, project_rows(staged))
            self.assertNotEqual(
                original_files[Path("learning.sqlite3")][1].st_ino,
                (staged / "learning.sqlite3").stat().st_ino,
            )
            events.append("backed-up")
            return result

        def observe_validate(staged):
            self.assertEqual([staged], staged_paths)
            self.assertEqual("backed-up", events[-1])
            self.assertFalse(os.path.lexists(self.target))
            result = real_validate(staged)
            self.assertFalse(os.path.lexists(self.target))
            events.append("validated")
            return result

        def observe_rename(source, destination, *args, **kwargs):
            publishing = bool(staged_paths) and source == staged_paths[0].name
            archiving = Path(source) == self.legacy
            if publishing:
                self.assertEqual(self.target.name, destination)
                for key in ("src_dir_fd", "dst_dir_fd"):
                    descriptor = os.fstat(kwargs[key])
                    parent = self.target.parent.stat()
                    self.assertEqual((parent.st_dev, parent.st_ino),
                                     (descriptor.st_dev, descriptor.st_ino))
                self.assertEqual("validated", events[-1])
                self.assertNotIn("subprocess", events)
                self.assertFalse(os.path.lexists(self.target))
            if archiving:
                self.assertEqual("published", events[-1])
                self.assertTrue(self.target.is_dir())
            result = real_rename(source, destination, *args, **kwargs)
            if publishing:
                self.assertTrue(self.target.is_dir())
                events.append("published")
            if archiving:
                self.assertFalse(os.path.lexists(self.legacy))
                self.assertTrue(Path(destination).is_dir())
                events.append("archived")
            return result

        def observe_register(ledger, *args, **kwargs):
            self.assertEqual(self.target, ledger.state.root)
            self.assertEqual("target-maintained", events[-1])
            result = real_register(ledger, *args, **kwargs)
            events.append("registered")
            return result

        def observe_shutdown(client, *args, **kwargs):
            events.append("shutdown")
            return real_shutdown(client, *args, **kwargs)

        def observe_process(original):
            def observed(*args, **kwargs):
                self.assertIn("published", events)
                self.assertTrue(self.target.is_dir())
                events.append("subprocess")
                return original(*args, **kwargs)
            return observed

        with mock.patch.object(learning_store.CollectorMaintenance, "acquire", observe_acquire), \
                mock.patch.object(learning_store, "_copy_state_tree", observe_copy), \
                mock.patch.object(learning_store, "_backup_state_database", observe_backup), \
                mock.patch.object(learning_store, "_validate_staged_state", observe_validate), \
                mock.patch.object(learning_store.os, "rename", observe_rename), \
                mock.patch.object(LearningLedger, "register_project", observe_register), \
                mock.patch.object(CollectorClient, "shutdown", observe_shutdown), \
                mock.patch.object(subprocess, "Popen", observe_process(real_popen)), \
                mock.patch.object(os, "posix_spawn", observe_process(real_spawn)), \
                mock.patch.object(os, "execv", observe_process(real_execv)):
            report = self.run_cli("learning-register", "--project-root", str(self.project),
                                  "--move-legacy-state", approved)
            health = CollectorClient(self.target / "collector.sock").health(self.project)
            events.append("healthy")

        self.assertEqual([
            "old-maintained", "copy", "copied", "backup", "backed-up", "validated",
            "published", "archived",
            "target-maintained", "registered", "healthy",
        ], [event for event in events if event != "subprocess"])
        self.assertIn("subprocess", events)
        self.assertLess(events.index("published"), events.index("subprocess"))
        self.assertLess(events.index("registered"), events.index("subprocess"))
        self.assertTrue(report["ready"])
        self.assertEqual(original_rows[0][0], report["project_id"])
        self.assertEqual(health["runtime_digest"], report["collector_runtime_digest"])
        aside = self.moved_aside()
        self.assertEqual(1, len(aside))
        self.assertEqual(str(aside[0]), report["state_moved"])
        self.assertRegex(aside[0].name, r"^codex-agents\.moved-\d{8}T\d{6}Z$")
        self.assertFalse(os.path.lexists(self.legacy))
        self.assertEqual((original_root.st_dev, original_root.st_ino),
                         (aside[0].stat().st_dev, aside[0].stat().st_ino))
        self.assertEqual(original_rows, project_rows(aside[0]))
        self.assertEqual(original_rows, project_rows(self.target))
        for relative, (content, info) in original_files.items():
            archived = aside[0] / relative
            copied = self.target / relative
            self.assertEqual(content, archived.read_bytes(), relative)
            self.assertEqual((info.st_dev, info.st_ino),
                             (archived.stat().st_dev, archived.stat().st_ino), relative)
            self.assertEqual((info.st_uid, info.st_gid, info.st_mode, info.st_nlink),
                             (archived.stat().st_uid, archived.stat().st_gid,
                              archived.stat().st_mode, archived.stat().st_nlink), relative)
            self.assertNotEqual((info.st_dev, info.st_ino),
                                (copied.stat().st_dev, copied.stat().st_ino), relative)
            self.assertEqual(os.geteuid(), copied.stat().st_uid, relative)
            self.assertEqual(1, copied.stat().st_nlink, relative)
            self.assertEqual(0o600, stat.S_IMODE(copied.stat().st_mode), relative)
            if relative == Path("collector.lock"):
                self.assertNotEqual(content, copied.read_bytes(), relative)
            elif relative != Path("learning.sqlite3"):
                self.assertEqual(content, copied.read_bytes(), relative)
        self.assertEqual(0o700, stat.S_IMODE(self.target.stat().st_mode))
        self.assertEqual([], list(self.target.parent.glob(".codex-agents.staging-*")))
        self.assertEqual([self.project.resolve()], registered_project_roots())
        target_inode = self.target.stat().st_ino
        again = self.run_cli("learning-register", "--project-root", str(self.project))
        self.assertTrue(again["ready"])
        self.assertIsNone(again["state_moved"])
        self.assertEqual(report["project_id"], again["project_id"])
        self.assertEqual(aside, self.moved_aside())
        self.assertEqual(target_inode, self.target.stat().st_ino)
        self.assertEqual(original_rows, project_rows(self.target))
        CollectorClient(self.target / "collector.sock").health(self.project)

    def test_the_old_folder_moves_only_with_the_reviewed_signer_digest(self) -> None:
        # A session opened on ~/Library could have created the old folder where none existed.
        self.old_state(register=False)
        with self.assertRaises(StateError) as caught:
            migrate_legacy_state(CLI, self.project)
        self.assertEqual(LEGACY_NOT_REVIEWED, str(caught.exception))
        refused = self.run_cli("learning-register", "--project-root", str(self.project), expected=2)
        self.assertEqual(LEGACY_NOT_REVIEWED, refused["error"])
        for approved in ("none", "0" * 64, "not-a-digest"):
            with self.subTest(approved=approved):
                with self.assertRaises(StateError) as caught:
                    migrate_legacy_state(CLI, self.project, approved_signers=approved)
                self.assertEqual(LEGACY_CHANGED, str(caught.exception))
        self.assert_nothing_staged()
        self.assertTrue(os.path.lexists(self.legacy))
        # A signer file rewritten after the review, while the move copies, is caught on the
        # fresh copy: nothing is published and the old folder stays.
        approved = self.approval()
        real_copy = learning_store._copy_state_tree

        def rewrite_then_copy(source, staging, *, top=False):
            if top:
                (self.legacy / "owner-allowed-signers").write_bytes(
                    b"codex-agents-owner ssh-ed25519 AAAAattacker\n")
            return real_copy(source, staging, top=top)

        with mock.patch.object(learning_store, "_copy_state_tree", rewrite_then_copy):
            with self.assertRaises(StateError) as caught:
                migrate_legacy_state(CLI, self.project, approved_signers=approved)
        self.assertEqual(LEGACY_CHANGED, str(caught.exception))
        self.assert_nothing_staged()
        self.assertTrue(os.path.lexists(self.legacy))
        self.assertEqual([], self.moved_aside())

    def test_a_descriptor_held_before_the_move_cannot_change_the_new_signer(self) -> None:
        self.old_state(register=False)
        held = os.open(self.legacy / "owner-allowed-signers", os.O_WRONLY)
        self.addCleanup(os.close, held)
        aside = migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        before = (self.target / "owner-allowed-signers").read_bytes()
        os.lseek(held, 0, os.SEEK_SET)
        os.write(held, b"codex-agents-owner ssh-ed25519 AAAAattacker\n")
        self.assertEqual(before, (self.target / "owner-allowed-signers").read_bytes())
        LearningState().owner_allowed_signers()
        # The write landed in the inert old copy only.
        self.assertIn(b"attacker", (aside / "owner-allowed-signers").read_bytes())

    def test_a_hard_linked_old_file_refuses_and_changes_nothing(self) -> None:
        self.old_state(register=False)
        planted = self.base / "project-link"
        os.link(self.legacy / "owner-allowed-signers", planted)
        with self.assertRaises(StateError) as caught:
            migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        self.assertEqual(LINKED_STATE, str(caught.exception))
        self.assert_nothing_staged()
        self.assertTrue(os.path.lexists(self.legacy))
        self.assertEqual([], self.moved_aside())
        os.unlink(planted)
        # A symlink or a special file in the old folder refuses the same way.
        (self.legacy / "artifacts" / "planted").symlink_to(self.base / "elsewhere")
        with self.assertRaisesRegex(StateError, "second hard link, a symbolic link"):
            migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        self.assert_nothing_staged()

    def test_an_old_signer_with_an_over_long_first_line_is_not_copied(self) -> None:
        state = self.old_state(register=False)
        state.allowed_signers_path.write_bytes(OversizedSignerTests.oversized(self.attacker_public))
        with self.assertRaisesRegex(StateError, "did not pass its checks"):
            migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        self.assert_nothing_staged()
        self.assertTrue(os.path.lexists(self.legacy))
        self.assertEqual([], self.moved_aside())

    def test_a_failed_copy_removes_the_staging_folder_and_keeps_the_old_one(self) -> None:
        self.old_state()

        def disk_full(*_args, **_kwargs):
            raise OSError(errno.ENOSPC, "no space left on device")

        for patched in ("_copy_state_file", "_backup_state_database"):
            with self.subTest(step=patched), \
                    mock.patch.object(learning_store, patched, disk_full):
                with self.assertRaises(StateError) as caught:
                    migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
                self.assertEqual(STATE_MOVE_FAILED, str(caught.exception))
                self.assert_nothing_staged()
                self.assertTrue(os.path.lexists(self.legacy))
                self.assertEqual([], self.moved_aside())
        # A copy that fails its checks is removed the same way.
        with mock.patch.object(
            learning_store.LearningState, "owner_allowed_signers",
            side_effect=StateError("owner allowed-signers must name exactly one owner key"),
        ):
            with self.assertRaisesRegex(StateError, "did not pass its checks"):
                migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        self.assert_nothing_staged()
        # Setting the old folder aside fails: the published copy is taken back.
        real_rename = os.rename

        def refuse_aside(source, destination, *args, **kwargs):
            if Path(source) == self.legacy:
                raise OSError(errno.EACCES, "permission denied")
            return real_rename(source, destination, *args, **kwargs)

        with mock.patch.object(learning_store.os, "rename", refuse_aside):
            with self.assertRaises(StateError):
                migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        self.assert_nothing_staged()
        self.assertTrue(os.path.lexists(self.legacy))
        # And afterwards the move still works.
        self.assertIsNotNone(migrate_legacy_state(CLI, self.project, approved_signers=self.approval()))
        ledger = sqlite3.connect(self.target / "learning.sqlite3")
        try:
            self.assertEqual("ok", ledger.execute("PRAGMA integrity_check").fetchone()[0])
        finally:
            ledger.close()

    def test_both_folders_refuse(self) -> None:
        self.old_state()
        LearningState(self.target)
        with self.assertRaisesRegex(StateError, "both in its old macOS folder"):
            migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        refused = self.run_cli(
            "learning-register", "--project-root", str(self.project), expected=2
        )
        self.assertEqual(BOTH_STATES, refused["error"])
        self.assertTrue(os.path.lexists(self.legacy))
        # Every other command uses the new folder; the old one is not special.
        self.assertEqual(self.target, LearningState(create=False).root)

    def test_only_the_new_folder_is_normal(self) -> None:
        from tests.helper_pins import pin_helpers
        from tests.test_host_commands import install_package
        install_package(self.project)
        pin_helpers(self, authority={"home": str(self.home), "project": str(self.project)})
        LearningState(self.target)
        self.assertIsNone(migrate_legacy_state(CLI, self.project, approved_signers=self.approval()))
        self.assertEqual(self.target, LearningState(create=False).root)
        report = self.run_cli("learning-register", "--project-root", str(self.project))
        self.assertEqual((True, None), (report["ready"], report["state_moved"]))

    def test_a_new_folder_too_long_for_the_socket_refuses_before_copying(self) -> None:
        self.old_state(register=False)
        with mock.patch.object(learning_store, "UNIX_SOCKET_PATH_MAX", 20):
            with self.assertRaises(StateError) as caught:
                migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        self.assertEqual(STATE_SOCKET_TOO_LONG, str(caught.exception))
        self.assertTrue(os.path.lexists(self.legacy))

    def test_an_unsafe_old_folder_is_not_copied(self) -> None:
        self.old_state(register=False)
        os.chmod(self.legacy, 0o755)
        with self.assertRaisesRegex(StateError, "unsafe permissions"):
            migrate_legacy_state(CLI, self.project, approved_signers=self.approval())
        self.assertFalse(os.path.lexists(self.target))

    def test_no_old_folder_moves_nothing(self) -> None:
        self.assertIsNone(migrate_legacy_state(CLI, self.project, approved_signers=self.approval()))
        self.assertFalse(os.path.lexists(self.target))


if __name__ == "__main__":
    unittest.main()
