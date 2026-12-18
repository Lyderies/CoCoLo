"""CoCoLo 0.4.0 billing final gate, part named (0.8.75 split of test_billing_gate by test class, decision 423/439
precedent; tests moved verbatim): the named cases BR-16..BR-19, the service matrix, Part C (BR-21, the ledger's own
reuse path) and Part D (BR-22, the deny-record bound). The design, the interface and Parts A/B are described in
test_billing_gate.py, whose shared harness (Tap, ServiceTap, MutationsOwner, OwnerMatrixBase) these tests use.
"""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests import test_billing_rejudge as _rj

from codex_agents import account_billing_admission
from codex_agents.account_billing_admission import PROBE_COOLDOWN_MS, PROBE_REUSE_MS, ProbeAdmission, ProbeAdmissionError
from codex_agents.learning_store import DEFAULT_RETENTION_MS

from tests.test_billing_gate import (  # the shared harness, defined once
    FAVOURABLE, KEY, PAID, PLATFORM, OwnerMatrixBase,
    Tap, is_yes,
)


# ---- named cases: the requirements, one by one -----------------------------------------------------------
@PLATFORM
class BR16JudgmentRelativeComparison(OwnerMatrixBase):
    """BR-16: the publication check compares with the judgment's snapshot, not with a baseline taken after the
    first callback."""

    def test_BR16_paid_usage_added_by_the_first_callback_of_the_publication_check_is_refused(self):
        self.control('publication_check_of_a_yes')
        tap = Tap()
        tap.aim(1, self.mutation('paid usage'))
        result = self.path_publication_check_of_a_yes(tap)
        self.assertTrue(tap.fired and tap.took_effect)
        self.assertFalse(is_yes(result), result)

    def test_BR16_paid_usage_stored_with_an_earlier_stamp_by_the_first_callback_is_refused(self):
        self.control('publication_check_of_a_yes')
        tap = Tap()
        tap.aim(1, self.mutation('late paid usage'))
        result = self.path_publication_check_of_a_yes(tap)
        self.assertTrue(tap.fired and tap.took_effect)
        self.assertFalse(is_yes(result), result)

    def test_BR16_paid_usage_stored_before_the_publication_check_began_is_refused_not_taken_as_its_baseline(self):
        """Not through a callback at all: the records changed after the judgment and before the check starts."""
        self.saved_reused()
        self.clock += 1000
        original = self.reserve('saved')
        self.observe_identity()
        self.prepared(original)
        reply = self.owner.admit(original)
        judgment = self.owner.judgment_of(original)
        self.append_any(PAID)
        with self.assertRaises(ProbeAdmissionError):
            self.owner.verify_committed(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                        before_commit=lambda: True, reply=reply, history=original.history,
                                        judgment=judgment)


@PLATFORM
class BR17NoCallerCodeAfterTheGate(OwnerMatrixBase):
    """BR-17: nothing the caller supplies runs after the check that builds a yes."""

    def test_BR17_paid_usage_added_by_the_callback_after_the_commit_gives_no_permit(self):
        count = self.control('permit_of_a_new_probe')
        tap = Tap()
        tap.aim(count, self.mutation('paid usage'))  # the last callback the admit makes
        result = self.path_permit_of_a_new_probe(tap)
        self.assertTrue(tap.fired and tap.took_effect, 'the last callback was never reached')
        self.assertIsNot(ProbeAdmission, type(result), 'a permit was built although paid usage arrived in the last callback')

    def test_BR17_the_admit_of_a_new_probe_makes_no_callback_after_its_commit(self):
        """The same fact, stated on the order of events: the last callback runs before the unit is made durable."""
        tap = Tap()
        original = self.reserve('permit', before_commit=tap)
        self.prepared(original)
        tap.armed = True
        durable = []
        real = self.ledger.state.harden_database_files

        def harden():
            durable.append(tap.n)  # the unit is made durable right after this
            return real()
        with mock.patch.object(self.ledger.state, 'harden_database_files', side_effect=harden):
            self.owner.admit(original)
        tap.armed = False
        self.assertTrue(durable)
        self.assertEqual(tap.n, durable[-1], 'a callback ran after the admission was made durable')


@PLATFORM
class BR18FreshnessAtTheGate(OwnerMatrixBase):
    """BR-18: reuse age and the identity window are tested again at the gate, with the deadline still valid."""

    def repeat_with_clock_step(self, *, fresh_identity, fresh_billing, step):
        """A repeat whose cited identity (or billing) is `step`-ish inside its age when judged; the last callback
        moves the clock `step` ms on (the deadline, 60 s after the reservation, is still ahead)."""
        count = self.control('reply_of_a_repeat')
        self.saved_reused()
        self.clock += PROBE_REUSE_MS - 10_000
        if fresh_billing:
            self.store(FAVOURABLE)
        else:
            self.store(FAVOURABLE, age=PROBE_REUSE_MS - 10_000)  # inside the reuse age by 10 s
        tap = Tap()
        original = self.reserve('saved', before_commit=tap)
        if fresh_identity:
            self.observe_identity()
        self.prepared(original)
        start = self.clock
        tap.aim(count, (lambda: setattr(self, 'clock', start + step), lambda: self.clock == start + step))
        result = self.admit_armed(original, tap)
        self.assertTrue(tap.fired and tap.took_effect, 'the clock step was not made')
        self.assertLess(step, 60_000, 'the deadline must still be valid')
        return result

    def test_BR18_an_identity_that_left_its_window_while_the_callbacks_ran_gives_no_yes(self):
        result = self.repeat_with_clock_step(fresh_identity=False, fresh_billing=True, step=20_000)
        self.assertFalse(is_yes(result), result)

    def test_BR18_billing_that_left_the_reuse_age_while_the_callbacks_ran_gives_no_yes(self):
        result = self.repeat_with_clock_step(fresh_identity=True, fresh_billing=False, step=20_000)
        self.assertFalse(is_yes(result), result)

    def test_BR18_guard_the_same_repeat_without_a_clock_step_is_a_yes(self):
        result = self.repeat_with_clock_step(fresh_identity=True, fresh_billing=True, step=0)
        self.assertEqual('reused', result['probe'], result)

    def test_BR18_a_clock_stepped_back_by_a_callback_gives_no_yes(self):
        count = self.control('reply_of_a_repeat')
        self.saved_reused()
        self.clock += 1000
        tap = Tap()
        original = self.reserve('saved', before_commit=tap)
        self.observe_identity()
        self.prepared(original)
        start = self.clock
        tap.aim(count, (lambda: setattr(self, 'clock', start - 5000), lambda: self.clock == start - 5000))
        result = self.admit_armed(original, tap)
        self.assertTrue(tap.fired and tap.took_effect)
        self.assertFalse(is_yes(result), result)


@PLATFORM
class BR19EveryPositiveBoundary(OwnerMatrixBase):
    """BR-19: a yes is sealed at every boundary where it appears: admit, repeat-admit, launch, take, publish."""

    def test_BR19_a_repeat_admit_of_an_admitted_row_is_judged_again_not_returned_from_memory(self):
        original = self.reserve('permit')
        self.prepared(original)
        permit = self.owner.admit(original)
        self.assertIs(ProbeAdmission, type(permit))
        self.append_any(PAID)
        with self.assertRaises(ProbeAdmissionError):
            self.owner.admit(original)

    def test_BR19_a_repeat_admit_with_a_late_stamped_restriction_gives_no_permit(self):
        original = self.reserve('permit')
        self.prepared(original)
        self.assertIs(ProbeAdmission, type(self.owner.admit(original)))
        self.store(PAID, age=3500)
        with self.assertRaises(ProbeAdmissionError):
            self.owner.admit(original)

    def test_BR19_a_launch_after_a_changed_input_is_refused(self):
        original = self.reserve('permit')
        self.prepared(original)
        permit = self.owner.admit(original)
        self.append_any(PAID)
        with self.assertRaises(ProbeAdmissionError):
            self.owner._execution(permit, launching=True)

    def test_BR19_a_launch_after_the_identity_left_its_window_is_refused(self):
        original = self.reserve('permit')
        self.prepared(original)
        permit = self.owner.admit(original)
        self.clock -= 5000  # an identity stamped after now is no evidence of now
        with self.assertRaises(Exception):
            self.owner._execution(permit, launching=True)

    def test_BR19_the_sealed_yes_exists_and_the_publication_check_of_a_yes_returns_one(self):
        sealed = getattr(account_billing_admission, 'Yes', None)
        self.assertIsNotNone(sealed, 'there is no sealed yes type')
        self.saved_reused()
        self.clock += 1000
        original = self.reserve('saved')
        self.observe_identity()
        self.prepared(original)
        reply = self.owner.admit(original)
        judgment = self.owner.judgment_of(original)
        verdict = self.owner.verify_committed(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                              before_commit=lambda: True, reply=reply, history=original.history,
                                              judgment=judgment)
        self.assertIsInstance(verdict, sealed)

    def test_BR19_a_yes_with_no_judgment_to_gate_it_against_is_refused(self):
        self.saved_reused()
        self.clock += 1000
        original = self.reserve('saved')
        self.observe_identity()
        self.prepared(original)
        reply = self.owner.admit(original)
        with self.assertRaisesRegex(ProbeAdmissionError, 'probe_conflict'):
            self.owner.verify_committed(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                        before_commit=lambda: True, reply=reply, history=original.history)

    def test_BR19_a_denial_needs_no_judgment_to_be_published(self):
        """Guard: only a yes is gated; a refusal is still published from its committed row."""
        self.store_probe_only(PAID)
        original = self.reserve('denied')
        self.prepared(original)
        reply = self.owner.admit(original)
        self.assertEqual('denied', reply['probe'], reply)
        self.assertTrue(self.owner.verify_committed(self.fixture.project_id, 'a'*64, 'b'*64, 'denied', self.context,
                                                    before_commit=lambda: True, reply=reply))


# ======================================================================================================
# Part D: BR-22, one deny record per reason per account per window
# ======================================================================================================
@PLATFORM
class BR22OwnerDenyRecords(_rj.RejudgeOwnerBase):
    def deny_records(self, reason=None):
        rows = [json.loads(bytes(r[0])) for r in self.ledger._connection.execute(
            "SELECT content FROM records WHERE record_type='probe_admission' AND source='lifecycle'")]
        return [r for r in rows if r['decision'] == 'deny' and (reason is None or r['reason_code'] == reason)]

    def refused(self, identity):
        original = self.reserve(identity)
        self.observe_identity()
        self.prepared(original)
        return self.owner.admit(original)

    def without_attestation(self):
        self.ledger._connection.execute('DELETE FROM owner_attestations')

    def test_BR22_many_refusals_for_one_reason_and_account_store_one_record_per_window(self):
        self.without_attestation()
        for number in range(5):
            self.clock += 1  # distinct timestamps: each would be a new record without the bound
            self.assertDenied('billing_attestation_missing', self.refused(f'deny-{number}'))
        self.assertEqual(1, len(self.deny_records('billing_attestation_missing')))

    def test_BR22_every_refused_request_still_gets_its_own_named_reply(self):
        self.without_attestation()
        replies = [self.refused(f'deny-{number}') for number in range(3)]
        self.assertEqual(['billing_attestation_missing'] * 3, [r['reason_code'] for r in replies])
        self.assertEqual(['denied'] * 3, [r['probe'] for r in replies])

    def test_BR22_another_reason_or_another_account_is_its_own_record(self):
        self.without_attestation()
        self.assertDenied('billing_attestation_missing', self.refused('first'))
        self.fixture.attest('claude', self.identity['account_fingerprint'])
        self.store(PAID)
        self.assertDenied('paid_usage_usable', self.refused('second'))
        self.assertDenied('paid_usage_usable', self.refused('third'))
        self.assertEqual(['billing_attestation_missing', 'paid_usage_usable'],
                         sorted(r['reason_code'] for r in self.deny_records()))

    def test_BR22_a_new_window_stores_a_new_record(self):
        self.without_attestation()
        self.assertDenied('billing_attestation_missing', self.refused('first'))
        self.clock += PROBE_COOLDOWN_MS + 1
        self.assertDenied('billing_attestation_missing', self.refused('second'))
        self.assertEqual(2, len(self.deny_records('billing_attestation_missing')))

    def test_BR22_a_repeat_refused_for_an_api_key_stores_one_record_per_window(self):
        self.saved_reused()
        for number in range(4):
            self.clock += 1
            with mock.patch.dict(os.environ, KEY):
                self.assertDenied('provider_api_key_present', self.repeat())
        self.assertEqual(1, len(self.deny_records('provider_api_key_present')))

    def test_BR22_stored_records_keep_the_ordinary_retention(self):
        self.without_attestation()
        self.refused('first')
        rows = self.ledger._connection.execute(
            "SELECT observed_at_ms,expires_at_ms FROM records WHERE record_type='probe_admission'").fetchall()
        self.assertTrue(rows)
        for observed, expires in rows:
            self.assertEqual(observed + DEFAULT_RETENTION_MS, expires)

    def test_BR22_a_refusal_never_costs_the_probe_cooldown_or_a_pass(self):
        """Guard: only denial records are bounded; a pass admission is always stored."""
        self.without_attestation()
        self.refused('first')
        self.fixture.attest('claude', self.identity['account_fingerprint'])
        original = self.reserve('permit')
        self.observe_identity()
        self.prepared(original)
        self.assertIs(ProbeAdmission, type(self.owner.admit(original)))
        self.assertEqual(1, self.passes())




if __name__ == '__main__':
    unittest.main()
