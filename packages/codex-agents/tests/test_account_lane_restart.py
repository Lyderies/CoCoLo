"""O0c M8-M10: an unknown execution faults its account lane, and the account restarts itself (H1c).

ANALYSIS-0.4.0-lifetime-caps.md Part 2: two unconfirmed signature executions stopped claims and
opens machine-wide (M8), two billing jobs left `unknown` gave `probe_full` for good (M9), and the one
probe worker kept after an unknown execution stopped probes machine-wide (M10). None of them faulted
its lane, so the self-restart never fired, and held work in one lane vetoed another lane's restart.

Requirement: an unknown execution in any account lane faults that lane (noted in its health), so the
self-restart restarts the account service at its next check; held unknown work never blocks another
lane's restart; after the restart claims, opens and probes work again with no owner action; and no
slot is freed while its child may still run: the restart waits until every child the lanes started
is proven gone, by the same evidence a normal release uses.

A restart here is what the collector does: the old account objects are abandoned with their threads,
and new ones are built on the same ledger.
"""
import contextlib
import subprocess
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_account_claim_jobs as claim_tests
from tests import test_bridge as bridge_fixtures
from tests.learning_support import trusted_tools
from tests.test_account_restart import IDLE, NOW, lane, lanes

from codex_agents import account_billing_admission, account_host, account_restart, bridge, billing_probe_worker
from codex_agents import account_ingress, account_observation_jobs, client_runtime, learning_store, signature_worker_pool
from codex_agents import signature_execution as execution
from codex_agents.account_api import (
    ACCOUNT_OPERATIONS, AccountError, AccountRequest, account_request_digest, decode_account_response,
    encode_account_request,
)
from codex_agents.account_billing_jobs import AccountBillingJobs, BillingJobLimits
from codex_agents.account_claim_jobs import AccountClaimJobs
from codex_agents.account_observation import AccountObservationOwner, ObservationContext
from codex_agents.account_observation_jobs import AccountObservationJobs, ObservationJobLimits
from codex_agents.account_service import AccountAuthorization, AccountOwnerViews, AccountService
from codex_agents.billing_probe_worker import BillingProbeWorkers, ProbeWorkerLimits, PROBE_SLOT_BYTES
from codex_agents.learning_store import COLLECTOR_RUNTIME_DIGEST
from codex_agents.owned_execution import OwnedExecutionRegistry
from codex_agents.signature_job_intake import SignatureIntakeLimits
from codex_agents.signature_worker_pool import SignatureWorkerLimits
from codex_agents.sql_read_budget import SQLReadLimits

SIGNATURE_WORKER = claim_tests.SIGNATURE_WORKER
WORKER_LIMITS = SignatureWorkerLimits(2, 4 * 1_048_576, 30_000_000_000, 10_000_000, 5_000_000_000)


def notes_of(**views):
    """Every lane healthy except the ones given (each a real lane's `view()`)."""
    return lanes(**views)


SERVICE_WORKER_NAMES = frozenset({'account-observation', 'signature-fixed-worker',
                                  'codex-agents-collector', 'account-ingress'})


class RestartTestCase(unittest.TestCase):
    """Install custody before even a partial setUp starts workers."""

    def _callSetUp(self):
        self.workers = AbandonedWorkers(self)
        self.addCleanup(self.workers.stop)
        super()._callSetUp()


class LaneRestartDecisionTests(RestartTestCase):
    def check(self, notes, children=lambda: []):
        return account_restart.check(lambda: notes, lambda: IDLE, None, now_ms=NOW, read_children=children)

    def test_M8_held_unknown_work_in_another_lane_never_blocks_a_restart(self):
        # The signature lane is stuck; billing and the probe worker keep unknown work of their own.
        notes = notes_of(signature=lane(faulted=True, kept=2), billing=lane(faulted=True, kept=2),
                         probe_worker=lane(faulted=True, kept=1), claims=lane(kept=2))
        decision = self.check(notes)
        self.assertEqual(('restart', 'signature'), (decision['action'], decision['lane']))
        # A stuck lane whose own kept work is elsewhere (H1c's C3 case) restarts as well.
        decision = self.check(notes_of(ingress=lane(faulted=True), billing=lane(kept=1)))
        self.assertEqual(('restart', 'ingress'), (decision['action'], decision['lane']))

    def test_M8_work_still_running_in_any_lane_still_waits(self):
        decision = self.check(notes_of(signature=lane(faulted=True, kept=1), claims=lane(busy=1)))
        self.assertEqual(('wait', {'claims': 1}), (decision['action'], decision['held']['lanes']))
        decision = self.check(notes_of(signature=lane(faulted=True, kept=1), observations=lane(queued=2)))
        self.assertEqual(('wait', {'observations': 2}), (decision['action'], decision['held']['lanes']))

    def test_M8_the_restart_waits_while_a_child_may_still_run_and_names_its_lane(self):
        notes = notes_of(signature=lane(faulted=True, kept=1))
        decision = self.check(notes, children=lambda: ['signature'])
        self.assertEqual(('wait', ['signature']), (decision['action'], decision['held']['children']))

        def broken():
            raise RuntimeError('cannot say')
        for children in (broken, None, lambda: 'signature', lambda: ['not_a_lane']):
            with self.subTest(children=children):
                decision = account_restart.check(lambda: notes, lambda: IDLE, None, now_ms=NOW,
                                                 **({} if children is None else {'read_children': children}))
                self.assertEqual('wait', decision['action'])
                self.assertEqual(['unknown'], decision['held']['children'])
        self.assertEqual('restart', self.check(notes)['action'])

    def test_M8_the_children_are_only_asked_about_once_a_restart_is_due(self):
        asked = []
        self.check(notes_of(), children=lambda: asked.append(1) or [])
        self.check(notes_of(signature=lane(faulted=True), claims=lane(busy=1)), children=lambda: asked.append(1) or [])
        self.assertEqual([], asked)

    def test_M3_status_names_each_process_still_held_and_the_next_step(self):
        # Review M3 (replacing "a child process of the … lane(s) may still be running"): the wait names
        # the process it waits for, how to check it, and what to do then.
        processes = [{'lane': 'signature', 'pid': 4242, 'why': 'not_reaped'},
                     {'lane': 'observations', 'pid': 5151, 'why': 'group_not_empty'},
                     {'lane': 'probe_worker', 'pid': None, 'why': 'no_handle'}]
        decision = {'action': 'wait', 'lane': 'signature', 'cause': 'signature_execution_unconfirmed',
                    'held': {'run_slots': [], 'probes': [], 'lanes': {},
                             'children': ['observations', 'probe_worker', 'signature'], 'processes': processes}}
        text = ' '.join(client_runtime._restart_attention(decision))
        self.assertIn('signature_execution_unconfirmed', text)
        self.assertIn('signature helper process 4242 has not exited (check: ps -p 4242)', text)
        self.assertIn('a process is still in the group of observation process 5151 (check: pgrep -g 5151)', text)
        self.assertIn('the probe worker lane may have started a process whose id it does not have', text)
        self.assertIn('once nothing is listed, restart the collector (./setup.sh repairs it)', text)
        self.assertNotIn('may still be running', text)
        # Without process details (an older decision), it still says what to do.
        bare = {**decision, 'held': {**decision['held'], 'processes': None}}
        self.assertIn('restart the collector', ' '.join(client_runtime._restart_attention(bare)))

    def test_M3_the_processes_the_lanes_name_reach_the_decision(self):
        notes = notes_of(signature=lane(faulted=True, kept=1))
        named = {'signature': [{'pid': 4242, 'why': 'not_reaped'}], 'probe_worker': [{'pid': None, 'why': 'no_handle'}]}
        decision = self.check(notes, children=lambda: named)
        self.assertEqual(('wait', ['probe_worker', 'signature']), (decision['action'], decision['held']['children']))
        self.assertEqual([{'lane': 'probe_worker', 'pid': None, 'why': 'no_handle'},
                          {'lane': 'signature', 'pid': 4242, 'why': 'not_reaped'}], decision['held']['processes'])
        for bad in ({'signature': [{'pid': 'x', 'why': 'not_reaped'}]}, {'signature': [{'pid': 1, 'why': 'other'}]},
                    {'signature': 'pid'}):
            with self.subTest(bad=bad):
                decision = self.check(notes, children=lambda bad=bad: bad)
                self.assertEqual(('wait', ['unknown']), (decision['action'], decision['held']['children']))
        self.assertEqual('restart', self.check(notes, children=lambda: {'signature': []})['action'])


class Unproven:
    """A retained execution context that proves nothing (as a corrupted or foreign one would)."""


class AbandonedWorkers:
    """Test-only custody of worker handles, released only after the test body."""

    def __init__(self, test):
        self.test = test
        # Keep real synchronization semantics until cleanup, including anonymous parking events.
        real_threading = threading
        self.worker_events, self.worker_threads, self.ingresses = [], [], []
        self.releasing_workers = False

        def event():
            result = real_threading.Event()
            self.worker_events.append(result)
            if self.releasing_workers:
                result.set()
            return result

        def thread(*args, **kwargs):
            result = real_threading.Thread(*args, **kwargs)
            if result.name in SERVICE_WORKER_NAMES:
                self.worker_threads.append(result)
                owner = getattr(kwargs.get('target'), '__self__', None)
                if result.name == 'account-ingress' and hasattr(owner, 'request_close'):
                    self.ingresses.append(owner)
            return result

        local_threading = types.SimpleNamespace(**vars(real_threading))
        local_threading.Event, local_threading.Thread = event, thread
        for module in (signature_worker_pool, account_observation_jobs, learning_store,
                       account_ingress, billing_probe_worker, sys.modules[__name__]):
            test.enterContext(mock.patch.object(module, 'threading', local_threading))

    def stop(self, gates=lambda: ()):
        # Keep the abandonment/custody assertions intact until the test body has finished.
        # A collector exits its process; this in-process fixture instead releases its held events.
        for gate in gates():
            gate.set()
        for ingress in self.ingresses:
            ingress.request_close()
        self.releasing_workers = True
        for event in self.worker_events:
            event.set()  # stop/cancellation flags and the anonymous retained/fault parking events
        deadline = time.monotonic() + 10
        for thread in self.worker_threads:
            if thread.ident is not None:
                thread.join(max(0, deadline - time.monotonic()))
        self.test.assertFalse(any(thread.is_alive() for thread in self.worker_threads),
                              'abandoned service workers did not stop')


@unittest.skipUnless(SIGNATURE_WORKER, 'needs the macOS sandbox-exec policy or Linux')
class SignatureLaneRestartTests(RestartTestCase):
    __why_not_scenario__ = "Real lane jobs and owned children, with adverse cleanup injected at the proof boundary."
    """M8 with real signature workers and claims (the claims harness of test_account_claim_jobs)."""

    def setUp(self):
        workers = self.workers
        self.claims = claim_tests.AccountClaimJobTests('test_C5_a_submitted_claim_is_busy_in_the_lane_notes')
        self.addCleanup(lambda: self.assertTrue(self.claims.doCleanups()))
        # Registered before setUp so partially bootstrapped pools stop before stores close.
        self.addCleanup(workers.stop, lambda: getattr(self.claims, 'gates', ()))
        self.claims.setUp()

    def drive_until(self, jobs, condition, timeout=20):
        end = time.monotonic() + timeout
        while not condition():
            jobs.drive()
            self.assertLess(time.monotonic(), end, 'the claims lane did not progress')
            time.sleep(.005)

    def two_unconfirmed(self):
        """Two claims, one per project, whose executions end with their cleanup unconfirmed (the helper
        root reaped, but the confirmation failed then): both signature workers stay held."""
        c = self.claims
        other, launch = c.other_project()
        real, failing = execution._cleanup_process, [True]
        with mock.patch.object(execution, '_cleanup_process',
                               side_effect=lambda context: False if failing[0] else real(context)):
            c.begin()
            c.begin(c.request('other', project=other, launch=launch))
            self.drive_until(c.jobs, lambda: c.jobs._pool.health.view()['kept'] >= 2)
            failing[0] = False
        c.jobs.drive()
        self.addCleanup(self.remove_scratch, c.jobs._pool)
        return other, launch

    @staticmethod
    def remove_scratch(pool):
        import shutil
        for slot in pool._slots:
            context = getattr(slot, 'retained', None)
            scratch = getattr(context, 'scratch', None)
            if scratch is not None:
                shutil.rmtree(scratch, ignore_errors=True)

    def restarted(self):
        """New claim jobs and service on the same ledger, as the next collector builds them."""
        c = self.claims
        c.ledger._signature_job_intake = None  # the next collector's ledger has no intake yet
        views = AccountOwnerViews(c.ledger)
        jobs = AccountClaimJobs(views, SignatureIntakeLimits(2, 2, 128, 262_144, 2), WORKER_LIMITS,
                                SQLReadLimits(10_000, 1000, 1_048_576), allow_unleased_claim_reference=True)
        jobs.bootstrap()

        def authorize(request, context):
            if context is not c.token:
                return None
            return AccountAuthorization(request.project_id, COLLECTOR_RUNTIME_DIGEST, account_request_digest(request),
                                        'host', ACCOUNT_OPERATIONS, 'a' * 64)
        service = AccountService(COLLECTOR_RUNTIME_DIGEST, views, authorizer=authorize, claim_jobs=jobs,
                                 allow_unleased_claim_reference=True)

        def stop():
            jobs.request_close()
            end = time.monotonic() + 10
            while not jobs.drain():
                self.assertLess(time.monotonic(), end, 'the restarted workers did not drain')
                time.sleep(.002)
            service.close()
        self.addCleanup(stop)
        return jobs, service

    def pump(self, jobs, service, ticket):
        end = time.monotonic() + 20
        while True:
            jobs.drive()
            raw = service.take_claim_reply(ticket)
            if raw is not None:
                return raw
            self.assertLess(time.monotonic(), end, 'the claim did not finish')
            time.sleep(.002)

    def test_M8_two_unconfirmed_signature_executions_restart_the_account_and_a_claim_succeeds(self):
        c = self.claims
        other, launch = self.two_unconfirmed()
        pool = c.jobs._pool
        signature, claims = pool.health.view(), c.jobs.health.view()
        # The lane is faulted (noted in its health), its two jobs kept; the claims waiting on them are
        # kept too, never counted as running work.
        self.assertEqual((True, 2, 0), (signature['faulted'], signature['kept'], signature['busy']))
        self.assertEqual('signature_execution_unconfirmed', signature['last_failure']['cause'])
        self.assertEqual((2, 0), (claims['kept'], claims['busy']))
        # A claim that could only wait for a worker that never frees is refused at once (retryable),
        # so it never holds the restart.
        request = c.request('third')
        raw = c.begin(request)
        self.assertIsInstance(raw, bytes)
        with self.assertRaises(AccountError) as refused:
            decode_account_response(raw, request)
        self.assertEqual('claim_unavailable', refused.exception.reason_code)
        # The self-restart's first check restarts it: the children both executions started are proven
        # gone (each helper root reaped inside the no-fork boundary).
        self.assertEqual([], account_host.unended_children(pool, None))
        notes = notes_of(signature=pool.health.view(), claims=c.jobs.health.view())
        decision = account_restart.check(lambda: notes, lambda: IDLE, None, now_ms=NOW,
                                         read_children=lambda: account_host.unended_children(pool, None))
        self.assertEqual(('restart', 'signature', 'signature_execution_unconfirmed'),
                         (decision['action'], decision['lane'], decision['cause']))
        # After the restart both projects claim again, with no owner action.
        jobs, service = self.restarted()
        for request in (c.request('after-restart'), c.request('other-after-restart', project=other, launch=launch)):
            with self.subTest(project=request.project_id):
                ticket = service.begin(encode_account_request(request), c.token)
                self.assertEqual('claimed', decode_account_response(self.pump(jobs, service, ticket), request)['state'])

    def test_M8_an_execution_whose_child_cannot_be_proven_gone_holds_the_restart(self):
        c = self.claims
        with mock.patch.object(execution, '_execute_signature_job',
                               side_effect=execution.SignatureExecutionUnconfirmed(Unproven())):
            c.begin()
            self.drive_until(c.jobs, lambda: c.jobs._pool.health.view()['kept'] >= 1)
        c.jobs.drive()  # the owner sees it unconfirmed
        pool = c.jobs._pool
        self.assertTrue(pool.health.view()['faulted'])
        self.assertEqual(['signature'], account_host.unended_children(pool, None))
        notes = notes_of(signature=pool.health.view(), claims=c.jobs.health.view())
        decision = account_restart.check(lambda: notes, lambda: IDLE, None, now_ms=NOW,
                                         read_children=lambda: account_host.unended_children(pool, None))
        self.assertEqual(('wait', ['signature']), (decision['action'], decision['held']['children']))

    def test_M8_a_spawn_that_may_have_started_a_child_is_never_proven_gone(self):
        context = execution._Context(None, None, 1, threading.Event(), 1, 1)
        context.spawn_ambiguous = True
        self.assertFalse(execution.children_ended(context))
        context.spawn_ambiguous = False
        self.assertTrue(execution.children_ended(context))  # nothing was started, or every root was reaped
        context.process = object()  # a root this execution started and never confirmed
        self.assertFalse(execution.children_ended(context))

    @requirements('H1c-3')
    def test_N4_a_retained_root_ended_by_the_proof_has_its_pipes_closed(self):
        # Review N4: a root the execution left unreaped with its pipes open is ended by the proof, and
        # once proven its pipes are closed, so dropping the Popen leaves no open file behind.
        import sys as system
        context = execution._Context(None, None, 1, threading.Event(), 1, 1)
        process = subprocess.Popen(['/bin/sleep', '60'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   start_new_session=True)
        self.addCleanup(lambda: process.poll() is None and (process.kill(), process.wait(timeout=5)))
        context.process, context.no_fork_from_exec = process, system.platform == 'darwin'
        end = time.monotonic() + 10
        while execution.unproven_children(context):
            self.assertLess(time.monotonic(), end)
            time.sleep(.02)
        self.assertIsNotNone(process.returncode)
        self.assertTrue(process.stdin.closed and process.stdout.closed)

    def test_M8_an_ordinary_execution_in_flight_is_not_proven_gone(self):
        c = self.claims
        gate, started, patcher = c.gate_first_project()
        with patcher:
            c.begin()
            c.jobs.drive()
            self.assertTrue(started.wait(5))
            self.assertEqual(['signature'], account_host.unended_children(c.jobs._pool, None))
            gate.set()


    def restart_and_claim(self):
        c = self.claims
        pool = c.jobs._pool
        self.addCleanup(self.remove_scratch, pool)
        notes = notes_of(signature=pool.health.view(), claims=c.jobs.health.view())
        decision = account_restart.check(lambda: notes, lambda: IDLE, None, now_ms=NOW,
                                         read_children=lambda: account_host.unended_children(pool, None))
        self.assertEqual(('restart', 'signature'), (decision['action'], decision['lane']), decision)
        jobs, service = self.restarted()
        request = c.request('after-restart')
        ticket = service.begin(encode_account_request(request), c.token)
        self.assertEqual('claimed', decode_account_response(self.pump(jobs, service, ticket), request)['state'])

    def until_proven(self, pool, timeout=15):
        end = time.monotonic() + timeout
        while account_host.unended_children(pool, None):
            self.assertLess(time.monotonic(), end, account_host.unended_processes(pool, None))
            time.sleep(.05)

    def test_M1_a_helper_that_exited_before_reporting_ready_is_proven_gone_and_the_restart_comes(self):
        # Review M1 (R3): the root was reaped by this process but never reported ready. It ran under the
        # sandbox that refuses every new process from the moment sandbox-exec applied it (macOS), or its
        # group and session are empty once it was reaped (Linux): nothing of it can remain.
        c = self.claims
        with mock.patch.object(execution, '_BOOTSTRAP', 'raise SystemExit(3)\n'):
            c.begin()
            self.drive_until(c.jobs, lambda: c.jobs._pool.health.view()['kept'] >= 1)
        c.jobs.drive()
        slot = next(s for s in c.jobs._pool._slots if s.retained is not None)
        process = slot.retained.process
        self.assertIsNotNone(process.returncode)  # reaped, never guarded
        self.assertFalse(slot.retained.guarded)
        self.assertEqual([], account_host.unended_children(c.jobs._pool, None))
        # Review N4: once proven, its pipes are closed (no ResourceWarning for a dropped Popen).
        self.assertTrue(all(stream is None or stream.closed for stream in (process.stdin, process.stdout)))
        self.restart_and_claim()

    def test_M1_a_helper_whose_birth_check_failed_is_ended_and_proven_gone(self):
        # The birth check failed, so the execution never identified its root and left it unreaped
        # (unconfirmed). The proof ends that root (this process's own unreaped child) and then proves it.
        c = self.claims
        with mock.patch.object(execution, 'process_record', return_value=None):
            c.begin()
            self.drive_until(c.jobs, lambda: c.jobs._pool.health.view()['kept'] >= 1)
        c.jobs.drive()
        slot = next(s for s in c.jobs._pool._slots if s.retained is not None)
        self.assertIsNone(slot.retained.tree)
        self.until_proven(c.jobs._pool)
        self.assertIsNotNone(slot.retained.process is None or slot.retained.process.returncode)
        self.restart_and_claim()

    def test_M2_a_helper_whose_fork_failed_leaves_no_child_and_no_held_worker(self):
        # Review M2 (R4b): Popen failed before creating a child (fork refused): no child exists, so the
        # job ends as an ordinary failure, nothing is kept and the next claim needs no restart.
        c = self.claims
        request = c.request()
        with mock.patch.object(subprocess.Popen, '_execute_child',
                               side_effect=BlockingIOError(11, 'Resource temporarily unavailable')):
            raw = c.pump(c.begin(request))
        with self.assertRaises(AccountError):
            decode_account_response(raw, request)
        view = c.jobs._pool.health.view()
        self.assertEqual((False, 0), (view['faulted'], view['kept']))
        retry = c.request('retry')
        self.assertEqual('claimed', decode_account_response(c.pump(c.begin(retry)), retry)['state'])

    def test_M2_a_spawn_interrupted_or_with_its_child_unreaped_stays_in_doubt(self):
        from codex_agents.process_tree import create_child
        for error, created, child_left in ((BlockingIOError(11, 'again'), False, False),
                                           (KeyboardInterrupt(), False, True)):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(subprocess.Popen, '_execute_child', side_effect=error):
                    process, raised, left = create_child(subprocess.Popen, ['/bin/echo'], {})
                self.assertIsNone(process)
                self.assertIs(error, raised)
                self.assertEqual(child_left, left)
        process, raised, left = create_child(subprocess.Popen, ['/nonexistent/x'], {'start_new_session': True})
        self.assertEqual((None, FileNotFoundError, False), (process, type(raised), left))  # reaped by Popen
        process, raised, left = create_child(subprocess.Popen, ['/bin/echo'], {'stdout': subprocess.DEVNULL})
        self.assertEqual((None, True), (raised, left))
        process.wait(5)


@unittest.skipUnless(SIGNATURE_WORKER, 'original fixed macOS signature worker guard')
class BillingLaneRestartTests(RestartTestCase):
    __why_not_scenario__ = "Real lane jobs and owned children, with adverse cleanup injected at the proof boundary."
    """M9 and M10 with the real billing phases and a fake Claude (the test_account_billing_jobs fixture)."""

    def setUp(self):
        workers = self.workers
        self.fixture = bridge_fixtures.BridgeTestCase(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        # After abandon callbacks, before bridge teardown; also covers a failed build().
        self.addCleanup(workers.stop)
        self.fixture.admit('claude')
        self.ledger = self.fixture.ledger
        self.runtime, self.token = 'a' * 64, object()
        self.contexts = {self.fixture.project_id: ObservationContext(str(self.fixture.project.resolve()))}
        self.fixture.frames('claude', [bridge_fixtures.PROBE_INIT, bridge_fixtures.FAVOURABLE,
                                       bridge_fixtures.result_frame('OK')])
        self.services = self.build()

    def build(self):
        """The account's billing phases as AccountServiceHost builds them: two probe jobs per project (M9's
        limit) and one probe worker per machine (M10's), both scaled to the test."""
        # A restarted collector opens its own ledger, with no account owners registered on it yet.
        for owner in ('_signature_job_intake', '_observation_owner', '_billing_admission_owner'):
            setattr(self.ledger, owner, None)
        views = AccountOwnerViews(self.ledger)
        limits = SQLReadLimits(100_000, 1000, 2 * 1_048_576)
        claims = AccountClaimJobs(views, SignatureIntakeLimits(4, 2, 512, 262_144, 4), WORKER_LIMITS, limits)
        observations = AccountObservationJobs(AccountObservationOwner(views, limits), ObservationJobLimits(4, 8, 2, 2))
        workers = BillingProbeWorkers(OwnedExecutionRegistry(), ProbeWorkerLimits(2, 2 * PROBE_SLOT_BYTES))
        billing = AccountBillingJobs(claims, observations, workers, BillingJobLimits(4, 2, 4))
        claims.bootstrap()
        observations.bootstrap()

        def authorize(request, context):
            if context is not self.token or request.project_id not in self.contexts:
                return None
            return AccountAuthorization(request.project_id, self.runtime, account_request_digest(request),
                                        'host', ACCOUNT_OPERATIONS, 'b' * 64,
                                        observation_context=self.contexts[request.project_id])
        service = AccountService(self.runtime, views, authorizer=authorize, claim_jobs=claims,
                                 observation_jobs=observations)
        services = {'claims': claims, 'observations': observations, 'workers': workers, 'billing': billing,
                    'service': service}
        self.addCleanup(self.abandon, services)
        return services

    def abandon(self, services):
        """Stop what can stop; a stuck worker is left as the collector leaves it."""
        for name in ('billing', 'claims', 'observations'):
            try:
                services[name].request_close()
            except Exception:
                pass
        try:
            services['workers'].close()
        except Exception:
            pass
        end = time.monotonic() + 10
        while time.monotonic() < end:
            try:
                for notice in services['claims']._pool.poll():
                    services['claims']._pool.discard(notice.handle)
                services['observations'].drain()
            except Exception:
                break
            if not any(s.thread is not None and s.thread.is_alive() for s in services['observations']._slots):
                break
            time.sleep(.005)
        services['service'].close()

    def request(self, identity):
        return AccountRequest(1, 'account.billing_probe', identity, self.fixture.project_id, self.runtime, {})

    def take(self, identity, services=None):
        services = services or self.services
        service, request = services['service'], self.request(identity)
        ticket = service.begin(encode_account_request(request), self.token)
        end = time.monotonic() + 30
        while type(ticket) is not bytes:
            raw = service.take_claim_reply(ticket)
            if raw is not None:
                ticket = raw
                break
            service.drive_claims()
            self.assertLess(time.monotonic(), end, 'the probe did not answer')
            time.sleep(.005)
        return decode_account_response(ticket, request)

    def refusal(self, identity, services=None):
        with self.assertRaises(AccountError) as refused:
            self.take(identity, services)
        return refused.exception.reason_code

    def drive_until(self, condition, services=None, timeout=20):
        services = services or self.services
        end = time.monotonic() + timeout
        while not condition():
            services['service'].drive_claims()
            self.assertLess(time.monotonic(), end, 'the billing lane did not progress')
            time.sleep(.005)

    def lane_notes(self, services=None):
        services = services or self.services
        return notes_of(signature=services['claims']._pool.health.view(), claims=services['claims'].health.view(),
                        observations=services['observations'].health.view(),
                        billing=services['billing'].health.view(), probe_worker=services['workers'].health.view())

    def assert_restarts(self, lane_name):
        services = self.services
        children = account_host.unended_children(services['claims']._pool, services['workers'])
        self.assertEqual([], children)
        decision = account_restart.check(lambda: self.lane_notes(), self.ledger.machine_idle, None, now_ms=NOW,
                                         read_children=lambda: children)
        self.assertEqual(('restart', lane_name), (decision['action'], decision['lane']), decision)

    def admitted(self):
        return self.ledger._connection.execute(
            "SELECT COUNT(*) FROM account_billing_probe_requests WHERE state='admitted'").fetchone()[0]

    def test_M9_two_unknown_billing_jobs_in_a_project_restart_the_account_and_a_probe_succeeds(self):
        # Each preparation made its workspace, then failed, and the workspace could not be removed:
        # the job is kept unknown with its worker (P1: kept, not recycled).
        with mock.patch.object(bridge, '_private_file', side_effect=RuntimeError('unexpected')), \
                mock.patch.object(billing_probe_worker, '_remove', return_value=False):
            for identity in ('held-1', 'held-2'):
                self.assertEqual('probe_preparation_unknown', self.refusal(identity))
        # Today: the project's two jobs are taken for good.
        self.assertEqual('probe_full', self.refusal('third'))
        billing = self.services['billing'].health.view()
        self.assertEqual((True, 2), (billing['faulted'], billing['kept']))
        self.assertTrue(self.services['workers'].health.view()['faulted'])
        self.assert_restarts('billing')
        self.services = self.build()
        answer = self.take('after-restart')
        self.assertEqual('completed', answer['probe'])

    def fail_workspace_removal_after_the_probe_ran(self, stack):
        """The probe ran and its child was confirmed gone, then its workspace could not be removed."""
        real_run, ran = bridge._run_claude_billing_probe, []

        def run(*args, **kwargs):
            outcome = real_run(*args, **kwargs)
            ran.append(1)
            return outcome
        real_remove = billing_probe_worker._remove

        def remove(workspace):
            if ran:
                ran.clear()
                return False
            return real_remove(workspace)
        stack.enter_context(mock.patch.object(bridge, '_run_claude_billing_probe', side_effect=run))
        stack.enter_context(mock.patch.object(billing_probe_worker, '_remove', side_effect=remove))

    def fail_handoff_after_issue(self, stack):
        """The execution ticket was issued, then handing it to the worker failed: no child started."""
        registry = self.services['workers']._registry
        stack.enter_context(mock.patch.object(registry, '_handoff_worker', side_effect=RuntimeError('handoff')))

    def unknown_probe(self, make_unknown):
        with contextlib.ExitStack() as stack:
            make_unknown(stack)
            reason = self.refusal('held')
        self.assertIn(reason, {'probe_step_failed', 'probe_unavailable', 'probe_worker_failed'})
        self.assertTrue(self.services['workers'].health.view()['faulted'])

    def restart_after_unknown_probe(self, make_unknown):
        self.unknown_probe(make_unknown)
        # Its child is proven gone (or never started), so its admitted row is settled: it no longer
        # holds the machine's probe capacity or vetoes the restart.
        self.drive_until(lambda: self.admitted() == 0)
        self.assertEqual([], self.ledger.machine_idle()['probes'])
        self.assert_restarts('billing')
        self.services = self.build()

    def completes_after_the_restart(self):
        # Two product rules, not held slots, are passed here for a probe that never ran: the five-minute
        # cooldown after an admitted probe (test_M10_the_cooldown_still_applies_after_the_restart), and the
        # account's one bootstrap admission, which that admission spent (an earlier run's billing reading
        # stands in).
        self.seed_billing(minutes_ago=10)
        with mock.patch.object(account_billing_admission, 'PROBE_COOLDOWN_MS', 0):
            answer = self.take('after-restart')
            self.assertEqual('completed', answer['probe'], answer)

    def seed_billing(self, *, minutes_ago):
        from codex_agents.providers import claude_rate_limit_records
        identity = self.ledger._connection.execute(
            "SELECT content FROM records WHERE project_id=? AND record_type='provider_identity' "
            "ORDER BY rowid DESC LIMIT 1", (self.fixture.project_id,)).fetchone()[0]
        fingerprint = __import__('json').loads(bytes(identity))['account_fingerprint']
        observed = time.time_ns() // 1_000_000 - minutes_ago * 60_000
        records = claude_rate_limit_records({'status': 'allowed', 'isUsingOverage': False,
            'overageStatus': 'rejected', 'overageDisabledReason': 'org_level_disabled'},
            account_fingerprint=fingerprint, observed_at_ms=observed)
        self.ledger._store_provider_observations(self.fixture.project_id, records, timestamp=observed)

    def billing_records(self):
        return self.ledger._connection.execute(
            "SELECT COUNT(*) FROM records WHERE record_type='provider_billing'").fetchone()[0]

    def test_M10_M5_an_unknown_probe_execution_keeps_its_records_restarts_and_the_next_probe_reuses_them(self):
        # Review M5: the probe ran and returned its records; only its workspace could not be removed.
        # Its child is proven gone, so its records are committed with its row (nothing is seeded here).
        self.assertEqual(0, self.billing_records())
        self.restart_after_unknown_probe(self.fail_workspace_removal_after_the_probe_ran)
        row = self.ledger._connection.execute(
            "SELECT state, references_json FROM account_billing_probe_requests").fetchone()
        self.assertEqual('committed', row[0])
        self.assertEqual('completed', __import__('json').loads(row[1])['probe'])
        self.assertGreaterEqual(self.billing_records(), 1)
        answer = self.take('after-restart')  # no cooldown or billing patched
        self.assertEqual('reused', answer['probe'], answer)
        self.assertEqual(1, len([i for i in self.fixture.invocations('claude') if i['argv'][0] == '-p']))
        # A replay of the lost request reads its kept answer.
        known = self.take('held')
        self.assertEqual(('completed', True), (known['probe'], known['known']))

    def test_M10_a_ticket_issued_but_never_handed_off_restarts_the_account_and_a_probe_succeeds(self):
        self.restart_after_unknown_probe(self.fail_handoff_after_issue)
        self.completes_after_the_restart()

    def test_M10_the_cooldown_still_applies_after_the_restart(self):
        self.restart_after_unknown_probe(self.fail_handoff_after_issue)
        answer = self.take('after-restart')
        self.assertEqual(('denied', 'probe_cooldown'), (answer['probe'], answer['reason_code']))

    def busy_once(self, owner, name):
        """`owner.name` refused once as a held ledger lock refuses (sql_read_busy), then as it was."""
        from codex_agents.sql_read_budget import SQLReadError
        real, calls = getattr(owner, name), []

        def busy_once(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise SQLReadError('sql_read_busy')
            return real(*args, **kwargs)
        return calls, mock.patch.object(owner, name, side_effect=busy_once)

    def test_R1_a_settlement_refused_by_a_busy_ledger_is_retried_and_the_restart_comes(self):
        # Review H1 (R1): one refusal must not stop settlement for good.
        calls, patcher = self.busy_once(self.services['billing']._owner, 'settle_ended')
        with patcher:
            self.unknown_probe(self.fail_handoff_after_issue)
            self.drive_until(lambda: self.admitted() == 0)
        self.assertEqual(2, len(calls))
        self.assert_restarts('billing')

    def test_R1_a_record_commit_refused_by_a_busy_ledger_is_retried_and_the_restart_comes(self):
        calls, patcher = self.busy_once(self.services['billing']._executions, 'complete_ended')
        with patcher:
            self.unknown_probe(self.fail_workspace_removal_after_the_probe_ran)
            self.drive_until(lambda: self.admitted() == 0)
        self.assertEqual(2, len(calls))
        self.assertGreaterEqual(self.billing_records(), 1)
        self.assert_restarts('billing')

    def test_M2_a_probe_whose_client_could_not_be_executed_is_settled_and_the_restart_comes(self):
        # Review M2 (R4): Popen raised FileNotFoundError after reaping its child (an exec failure): no
        # child exists, so the probe is settled and its worker does not hold the restart.
        real = subprocess.Popen._execute_child

        def vanished(popen, args, *rest, **options):
            if Path(str(args[0])).name == 'claude' and list(args)[1:2] == ['-p']:  # the probe's model only
                args = ['/nonexistent/claude-updated-away', *args[1:]]
                failed.append(1)
            return real(popen, args, *rest, **options)
        failed = []
        with mock.patch.object(subprocess.Popen, '_execute_child', vanished):
            self.take_or_refusal('held')
        self.assertEqual([1], failed)  # the probe reached its launch, and the exec failed
        self.drive_until(lambda: self.admitted() == 0)
        self.assertEqual([], account_host.unended_children(self.services['claims']._pool, self.services['workers']))
        decision = account_restart.check(lambda: self.lane_notes(), self.ledger.machine_idle, None, now_ms=NOW,
                                         read_children=lambda: [])
        self.assertNotEqual('wait', decision['action'], decision)

    def take_or_refusal(self, identity):
        try:
            return self.take(identity)
        except AccountError as refused:
            return refused.reason_code

    def unconfirmed_tree(self, *, recheck_too):
        """The probe's tree is not confirmed empty when its run ends (the real cleanup still ran). With
        `recheck_too`, every later look finds it not ended either (review N2's re-check refused too)."""
        from codex_agents.process_tree import ProcessTree
        real = ProcessTree.cleanup_after_owned_wait

        def unconfirmed(tree, process):
            real(tree, process)
            return False

        def make_unknown(stack):
            stack.enter_context(mock.patch.object(ProcessTree, 'cleanup_after_owned_wait', autospec=True,
                                                  side_effect=unconfirmed))
        if recheck_too:
            self.enterContext(mock.patch.object(ProcessTree, 'ended_after_reap', autospec=True, return_value=False))
        return make_unknown

    def test_M10_a_probe_whose_child_may_still_run_is_never_settled_and_holds_the_restart(self):
        self.unknown_probe(self.unconfirmed_tree(recheck_too=True))
        for _ in range(50):
            self.services['service'].drive_claims()
        self.assertEqual(1, self.admitted())
        self.assertEqual(['probe_worker'],
                         account_host.unended_children(self.services['claims']._pool, self.services['workers']))
        decision = account_restart.check(lambda: self.lane_notes(), self.ledger.machine_idle, None, now_ms=NOW,
                                         read_children=lambda: ['probe_worker'])
        self.assertEqual('wait', decision['action'])

    @requirements('M10', 'H1c-1')
    def test_N2_a_probe_tree_not_confirmed_at_its_end_is_checked_again_settled_and_the_restart_comes(self):
        # Review N2: one snapshot said the tree was not empty when the run ended; looking again (its group
        # and session empty and no process carrying its run tag) proves it, so the row is settled.
        self.unknown_probe(self.unconfirmed_tree(recheck_too=False))
        self.drive_until(lambda: self.admitted() == 0)
        self.assertEqual([], account_host.unended_children(self.services['claims']._pool, self.services['workers']))
        self.assert_restarts('billing')

    @requirements('M10', 'H1c-1')
    def test_N2_a_wait_on_an_admitted_probe_names_its_process_and_the_next_step(self):
        self.unknown_probe(self.unconfirmed_tree(recheck_too=True))
        for _ in range(20):
            self.services['service'].drive_claims()
        decision = account_restart.check(
            lambda: self.lane_notes(), self.ledger.machine_idle, None, now_ms=NOW, read_children=lambda: [],
            read_held=lambda: account_host.held_processes(self.services['workers']))
        self.assertEqual('wait', decision['action'])
        self.assertEqual([self.fixture.project_id], decision['held']['probes'])
        (item,) = decision['held']['processes']
        self.assertEqual(('probe_worker', 'tree_not_confirmed'), (item['lane'], item['why']))
        text = ' '.join(client_runtime._restart_attention(decision))
        self.assertIn(f"probe model process {item['pid']} was not confirmed ended with every process it started "
                      f"(check: pgrep -g {item['pid']})", text)
        self.assertIn('it checks again every minute and settles the probe once nothing is listed', text)

    @requirements('M10', 'H1c-1')
    def test_N2_status_names_a_held_probe_process(self):
        decision = {'action': 'wait', 'lane': 'probe_worker', 'cause': 'probe_worker_failed',
                    'held': {'run_slots': [], 'probes': ['prj_' + '1' * 32], 'lanes': {},
                             'processes': [{'lane': 'probe_worker', 'pid': 4242, 'why': 'not_reaped'}]}}
        text = ' '.join(client_runtime._restart_attention(decision))
        self.assertIn('probes in project(s) prj_' + '1' * 32, text)
        self.assertIn('probe model process 4242 has not exited (check: ps -p 4242)', text)
        self.assertIn('it checks again every minute and settles the probe once nothing is listed; '
                      'if one stays listed, it is a leftover model process you can stop (kill 4242)', text)

    @requirements('S12-N3')
    def test_N3_records_that_cannot_be_committed_fall_back_to_a_denial_after_a_few_tries(self):
        # Review N3: an error that is not a busy ledger (here a contract refusal) is retried a few times,
        # then the probe is settled as a denial and the failure noted.
        from codex_agents.contracts import ContractError
        calls = []

        def refused(handle):
            calls.append(1)
            raise ContractError('learning record is oversized')
        with mock.patch.object(self.services['billing']._executions, 'complete_ended', side_effect=refused):
            self.unknown_probe(self.fail_workspace_removal_after_the_probe_ran)
            self.drive_until(lambda: self.admitted() == 0)
        self.assertEqual(3, len(calls))
        row = self.ledger._connection.execute("SELECT state, references_json FROM account_billing_probe_requests").fetchone()
        self.assertEqual(('committed', 'denied'), (row[0], __import__('json').loads(row[1])['probe']))
        self.assertEqual('probe_records_unkept', self.services['billing'].health.view()['last_failure']['cause'])


class ObservationGroupTests(RestartTestCase):
    __why_not_scenario__ = "Real lane jobs and owned children, with adverse cleanup injected at the proof boundary."
    @requirements('S12-N1')
    def test_N1_a_child_the_probe_reaped_itself_never_has_its_group_killed(self):
        # Review N1: only a reap done by that same call may be followed by a group kill; a child reaped
        # earlier (its pid, here standing for a reused one, may lead an unrelated group) is only checked.
        import signal
        from codex_agents import account_observation_jobs
        slot = account_observation_jobs._Slot()
        first = subprocess.Popen(['/usr/bin/true'], start_new_session=True)
        first.wait(timeout=5)
        unrelated = subprocess.Popen(['/bin/sleep', '60'], start_new_session=True)
        self.addCleanup(lambda: unrelated.poll() is None and (unrelated.kill(), unrelated.wait(timeout=5)))
        first.pid = unrelated.pid
        slot.children.append(first)
        account_observation_jobs._end_this_probe(slot, 0)
        time.sleep(.2)
        self.assertIsNone(unrelated.poll())  # untouched
        self.assertEqual([first], slot.children)  # still listed: its group is not empty
        self.assertEqual([{'pid': unrelated.pid, 'why': 'group_not_empty'}],
                         account_observation_jobs._end_children(slot, [first], wait_s=0, right_after=False))
        unrelated.kill()
        unrelated.wait(timeout=5)
        self.assertEqual(signal.SIGKILL, -unrelated.returncode)


class ObservationLaneRestartTests(RestartTestCase):
    __why_not_scenario__ = "Real observation workers and owned children, with adverse cleanup injected at the proof boundary."
    """Review M4 (R5): the observation lane's provider CLIs are children of the account process too."""

    def setUp(self):
        from tests import test_account_observation_jobs as observation_tests
        self.obs = observation_tests.AccountObservationJobTests('test_C5_a_submitted_observation_is_counted_before_the_owner_drives')
        self.obs.setUp()
        # Let stop_jobs drain in-flight results before releasing worker cancellation events.
        # RestartTestCase registered the final worker release before this fixture cleanup.
        self.addCleanup(lambda: self.assertTrue(self.obs.doCleanups()))
        self.children = []
        self.addCleanup(self.kill_children)

    def kill_children(self):
        import os
        import signal
        for process in self.children:
            if process.returncode is None:
                with contextlib.suppress(OSError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(5)

    def unended(self):
        return account_host.unended_children(None, None, self.obs.jobs)

    def test_M4_a_normal_observation_leaves_no_child_unproven(self):
        request = self.obs.request()
        # The fake provider clients, never whatever client the machine running the test has installed
        # (a Linux runner has none: the probe then answered observation_unavailable).
        with trusted_tools(self.obs.backend.tools):
            reply = self.obs.take(self.obs.begin(request), request)
        self.assertEqual('codex', reply['provider'], reply)
        self.assertEqual([], self.unended())

    @requirements('GL-LANE-THREADS-L7')
    def test_M4_an_observation_in_flight_is_not_proven_gone(self):
        entered, resume, patcher = self.obs.hold_first_project()
        with patcher:
            self.obs.begin()
            self.obs.wait(entered.is_set)
            self.assertEqual(['observations'], self.unended())
            resume.set()

    def leave_a_child(self, providers_module):
        """The probe starts a provider CLI through the popen it was given, then its worker faults."""
        def observe(root, *, popen, **kwargs):
            process = popen(['/bin/sleep', '60'], start_new_session=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.children.append(process)
            raise KeyboardInterrupt  # not an ordinary error: the worker faults
        return mock.patch.object(providers_module, 'observe_codex', side_effect=observe)

    def test_M4_a_child_a_faulted_observation_left_is_ended_by_the_group_and_proven_gone(self):
        from codex_agents import providers
        with self.leave_a_child(providers):
            self.obs.begin()
            self.obs.wait(lambda: self.obs.jobs.health.view()['faulted'])
        self.obs.keeps_custody = True
        end = time.monotonic() + 15
        while self.unended():
            self.assertLess(time.monotonic(), end, account_host.unended_processes(None, None, self.obs.jobs))
            time.sleep(.05)
        self.assertIsNotNone(self.children[0].returncode)  # its group was killed and it was reaped
        notes = notes_of(observations=self.obs.jobs.health.view())
        decision = account_restart.check(lambda: notes, lambda: IDLE, None, now_ms=NOW,
                                         read_children=lambda: account_host.unended_children(None, None, self.obs.jobs))
        self.assertEqual(('restart', 'observations'), (decision['action'], decision['lane']))

    def test_M4_a_child_that_cannot_be_ended_holds_the_restart_and_is_named(self):
        import os
        from codex_agents import providers
        with self.leave_a_child(providers), mock.patch.object(os, 'killpg', side_effect=PermissionError(1, 'no')), \
                mock.patch.object(subprocess.Popen, 'send_signal'):
            self.obs.begin()
            self.obs.wait(lambda: self.obs.jobs.health.view()['faulted'])
            self.obs.keeps_custody = True
            end = time.monotonic() + 15  # the worker first tries for 5 s to end it itself
            while (named := account_host.unended_processes(None, None, self.obs.jobs)) == {
                    'observations': [{'pid': None, 'why': 'running'}]}:
                self.assertLess(time.monotonic(), end)
                time.sleep(.05)
            self.assertEqual({'observations': [{'pid': self.children[0].pid, 'why': 'not_reaped'}]}, named)
            notes = notes_of(observations=self.obs.jobs.health.view())
            decision = account_restart.check(lambda: notes, lambda: IDLE, None, now_ms=NOW,
                                             read_children=lambda: account_host.unended_processes(None, None, self.obs.jobs))
            self.assertEqual(('wait', ['observations']), (decision['action'], decision['held']['children']))


if __name__ == '__main__':
    unittest.main()
