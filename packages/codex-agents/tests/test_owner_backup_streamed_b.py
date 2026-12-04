"""F3: the owner's backup script writes the streamed format-3 backup, for any installed schema. (part b)

Part of the 0.8.75 split of test_owner_backup_streamed.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_owner_backup_streamed.py; this module runs only the tests defined here.
"""

import os
import signal
import stat
import subprocess
import sys
import tracemalloc
import unittest
from unittest import mock

from tests.test_account_launch_claims import downgrade_ledger_to_six
from tests.test_large_project_backups import BOUND, add_events
from codex_agents import learning_store, project_backup

from tests.test_owner_backup_streamed import (
    OwnerBackupStreamedTestsBase,
    RECORDS,
    SCRIPT,
    SCRIPT_GLOBALS,
    TOOL,
    child_runs,
)


class OwnerBackupStreamedTests(OwnerBackupStreamedTestsBase):

    def test_F3_1_an_earlier_schema_project_is_streamed_without_holding_it_in_memory(self):
        size = add_events(self.source, self.project, RECORDS)
        downgrade_ledger_to_six(self.source)
        tracemalloc.start()
        try:
            report = self.owner_backup("schema_six")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(6, report["ledger_schema_version"])
        path = self.source.state.backups / self.project / "schema_six.sqlite3"
        self.assertGreater(path.stat().st_size, size)
        self.assertLess(peak, BOUND, f"the script held {peak:,} bytes for {size:,} bytes of records")
        project_backup.verify(path, project_id=self.project, schema_version=6, compare=self.source._connection,
                              exclude_file_id="schema_six")

    @__import__('test_framework').requirements('S13H-2', why_not_scenario='Bootstrap isolation contract, including historical and negative argv controls.')
    def test_F3_2_the_copy_is_written_by_this_clones_package_in_an_isolated_python(self):
        launched = []
        with child_runs(launched=launched):
            self.owner_backup()
        [argv] = launched
        self.assertEqual([sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", str(SCRIPT), "--stream-child"], argv[:8])

    def test_F3_3_an_existing_backup_of_that_name_is_refused_and_kept(self):
        first = self.owner_backup("same_name")
        with self.assertRaises(RuntimeError):
            self.owner_backup("same_name")
        self.assertEqual(["same_name.sqlite3"], self.partition_files())
        self.assertEqual(first["backup_sha256"], self.registered("same_name")["content_digest"])

    def test_F3_5_the_report_keeps_its_fields_and_adds_the_format(self):
        report = self.owner_backup()
        self.assertEqual({"ready", "project_id", "file_id", "backup_name", "format", "ledger_schema_version",
                          "backup_sha256", "manifest_sha256", "counts", "isolated_restore_integrity",
                          "isolated_restore_foreign_keys"}, set(report))
        self.assertEqual(learning_store.LEDGER_SCHEMA_VERSION, report["ledger_schema_version"])
        self.assertEqual(("ok", "ok"), (report["isolated_restore_integrity"], report["isolated_restore_foreign_keys"]))

    def test_F3_1_every_schema_layout_from_5_to_14_is_written_checked_and_registered(self):
        from tests.test_account_launch_claims import drop_account_cleanup_for_legacy_fixture
        connection = self.source._connection
        for version in range(14, 4, -1):
            with self.subTest(version=version):
                # The layouts schema 10 and 9 left (drop_original_open_for_legacy_fixture, applied in steps).
                if version == 10:
                    drop_account_cleanup_for_legacy_fixture(self.source)
                if version == 9:
                    connection.execute("DROP TABLE account_open_requests")
                    connection.execute("DROP TABLE account_open_receipts")
                    connection.execute("ALTER TABLE host_run_bindings DROP COLUMN history_owner")
                report = self.owner_backup(f"schema_{version}", schema_version=version)
                self.assertEqual(version, report["ledger_schema_version"])
                path = self.source.state.backups / self.project / f"schema_{version}.sqlite3"
                project_backup.verify(path, project_id=self.project, schema_version=version,
                                      compare=self.source._connection, exclude_file_id=f"schema_{version}")

    def test_F3_1_the_limit_is_the_ledgers_backup_limit(self):
        launched = []
        with child_runs(launched=launched):
            self.owner_backup()
        self.assertIn(str(learning_store.MAX_PROJECT_BACKUP_BYTES), launched[0])

    def test_F3_3a_a_copy_replaced_by_another_file_after_its_check_is_never_registered(self):
        def replace():
            partial = self.source.state.backups / self.project / ".swapped.partial"
            twin = partial.with_name(".twin")
            twin.write_bytes(partial.read_bytes())  # same bytes, another file
            twin.chmod(0o600)
            os.replace(twin, partial)
        with child_runs(after=replace), self.assertRaisesRegex(RuntimeError, "not the file"):
            self.owner_backup("swapped")
        # Nothing published or registered; the replacement is not this run's file, so it is left alone
        # (the next backup of that name removes a stale partial).
        self.assertNotIn("swapped.sqlite3", self.partition_files())
        self.assertIsNone(self.registered("swapped"))

    def test_F3_3c_a_failed_folder_sync_after_publication_leaves_nothing(self):
        real_fsync = os.fsync

        def fsync(descriptor):
            if stat.S_ISDIR(os.fstat(descriptor).st_mode):
                raise OSError("folder sync failed")
            return real_fsync(descriptor)
        with mock.patch.object(os, "fsync", fsync), self.assertRaises(OSError):
            self.owner_backup("unsynced")
        self.assert_nothing_left("unsynced")

    def test_F3_3c_a_registration_failure_leaves_nothing(self):
        with mock.patch.object(self.source, "_register_stored_file",
                               side_effect=learning_store.LedgerError("registry refused")), \
                self.assertRaises(learning_store.LedgerError):
            self.owner_backup("unregistered")
        self.assert_nothing_left("unregistered")

    def test_F3_3d_a_termination_signal_stops_the_child_and_leaves_nothing(self):
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=number.name):
                children = []

                def signal_now(process):
                    children.append(process.pid)
                    os.kill(os.getpid(), number)
                before = signal.getsignal(number)
                with child_runs(started=signal_now), self.assertRaisesRegex(RuntimeError, "signal"):
                    self.owner_backup(f"signalled_{number.name}")
                with self.assertRaises(ProcessLookupError):
                    os.kill(children[0], 0)  # stopped and reaped
                self.assertEqual(before, signal.getsignal(number))
                self.assert_nothing_left(f"signalled_{number.name}")

    def test_F3_18_an_unknown_table_a_renamed_local_table_or_an_extra_column_is_refused(self):
        """0.8.60 fix round (decision 247): the whole table inventory and each local table's columns."""
        db = self.source._connection
        self.owner_backup("fresh")  # a fresh ledger backs up (it holds the local tables)
        db.execute("CREATE TABLE hidden_project_rows(project_id TEXT, content BLOB)")
        self.refused_inventory("unknown", "ledger's tables")
        db.execute("DROP TABLE hidden_project_rows")
        db.execute("ALTER TABLE project_wake RENAME TO project_wake_renamed")
        self.refused_inventory("renamed", "ledger's tables")
        db.execute("ALTER TABLE project_wake_renamed RENAME TO project_wake")
        db.execute("ALTER TABLE project_wake ADD COLUMN extra TEXT")
        self.refused_inventory("extra", "project_wake exactly")
        db.execute("ALTER TABLE project_wake DROP COLUMN extra")
        # A STORED generated column cannot be added in place: rebuild the (empty) wake table with one.
        wake = db.execute("SELECT sql FROM sqlite_master WHERE name='project_wake'").fetchone()[0]
        self.assertEqual(0, db.execute("SELECT COUNT(*) FROM project_wake").fetchone()[0])
        db.execute("DROP TABLE project_wake")
        db.execute(wake[:-1] + ",gen INTEGER GENERATED ALWAYS AS (allocated_epoch+1) STORED)")
        self.refused_inventory("generated", "project_wake exactly")
        db.execute("DROP TABLE project_wake")
        db.execute(wake)
        db.execute("ALTER TABLE projects ADD COLUMN gen INTEGER GENERATED ALWAYS AS (created_at_ms+1) VIRTUAL")
        self.refused_inventory("generatedp", "projects exactly")
        db.execute("ALTER TABLE projects DROP COLUMN gen")
        self.owner_backup("again")

    def test_F3_18_native_backups_refuse_what_the_owner_script_refuses(self):
        """0.8.60 final fix (decision 249): the runtime's own backup runs the same inventory and column check."""
        db = self.source._connection
        self.earlier_files = self.partition_files(all_files=True)
        self.native_backup("native_fresh")  # a fresh ledger backs up natively
        db.execute("CREATE TABLE hidden_project_rows(project_id TEXT, content BLOB)")
        db.execute("INSERT INTO hidden_project_rows VALUES('p', x'00')")
        self.refused_native("native_unknown", "ledger's tables")
        db.execute("DROP TABLE hidden_project_rows")
        db.execute("ALTER TABLE project_wake ADD COLUMN extra TEXT")
        self.refused_native("native_extra", "project_wake exactly")
        db.execute("ALTER TABLE project_wake DROP COLUMN extra")
        wake = db.execute("SELECT sql FROM sqlite_master WHERE name='project_wake'").fetchone()[0]
        db.execute("DROP TABLE project_wake")
        db.execute(wake[:-1] + ",gen INTEGER GENERATED ALWAYS AS (allocated_epoch+1) STORED)")
        self.refused_native("native_generated", "project_wake exactly")
        db.execute("DROP TABLE project_wake")
        db.execute(wake)
        db.execute("ALTER TABLE projects ADD COLUMN gen INTEGER GENERATED ALWAYS AS (created_at_ms+1) VIRTUAL")
        self.refused_native("native_generatedp", "projects exactly")
        db.execute("ALTER TABLE projects DROP COLUMN gen")
        self.native_backup("native_again")

    def test_F3_18_the_owner_scripts_table_definitions_equal_the_runtimes(self):
        """Decision 249 (a): the script's copy can never drift from the runtime's definition."""
        self.assertEqual(learning_store.LOCAL_TABLE_COLUMNS, SCRIPT_GLOBALS["LOCAL_TABLE_COLUMNS"])
        self.assertEqual(frozenset(learning_store.OTHER_TABLE_COLUMNS), SCRIPT_GLOBALS["_OTHER_TABLES"])
        self.assertEqual(learning_store.OTHER_TABLE_COLUMNS, SCRIPT_GLOBALS["OTHER_TABLE_COLUMNS"])
        self.assertEqual(frozenset(learning_store._BACKUP_PROJECT_COLUMNS), frozenset(SCRIPT_GLOBALS["_PROJECT_COLUMNS"]))
        self.assertEqual(learning_store.LOCAL_PROJECT_COLUMNS, SCRIPT_GLOBALS["LOCAL_PROJECT_COLUMNS"])

    def test_F3_18_an_extra_column_on_an_allowed_extra_table_is_refused_by_both_validators(self):
        """Decision 249 (c): additive_migrations, owner_key_history and admission_evidence have exact columns."""
        db = self.source._connection
        self.earlier_files = self.partition_files(all_files=True)
        for table in ("additive_migrations", "owner_key_history", "admission_evidence"):
            self.assertEqual(tuple(row[1] for row in db.execute(f"PRAGMA table_xinfo({table})")),
                             learning_store.OTHER_TABLE_COLUMNS[table])
        # owner_key_history is append-only by trigger, but a column can still be added to the table.
        for table in ("additive_migrations", "owner_key_history", "admission_evidence"):
            db.execute(f"ALTER TABLE {table} ADD COLUMN extra TEXT")
            self.refused_inventory("owner_" + table, table + " exactly")
            self.refused_native("native_" + table, table + " exactly")
            db.execute(f"ALTER TABLE {table} DROP COLUMN extra")
        self.owner_backup("owner_ok")
        self.native_backup("native_ok")

    def test_F3_9_the_childs_error_output_reaches_the_report(self):
        real = subprocess.Popen

        def crashing(argv, *args, **kwargs):
            return real([sys.executable, "-I", "-c", "import sys; sys.stderr.write('boom in the child'); sys.exit(3)"],
                        *args, **kwargs)
        with mock.patch.object(subprocess, "Popen", crashing), self.assertRaisesRegex(RuntimeError, r"could not be written or checked \(exit 3\)"):
            self.owner_backup("crashed")
        self.assert_nothing_left("crashed")


    # Review 040-f3-owner-backup-2 (F3-11 to F3-14) ---------------------------------------------------

    def test_F3_11_a_signal_right_after_registration_keeps_the_registered_backup(self):
        real = self.source._register_stored_file

        def register_then_signal(*args, **kwargs):
            real(*args, **kwargs)
            os.kill(os.getpid(), signal.SIGTERM)
        before = signal.getsignal(signal.SIGTERM)
        with mock.patch.object(self.source, "_register_stored_file", register_then_signal):
            report = self.owner_backup("committed")
        self.assertTrue(report["stopped_after_registration"])
        self.assertEqual(["committed.sqlite3"], self.partition_files())
        self.assertEqual(report["backup_sha256"], self.registered("committed")["content_digest"])
        self.assertEqual(before, signal.getsignal(signal.SIGTERM))

    def test_F3_12_a_quiesce_that_cannot_be_undone_reports_the_collector_left_stopped(self):
        report = self.owner_backup("left_stopped")

        def quiesce():
            raise SCRIPT_GLOBALS["QuiesceLeftStopped"]("restore failed")
        final, code = TOOL["finish_backup"](report, leave_quiesced=True, quiesce=quiesce)
        self.assertEqual(3, code)
        self.assertTrue(final["collector_quiesced"])
        self.assertEqual("the backup could not be completed (QuiesceLeftStopped)", final["quiesce_error"])

    def test_F3_16_one_ending_keeps_the_backup_and_reports_every_later_error(self):
        conclude = TOOL["conclude"]
        report = self.owner_backup("concluded")
        resumed = []

        def fail(message):
            def raise_it():
                raise RuntimeError(message)
            return raise_it
        final, code = conclude(report={**report, "collector_quiesced": False}, code=0, error=None,
                               close=fail("ledger would not close"), resume=lambda: resumed.append(True))
        self.assertEqual(3, code)
        self.assertTrue(final["ready"])
        self.assertEqual("the backup could not be completed (RuntimeError)", final["close_error"])
        self.assertEqual([True], resumed)  # restarted although closing failed
        final, code = conclude(report=None, code=0, error=RuntimeError("preflight refused"),
                               close=lambda: None, resume=fail("collector would not start"))
        self.assertEqual(2, code)
        self.assertFalse(final["ready"])
        self.assertEqual("the backup could not be completed (RuntimeError)", final["error"])
        self.assertIn("the installed collector did not restart", final["restart_error"])
        self.assertNotIn("collector would not start", final["restart_error"])
        final, code = conclude(report={**report, "collector_quiesced": True}, code=0, error=None,
                               close=lambda: None, resume=fail("must not be called"))
        self.assertEqual((0, None), (code, final.get("restart_error")))  # left stopped as asked

    def test_F3_17_an_authorization_already_quiesced_is_left_as_it_is(self):
        path = self.authorization()
        path.write_bytes(b'{"quiesced_for_upgrade":true,"runtime_digest":"' + b"a" * 64
                         + b'","runtime_version":"0.8.32","schema_version":1}\n')
        before = os.stat(path)
        TOOL["_quiesce_collector_authorization"](path)
        after = os.stat(path)
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))

    def test_F3_16_an_interrupt_while_closing_still_restarts_the_collector(self):
        resumed = []

        def interrupted():
            raise KeyboardInterrupt
        final, code = TOOL["conclude"](report={"ready": True, "collector_quiesced": False}, code=0, error=None,
                                       close=interrupted, resume=lambda: resumed.append(True))
        self.assertEqual([True], resumed)
        self.assertEqual(3, code)
        self.assertIn("KeyboardInterrupt", final["close_error"])


if __name__ == "__main__":
    unittest.main()
