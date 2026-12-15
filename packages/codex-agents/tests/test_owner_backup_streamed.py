"""F3: the owner's backup script writes the streamed format-3 backup, for any installed schema.

Release 0.3.1 made the ledger's own backups stream into a private SQLite file
(format 3), but `scripts/backup_installed_project.py`, which the owner runs
against whatever runtime a project has installed, still built one JSON document
in memory and refused a project over 128 MiB. These tests hold it to PLAN F3-1
to F3-5: this clone's project_backup writes and checks the file in a separate
isolated Python, and the installed runtime's ledger registers it.
"""

import json
import os
import runpy
import signal
import stat
import subprocess
import threading
import unittest
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest import mock

from tests import test_learning_source_image_legacy as legacy
from tests.support import REPOSITORY_ROOT
from tests.test_large_project_backups import add_events
from codex_agents import learning_store, project_backup

SCRIPT = REPOSITORY_ROOT / "scripts" / "backup_installed_project.py"
TOOL = runpy.run_path(str(SCRIPT))
# The script's own globals (run_path returns a copy), for patching what its functions read.
SCRIPT_GLOBALS = TOOL["backup_partition"].__globals__
RECORDS = 16_000  # About 11 MB of records (test_large_project_backups).


@contextmanager
def child_runs(launched=None, after=None, rewrite=None, started=None):
    """Patch the script's child launch: record each argv, act once the child has answered (`after`),
    rewrite its report (`rewrite`), or act just after it has started (`started`, given the process)."""
    real = subprocess.Popen

    def watched(argv, *args, **kwargs):
        if launched is not None:
            launched.append(list(argv))
        process = real(argv, *args, **kwargs)
        communicate = process.communicate

        def watched_communicate(*args, **kwargs):
            out, err = communicate(*args, **kwargs)
            if after is not None:
                after()
            return (rewrite(out) if rewrite is not None else out), err

        if after is not None or rewrite is not None:
            patches.enter_context(mock.patch.object(process, "communicate", watched_communicate))
        if started is not None:
            started(process)
        return process

    with ExitStack() as patches:
        patches.enter_context(mock.patch.object(subprocess, "Popen", watched))
        yield


class OwnerBackupStreamedTestsBase(unittest.TestCase):
    setUp = legacy.LearningSourceImageLegacyTests.setUp

    def owner_backup(self, file_id="owner_backup", schema_version=None):
        if not hasattr(self, "earlier_files"):  # the fixture keeps backups of its own there
            self.earlier_files = self.partition_files(all_files=True)
        schema = int(self.source._connection.execute("PRAGMA user_version").fetchone()[0])
        return TOOL["backup_partition"](self.source, self.project, file_id,
                                        schema_version=schema if schema_version is None else schema_version,
                                        expires_at_ms=self.source._clock_ms() + 3_600_000)

    def partition_files(self, all_files=False):
        """The files this test's backups left in the project's backup folder."""
        folder = self.source.state.backups / self.project
        names = sorted(path.name for path in folder.iterdir()) if folder.exists() else []
        return names if all_files else [name for name in names if name not in self.earlier_files]

    def registered(self, file_id):
        return self.source._connection.execute(
            "SELECT relative_path,content_digest FROM stored_files WHERE project_id=? AND file_id=? AND kind='backup'",
            (self.project, file_id)).fetchone()


    # Review 040-f3-owner-backup ------------------------------------------------------------------

    def assert_nothing_left(self, file_id):
        self.assertEqual([], self.partition_files())
        self.assertIsNone(self.registered(file_id))

    def refused_inventory(self, file_id, pattern):
        before = self.partition_files(all_files=True)
        with self.assertRaisesRegex(RuntimeError, pattern):
            self.owner_backup(file_id)
        self.assertEqual(before, self.partition_files(all_files=True))

    def native_backup(self, file_id):
        return self.source.create_sanitized_backup(self.project, file_id=file_id,
                                                   expires_at_ms=self.source._clock_ms() + 3_600_000)

    def refused_native(self, file_id, pattern):
        before = self.partition_files(all_files=True)
        with self.assertRaisesRegex(learning_store.LedgerError, pattern):
            self.native_backup(file_id)
        self.assertEqual(before, self.partition_files(all_files=True))
        self.assertIsNone(self.registered(file_id))

    def authorization(self):
        path = self.source.state.root / "authorization-under-test.json"
        path.write_bytes(b'{"runtime_digest":"' + b"a" * 64 + b'","runtime_version":"0.8.32","schema_version":1}\n')
        path.chmod(0o600)
        return path


class OwnerBackupStreamedTests(OwnerBackupStreamedTestsBase):

    def test_F3_1_the_backup_is_a_registered_format_three_copy_equal_to_the_records(self):
        report = self.owner_backup()
        path = self.source.state.backups / self.project / "owner_backup.sqlite3"
        self.assertEqual(path.name, report["backup_name"])
        self.assertEqual(3, report["format"])
        info = os.stat(path, follow_symlinks=False)
        self.assertTrue(stat.S_ISREG(info.st_mode))
        self.assertEqual(0o600, stat.S_IMODE(info.st_mode))
        self.assertEqual(["owner_backup.sqlite3"], self.partition_files())  # no partial file left
        row = self.registered("owner_backup")
        self.assertEqual(report["backup_sha256"], row["content_digest"])
        # F3-4: the runtime it was made for accepts it, and it equals the live records row by row.
        verified = self.source.verify_sanitized_backup(self.project, file_id="owner_backup")
        self.assertEqual(report["backup_sha256"], verified["backup_sha256"])
        self.assertEqual(report["manifest_sha256"], verified["manifest_sha256"])
        self.assertEqual(report["counts"], verified["counts"])
        project_backup.verify(path, project_id=self.project, compare=self.source._connection,
                              exclude_file_id="owner_backup")

    def test_F3_3_a_partition_over_the_limit_is_refused_and_nothing_is_left(self):
        add_events(self.source, self.project, 2_000)
        with mock.patch.dict(SCRIPT_GLOBALS, {"BACKUP_LIMIT_BYTES": 256 * 1024}), self.assertRaises(RuntimeError):
            self.owner_backup("too_big")
        self.assertEqual([], self.partition_files())
        self.assertIsNone(self.registered("too_big"))

    def test_F3_3_a_copy_that_fails_its_checks_is_never_registered(self):
        def change():
            partial = self.source.state.backups / self.project / ".checked_badly.partial"
            with open(partial, "r+b") as handle:  # the copy changes after the child checked it
                handle.seek(0, os.SEEK_END)
                handle.write(b"\xff" * 16)
        with child_runs(after=change), self.assertRaises(RuntimeError):
            self.owner_backup("checked_badly")
        self.assertEqual([], self.partition_files())
        self.assertIsNone(self.registered("checked_badly"))

    def test_F3_1_the_childs_memory_does_not_grow_with_the_partition(self):
        reports = []

        def keep(out):
            reports.append(json.loads(out))
            return out
        with child_runs(rewrite=keep):
            self.owner_backup("small")
        add_events(self.source, self.project, 4 * RECORDS)  # about 45 MB more
        with child_runs(rewrite=keep):
            self.owner_backup("large")
        small, large = (report["peak_rss_bytes"] for report in reports)
        self.assertLess(large - small, 16 * 1_048_576, f"the child grew from {small:,} to {large:,} bytes")

    def test_F3_3_registration_records_the_digest_the_expiry_and_the_place(self):
        expires = self.source._clock_ms() + 3_600_000
        report = TOOL["backup_partition"](self.source, self.project, "placed", schema_version=14,
                                          expires_at_ms=expires)
        row = self.source._connection.execute(
            "SELECT relative_path,content_digest,expires_at_ms FROM stored_files WHERE project_id=? AND file_id=?",
            (self.project, "placed")).fetchone()
        self.assertEqual((f"backups/{self.project}/placed.sqlite3", report["backup_sha256"], expires), tuple(row))

    def test_F3_3b_a_linked_folder_on_the_way_is_refused_and_nothing_is_written_there(self):
        backups = self.source.state.backups
        moved = backups.with_name("backups-real")
        os.replace(backups, moved)
        backups.symlink_to(moved)
        try:
            with self.assertRaisesRegex(RuntimeError, "link"):
                self.owner_backup("linked")
            written = [p.name for p in moved.rglob("*")]  # the real folder, behind the link
        finally:
            backups.unlink()
            os.replace(moved, backups)
        self.assertNotIn("linked.sqlite3", written)
        self.assertNotIn(".linked.partial", written)
        self.assert_nothing_left("linked")

    def test_F3_3b_a_final_file_that_appears_before_publication_is_kept_and_refused(self):
        final = self.source.state.backups / self.project / "raced.sqlite3"

        def appear():
            final.write_bytes(b"someone else's file")
        with child_runs(after=appear), self.assertRaises(RuntimeError):
            self.owner_backup("raced")
        self.assertEqual(b"someone else's file", final.read_bytes())
        self.assertNotIn(".raced.partial", self.partition_files())
        self.assertIsNone(self.registered("raced"))

    def test_F3_3c_an_incomplete_child_report_leaves_nothing(self):
        for missing in ("backup_sha256", "manifest_sha256", "counts", "identity"):
            with self.subTest(missing=missing):
                def drop(out):
                    report = json.loads(out)
                    report.pop(missing)
                    return json.dumps(report)
                with child_runs(rewrite=drop), self.assertRaises(RuntimeError):
                    self.owner_backup(f"without_{missing}")
                self.assert_nothing_left(f"without_{missing}")

    def test_F3_3e_a_failed_quiesce_reports_the_backup_made_and_the_collector_not_stopped(self):
        report = self.owner_backup("kept")

        def quiesce():
            raise RuntimeError("authorization unreadable")
        final, code = TOOL["finish_backup"](report, leave_quiesced=True, quiesce=quiesce)
        self.assertEqual(3, code)
        self.assertTrue(final["ready"])
        self.assertFalse(final["collector_quiesced"])
        self.assertEqual("the backup could not be completed (RuntimeError)", final["quiesce_error"])
        self.assertIsNotNone(self.registered("kept"))
        final, code = TOOL["finish_backup"](report, leave_quiesced=True, quiesce=lambda: None)
        self.assertEqual((0, True), (code, final["collector_quiesced"]))
        final, code = TOOL["finish_backup"](report, leave_quiesced=False, quiesce=quiesce)
        self.assertEqual((0, False), (code, final["collector_quiesced"]))


    # Review 040-f3-owner-backup, verifier (F3-6 to F3-9) --------------------------------------------

    def test_F3_6_columns_the_child_wrote_must_equal_the_installed_schemas(self):
        def drop_a_column(out):
            report = json.loads(out)
            report["columns"]["records"] = report["columns"]["records"][:-1]
            return json.dumps(report)
        with child_runs(rewrite=drop_a_column), self.assertRaisesRegex(RuntimeError, "columns"):
            self.owner_backup("drifted")
        self.assert_nothing_left("drifted")

    def test_F3_18_a_ledger_from_the_released_0_8_59_without_local_tables_backs_up(self):
        db = self.source._connection
        for table in ("project_starts", "project_wake_instances", "project_wake"):
            db.execute("DROP TABLE " + table)
        for column in ("launch_digest", "launch_copy"):
            db.execute("ALTER TABLE projects DROP COLUMN " + column)
        self.owner_backup("released")

    def test_F3_18_a_ledger_from_the_released_0_8_59_backs_up_natively(self):
        db = self.source._connection
        for table in ("project_starts", "project_wake_instances", "project_wake"):
            db.execute("DROP TABLE " + table)
        for column in ("launch_digest", "launch_copy"):
            db.execute("ALTER TABLE projects DROP COLUMN " + column)
        self.native_backup("native_released")

    def test_F3_7_a_partition_planned_over_the_limit_is_refused_before_it_is_written(self):
        add_events(self.source, self.project, 2_000)
        with mock.patch.dict(SCRIPT_GLOBALS, {"BACKUP_LIMIT_BYTES": 256 * 1024}), \
                self.assertRaisesRegex(RuntimeError, "planned"):
            self.owner_backup("planned_too_big")
        self.assert_nothing_left("planned_too_big")

    def test_F3_9_a_child_past_its_time_limit_is_stopped_and_nothing_is_left(self):
        add_events(self.source, self.project, 2_000)
        children = []
        with mock.patch.dict(SCRIPT_GLOBALS, {"CHILD_SECONDS": 0.01}), \
                child_runs(started=lambda process: children.append(process.pid)), \
                self.assertRaisesRegex(RuntimeError, "time limit"):
            self.owner_backup("too_slow")
        with self.assertRaises(ProcessLookupError):
            os.kill(children[0], 0)
        self.assert_nothing_left("too_slow")

    def test_F3_12_a_quiesce_failing_after_the_replacement_restores_the_authorization(self):
        path = self.authorization()
        before = path.read_bytes()
        real_chmod = os.chmod

        def chmod(target, mode, *args, **kwargs):
            if str(target) == str(path):
                raise OSError("chmod failed")
            return real_chmod(target, mode, *args, **kwargs)
        with mock.patch.object(os, "chmod", chmod), self.assertRaisesRegex(OSError, "chmod failed") as caught:
            TOOL["_quiesce_collector_authorization"](path)
        self.assertNotIsInstance(caught.exception, SCRIPT_GLOBALS["QuiesceLeftStopped"])
        self.assertEqual(before, path.read_bytes())  # as it was: the collector is not left stopped

    def test_F3_13_a_collector_that_does_not_restart_is_in_the_one_report(self):
        report = self.owner_backup("not_restarted")

        def resume():
            raise RuntimeError("collector would not start")
        final, code = TOOL["settle_maintenance"]({**report, "collector_quiesced": False}, 0, resume=resume)
        self.assertEqual(3, code)
        self.assertTrue(final["ready"])
        self.assertIn("the installed collector did not restart", final["restart_error"])
        self.assertNotIn("collector would not start", final["restart_error"])
        final, code = TOOL["settle_maintenance"]({**report, "collector_quiesced": True}, 0, resume=resume)
        self.assertEqual((0, None), (code, final.get("restart_error")))  # left stopped as asked: no restart

    def test_F3_14_a_file_cleanup_cannot_remove_is_named(self):
        real_unlink = os.unlink

        def unlink(name, *args, **kwargs):
            if str(name).endswith("stuck.partial"):
                os.stat(name, dir_fd=kwargs.get("dir_fd"), follow_symlinks=False)  # absent: as unlink would say
                raise PermissionError("cannot remove")
            return real_unlink(name, *args, **kwargs)
        with mock.patch.object(self.source, "_register_stored_file",
                               side_effect=learning_store.LedgerError("registry refused")), \
                mock.patch.object(os, "unlink", unlink), self.assertRaises(Exception) as caught:
            self.owner_backup("stuck")
        self.assertIn("could not be removed", str(caught.exception))
        self.assertNotIn(str(self.source.state.backups), str(caught.exception))  # decisions 36, 192
        self.assertNotIn(str(self.source.state.root), str(caught.exception))
        self.assertIn("1 partial file(s)", str(caught.exception))
        self.assertIsNone(self.registered("stuck"))


    # Review 040-f3-owner-backup-3 (F3-15 to F3-17) ---------------------------------------------------

    def test_F3_15_a_stop_held_before_the_backup_ends_it_once_the_child_runs(self):
        found = signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGTERM])
        try:
            # Held, as _main holds it from its start. Sent to the main thread itself: a process-directed signal may be taken
            # by any thread that does not block it, and threads earlier tests left behind ended whole runs (exit 143, D1322).
            signal.pthread_kill(threading.main_thread().ident, signal.SIGTERM)
            with self.assertRaisesRegex(RuntimeError, "signal"):
                self.owner_backup("held_stop")
            self.assertNotIn(signal.SIGTERM, signal.sigpending())  # taken, not left for later
            self.assertIn(signal.SIGTERM, signal.pthread_sigmask(signal.SIG_BLOCK, []))  # mask as found
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, found)
        self.assert_nothing_left("held_stop")

    def test_F3_15b_a_held_stop_stays_held_while_another_thread_runs(self):
        # D1322: a thread that does not block SIGTERM (as threads earlier tests leave behind) must not take the held stop.
        release = threading.Event()
        bystander = threading.Thread(target=release.wait, daemon=True)
        bystander.start()
        try:
            self.test_F3_15_a_stop_held_before_the_backup_ends_it_once_the_child_runs()
        finally:
            release.set()
            bystander.join(5)

    def test_F3_17_a_failed_rollback_reports_left_stopped_and_leaves_no_temporary_file(self):
        path = self.authorization()
        real_chmod, real_replace = os.chmod, os.replace
        calls = []

        def chmod(target, mode, *args, **kwargs):
            if str(target) == str(path):
                raise OSError("chmod failed")
            return real_chmod(target, mode, *args, **kwargs)

        def replace(source, target, *args, **kwargs):
            calls.append(target)
            if len(calls) > 1 and str(target) == str(path):
                raise OSError("restore failed")
            return real_replace(source, target, *args, **kwargs)
        with mock.patch.object(os, "chmod", chmod), mock.patch.object(os, "replace", replace), \
                self.assertRaises(SCRIPT_GLOBALS["QuiesceLeftStopped"]):
            TOOL["_quiesce_collector_authorization"](path)
        self.assertEqual([], [p.name for p in path.parent.glob(".collector-authorization.*")])


    # Review 040-f3-owner-backup-4 ------------------------------------------------------------------

    def test_F3_12_left_stopped_survives_a_temporary_file_that_cannot_be_removed(self):
        path = self.authorization()
        real_chmod, real_replace, real_unlink = os.chmod, os.replace, Path.unlink
        replaced = []

        def chmod(target, mode, *args, **kwargs):
            if str(target) == str(path):
                raise OSError("chmod failed")
            return real_chmod(target, mode, *args, **kwargs)

        def replace(source, target, *args, **kwargs):
            replaced.append(target)
            if len(replaced) > 1:
                raise OSError("restore failed")
            return real_replace(source, target, *args, **kwargs)

        def unlink(self_path, *args, **kwargs):
            if self_path.name.startswith(".collector-authorization."):
                raise OSError("temporary file stuck")
            return real_unlink(self_path, *args, **kwargs)
        with mock.patch.object(os, "chmod", chmod), mock.patch.object(os, "replace", replace), \
                mock.patch.object(Path, "unlink", unlink), \
                self.assertRaises(SCRIPT_GLOBALS["QuiesceLeftStopped"]) as caught:
            TOOL["_quiesce_collector_authorization"](path)
        self.assertNotIn("temporary file stuck", str(caught.exception))  # decisions 36, 192: fixed reason
        self.assertIn("a temporary copy remains", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
