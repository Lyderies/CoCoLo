"""CoCoLo 0.4.0 billing safety: BR-1..BR-14 (owner decisions 43 and 44, tests before code). (part b)

Part of the 0.8.75 split of test_billing_rejudge.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_billing_rejudge.py; this module runs only the tests defined here.
"""
import json
import os
import unittest
from unittest import mock

import tests.support  # noqa: F401

from codex_agents.account_billing_admission import PROBE_REUSE_MS, ProbeAdmission
from codex_agents.admission_inputs import AdmissionInputPolicy

from tests.test_billing_rejudge import (
    EXHAUSTED,
    FAVOURABLE,
    KEY,
    PAID,
    RejudgeOwnerBase,
)


class BR1FreshJudgmentOfEveryInput(RejudgeOwnerBase):
    """BR-1: every 'yes' is a fresh judgment of ALL current inputs; each input changed alone decides."""

    def after_saved_answer(self):
        answer = self.saved_reused()
        self.clock += 1000
        return answer

    def test_BR1_an_unchanged_repeat_is_judged_again_not_read_from_storage(self):
        saved = self.after_saved_answer()
        capture = self.spy_capture()
        again = self.repeat()
        self.assertEqual(('reused', True), (again['probe'], again.get('known')), again)
        self.assertEqual(saved['records'], again['records'])
        self.assertEqual(1, capture.call_count, 'a repeat of a yes must start a fresh judgment (signature work)')

    def test_BR1_known_reply_never_returns_a_stored_yes(self):
        self.after_saved_answer()
        got = self.owner.known_reply(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                     before_commit=lambda: True)
        self.assertIsNone(got, 'a committed yes is judged again; it is never served from storage')

    def test_BR1_paid_or_overage_usage_after_the_saved_answer_refuses(self):
        self.after_saved_answer()
        self.store(PAID)
        self.assertDenied('paid_usage_usable', self.repeat())

    def test_BR1_headroom_exhausted_after_the_saved_answer_refuses(self):
        self.after_saved_answer()
        self.store(EXHAUSTED)
        self.assertDenied('provider_exhausted', self.repeat())

    def test_BR1_a_subscription_that_is_gone_refuses(self):
        self.after_saved_answer()
        self.assertDenied('claude_subscription_missing', self.repeat(identity_changes={'subscriptionType': 'free'}))

    def test_BR1_a_different_account_without_attestation_refuses(self):
        self.after_saved_answer()
        answer = self.repeat(identity_changes={'email': 'other@example.invalid', 'orgId': 'org-other'})
        self.assertDenied('billing_attestation_missing', answer)

    def test_BR1_a_missing_attestation_refuses(self):
        self.after_saved_answer()
        with self.ledger._lock, self.ledger._connection:
            self.ledger._connection.execute('DELETE FROM owner_attestations')
        self.assertDenied('billing_attestation_missing', self.repeat())

    def test_BR1_a_changed_policy_version_range_refuses(self):
        self.after_saved_answer()
        with mock.patch.object(self.views, '_claim_policy', return_value=AdmissionInputPolicy('999.0.0', '1000.0.0', None)):
            self.assertDenied('client_version_unreviewed', self.repeat())

    def test_BR1_a_changed_signer_never_answers_yes(self):
        self.after_saved_answer()
        with mock.patch.object(self.ledger, '_current_signer_bytes', return_value=b'x'*32):
            answer = self.repeat()
        self.assertNotIn(answer['probe'], {'reused', 'completed', 'would_launch'}, answer)

    def test_BR1_a_provider_api_key_after_the_saved_answer_refuses(self):
        self.after_saved_answer()
        with mock.patch.dict(os.environ, KEY):
            self.assertDenied('provider_api_key_present', self.repeat())

    def test_BR1_a_completed_runs_repeat_is_judged_again_too(self):
        self.completed_success()
        capture = self.spy_capture()
        again = self.repeat()
        self.assertEqual(('completed', True), (again['probe'], again.get('known')), again)
        self.assertEqual(1, capture.call_count)


class BR3ClockTrouble(RejudgeOwnerBase):
    """BR-3: clock trouble never makes old evidence fresh."""

    def saved_at(self, age):
        """A saved yes whose cited billing is `age` ms old at the moment of the repeat."""
        self.saved_reused()
        cited = self.clock - 2000
        self.clock = cited + age
        return cited

    def test_BR3_one_millisecond_inside_the_reuse_age_still_reuses(self):
        self.saved_at(PROBE_REUSE_MS-1)
        again = self.repeat()
        self.assertEqual(('reused', True), (again['probe'], again.get('known')), again)

    def test_BR3_exactly_the_reuse_age_needs_a_new_probe_so_the_repeat_is_refused_as_stale(self):
        self.saved_at(PROBE_REUSE_MS)
        before = self.effects()
        self.assertDenied('probe_replay_stale', self.repeat())
        self.assertEqual(before, self.effects())

    def test_BR3_expired_cited_records_refuse_with_a_named_reason_not_a_generic_failure(self):
        self.saved_reused()
        self.clock += 1000
        with self.ledger._lock, self.ledger._connection:
            self.ledger._connection.execute("UPDATE records SET expires_at_ms=? WHERE record_type='provider_billing'",
                                            (self.clock-1,))
        answer = self.repeat()
        self.assertDenied('probe_replay_stale', answer)

    def test_BR3_a_backward_clock_step_never_answers_yes(self):
        self.saved_reused()
        self.clock -= 5000  # before the cited readings
        before = self.effects()
        answer = self.repeat()
        # the cited readings are now in the future: they are not evidence, passing would need a new probe
        self.assertDenied('probe_replay_stale', answer)
        self.assertEqual(before, self.effects())

    def test_BR3_a_future_observation_is_never_reused_as_fresh_evidence(self):
        """Mutation-guard: a reading stamped after now is not evidence of now."""
        self.store(FAVOURABLE, age=-10_000)
        original = self.reserve('future')
        self.prepared(original)
        answer = self.owner.admit(original)
        self.assertIsNot(type(answer), dict, answer)  # not reused; a fresh probe (conservative) is admitted

    def test_BR3_a_future_observation_cited_by_a_saved_answer_does_not_stay_a_yes(self):
        self.saved_reused()
        self.clock += 1000
        with self.ledger._lock, self.ledger._connection:
            self.ledger._connection.execute("UPDATE records SET observed_at_ms=observed_at_ms+100000 "
                                            "WHERE record_type='provider_billing'")
        self.assertDenied('probe_replay_stale', self.repeat())


class BR2LateAndEqualRestrictions(RejudgeOwnerBase):
    """BR-2: a restricting record counts when stored late, even with an earlier or equal time."""

    def test_BR2_paid_usage_stored_later_with_an_earlier_stamp_refuses_every_repeat(self):
        self.saved_reused()
        self.clock += 1000
        self.store(PAID, age=3500)  # observed before the cited records (clock-1000-3500 < clock-2000)
        for _ in range(2):  # a stated end: two repeats
            self.assertDenied('paid_usage_usable', self.repeat())

    def test_BR2_paid_usage_stored_later_with_an_equal_stamp_refuses_every_repeat(self):
        self.saved_reused()
        cited = self.clock - 2000
        self.clock += 1000
        self.store(PAID, age=self.clock - cited)  # observed exactly when the cited records were
        for _ in range(2):
            self.assertDenied('paid_usage_usable', self.repeat())

    def test_BR2_the_duplicate_request_path_never_answers_yes_after_a_late_restriction(self):
        self.saved_reused()
        self.clock += 1000
        self.store(PAID, age=3500)
        got = self.owner.known_reply(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                     before_commit=lambda: True)
        self.assertTrue(got is None or got['probe'] != 'reused', got)
        self.assertDenied('paid_usage_usable', self.repeat())

    def test_BR2_old_evidence_stored_late_is_not_made_fresh_by_its_storage_time(self):
        """Mutation-guard (restamping): a reading 10 minutes old, stored just now, is not reusable."""
        self.store(FAVOURABLE, age=2*PROBE_REUSE_MS)
        original = self.reserve('stored-late')
        self.prepared(original)
        answer = self.owner.admit(original)
        self.assertIs(type(answer), ProbeAdmission, 'a stale reading must not be reused: it needs a new probe')


class BR2LateRunRecords(RejudgeOwnerBase):
    """M4: BR-2's late restrictions as run records (the insertion-order branch only handles records with a
    run_id); added next to the originals, which stay as they are."""

    def test_BR2_a_run_record_with_paid_usage_stored_late_with_an_earlier_stamp_refuses_every_repeat(self):
        self.saved_reused()
        self.clock += 1000
        self.store(PAID, age=3500, run_id='run-late-1')
        for _ in range(2):
            self.assertNotIn(self.repeat()['probe'], self.YES)

    def test_BR2_a_run_record_with_exhausted_headroom_stored_late_with_an_earlier_stamp_refuses_every_repeat(self):
        self.saved_reused()
        self.clock += 1000
        self.store(EXHAUSTED, age=3500, run_id='run-late-2')
        for _ in range(2):
            self.assertNotIn(self.repeat()['probe'], self.YES)


class BR4UnrelatedFavourableRecords(RejudgeOwnerBase):
    """BR-4: unrelated favourable records never cause a false refusal."""

    def test_BR4_a_favourable_run_record_after_the_saved_answer_changes_nothing(self):
        saved = self.saved_reused()
        self.clock += 1000
        self.store(FAVOURABLE, age=0, run_id='run-finished-1')
        again = self.repeat()
        self.assertEqual(('reused', True), (again['probe'], again.get('known')), again)
        self.assertEqual(saved['records'], again['records'])

    def test_BR4_favourable_probe_records_at_the_cited_time_and_later_change_nothing(self):
        self.saved_reused()
        cited = self.clock - 2000
        self.clock += 1000
        for stamp in (cited, self.clock):  # equal to, and after, the cited readings; a stated end: two
            self.store({**FAVOURABLE, 'utilization': .3}, age=self.clock - stamp)
        again = self.repeat()
        self.assertEqual(('reused', True), (again['probe'], again.get('known')), again)


class IdentityAgeOnARepeat(RejudgeOwnerBase):
    """M-identity (BR-1): the job takes an identity observation for every generation, a repeat's too (the
    local client's `auth status --json` and `--version`: no model call, nothing spent; proved end to end in
    RejudgeDeliveryTests). The owner measures a reading's age against the judgment's time, not the
    reservation's: a reading that was inside the reuse age when the repeat began, but is not when it is
    judged, is no evidence of the login at that time."""

    def test_identity_age_is_measured_at_judgment_time_not_at_reservation_time(self):
        self.saved_reused()
        self.clock += PROBE_REUSE_MS - 10_000
        self.store(FAVOURABLE)  # fresh billing; the identity is the old one, 10 s inside the reuse age
        out = self.reserve('saved')
        self.clock += 20_000  # judged later than reserved: the reading is now 10 s past the reuse age
        self.prepared(out)
        before = self.effects()
        self.assertDenied('probe_replay_stale', self.owner.admit(out))
        self.assertEqual(before, self.effects())


class BR9CompletedHistoryVersusReadyNow(RejudgeOwnerBase):
    """BR-9: 'this run completed' (history) and 'ready now' (current) stay separate."""

    def test_BR9_a_restriction_after_a_completed_run_refuses_readiness_and_keeps_the_history(self):
        self.completed_success()
        history = self.rows()[0]['references_json']
        self.clock += 1000
        self.store(PAID)
        self.assertDenied('paid_usage_usable', self.repeat())
        self.assertEqual(history, self.rows()[0]['references_json'], 'the completed run history was overwritten')
        self.assertEqual('completed', json.loads(history)['probe'])


if __name__ == "__main__":
    unittest.main()
