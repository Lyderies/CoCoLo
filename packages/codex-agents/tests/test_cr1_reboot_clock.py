"""CR-1: a crashed run's capacity never counts again once uptime after a reboot passes its old clock reading.

The clock reading of a claim (monotonic uptime) means something only inside the boot it was taken in. The
ledger records the boot it last saw (machine-local, never in a backup); when the boot changes, every run slot
claimed under the earlier boot is released `crashed` once, with both boots written in its evidence, so no
later uptime can make it count again. An unreadable boot identity keeps today's inference (monotonic below the
reading means a reboot).
"""
from __future__ import annotations

import json
import unittest
from unittest import mock

from test_framework import requirements
from codex_agents import learning_store
from codex_agents.sql_read_budget import SQLReadLimits
from codex_agents.active_run_capacity import ActiveRunLimits
from codex_agents.account_claim_contracts import ClaimError
from codex_agents.learning_store import LearningLedger
import tests.test_active_run_capacity as capacity_fixtures


class RebootClockTests(unittest.TestCase):
    def setUp(self):
        # The capacity fixture is used, not inherited, so its own tests are not run again here.
        self.base = capacity_fixtures.ActiveRunCapacityTests("rows")
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.case, self.ledger, self.rows = self.base.case, self.base.ledger, self.base.rows

    def booted(self, name):
        return mock.patch.object(LearningLedger, "_boot_identity", staticmethod(lambda: name))

    def counted(self, account, now, monotonic):
        with mock.patch.object(learning_store, "INSTALLED_ACTIVE_RUN_LIMITS", ActiveRunLimits(1, 1)), \
                mock.patch.object(self.ledger, "_clock_ms", return_value=now), \
                mock.patch.object(self.ledger, "_capacity_clock_reference", return_value=monotonic), \
                self.ledger._account_transaction():
            self.ledger._note_boot_locked(now, monotonic)  # admission reconciles the boot first
            try:
                self.ledger._check_active_capacity_locked("codex", account)
            except ClaimError:
                return True
            return False

    def release_row(self):
        return self.ledger._connection.execute(
            "SELECT state,release_kind,evidence FROM run_holds WHERE kind='run_slot'").fetchone()

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_a_slot_after_a_reboot_never_counts_again_as_uptime_passes_its_old_reading(self):
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
        row = self.rows()[0]
        account = row["account_fingerprint"]
        now = row["deadline_at_ms"] + learning_store.CRASHED_CLAIM_GRACE_MS + 1  # wall past deadline and grace
        with self.booted("boot-bbbbbbbb"):  # a new boot
            self.assertFalse(self.counted(account, now, row["clock_reference_ns"] - 1))  # uptime restarted low
            # uptime has grown past the old reading, still short of the old deadline plus grace
            self.assertFalse(self.counted(account, now, row["clock_reference_ns"] + 1))
            self.assertFalse(self.counted(account, now, row["execution_deadline_ns"] - 1))

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_the_release_is_written_once_with_both_boots_and_both_clock_readings(self):
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
        row = self.rows()[0]
        account = row["account_fingerprint"]
        now = row["deadline_at_ms"] + learning_store.CRASHED_CLAIM_GRACE_MS + 1
        with self.booted("boot-bbbbbbbb"):
            self.counted(account, now, row["clock_reference_ns"] + 1)
            first = tuple(self.release_row())
            self.counted(account, now, row["clock_reference_ns"] + 5)
        self.assertEqual(first, tuple(self.release_row()))
        state, kind, evidence = first
        self.assertEqual(("released", "crashed"), (state, kind))
        proof = json.loads(evidence)["proof"]
        self.assertEqual({"boot_changed": {"from": "boot-aaaaaaaa", "to": "boot-bbbbbbbb"},
                          "claim_clock_reference_ns": row["clock_reference_ns"]}, proof)
        self.assertEqual(row["clock_reference_ns"] + 1, json.loads(evidence)["observed_monotonic_ns"])

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_a_slot_of_the_same_boot_is_never_freed_by_a_boot_check(self):
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
            row = self.rows()[0]
            live = row["deadline_at_ms"] - 1
            self.assertTrue(self.counted(row["account_fingerprint"], live, row["clock_reference_ns"] + 1))
            self.assertIsNone(self.rows()[0]["released_at_ms"])

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_an_unreadable_boot_keeps_the_uptime_inference(self):
        with self.booted(None):
            self.case.claim()
            row = self.rows()[0]
            account = row["account_fingerprint"]
            now = row["deadline_at_ms"] + learning_store.CRASHED_CLAIM_GRACE_MS + 1
            self.assertFalse(self.counted(account, now, row["clock_reference_ns"] - 1))  # below the reading: rebooted
            self.assertIsNone(self.rows()[0]["released_at_ms"])  # inferred only, nothing written
            self.assertTrue(self.counted(account, row["deadline_at_ms"] - 1, row["clock_reference_ns"] + 1))

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_a_claim_with_no_boot_recorded_is_never_released_by_the_boot_rule(self):
        """Upgrade: a slot written before CR-1 (or on a restore) has no boot recorded, so it is unknown and keeps
        the older inference whatever boot is now seen."""
        self.case.claim()  # claimed with the real boot identity, as an older ledger would hold it
        self.ledger._connection.execute("DELETE FROM additive_migrations WHERE feature_key LIKE 'capacity_claim_boot_v1:%'")
        row = self.rows()[0]
        with self.booted("boot-bbbbbbbb"):
            self.assertTrue(self.counted(row["account_fingerprint"], row["deadline_at_ms"] - 1,
                                         row["clock_reference_ns"] + 1))
        self.assertIsNone(self.rows()[0]["released_at_ms"])

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_a_live_run_claimed_while_the_boot_was_unreadable_is_never_freed_when_it_reads_again(self):
        """Review HIGH: boot A, reboot to B, B's boot unreadable while B's run is admitted, then readable: only
        the claim recorded under A is released; B's live run (boot unknown) is not."""
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
        old = self.rows()[0]
        with self.booted(None):
            project, launch = self.base.new_attempt()
            self.assertEqual("claimed", self.base.claim((project, launch), "unreadable")["state"])
        with self.booted("boot-bbbbbbbb"), self.ledger._account_transaction():
            self.assertEqual(1, self.ledger._note_boot_locked(old["claimed_at_ms"], old["clock_reference_ns"] + 1))
        released = {r["handle_digest"]: r["released_at_ms"] is not None for r in self.rows()}
        self.assertEqual([True, False], sorted(released.values(), reverse=True))
        self.assertTrue(released[old["handle_digest"]])

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_the_capacity_check_inside_the_read_only_scope_writes_nothing(self):
        """Review MED: admission runs the check inside a SELECT-only scope; a boot change seen there must not
        make it write (the scope refuses writes). The boot is reconciled before the scope is entered."""
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
        row = self.rows()[0]
        with self.booted("boot-bbbbbbbb"), self.ledger._account_transaction():
            self.ledger._connection.transaction_read_call(
                SQLReadLimits(100_000, 1000, 2 * 1_048_576),
                lambda: self.ledger._check_active_capacity_locked("codex", row["account_fingerprint"]))

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_a_reused_project_and_handle_never_inherits_the_old_claims_boot(self):
        """Confirm HIGH: a claim released while the boot was unreadable, then its project and handle reused by a live
        claim made while the boot was still unreadable, is unknown: a later readable boot does not release it."""
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
        old = self.rows()[0]
        with self.booted(None), self.ledger._account_transaction():
            self.assertTrue(self.ledger._release_slot_locked(old["project_id"], old["handle_digest"], "crashed", 1, 1))
        with self.booted(None), self.ledger._account_transaction():  # the row goes (retention); the handle is reused
            self.ledger._connection.execute("DELETE FROM active_run_capacity")
            self.ledger._reserve_active_capacity_locked(
                old["project_id"], old["handle_digest"], old["run_id"], old["bridge_run_id"], old["provider"],
                old["account_fingerprint"], learning_store.INSTALLED_ACTIVE_RUN_LIMITS, old["claimed_at_ms"],
                old["deadline_at_ms"], old["clock_reference_ns"])
        with self.booted("boot-bbbbbbbb"), self.ledger._account_transaction():
            self.assertEqual(0, self.ledger._note_boot_locked(old["claimed_at_ms"], old["clock_reference_ns"] + 1))
        self.assertIsNone(self.rows()[0]["released_at_ms"])

    @requirements('CR-1', why_not_scenario='Each boot case (reboot, same boot, unreadable boot, no record) is separate evidence; one campaign would hide which rule failed.')
    def test_CR_1_an_admission_after_a_reboot_is_accepted_and_frees_the_old_boots_slot(self):
        """Review MED: the boot is reconciled outside the admission's read-only scope, so a valid claim is not
        refused for the write."""
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
        old = self.rows()[0]
        with self.booted("boot-bbbbbbbb"):
            project, launch = self.base.new_attempt()
            self.assertEqual("claimed", self.base.claim((project, launch), "after-reboot")["state"])
        by = {r["handle_digest"]: r for r in self.rows()}
        self.assertIsNotNone(by[old["handle_digest"]]["released_at_ms"])
        self.assertEqual(2, len(by))

    # CR-1 readers (owner decision 670, proposal in docs/requirements/s47/assertions.md): the read-only readers
    # that release nothing are bound to the boot too, so uptime passing the old reading cannot count a slot again.
    def claimed_under(self, boot):
        with self.booted(boot):
            self.case.claim()
        return self.rows()[0]

    @requirements('CR-1', why_not_scenario='Each reader is separate evidence; one campaign would hide which reader failed.')
    def test_CR_1_machine_idle_does_not_count_a_slot_of_an_earlier_boot_past_its_day(self):
        row = self.claimed_under("boot-aaaaaaaa")
        later = (row["deadline_at_ms"] + learning_store.LEGACY_RUN_MAX_MS + learning_store.CRASHED_CLAIM_GRACE_MS + 1)
        mono = row["clock_reference_ns"] + 1  # uptime has passed the old reading: the clocks alone say "still counted"
        for boot, counted in (("boot-aaaaaaaa", True), ("boot-bbbbbbbb", False), (None, True)):
            with self.subTest(boot=boot), self.booted(boot), \
                    mock.patch.object(learning_store.time, "time_ns", return_value=later * 1_000_000), \
                    mock.patch.object(learning_store.time, "monotonic_ns", return_value=mono):
                self.assertEqual(counted, row["project_id"] in self.ledger.machine_idle()["run_slots"])

    @requirements('CR-1', why_not_scenario='Each reader is separate evidence; one campaign would hide which reader failed.')
    def test_CR_1_account_slot_health_does_not_hold_a_slot_of_an_earlier_boot(self):
        row = self.claimed_under("boot-aaaaaaaa")
        wall = (row["deadline_at_ms"] + 1) * 1_000_000
        mono = row["execution_deadline_ns"] + 1  # past its deadline on both clocks, inside the grace: held, past deadline
        for boot, past in (("boot-aaaaaaaa", 1), ("boot-bbbbbbbb", 0), (None, 1)):
            with self.subTest(boot=boot), self.booted(boot), \
                    mock.patch.object(learning_store.time, "time_ns", return_value=wall), \
                    mock.patch.object(learning_store.time, "monotonic_ns", return_value=mono):
                self.assertEqual(past, self.ledger.account_slot_health(row["project_id"])["runs_past_deadline"])

    @requirements('CR-1', why_not_scenario='Each reader is separate evidence; one campaign would hide which reader failed.')
    def test_CR_1_the_account_holds_status_counts_a_slot_of_an_earlier_boot_as_due(self):
        row = self.claimed_under("boot-aaaaaaaa")
        for boot, due in (("boot-aaaaaaaa", 0), ("boot-bbbbbbbb", 1), (None, 0)):
            with self.subTest(boot=boot), self.booted(boot), \
                    mock.patch.object(self.ledger, "_clock_ms", return_value=row["claimed_at_ms"] + 1), \
                    mock.patch.object(self.ledger, "_capacity_clock_reference",
                                      return_value=row["clock_reference_ns"] + 1):
                status = self.ledger.account_holds_status(row["project_id"])
                self.assertEqual((1, due), (status["run_slot"]["held"], status["run_slot"]["past_due"]))

    @requirements('CR-1', why_not_scenario='Each reader is separate evidence; one campaign would hide which reader failed.')
    def test_CR_1_a_slot_released_for_a_boot_change_never_counts_again_in_machine_idle(self):
        """Review P8 HIGH: the release must not erase the boot evidence, or the old clock inference counts it again."""
        row = self.claimed_under("boot-aaaaaaaa")
        later = (row["deadline_at_ms"] + learning_store.LEGACY_RUN_MAX_MS + learning_store.CRASHED_CLAIM_GRACE_MS + 1)
        mono = row["clock_reference_ns"] + 1
        with self.booted("boot-bbbbbbbb"):
            with self.ledger._account_transaction():
                self.assertEqual(1, self.ledger._note_boot_locked(row["claimed_at_ms"], mono))  # released as crashed
            with mock.patch.object(learning_store.time, "time_ns", return_value=later * 1_000_000), \
                    mock.patch.object(learning_store.time, "monotonic_ns", return_value=mono):
                self.assertNotIn(row["project_id"], self.ledger.machine_idle()["run_slots"])  # after the release
                # and after a later reconcile (a restart of the service notes the boot again)
                with self.ledger._account_transaction():
                    self.assertEqual(0, self.ledger._note_boot_locked(later, mono))
                self.assertNotIn(row["project_id"], self.ledger.machine_idle()["run_slots"])

    @requirements('CR-1', why_not_scenario='Query-count evidence for one function; one campaign would hide it.')
    def test_CR_1_reconciliation_work_does_not_scale_with_released_claims(self):
        """Review P8 round 2 MED: the boot reconcile (run by every admission) looks only at unreleased claims; released
        claims' boot keys are kept for the readers but cost it nothing. Counted in statements, not timed."""
        def statements():
            seen = []
            self.ledger._connection.set_trace_callback(seen.append)
            try:
                with self.booted("boot-aaaaaaaa"), self.ledger._account_transaction():
                    self.ledger._note_boot_locked(1, 1)
            finally:
                self.ledger._connection.set_trace_callback(None)
            return len(seen)
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
        row = self.rows()[0]
        few = statements()
        for n in range(8):  # released claims, each with its kept boot key
            with self.booted("boot-aaaaaaaa"):
                project, launch = self.base.new_attempt()
                self.base.claim((project, launch), "released-%d" % n)
                with self.ledger._account_transaction():
                    for other in self.rows():
                        if other["handle_digest"] != row["handle_digest"] and other["released_at_ms"] is None:
                            self.ledger._release_slot_locked(other["project_id"], other["handle_digest"], "crashed", 1, 1)
        keys = self.ledger._connection.execute(
            "SELECT COUNT(*) FROM additive_migrations WHERE feature_key LIKE 'capacity_claim_boot_v1:%'").fetchone()[0]
        self.assertEqual(9, keys)  # the released claims' evidence is kept
        self.assertEqual(few, statements())  # and reconciling does no work per released claim

    @requirements('CR-1', why_not_scenario='Pruning evidence for one deletion path; one campaign would hide it.')
    def test_CR_1_a_deleted_projects_boot_keys_go_with_its_capacity_rows(self):
        with self.booted("boot-aaaaaaaa"):
            self.case.claim()
        row = self.rows()[0]
        with self.ledger._account_transaction():
            self.ledger._release_slot_locked(row["project_id"], row["handle_digest"], "crashed", 1, 1)
            self.ledger._forget_project_capacity_locked(row["project_id"])
        self.assertEqual(0, self.ledger._connection.execute(
            "SELECT COUNT(*) FROM additive_migrations WHERE feature_key LIKE 'capacity_claim_boot_v1:%'").fetchone()[0])
        self.assertEqual(0, self.ledger._connection.execute("SELECT COUNT(*) FROM active_run_capacity").fetchone()[0])


if __name__ == "__main__":
    unittest.main()
