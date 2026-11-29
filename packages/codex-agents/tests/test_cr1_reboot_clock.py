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
    def test_CR_1_a_ledger_with_no_boot_record_is_read_and_records_the_boot_without_releasing(self):
        """Upgrade: a ledger written before CR-1 has slots and no boot record; the first look records the boot
        and frees nothing (the earlier slots keep today's inference)."""
        self.case.claim()  # claimed with the real boot identity, as an older ledger would hold it
        self.ledger._connection.execute("DELETE FROM additive_migrations WHERE feature_key LIKE 'capacity_boot_v1:%'")
        row = self.rows()[0]
        with self.booted("boot-bbbbbbbb"):
            self.assertTrue(self.counted(row["account_fingerprint"], row["deadline_at_ms"] - 1,
                                         row["clock_reference_ns"] + 1))
        self.assertIsNone(self.rows()[0]["released_at_ms"])
        self.assertEqual(["capacity_boot_v1:boot-bbbbbbbb"], [r[0] for r in self.ledger._connection.execute(
            "SELECT feature_key FROM additive_migrations WHERE feature_key LIKE 'capacity_boot_v1:%'")])


if __name__ == "__main__":
    unittest.main()
