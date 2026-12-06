"""UNFREEZE (owner decision 1065, docs/requirements/unfreeze): every proof the restart needs fails closed.

Integration stage for the service refusals (the in-process services of test_unfreeze_restart's harness; only the
service's launch line is faked). Unit stage for the launch journal proof on its own (a disposable journal with real
processes): a live child, an unreadable entry, a held run with no entry.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements

from tests.support import ORCHESTRATION_ROOT, TEMP_ROOT
from tests.test_launch_journal import BRIDGE, OTHER, TAG, birth, claimed, spawn
from tests.test_unfreeze_restart import COMMAND, MARKERS, WHY, UnfreezeHarness

from codex_agents import launch_journal, service_restart
from codex_agents.collector_paths import _canonical_project_root
from codex_agents.host_commands import PRIMARY_HOST_COMMANDS
from codex_agents.launch_journal import JournalError, LaunchJournal, new_process_token
from codex_agents.project_host_client import project_host_serving

UNIT = 'Unit: the journal proof on a disposable journal with real processes; the services are the integration tests.'


def process_intent(journal, project_id, token=None):
    token = token or new_process_token()
    journal.process_intent(token, run_handle='hrn_' + 'f' * 48, attempt=1, host_client='codex-host-v1',
                           lease={'project_id': project_id}, identity_digest='c' * 64,
                           claim_request_id='claim-' + 'f' * 32, storage_evidence=b'{"evidence":1}', workspace=None)
    return token



class RefusalHarness(UnfreezeHarness):
    def assert_unchanged(self, host, slots):
        """Nothing changed: the same service still serves, holding what it held, and can still launch."""
        self.assertIs(host, self.hosts[-1])
        self.assertFalse(host._closed)
        self.assertTrue(project_host_serving(self.state.root, self.project))
        self.assertEqual(slots, self.account_slots())
        self.assertEqual([], self.replacements)
        self.assert_launches_open(host)

    def assert_launches_open(self, host):
        """FIX-R1 H1: the service's launch gate is open: a claim intent (the first step of every launch) is written."""
        journal = host._driver._journal
        token = process_intent(journal, self.project_id)
        journal.remove(token)

    def launches(self):
        return self.state.root / 'projects' / self.project_id / 'launches'

    def stop_directly(self, digest):
        """The service's own stop operation, sent as the restart sends it (owner enrollment, this digest), but with
        none of the command's own checks: the service's decision alone. Enrolled on this thread only, so a dispatch
        running on another thread of this test process keeps its own enrollment (as separate processes would)."""
        from codex_agents.client_runtime import _read_runtime_endpoints, enroll_clients, thread_enrollment
        from codex_agents.history_api import HistoryClient
        from codex_agents.hosts import OWNER_CLIENT
        from codex_agents.takeover_preflight import client_paths
        paths, root = client_paths(self.state), _canonical_project_root(Path(self.project))
        scope, endpoints = _read_runtime_endpoints(paths, root, any_runtime=True)
        with thread_enrollment('unfreeze-direct-stop'):
            enroll_clients(paths, root, scope, (endpoints[1],), host_client=OWNER_CLIENT)
            return HistoryClient(endpoints[1], scope.project_id, scope.runtime_digest, timeout=30)._call(
                'service.stop_for_restart', 'restart-stop',
                {'proof_digest': digest, 'decide_by_ms': time.time_ns() // 1_000_000 + 15_000})  # FIX-R2 P2 deadline

    def live_child(self, seconds=6):
        """A dispatch whose child runs for `seconds`; (thread, replies) once its journal entry is watched."""
        self.frames('codex', [{'sleep': seconds}, {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        self.succeed_result_only()
        run = self.open_run()
        replies = []
        thread = threading.Thread(target=lambda: replies.append(self.dispatch(run)))
        thread.start()
        self.addCleanup(thread.join, 60)
        self.wait_for(lambda: 'watched' in self.journal().values(), seconds=30)
        return thread, replies

    def succeed_result_only(self):
        from tests.test_bridge import null_filled, result
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))

    def refused(self, reason, arguments=(), **options):
        host, slots = self.hosts[-1], self.account_slots()
        code, reply = self.owner(*arguments, **options)
        self.assertEqual((2, False, 'refused', reason),
                         (code, reply.get('ready'), reply.get('outcome'), reply.get('reason_code')), reply)
        self.assertTrue(reply.get('message'), reply)
        self.assert_unchanged(host, slots)
        return reply


class ServiceRefusalTests(RefusalHarness):
    @requirements('UNF-2', 'UNF-4', why_not_scenario=WHY)
    def test_UNF_4_a_live_child_is_refused_and_keeps_running(self):
        thread, replies = self.live_child()
        self.refused('child_alive')
        thread.join(60)
        code, dispatched = replies[0]
        # The child was never stopped: it finished and its result came back.
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)

    @requirements('UNF-2', 'UNF-4', why_not_scenario=WHY)
    def test_UNF_4_a_failed_process_check_is_refused(self):
        self.frozen()
        self.stuck_review()
        # The kernel listing a child's session needs cannot be read: no proof, so no stop.
        with mock.patch.object(launch_journal, '_listed_pids', return_value=None):
            self.refused('child_unproven')
        # The service's own process cannot be checked.
        self.refused('process_check_failed', error=OSError('process identity unavailable'))

    @requirements('UNF-4', why_not_scenario=WHY)
    def test_UNF_4_a_service_that_is_not_this_projects_is_refused(self):
        other_project = self.service_line(project=self.project.parent / 'other-project')
        other_state = self.service_line(state=self.state.root.parent / 'other-state')
        line = self.service_line()
        not_a_service = [*line[:6], '-c', 'import os', *line[7:]]
        for line in (other_project, other_state, not_a_service):
            with self.subTest(line=line[6:]):
                self.refused('service_not_this_project', line=line)

    @requirements('UNF-4', 'UNF-4b', why_not_scenario=WHY)
    def test_UNF_4_a_stop_that_does_not_complete_is_reported_and_nothing_else_changes(self):
        self.frozen()
        self.stuck_review()
        from codex_agents import service_host
        # FIX-R1 H1: the service accepts the stop (its gate closes) but never begins stopping; its own commit window
        # (shortened here with the command's wait, which must outlast it) runs out, so it withdraws the stop.
        with mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', 1.0), \
                mock.patch.object(launch_journal, 'RESTART_COMMIT_SECONDS', 0.3, create=True), \
                mock.patch.object(service_host.ProjectServiceHost, 'stopping_for_update', return_value=False):
            reply = self.refused('service_stop_incomplete')  # assert_unchanged: the service can launch again
        self.assertIn('did not stop', reply['message'])
        # H1: the frozen project is not left frozen by this command: running it again clears it.
        code, again = self.owner()
        self.assertEqual((0, 'stopped'), (code, again.get('outcome')), again)
        self.assertFalse(project_host_serving(self.state.root, self.project))

    @requirements('UNF-2c', why_not_scenario=WHY)
    def test_UNF_2c_the_stop_sent_directly_with_the_current_digest_is_refused_while_a_child_runs(self):
        """FIX-R1 M1: the service itself refuses while a child of its journal runs, whatever digest it is sent: the
        op called directly (none of the command's checks) with the journal's exact current digest."""
        thread, replies = self.live_child()
        host = self.hosts[-1]
        digest = launch_journal.proof_digest(self.launches())
        self.assertIsNotNone(digest)
        self.assertEqual({'stopping': False}, self.stop_directly(digest))
        self.assertFalse(getattr(host, '_update_stop_requested', False))
        self.assertFalse(getattr(host, '_restart_stop_requested', False))
        self.assert_unchanged(host, self.account_slots())
        thread.join(60)
        code, dispatched = replies[0]
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)

    @requirements('UNF-5b', why_not_scenario=WHY)
    def test_UNF_5b_unreadable_service_discovery_is_never_reported_as_not_running(self):
        """FIX-R1 L-M: the service runs (its host lock is held) but its published details cannot be read: refused
        `service_unreadable`, never "not running"."""
        from codex_agents.client_runtime import runtime_hint_path
        from codex_agents.takeover_preflight import client_paths
        hint = runtime_hint_path(client_paths(self.state), _canonical_project_root(Path(self.project)))
        os.chmod(hint, 0o644)
        self.addCleanup(lambda: hint.exists() and os.chmod(hint, 0o600))  # if the test fails before it is restored
        with mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', 1.0):
            host, slots = self.hosts[-1], self.account_slots()
            code, reply = self.owner()
        self.assertEqual((2, 'refused', 'service_unreadable'),
                         (code, reply.get('outcome'), reply.get('reason_code')), reply)
        os.chmod(hint, 0o600)
        self.assert_unchanged(host, slots)

    @requirements('UNF-5b', why_not_scenario=WHY)
    def test_UNF_5b_an_unexpected_error_has_a_named_outcome_and_a_use_record(self):
        from codex_agents import client_runtime
        with mock.patch.object(client_runtime, 'enroll_clients', side_effect=RuntimeError('enrollment broke')):
            reply = self.refused('restart_check_failed')
        self.assertTrue(reply['recorded'], reply)
        self.assertEqual('restart_check_failed', self.restart_status()['last']['reason_code'])

    @requirements('UNF-5b', why_not_scenario=WHY)
    def test_UNF_5b_a_stop_the_service_did_not_answer_has_its_own_reason(self):
        """FIX-R1 LOW: the stop request failed on the way (no answer): its own reason, not "did not stop in time"."""
        from codex_agents.history_api import HistoryClient
        from codex_agents.history_contracts import HistoryError
        call = HistoryClient._call

        def unanswered(client, operation, identity, payload):
            if operation == 'service.stop_for_restart':
                raise HistoryError('history_service_unavailable')
            return call(client, operation, identity, payload)
        with mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', 1.0), \
                mock.patch.object(HistoryClient, '_call', unanswered):
            reply = self.refused('service_stop_unanswered')
        self.assertIn('did not answer', reply['message'])

    @requirements('UNF-5b', why_not_scenario=WHY)
    def test_UNF_5b_a_stop_is_reported_only_once_the_host_lock_is_seen_released(self):
        """FIX-R1 L-M: a lock that cannot be checked is not a released lock: the stop is not reported done."""
        from codex_agents import service_host
        from codex_agents.history_api import HistoryClient
        call, real_open, asked = HistoryClient._call, os.open, []

        def sent(client, operation, identity, payload):
            reply = call(client, operation, identity, payload)
            asked.append(operation)
            return reply

        def lock_unreadable(path, *arguments, **options):
            if asked and os.path.basename(str(path)) == 'host.lock':
                raise PermissionError('lock unreadable')
            return real_open(path, *arguments, **options)
        host, slots = self.hosts[-1], self.account_slots()
        with mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', 1.0), \
                mock.patch.object(launch_journal, 'RESTART_COMMIT_SECONDS', 0.3, create=True), \
                mock.patch.object(service_host.ProjectServiceHost, 'stopping_for_update', return_value=False), \
                mock.patch.object(HistoryClient, '_call', sent), mock.patch('os.open', lock_unreadable):
            code, reply = self.owner()
        self.assertEqual((2, 'refused', 'service_stop_incomplete'),
                         (code, reply.get('outcome'), reply.get('reason_code')), reply)
        self.assert_unchanged(host, slots)

    @requirements('UNF-1b', 'UNF-4', why_not_scenario=WHY)
    def test_UNF_1b_a_primary_session_may_restart_the_service(self):
        """Primary decision on 1065: the primary host class (a Claude Code or Codex session in the project) may clear a
        frozen service itself, as it runs the other primary learning-* commands (the existing host-class check)."""
        self.assertIn(COMMAND, PRIMARY_HOST_COMMANDS)  # so a protected runtime copy's child guard (A2M2-1) covers it
        for env, label in (({'CODEX_THREAD_ID': 'primary'}, 'codex'),
                           ({'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'primary'}, 'claude'),
                           ({'CODEX_THREAD_ID': 'primary'}, 'codex explicit'), ({}, 'owner terminal')):
            with self.subTest(label=label):
                self.cli('learning-start-project-service')
                arguments = ('--host-client', 'codex-host-v1') if label == 'codex explicit' else ()
                # FIX-R1 M3: no markers is the owner's terminal only when the existing owner-terminal check (a
                # controlling terminal of this user on stdin and stdout) says so; a test process has none.
                with mock.patch('codex_agents.core_api._owner_terminal', return_value=label == 'owner terminal'):
                    code, reply = self.owner(*arguments, env=env)
                self.assertEqual((0, 'stopped'), (code, reply.get('outcome')), reply)
                self.assertFalse(project_host_serving(self.state.root, self.project))

    @requirements('UNF-1b', 'UNF-4', why_not_scenario=WHY)
    def test_UNF_1b_a_review_child_is_refused_with_each_child_marker(self):
        tag = 'a' * 32
        for env in ({'COCOLO_CHILD_SESSION': '1'}, {'COCOLO_CHILD_SESSION': '1', 'CODEX_THREAD_ID': 'child'},
                    {'COCOLO_RUN_TAG': tag}, {'COCOLO_RUN_TAG': tag, 'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'c'},
                    {'COCOLO_RUN_TAG': tag, 'CODEX_THREAD_ID': 'child'}):
            with self.subTest(env=sorted(env)):
                self.refused('restart_child_refused', env=env)
        # A child naming the primary's host class explicitly is still a child.
        self.refused('restart_child_refused', env={'COCOLO_CHILD_SESSION': '1', 'CODEX_THREAD_ID': 'child'},
                     arguments=('--host-client', 'codex-host-v1'))

    @requirements('UNF-1c', why_not_scenario=WHY)
    def test_UNF_1c_a_child_launched_without_any_marker_is_refused(self):
        """FIX-R1 M3: the real command in a separate process launched as a child is (pipes for its input and output,
        no controlling terminal) with no host or child marker at all: not the owner's terminal, so refused."""
        env = {name: value for name, value in os.environ.items() if name not in MARKERS
               and name != 'COCOLO_RUN_TAG' and not any(s in name.upper() for s in ('API_KEY', 'TOKEN', 'SECRET'))}
        host, slots = self.hosts[-1], self.account_slots()
        done = subprocess.run([sys.executable, '-I', '-B', '-S', str(ORCHESTRATION_ROOT / 'cli.py'), COMMAND,
                               '--state-root', str(self.state.root), '--project-root', str(self.project)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                              timeout=60, check=False, start_new_session=True)
        reply = json.loads(done.stdout or b'{}')
        self.assertEqual((2, 'refused', 'host_client_unknown'),
                         (done.returncode, reply.get('outcome'), reply.get('reason_code')),
                         (done.stdout + done.stderr).decode(errors='replace'))
        self.assert_unchanged(host, slots)
        # In process too, with no terminal: the unmarked environment alone is not the owner.
        with mock.patch('codex_agents.core_api._owner_terminal', return_value=False):
            self.refused('host_client_unknown', env={})

    @requirements('UNF-1c', why_not_scenario=WHY)
    def test_UNF_1c_a_child_learns_nothing_of_the_records_and_cannot_push_uses_out(self):
        """FIX-R1 LOW: the host class is checked before any record is read (a child is refused alike whether or not a
        project is registered), and a child's refusals never push the other uses out of the bounded record."""
        unregistered = Path(tempfile.mkdtemp(dir=TEMP_ROOT))
        self.addCleanup(os.rmdir, unregistered)
        child = {'COCOLO_CHILD_SESSION': '1'}
        reply = service_restart.restart_service(self.state.root, unregistered, environ=child)
        self.assertEqual(('refused', 'restart_child_refused'), (reply['outcome'], reply['reason_code']), reply)
        self.refused('process_check_failed', error=OSError('process identity unavailable'))
        for _ in range(service_restart.MAX_RECORDED_USES + 2):
            self.refused('restart_child_refused', env=child)
        uses = service_restart.read_uses(self.state.root, self.project_id)
        self.assertIn('process_check_failed', [use['reason_code'] for use in uses], uses)
        # FIX-R2 P3: a child's refusals are counted apart from the uses (none of them is among the uses at all).
        self.assertEqual(0, [use['reason_code'] for use in uses].count('restart_child_refused'), uses)
        self.assertEqual(service_restart.MAX_RECORDED_USES + 2, self.restart_status()['refused_callers'])

    @requirements('UNF-1b', 'UNF-4', why_not_scenario=WHY)
    def test_UNF_1b_an_unknown_or_mismatched_host_class_is_refused(self):
        for env, arguments in (({'CLAUDECODE': '1'}, ()),  # a Claude marker without its session: not a valid host
                               ({'CODEX_THREAD_ID': 'p', 'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'p'}, ()),
                               ({'CODEX_THREAD_ID': 'p'}, ('--host-client', 'claude-host-v1')),
                               ({}, ('--host-client', 'codex-host-v1'))):
            with self.subTest(env=sorted(env), arguments=arguments):
                self.refused('host_client_unknown', env=env, arguments=arguments)

    @requirements('UNF-2b', why_not_scenario=WHY)
    def test_UNF_2b_a_claim_arriving_between_the_proof_and_the_stop_is_refused_and_nothing_stops(self):
        """The final no-child decision is the service's own, under its journal's lock at stop time: a claim that
        arrives after the CLI's proof (its intent written by the service) changes what was proven, so the service
        refuses the stop, keeps serving and keeps launching."""
        from codex_agents.launch_journal import new_process_token
        host = self.hosts[-1]
        journal = host._driver._journal
        token = new_process_token()
        from codex_agents import client_runtime
        enroll = client_runtime.enroll_clients

        def then_a_claim(*arguments, **options):
            # After every check the CLI makes, as it enrolls to send the stop: only the service can see this claim.
            result = enroll(*arguments, **options)
            journal.process_intent(token, run_handle='hrn_' + 'a' * 48, attempt=1, host_client='codex-host-v1',
                                   lease={'project_id': self.project_id}, identity_digest='c' * 64,
                                   claim_request_id='claim-' + 'd' * 32, storage_evidence=b'{"evidence":1}',
                                   workspace=None)
            return result
        with mock.patch.object(client_runtime, 'enroll_clients', then_a_claim):
            reply = self.refused('proof_changed')
        self.assertFalse(getattr(host, '_update_stop_requested', False), 'the service was never asked to stop')
        # The launch gate stayed open: the service can still claim and launch.
        other = new_process_token()
        journal.process_intent(other, run_handle='hrn_' + 'b' * 48, attempt=1, host_client='codex-host-v1',
                               lease={'project_id': self.project_id}, identity_digest='c' * 64,
                               claim_request_id='claim-' + 'e' * 32, storage_evidence=b'{"evidence":1}', workspace=None)
        for key in (token, other):
            journal.remove(key)
        self.assertIn('try again', reply['message'])

    @requirements('UNF-5', why_not_scenario=WHY)
    def test_UNF_5_refusals_are_recorded_and_shown_in_learning_status(self):
        self.refused('restart_child_refused', env={'COCOLO_CHILD_SESSION': '1'})
        self.refused('process_check_failed', error=OSError('process identity unavailable'))
        status = self.restart_status()
        self.assertEqual(2, status['uses'], status)
        self.assertEqual(('refused', 'process_check_failed'),
                         (status['last']['outcome'], status['last']['reason_code']), status)
        self.assertIn('refused', status['summary'])
        self.assertIn('process_check_failed', status['summary'])


class RefusalWordsTests(unittest.TestCase):
    @requirements('UNF-5', why_not_scenario='Unit: the fixed texts of every restart refusal.')
    def test_UNF_5_every_refusal_says_what_happened_and_names_its_own_next_step(self):
        from codex_agents import refusal_steps
        for code, words in service_restart.REASONS.items():
            with self.subTest(code=code):
                self.assertRegex(words, r"^[A-Z][^/\\]{9,400}[.)]$")
                step = refusal_steps.next_step(code)
                if code == 'host_client_unknown':
                    continue  # the existing host-class refusal keeps its existing step
                self.assertIn(code, refusal_steps.EXACT, 'its own step, never a family guess (service_*, child_*)')
                self.assertRegex(step, r"^[A-Z][^/\\]{9,239}[.)]$")
                self.assertNotIn('kill', step.lower())


class JournalProofTests(unittest.TestCase):
    """UNF-2 on the proof alone: every unsettled entry and every held run must be proven to have no live child."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / 'launches'
        self.journal = LaunchJournal(self.directory)
        self.addCleanup(self.journal.release)
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            process.wait()

    def sleeper(self):
        process = spawn(sys.executable, '-c', 'import time; time.sleep(60)', start_new_session=True)
        self.processes.append(process)
        return process

    def prove(self, held=()):
        return service_restart.prove_no_child(self.directory, held)

    @requirements('UNF-2', why_not_scenario=UNIT)
    def test_UNF_2_a_run_claimed_but_never_spawned_is_proven(self):
        claimed(self.journal)
        self.assertEqual({BRIDGE}, self.prove(held=[(BRIDGE, 'claimed')]))

    @requirements('UNF-2', 'UNF-4', why_not_scenario=UNIT)
    def test_UNF_2_a_watched_child_that_is_alive_is_refused(self):
        claimed(self.journal)
        child, watchdog = self.sleeper(), self.sleeper()
        self.journal.spawning(BRIDGE)
        self.journal.launched(BRIDGE, child.pid, birth(child.pid), TAG)
        self.journal.watched(BRIDGE, watchdog.pid, birth(watchdog.pid))
        with self.assertRaises(service_restart.RestartRefused) as refused:
            self.prove(held=[(BRIDGE, 'claimed')])
        self.assertEqual('child_alive', refused.exception.code)
        self.assertIsNone(child.poll(), 'the child keeps running')

    @requirements('UNF-2', why_not_scenario=UNIT)
    def test_UNF_2_a_spawning_entry_has_no_proof(self):
        claimed(self.journal)
        self.journal.spawning(BRIDGE)
        with self.assertRaises(service_restart.RestartRefused) as refused:
            self.prove(held=[(BRIDGE, 'claimed')])
        self.assertEqual('child_unproven', refused.exception.code)

    @requirements('UNF-2', why_not_scenario=UNIT)
    def test_UNF_2_an_unreadable_entry_is_refused(self):
        claimed(self.journal)
        (self.directory / (OTHER + '.json')).write_text('{not json')
        os.chmod(self.directory / (OTHER + '.json'), 0o600)
        with self.assertRaises(service_restart.RestartRefused) as refused:
            self.prove(held=[(BRIDGE, 'claimed')])
        self.assertEqual('journal_unreadable', refused.exception.code)

    @requirements('UNF-2', why_not_scenario=UNIT)
    def test_UNF_2_a_journal_folder_others_can_read_is_refused(self):
        claimed(self.journal)
        os.chmod(self.directory, 0o755)
        self.addCleanup(os.chmod, self.directory, 0o700)
        with self.assertRaises(service_restart.RestartRefused) as refused:
            self.prove(held=[(BRIDGE, 'claimed')])
        self.assertEqual('journal_unreadable', refused.exception.code)

    @requirements('UNF-2', why_not_scenario=UNIT)
    def test_UNF_2_a_held_run_with_no_entry_or_an_earlier_versions_slot_is_refused(self):
        claimed(self.journal)
        for held in ([(BRIDGE, 'claimed'), (OTHER, 'claimed')], [(BRIDGE, 'claimed'), (None, 'legacy_unknown')]):
            with self.subTest(held=held):
                with self.assertRaises(service_restart.RestartRefused) as refused:
                    self.prove(held=held)
                self.assertEqual('run_unproven', refused.exception.code)

    @requirements('UNF-2', why_not_scenario=UNIT)
    def test_UNF_2_an_entry_that_kept_changing_while_read_is_refused(self):
        claimed(self.journal)
        with mock.patch.object(launch_journal, '_read_entry',
                               side_effect=launch_journal.JournalError('launch entry kept changing while it was read')):
            with self.assertRaises(service_restart.RestartRefused) as refused:
                self.prove(held=[(BRIDGE, 'claimed')])
        self.assertEqual('journal_unreadable', refused.exception.code)

    @requirements('UNF-2', why_not_scenario=UNIT)
    def test_UNF_2_a_missing_journal_proves_only_an_empty_hold(self):
        missing = self.directory.parent / 'none'
        self.assertEqual(set(), service_restart.prove_no_child(missing, ()))
        with self.assertRaises(service_restart.RestartRefused) as refused:
            service_restart.prove_no_child(missing, [(BRIDGE, 'claimed')])
        self.assertEqual('run_unproven', refused.exception.code)


class JournalGateTests(JournalProofTests):
    """UNF-2b: the service's own decision. The journal's launch gate closes only when its entries are exactly those
    proven (same digest), under the lock every journal write takes, so no claim or spawn can slip between."""

    def intent(self, token=None):
        token = token or launch_journal.new_process_token()
        self.journal.process_intent(token, run_handle='hrn_' + 'a' * 48, attempt=1, host_client='codex-host-v1',
                                    lease={'project_id': 'prj_' + 'b' * 32}, identity_digest='c' * 64,
                                    claim_request_id='claim-' + 'd' * 32, storage_evidence=b'{"evidence":1}',
                                    workspace=None)
        return token

    @requirements('UNF-2b', why_not_scenario=UNIT)
    def test_UNF_2b_the_proven_digest_closes_the_gate_and_no_claim_or_spawn_follows(self):
        claimed(self.journal)
        digest = launch_journal.proof_digest(self.directory)
        self.assertTrue(self.journal.close_for_restart(digest))
        with self.assertRaises(JournalError):
            self.journal.spawning(BRIDGE)  # a claimed run never spawns once the gate is closed
        with self.assertRaises(JournalError):
            self.intent()  # no intent, no claim
        self.assertEqual('claimed', self.journal.entry(BRIDGE)['state'])

    @requirements('UNF-2b', why_not_scenario=UNIT)
    def test_UNF_2b_a_changed_journal_keeps_the_gate_open(self):
        claimed(self.journal)
        digest = launch_journal.proof_digest(self.directory)
        token = self.intent()  # a claim arrived after the proof
        self.assertFalse(self.journal.close_for_restart(digest))
        self.journal.spawning(BRIDGE)  # nothing changed: launches go on
        self.journal.remove(token)
        self.assertFalse(self.journal.close_for_restart(None))

    @requirements('UNF-2b', 'UNF-2c', why_not_scenario=UNIT)
    def test_UNF_2c_a_claim_racing_the_decision_is_never_blocked_by_its_reads_and_keeps_the_gate_open(self):
        """FIX-R1 L-M: the decision reads and checks the entries outside the lock every journal write takes (a slow or
        stalled read never blocks a claim or a settlement); a write made meanwhile is seen under the lock, so the gate
        stays open and nothing slips past it."""
        claimed(self.journal)
        digest = launch_journal.proof_digest(self.directory)
        read, outcome, raced = launch_journal._read_entry, [], []

        def racing(path):
            if not raced:
                raced.append(True)
                claim = threading.Thread(target=lambda: outcome.append(self.attempt_intent()))
                claim.start()
                claim.join(2)
                self.addCleanup(claim.join, 5)
                self.assertFalse(claim.is_alive(), 'a journal write never waits for the decision\'s reads')
            return read(path)
        with mock.patch.object(launch_journal, '_read_entry', racing):
            self.assertFalse(self.journal.close_for_restart(digest))
        self.assertEqual(['written'], outcome)
        self.assertEqual('written', self.attempt_intent())  # the gate stayed open

    def attempt_intent(self):
        try:
            self.intent()
            return 'written'
        except JournalError:
            return 'refused'

    @requirements('UNF-2c', why_not_scenario=UNIT)
    def test_UNF_2c_a_starting_or_running_child_refuses_the_closure_whatever_the_digest(self):
        """FIX-R1 M1: the service's own check, independent of the digest: an entry spawning, launched, or watched with
        a child not proven gone keeps the gate open."""
        claimed(self.journal)
        self.journal.spawning(BRIDGE)
        self.assertFalse(self.journal.close_for_restart(launch_journal.proof_digest(self.directory)))
        child, watchdog = self.sleeper(), self.sleeper()
        self.journal.launched(BRIDGE, child.pid, birth(child.pid), TAG)
        self.assertFalse(self.journal.close_for_restart(launch_journal.proof_digest(self.directory)))
        self.journal.watched(BRIDGE, watchdog.pid, birth(watchdog.pid))
        self.assertFalse(self.journal.close_for_restart(launch_journal.proof_digest(self.directory)))
        self.assertEqual('written', self.attempt_intent())
        self.assertIsNone(child.poll(), 'the child keeps running')

    @requirements('UNF-4b', why_not_scenario=UNIT)
    def test_UNF_4b_an_accepted_closure_reopens_unless_the_service_begins_stopping_in_time(self):
        """FIX-R1 H1: the closure is bounded: a service that does not begin its stop within the commit window
        withdraws it and launches again; one that begins in time stays closed for good."""
        claimed(self.journal)
        with mock.patch.object(launch_journal, 'RESTART_COMMIT_SECONDS', 0.3, create=True):
            self.assertTrue(self.journal.close_for_restart(launch_journal.proof_digest(self.directory)))
            self.assertEqual('refused', self.attempt_intent())
            time.sleep(0.4)
            self.assertFalse(self.journal.commit_restart_stop())  # too late: withdrawn
            self.assertEqual('written', self.attempt_intent())
            self.journal.spawning(BRIDGE)  # launches go on
        other = LaunchJournal(self.directory.parent / 'committed')
        self.addCleanup(other.release)
        claimed(other)
        with mock.patch.object(launch_journal, 'RESTART_COMMIT_SECONDS', 0.3, create=True):
            self.assertTrue(other.close_for_restart(launch_journal.proof_digest(other.directory)))
            self.assertTrue(other.commit_restart_stop())
            time.sleep(0.4)
            with self.assertRaises(JournalError):
                other.spawning(BRIDGE)  # committed: closed for good, whatever the time

    @requirements('UNF-2c', why_not_scenario=UNIT)
    def test_UNF_2c_more_entries_than_the_bound_are_never_read_and_never_proven(self):
        """FIX-R2 P4: the MAX_ENTRIES bound: a journal with more entry files than it has no digest, the service never
        closes its gate for it, and the command's proof refuses it unread."""
        claimed(self.journal)
        claimed(self.journal, OTHER)
        token = self.intent()
        with mock.patch.object(launch_journal, 'MAX_ENTRIES', 2):
            self.assertIsNone(launch_journal.proof_digest(self.directory))
            self.assertFalse(self.journal.close_for_restart('0' * 64))
            with mock.patch.object(launch_journal, '_read_entry', side_effect=AssertionError('read past the bound')):
                with self.assertRaises(service_restart.RestartRefused) as refused:
                    self.prove(held=[(BRIDGE, 'claimed')])
        self.assertEqual('journal_unreadable', refused.exception.code)
        self.assertEqual('written', self.attempt_intent())
        self.journal.remove(token)

    @requirements('UNF-4c', why_not_scenario=UNIT)
    def test_UNF_4c_the_service_decides_only_before_its_deadline(self):
        """FIX-R2 P2: a decision past its deadline (already passed, or reached while the entries are read) is refused
        and changes nothing; within it the gate closes."""
        claimed(self.journal)
        digest = launch_journal.proof_digest(self.directory)
        self.assertFalse(self.journal.close_for_restart(digest, deadline=time.monotonic() - 0.01))
        self.assertEqual('written', self.attempt_intent())
        read = launch_journal._read_entry

        def slow(path):
            time.sleep(0.3)
            return read(path)
        digest = launch_journal.proof_digest(self.directory)
        with mock.patch.object(launch_journal, '_read_entry', slow):
            self.assertFalse(self.journal.close_for_restart(digest, deadline=time.monotonic() + 0.2))
        self.assertEqual('written', self.attempt_intent())
        digest = launch_journal.proof_digest(self.directory)
        self.assertTrue(self.journal.close_for_restart(digest, deadline=time.monotonic() + 5))
        self.assertEqual('refused', self.attempt_intent())

    @requirements('UNF-4c', why_not_scenario=UNIT)
    def test_UNF_4c_the_service_never_decides_after_the_command_has_stopped_waiting(self):
        """FIX-R2 P2: the timings that make the replies true: the service decides before the command's request ends,
        its own cap is no longer, and a stop it accepted begins or is withdrawn before the command stops waiting."""
        self.assertLess(service_restart.STOP_DECISION_SECONDS, service_restart.STOP_REQUEST_SECONDS)
        self.assertLessEqual(launch_journal.RESTART_DECISION_SECONDS, service_restart.STOP_REQUEST_SECONDS)
        self.assertLess(launch_journal.RESTART_COMMIT_SECONDS, service_restart.STOP_WAIT_SECONDS)


class ContainerGateTests(unittest.TestCase):
    """FIX-R1 M2 on the container path (the fake podman of the C2 tests; nothing real is created)."""

    def setUp(self):
        from tests.test_container_launch_journal import fake_launcher, write_intent
        self.launcher = fake_launcher(self)
        self.directory = self.journal.directory
        self.token = write_intent(self.launcher)
        self.name = self.journal.entry(self.token)['container_name']

    def digest(self):
        return launch_journal.proof_digest(self.directory)

    def admit(self):
        from tests.test_container_launch_journal import deadline_ms
        self.journal.admitted(self.token, BRIDGE, deadline_ms())

    def start(self):
        return self.launcher.start(BRIDGE, ('python3', '-c', 'print(1)'), workspace=self.workspace,
                                   run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 30 * 10 ** 9)

    @requirements('UNF-2d', why_not_scenario=UNIT)
    def test_UNF_2d_once_the_gate_is_closed_no_container_is_created(self):
        from codex_agents.container_launch import ContainerLaunchRefused
        self.assertTrue(self.journal.close_for_restart(self.digest()))  # an intent not yet admitted: no container
        self.admit()  # the account's admission is still recorded (written after the admission was made)
        with self.assertRaises(ContainerLaunchRefused) as refused:
            self.start()
        self.assertEqual('record_failed', refused.exception.reason)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('UNF-2d', why_not_scenario=UNIT)
    def test_UNF_2d_an_admitted_or_started_container_keeps_the_gate_open(self):
        self.admit()
        self.assertFalse(self.journal.close_for_restart(self.digest()))  # admitted: it may be created any moment
        at_create = []
        # Between the read-back (`check_intent`) and the creation: the closure is refused.
        self.podman.on_create = lambda args: at_create.append(self.journal.close_for_restart(self.digest()))
        started = self.start()
        self.assertEqual([False], at_create)
        self.assertFalse(self.journal.close_for_restart(self.digest()))  # started
        self.assertTrue(self.launcher.stop(started))
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.assertTrue(self.journal.close_for_restart(self.digest()))  # the OS says it is gone

    @requirements('UNF-2d', why_not_scenario=UNIT)
    def test_UNF_2d_a_container_run_is_proven_once_its_container_is_gone_else_refused_with_its_reason(self):
        self.admit()
        held = [(BRIDGE, 'claimed')]
        with self.assertRaises(service_restart.RestartRefused) as refused:
            service_restart.prove_no_child(self.directory, held)
        self.assertEqual('container_unproven', refused.exception.code)
        started = self.start()
        with self.assertRaises(service_restart.RestartRefused) as refused:
            service_restart.prove_no_child(self.directory, held)
        self.assertEqual('container_unproven', refused.exception.code)
        self.assertTrue(self.launcher.stop(started))
        self.assertEqual({BRIDGE}, service_restart.prove_no_child(self.directory, held))
        self.journal.settled(self.token, 'settled')
        self.assertEqual(set(), service_restart.prove_no_child(self.directory, held))  # settled: nothing left to prove


if __name__ == '__main__':
    unittest.main()
