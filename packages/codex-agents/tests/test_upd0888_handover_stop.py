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
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from test_framework import requirements

from tests.support import ORCHESTRATION_ROOT
from tests.test_bridge import null_filled, result
from tests.test_dcap1_dispatch import DcapHarness

from codex_agents import project_driver, takeover_owner
from codex_agents.collector_client import PACKAGE_VERSION
from codex_agents.collector_paths import CollectorPaths, _canonical_project_root
from codex_agents.history_api import HistoryClient
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_contracts import keyed_digest
from codex_agents.project_host_client import _hinted_host, project_host_serving
from codex_agents.takeover_journal import TakeoverJournal
from codex_agents.takeover_preflight import _registry
from codex_agents.takeover_process import Kernel
from codex_agents.update_takeover import TakeoverError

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
    def handover_journal(self, *, version=PACKAGE_VERSION, project_id=None, digest=None, directory=None):
        """The journal the update writes for this project's running service, through the real `TakeoverJournal.create`
        (the planning pass's shape: entry and runtime folder become entry_b64 and directory_digest). Whether the plan is
        busy is the planning pass's own census of this project's counted children (`_registry`), read now (T0)."""
        paths = CollectorPaths(self.state.root)
        scope, endpoints, live = _hinted_host(paths, self.project, any_runtime=True)
        self.assertTrue(live)
        self.endpoint = endpoints[1]
        root = _canonical_project_root(self.project)
        root_digest = keyed_digest(self.state.digest_key(), str(root))
        _, _, children = _registry(self.state, root_digest)
        service = dict(version=version, digest=digest or scope.runtime_digest,
                       entry=str(root / '.codex/orchestration/project_host.py'),
                       directory=str(directory or endpoints[1].parent),
                       project_endpoint=str(endpoints[1]), stop_op=True, service_stop='stop_op',
                       service_generation=scope.supervisor_generation, pid=os.getpid(),
                       birth=Kernel().identity(os.getpid())['birth'])
        if children.get(self.project_id, 0):
            service['busy'] = True  # read_plan's rule: the plan counted a child, and the update said it ends as lost
        intent = dict(project_id=project_id or self.project_id, root_digest=root_digest,
                      predecessor_collector=None, predecessor_service=service,
                      successor=dict(version='0.8.89', digest=SUCCESSOR), prior_authorization=b'')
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

    def assert_stopped_by_its_own_stop(self, host, failure, requests):
        self.assertEqual([('service.stop_for_update', 'accepted', None)], requests,
                         f'the hand-over\'s authenticated stop was refused; the hand-over ended with {failure}')
        self.assertIsNone(failure, f'the hand-over stop failed: {failure}')
        self.assertTrue(host.stopping_for_update(), 'the service never received the authenticated stop')
        self.wait_for(lambda: not project_host_serving(self.state.root, self.project), seconds=30)

    def start_child(self):
        """A real child run, held running at a gate the test opens (the busy-child technique of test_project_driver)."""
        context, route_path, orchestration, run_handle = self.open_run()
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
        # stop; only its own stop operation can. Its account slot is still counted, so the plan is the busy one.
        with mock.patch.object(project_driver.RunDriver, '_dispatch_stopped', return_value=None):
            run, _ = self.refused_review()
            host = self.hosts[-1]
            stuck = [r for r in host._driver._runs.values() if r.key[0] == run[3]][0]
            self.assertEqual('ready', stuck.state)
            self.assertEqual(1, self.account_slots())
            failure, requests = self.hand_over()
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
        journal = self.handover_journal()  # T0: the child is counted, the busy plan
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
        failure, requests = self.hand_over(journal)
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


class HandoverStopUnitTests(unittest.TestCase):
    """UPD-0888-8/-10 at the hand-over's own boundary: which request each plan sends, and explicit failures."""
    __why_not_scenario__ = 'The hand-over client\'s request choice and failures, with the service wire mocked.'

    @staticmethod
    def old(version, *, busy=False):
        return dict(version=version, digest='a' * 64, directory='/runtime', project_endpoint='/runtime/p.sock',
                    stop_op=True, pid=42, birth='1', service_generation=1, **({'busy': True} if busy else {}))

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
                with mock.patch('codex_agents.client_runtime.enroll_clients'), \
                        mock.patch('codex_agents.history_api.HistoryClient._call',
                                   return_value={'stopping': True}) as call, \
                        mock.patch('codex_agents.takeover_owner.require_free_locks'):
                    ops.stop_service(dict(project_id='prj_' + '1' * 32, predecessor_service=self.old(version, busy=busy)))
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
            with self.assertRaises(Exception) as caught:
                ops.stop_service(dict(project_id='prj_' + '1' * 32, predecessor_service=self.old('0.8.88')))
        self.assertNotIsInstance(caught.exception, AssertionError)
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
