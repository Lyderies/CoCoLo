"""CoCoLo 0.4.0 billing final gate, part named (0.8.75 split of test_billing_gate by test class, decision 423/439
precedent; tests moved verbatim): the named cases BR-16..BR-19, the service matrix, Part C (BR-21, the ledger's own
reuse path) and Part D (BR-22, the deny-record bound). The design, the interface and Parts A/B are described in
test_billing_gate.py, whose shared harness (Tap, ServiceTap, MutationsOwner, OwnerMatrixBase) these tests use.
"""
from __future__ import annotations

import json
import os
import threading
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests import test_billing_rejudge as _rj
from tests import test_providers as fixtures

from codex_agents import account_billing_admission
from codex_agents import admission_metadata
from codex_agents.account_billing_admission import PROBE_COOLDOWN_MS, PROBE_REUSE_MS, ProbeAdmission, ProbeAdmissionError
from codex_agents.learning_store import DEFAULT_RETENTION_MS
from codex_agents.contracts import ContractError
from codex_agents.providers import AdmissionDenied, claude_rate_limit_records
from tests.learning_support import trusted_tools

from tests.test_billing_gate import (  # the shared harness, defined once
    FAVOURABLE, KEY, MUTATIONS, PAID, PLATFORM, SERVICE_MAX_K, YES_KINDS, MutationsOwner, OwnerMatrixBase,
    ServiceTap, Tap, is_yes,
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


# ---- the service: take and publish -----------------------------------------------------------------
@PLATFORM
class ServiceMatrix(unittest.TestCase, MutationsOwner):
    setUp = _rj.RejudgeDeliveryTests.setUp
    stop = _rj.RejudgeDeliveryTests.stop
    request = _rj.RejudgeDeliveryTests.request
    begin = _rj.RejudgeDeliveryTests.begin
    until = _rj.RejudgeDeliveryTests.until
    take = _rj.RejudgeDeliveryTests.take
    launches = _rj.RejudgeDeliveryTests.launches
    fingerprint = _rj.RejudgeDeliveryTests.fingerprint
    store = _rj.RejudgeDeliveryTests.store
    outcome = _rj.RejudgeDeliveryTests.outcome
    ready = _rj.RejudgeDeliveryTests.ready
    ready_reused = _rj.RejudgeDeliveryTests.ready_reused
    counted = {}

    def fingerprint_of(self):
        return self.fingerprint()

    def project_id_of(self):
        return self.fixture.project_id

    def views_of(self):
        return self.billing._owner._views

    def stamp(self):
        return time.time_ns() // 1_000_000

    def paid_now(self):
        self.store(PAID)

    def late_paid(self):
        if self.ledger._connection.in_transaction:
            records = claude_rate_limit_records(PAID, account_fingerprint=self.fingerprint(),
                                                observed_at_ms=self.stamp()-3500)
            for record in records:
                self.ledger._append_checked_locked(self.fixture.project_id, record, producer='provider',
                                                   timestamp=self.stamp())
        else:
            self.store(PAID, age=3500)

    def deliver(self, tap, identity):
        """A ready yes, then take and publish with the callbacks counted (and the k-th one mutating)."""
        self.allowed = tap
        ticket, request = self.ready_reused(identity)
        tap.armed = True
        try:
            return self.outcome(ticket, request)
        finally:
            tap.armed = False

    def injected(self, name, k):
        if 'service' not in ServiceMatrix.counted:
            tap = ServiceTap()
            answer = self.deliver(tap, 'probe-control')
            self.assertEqual('reused', answer['probe'], answer)
            self.assertGreaterEqual(tap.calls, 1)
            ServiceMatrix.counted['service'] = tap.calls
        count = ServiceMatrix.counted['service']
        if k > count:
            self.skipTest(f'take and publish make only {count} authorization callbacks')
        tap = ServiceTap()
        tap.aim(k, self.mutation(name))
        answer = self.deliver(tap, f'probe-{name}-{k}'.replace(' ', '-'))
        self.assertTrue(tap.fired, f'callback {k} of {count} was never reached')
        self.assertTrue(tap.took_effect, f'the mutation "{name}" did not take effect')
        self.assertNotIn(answer['probe'], YES_KINDS, f'"{name}" made by callback {k} of {count} was published as a yes')

    def test_BR16_paid_usage_added_by_before_publish_is_refused(self):
        """before_publish is the first callback of publication (the service reads it before the publication check)."""
        self.allowed = tap = ServiceTap()
        ticket, request = self.ready_reused('probe-bp')
        real = self.billing.take
        seen = {}

        def take(t, **options):
            reply = real(t, **options)
            if reply is not None:
                seen['taken'] = tap.calls
                tap.armed, tap.calls = True, 0
                tap.aim(1, self.mutation('paid usage'))  # the first callback after take is before_publish
            return reply

        with mock.patch.object(self.billing, 'take', side_effect=take):
            answer = self.outcome(ticket, request)
        tap.armed = False
        self.assertTrue(tap.fired and tap.took_effect, 'before_publish was never reached')
        self.assertNotIn(answer['probe'], YES_KINDS, answer)

    # ---- BR-18 at take and publish; the writer in between -------------------------------------------
    def stepped_clock(self, step):
        base = lambda: time.time_ns() // 1_000_000  # noqa: E731
        return mock.patch.object(self.ledger, '_clock_ms', side_effect=lambda: base() + self.step_ms)

    def test_BR18_billing_that_left_the_reuse_age_while_the_job_was_ready_is_not_delivered_as_a_yes(self):
        self.step_ms = 0
        self.store(FAVOURABLE, age=PROBE_REUSE_MS - 20_000)  # 20 s inside the reuse age
        request = self.request('probe-expiring')
        with self.stepped_clock(0):
            ticket = self.begin(request)
            self.ready(ticket)
            self.assertEqual('reused', self.billing._jobs[ticket].result['probe'])
            self.step_ms = 40_000  # past the reuse age; the 60 s deadline is still ahead
            answer = self.outcome(ticket, request)
        self.assertNotIn(answer['probe'], YES_KINDS, answer)

    def test_BR18_billing_that_left_the_reuse_age_between_take_and_publish_is_refused(self):
        self.step_ms = 0
        self.store(FAVOURABLE, age=PROBE_REUSE_MS - 20_000)
        request = self.request('probe-expiring-2')
        real = self.billing.take

        def take(t, **options):
            reply = real(t, **options)
            if reply is not None:
                self.step_ms = 40_000
            return reply

        with self.stepped_clock(0), mock.patch.object(self.billing, 'take', side_effect=take):
            ticket = self.begin(request)
            self.ready(ticket)
            answer = self.outcome(ticket, request)
        self.assertEqual(40_000, self.step_ms, 'the clock was not stepped between take and publish')
        self.assertNotIn(answer['probe'], YES_KINDS, answer)

    def test_BR18_guard_without_a_clock_step_the_same_job_is_delivered(self):
        self.store(FAVOURABLE, age=PROBE_REUSE_MS - 20_000)
        request = self.request('probe-expiring-3')
        ticket = self.begin(request)
        self.ready(ticket)
        self.assertEqual('reused', self.outcome(ticket, request)['probe'])

    def test_BR_a_writer_thread_between_take_and_publish_is_refused_at_publish(self):
        """Re-judged once at take, refused at publish: a restriction that arrives after take is not judged
        again; the publication is refused."""
        ticket, request = self.ready_reused('probe-writer')
        real, judged = self.billing.take, []

        def take(t, **options):
            reply = real(t, **options)
            if reply is not None and not judged:
                judged.append(True)
                writer = threading.Thread(target=lambda: self.store(PAID))
                writer.start()
                writer.join(10)
            return reply

        capture = self.enterContext(mock.patch.object(self.claims._intake, 'capture_admission',
                                                      wraps=self.claims._intake.capture_admission))
        with mock.patch.object(self.billing, 'take', side_effect=take):
            answer = self.outcome(ticket, request)
        self.assertTrue(judged)
        self.assertNotIn(answer['probe'], YES_KINDS, answer)
        self.assertEqual(0, capture.call_count, 'publication judged again; it must only refuse')


for _name in MUTATIONS:
    for _k in range(1, SERVICE_MAX_K+1):
        def _test(self, _name=_name, _k=_k):
            self.injected(_name, _k)
        _test.__name__ = f'test_matrix_service_take_and_publish_{_name.replace(" ", "_")}_k{_k}'
        setattr(ServiceMatrix, _test.__name__, _test)



# ======================================================================================================
# Part C: BR-21, the ledger's own reuse path (LearningLedger.observe_claude_billing)
# ======================================================================================================
class LedgerReuseBase(unittest.TestCase):
    setUp = fixtures.AdmissionTests.setUp
    tearDown = fixtures.AdmissionTests.tearDown
    tick = fixtures.AdmissionTests.tick
    observe = fixtures.AdmissionTests.observe
    attest = fixtures.AdmissionTests.attest

    def ready_account(self, *, probe_records=True):
        self.identity = self.observe('claude')[0]
        self.attest('claude', self.identity['account_fingerprint'])
        self.fingerprint = self.identity['account_fingerprint']
        if probe_records:
            self.store(FAVOURABLE)

    def store(self, info, *, age=0, **options):
        at = self.clock - age
        records = claude_rate_limit_records(info, account_fingerprint=self.fingerprint, observed_at_ms=at, **options)
        self.ledger._store_provider_observations(self.project_id, records, timestamp=at)
        return records

    def probe(self, *, environ=None, plus=1000):
        with trusted_tools(self.tools), mock.patch.object(self.ledger, '_clock_ms', return_value=self.clock+plus), \
                mock.patch('codex_agents.claude_host.check_backend'), \
                mock.patch('codex_agents.bridge.claude_billing_probe', return_value=([FAVOURABLE_INFO], None)):
            return self.ledger.observe_claude_billing(self.project_id, project_root=self.tools,
                                                      environ={} if environ is None else environ)

    def denials(self, reason=None):
        rows = [json.loads(bytes(r[0])) for r in self.ledger._connection.execute(
            "SELECT content FROM records WHERE record_type='probe_admission' AND source='lifecycle'")]
        return [r for r in rows if r['decision'] == 'deny' and (reason is None or r['reason_code'] == reason)]


FAVOURABLE_INFO = FAVOURABLE


class BR21LedgerReuse(LedgerReuseBase):
    def test_BR21_guard_clean_probe_records_are_reused(self):
        self.ready_account()
        answer = self.probe()
        self.assertEqual('reused', answer['probe'], answer)

    def test_BR21_a_caller_supplied_environ_cannot_hide_the_process_api_key_on_a_reused_answer(self):
        """Reproduced on f0f43fbd: with ANTHROPIC_API_KEY set in the process, environ={} gives 'reused'."""
        self.ready_account()
        with mock.patch.dict(os.environ, KEY):
            with self.assertRaises(AdmissionDenied) as raised:
                self.probe(environ={})
        self.assertEqual('provider_api_key_present', raised.exception.reason_code)

    def test_BR21_a_key_in_the_passed_environ_is_still_refused(self):
        self.ready_account()
        with self.assertRaises((AdmissionDenied, ContractError)):  # the observation refuses a key by name
            self.probe(environ=dict(KEY))

    def test_BR21_the_cited_records_are_the_probe_s_own_and_never_a_run_record(self):
        """Reproduced on f0f43fbd: headroom[-1:] and the latest billing may be a finished child's (run_id) records,
        which the reply contract of the account path rejects."""
        self.ready_account()
        self.clock += 10
        self.store(FAVOURABLE, run_id='run-x', phase='during')
        answer = self.probe()
        self.assertEqual('reused', answer['probe'], answer)
        cited = [r for r in answer['records'] if r['record_type'] != 'provider_identity']
        self.assertTrue(cited)
        self.assertEqual([None] * len(cited), [r.get('run_id') for r in cited])
        self.assertEqual([None] * len(cited), [r.get('phase') for r in cited])

    def test_BR21_a_run_record_cannot_refresh_the_reuse_age_of_the_probe_s_billing(self):
        self.ready_account()
        self.clock += PROBE_REUSE_MS + 60_000   # the probe's own billing is now past the reuse age
        self.store(FAVOURABLE, run_id='run-y', phase='during')  # a child's fresh record must not stand in for it
        self.assertNotEqual('reused', self.probe(plus=1000)['probe'])

    def test_BR21_a_newer_run_record_that_is_not_ample_stops_the_reuse_as_it_does_on_the_account_path(self):
        self.ready_account()
        self.clock += 10
        warning = {**FAVOURABLE, 'status': 'allowed_warning'}
        self.store(warning, run_id='run-z', phase='during')
        self.assertNotEqual('reused', self.probe()['probe'])

    def test_PC4_launched_ledger_probe_persists_common_id(self):
        self.ready_account(probe_records=False)
        reply = self.probe()
        records = [r for r in reply['records'] if r['record_type'] != 'provider_identity']
        self.assertEqual(2, len(records))
        ids = {r['probe_id'] for r in records}
        self.assertEqual(1, len(ids))
        for record in records:
            stored = self.ledger._connection.execute('SELECT probe_id FROM records WHERE record_id=?',
                                                     (record['record_id'],)).fetchone()[0]
            self.assertEqual(record['probe_id'], stored)
        from tests.learning_support import backup_body
        path = self.ledger.create_sanitized_backup(self.project_id, file_id='pc4_provenance',
            expires_at_ms=time.time_ns()//1_000_000+600_000)
        body = backup_body(path, self.project_id)
        for record in records:
            row = next(r for r in body['tables']['records'] if r['record_id'] == record['record_id'])
            self.assertEqual(record['probe_id'], row['probe_id'])

    def test_PC5_ledger_complementary_half_failed_probes_with_equal_stamps_are_not_reused(self):
        self.ready_account(probe_records=False)
        p = claude_rate_limit_records(self.CONSTRAINED, account_fingerprint=self.fingerprint,
                                     observed_at_ms=self.clock, probe_id='a'*64)[1]
        q = claude_rate_limit_records(self.CONSTRAINED, account_fingerprint=self.fingerprint,
                                     observed_at_ms=self.clock, probe_id='b'*64)[0]
        self.ledger._store_provider_observations(self.project_id, [p, q], timestamp=self.clock)
        self.clock += 30_000
        self.store(self.CONSTRAINED, run_id='run-half', phase='during')
        self.assertNotEqual('reused', self.probe(plus=48_000)['probe'])

    def test_PC5_ledger_legacy_null_id_rows_remain_strict(self):
        self.ready_account(probe_records=False)
        self.store(self.CONSTRAINED)
        self.clock += 30_000
        self.store(self.CONSTRAINED, run_id='run-legacy', phase='during')
        self.assertNotEqual('reused', self.probe(plus=48_000)['probe'])

    def test_PC6_ledger_cooldown_retry_uses_latest_qualifying_pass(self):
        from datetime import datetime, timezone
        self.ready_account(probe_records=False)
        for offset in (-10_000, 20_000):
            decision = {'provider': 'claude', 'decision': 'pass', 'reason_code': 'admitted',
                        'admission_basis': 'bootstrap', 'account_fingerprint': self.fingerprint,
                        'evidence_digests': ['a'*64], 'observed_at_ms': self.clock + offset}
            with self.ledger._connection:
                self.ledger._store_probe_admission_locked(self.project_id, decision, timestamp=self.clock + offset)
        with self.assertRaises(AdmissionDenied) as raised:
            self.probe()
        self.assertEqual('probe_cooldown', raised.exception.reason_code)
        expected = datetime.fromtimestamp((self.clock+320_000)/1000, timezone.utc).isoformat().replace('+00:00', 'Z')
        self.assertEqual(expected, raised.exception.retry_at)

    # ---- PC-1..PC-2 (2026-11-22 probe reuse): the same rule on the ledger path -----------------------------
    CONSTRAINED = {**FAVOURABLE, 'status': 'allowed_warning',
                   'unifiedWindows': {'five_hour': {'utilization': 0.38, 'status': 'allowed'},
                                      'seven_day': {'utilization': 0.74, 'status': 'allowed_warning'}}}

    def probe_then_run(self, probe_info, run_info, *, between=30_000):
        self.ready_account(probe_records=False)
        self.store(probe_info, probe_id='a'*64)
        self.clock += between
        self.store(run_info, run_id='run-pc', phase='during')

    def test_PC1_a_run_record_as_constrained_as_the_probe_does_not_block_the_ledger_reuse(self):
        self.probe_then_run(self.CONSTRAINED, self.CONSTRAINED)
        answer = self.probe(plus=48_000)
        self.assertEqual('reused', answer['probe'], answer)

    def test_PC2_an_ample_probe_and_a_constrained_run_record_still_stop_the_ledger_reuse(self):
        self.probe_then_run(FAVOURABLE, self.CONSTRAINED)
        self.assertNotEqual('reused', self.probe(plus=48_000)['probe'])

    def test_PC2_a_constrained_probe_and_an_exhausted_run_record_still_stop_the_ledger_reuse(self):
        self.probe_then_run(self.CONSTRAINED, {**self.CONSTRAINED, 'status': 'rejected'})
        with self.assertRaises(AdmissionDenied) as raised:
            self.probe(plus=48_000)
        self.assertEqual('provider_exhausted', raised.exception.reason_code)

    def test_PC2_a_constrained_probe_and_a_paid_usage_run_record_still_stop_the_ledger_reuse(self):
        self.probe_then_run(self.CONSTRAINED, {**self.CONSTRAINED, 'isUsingOverage': True, 'overageStatus': 'allowed'})
        with self.assertRaises(AdmissionDenied) as raised:
            self.probe(plus=48_000)
        self.assertEqual('paid_usage_usable', raised.exception.reason_code)

    def test_PC2_an_equal_state_does_not_reuse_a_stale_probe_on_the_ledger_path(self):
        self.probe_then_run(self.CONSTRAINED, self.CONSTRAINED)
        self.assertNotEqual('reused', self.probe(plus=PROBE_REUSE_MS + 1_000)['probe'])

    # ---- MED-1 (fix round 1): the baseline is the headroom the SAME probe wrote as the reused billing -------
    def med1_case(self, q_at, run_at, request_at):
        """Ample probe P at 0; the constrained headroom of another probe Q at `q_at`, a constrained run record at
        `run_at`, the request at `request_at` (ms after P). Q's billing is not stored: P's stays the reused one."""
        self.ready_account(probe_records=False)
        self.store(FAVOURABLE)
        start = self.clock
        head = claude_rate_limit_records(self.CONSTRAINED, account_fingerprint=self.fingerprint,
                                         observed_at_ms=start + q_at)[0]
        self.ledger._store_provider_observations(self.project_id, [head], timestamp=start + q_at)
        self.clock = start + run_at
        self.store(self.CONSTRAINED, run_id='run-med1', phase='during')
        self.clock = start
        self.assertNotEqual('reused', self.probe(plus=request_at)['probe'])

    def test_MED1_ledger_another_probe_s_constrained_headroom_at_plus_30_s_is_not_the_baseline(self):
        self.med1_case(30_000, 40_000, 78_000)

    def test_MED1_ledger_another_probe_s_constrained_headroom_at_exactly_60_s_is_not_the_baseline(self):
        self.med1_case(60_000, 70_000, 78_000)

    def test_MED1_ledger_another_probe_s_headroom_stamped_after_the_request_is_not_the_baseline(self):
        self.med1_case(50_000, 40_000, 45_000)

    def test_MED1_ledger_another_probe_s_headroom_with_the_probes_own_stamp_is_not_the_baseline(self):
        self.med1_case(0, 40_000, 78_000)

    # ---- the shared gate function itself (G4): a reason code, or None when the yes may be built ----------
    def gate(self, **changes):
        arguments = dict(environ={}, process_environ={}, identity_at=1_000_000, reuse_at=1_000_000,
                         now_ms=1_100_000, since_ms=1_000_000-PROBE_REUSE_MS, reuse_ms=PROBE_REUSE_MS)
        arguments.update(changes)
        gate = getattr(admission_metadata, 'reuse_gate', None)
        self.assertIsNotNone(gate, 'there is no shared gate function')
        return gate(**arguments)

    def test_BR21_the_shared_gate_passes_clean_fresh_inputs(self):
        self.assertIsNone(self.gate())

    def test_BR21_the_shared_gate_refuses_a_key_in_either_environment(self):
        self.assertEqual('provider_api_key_present', self.gate(environ=dict(KEY)))
        self.assertEqual('provider_api_key_present', self.gate(process_environ=dict(KEY)))

    def test_BR21_the_shared_gate_refuses_billing_past_the_reuse_age_or_from_the_future(self):
        self.assertEqual('billing_unverified', self.gate(reuse_at=1_100_000-PROBE_REUSE_MS))   # exactly the age
        self.assertEqual('billing_unverified', self.gate(reuse_at=1_100_001))                  # stamped after now
        self.assertEqual('billing_unverified', self.gate(reuse_at=None))

    def test_BR21_the_shared_gate_refuses_an_identity_outside_its_window(self):
        self.assertEqual('provider_identity_missing', self.gate(identity_at=1_000_000-PROBE_REUSE_MS-1))
        self.assertEqual('provider_identity_missing', self.gate(identity_at=1_100_001))
        self.assertEqual('provider_identity_missing', self.gate(identity_at=None))

    def test_BR21_the_ledger_reuse_goes_through_the_shared_gate(self):
        self.assertTrue(hasattr(admission_metadata, 'reuse_gate'), 'there is no shared gate function')
        self.ready_account()
        with mock.patch.object(admission_metadata, 'reuse_gate', side_effect=AssertionError('gate reached')) as gate:
            with self.assertRaisesRegex(AssertionError, 'gate reached'):
                self.probe()
        gate.assert_called()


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


class BR22LedgerDenyRecords(LedgerReuseBase):
    def test_BR22_the_ledger_stores_one_deny_record_per_reason_and_account_per_window(self):
        self.identity = self.observe('claude')[0]  # no attestation
        for number in range(4):
            self.clock += 1
            with self.assertRaises(AdmissionDenied):
                self.probe(plus=1000+number)
        self.assertEqual(1, len(self.denials('billing_attestation_missing')))

    def test_BR22_the_ledger_stores_a_new_record_in_a_new_window(self):
        self.identity = self.observe('claude')[0]
        with self.assertRaises(AdmissionDenied):
            self.probe()
        self.clock += PROBE_COOLDOWN_MS + 1
        with self.assertRaises(AdmissionDenied):
            self.probe()
        self.assertEqual(2, len(self.denials('billing_attestation_missing')))



if __name__ == '__main__':
    unittest.main()
