"""Part 2 of the 0.8.76 split of test_account_billing_jobs.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_account_billing_jobs.py."""

import json
from pathlib import Path
import sys
import time
import unittest
from unittest import mock
from tests import test_bridge as fixtures
from codex_agents import billing_probe_worker
from codex_agents.billing_probe_contracts import ProbeAdmissionError
from codex_agents.account_api import (
    AccountError, decode_account_response, encode_account_request,
)
from codex_agents.account_observation import ObservationContext
from tests.test_account_billing_jobs import AccountBillingJobTests as _HomeAccountBillingJobTests  # noqa: E402


@unittest.skipUnless((sys.platform.startswith('linux') or (sys.platform == 'darwin' and Path('/usr/bin/sandbox-exec').is_file())),
                     'original fixed macOS signature worker guard')
class AccountBillingJobTests(_HomeAccountBillingJobTests):
    def test_RS_A_G3_the_owner_s_step_forgets_a_probe_the_sweep_expired_with_no_request(self):
        """O0b RS-A round 2 G3: the collector's sweep thread commits an expired reservation; the owner's next
        step (drive_claims, run by the owner loop whether or not a request came) forgets it and its work."""
        import threading
        owner = self.billing._owner
        context = self.contexts[self.fixture.project_id]
        original = owner.reserve(self.fixture.project_id, self.runtime, 'b'*64, 'probe-expiring', context,
                                 before_commit=lambda: True)
        queued = owner.prepare(original)
        self.assertIn(queued, self.claims._intake._jobs)
        clock = original.deadline + 1

        def sweep():
            with mock.patch.object(self.ledger, '_clock_ms', return_value=clock), \
                    mock.patch.object(self.ledger, '_capacity_clock_reference', return_value=0):
                swept.append(self.ledger.release_due_account_holds(limit=64))
        swept = []
        worker = threading.Thread(target=sweep)
        worker.start()
        worker.join(10)
        self.assertEqual([1], swept)
        self.assertIn(original, owner._reserved_inputs)  # untouched from the sweep's thread
        with mock.patch.object(self.claims._pool, 'offer_next', return_value=None):
            self.service.drive_claims()
        self.assertEqual(({}, {}, {}), (owner._pending, owner._reserved_inputs, owner._signatures))
        self.assertNotIn(queued, self.claims._intake._jobs)

    def test_RS_A_G9_a_live_job_observing_its_identity_ends_with_the_stored_answer(self):
        """Round 2 G9 (2): the sweep closes the reservation of a job still observing its identity; the job ends
        with the committed denial (as a replay reads it), never probe_conflict or probe_not_authorized."""
        ticket = self.begin()
        job = self.billing._jobs[ticket]
        self.assertEqual('identity', job.state)
        self.assertEqual(1, self.sweep_expired(job.reservation.deadline))
        self.assertEndedWithStoredAnswer(ticket)

    def test_RS_A_G9_a_failed_forget_step_is_noted_and_retried_without_faulting_the_lane(self):
        """Round 2 G9 (1): a failure inside the owner's forget step is noted in the billing lane's health, keeps
        the notice so the next step retries, and never faults the claims lane or stops the drive."""
        owner = self.billing._owner
        original = owner.reserve(self.fixture.project_id, self.runtime, 'b'*64, 'probe-expiring',
                                 self.contexts[self.fixture.project_id], before_commit=lambda: True)
        queued = owner.prepare(original)
        self.assertEqual(1, self.sweep_expired(original.deadline))
        with mock.patch.object(self.claims._pool, 'offer_next', return_value=None):
            with mock.patch.object(owner, '_forget_closed', side_effect=ProbeAdmissionError('probe_conflict')):
                self.service.drive_claims()
            self.assertFalse(self.claims._faulted or self.billing._faulted)
            view = self.billing.health.view()
            self.assertEqual(('probe_forget_failed', 'ProbeAdmissionError'),
                             (view['last_failure']['cause'], view['last_failure']['type']))
            self.assertIn(original, owner._reserved_inputs)
            self.service.drive_claims()  # retried
        self.assertEqual(({}, {}, {}), (owner._pending, owner._reserved_inputs, owner._signatures))
        self.assertNotIn(queued, self.claims._intake._jobs)
        self.take(self.begin(self.request('probe-after-failed-forget')), self.request('probe-after-failed-forget'))

    def test_RS_A_G9_a_failed_pool_cancel_while_forgetting_keeps_its_work_and_is_retried(self):
        """Round 3 (1): the pool's cancel fails inside the forget step: noted, the lane drives on, the original
        and its handle stay as the retry target, and the next step frees the queued work."""
        owner = self.billing._owner
        original = owner.reserve(self.fixture.project_id, self.runtime, 'b'*64, 'probe-expiring',
                                 self.contexts[self.fixture.project_id], before_commit=lambda: True)
        queued = owner.prepare(original)
        self.assertEqual(1, self.sweep_expired(original.deadline))
        patch, calls = self.failing_once(self.claims._pool, 'cancel')
        with mock.patch.object(self.claims._pool, 'offer_next', return_value=None), patch:
            self.service.drive_claims()
            self.assertNotedNotFaulted()
            self.assertIs(queued, owner._signatures.get(original))  # kept for the retry
            self.assertIn(queued, self.claims._intake._jobs)
            self.service.drive_claims()  # retried
        self.assertEqual([(queued,), (queued,)], calls)
        self.assertEqual(({}, {}, {}), (owner._pending, owner._reserved_inputs, owner._signatures))
        self.assertNotIn(queued, self.claims._intake._jobs)

    def test_RS_A_G9_a_failed_cancel_of_a_closed_live_job_is_noted_and_it_still_ends_with_the_stored_answer(self):
        """Round 3 (1): ending a closed live job fails (its observation's cancel raises): the failure is noted
        in this lane, never escapes the drive into the claims lane, and the job still ends with the stored
        denial once the cancel works."""
        ticket = self.begin()
        job = self.billing._jobs[ticket]
        self.assertEqual('identity', job.state)
        self.assertEqual(1, self.sweep_expired(job.reservation.deadline))
        patch, calls = self.failing_once(self.observations, 'cancel')
        with patch:
            self.service.drive_claims()
            self.assertNotedNotFaulted()
            self.assertGreaterEqual(len(calls), 1)  # the failed attempt (a retry may follow in the same step)
            self.assertEndedWithStoredAnswer(ticket)
        self.assertGreaterEqual(len(calls), 2)  # tried again after the failure

    def test_RS_A_G9_a_job_cancelled_by_its_own_deadline_before_the_sweep_ends_with_the_stored_answer(self):
        """Round 3 (3): the job's own deadline cancels it (discarding) before the sweep commits its close; the
        answer is the stored denial, as an authenticated replay reads it, not probe_unavailable."""
        from types import SimpleNamespace
        from codex_agents import account_billing_jobs
        ticket = self.begin()
        job = self.billing._jobs[ticket]
        self.assertEqual('identity', job.state)
        late = SimpleNamespace(monotonic_ns=lambda: job.reservation.deadline_ns + 1)
        with mock.patch.object(account_billing_jobs, 'time', late):
            # Its observation's stop is not yet confirmed, so the job is still discarding when the sweep commits.
            with mock.patch.object(self.observations, 'take', return_value=None):
                self.service.drive_claims()
            self.assertEqual('discarding', job.state)
            self.assertTrue(job.cancelled)
            self.assertEqual(1, self.sweep_expired(job.reservation.deadline))
            self.assertEndedWithStoredAnswer(ticket)
        replay = self.take(self.begin())
        self.assertEqual(('denied', 'probe_unlaunched_expired', True),
                         (replay['probe'], replay['reason_code'], replay['known']))

    def test_newer_same_project_identity_before_signature_capture_retires_unoffered_work(self):
        owner = self.billing._owner
        capture = owner.prepare
        originals, replacements = [], []

        def capture_after_new_identity(reservation):
            handle = self.billing._executions._reservations[reservation]
            prepared = self.billing._executions._jobs[handle]
            identity = json.loads(prepared.identity)
            clock = max(time.time_ns()//1_000_000, identity['observed_at_ms']+1)
            patch = mock.patch.object(self.ledger, '_clock_ms', return_value=clock)
            patch.start()
            self.addCleanup(patch.stop)
            newer = self.ledger.observe_provider(self.fixture.project_id, 'claude',
                project_root=self.fixture.project, environ=fixtures.CLEAN)[0]
            self.assertGreater(newer['observed_at_ms'], identity['observed_at_ms'])
            self.assertNotEqual(newer['record_id'], identity['record_id'])
            for field in ('account_fingerprint', 'client_path', 'client_sha256'):
                self.assertEqual(identity[field], newer[field])
            originals.append((reservation, reservation.deadline, reservation.deadline_ns))
            replacements.append(newer)
            return capture(reservation)

        with (mock.patch.object(owner, 'prepare', side_effect=capture_after_new_identity),
                mock.patch.object(self.ledger, '_check_active_capacity_locked',
                                  wraps=self.ledger._check_active_capacity_locked) as capacity,
                mock.patch.object(self.workers._registry, 'issue',
                                  wraps=self.workers._registry.issue) as issue):
            ticket = self.begin()
            with self.assertRaisesRegex(AccountError, 'probe_conflict'):
                self.take(ticket)
        self.assertEqual(1, len(replacements))
        capacity.assert_not_called()
        issue.assert_not_called()
        reservation, deadline, deadline_ns = originals[0]
        self.assertEqual(deadline, reservation.deadline)
        self.assertEqual(deadline_ns, reservation.deadline_ns)
        row = self.ledger._connection.execute(
            'SELECT state,deadline_at_ms FROM account_billing_probe_requests').fetchone()
        self.assertEqual(('reserved', deadline), tuple(row))
        self.assertEqual(0, self.ledger._connection.execute(
            "SELECT COUNT(*) FROM records WHERE record_type='probe_admission'").fetchone()[0])
        self.assertEqual([], self.launches())
        self.assertEqual(0, self.workers._charged)
        self.assertEqual(0, self.claims._intake.snapshot().jobs)
        self.assertEqual({}, self.billing._jobs)
        self.assertEqual({}, self.billing._executions._jobs)
        self.assertEqual({}, owner._pending)
        self.assertEqual({}, owner._permits)

    def test_full_signature_intake_waits_with_original_deadline_then_completes(self):
        intake = self.claims._intake
        occupied = [intake._reserve(self.fixture.project_id, 'claude') for _ in range(2)]
        self.addCleanup(lambda: [intake._release(h) for h in occupied if h in intake._jobs])
        with mock.patch.object(self.billing._owner, 'prepare', wraps=self.billing._owner.prepare) as prepare:
            ticket = self.begin()
            original = self.billing._jobs[ticket].reservation
            deadline = original.deadline_ns
            self.until(lambda: prepare.call_count > 0)
        self.assertEqual('preparing', self.billing._jobs[ticket].state)
        self.assertEqual([], self.launches())
        self.assertEqual(0, self.ledger._connection.execute(
            "SELECT COUNT(*) FROM account_billing_probe_requests WHERE state='admitted'").fetchone()[0])
        for handle in occupied:
            intake._release(handle)
        result = self.take(ticket)
        self.assertEqual('completed', result['probe'])
        self.assertEqual(deadline, original.deadline_ns)
        self.assertEqual(1, len(self.launches()))
        self.assertEqual(0, self.workers._charged)

    def test_P2_a_probe_tries_its_identity_observation_once_more_before_failing(self):
        # 0.3.2 requirement P2: right after the services restart, a first observation can
        # be refused; the probe observes once more (it spends nothing) and then completes.
        refused = self.refuse_observations(1)
        self.assertEqual('completed', self.take(self.begin())['probe'])
        self.assertEqual(1, len(refused))
        self.assertEqual(1, len(self.launches()))

    def test_C9d_a_recovered_request_for_a_settled_probe_reads_its_denial(self):
        self._fail_launch_once()
        with self.assertRaisesRegex(AccountError, '^probe_step_failed$'):
            self.take(self.begin())
        self.until(lambda: not self.billing._jobs)
        # The same request again reads its committed denial (the CLI turns it into the error), never
        # an invalid reply or a relaunch.
        again = self.take(self.begin())
        self.assertEqual(('denied', 'probe_step_failed', True), (again['probe'], again['reason_code'], again['known']))
        self.assertEqual([], self.launches())

    def test_C9d_settling_runs_no_callback(self):
        # No reentrant callback can run between the ticket check and the write: settling calls none.
        self._fail_launch_once()
        real_settle, real_authorize, during = self.billing._owner.settle_unlaunched, self.billing._owner._authorize, []
        state = {'settling': False}
        def settle(*args):
            state['settling'] = True
            try:
                return real_settle(*args)
            finally:
                state['settling'] = False
        def authorize(*args):
            during.append(state['settling'])
            return real_authorize(*args)
        self.enterContext(mock.patch.object(self.billing._owner, 'settle_unlaunched', side_effect=settle))
        self.enterContext(mock.patch.object(self.billing._owner, '_authorize', side_effect=authorize))
        with self.assertRaisesRegex(AccountError, '^probe_step_failed$'):
            self.take(self.begin())
        self.assertNotIn(True, during)

    def test_C9d_settling_works_when_the_permit_was_never_installed(self):
        # A step after the commit but before the permit is installed fails.
        real, calls = self.billing._owner._pool.discard, []
        def failing_once(handle):
            calls.append((self._admitted_rows(), dict(self.billing._owner._permits)))
            if len(calls) == 1:
                raise RuntimeError('fault before the permit')
            return real(handle)
        self.enterContext(mock.patch.object(self.billing._owner._pool, 'discard', side_effect=failing_once))
        with self.assertRaisesRegex(AccountError, '^probe_step_failed$'):
            self.take(self.begin())
        self.assertEqual((1, {}), calls[0])  # Admitted and committed, with no permit yet.
        self.until(lambda: all(s.current is None for s in self.workers._slots))
        self.assertEqual(0, self._admitted_rows())
        self.assertEqual([], self.launches())

    def test_C9d_a_discard_whose_cleanup_fails_still_answers(self):
        from codex_agents import billing_probe_worker
        self._fail_launch_once()
        self.enterContext(mock.patch.object(billing_probe_worker, '_remove', return_value=False))
        with self.assertRaisesRegex(AccountError, '^probe_preparation_unknown$'):
            self.take(self.begin())
        self.assertEqual([], self.launches())
        self.assertEqual(1, len([s for s in self.workers._slots if s.current is not None]))  # Kept.

    def test_C9d_a_failed_cleanup_request_is_asked_again(self):
        self._fail_launch_once()
        real, calls = self.billing._executions.discard, []
        def failing_once(*args):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('cleanup request failed')
            return real(*args)
        self.enterContext(mock.patch.object(self.billing._executions, 'discard', side_effect=failing_once))
        with self.assertRaisesRegex(AccountError, '^probe_step_failed$'):
            self.take(self.begin())
        self.until(lambda: not self.billing._jobs)
        self.assertEqual([], [s for s in self.workers._slots if s.current is not None])

    def test_C9d_a_cleanup_request_that_always_fails_still_answers(self):
        self._fail_launch_once()
        discard = self.enterContext(mock.patch.object(self.billing._executions, 'discard',
                                                      side_effect=RuntimeError('cleanup request failed')))
        with self.assertRaisesRegex(AccountError, '^probe_step_failed$'):
            self.take(self.begin())
        self.assertEqual([], self.launches())
        # Asked exactly three times, then kept: the job, its preparation and its worker stay held,
        # because the cleanup was never confirmed, and nothing asks again.
        for _ in range(20):
            self.service.drive_claims()
        self.assertEqual(3, discard.call_count)
        kept = list(self.billing._jobs.values())
        self.assertEqual(['unknown'], [j.state for j in kept])
        self.assertIsNotNone(kept[0].preparation)
        self.assertEqual(1, len([s for s in self.workers._slots if s.current is not None]))

    def test_C9d_a_committed_denial_whose_step_then_fails_finishes(self):
        # A pass, then a second probe inside the cooldown is denied and committed; a step after that
        # commit fails. The job still finishes and is dropped, holding no project place.
        self.take(self.begin())
        real, calls = self.billing._owner._pool.discard, []
        def failing_once(handle):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('fault after a committed denial')
            return real(handle)
        self.enterContext(mock.patch.object(self.billing._owner._pool, 'discard', side_effect=failing_once))
        with self.assertRaises(AccountError):
            self.take(self.begin(self.request('denied')), self.request('denied'))
        self.until(lambda: not self.billing._jobs)
        self.assertEqual({}, self.billing._owner._pending)
        # The second request's row is final: committed as reused (fresh billing) or denied (cooldown),
        # never admitted and never aborted. Either way it is a committed row that is not admitted.
        states = [r[0] for r in self.ledger._connection.execute(
            "SELECT references_json FROM account_billing_probe_requests WHERE state='committed'")]
        self.assertEqual(2, len(states), states)
        self.assertTrue(any('"probe":"reused"' in r or '"probe":"denied"' in r for r in states), states)
        self.assertEqual(0, self._admitted_rows())

    def test_C9d_a_kept_job_whose_worker_was_retired_does_not_fail_other_probes(self):
        # The completed probe's reply cannot be authorized after its worker was retired, so its job
        # is kept with a handle that no longer names a worker. A later probe waiting for a busy
        # worker is not failed by that stale handle.
        real = self.billing._executions.complete
        def complete_then_fail(*args):
            real(*args)
            raise RuntimeError('reply could not be authorized')
        with mock.patch.object(self.billing._executions, 'complete', side_effect=complete_then_fail):
            with self.assertRaises(AccountError):
                self.take(self.begin())
        kept = [j for j in self.billing._jobs.values() if j.state == 'unknown']
        self.assertEqual(1, len(kept))
        self.assertNotIn(kept[0].preparation, self.billing._executions._jobs)
        held = self.enterContext(mock.patch.object(self.workers, 'prepare',
            side_effect=billing_probe_worker.ProbeWorkerError('probe_worker_full')))
        _ticket = self.begin(self.request('waits'))  # Held open: the model stays busy.
        self.until(lambda: held.called)
        for _ in range(20):
            self.service.drive_claims()
        job = next(j for j in self.billing._jobs.values() if j.key[3] == 'waits')
        self.assertEqual('prepare', job.state)  # Still waiting for a worker, not failed.

    def test_H1a_a_failed_step_is_noted_without_a_fault_and_the_next_probe_is_still_taken(self):
        real = self.billing._executions.snapshot
        calls = []

        def failing_once(*args):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('a secret step detail')
            return real(*args)
        self.enterContext(mock.patch.object(self.billing._executions, 'snapshot', side_effect=failing_once))
        with self.assertRaisesRegex(AccountError, '^probe_step_failed$'):
            self.take(self.begin())
        self.until(lambda: not self.billing._jobs)
        view = self.billing.health.view()
        self.assertEqual((False, 0, 0), (view['faulted'], view['kept'], view['busy']))
        self.assertEqual(('probe_step_failed', 'RuntimeError'),
                         (view['last_failure']['cause'], view['last_failure']['type']))
        self.assertNotIn('secret', repr(view))
        self.assertFalse(self.billing._faulted)  # instrumentation never touches the operational flag
        self.take(self.begin(self.request('probe-after-health')), self.request('probe-after-health'))

    def test_a_probe_when_every_slot_is_taken_says_busy_and_launches_nothing(self):
        # Both of the account's slots are held (for example by runs an earlier version
        # left): the probe is refused as busy, not as unavailable.
        from codex_agents.account_claim_contracts import ClaimError
        with mock.patch.object(self.ledger, '_check_active_capacity_locked', side_effect=ClaimError('claim_busy')), \
                self.assertRaisesRegex(AccountError, '^probe_busy$'):
            self.take(self.begin())
        self.assertEqual([], self.launches())
        self.assertEqual(0, self.ledger._connection.execute(
            "SELECT COUNT(*) FROM account_billing_probe_requests WHERE state='admitted'").fetchone()[0])

    def test_a_probe_whose_admission_history_does_not_fit_says_so_and_launches_nothing(self):
        from codex_agents.admission_inputs import AdmissionCaptureError
        with mock.patch.object(self.claims._intake._views, 'capture_admission_inputs',
                               side_effect=AdmissionCaptureError('admission_capture_limit')), \
                self.assertRaisesRegex(AccountError, '^admission_capture_limit$'):
            self.take(self.begin())
        self.assertEqual([], self.launches())
        self.assertEqual(0, self.ledger._connection.execute(
            "SELECT COUNT(*) FROM account_billing_probe_requests WHERE state='admitted'").fetchone()[0])

    def test_held_model_does_not_block_another_project_observation_or_health(self):
        self.fixture.frames('claude', [fixtures.PROBE_INIT, {'sleep': 3}, fixtures.FAVOURABLE, fixtures.result_frame('OK')])
        ticket = self.begin()
        self.until(lambda: self.billing._jobs[ticket].state == 'offered'
                   and self.billing._jobs[ticket].supervisor.snapshot()['state'] == 'active')
        second_root = self.fixture.project.parent/'second-project'
        second_root.mkdir()
        second = self.ledger.register_project(second_root)
        self.contexts[second] = ObservationContext(str(second_root))
        request = self.request('second-identity', project=second, operation='account.observe_provider')
        start = time.monotonic()
        observed = self.take(self.begin(request), request)
        self.assertLess(time.monotonic()-start, 2.5)
        self.assertEqual('claude', observed['provider'])
        health = self.request('second-health', project=second, operation='account.health')
        self.assertTrue(decode_account_response(self.service.handle(encode_account_request(health), self.token), health)['transport_alive'])
        self.assertFalse(self.billing._jobs[ticket].supervisor.snapshot()['worker_returned'])
        self.take(ticket)

    def test_service_reply_contains_no_private_answer(self):
        self.fixture.frames('claude', [fixtures.PROBE_INIT, fixtures.FAVOURABLE, fixtures.result_frame('PRIVATE-ANSWER')])
        result = self.take(self.begin())
        self.assertNotIn('PRIVATE-ANSWER', json.dumps(result))

    def test_owner_budget_rotates_projects_fairly_when_one_project_queues_more_requests(self):
        for index in range(3):
            self.begin(self.request('loaded-'+str(index)))
        second_root = self.fixture.project.parent/'fair-second-project'
        second_root.mkdir()
        second = self.ledger.register_project(second_root)
        self.contexts[second] = ObservationContext(str(second_root))
        self.begin(self.request('other-project', project=second))
        scheduled = []
        with mock.patch.object(self.billing, '_step', side_effect=lambda ticket, job: scheduled.append(job.key)):
            self.billing.drive()
            self.billing.drive()
        self.assertEqual([self.fixture.project_id, second]*2, [key[0] for key in scheduled])
        self.assertNotEqual(scheduled[0][3], scheduled[2][3])


for _name in dir(_HomeAccountBillingJobTests):  # every other test of AccountBillingJobTests runs in test_account_billing_jobs
    if _name.startswith("test") and _name not in vars(AccountBillingJobTests):
        setattr(AccountBillingJobTests, _name, None)
del _HomeAccountBillingJobTests
