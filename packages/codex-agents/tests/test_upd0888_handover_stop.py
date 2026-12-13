"""UPD-0888-7 (docs/requirements/upd0888/FIX-STOP.md): the update hand-over stops a running project service through the
service's own authenticated `service.stop_for_update`. UPD-0888-8..10 (FIX-STOP-R1.md, review
reviews/040-upd0888-stop-review): under an IDLE plan the service itself makes the final "no child" decision (a child
admitted after the plan keeps running and the hand-over stops cleanly with `service_still_finishing`); only the busy
plan, which says its child ends as lost, stops a service holding work; the journal's endpoint binding and the service's
project/digest checks refuse another project's stop; a refusal is named in the hand-over failure.

Integration stage: the in-process collector, account and project services (the D-CAP-1 harness), with real
enrollment, real sockets, real child runs (the fake provider client, held at a gate) and the real service; the
hand-over's own phases (`OwnerOperations.withdraw_hint`, then `stop_service`) run from a `LearningState`, exactly as
`cli.py learning-update-takeover` builds them, on a journal written by the real `TakeoverJournal.create` (so `_old`
reads it back through `entry_b64` and `directory_digest`, the runtime-folder binding), with the planning pass's own
child census (`takeover_preflight._registry`) deciding the busy or idle plan. Two facts are set by the test: the
successor's runtime digest differs from the running service's (so the running service is a predecessor), and the
service's process is this test process (its socket peer), so the journal's pid and birth are this process's own. The
in-process service is this build's code, so its journal version is this build's; an earlier version is named only where
the test is about the hand-over's handling of an earlier predecessor. Nothing about enrollment is mocked.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from test_framework import requirements

from tests.support import ORCHESTRATION_ROOT
from tests.test_bridge import null_filled, result
from tests.test_dcap1_dispatch import DcapHarness

from codex_agents import project_driver, takeover_owner
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST, PACKAGE_VERSION, CollectorClient
from codex_agents.collector_contracts import CollectorError
from codex_agents.collector_paths import StateError
from codex_agents.history_api import HistoryClient
from codex_agents.history_contracts import HistoryError
from codex_agents.project_host_client import project_host_serving
from codex_agents.takeover_journal import TakeoverJournal
from codex_agents.takeover_preflight import consented_intent, read_plan
from codex_agents.update_takeover import TakeoverError, UpdateTakeover

WHY = ('Real services, enrollment, child runs and stop on disposable state; only the successor digest and the service pid '
       '(this process, the in-process service\'s peer) are set by the test.')
SUCCESSOR = 'f' * 64
SELF_STOP_SECONDS = 2.0  # the hand-over's 30 s self-stop bound, shortened here; the bound itself is RS-B-B4t-10's


@contextlib.contextmanager
def no_signal_sent():
    """Only the kernel's existence probe (signal 0) passes; any real signal fails the test."""
    kill, killpg, sent = os.kill, os.killpg, []

    def probe(original, name):
        def call(target, number):
            if number != 0:
                sent.append((name, target, number))
                raise AssertionError(f'{name}({target}, {number}): the idle hand-over stop never signals')
            return original(target, number)
        return call
    with mock.patch('os.kill', probe(kill, 'kill')), mock.patch('os.killpg', probe(killpg, 'killpg')), \
            mock.patch.object(takeover_owner, 'pin_predecessor',
                              side_effect=AssertionError('the service was pinned for a signal')):
        yield
    assert not sent, sent


@contextlib.contextmanager
def no_hand_over_signal():
    """The busy plan: the service ends its own child (its own signals); the hand-over itself never pins or signals."""
    with mock.patch.object(takeover_owner, 'pin_predecessor',
                           side_effect=AssertionError('the hand-over pinned the service for a signal')):
        yield


class HandoverStopTests(DcapHarness):
    @contextlib.contextmanager
    def planned_identities(self, version=PACKAGE_VERSION):
        """UPD-0888-14 (K4): the planning pass (`read_plan`) runs for real; only which build is which is set. The update's
        successor is SUCCESSOR, so this build's running collector and service are its predecessors (catalogued:
        `verified_predecessor` for this build's digest only); the service's installed tree is this build at `version`
        (`trusted_package`; the tree supports the stop operation, as every build since 0.8.68 does), and its endpoint's
        peer, this test process, is that service's process (`_trusted`, the launch-line proof). Real: the census, the
        hint, the endpoint and its folder, the peer, the authorization bytes, the locks, the busy mark and the stop
        path."""
        from codex_agents import takeover_preflight, takeover_process
        api = self.project / '.codex/orchestration/codex_agents/history_api.py'
        if not api.exists():
            api.parent.mkdir(parents=True, exist_ok=True)
            api.write_text("OPERATIONS = ('service.stop_for_update',)\n")
        with mock.patch.object(takeover_preflight, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR), \
                mock.patch.object(takeover_owner, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR), \
                mock.patch.object(takeover_preflight, 'trusted_package',
                                  lambda root, releases=None: dict(version=version, digest=COLLECTOR_RUNTIME_DIGEST)), \
                mock.patch.object(takeover_preflight, 'verified_predecessor',
                                  lambda identity, current, releases=None: identity['digest'] == COLLECTOR_RUNTIME_DIGEST), \
                mock.patch.object(takeover_process, '_trusted', lambda identity, *rest: identity['uid'] == os.getuid()):
            yield

    def handover_journal(self, *, version=PACKAGE_VERSION, project_id=None, digest=None, directory=None, consent=0):
        """The journal the update writes for this project's running service: the real planning pass (`read_plan`, its
        census decides the busy or idle plan and its stop path), the owner's consent as the CLI records it
        (`consented_intent`, the child count setup's warning showed), then the real `TakeoverJournal.create` (entry and
        runtime folder become entry_b64 and directory_digest). `project_id`, `digest` and `directory` name a journal
        that does not match this service (the refusal tests). Each call plans a fresh update: a journal an earlier
        call left (a refused stop keeps it) is removed first."""
        if TakeoverJournal(self.state.root).read() is not None:
            TakeoverJournal(self.state.root).remove()
        with self.planned_identities(version):
            plan = read_plan(self.state, self.project)
        self.assertEqual(('planned', 'stop_op'), (plan['report']['takeover'], plan['report']['service_stop']), plan)
        intent = consented_intent(plan['intent'], consent)
        service = dict(intent['predecessor_service'])
        self.assertEqual((os.getpid(), True), (service['pid'], service['stop_op']))
        self.endpoint = Path(service['project_endpoint'])
        service.update({key: str(value) for key, value in (('digest', digest), ('directory', directory)) if value})
        intent = dict(intent, predecessor_service=service, project_id=project_id or intent['project_id'])
        journal = TakeoverJournal(self.state.root)
        journal.create(intent, [])
        return journal.read()

    def hand_over(self, journal=None, *, withdraw=True, signals=no_signal_sent):
        """withdraw_hint then stop_service, as the hand-over runs them; every stop request's outcome is recorded."""
        journal = journal or self.handover_journal()
        requests, original = [], HistoryClient._call

        def recorded(client, operation, *arguments, **options):
            try:
                reply = original(client, operation, *arguments, **options)
            except HistoryError as error:
                requests.append((operation, 'refused', error.reason_code))
                raise
            requests.append((operation, 'accepted', None))
            return reply
        operations = takeover_owner.OwnerOperations(self.state, ORCHESTRATION_ROOT / 'cli.py', self.project,
                                                    lambda: journal)
        self.error = None
        with mock.patch.object(takeover_owner, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR), \
                mock.patch.object(HistoryClient, '_call', recorded), signals():
            try:
                if withdraw:
                    operations.withdraw_hint(journal)
                operations.stop_service(journal)
            except TakeoverError as error:
                self.error = error
            finally:
                operations.close()
        return None if self.error is None else self.error.code, requests

    def coordinator(self, journal, *, before_withdraw=None, signals=no_signal_sent, service_gone=False):
        """The real coordinator (`UpdateTakeover.run`, as `learning-update-takeover --action run` drives it) on the
        journal already on disk. Real: the run snapshots and their reconciliation, the final child census, withdraw_hint,
        stop_service and the project store adoption. Stubbed and recorded: the collector side (quiesce, its stop, ledger
        adoption, authorization, its start, undo): the harness's in-process collector and account service stay up.
        `service_gone`: the in-process service's process is this test process, so once its serve loop has ended its
        process counts as gone (process_gone, for this pid only)."""
        calls, requests, original = [], [], HistoryClient._call

        class Operations(takeover_owner.OwnerOperations):
            def quiesce(self, journal):
                calls.append('quiesce')

            def stop_collector(self, journal):
                calls.append('stop_collector')

            def adopt_ledger(self, journal):
                calls.append('adopt_ledger')

            def authorize(self, journal):
                calls.append('authorize')

            def start_collector(self, journal):
                calls.append('start_collector')

            def undo(self, journal):
                calls.append('undo')

            def finish(self, journal):
                calls.append('finish')

            def withdraw_hint(self, journal):
                if before_withdraw is not None:
                    before_withdraw()
                super().withdraw_hint(journal)

        def recorded(client, operation, *arguments, **options):
            if operation != 'service.stop_for_update':  # a child's own requests (started by `before_withdraw`)
                return original(client, operation, *arguments, **options)
            try:
                reply = original(client, operation, *arguments, **options)
            except HistoryError as error:
                requests.append((operation, 'refused', error.reason_code))
                raise
            requests.append((operation, 'accepted', None))
            return reply
        from codex_agents import process_tree
        gone = process_tree.process_gone
        operations = Operations(self.state, ORCHESTRATION_ROOT / 'cli.py', self.project, lambda: journal)
        with mock.patch.object(takeover_owner, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR), \
                mock.patch.object(HistoryClient, '_call', recorded), \
                mock.patch.object(process_tree, 'process_gone',
                                  lambda pid, *a, **k: (service_gone and pid == os.getpid()) or gone(pid, *a, **k)), \
                signals():
            try:
                result = UpdateTakeover(self.state.root, operations).run()
            except TakeoverError as error:
                result = error
            finally:
                operations.close()
        self.operations = operations
        return result, requests, calls

    def assert_stopped_by_its_own_stop(self, host, failure, requests):
        self.assertEqual([('service.stop_for_update', 'accepted', None)], requests,
                         f'the hand-over\'s authenticated stop was refused; the hand-over ended with {failure}')
        self.assertIsNone(failure, f'the hand-over stop failed: {failure}')
        self.assertTrue(host.stopping_for_update(), 'the service never received the authenticated stop')
        self.wait_for(lambda: not project_host_serving(self.state.root, self.project), seconds=30)

    def start_child(self):
        """A real child run, held running at a gate the test opens (the busy-child technique of test_project_driver)."""
        context, route_path, orchestration, run_handle = self.child_run = self.open_run()
        gate = self.tools / 'codex-gate'
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'handover-child'}, {'wait_for': str(gate)},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        process = self.separate_dispatch(context, route_path, run_handle)
        # Released even when a check fails, so the child never outlives the test.
        self.addCleanup(lambda: gate.parent.is_dir() and not gate.exists() and gate.write_text('go'))
        self.wait_for(lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']], seconds=30)
        self.wait_for(lambda: self.held()['workers'] == 1, seconds=30)
        self.assertEqual(1, self.account_slots())
        return gate, process

    def assert_keeps_running(self, host, gate, process):
        """Nothing was stopped: the service still serves its endpoint and its child still runs (gate closed)."""
        self.assertFalse(host.stopping_for_update(), 'the service accepted a stop while its child runs')
        self.assertFalse(host._closed, 'the service closed while its child runs')
        self.assertEqual(1, self.held(host)['workers'], 'the child run was ended')
        self.assertTrue(takeover_owner.OwnerOperations._service_answers(dict(project_endpoint=str(self.endpoint))),
                        'the service endpoint no longer answers')
        self.assertFalse(gate.exists())
        self.assertIsNone(process.poll(), 'the dispatch of the running child ended')

    @requirements('UPD-0888-7', why_not_scenario=WHY)
    def test_UPD_0888_7_an_idle_service_accepts_the_hand_overs_own_stop(self):
        host = self.hosts[-1]
        failure, requests = self.hand_over()
        self.assert_stopped_by_its_own_stop(host, failure, requests)

    @requirements('UPD-0888-7', why_not_scenario=WHY)
    def test_UPD_0888_7_a_service_holding_a_stuck_run_is_stopped_by_the_hand_over(self):
        # The owner's 0.8.85 -> 0.8.87 update (D1121): the service held a stuck run, which a withdrawn hint does not
        # stop; only its own stop operation can. Its account slot is still counted, so the plan is the busy one, and
        # setup's warning named that 1 child run (UPD-0888-11: the owner's loss consent, recorded with the plan).
        with mock.patch.object(project_driver.RunDriver, '_dispatch_stopped', return_value=None):
            run, _ = self.refused_review()
            host = self.hosts[-1]
            stuck = [r for r in host._driver._runs.values() if r.key[0] == run[3]][0]
            self.assertEqual('ready', stuck.state)
            self.assertEqual(1, self.account_slots())
            failure, requests = self.hand_over(self.handover_journal(consent=1))
        self.assert_stopped_by_its_own_stop(host, failure, requests)

    @requirements('UPD-0888-8', why_not_scenario=WHY)
    def test_UPD_0888_8_a_child_admitted_after_an_idle_plan_is_refused_by_the_service_and_keeps_running(self):
        journal = self.handover_journal()  # T0: no child counted, the idle plan
        self.assertNotIn('busy', journal['predecessor_service'])
        gate, process = self.start_child()  # admitted after T0
        host = self.hosts[-1]
        with mock.patch.object(takeover_owner, 'SERVICE_SELF_STOP_SECONDS', SELF_STOP_SECONDS):
            failure, requests = self.hand_over(journal)
        # The service's own decision: it holds a run, so it refuses the stop; the hand-over waits its bound for the
        # withdrawn service to finish, then stops cleanly with the named, resumable reason.
        self.assertEqual([('service.stop_for_update', 'refused', 'history_orchestration_pending')], requests)
        self.assertEqual('service_still_finishing', failure, str(self.error))
        self.assertEqual('history_orchestration_pending', self.error.refusal)
        self.assert_keeps_running(host, gate, process)
        self.assertEqual(1, self.account_slots())
        # Nothing was half-done: a re-run of the phase (as a resumed hand-over runs it) is refused the same way.
        with mock.patch.object(takeover_owner, 'SERVICE_SELF_STOP_SECONDS', SELF_STOP_SECONDS):
            again, requests = self.hand_over(journal)
        self.assertEqual(('service_still_finishing',
                          [('service.stop_for_update', 'refused', 'history_orchestration_pending')]), (again, requests))
        self.assert_keeps_running(host, gate, process)
        # The withdrawn service keeps its run until that run is finished and released (its result recorded), then
        # stops by itself; a re-run then finds it gone (the existing hint-stop proof, RS-B-B4t-10 rows 3/4).

    @requirements('UPD-0888-8', why_not_scenario=WHY)
    def test_UPD_0888_8_an_earlier_predecessor_is_not_sent_the_stop_while_its_project_counts_a_child(self):
        # An earlier service (0.8.87 and before) ends its runs on any stop_for_update; it has no idle-only stop. So under
        # the idle plan the hand-over re-reads the account's child census (the collector, the only admitter, has already
        # stopped by this phase) and sends nothing while this project counts a child: the withdrawn service decides.
        journal = self.handover_journal(version='0.8.87')
        gate, process = self.start_child()
        host = self.hosts[-1]
        with mock.patch.object(takeover_owner, 'SERVICE_SELF_STOP_SECONDS', SELF_STOP_SECONDS):
            failure, requests = self.hand_over(journal)
        self.assertEqual([], requests, 'the earlier service was sent a stop that ends its child')
        self.assertEqual('service_still_finishing', failure, str(self.error))
        self.assert_keeps_running(host, gate, process)

    @requirements('UPD-0888-8', why_not_scenario=WHY)
    def test_UPD_0888_8_the_busy_plan_stops_the_service_and_its_child_ends_as_documented(self):
        # docs/troubleshooting.md, "Update hand-over": an update can proceed while a child runs; that child ends as lost.
        gate, process = self.start_child()
        journal = self.handover_journal(consent=1)  # T0: the child is counted, the busy plan; setup's warning named it
        self.assertIs(True, journal['predecessor_service']['busy'])
        host = self.hosts[-1]
        failure, requests = self.hand_over(journal, signals=no_hand_over_signal)
        self.assert_stopped_by_its_own_stop(host, failure, requests)
        self.wait_for(lambda: process.poll() is not None, seconds=60)
        self.assertFalse(gate.exists(), 'the child was let finish instead of ending with the service')
        self.assertEqual(0, self.held(host)['workers'])

    @requirements('UPD-0888-9', why_not_scenario=WHY)
    def test_UPD_0888_9_a_journal_bound_to_another_runtime_folder_is_refused_and_nothing_is_stopped(self):
        other = Path(tempfile.mkdtemp(dir='/tmp', prefix='upd0888-other-'))
        self.addCleanup(other.rmdir)
        journal = self.handover_journal(directory=other)
        host = self.hosts[-1]
        # The stop itself (no withdraw_hint first: the binding refused here is stop_service's own).
        failure, requests = self.hand_over(journal, withdraw=False)
        self.assertEqual(('predecessor_unverified', []), (failure, requests))
        self.assertFalse(host.stopping_for_update())
        self.assertTrue(project_host_serving(self.state.root, self.project), 'the hint was withdrawn')

    @requirements('UPD-0888-9', 'UPD-0888-10', why_not_scenario=WHY)
    def test_UPD_0888_9_a_stop_for_another_project_or_runtime_is_refused_by_the_service_and_nothing_is_stopped(self):
        host = self.hosts[-1]
        for case, options in (('another project', dict(project_id='prj_' + '0' * 32)),
                              ('another runtime', dict(digest='e' * 64))):
            with self.subTest(case):
                journal = self.handover_journal(**options)
                with mock.patch.object(takeover_owner, 'SERVICE_SELF_STOP_SECONDS', SELF_STOP_SECONDS):
                    failure, requests = self.hand_over(journal, withdraw=False)
                self.assertEqual([('service.stop_for_update', 'refused', 'history_not_authorized')], requests)
                self.assertEqual('service_stop_failed', failure)
                # UPD-0888-10: the refusal is named in the failure, never only a generic stop failure.
                self.assertEqual('history_not_authorized', self.error.refusal)
                self.assertIn('history_not_authorized', str(self.error))
                self.assertFalse(host.stopping_for_update())
                self.assertTrue(project_host_serving(self.state.root, self.project))


    @requirements('UPD-0888-11', why_not_scenario=WHY)
    def test_UPD_0888_11_a_child_started_after_an_idle_screen_is_not_ended_and_the_update_is_undone(self):
        # Setup's screen showed no child run, so the owner consented to no loss. A child starts before the hand-over's
        # own plan (T0), which counts it (the busy plan) but carries no consent. The final census, read once the
        # collector (the only admitter) has stopped and before the hint is withdrawn, finds it: the hand-over sends no
        # stop, is undone (nothing half-done) and names the reason; the child keeps running.
        gate, process = self.start_child()
        journal = self.handover_journal()
        self.assertIs(True, journal['predecessor_service']['busy'])
        self.assertNotIn('lost_consent', journal['predecessor_service'])
        host = self.hosts[-1]
        result, requests, calls = self.coordinator(journal)
        self.assertIsInstance(result, TakeoverError, result)
        self.assertEqual(('child_run_started', 'collector_stopped', True), (result.code, result.phase, result.undone))
        # K4: the runs go on once the collector starts again (on next use), no unconditional "keeps running".
        self.assertIn('The collector starts again on next use (any CoCoLo command starts it); those runs can then '
                      'finish normally', str(result))
        self.assertEqual([], requests, 'a stop was sent for a child the owner was not told about')
        self.assertEqual(['quiesce', 'stop_collector', 'undo'], calls)
        self.assertIsNone(TakeoverJournal(self.state.root).read(), 'the undone hand-over left its journal')
        self.assertTrue(project_host_serving(self.state.root, self.project), 'the hint was withdrawn')
        self.assert_keeps_running(host, gate, process)
        # A hand-over already past the hint (a retained journal, resumed) still sends no destructive stop: the stop-time
        # census counts the child without consent, so the 0.8.88 service gets only the idle-only stop, which it refuses.
        journal = self.handover_journal()
        with mock.patch.object(takeover_owner, 'SERVICE_SELF_STOP_SECONDS', SELF_STOP_SECONDS):
            failure, requests = self.hand_over(journal)
        self.assertEqual([('service.stop_for_update', 'refused', 'history_orchestration_pending')], requests)
        self.assertEqual('service_still_finishing', failure, str(self.error))
        self.assert_keeps_running(host, gate, process)

    @contextlib.contextmanager
    def successor_build(self):
        """The successor's own steps, in this process whose code is the predecessor's: the project store and the
        ledger record the hand-over to SUCCESSOR (this build's digest is its catalogued predecessor), and the
        authorization names SUCCESSOR's identity (`validate_collector_runtime` of the installed successor)."""
        from codex_agents import learning_store, project_takeover, runtime_lineage
        old = lambda identity, current, releases=None: identity['digest'] == COLLECTOR_RUNTIME_DIGEST  # noqa: E731
        adopt = takeover_owner.OwnerOperations.adopt_ledger

        def custody(ledger, custody_digest, current_digest, **options):
            # Both predecessors (collector and service) are this build: the second finds the link the first recorded
            # in this same open, whose versions are equal here (the catalogue walk needs an older predecessor).
            return (custody_digest, current_digest) == (COLLECTOR_RUNTIME_DIGEST, SUCCESSOR)

        def adopt_ledger(operations, journal):  # the successor's ledger open (the collector is stopped meanwhile)
            with mock.patch.object(learning_store, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR), \
                    mock.patch.object(runtime_lineage, 'verified_predecessor', old), \
                    mock.patch.object(runtime_lineage, 'successor_custody', custody):
                return adopt(operations, journal)
        with mock.patch.object(project_takeover, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR), \
                mock.patch.object(project_takeover, 'verified_predecessor', old), \
                mock.patch.object(takeover_owner.OwnerOperations, 'adopt_ledger', adopt_ledger), \
                mock.patch.object(learning_store, 'validate_collector_runtime',
                                  lambda cli_path: dict(schema_version=1, runtime_version=PACKAGE_VERSION,
                                                        runtime_digest=SUCCESSOR)):
            yield

    def update(self, *arguments):
        """`learning-update-takeover` as setup runs it (no --lose-children: setup's screen showed no child run)."""
        return self.attempt('learning-update-takeover', *arguments)

    @requirements('UPD-0888-16', why_not_scenario=WHY)
    def test_UPD_0888_16_an_undone_hand_over_restarts_on_next_use_its_child_finishes_and_the_rerun_reaches_installed(self):
        # K1: nothing of the collector side is stubbed. The real command pauses the collector (its authorization
        # quiesced) and stops it, the final census finds a child setup did not show, and the real undo restores the
        # authorization; the next command starts the collector again, the child finishes under its old service, and
        # the update run again reaches installed (setup's `--action complete` step, complete(), is not exercised).
        gate, process = self.start_child()
        context, route_path, _, run_handle = self.child_run
        host = self.hosts[-1]
        from codex_agents.client_runtime import runtime_directory
        self.endpoint = runtime_directory(self.state, self.project) / 'p.sock'
        before = self.state.collector_authorization.read_bytes()
        with self.planned_identities(), no_signal_sent():
            code, reply = self.update()
        self.assertEqual((2, False, 'child_run_started', 'collector_stopped'),
                         (code, reply['ready'], reply['reason_code'], reply['phase']), reply)
        self.assertIn('The update was undone', reply['error'])
        # An undone hand-over is not a hand-over in progress: the reply says so (no `takeover: True`).
        self.assertEqual((False, True), (reply['takeover'], reply.get('undone')), reply)
        # Undone for real: no journal, the authorization byte for byte what it was (not quiesced), the collector
        # stopped (the update paused it and does not start it), the service still serving its hint, its child running.
        self.assertIsNone(TakeoverJournal(self.state.root).read(), 'the undone hand-over left its journal')
        self.assertEqual(before, self.state.collector_authorization.read_bytes(), 'the undo did not restore it')
        with self.assertRaises(CollectorError):
            CollectorClient(self.paths.socket).health()
        self.assertTrue(project_host_serving(self.state.root, self.project), 'the hint was withdrawn')
        self.assert_keeps_running(host, gate, process)
        # Next use: any command starts the collector again (`ensure_collector`, under the restored authorization).
        self.cli('learning-status')
        self.assertEqual(COLLECTOR_RUNTIME_DIGEST, CollectorClient(self.paths.socket).health()['runtime_digest'])
        # The child finishes under its old service; its result is recorded and its account slot freed.
        gate.write_text('go')
        out, err = process.communicate(timeout=60)
        self.assertEqual(0, process.returncode, err[-2000:])
        dispatched = json.loads(out)
        self.assertEqual('result', dispatched.get('bridge_report', {}).get('outcome'), out[-2000:])
        self.record(context, route_path, run_handle, dispatched)
        self.wait_released(1)
        self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        self.assertEqual([], self.replacements, 'the old service was restarted')
        # The update, run again (the idle plan now), reaches installed (complete() is not exercised here).
        with self.planned_identities(), self.successor_build(), no_signal_sent():
            code, reply = self.update()
            # 0.8.101: the hand-over only authorizes; the account side starts when setup's install step calls installed().
            self.assertEqual((0, True, 'authorized'), (code, reply['ready'], reply['phase']), reply)
            self.assertEqual((0, False), (reply['lost'], reply['killed']), reply)
            # The writer proof goes through the project's protected runtime copy, which this harness does not install.
            with mock.patch('codex_agents.collector_runtime.verify_account_writer', return_value=None) as writer_proof:
                code, reply = self.update('--action', 'installed')
            self.assertEqual(2, writer_proof.call_count, 'installed() did not reach the writer proof')
            self.assertEqual((0, 'installed'), (code, reply['phase']), reply)
            CollectorClient(self.paths.socket).health()
        self.assertEqual('installed', TakeoverJournal(self.state.root).read()['phase'])
        self.wait_for(lambda: host._closed, seconds=30)
        self.assertFalse(project_host_serving(self.state.root, self.project))
        self.assertEqual(0, self.account_slots())

    @requirements('UPD-0888-11', why_not_scenario=WHY)
    def test_UPD_0888_11_the_consented_busy_plan_passes_the_final_census_and_ends_its_child(self):
        # The plan setup showed (1 child run, "may end up to 1 child run as lost") and the hand-over's own plan agree.
        gate, process = self.start_child()
        journal = self.handover_journal(consent=1)
        self.assertEqual(1, journal['predecessor_service']['lost_consent'])
        host = self.hosts[-1]
        operations = takeover_owner.OwnerOperations(self.state, ORCHESTRATION_ROOT / 'cli.py', self.project,
                                                    lambda: journal)
        with mock.patch.object(takeover_owner, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR):
            journal = operations.reconcile_runs(journal, late=False)  # the final census accepts the consented child
        failure, requests = self.hand_over(journal, signals=no_hand_over_signal)
        self.assert_stopped_by_its_own_stop(host, failure, requests)
        self.wait_for(lambda: process.poll() is not None, seconds=60)
        self.assertFalse(gate.exists(), 'the child was let finish instead of ending with the service')

    @requirements('UPD-0888-13', why_not_scenario=WHY)
    def test_UPD_0888_13_the_serve_loop_acts_through_the_act_point_so_work_held_since_the_grant_cancels_it(self):
        # K3: the real serve loop (serve_project's `finished`) and a real idle-only grant (the owner client's bare
        # stop, authorized on the writer thread while the service holds no work). From that grant on, the service holds
        # work its pass's own check did not see (its own work_held reports it outside the pass): the act point must
        # read it again and cancel the grant. Acting on the grant itself (stopping_for_update) stops the service.
        from threading import local as per_thread
        import time
        from codex_agents.client_runtime import enroll_clients
        from codex_agents.hosts import OWNER_CLIENT
        from codex_agents.takeover_preflight import client_paths
        journal = self.handover_journal()  # the idle plan
        old, host = journal['predecessor_service'], self.hosts[-1]
        held, passing = [False], per_thread()
        serve_once, work_held = type(host).serve_once, type(host).work_held

        def pass_(service):
            passing.inside = True
            try:
                serve_once(service)
            finally:
                passing.inside = False

        def held_now(service):
            if service is host and not getattr(passing, 'inside', False) and service._update_stop_requested == 'if_idle':
                held[0] = True  # work held since the grant, seen first outside a pass: where the stop is acted on
            return (service is host and held[0] and not getattr(passing, 'inside', False)) or work_held(service)
        with mock.patch.object(type(host), 'serve_once', pass_), mock.patch.object(type(host), 'work_held', held_now):
            enroll_clients(client_paths(self.state), self.project,
                           SimpleNamespace(supervisor_generation=old['service_generation']), (self.endpoint,),
                           host_client=OWNER_CLIENT)
            HistoryClient(self.endpoint, journal['project_id'], old['digest'], timeout=5)._call(
                'service.stop_for_update', 'update-stop', {})  # accepted: the idle-only grant
            self.wait_for(lambda: not host.stopping_for_update() or host._closed, seconds=30)
            time.sleep(0.5)  # more passes of the loop
            self.assertFalse(host._closed, 'the serve loop acted on the grant and stopped with work held')
            self.assertFalse(host.stopping_for_update(), 'the grant was not cancelled')
            self.assertTrue(project_host_serving(self.state.root, self.project))
            held[0] = False
        time.sleep(0.5)
        self.assertFalse(host.stopping_for_update() or host._closed, 'the cancelled grant was acted on later')

    @requirements('UPD-0888-14', why_not_scenario=WHY)
    def test_UPD_0888_14_a_retained_hand_over_resumes_once_the_old_services_run_has_finished(self):
        # The stop-time guard's case: the final census counted no child (the idle plan), but the service holds a run
        # it did not count (here started after that census; in a real update the paused collector admits none). The
        # 0.8.88 service refuses the idle-only stop; the hand-over stops service_still_finishing and keeps its journal.
        journal = self.handover_journal()  # its successor is this build's version (the store adoption names it)
        self.assertNotIn('busy', journal['predecessor_service'])
        started = []
        host = self.hosts[-1]
        # The child is started inside the hand-over (its own launch may signal its preparation's group), so here the
        # hand-over's own signal path (pin_predecessor) is what must never be used.
        with mock.patch.object(takeover_owner, 'SERVICE_SELF_STOP_SECONDS', SELF_STOP_SECONDS):
            result, requests, calls = self.coordinator(journal, before_withdraw=lambda: started.append(self.start_child()),
                                                       signals=no_hand_over_signal)
        self.assertIsInstance(result, TakeoverError, result)
        self.assertEqual(('service_still_finishing', 'hint_withdrawn', False, 'history_orchestration_pending'),
                         (result.code, result.phase, result.undone, result.refusal))
        self.assertEqual([('service.stop_for_update', 'refused', 'history_orchestration_pending')], requests)
        self.assertEqual('hint_withdrawn', TakeoverJournal(self.state.root).read()['phase'], 'the journal was not kept')
        gate, process = started[0]
        self.assert_keeps_running(host, gate, process)
        # The child finishes: its dispatch gets its result, the withdrawn service releases the run (its account slot is
        # freed) and, holding no work, stops by itself. The dispatch view a client could still record from is
        # shortened (PUBLISHED_VIEW_SECONDS, 120 s, is not under test here).
        with mock.patch.object(project_driver, 'PUBLISHED_VIEW_SECONDS', 1):
            gate.write_text('go')
            out, err = process.communicate(timeout=60)
            self.assertEqual(0, process.returncode, err[-2000:])
            self.assertEqual('result', json.loads(out).get('bridge_report', {}).get('outcome'), out[-2000:])
            self.wait_for(lambda: self.account_slots() == 0, seconds=60)
            self.wait_for(lambda: not takeover_owner.OwnerOperations._service_answers(
                dict(project_endpoint=str(self.endpoint))), seconds=60)
        self.wait_for(lambda: host._closed, seconds=30)
        self.wait_released(1)  # the old service released the finished run itself (its slot freed, no lost settlement)
        # Resume: the same retained journal, re-run as `./setup.sh --update` does; it now finishes.
        retained = TakeoverJournal(self.state.root).read()
        # The project store's adoption accepts only a catalogued predecessor and this build as successor; the in-process
        # predecessor is this build's code, so its digest is accepted as the predecessor and the test digest as this
        # build's (project_takeover only; the adoption itself, its records and the report are real).
        from codex_agents import project_takeover
        with mock.patch.object(takeover_owner, 'SERVICE_SELF_STOP_SECONDS', SELF_STOP_SECONDS), \
                mock.patch.object(project_takeover, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR), \
                mock.patch.object(project_takeover, 'verified_predecessor', return_value=True):
            result, requests, calls = self.coordinator(retained, service_gone=True)
        self.assertNotIsInstance(result, TakeoverError, getattr(result, 'code', result))
        # 0.8.101: the hand-over authorizes; start_collector (account_done) runs only in installed(), below.
        self.assertEqual('authorized', result['phase'])
        self.assertEqual(['adopt_ledger', 'authorize'], calls)
        # The hand-over records nothing lost: the child finished under its old service before the stop.
        self.assertEqual(dict(lost=0, lost_held=0), {k: result['outcomes'][k] for k in ('lost', 'lost_held')},
                         result['outcomes'])
        self.assertEqual(0, result['stopped_children'])
        # The rest of the update: installed, then complete (its finish step stubbed: it checks the successor service).
        # installed()/complete() read the journal the hand-over left (the stub's intent is the earlier one) and prove the
        # answering writer through the project's protected runtime copy, which this harness does not install.
        self.operations.read_preflight = lambda: TakeoverJournal(self.state.root).read()
        verify = self.operations.verify_collector = mock.Mock(return_value=None)
        UpdateTakeover(self.state.root, self.operations).installed()
        # installed() from `authorized` starts the collector, then proves its writer (after the start, and again as the
        # retry-safe recheck): the proof step is reached, not skipped.
        self.assertEqual(2, verify.call_count)
        self.assertEqual(['adopt_ledger', 'authorize', 'start_collector'], calls)
        UpdateTakeover(self.state.root, self.operations).complete()
        self.assertEqual(['finish'], calls[3:])
        self.assertEqual(['adopt_ledger', 'authorize', 'start_collector', 'finish'], calls)
        self.assertIsNone(TakeoverJournal(self.state.root).read(), 'the completed hand-over left its journal')
        self.assertFalse(project_host_serving(self.state.root, self.project))


class HandoverStopUnitTests(unittest.TestCase):
    """UPD-0888-8/-10 at the hand-over's own boundary: which request each plan sends, and explicit failures."""
    __why_not_scenario__ = 'The hand-over client\'s request choice and failures, with the service wire mocked.'

    @staticmethod
    def old(version, *, busy=False):
        # UPD-0888-11: the busy plan the owner accepted (setup's warning named its 1 child): busy and its loss consent.
        return dict(version=version, digest='a' * 64, directory='/runtime', project_endpoint='/runtime/p.sock',
                    stop_op=True, pid=42, birth='1', service_generation=1,
                    **({'busy': True, 'lost_consent': 1} if busy else {}))

    @requirements('UPD-0888-8')
    def test_UPD_0888_8_each_plan_sends_the_stop_its_predecessor_understands(self):
        # A 0.8.88 or later service stops with held work only when told the update's documented loss; an earlier one
        # knows only the bare stop (which always ends its runs), so the busy plan sends it that.
        from codex_agents.learning_store import LearningState
        for version, busy, payload in (('0.8.88', True, {'lose_running': True}), ('0.8.88', False, {}),
                                       ('0.8.87', True, {}), ('0.8.87', False, {})):
            with self.subTest(version=version, busy=busy), tempfile.TemporaryDirectory(dir='/tmp') as folder:
                ops = takeover_owner.OwnerOperations(LearningState(Path(folder).resolve() / 'state'), Path('/cli'),
                                                     Path(folder).resolve() / 'project', mock.Mock())
                ops._service_locks = mock.Mock(return_value=[])
                census = (None, 17, {'prj_' + '1' * 32: 1} if busy else {})  # the stop-time census (UPD-0888-11)
                with mock.patch('codex_agents.client_runtime.enroll_clients'), \
                        mock.patch('codex_agents.history_api.HistoryClient._call',
                                   return_value={'stopping': True}) as call, \
                        mock.patch('codex_agents.takeover_preflight._registry', return_value=census), \
                        mock.patch('codex_agents.takeover_owner.require_free_locks'):
                    ops.stop_service(dict(project_id='prj_' + '1' * 32, root_digest='d' * 64,
                                          predecessor_service=self.old(version, busy=busy)))
                call.assert_called_once_with('service.stop_for_update', 'update-stop', payload)

    @requirements('UPD-0888-10')
    def test_UPD_0888_10_a_state_root_with_no_client_paths_fails_explicitly_and_sends_nothing(self):
        # L1: the earlier fallback sent the stop unenrolled (always refused service_refused_enrollment). Now the
        # hand-over fails at once, before any request.
        from types import SimpleNamespace
        ops = takeover_owner.OwnerOperations(SimpleNamespace(root=Path('/nonexistent-upd0888-state')), Path('/cli'),
                                             Path('/project'), mock.Mock())
        ops._service_locks = mock.Mock(return_value=[])
        with mock.patch('codex_agents.client_runtime.enroll_clients') as enrolled, \
                mock.patch('codex_agents.history_api.HistoryClient._call') as call, \
                mock.patch('codex_agents.takeover_owner.require_free_locks'):
            with self.assertRaises(StateError) as caught:
                ops.stop_service(dict(project_id='prj_' + '1' * 32, predecessor_service=self.old('0.8.88')))
        self.assertIsInstance(caught.exception, StateError)  # client_paths: the state root gives no client paths
        enrolled.assert_not_called()
        call.assert_not_called()

    @requirements('UPD-0888-10')
    def test_UPD_0888_10_the_coordinator_keeps_the_refusal_in_the_hand_over_failure(self):
        # L2: the coordinator re-raises a phase failure with its phase; the service's refusal reason survives it.
        from tests.test_b4t_takeover import Operations
        from codex_agents.update_takeover import UpdateTakeover
        with tempfile.TemporaryDirectory(prefix='b4t-', dir='/tmp') as folder:
            root = Path(folder).resolve()
            ops = Operations(root)

            def refused(journal):
                ops.act('service_stop', journal)
                raise TakeoverError('service_stop_failed', refusal='service_refused_enrollment')
            ops.stop_service = refused
            with self.assertRaises(TakeoverError) as caught:
                UpdateTakeover(root, ops).run()
        self.assertEqual(('service_stop_failed', 'hint_withdrawn'), (caught.exception.code, caught.exception.phase))
        self.assertEqual('service_refused_enrollment', caught.exception.refusal)
        self.assertIn('service_refused_enrollment', str(caught.exception))


class PlannedConsentTests(unittest.TestCase):
    """UPD-0888-8: the planning pass records whether it counted a child of this project (the busy plan), and the journal
    keeps exactly that; an idle plan records nothing new."""
    __why_not_scenario__ = 'The planning pass and journal on disposable state, with the D-UPD-1 faked census and peer.'

    @requirements('UPD-0888-8')
    def test_UPD_0888_8_the_plan_and_its_journal_record_the_busy_plan(self):
        from tests.test_dupd1_idle_handover import FLAGS, IdleHandoverTests
        from codex_agents.takeover_journal import validate
        case = IdleHandoverTests()

        def installed(root, tail):  # the launch line naming this project's installed entry: the proven path
            return [sys.executable, *FLAGS, str(root / 'project/.codex/orchestration/project_host.py'), *tail]
        for busy in (False, True):
            with self.subTest(busy=busy), case.case(busy=busy, argv=installed) as (preflight, state, project, _):
                plan = preflight.read_plan(state, project)
                self.assertEqual('busy' if busy else 'idle', plan['report']['service'])
                self.assertEqual('stop_op', plan['report']['service_stop'])
                self.assertEqual(busy, plan['intent']['predecessor_service'].get('busy', False))
                document = TakeoverJournal(state.root).create(plan['intent'], [])
                validate(document)
                self.assertEqual(busy, 'busy' in document['predecessor_service'])
                self.assertEqual(busy, TakeoverJournal(state.root).read()['predecessor_service'].get('busy', False))

    @requirements('UPD-0888-8')
    def test_UPD_0888_8_the_journal_refuses_a_busy_mark_that_is_not_true(self):
        from codex_agents.takeover_journal import JournalError, validate
        document = dict(schema_version=1, phase='intent', takeover_id='0' * 32, project_id='prj_' + '1' * 32,
                        root_digest='d' * 64, recorded_at_ms=1, updated_at_ms=1, predecessor_collector=None,
                        predecessor_service=dict(version='0.8.88', digest='a' * 64, entry_b64='eA==', busy=True),
                        successor=dict(version='0.8.89', digest='b' * 64), prior_authorization='', runs=[],
                        runs_unlisted=0)
        validate(document)
        for value in (False, 1, 'true', None):
            with self.subTest(value=value), self.assertRaises(JournalError):
                validate(dict(document, predecessor_service=dict(document['predecessor_service'], busy=value)))


class AcceptedPlanTests(unittest.TestCase):
    """UPD-0888-11/-12: the loss the owner accepted (the child count setup's warning showed) is carried from setup through
    the CLI into the journal, and only that consent lets the hand-over end a running child: by the stop operation's
    `lose_running` (0.8.88 and later), by the bare stop an earlier service ends its runs on, or by a signal (a service
    without the stop operation). The planning pass (read_plan) derives the busy mark and the stop path here."""
    __why_not_scenario__ = 'Planning, journal and stop decisions on disposable state, the census, peer and wire faked.'
    PROJECT = 'prj_' + '1' * 32

    @requirements('UPD-0888-11', 'UPD-0888-14')
    def test_UPD_0888_11_the_plan_the_owner_accepted_decides_the_stop(self):
        from tests.test_b4t_takeover import A
        from tests.test_dupd1_idle_handover import FLAGS, IdleHandoverTests
        from codex_agents.takeover_preflight import consented_intent
        case = IdleHandoverTests()

        def installed(root, tail):  # the launch line naming this project's installed entry: the proven path
            return [sys.executable, *FLAGS, str(root / 'project/.codex/orchestration/project_host.py'), *tail]
        # (predecessor version, T0 census counts a child, the owner's consent, the stop request sent or None)
        for version, busy, consent, sent in (('0.8.88', False, 0, {}), ('0.8.88', True, 1, {'lose_running': True}),
                                             ('0.8.88', True, 0, {}), ('0.8.84', True, 1, {}), ('0.8.84', True, 0, None)):
            with self.subTest(version=version, busy=busy, consent=consent), \
                    case.case(busy=busy, argv=installed) as (preflight, state, project, _), \
                    mock.patch.object(preflight, 'trusted_package', return_value=dict(version=version, digest=A)):
                plan = preflight.read_plan(state, project)
                self.assertEqual(('busy' if busy else 'idle', 'stop_op'),
                                 (plan['report']['service'], plan['report']['service_stop']))
                TakeoverJournal(state.root).create(consented_intent(plan['intent'], consent), [])
                journal = TakeoverJournal(state.root).read()
                self.assertEqual(busy, journal['predecessor_service'].get('busy', False))
                ops = takeover_owner.OwnerOperations(state, Path('/cli'), project, lambda: journal)
                lost = busy and not consent
                # The final census (collector stopped, hint not yet withdrawn): an unconsented child stops the update.
                if lost:
                    with self.assertRaises(TakeoverError) as caught:
                        ops.reconcile_runs(journal, late=False)
                    self.assertEqual('child_run_started', caught.exception.code)
                else:
                    journal = ops.reconcile_runs(journal, late=False)
                # The stop (as a resumed hand-over runs it; the stop-time census is the same faked one).
                refusal = HistoryError('history_orchestration_pending') if lost and sent is not None else None
                with mock.patch('codex_agents.client_runtime.enroll_clients'), \
                        mock.patch('codex_agents.history_api.HistoryClient._call', side_effect=refusal,
                                   return_value={'stopping': True}) as call, \
                        mock.patch('codex_agents.takeover_owner.require_free_locks'), \
                        mock.patch.object(ops, '_service_answers', return_value=True), \
                        mock.patch('codex_agents.takeover_owner.time.monotonic', side_effect=[0, 31]), \
                        mock.patch('codex_agents.takeover_owner.pin_predecessor',
                                   side_effect=AssertionError('the hand-over pinned the service for a signal')), \
                        mock.patch('os.kill', side_effect=AssertionError('signalled')):
                    if lost:
                        with self.assertRaises(TakeoverError) as caught:
                            ops.stop_service(journal)
                        self.assertEqual('service_still_finishing', caught.exception.code)
                    else:
                        ops.stop_service(journal)
                if sent is None:
                    call.assert_not_called()
                else:
                    call.assert_called_once_with('service.stop_for_update', 'update-stop', sent)

    @requirements('UPD-0888-11')
    def test_UPD_0888_11_more_children_than_the_owner_accepted_are_not_ended(self):
        # Setup showed 1 child run; 2 are counted when the stop is due: the consent does not cover them.
        old = HandoverStopUnitTests.old('0.8.88', busy=True)
        self.assertEqual(1, old['lost_consent'])
        journal = dict(project_id=self.PROJECT, root_digest='d' * 64, predecessor_service=old)
        ops = takeover_owner.OwnerOperations(SimpleNamespace(root=Path('/state')), Path('/cli'), Path('/project'),
                                             mock.Mock())
        ops._service_locks = mock.Mock(return_value=[])
        with mock.patch('codex_agents.takeover_preflight._registry', return_value=(None, 17, {self.PROJECT: 2})):
            with self.assertRaises(TakeoverError) as caught:
                ops.reconcile_runs(journal, late=False)
            self.assertEqual('child_run_started', caught.exception.code)
            with mock.patch('codex_agents.takeover_preflight.client_paths', side_effect=lambda state: state), \
                    mock.patch('codex_agents.client_runtime.enroll_clients'), \
                    mock.patch('codex_agents.history_api.HistoryClient._call',
                               side_effect=HistoryError('history_orchestration_pending')) as call, \
                    mock.patch('codex_agents.takeover_owner.require_free_locks'), \
                    mock.patch.object(ops, '_service_answers', return_value=True), \
                    mock.patch('codex_agents.takeover_owner.time.monotonic', side_effect=[0, 31]):
                with self.assertRaises(TakeoverError) as caught:
                    ops.stop_service(journal)
        self.assertEqual('service_still_finishing', caught.exception.code)
        call.assert_called_once_with('service.stop_for_update', 'update-stop', {})

    def signal_case(self, *, consent):
        """A service without the stop operation (the signal path), whose project counts 1 child when the stop is due."""
        old = dict(version='0.8.66', digest='a' * 64, directory='/old-host', entry='/old/project_host.py', pid=42,
                   birth=17, service_stop='signal', busy=True, **({'lost_consent': consent} if consent else {}))
        journal = dict(project_id=self.PROJECT, root_digest='d' * 64, predecessor_service=old)
        ops = takeover_owner.OwnerOperations(SimpleNamespace(root=Path('/state')), Path('/cli.py'), Path('/project'),
                                             mock.Mock())
        ops._service_locks = mock.Mock(return_value=[])
        return ops, journal

    @requirements('UPD-0888-12')
    def test_UPD_0888_12_a_signal_only_predecessor_is_not_signalled_without_consent(self):
        ops, journal = self.signal_case(consent=0)
        with mock.patch('codex_agents.takeover_preflight._registry', return_value=(None, 17, {self.PROJECT: 1})), \
                mock.patch('codex_agents.process_tree.process_gone', return_value=False), \
                mock.patch('codex_agents.takeover_owner.pin_predecessor',
                           side_effect=AssertionError('a running child was signalled without consent')) as pin, \
                mock.patch('codex_agents.takeover_owner.require_free_locks'), \
                mock.patch.object(ops, '_service_answers', return_value=True), \
                mock.patch('codex_agents.takeover_owner.time.monotonic', side_effect=[0, 31]), \
                mock.patch('codex_agents.takeover_owner.time.sleep'):
            with self.assertRaises(TakeoverError) as caught:
                ops.reconcile_runs(journal, late=False)
            self.assertEqual('child_run_started', caught.exception.code)
            with self.assertRaises(TakeoverError) as caught:
                ops.stop_service(journal)
        self.assertEqual('service_still_finishing', caught.exception.code)
        pin.assert_not_called()
        self.assertFalse(ops.killed)

    @requirements('UPD-0888-12')
    def test_UPD_0888_12_a_journal_that_names_no_stop_path_is_gated_like_the_signal_path(self):
        # K4 (defensive): the journal validation lets service_stop be absent; such a journal falls to the signal path,
        # which ends a counted child only under the owner's consent, like a journal that names 'signal'.
        ops, journal = self.signal_case(consent=0)
        journal = dict(journal, predecessor_service={key: value for key, value in journal['predecessor_service'].items()
                                                     if key != 'service_stop'})
        journal['predecessor_service']['project_endpoint'] = '/old-host/p.sock'
        with mock.patch('codex_agents.takeover_preflight._registry', return_value=(None, 17, {self.PROJECT: 1})), \
                mock.patch('codex_agents.process_tree.process_gone', return_value=False), \
                mock.patch('codex_agents.takeover_owner.pin_predecessor',
                           side_effect=AssertionError('a running child was signalled without consent')) as pin, \
                mock.patch('codex_agents.takeover_owner.require_free_locks'), \
                mock.patch.object(ops, '_service_answers', return_value=True), \
                mock.patch('codex_agents.takeover_owner.time.monotonic', side_effect=[0, 31]), \
                mock.patch('codex_agents.takeover_owner.time.sleep'):
            with self.assertRaises(TakeoverError) as caught:
                ops.stop_service(journal)
        self.assertEqual('service_still_finishing', caught.exception.code)
        pin.assert_not_called()
        self.assertFalse(ops.killed)

    @requirements('UPD-0888-12')
    def test_UPD_0888_12_the_consented_signal_plan_still_stops_its_predecessor(self):
        ops, journal = self.signal_case(consent=1)
        pin = mock.Mock(identity=dict(birth=17))
        pin.stop.return_value = False
        with mock.patch('codex_agents.takeover_preflight._registry', return_value=(None, 17, {self.PROJECT: 1})), \
                mock.patch('codex_agents.process_tree.process_gone', return_value=False), \
                mock.patch('codex_agents.takeover_owner.pin_predecessor', return_value=pin), \
                mock.patch('codex_agents.takeover_owner.require_free_locks'):
            ops.stop_service(journal)
        pin.stop.assert_called_once_with()

    @requirements('UPD-0888-11', 'UPD-0888-12')
    def test_UPD_0888_11_a_census_that_cannot_be_read_never_lets_a_child_be_ended(self):
        # K4 (defensive; a validated journal always names its root_digest and project_id): with no census to read,
        # nothing proves that no unaccepted child runs, even under the owner's consent. The final census refuses, the
        # signal path sends no signal, and a service that ends its runs on any stop is sent none.
        signal_ops, signal_journal = self.signal_case(consent=1)
        stop_old = dict(HandoverStopUnitTests.old('0.8.84', busy=True), entry='/old/project_host.py')
        stop_ops = takeover_owner.OwnerOperations(SimpleNamespace(root=Path('/state')), Path('/cli'), Path('/project'),
                                                  mock.Mock())
        stop_ops._service_locks = mock.Mock(return_value=[])
        for name, ops, journal in (('signal', signal_ops, signal_journal),
                                   ('stop_op', stop_ops, dict(project_id=self.PROJECT, predecessor_service=stop_old))):
            unread = {key: value for key, value in journal.items() if key != 'root_digest'}
            with self.subTest(name), \
                    mock.patch('codex_agents.takeover_preflight._registry',
                               side_effect=AssertionError('no census without a root digest')), \
                    mock.patch('codex_agents.takeover_preflight.client_paths', side_effect=lambda state: state), \
                    mock.patch('codex_agents.client_runtime.enroll_clients'), \
                    mock.patch('codex_agents.history_api.HistoryClient._call', return_value={'stopping': True}) as call, \
                    mock.patch('codex_agents.process_tree.process_gone', return_value=False), \
                    mock.patch('codex_agents.takeover_owner.pin_predecessor',
                               side_effect=AssertionError('signalled with no census')) as pin, \
                    mock.patch('codex_agents.takeover_owner.require_free_locks'), \
                    mock.patch.object(ops, '_service_answers', return_value=True), \
                    mock.patch('codex_agents.takeover_owner.time.monotonic', side_effect=[0, 31]), \
                    mock.patch('codex_agents.takeover_owner.time.sleep'), \
                    mock.patch.object(ops, '_launch_snapshot', return_value=[]), \
                    mock.patch.object(takeover_owner.TakeoverJournal, 'reconcile', lambda journal, document, runs: document):
                with self.assertRaises(TakeoverError) as caught:
                    ops.reconcile_runs(unread, late=False)
                self.assertEqual('predecessor_unverified', caught.exception.code)
                with self.assertRaises(TakeoverError) as caught:
                    ops.stop_service(unread)
                self.assertEqual('service_still_finishing', caught.exception.code)
                pin.assert_not_called()
                call.assert_not_called()
                self.assertFalse(ops.killed)


class ConsentCarriedTests(unittest.TestCase):
    """UPD-0888-11: setup passes the child count its warning showed; the CLI records it in the hand-over's intent."""
    __why_not_scenario__ = 'The wizard step and owner command boundaries, with the command and planning pass mocked.'

    def wizard(self, children):
        from setup_wizard.flow import Wizard
        wizard = Wizard.__new__(Wizard)
        wizard.project, wizard.t = '/project', mock.Mock()
        wizard.takeover_plan = dict(takeover='planned', children=children, service_version='0.8.87',
                                    records_upgrade=False)
        wizard.ledger_upgrade_approved, wizard.takeover_active, wizard.install_exists = False, False, False
        wizard.last_reply = dict(ready=True, takeover=False)
        wizard.run_owner_cli = mock.Mock(return_value=0)
        wizard.forget_refused, wizard.begin_step = mock.Mock(), mock.Mock()
        self.assertTrue(wizard.prepare_update_takeover())
        return wizard

    @requirements('UPD-0888-11')
    def test_UPD_0888_11_setup_passes_the_child_count_its_warning_showed(self):
        shown = self.wizard(1)
        # Correction 1 (UPD-0888-7 decision): the warning names a number of runs, not particular runs.
        self.assertIn(mock.call('warn', "This project's service (CoCoLo 0.8.87) is running 1 child run. The update "
                                "may end up to 1 child run as lost, including runs that replace those currently "
                                "running. Finished results are kept and can still be recorded."),
                      shown.t.list_add.call_args_list)
        self.assertIn(mock.call('warn', "This project's service (CoCoLo 0.8.87) is running 2 child runs. The update "
                                "may end up to 2 child runs as lost, including runs that replace those currently "
                                "running. Finished results are kept and can still be recorded."),
                      self.wizard(2).t.list_add.call_args_list)
        arguments = shown.run_owner_cli.call_args.args
        self.assertEqual('1', arguments[arguments.index('--lose-children') + 1])
        self.assertNotIn('--lose-children', self.wizard(0).run_owner_cli.call_args.args)

    @requirements('UPD-0888-11')
    def test_UPD_0888_11_the_owner_command_records_the_consent_in_the_intent(self):
        import cli
        from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST
        parsed = cli.build_parser().parse_args(['learning-update-takeover', '--project-root', '/project',
                                                '--lose-children', '2'])
        self.assertEqual(2, parsed.lose_children)
        self.assertEqual(0, cli.build_parser().parse_args(['learning-update-takeover', '--project-root',
                                                           '/project']).lose_children)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.build_parser().parse_args(['learning-update-takeover', '--project-root', '/project',
                                           '--lose-children', '-1'])
        for given, recorded in ((0, None), (2, 2)):
            with self.subTest(given=given):
                intent = dict(project_id='prj_' + '1' * 32, root_digest='d' * 64, predecessor_collector=None,
                              predecessor_service=dict(version='0.8.87', digest='a' * 64, busy=True),
                              successor=dict(version=PACKAGE_VERSION, digest=COLLECTOR_RUNTIME_DIGEST),
                              prior_authorization=b'')
                planned = dict(needed=True, intent=intent, report=dict(records_upgrade=False))
                seen = []

                def owner(operations, action):
                    seen.append(operations.read_preflight())
                    return dict(phase='account_done', runs=[], outcomes=dict(lost=0, lost_held=0, finished_kept=0,
                                                                             refused_unverifiable=0))
                args = SimpleNamespace(state_root=Path('/state'), project_root=Path('/project'), action='run',
                                       upgrade_ledger=False, lose_children=given)
                with mock.patch.object(cli.os, 'lstat'), \
                        mock.patch.object(cli, 'LearningState', return_value=SimpleNamespace(root=Path('/state'))), \
                        mock.patch.object(cli, 'validate_collector_runtime'), \
                        mock.patch('codex_agents.takeover_preflight.read_plan', return_value=planned), \
                        mock.patch('codex_agents.takeover_owner.run_owner_takeover', side_effect=owner), \
                        mock.patch('codex_agents.client_runtime.account_takeover_report_client', return_value=None):
                    report = cli._run_update_takeover(args)
                self.assertTrue(report['ready'], report)
                self.assertEqual(recorded, seen[0]['predecessor_service'].get('lost_consent'))
                self.assertNotIn('lost_consent', intent['predecessor_service'], 'the planning pass result was changed')


class ServiceStopGateTests(unittest.TestCase):
    """UPD-0888-13: the service's idle-only stop is decided where it is acted on. The grant (writer thread) is only a
    request: the owner thread's act point rechecks held work under the stop gate, and any request admitted for a host
    meanwhile cancels it; once committed, nothing more is admitted. A pass that fails withdraws the grant. The
    `lose_running` stop (the consented busy plan) is acted on as before."""
    __why_not_scenario__ = "The service host's own stop gate, on a host built without sockets or a store."

    def host(self):
        import threading
        from codex_agents.service_host import ProjectServiceHost
        host = ProjectServiceHost.__new__(ProjectServiceHost)
        host._pid, host._thread, host._closed = os.getpid(), threading.current_thread(), False
        host._stop_gate, host._work_seen, host._update_stop_requested = threading.Lock(), False, False
        host._frontend, host._runtime, host._driver = mock.Mock(), mock.Mock(), None
        host.held = False
        host.work_held = lambda: host.held
        return host

    @staticmethod
    def request(host, operation, payload, client):
        from codex_agents.history_api import HistoryRequest, history_request_digest
        from codex_agents.hosts import OWNER_CLIENT  # noqa: F401
        request = HistoryRequest(1, operation, 'update-stop' if operation == 'service.stop_for_update' else 'read',
                                 'prj_' + '1' * 32, 'a' * 64, payload)
        enrolled = SimpleNamespace(role='host', host_client=client, request_digest=history_request_digest(request))
        host._frontend.context.return_value = SimpleNamespace(kind='project', enrolled=enrolled)
        return host._authorize_history(request, 'token')

    def grant(self, host, payload=None):
        from codex_agents.hosts import OWNER_CLIENT
        self.assertIsNotNone(self.request(host, 'service.stop_for_update', payload or {}, OWNER_CLIENT))

    def admit(self, host):
        from codex_agents.hosts import CODEX_HOST_CLIENT
        return self.request(host, 'history.read_record', {'record_id': 'rec_' + '1' * 32}, CODEX_HOST_CLIENT)

    @requirements('UPD-0888-13')
    def test_UPD_0888_13_work_admitted_in_the_same_pass_as_the_grant_cancels_it(self):
        host = self.host()

        def step():  # within one owner pass: the stop is granted (writer thread), then a run is attached and held
            self.grant(host)
            host.held = True
        host._frontend.step.side_effect = step
        host.serve_once()
        self.assertFalse(host.update_stop_due(), 'the service would stop with the work admitted in its pass')
        self.assertFalse(host.stopping_for_update())

    @requirements('UPD-0888-13')
    def test_UPD_0888_13_a_request_admitted_after_the_grant_cancels_it(self):
        host = self.host()
        self.grant(host)
        self.assertIsNotNone(self.admit(host))
        self.assertFalse(host.stopping_for_update(), 'a request admitted after the grant did not cancel it')
        self.assertFalse(host.update_stop_due())

    @requirements('UPD-0888-13')
    def test_UPD_0888_13_the_act_point_rechecks_held_work(self):
        host = self.host()
        self.grant(host)
        host.held = True  # held since the last pass's check (a run the owner thread holds)
        self.assertFalse(host.update_stop_due())
        self.assertFalse(host.stopping_for_update())

    @requirements('UPD-0888-13')
    def test_UPD_0888_13_a_committed_idle_stop_admits_nothing_more(self):
        host = self.host()
        self.grant(host)
        self.assertTrue(host.update_stop_due())
        self.assertIsNone(self.admit(host), 'a request was admitted by a service committed to stop')
        self.assertTrue(host.update_stop_due())
        self.grant(host)  # a repeated stop request keeps the committed stop
        self.assertTrue(host.update_stop_due())

    @requirements('UPD-0888-13')
    def test_UPD_0888_13_a_failed_pass_withdraws_the_idle_only_grant(self):
        host = self.host()
        self.grant(host)
        host._frontend.step.side_effect = RuntimeError('pass failed')
        with self.assertRaises(RuntimeError):
            host.serve_once()
        self.assertFalse(host.stopping_for_update(), 'the grant survived a failed pass')
        self.assertFalse(host.update_stop_due())

    @requirements('UPD-0888-13')
    def test_UPD_0888_13_the_consented_lose_running_stop_is_acted_on_with_held_work(self):
        host = self.host()
        host._work_seen = host.held = True
        self.grant(host, {'lose_running': True})
        self.assertIsNotNone(self.admit(host))
        self.assertTrue(host.update_stop_due())


class HandoverWordingTests(unittest.TestCase):
    """UPD-0888-15 (review D): what the update says matches what it did, no broader."""
    __why_not_scenario__ = "The hand-over's own failure messages and the troubleshooting page, read directly."

    @requirements('UPD-0888-15')
    def test_UPD_0888_15_the_failures_say_exactly_what_happened(self):
        finishing = str(TakeoverError('service_still_finishing', phase='hint_withdrawn', lost=3))
        # Nothing was ended, and the journal's planned runs are not what the service holds now: no count, no "told to stop".
        self.assertIn('nothing was stopped', finishing)
        self.assertIn('./setup.sh --update', finishing)
        self.assertNotIn('told to stop', finishing)
        self.assertNotIn('3 child', finishing)
        # K2: the held work waits on the collector the hand-over keeps paused; no promise that nothing else waits.
        self.assertIn('The update keeps the collector paused until it finishes', finishing)
        # Correction 5 (UPD-0888-7 decision): each call retries for up to 10 minutes (ACCOUNT_RETRY_SECONDS), then fails.
        self.assertIn('may wait (each call up to 10 minutes) and then fail', finishing)
        self.assertNotIn("until its run's deadline", finishing)
        self.assertNotIn('Nothing else needs doing', finishing)
        undone = str(TakeoverError('child_run_started', phase='collector_stopped', undone=True, lost=1))
        # K4: the consent is a number of runs (a run started after the plan counts too), never particular runs.
        self.assertIn("more child runs than setup's warning showed", undone)
        self.assertIn('a run that started after setup showed its plan counts too', undone)
        self.assertIn('nothing was stopped', undone)
        self.assertIn('The update was undone', undone)
        # K4: those runs go on only once the collector runs again (next use); no unconditional "keeps running".
        self.assertIn('The collector starts again on next use', undone)
        self.assertIn('those runs can then finish normally', undone)
        # Correction 5: until the collector has started, each call retries for up to 10 minutes, then the run fails.
        self.assertIn('until it has started, each of their calls to it is retried for up to 10 minutes, after which '
                      'that run fails', undone)
        self.assertNotIn('any of their calls to it wait', undone)
        self.assertNotIn('keeps running', undone)
        self.assertIn('When they have finished, run ./setup.sh --update again', undone)
        kept = str(TakeoverError('child_run_started', phase='collector_stopped', undone=False))
        self.assertNotIn('undone', kept)
        self.assertIn('the collector stays paused, so those runs wait for it (each call up to 10 minutes, then the run '
                      'fails)', kept)
        self.assertNotIn('keeps running', kept)
        # Correction 2: after an unsuccessful undo a rerun is a retry, not a guaranteed restore.
        self.assertIn('Run ./setup.sh --update again now to retry restoring the previous state', kept)
        self.assertNotIn('puts everything back', kept)

    @requirements('UPD-0888-15')
    def test_UPD_0888_15_the_troubleshooting_page_names_the_consent_rule(self):
        root = Path(__file__).resolve().parents[3]
        page = ' '.join((root / 'docs/troubleshooting.md').read_text().split())
        for text in ('child_run_started', "Only as many child runs as setup's warning showed may be ended",
                     'a number of runs, not particular runs', '--lose-children',
                     # K4: after the undo the runs go on once the collector starts again (next use).
                     'The collector starts again on next use (any CoCoLo command starts it); those runs can then '
                     'finish normally',
                     # Correction 5: each call retries for up to 10 minutes, then the run fails.
                     'until it has started, each of their calls to it is retried for up to 10 minutes, after which '
                     'that run fails',
                     'those runs wait for it (each call up to 10 minutes, then the run fails)',
                     # Correction 2: after an unsuccessful undo a rerun is a retry, not a guaranteed restore.
                     'Run `./setup.sh --update` again now to retry restoring the previous state',
                     # K2 + correction 5: service_still_finishing's held work waits on the paused collector.
                     "The update keeps the collector paused until it finishes, so that work cannot reach the "
                     "collector and may wait (each call up to 10 minutes) and then fail"):
            self.assertIn(text, page)
        # The earlier promise, broader than the code (an acknowledged stop can be withdrawn, and a late child is not
        # always refused by the service itself), is gone; so are the identity promises (K4) and "nothing else" (K2).
        for text in ('The old service makes the last check itself', 'Only the child runs setup warned about',
                     'that run keeps running', 'nothing else needs doing', "until its run's deadline",
                     'any of their calls to it wait', 'puts everything back as it was', 'that run ends as lost'):
            self.assertNotIn(text, page)
        changelog = ' '.join((root / 'CHANGELOG.md').read_text().split())
        self.assertNotIn('A child that starts after setup showed its plan is never ended', changelog)
        self.assertIn('a number of runs, not particular runs', changelog)
        # Corrections 1 and 5: the CHANGELOG quotes setup's count warning and the 10-minute call bound.
        self.assertIn('may end up to N child runs as lost, including runs that replace those currently running',
                      changelog)
        self.assertIn('each of their calls to it is retried for up to 10 minutes, after which that run fails', changelog)
        self.assertIn('may wait (each call up to 10 minutes) and then fail', changelog)
        for text in ('that run ends as lost', "until its run's deadline"):
            self.assertNotIn(text, changelog)
