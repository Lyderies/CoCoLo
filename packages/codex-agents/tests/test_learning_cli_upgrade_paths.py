"""Learning CLI tests, part upgrade paths (D1761: second half of test_learning_cli_keys_upgrade, split so each part fits the scenario budget; tests moved verbatim)."""
from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock


from tests.support import ORCHESTRATION_ROOT  # noqa: F401  (bootstraps the import path)
from codex_agents import learning_store
from codex_agents.learning_store import (
    LearningLedger,
    LearningState,
)
from cli import main as cli_main
from tests.learning_cli_support import LearningCliBase  # noqa: F401



class LearningCliTests(LearningCliBase):
    def test_registration_upgrades_an_earlier_versions_ledger_only_when_approved(self) -> None:
        from tests.test_account_launch_claims import downgrade_ledger_to_six

        ledger = LearningLedger(LearningState(self.state_root, create=False))
        records = ledger._connection.execute("SELECT count(*) FROM records").fetchone()[0]
        downgrade_ledger_to_six(ledger)
        ledger.close()
        try:
            # Asked first: nothing is stopped, copied or changed until the owner approves.
            refused = self._run("learning-register", expected=2)
            self.assertEqual(("ledger_upgrade_required", 6, False), (
                refused["reason_code"], refused["ledger_schema_version"], refused["ready"]))
            self.assertIn("--upgrade-ledger", refused["error"])
            self.assertFalse((self.state_root / "ledger-before-upgrade").exists())
            self.assertEqual(6, learning_store.ledger_schema_behind(LearningState(self.state_root, create=False)))
            upgraded = self._run("learning-register", "--upgrade-ledger")
            self.assertEqual((True, 6, learning_store.LEDGER_SCHEMA_VERSION, self.project_id), (
                upgraded["ready"], upgraded["ledger_upgraded_from"], upgraded["collector_schema_version"],
                upgraded["project_id"]))
            copy = Path(upgraded["ledger_copy"])
            self.assertEqual(self.state_root.resolve() / "ledger-before-upgrade", copy.parent)
            kept = sqlite3.connect(copy)
            try:
                self.assertEqual((6, records), (kept.execute("PRAGMA user_version").fetchone()[0],
                                                kept.execute("SELECT count(*) FROM records").fetchone()[0]))
            finally:
                kept.close()
            self.assertEqual(1, len(list((self.state_root / "backups" / self.project_id).glob("upgrade_schema6_*.sqlite3"))))
            # Approving again when there is nothing left to upgrade changes nothing.
            again = self._run("learning-register", "--upgrade-ledger")
            self.assertEqual((True, None, None), (again["ready"], again["ledger_upgraded_from"], again["ledger_copy"]))
            self.assertEqual([copy], list(copy.parent.iterdir()))
            self.assertTrue(self._run("learning-status")["active"])
        finally:
            self._stop_collector()

    def test_a_project_backup_is_streamed_so_its_size_never_meets_a_memory_bound(self) -> None:
        # Release 0.3.0 built each project's upgrade backup as one document in memory
        # and refused any over 128 MiB, so a busy project could never be upgraded. The
        # backup is now written and checked row by row: building that document at all
        # is a regression.
        from tests.test_account_launch_claims import downgrade_ledger_to_six

        ledger = LearningLedger(LearningState(self.state_root, create=False))
        records = ledger._connection.execute("SELECT count(*) FROM records").fetchone()[0]
        downgrade_ledger_to_six(ledger)
        ledger.close()
        whole = mock.patch.object(learning_store, "_snapshot_project_partition",
                                  side_effect=AssertionError("a whole partition was built in memory"))
        try:
            with whole:
                upgraded = self._register_here("--upgrade-ledger")
            self.assertEqual((True, 6), (upgraded["ready"], upgraded["ledger_upgraded_from"]))
            [backup] = self._upgrade_backups()
            self.assertEqual(".sqlite3", backup.suffix)
            self.assertEqual(0o600, backup.stat().st_mode & 0o777)
            self._stop_collector()
            ledger = LearningLedger(LearningState(self.state_root, create=False))
            try:
                with whole:
                    verified = ledger.verify_sanitized_backup(self.project_id, file_id=backup.stem)
            finally:
                ledger.close()
            self.assertEqual((True, 6, records), (
                verified["verified"], verified["ledger_schema_version"], verified["counts"]["records"]))
        finally:
            self._stop_collector()

    def test_an_upgrade_that_cannot_fit_refuses_before_writing_any_backup(self) -> None:
        from tests.test_account_launch_claims import downgrade_ledger_to_six

        ledger = LearningLedger(LearningState(self.state_root, create=False))
        try:
            earlier, later = self._later_large_project(ledger)
            downgrade_ledger_to_six(ledger)
            # The earlier project fits; the later one is made too large by a limit
            # between their sizes, so an upgrade that sized projects one at a time
            # would already have written the earlier one's backup.
            active = [row[0] for row in ledger._connection.execute(
                "SELECT project_id FROM projects WHERE status='active' ORDER BY project_id")]
            sizes = {project: learning_store.project_backup_bytes(ledger._connection, project, 6)
                     for project in active}
        finally:
            ledger.close()
        self.assertTrue(all(sizes[later] > size for project, size in sizes.items() if project != later))
        self.assertLess(active.index(earlier), active.index(later))
        try:
            for patch, expected in (
                    # The later project alone is over the per-project limit.
                    (mock.patch.object(learning_store, "MAX_PROJECT_BACKUP_BYTES", sizes[later] - 1),
                     {"project_number": active.index(later) + 1, "projects": len(active),
                      "needed_bytes": sizes[later], "limit_bytes": sizes[later] - 1}),
                    # Every project fits, but not all of them on this disk.
                    (mock.patch.object(learning_store, "_free_backup_bytes", return_value=1),
                     {"project_number": None, "projects": len(active), "available_bytes": 1})):
                with self.subTest(expected=sorted(expected)), patch:
                    refused = self._register_here("--upgrade-ledger", expected=2)
                self.assertEqual(("ledger_upgrade_capacity", False), (refused["reason_code"], refused["ready"]))
                for name, value in expected.items():
                    self.assertEqual(value, refused["capacity"][name], name)
                self.assertIn("nothing was changed", refused["error"])
                self.assertEqual([], self._upgrade_backups())
                self.assertEqual(6, learning_store.ledger_schema_behind(LearningState(self.state_root, create=False)))
                kept = sqlite3.connect(self.state_root / "learning.sqlite3")
                try:
                    self.assertEqual(0, kept.execute(
                        "SELECT count(*) FROM stored_files WHERE file_id LIKE 'upgrade_schema6_%'").fetchone()[0])
                finally:
                    kept.close()
            # With room, the same records upgrade, every project backed up.
            upgraded = self._register_here("--upgrade-ledger")
            self.assertEqual((True, 6), (upgraded["ready"], upgraded["ledger_upgraded_from"]))
            self.assertEqual(len(active), len(self._upgrade_backups()))
        finally:
            self._stop_collector()

    def test_a_failed_upgrade_names_its_cause_only_in_plain_fixed_words(self) -> None:
        from tests.test_account_launch_claims import downgrade_ledger_to_six

        try:
            for message, shown in (("project backup cannot represent records exactly",
                                    "project backup cannot represent records exactly"),
                                   # A path, or anything that could identify a project or account, is never shown.
                                   ("cannot read /srv/records/private/ledger", None),
                                   ("project prj_0123456789abcdef0123456789abcdef is not active", None)):
                ledger = LearningLedger(LearningState(self.state_root, create=False), allow_schema_upgrade=True)
                if learning_store.ledger_schema_behind(ledger.state) is None:
                    downgrade_ledger_to_six(ledger)
                ledger.close()
                with self.subTest(message=message), \
                        mock.patch.object(LearningLedger, "_initialize_launch_claims_locked", autospec=True,
                                          side_effect=learning_store.LedgerError(message)):
                    report = self._register_here("--upgrade-ledger", expected=2)
                self.assertEqual(("ledger_upgrade_failed", shown), (report["reason_code"], report["cause"]))
                self.assertNotIn("/srv/records", json.dumps(report))
                self.assertNotIn("prj_0123456789abcdef", json.dumps(report))
        finally:
            self._stop_collector()

    def test_a_failure_after_the_upgrade_is_not_reported_as_records_left_unchanged(self) -> None:
        import cli
        from tests.test_account_launch_claims import downgrade_ledger_to_six

        def register(patched, effect):
            ledger = LearningLedger(LearningState(self.state_root, create=False), allow_schema_upgrade=True)
            downgrade_ledger_to_six(ledger)
            ledger.close()
            stdout = io.StringIO()
            arguments = ["cli.py", "learning-register", "--state-root", str(self.state_root),
                         "--project-root", str(self.project), "--upgrade-ledger"]
            with mock.patch.object(sys, "argv", arguments), contextlib.redirect_stdout(stdout), \
                    mock.patch.object(cli, patched, side_effect=effect):
                code = cli_main()
            self.assertEqual(2, code, stdout.getvalue())
            return json.loads(stdout.getvalue())

        try:
            # The schema change is committed, then authorising the runtime fails.
            after = register("authorize_collector_runtime", OSError("disk"))
            self.assertEqual(("registration_incomplete_after_upgrade", 6), (
                after["reason_code"], after["ledger_schema_version"]))
            self.assertIn("were upgraded", after["error"])
            self.assertNotIn("as the earlier version left them", after["error"])
            self.assertTrue(Path(after["ledger_copy"]).is_file())
            self.assertIsNone(learning_store.ledger_schema_behind(LearningState(self.state_root, create=False)))
            # The copy itself cannot be made: nothing was upgraded, and the report says so plainly.
            stdout = io.StringIO()
            ledger = LearningLedger(LearningState(self.state_root, create=False), allow_schema_upgrade=True)
            downgrade_ledger_to_six(ledger)
            ledger.close()
            with mock.patch.object(sys, "argv", ["cli.py", "learning-register", "--state-root", str(self.state_root),
                                                 "--project-root", str(self.project), "--upgrade-ledger"]), \
                    contextlib.redirect_stdout(stdout), \
                    mock.patch.object(cli, "copy_ledger_before_upgrade",
                                      side_effect=learning_store.LedgerError("the ledger could not be copied before its upgrade")):
                self.assertEqual(2, cli_main())
            uncopied = json.loads(stdout.getvalue())
            self.assertEqual(("ledger_upgrade_failed", None, None), (
                uncopied["reason_code"], uncopied["ledger_copy"], uncopied["state_moved"]))
            self.assertNotIn("copy", uncopied["error"])  # There is none to keep.
            # The upgrade and the registration went through and the collector then did not start:
            # still one report, with the copy, never a bare error.
            stdout = io.StringIO()
            with mock.patch.object(sys, "argv", ["cli.py", "learning-register", "--state-root", str(self.state_root),
                                                 "--project-root", str(self.project), "--upgrade-ledger"]), \
                    contextlib.redirect_stdout(stdout), \
                    mock.patch.object(cli, "ensure_collector", side_effect=cli.CollectorError("did not become healthy")):
                self.assertEqual(2, cli_main())
            unstarted = json.loads(stdout.getvalue())
            # Registration completed: it is not described as unfinished, and the cause is kept.
            self.assertEqual(("collector_not_started_after_registration", "did not become healthy"), (
                unstarted["reason_code"], unstarted["cause"]))
            self.assertIn("were upgraded and this project is registered", unstarted["error"])
            self.assertTrue(Path(unstarted["ledger_copy"]).is_file())
            # SQLite itself failing inside the migration is reported the same way as any other failure there.
            ledger = LearningLedger(LearningState(self.state_root, create=False))
            downgrade_ledger_to_six(ledger)
            ledger.close()
            stdout = io.StringIO()
            with mock.patch.object(sys, "argv", ["cli.py", "learning-register", "--state-root", str(self.state_root),
                                                 "--project-root", str(self.project), "--upgrade-ledger"]), \
                    contextlib.redirect_stdout(stdout), \
                    mock.patch.object(LearningLedger, "_initialize_launch_claims_locked", autospec=True,
                                      side_effect=sqlite3.OperationalError("disk I/O error")):
                self.assertEqual(2, cli_main())
            self.assertEqual("ledger_upgrade_failed", json.loads(stdout.getvalue())["reason_code"])
            self.assertEqual(6, learning_store.ledger_schema_behind(LearningState(self.state_root, create=False)))
            self.assertEqual(6, learning_store.ledger_schema_behind(LearningState(self.state_root, create=False)))
            # The upgrade went through, registration failed, and the ledger cannot then be read.
            readings = iter([6, 6])
            stdout = io.StringIO()
            with mock.patch.object(sys, "argv", ["cli.py", "learning-register", "--state-root", str(self.state_root),
                                                 "--project-root", str(self.project), "--upgrade-ledger"]), \
                    contextlib.redirect_stdout(stdout), \
                    mock.patch.object(cli, "authorize_collector_runtime", side_effect=OSError("disk")), \
                    mock.patch.object(cli, "ledger_schema_behind", side_effect=lambda state: next(
                        readings, None) or (_ for _ in ()).throw(learning_store.LedgerError("unreadable"))):
                self.assertEqual(2, cli_main())
            unknown = json.loads(stdout.getvalue())
            self.assertEqual("ledger_upgrade_unknown", unknown["reason_code"])
            self.assertIn("do not delete anything; keep the copy", unknown["error"])
            self.assertTrue(Path(unknown["ledger_copy"]).is_file())
            ledger = LearningLedger(LearningState(self.state_root, create=False))
            downgrade_ledger_to_six(ledger)
            ledger.close()
            # The migration fails inside its transaction: the earlier records are as they were.
            initialize = LearningLedger._initialize_launch_claims_locked

            def fail(ledger, **arguments):
                initialize(ledger, **arguments)
                raise learning_store.LedgerError("fixture migration failure")

            stdout = io.StringIO()
            with mock.patch.object(sys, "argv", ["cli.py", "learning-register", "--state-root", str(self.state_root),
                                                 "--project-root", str(self.project), "--upgrade-ledger"]), \
                    contextlib.redirect_stdout(stdout), \
                    mock.patch.object(LearningLedger, "_initialize_launch_claims_locked", autospec=True, side_effect=fail):
                self.assertEqual(2, cli_main())
            before = json.loads(stdout.getvalue())
            self.assertEqual("ledger_upgrade_failed", before["reason_code"])
            self.assertIn("as the earlier version left them", before["error"])
            self.assertEqual(6, learning_store.ledger_schema_behind(LearningState(self.state_root, create=False)))
        finally:
            self._stop_collector()

    def test_a_ledger_is_found_and_copied_by_its_own_path_whatever_characters_that_holds(self) -> None:
        base = Path(self.temporary.name)
        for folder, decoy in (("st%41te", "stAte"), ("st?mode=rwc", "st"), ("st#x", "st")):
            root = base / folder
            state = LearningState(root)
            LearningLedger(state).close()
            connection = sqlite3.connect(state.database)
            connection.execute("PRAGMA user_version=6")
            connection.close()
            # What the path would name if it were read as a URI by hand: a current ledger.
            (base / decoy).mkdir(mode=0o700, exist_ok=True)
            other = sqlite3.connect(base / decoy / "learning.sqlite3")
            other.execute(f"PRAGMA user_version={learning_store.LEDGER_SCHEMA_VERSION}")
            other.execute("CREATE TABLE IF NOT EXISTS decoy(x)")
            other.commit()
            other.close()
            with self.subTest(folder=folder):
                self.assertEqual(6, learning_store.ledger_schema_behind(state))
                copy = learning_store.copy_ledger_before_upgrade(state, 6)
                self.assertEqual(root.resolve() / "ledger-before-upgrade", copy.parent)
                kept = sqlite3.connect(copy)
                try:
                    self.assertEqual(6, kept.execute("PRAGMA user_version").fetchone()[0])
                    self.assertIsNone(kept.execute("SELECT 1 FROM sqlite_master WHERE name='decoy'").fetchone())
                finally:
                    kept.close()
        # A ledger that is there but cannot be read is an error, never taken for a current one.
        broken = LearningState(base / "broken")
        LearningLedger(broken).close()
        broken.database.write_bytes(b"not a database, and long enough to be read as one" * 100)
        with self.assertRaisesRegex(learning_store.LedgerError, "cannot be read"):
            learning_store.ledger_schema_behind(broken)


if __name__ == "__main__":
    unittest.main()
