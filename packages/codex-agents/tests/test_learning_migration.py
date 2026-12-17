"""One project's learning history moves from the legacy ledger to its project store."""
from __future__ import annotations

import time
import os
from test_framework import requirements
import unittest
from pathlib import Path
from unittest import mock

from tests import test_learning_source_image_legacy as legacy
from tests.learning_support import routing_fields, verification_outcome
from tests.test_project_learning_live import fixture_record, full_report, run_cycle, stored

from codex_agents import learning_migration as migration
from codex_agents import learning_source_image as image
from codex_agents import learning_store
from codex_agents import project_learning_live as live
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_store import LEARNING_MOVED_ERROR, LedgerError
from codex_agents.project_history import ProjectHistory
from codex_agents.project_learning_activation import activation, staged_imports
from codex_agents.result_contracts import ResultCapacity


def now_ms():
    return time.time_ns() // 1_000_000


class LearningMigrationTests(unittest.TestCase):
    setUp = legacy.LearningSourceImageLegacyTests.setUp

    def migrate(self):
        return migration.migrate_project(self.source, self.target, self.project, now_ms=now_ms())

    def status(self):
        return migration.migration_status(self.source, self.target, self.project)

    def rows(self, sql, *parameters, store=None):
        connection = (self.target if store is None else store)._connection
        return [tuple(row) for row in connection.execute(sql, parameters)]

    def partition(self):
        body = learning_store._snapshot_project_partition(
            self.source._connection, self.project, ledger_schema_version=16)
        body["tables"].pop("stored_files")  # The migration's own sealed backup is registered here.
        body["counts"].pop("stored_files")
        return body

    def reopen(self):
        self.target.close()
        directory = Path(self.fixture.temporary.name) / "image-target-history"
        self.target = ProjectHistory(directory, self.project, result_key=self.key,
            result_capacity=ResultCapacity(2, 2 * 1_048_576, 120_000, 120_000), allow_schema_upgrade=True)
        self.addCleanup(self.target.close)

    def test_migration_copies_signed_bytes_retires_the_ledger_and_is_repeatable(self):
        self.assertEqual("pending", self.status()["state"])
        before = self.partition()
        ledger_records = self.rows(
            "SELECT record_id,content FROM records WHERE project_id=? ORDER BY source_sequence",
            self.project, store=self.source)
        signatures = self.rows(
            "SELECT subject_record_id,signature FROM owner_attestations WHERE project_id=? "
            "ORDER BY subject_record_id", self.project, store=self.source)
        report = self.migrate()
        self.assertEqual("complete", report["state"])
        self.assertEqual(self.project, report["project_id"])
        self.assertTrue(report["ledger_retired"])
        self.assertEqual((23, 1), (report["imported_records"], report["imported_qa"]))
        # Every record and every owner signature is in the project store byte for byte.
        self.assertEqual(ledger_records, [(a, bytes(b)) for a, b in self.rows(
            "SELECT record_id,content FROM project_learning_records WHERE import_id=? ORDER BY source_sequence",
            report["import_id"])])
        self.assertEqual(2, len(signatures))
        self.assertEqual([(a, bytes(b)) for a, b in signatures], [(a, bytes(b)) for a, b in self.rows(
            "SELECT subject_record_id,signature FROM project_learning_attestations WHERE import_id=? "
            "ORDER BY subject_record_id", report["import_id"])])
        # The ledger's own rows for the project, account rows included, are untouched.
        self.assertEqual(before, self.partition())
        changes = (self.source._connection.total_changes, self.target._connection.total_changes)
        self.assertEqual(report, self.migrate())
        self.assertEqual(report, self.status())
        self.assertEqual(changes, (self.source._connection.total_changes, self.target._connection.total_changes))
        self.reopen()
        self.assertEqual(report, self.status())

    def test_retired_ledger_refuses_learning_records_but_not_other_work(self):
        outcome = verification_outcome("after-move")
        self.migrate()
        with self.assertRaisesRegex(LedgerError, LEARNING_MOVED_ERROR):
            self.fixture._admit_outcome(self.project, outcome, now_ms=now_ms())
        with self.assertRaisesRegex(LedgerError, LEARNING_MOVED_ERROR):
            self.source.run_learning_cycle(self.project, as_of_ms=now_ms())
        # Nor does its frozen copy vouch for routing evidence any more.
        cited = {"id": "task-1", "objective": "Use earlier reconnaissance", "family": "research",
                 "complexity": "extreme", "risk": "low", "meaningful": True,
                 **routing_fields(operation="end_to_end"), "deterministic_validation": True,
                 "independent_parts": 1, "parallel_safe": False, "failed_attempts": 0, "failure_events": [],
                 "routing_evidence_refs": ["outcome:" + "a" * 64]}
        with self.assertRaisesRegex(LedgerError, LEARNING_MOVED_ERROR):
            self.source.trusted_routing_evidence_refs(self.project, cited)
        with self.source._lock, self.source._connection:
            for kind in sorted(learning_store.LEARNING_MOVED_TYPES):
                with self.subTest(kind=kind), self.assertRaisesRegex(LedgerError, LEARNING_MOVED_ERROR):
                    self.source._append_checked_locked(
                        self.project, {"record_type": kind, "record_id": "x"}, producer="evaluator", timestamp=1)
        # Another project still learns in the ledger, and this one is still registered.
        other = verification_outcome("other-project")
        self.fixture._admit_outcome(self.fixture.project_b_id, other, now_ms=now_ms())
        self.assertFalse(self.source.learning_moved(self.fixture.project_b_id))
        self.assertEqual(self.project, self.source.project_for_root(self.fixture.project_a))

    def test_live_cycle_reads_the_imported_history_with_the_live_records(self):
        # The legacy fixture's records carry small synthetic times; learn at that time.
        learning = live.ProjectLearning(clock_ms=lambda: 500)
        self.addCleanup(learning.close)
        fixture_record(self.target, verification_outcome("live-one"), "verifier", 400)
        self.assertEqual("ready", run_cycle(learning, self.target, "before")["state"])
        alone = full_report(learning, "before")
        self.assertEqual(1, len(alone["mined_case_ids"]))
        self.assertEqual(0, alone["analysis"]["owner_feedback_excluded"])
        self.migrate()
        view = run_cycle(learning, self.target, "after")
        self.assertEqual("ready", view["state"])
        joined = full_report(learning, "after")
        # The ledger's owner feedback now excludes its run here too, and nothing
        # the ledger already mined is mined again.
        self.assertGreater(joined["analysis"]["owner_feedback_excluded"], 0)
        self.assertEqual([], joined["mined_case_ids"])
        self.assertEqual(1, len(stored(self.target, "evaluation_case")))

    def test_failure_after_staging_changes_nothing_and_the_next_run_finishes(self):
        with mock.patch.object(self.source, "set_learning_moved", side_effect=LedgerError("stopped")), \
                self.assertRaises(LedgerError):
            self.migrate()
        self.assertEqual("pending", self.status()["state"])
        self.assertFalse(self.source.learning_moved(self.project))
        self.assertIsNone(activation(self.target))
        self.assertEqual(1, len(staged_imports(self.target)))
        self.reopen()
        report = self.migrate()
        self.assertEqual("complete", report["state"])
        self.assertEqual((report["import_id"],), staged_imports(self.target))

    def test_failure_after_retirement_is_finished_without_copying_again(self):
        with mock.patch.object(migration, "activate", side_effect=HistoryError("history_unavailable")), \
                self.assertRaises(migration.MigrationError):
            self.migrate()
        self.assertTrue(self.source.learning_moved(self.project))
        self.assertIsNone(activation(self.target))
        self.assertEqual("pending", self.status()["state"])
        # The ledger itself says the copy is not switched on yet, so the running
        # services report it and the next start finishes it.
        self.assertTrue(self.source.learning_activation_pending(self.project))
        self.reopen()
        with mock.patch.object(migration, "stage_source", side_effect=AssertionError("copied again")):
            report = self.migrate()
        self.assertEqual("complete", report["state"])
        self.assertEqual(23, report["imported_records"])
        self.assertFalse(self.source.learning_activation_pending(self.project))
        self.assertEqual("complete", self.status()["state"])

    def test_undrained_ledger_is_refused_and_left_as_it_was(self):
        with mock.patch.object(image, "_drained", side_effect=HistoryError("history_unavailable")), \
                self.assertRaises(migration.MigrationError) as refused:
            self.migrate()
        self.assertEqual("migration_not_drained", refused.exception.reason_code)
        self.assertFalse(self.source.learning_moved(self.project))
        self.assertIsNone(activation(self.target))
        self.assertEqual("complete", self.migrate()["state"])

    def test_rollback_restores_the_ledger_until_new_learning_is_written(self):
        report = self.migrate()
        rolled = migration.rollback_project(self.source, self.target, self.project)
        self.assertEqual("rolled_back", rolled["state"])
        self.assertFalse(rolled["ledger_retired"])
        self.assertIsNone(activation(self.target))
        self.fixture._admit_outcome(self.project, verification_outcome("back-in-ledger"), now_ms=now_ms())
        again = self.migrate()
        self.assertEqual("complete", again["state"])
        self.assertGreater(again["imported_records"], report["imported_records"])
        # Learning written after the cutover may rest on the imported history.
        learning = live.ProjectLearning(clock_ms=now_ms)
        self.addCleanup(learning.close)
        fixture_record(self.target, verification_outcome("live-after"), "verifier", now_ms())
        self.assertEqual("ready", run_cycle(learning, self.target, "one")["state"])
        with self.assertRaises(migration.MigrationError) as refused:
            migration.rollback_project(self.source, self.target, self.project)
        self.assertEqual("migration_reconciliation_required", refused.exception.reason_code)
        self.assertTrue(self.source.learning_moved(self.project))
        self.assertEqual(again, self.status())

    def test_owner_feedback_and_case_review_reach_the_imported_history(self):
        from codex_agents.learning_engine import build_feedback
        from codex_agents.project_learning_owner import (
            OwnerRecordRefused, corpus_records, record_feedback, rejected_run_ids, review_case,
        )

        self.migrate()
        already = rejected_run_ids(self.target)
        outcome = next(item for item in corpus_records(self.target, "outcome", 10_000)
                       if item["run_id"] not in already)
        record = build_feedback(digest_key=self.key, run_id=outcome["run_id"], label="rejected",
                                reason_code="incorrect", observed_at_ms=5)
        # The signature was checked by the service adapter; here it is kept with the record.
        self.assertTrue(record_feedback(self.target, record, b"signature", now_ms=400)["stored"])
        self.assertFalse(record_feedback(self.target, record, b"signature", now_ms=401)["stored"])
        self.assertEqual(already | {outcome["run_id"]}, rejected_run_ids(self.target))
        for changed, signature, reason in (
                (record, b"another signature", "owner_record_conflict"),
                (build_feedback(digest_key=self.key, run_id="run-nobody-ran", label="rejected",
                                reason_code="incorrect", observed_at_ms=5), b"signature", "feedback_run_unknown")):
            with self.subTest(reason=reason), self.assertRaises(OwnerRecordRefused) as refused:
                record_feedback(self.target, changed, signature, now_ms=402)
            self.assertEqual(reason, refused.exception.owner_reason)
        self.assertEqual([(record["record_id"], b"signature")], [(a, bytes(b)) for a, b in self.rows(
            "SELECT subject_record_id,signature FROM project_owner_attestations")])
        with self.assertRaises(HistoryError):
            record_feedback(self.target, outcome, b"signature", now_ms=403)  # Not a feedback record.
        # A development case the ledger mined is reviewed here, and the review is a live record.
        cases = corpus_records(self.target, "evaluation_case", 20_000)
        superseded = {case["supersedes_case_id"] for case in cases}
        sources = {item["record_id"]: item for item in corpus_records(self.target, "outcome", 10_000)}
        development = [case for case in cases if case["corpus_state"] == "development"
                       and case["record_id"] not in superseded
                       and sources[case["source_outcome_id"]]["run_id"] not in rejected_run_ids(self.target)]
        if development:
            arguments = {"review_digest": "d" * 64, "similarity_group_digest": "e" * 64,
                         "destination": "promotion_holdout", "freeze": True}
            reviewed = review_case(self.target, development[0]["record_id"], now_ms=404, **arguments)
            self.assertEqual((True, development[0]["record_id"]), (
                reviewed["stored"], reviewed["record"]["supersedes_case_id"]))
            self.assertFalse(review_case(self.target, development[0]["record_id"], now_ms=405, **arguments)["stored"])
            self.assertEqual([(reviewed["record"]["record_id"],)], self.rows(
                "SELECT record_id FROM records WHERE record_type='evaluation_case'"))
        with self.assertRaises(OwnerRecordRefused) as refused:
            review_case(self.target, "no-such-case", review_digest="d" * 64,
                        similarity_group_digest="e" * 64, destination="canary", freeze=False, now_ms=406)
        self.assertEqual("case_unknown", refused.exception.owner_reason)

    def test_project_without_learning_history_only_retires_the_ledger(self):
        other = self.fixture.project_b_id
        directory = Path(self.fixture.temporary.name) / "empty-target-history"
        directory.mkdir(mode=0o700)
        target = ProjectHistory(directory, other, result_key=self.key,
            result_capacity=ResultCapacity(2, 2 * 1_048_576, 120_000, 120_000), allow_schema_upgrade=True)
        self.addCleanup(target.close)
        self.assertEqual("not_needed", migration.migration_status(self.source, target, other)["state"])
        report = migration.migrate_project(self.source, target, other, now_ms=now_ms())
        self.assertEqual(("complete", True, None, 0), (
            report["state"], report["ledger_retired"], report["import_id"], report["imported_records"]))
        self.assertEqual((), staged_imports(target))
        self.assertFalse(self.source.learning_moved(self.project))
        self.assertFalse(self.source.learning_activation_pending(other))
        # With nothing learned yet it can go straight back; once the project store
        # holds learning of its own, going back would leave that behind.
        self.assertEqual("rolled_back", migration.rollback_project(self.source, target, other)["state"])
        self.assertEqual("complete", migration.migrate_project(self.source, target, other, now_ms=now_ms())["state"])
        learning = live.ProjectLearning(clock_ms=now_ms)
        self.addCleanup(learning.close)
        fixture_record(target, verification_outcome("first-live"), "verifier", now_ms())
        self.assertEqual(1, run_cycle(learning, target, "one")["summary"]["mined_case_count"])
        with self.assertRaises(migration.MigrationError) as refused:
            migration.rollback_project(self.source, target, other)
        self.assertEqual("migration_reconciliation_required", refused.exception.reason_code)
        self.assertTrue(self.source.learning_moved(other))

    def test_cutover_needs_the_offline_owners(self):
        self.source._collector_active = True
        try:
            with self.assertRaisesRegex(LedgerError, "offline owner"):
                self.source.set_learning_moved(self.project, True)
        finally:
            self.source._collector_active = False
        self.target._allow_schema_upgrade = False
        with self.assertRaises(migration.MigrationError) as refused:
            self.migrate()
        self.assertEqual("migration_not_authorized", refused.exception.reason_code)
        self.assertFalse(self.source.learning_moved(self.project))




    @requirements('GL-ID-4', why_not_scenario=(
        'Synthetic login state with injected marker and note I/O faults through real backup, isolated restore '
        'and migration rollback APIs; no owner sign-in or engine.'))
    def test_login_refusal_survives_real_project_backup_and_rollback(self):
        from codex_agents import login_store as ls
        # The real migration backs up, verifies, stages and rolls back a project.
        # Login custody is machine state and must remain held throughout that path.
        state = Path(self.source.state.root)
        owner = state.parent / 'f2d-owner'
        owner.mkdir(exist_ok=True)
        store = ls.LoginStore(state, owner_home=owner)
        store.login('claude', 'f2d')
        lock = state / 'login-locks' / 'claude-f2d.lock'
        lock.write_bytes(b'container:gone\n')
        os.chmod(lock, 0o600)
        with mock.patch.object(ls.os, 'pread', side_effect=OSError('synthetic read failure')), \
                mock.patch.object(ls.os, 'fchmod', side_effect=OSError('synthetic chmod failure')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError('synthetic note failure')):
            with self.assertRaises(ls.ReconcileNoteError):
                store.recover_container('gone')
        self.assertEqual(1, len(ls.reconciliation_steps(state)))
        refusal = lock.with_suffix('.refused')
        before = refusal.read_bytes()
        backup = self.source.create_sanitized_backup(
            self.project, file_id='f2d_refusal', expires_at_ms=now_ms() + 600_000)
        self.assertTrue(backup.is_file())
        verified = self.source.verify_sanitized_backup(self.project, file_id='f2d_refusal')
        self.assertTrue(verified['verified'])
        self.assertEqual('ok', verified['isolated_restore_integrity'])
        self.assertEqual(before, refusal.read_bytes())
        report = self.migrate()
        self.assertEqual('complete', report['state'])
        self.assertEqual('rolled_back', migration.rollback_project(self.source, self.target, self.project)['state'])
        self.assertEqual(before, refusal.read_bytes())
        os.chmod(lock, 0o600)
        os.truncate(lock, 0)
        with self.assertRaises(ls.LoginBusy):
            ls.LoginStore(state, owner_home=owner).reserve('claude', 'f2d')
        self.assertIn(str(refusal), ls.reconciliation_steps(state)[0]['step'])


if __name__ == "__main__":
    unittest.main()
