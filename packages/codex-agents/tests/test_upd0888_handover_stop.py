"""UPD-0888-7 (docs/requirements/upd0888/FIX-STOP.md): the update hand-over stops a running project service through the
service's own authenticated `service.stop_for_update`.

Integration stage: the in-process collector, account and project services (the D-CAP-1 harness), with real
enrollment, real sockets and the real service; the hand-over's own phases (`OwnerOperations.withdraw_hint`, then
`stop_service`) run from a `LearningState`, exactly as `cli.py learning-update-takeover` builds them, on a journal
written by the real `TakeoverJournal` in the shape the planning pass gives a 0.8.87 service (`service_stop` stop_op).
Two facts are set by the test: the successor's runtime digest differs from the running service's (so the running
service is a predecessor; the in-process service is this build's code, whose stop operation and its OWNER_CLIENT check
are unchanged since 0.8.87), and the service's process is this test process (its socket peer), so the journal's pid
and birth are this process's own. Nothing about enrollment is mocked. The stop must never signal.
"""
import contextlib
import os
from unittest import mock

from test_framework import requirements

from tests.support import ORCHESTRATION_ROOT
from tests.test_dcap1_dispatch import DcapHarness

from codex_agents import project_driver, takeover_owner
from codex_agents.collector_paths import CollectorPaths, _canonical_project_root
from codex_agents.history_api import HistoryClient
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_contracts import keyed_digest
from codex_agents.project_host_client import _hinted_host, project_host_serving
from codex_agents.takeover_journal import TakeoverJournal
from codex_agents.takeover_process import Kernel
from codex_agents.update_takeover import TakeoverError

WHY = ('Real services, enrollment and stop on disposable state; only the successor digest and the service pid '
       '(this process, the in-process service\'s peer) are set by the test.')
SUCCESSOR = 'f' * 64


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


class HandoverStopTests(DcapHarness):
    def handover_journal(self):
        """The journal the update writes for this project's running service (0.8.87-shaped, its own stop op)."""
        paths = CollectorPaths(self.state.root)
        scope, endpoints, live = _hinted_host(paths, self.project, any_runtime=True)
        self.assertTrue(live)
        root = _canonical_project_root(self.project)
        service = dict(version='0.8.87', digest=scope.runtime_digest,
                       entry=str(root / '.codex/orchestration/project_host.py'), directory=str(endpoints[1].parent),
                       project_endpoint=str(endpoints[1]), stop_op=True, service_stop='stop_op',
                       service_generation=scope.supervisor_generation, pid=os.getpid(),
                       birth=Kernel().identity(os.getpid())['birth'])
        intent = dict(project_id=self.project_id, root_digest=keyed_digest(self.state.digest_key(), str(root)),
                      predecessor_collector=None, predecessor_service=service,
                      successor=dict(version='0.8.88', digest=SUCCESSOR), prior_authorization=b'')
        journal = TakeoverJournal(self.state.root)
        journal.create(intent, [])
        return journal.read()

    def hand_over(self):
        """withdraw_hint then stop_service, as the hand-over runs them; every stop request's outcome is recorded."""
        journal = self.handover_journal()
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
        failure = None
        with mock.patch.object(takeover_owner, 'COLLECTOR_RUNTIME_DIGEST', SUCCESSOR), \
                mock.patch.object(HistoryClient, '_call', recorded), no_signal_sent():
            try:
                operations.withdraw_hint(journal)
                operations.stop_service(journal)
            except TakeoverError as error:
                failure = error.code
            finally:
                operations.close()
        return failure, requests

    def assert_stopped_by_its_own_stop(self, host, failure, requests):
        self.assertEqual([('service.stop_for_update', 'accepted', None)], requests,
                         f'the hand-over\'s authenticated stop was refused; the hand-over ended with {failure}')
        self.assertIsNone(failure, f'the hand-over stop failed: {failure}')
        self.assertTrue(host.stopping_for_update(), 'the service never received the authenticated stop')
        self.wait_for(lambda: not project_host_serving(self.state.root, self.project), seconds=30)

    @requirements('UPD-0888-7', why_not_scenario=WHY)
    def test_UPD_0888_7_an_idle_service_accepts_the_hand_overs_own_stop(self):
        host = self.hosts[-1]
        failure, requests = self.hand_over()
        self.assert_stopped_by_its_own_stop(host, failure, requests)

    @requirements('UPD-0888-7', why_not_scenario=WHY)
    def test_UPD_0888_7_a_service_holding_a_stuck_run_is_stopped_by_the_hand_over(self):
        # The owner's 0.8.85 -> 0.8.87 update (D1121): the service held a stuck run (no child, so the plan was the idle
        # stop), which a withdrawn hint does not stop; only its own stop operation can.
        with mock.patch.object(project_driver.RunDriver, '_dispatch_stopped', return_value=None):
            run, _ = self.refused_review()
            host = self.hosts[-1]
            stuck = [r for r in host._driver._runs.values() if r.key[0] == run[3]][0]
            self.assertEqual('ready', stuck.state)
            self.assertEqual(1, self.account_slots())
            failure, requests = self.hand_over()
        self.assert_stopped_by_its_own_stop(host, failure, requests)
