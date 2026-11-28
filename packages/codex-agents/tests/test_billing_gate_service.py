"""CoCoLo 0.4.0 billing final gate, the service matrix (0.8.76 split of test_billing_gate_named, decision 517;
decisions 423/439/490 precedent; tests moved verbatim): the service's take-and-publish tests, the named cases and the
generated mutation matrix. Shared helpers stay in test_billing_gate.py and test_billing_gate_named.py; this module runs
only the tests defined here.
"""
from __future__ import annotations

import threading
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests import test_billing_rejudge as _rj

from codex_agents.account_billing_admission import PROBE_REUSE_MS
from codex_agents.providers import claude_rate_limit_records

from tests.test_billing_gate import (  # the shared harness, defined once
    FAVOURABLE, MUTATIONS, PAID, PLATFORM, SERVICE_MAX_K, YES_KINDS, MutationsOwner, ServiceTap,
)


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


if __name__ == "__main__":
    unittest.main()
