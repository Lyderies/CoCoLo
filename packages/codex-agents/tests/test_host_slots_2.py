"""Part 2 of the 0.8.76 split of test_host_slots.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_host_slots.py."""

import contextlib
import functools
import json
import sqlite3
import time
from unittest import mock
from test_framework import requirements
from tests import service_harness
from tests.test_bridge import PARENT_GRANT
from codex_agents import (client_runtime, process_tree, project_driver, service_host)
from tests.test_host_slots import (  # noqa: E402
    HostSlotHarness,
)


class HostSlotHarnessListingTests(HostSlotHarness):
    """fix/m11-race (harness): the host publishes its runtime hint inside its own constructor, before the harness's
    recording subclass lists it, so `self.hosts[-1]` could be read before the host was listed (IndexError in the
    loaded 10x M11 run). The window is widened here by holding the constructor for a second after the publication."""

    def setUp(self):
        original = service_host.ProjectServiceHost._publish

        def publish_then_pause(host):
            original(host)
            time.sleep(1)

        patcher = mock.patch.object(service_host.ProjectServiceHost, '_publish', publish_then_pause)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def test_the_harness_lists_the_started_host_before_a_test_reads_it(self):
        self.assertEqual(1, len(self.hosts), 'start_project_host returned before the host was listed')


class HostReplacementTests(HostSlotHarness):
    """A hold nothing here can free keeps its slot; the host is replaced once idle."""
    IDLE_SECONDS = 4

    def setUp(self):
        patcher = mock.patch.object(service_harness, 'serve_project', functools.partial(
            service_harness.serve_project, idle_stop_ns=self.IDLE_SECONDS * 1_000_000_000))
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def host_thread(self):
        return [t for t in self.threads if t.name.startswith('test-project-host-')][-1]

    def until_idle(self, host, thread):
        """S13C-1: let `host` reach its idle boundary by moving its clock `IDLE_SECONDS` plus a second ahead (the
        PREPCLEAN technique, `host._clock_ns`), then wait for its production loop (it checks each second) to stop it,
        instead of sitting through the idle seconds. The stop rule itself, `idle_ns() >= idle_stop_ns`, is the product's."""
        original = host._clock_ns
        host._clock_ns = lambda: original() + (self.IDLE_SECONDS + 1) * 1_000_000_000
        thread.join(self.IDLE_SECONDS + 30)

    def test_M3_an_admitted_then_failed_run_is_settled_when_its_host_is_replaced_once_idle(self):
        self.succeed()
        self.admitted_then_failed(self.open_run())
        stuck = self.hosts[-1]
        self.assertEqual(1, self.account_slots())  # the account still counts the admitted claim
        thread = self.host_thread()
        # No command: once idle the host stops by itself, settling its own run on the kernel's evidence
        # (it never spawned), so the account no longer counts it.
        self.until_idle(stuck, thread)
        self.assertFalse(thread.is_alive(), 'the host holding a stuck slot was never replaced')
        self.wait_for(lambda: self.account_slots() == 0, seconds=30)
        # The next command starts a fresh host by the production path, and a run completes there.
        run = self.open_run()
        self.assertIsNot(stuck, self.hosts[-1])
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)

    def test_M1_an_unconfirmed_cleanup_keeps_its_slot_says_so_and_the_host_is_replaced_once_idle(self):
        self.succeed()
        run = self.open_run()
        with mock.patch.object(process_tree.ProcessTree, 'cleanup_after_owned_wait', return_value=False):
            code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        self.record(run[0], run[1], run[3], dispatched)
        stuck, thread = self.hosts[-1], self.host_thread()
        self.wait_for(lambda: ('driver', 'acknowledging', 'cleanup_unconfirmed') in self.stopped_runs, seconds=30)
        # Its slot is kept: a child may still be alive, so nothing of it is freed.
        held = self.held(stuck)
        self.assertEqual((1, 1, 1, 1), (held['preparations'], held['workers'], held['results'], held['executions']))
        self.assertEqual(1, self.account_slots())
        # Status says so plainly while the host still serves.
        service = self.cli('learning-status')['project_service']
        self.assertEqual({'stuck_run_slots': 1, 'limit': 3, 'replaced_when_idle': True},
                         {name: service[name] for name in ('stuck_run_slots', 'limit', 'replaced_when_idle')})
        self.assertIn('replaced', service['summary'])
        self.assertTrue(thread.is_alive())
        # Once idle the host is replaced; its stopping settles the run on the kernel's evidence.
        self.until_idle(stuck, thread)
        self.assertFalse(thread.is_alive(), 'the host holding an unconfirmed cleanup was never replaced')
        self.wait_for(lambda: self.account_slots() == 0, seconds=30)
        nxt = self.open_run()
        self.assertIsNot(stuck, self.hosts[-1])
        code, dispatched = self.dispatch(nxt)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)

    def test_D1_a_host_replaced_once_idle_with_a_recorded_worker_leaves_its_verifier_to_the_replacement(self):
        """D1 with O0c M3: before D1 a host with a stuck slot stopped once idle even while it kept recorded workers'
        originals in memory, so their verifiers could no longer be opened. Those originals are now in the project
        store, so the replacement opens, runs and records the verifier, and QA of the pair goes through."""
        from tests.test_project_driver import HostVerificationTests
        orchestration = self.cli('learning-open-orchestration')['orchestration_handle']
        worker = HostVerificationTests.recorded_worker(self, orchestration, 'task-before-replacement')
        self.succeed()
        self.admitted_then_failed(self.open_run())  # a slot nothing here can free
        stuck, thread = self.hosts[-1], self.host_thread()
        self.until_idle(stuck, thread)
        self.assertFalse(thread.is_alive(), 'the host holding a stuck slot was never replaced')
        verifier = HostVerificationTests.bound_verifier(self, orchestration, 'verify-on-replacement', worker)
        self.assertIsNot(stuck, self.hosts[-1])
        checks = HostVerificationTests.checks(self, worker, verifier)
        self.assertTrue(checks['checks_passed'])
        self.assertTrue(HostVerificationTests.record_qa(self, worker, verifier, checks['check_receipt'])['ready'])


class HostWarmUpStatusTests(HostSlotHarness):
    """LRS-7: learning-status shows whether the project service finished its start-up checks."""

    def test_LRS_7_a_service_that_finished_its_start_up_checks_says_ready(self):
        def warm():
            service = self.cli('learning-status').get('project_service') or {}
            return service.get('warm_up', {}).get('state') == 'ready'
        self.wait_for(warm, seconds=30)
        service = self.cli('learning-status')['project_service']
        self.assertEqual({'state', 'since_ms', 'failed_phase', 'last_failure_code'}, set(service['warm_up']))
        self.assertEqual((None, None), (service['warm_up']['failed_phase'], service['warm_up']['last_failure_code']))


class DispatchSlotAdmissionTests(HostSlotHarness):
    def setUp(self):
        # Installed policy is fixed before the runtime binds its dispatch service.
        patcher = mock.patch.object(project_driver, 'DISPATCH_SLOTS', 2)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def open_arguments(self, name):
        task = self.write(name + '-task.json', self.task())
        route = self.cli('learning-route', '--task', task)
        context = ('--task', task, '--assignment', self.write(name + '-assignment.json', self.assignment_for(route)),
                   '--parent-grant', self.write(name + '-grant.json', PARENT_GRANT))
        route_path = self.write(name + '-route.json', route)
        orchestration = self.cli('learning-open-orchestration')['orchestration_handle']
        return context, route_path, orchestration

    def open_with(self, arguments):
        context, route, orchestration = arguments
        return self.cli('learning-open-host-run', *context, '--route', route,
                        '--orchestration-handle', orchestration)

    @requirements('M11-1', 'M11-2', 'M11-3', why_not_scenario='Real CLI and service-loop lifecycle scenario.')
    def test_M11_busy_exhaustion_refuses_then_drains_replaces_and_dispatches_the_retried_run(self):
        self.succeed()
        host = self.hosts[-1]
        thread = [t for t in self.threads if t.name.startswith('test-project-host-')][-1]
        driver = host._driver
        self.assertEqual(2, driver._dispatch._maximum)
        arguments = self.open_arguments('first')
        opened = self.open_with(arguments)
        self.assertTrue(opened['project_host_registered'])
        first = (*arguments, opened['run_handle'])
        code, first_result = self.dispatch(first)
        self.assertEqual((0, 'result'), (code, first_result.get('bridge_report', {}).get('outcome')), first_result)

        # The second slot holds a real running child when the third open arrives.
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'm11-busy-child'}, {'sleep': 30},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        arguments = self.open_arguments('second')
        opened = self.open_with(arguments)
        self.assertTrue(opened['project_host_registered'])
        second = (*arguments, opened['run_handle'])
        process = self.separate_dispatch(second[0], second[1], second[3])
        self.wait_for_launches(2, [process], seconds=30)
        target = ('--orchestration-handle', second[2], '--run-handle', second[3])
        self.assertEqual('running', self.cli('learning-run-status', *target)['cancellation_state'])
        self.assertEqual(2, len(driver._dispatch._jobs))
        self.assertTrue(driver.busy())
        self.assertFalse(driver.exhausted())
        self.assertTrue(thread.is_alive())

        arguments = self.open_arguments('third')
        original = client_runtime._run_driver
        registration_replies = []

        def observe(*args, **options):
            reply = original(*args, **options)
            if args[2] == 'run.register':
                registration_replies.append(reply)
            return reply

        def claims():
            return self.collector_ledger._connection.execute('SELECT COUNT(*) FROM launch_claims').fetchone()[0]
        self.assertEqual(2, claims())
        with mock.patch.object(client_runtime, '_run_driver', observe):
            refused = self.open_with(arguments)
        self.assertEqual([{'protocol': 1, 'state': 'refused', 'reason_code': 'history_service_unavailable'}],
                         registration_replies)
        self.assertFalse(refused['project_host_registered'])
        self.assertNotIn((refused['run_handle'], 1), driver._runs)
        history_path = self.state.root / 'projects' / self.project_id / 'history.sqlite3'
        with contextlib.closing(sqlite3.connect('file:' + str(history_path) + '?mode=ro', uri=True)) as connection:
            self.assertEqual(0, connection.execute('SELECT COUNT(*) FROM project_registered_runs WHERE run_handle=?',
                                                  (refused['run_handle'],)).fetchone()[0])
            self.assertEqual(0, connection.execute('SELECT COUNT(*) FROM result_leases WHERE run_handle=?',
                                                  (refused['run_handle'],)).fetchone()[0])
        self.assertEqual(2, claims())
        self.assertEqual(2, len(self.executions()))
        self.assertEqual([], self.replacements)
        self.cli('learning-status')
        self.assertTrue(thread.is_alive())

        # Record one result while the other child remains live and controllable.
        self.record(first[0], first[1], first[3], first_result)
        self.wait_released(1)
        self.assertTrue(driver.busy())
        self.assertTrue(thread.is_alive())
        self.assertIsNone(process.poll())
        self.assertEqual('running', self.cli('learning-run-status', *target)['cancellation_state'])
        cancelled = self.cli('learning-cancel-run', *target)
        self.assertEqual(('cancel_requested', True), (cancelled['stop_reason'], cancelled['stop_requested']))
        self.assertIn(cancelled['cancellation_state'], {'stop_requested', 'cleanup_confirmed'})
        output, errors = process.communicate(timeout=30)
        self.assertEqual(0, process.returncode, errors.decode(errors='replace'))
        dispatched = json.loads(output)
        self.assertEqual('cancelled', dispatched['bridge_report']['terminal_state'])
        self.record(second[0], second[1], second[3], dispatched)
        self.wait_released(2)
        # The ordinary idle timeout is 15 minutes; exhaustion ends it promptly.
        thread.join(10)
        self.assertFalse(thread.is_alive(), 'exhausted service did not stop after drain')
        self.assertEqual([], self.replacements)
        self.assertEqual(0, self.account_slots())

        self.succeed()
        retried = self.open_with(arguments)
        self.assertEqual(refused['run_handle'], retried['run_handle'])
        self.assertTrue(retried['project_host_registered'])
        self.assertEqual(1, len(self.replacements))
        self.assertIsNot(host, self.hosts[-1])
        code, dispatched = self.dispatch((*arguments, retried['run_handle']))
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        self.assertEqual(3, claims())
        self.assertEqual(3, len(self.executions()))
        self.record(arguments[0], arguments[1], retried['run_handle'], dispatched)
        self.wait_released(3)

    @requirements('M11-2', why_not_scenario='Real CLI and service-loop lifecycle scenario.')
    def test_M11_2_an_exhausted_host_waits_for_the_cancelled_runs_result_to_be_recorded(self):
        """fix/m11-race: the dispatching command's cancel hint (CAND1-CANCEL-1) frees the cancelled run's slot at once.
        On a host with no dispatch slot left that left nothing busy, so the host stopped before the cancelled run's
        result was recorded and the recording found no service (dispatch_unavailable; history_invalid_response when it
        stopped mid-reply). The window is forced here by giving the host time to stop before recording."""
        self.succeed()
        thread = [t for t in self.threads if t.name.startswith('test-project-host-')][-1]
        first = self.open_run()
        code, first_result = self.dispatch(first)
        self.assertEqual((0, 'result'), (code, first_result.get('bridge_report', {}).get('outcome')), first_result)
        self.record(first[0], first[1], first[3], first_result)
        self.wait_released(1)

        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'm11-cancelled-child'}, {'sleep': 30},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        second = self.open_run()
        process = self.separate_dispatch(second[0], second[1], second[3])
        self.wait_for_launches(2, [process], seconds=30)
        target = ('--orchestration-handle', second[2], '--run-handle', second[3])
        self.cli('learning-cancel-run', *target)
        output, errors = process.communicate(timeout=30)
        self.assertEqual(0, process.returncode, errors.decode(errors='replace'))
        dispatched = json.loads(output)
        self.assertEqual('cancelled', dispatched['bridge_report']['terminal_state'])
        # Both dispatch slots are used and nothing runs: the host is exhausted, but its last result is not recorded.
        thread.join(3)
        self.assertTrue(thread.is_alive(), 'the exhausted host stopped before the cancelled run was recorded')
        self.record(second[0], second[1], second[3], dispatched)
        # Recorded: the exhausted host now stops promptly, not after the ordinary idle timeout.
        thread.join(10)
        self.assertFalse(thread.is_alive(), 'exhausted service did not stop after the cancelled run was recorded')
