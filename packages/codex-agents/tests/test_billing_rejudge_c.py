"""CoCoLo 0.4.0 billing safety: BR-1..BR-14 (owner decisions 43 and 44, tests before code). (part c)

Part of the 0.8.75 split of test_billing_rejudge.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_billing_rejudge.py; this module runs only the tests defined here.
"""
import threading
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401

from codex_agents import account_billing_admission
from codex_agents.account_billing_admission import PROBE_REUSE_MS, ProbeAdmission, ProbeAdmissionError
from codex_agents.admission_inputs import AdmissionInputPolicy
from codex_agents.learning_contracts import canonical_json
from codex_agents.providers import claude_rate_limit_records
from codex_agents.sql_read_budget import SQLReadError, SQLReadLimits

from tests.test_billing_rejudge import (
    FAVOURABLE,
    PAID,
    RejudgeOwnerBase,
)


# ------------------------------------------------------------------------------------------------------
# Owner decision 47: ONE more round, tests first (review billing-reuse-r4: H1, H3, identity, M1-M3, M4).

class H3NoUncheckedCallbackAfterTheFinalComparison(RejudgeOwnerBase):
    """BR-7/BR-8 (H3): whatever the LAST authorization callback of a judgment changes is checked after it,
    never answered over. The change is made by the last callback the owner makes, found by a dry run."""

    def admit_repeat(self, change, fire_at):
        """A repeat's admit; the `fire_at`-th authorization callback made inside it runs `change`."""
        state = {'inside': False, 'n': 0, 'fired': False}

        def callback():
            if state['inside']:
                state['n'] += 1
                if state['n'] == fire_at:
                    state['fired'] = True
                    change()
            return True

        out = self.reserve('saved', before_commit=callback)
        self.observe_identity()
        self.prepared(out)
        state['inside'] = True
        try:
            result = self.owner.admit(out)
        except ProbeAdmissionError as error:
            result = {'probe': 'error', 'reason_code': error.reason_code}
        finally:
            state['inside'] = False
        return result, state

    def last_callback_changes(self, change):
        self.saved_reused()
        self.clock += 1000
        dry, counted = self.admit_repeat(lambda: None, None)
        self.assertEqual('reused', dry['probe'], dry)
        self.assertGreaterEqual(counted['n'], 1, 'admit made no authorization callback')
        result, state = self.admit_repeat(change, counted['n'])
        self.assertTrue(state['fired'], 'the last callback never ran')
        return result

    def test_H3_paid_usage_added_by_the_last_callback_of_admit_is_never_a_yes(self):
        answer = self.last_callback_changes(lambda: self.append_any(PAID))
        self.assertNotIn(answer['probe'], self.YES, answer)

    def test_H3_a_policy_changed_by_the_last_callback_of_admit_is_never_a_yes(self):
        patch = mock.patch.object(self.views, '_claim_policy', return_value=AdmissionInputPolicy('999.0.0', '1000.0.0', None))
        self.addCleanup(patch.stop)
        answer = self.last_callback_changes(patch.start)
        self.assertNotIn(answer['probe'], self.YES, answer)

    def test_H3_an_attestation_removed_by_the_last_callback_of_admit_is_never_a_yes(self):
        answer = self.last_callback_changes(lambda: self.ledger._connection.execute('DELETE FROM owner_attestations'))
        self.assertNotIn(answer['probe'], self.YES, answer)

    def verify_with_last_callback(self, change):
        """verify_committed (the publication check) of a repeat's yes; the last callback it makes runs `change`."""
        self.saved_reused()
        self.clock += 1000
        out = self.reserve('saved')
        self.observe_identity()
        self.prepared(out)
        reply = self.owner.admit(out)
        self.assertEqual('reused', reply['probe'], reply)
        judgment = self.owner.judgment_of(out)  # decision 50 (BR-19): a yes is gated against its own judgment
        state = {'n': 0, 'fire_at': None, 'fired': False}

        def callback():
            state['n'] += 1
            if state['n'] == state['fire_at']:
                state['fired'] = True
                change()
            return True

        def verify():
            state['n'] = 0
            return self.owner.verify_committed(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                               before_commit=callback, reply=reply, history=out.history,
                                               judgment=judgment)

        self.assertTrue(verify())  # decision 50 (BR-19): was assertIs(True, ...); a yes now returns a sealed Yes
        state['fire_at'] = state['n']
        try:
            verify()
        except ProbeAdmissionError as error:
            self.assertTrue(state['fired'])
            return error.reason_code
        self.assertTrue(state['fired'], 'the last callback never ran')
        return True

    def test_H3_paid_usage_added_by_the_last_callback_of_the_publication_check_is_refused(self):
        self.assertEqual('probe_conflict', self.verify_with_last_callback(lambda: self.append_any(PAID)))

    def test_H3_an_attestation_removed_by_the_last_callback_of_the_publication_check_is_refused(self):
        self.assertEqual('probe_conflict', self.verify_with_last_callback(
            lambda: self.ledger._connection.execute('DELETE FROM owner_attestations')))


class BR12FailuresFailClosed(RejudgeOwnerBase):
    """BR-12: bounded failures; no stale yes escapes a capture, signature, lock or budget failure."""

    def faulted_repeat(self, patcher):
        self.saved_reused()
        self.clock += 1000
        before = self.effects()
        row = self.rows()[0]
        with patcher:
            try:
                answer = self.repeat()
            except Exception as error:  # a fault may surface as any error: still no yes
                answer = {'probe': 'raised', 'reason_code': type(error).__name__}
        self.assertNotIn(answer['probe'], {'reused', 'completed', 'would_launch'}, answer)
        self.assertEqual(before, self.effects())
        self.assertEqual(row, self.rows()[0], 'a failed repeat changed the saved row')
        self.assertLessEqual(len(self.owner._pending), 1, 'a failed repeat left unbounded memory')
        return answer

    def recovers(self):
        again = self.repeat()
        self.assertEqual(('reused', True), (again['probe'], again.get('known')), again)

    def test_BR12_a_capture_failure_is_no_yes_and_the_next_repeat_recovers(self):
        self.faulted_repeat(mock.patch.object(self.intake, 'capture_admission', side_effect=RuntimeError('capture')))
        self.recovers()

    def test_BR12_a_signature_failure_is_no_yes_and_the_next_repeat_recovers(self):
        self.faulted_repeat(mock.patch.object(self.pool, 'result', side_effect=RuntimeError('signature')))
        self.recovers()

    def test_BR12_a_busy_ledger_lock_is_no_yes_and_the_next_repeat_recovers(self):
        self.faulted_repeat(mock.patch.object(self.ledger, '_account_transaction', side_effect=SQLReadError('sql_read_busy')))
        self.recovers()

    def test_BR12_an_exhausted_read_budget_is_no_yes(self):
        self.faulted_repeat(mock.patch.object(self.owner, '_limits', SQLReadLimits(1, 1, 1)))

    def test_BR12_a_writer_racing_the_judgment_never_leaves_a_stale_yes(self):
        """A paid-usage writer starts as the judgment does and finishes (it waits for the ledger lock); a
        stated end: the writer is joined within 10 s. After both, every repeat refuses."""
        self.saved_reused()
        self.clock += 1000
        real, written = account_billing_admission.evaluate_admission, []

        def writer():
            records = claude_rate_limit_records(PAID, account_fingerprint=self.identity['account_fingerprint'],
                                                observed_at_ms=self.clock)
            self.ledger._store_provider_observations(self.fixture.project_id, records, timestamp=self.clock)
            written.append(True)

        thread = threading.Thread(target=writer)

        started = []

        def spy(**kwargs):
            if not started:
                started.append(True)
                thread.start()
            return real(**kwargs)

        with mock.patch.object(account_billing_admission, 'evaluate_admission', side_effect=spy):
            self.repeat()
        if started:
            thread.join(10)
            self.assertFalse(thread.is_alive())
        else:  # no judgment ran (the stored answer was served): the writer simply runs after it
            writer()
        self.assertEqual([True], written)
        self.assertDenied('paid_usage_usable', self.repeat())


class BR7AuthorizationBeforeWorkAndAfterTheFinalCallback(RejudgeOwnerBase):
    """BR-7: binding and authorization first; whatever the final callback changes is re-checked."""

    def test_BR7_a_withdrawn_authorization_refuses_a_repeat_with_no_signature_work(self):
        self.saved_reused()
        capture = self.spy_capture()
        self.allowed = False
        with self.assertRaisesRegex(ProbeAdmissionError, 'probe_not_authorized'):
            self.reserve('saved')
        with self.assertRaisesRegex(ProbeAdmissionError, 'probe_not_authorized'):
            self.owner.known_reply(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                   before_commit=lambda: self.allowed)
        self.assertEqual(0, capture.call_count)

    def test_BR7_a_changed_project_root_refuses_a_repeat_with_no_signature_work(self):
        from codex_agents.account_observation import ObservationContext
        self.saved_reused()
        capture = self.spy_capture()
        other = ObservationContext(str(Path(self.fixture.project).resolve().parent))
        with self.assertRaisesRegex(ProbeAdmissionError, 'probe_not_authorized'):
            self.owner.reserve(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', other, before_commit=lambda: True)
        self.assertEqual(0, capture.call_count)

    def final_callback_changes(self, change):
        """A repeat whose caller authorization (the final callback) changes the records, once the
        judgment has been made, from inside the owner's transaction."""
        self.saved_reused()
        self.clock += 1000
        real, judged, fired = account_billing_admission.evaluate_admission, [], []

        def spy(**kwargs):  # call-through: the real evaluator is used
            result = real(**kwargs)
            judged.append(result)
            return result

        def callback():
            if judged and not fired:
                fired.append(True)
                change()
            return True

        self.enterContext(mock.patch.object(account_billing_admission, 'evaluate_admission', side_effect=spy))
        out = self.reserve('saved', before_commit=callback)
        if type(out) is dict:
            return {**out, 'fired': False}
        self.observe_identity()
        self.prepared(out)
        try:
            result = self.owner.admit(out)
        except ProbeAdmissionError as error:
            return {'probe': 'error', 'reason_code': error.reason_code, 'fired': bool(fired)}
        return {'probe': 'would_launch' if type(result) is ProbeAdmission else result['probe'],
                'reason_code': None if type(result) is ProbeAdmission else result.get('reason_code'),
                'fired': bool(fired)}

    def append(self, info):
        records = claude_rate_limit_records(info, account_fingerprint=self.identity['account_fingerprint'],
                                            observed_at_ms=self.clock)
        for record in records:  # in the owner's open transaction: a locked helper, no connection context
            self.ledger._append_checked_locked(self.fixture.project_id, record, producer='provider',
                                               timestamp=self.clock)

    def test_BR7_paid_usage_added_in_the_final_callback_is_never_a_yes(self):
        answer = self.final_callback_changes(lambda: self.append(PAID))
        self.assertTrue(answer['fired'], 'the final callback never ran after the judgment')
        self.assertNotIn(answer['probe'], {'reused', 'completed', 'would_launch'}, answer)

    def test_BR7_a_policy_changed_in_the_final_callback_is_never_a_yes(self):
        patch = mock.patch.object(self.views, '_claim_policy', return_value=AdmissionInputPolicy('999.0.0', '1000.0.0', None))
        answer = self.final_callback_changes(patch.start)
        self.addCleanup(patch.stop)
        self.assertTrue(answer['fired'])
        self.assertNotIn(answer['probe'], {'reused', 'completed', 'would_launch'}, answer)

    def test_BR7_an_attestation_removed_in_the_final_callback_is_never_a_yes(self):
        answer = self.final_callback_changes(
            lambda: self.ledger._connection.execute('DELETE FROM owner_attestations'))
        self.assertTrue(answer['fired'])
        self.assertNotIn(answer['probe'], {'reused', 'completed', 'would_launch'}, answer)


class BR5OnceAndOnlyOnce(RejudgeOwnerBase):
    """BR-5, owner level: the owner never spends a bootstrap allowance or a probe for a repeat."""

    def test_BR5_a_repeat_after_a_bootstrap_probe_is_admitted_never_spends_another_admission(self):
        original = self.reserve('bootstrap')
        self.prepared(original)
        self.assertIs(type(self.owner.admit(original)), ProbeAdmission)
        self.assertEqual(1, self.passes())
        for _ in range(2):  # a stated end: two repeats, one of them after a restart of the owner's memory
            again = self.reserve('bootstrap')
            self.assertIs(again, original)
        self.assertEqual(1, self.passes())
        self.assertEqual(['admitted'], [r['state'] for r in self.rows()])

    def test_BR5_a_repeat_admit_and_a_restart_after_a_bootstrap_probe_never_spend_the_allowance_again(self):
        """Meaningful under a mutation that spends the allowance a second time: the repeat goes through
        reserve AND admit, and the owner's memory is then lost (a restart); a stated end: two repeats."""
        original = self.reserve('bootstrap')
        self.prepared(original)
        permit = self.owner.admit(original)
        self.assertIs(type(permit), ProbeAdmission)
        before = self.effects()
        self.assertEqual(1, before['pass_admissions'])
        for _ in range(2):
            again = self.reserve('bootstrap')
            self.assertIs(again, original)
            self.assertIs(self.owner.admit(again), permit)
            self.assertEqual(before, self.effects())
        self.owner._pending.clear()  # the restart: no original can be recreated
        with self.assertRaises(ProbeAdmissionError):
            self.reserve('bootstrap')
        self.assertEqual(before, self.effects())
        self.assertEqual(['admitted'], [r['state'] for r in self.rows()])

    def test_BR5_a_stale_repeat_spends_no_admission_and_opens_no_hold(self):
        self.saved_reused()
        self.clock += PROBE_REUSE_MS + 10_000
        before = self.effects()
        for _ in range(2):
            self.repeat()
        self.assertEqual(before, self.effects())


class BR8PublishChecksTheCommittedAnswer(RejudgeOwnerBase):
    """BR-8, owner level: integrity only; a waiver never allows paid usage."""

    def test_BR8_a_tampered_committed_answer_is_refused_never_served(self):
        self.saved_reused()
        with self.ledger._lock, self.ledger._connection:
            self.ledger._connection.execute("UPDATE account_billing_probe_requests SET references_json=?",
                (canonical_json({'probe': 'denied', 'reason_code': 'probe_cooldown', 'records': []}).decode(),))
        with self.assertRaisesRegex(ProbeAdmissionError, 'probe_conflict'):
            self.owner.known_reply(self.fixture.project_id, 'a'*64, 'b'*64, 'saved', self.context,
                                   before_commit=lambda: True)

    def test_BR8_a_waiver_never_allows_paid_usage(self):
        records = self.store(PAID)
        billing = next(r for r in records if r['record_type'] == 'provider_billing')
        self.assertIs(True, billing['paid_usage_usable'])
        self.assertIs(False, self.ledger.billing_waived_by_attestation(self.fixture.project_id, billing))
        original = self.reserve('waiver')
        self.prepared(original)
        self.assertDenied('paid_usage_usable', self.owner.admit(original))


class BR6RefusalsAreSticky(RejudgeOwnerBase):
    """BR-6: a refusal stays a refusal, even after favourable evidence."""

    def test_BR6_a_denial_stays_a_denial_after_the_restriction_is_gone_and_favourable_evidence_arrives(self):
        self.saved_denied(PAID)
        self.clock += 1000
        with self.ledger._lock, self.ledger._connection:
            self.ledger._connection.execute(
                "DELETE FROM records WHERE record_type IN ('provider_billing','provider_headroom')")
        self.store(FAVOURABLE)
        again = self.repeat()
        self.assertDenied('paid_usage_usable', again)
        self.assertTrue(again['known'], again)

    def test_BR6_a_completed_run_with_a_failure_reason_stays_refused_after_favourable_evidence(self):
        self.commit_completed('saved', 'probe_incomplete')
        self.clock += 1000
        self.store(FAVOURABLE)
        again = self.repeat()
        self.assertEqual(('completed', 'probe_incomplete', True),
                         (again['probe'], again.get('reason_code'), again.get('known')), again)


if __name__ == "__main__":
    unittest.main()
