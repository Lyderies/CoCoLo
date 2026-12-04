"""Part 2 of the 0.8.76 split of test_admission_history_growth.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_admission_history_growth.py."""

import tests.support  # noqa: F401
from codex_agents.admission_inputs import AdmissionCaptureError
from tests.test_admission_history_growth import AdmissionHistoryGrowthTests as _HomeAdmissionHistoryGrowthTests  # noqa: E402
from tests.test_admission_history_growth import AdmissionCaptureLimitTests as _HomeAdmissionCaptureLimitTests  # noqa: E402
from tests.test_admission_history_growth import (  # noqa: E402
    DAY_MS,
)


class AdmissionHistoryGrowthTests(_HomeAdmissionHistoryGrowthTests):
    def test_an_open_succeeds_with_much_more_old_history_than_one_capture_holds(self):
        # Two days old: past every freshness and evidence horizon, well within record retention.
        self.copies("provider_billing", 400, age_ms=2 * DAY_MS)
        self.copies("provider_headroom", 400, age_ms=2 * DAY_MS)
        self.copies("provider_identity", 400, age_ms=2 * DAY_MS)
        self.assertIsNone(self.outcome(self.open.pump(self.open.submit())))

    def test_paid_usage_from_the_last_day_still_denies_among_old_history(self):
        def paid(record, now):
            record["paid_usage_usable"] = True
        self.copies("provider_billing", 600, age_ms=2 * DAY_MS)
        self.copies("provider_billing", 1, age_ms=DAY_MS - 60_000, change=paid)
        self.assertEqual("paid_usage_usable", self.outcome(self.open.pump(self.open.submit())))

    def test_the_first_passing_claude_decision_of_each_account_is_kept_at_any_age(self):
        def claude_pass(record, now):
            record.update(provider="claude", decision="pass", account_fingerprint="c" * 64)
        self.copies("admission_decision", 1, age_ms=30 * DAY_MS, change=claude_pass)
        first = self.oldest("admission_decision")
        self.copies("admission_decision", 1, age_ms=20 * DAY_MS, change=claude_pass)
        second = self.ledger._connection.execute(
            "SELECT record_id FROM records WHERE record_type='admission_decision' AND observed_at_ms<? "
            "ORDER BY observed_at_ms DESC LIMIT 1", (self.ledger._clock_ms() - 19 * DAY_MS,)).fetchone()[0]
        kept, _ = self.captured()
        self.assertIn(first, kept)
        self.assertNotIn(second, kept)

    def test_a_recapture_with_a_clock_earlier_than_its_anchor_is_refused(self):
        _, snapshot = self.captured()
        with self.assertRaisesRegex(AdmissionCaptureError, "^admission_capture_unavailable$"):
            self.captured(anchor_ms=snapshot.captured_at_ms + 60_000)
        again, later = self.captured(anchor_ms=snapshot.anchor_ms)
        self.assertEqual(snapshot.anchor_ms, later.anchor_ms)

    def test_history_keeps_growing_and_every_open_still_fits(self):
        for _ in range(3):
            self.copies("provider_billing", 300, age_ms=3 * DAY_MS + _ * DAY_MS)
            self.copies("provider_headroom", 300, age_ms=3 * DAY_MS + _ * DAY_MS)
            kept, _snapshot = self.captured()
            self.assertLess(len(kept), 64)
        self.assertIsNone(self.outcome(self.open.pump(self.open.submit())))

    def test_a_launch_claimed_long_after_its_open_still_finds_its_admission(self):
        # Within the open's observation window, but later than the identity it cited (30
        # minutes) and than the run cap's window (5 hours) the capture keeps for opens.
        for delay_ms in (45 * 60 * 1000, 5 * 60 * 60 * 1000 + 60_000):
            with self.subTest(delay_ms=delay_ms):
                if delay_ms > 45 * 60 * 1000:
                    self.setUp()
                self.assertEqual("claimed", self.late_claim(delay_ms)["state"])


class AdmissionCaptureLimitTests(_HomeAdmissionCaptureLimitTests):
    def test_C1_a_claim_one_record_past_the_limit_is_refused_and_claims_nothing(self):
        # Real growth, not an injected refusal: the open succeeded (the hook runs only after it),
        # and the claim's own capture is one record past 2 MiB.
        from codex_agents.account_api import AccountError
        counts = ("SELECT (SELECT COUNT(*) FROM launch_claims WHERE kind='claimed'),"
                  "(SELECT COUNT(*) FROM active_run_capacity)")
        seen = {}

        def past_the_limit(opened):
            index = self.fill_to_the_limit(self.anchor(opened), start=10_000)
            self.add(1, start=index)
            seen["before"] = tuple(self.ledger._connection.execute(counts).fetchone())
        with self.assertRaisesRegex(AccountError, "^admission_capture_limit$"):
            self.late_claim(60_000, past_the_limit)
        self.assertIn("before", seen)
        self.assertEqual(seen["before"], tuple(self.ledger._connection.execute(counts).fetchone()))

    def test_C1_a_restriction_in_force_still_denies_at_the_limit(self):
        def exhausted(record, now):
            record["windows"] = [{"resets_at": now + 60 * 60 * 1000, "scope": None, "used_percent": 100.0,
                                  "window_minutes": 10080}]
        index = self.add(1, start=50_000, change=exhausted)
        self.fill_to_the_limit(start=index)
        self.assertEqual("provider_exhausted", self.outcome(self.open.pump(self.open.submit())))


for _name in dir(_HomeAdmissionHistoryGrowthTests):  # every other test of AdmissionHistoryGrowthTests runs in test_admission_history_growth
    if _name.startswith("test") and _name not in vars(AdmissionHistoryGrowthTests):
        setattr(AdmissionHistoryGrowthTests, _name, None)
del _HomeAdmissionHistoryGrowthTests
for _name in dir(_HomeAdmissionCaptureLimitTests):  # every other test of AdmissionCaptureLimitTests runs in test_admission_history_growth
    if _name.startswith("test") and _name not in vars(AdmissionCaptureLimitTests):
        setattr(AdmissionCaptureLimitTests, _name, None)
del _HomeAdmissionCaptureLimitTests
