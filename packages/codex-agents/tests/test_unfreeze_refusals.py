"""UNFREEZE (owner decision 1065, docs/requirements/unfreeze): every proof the restart needs fails closed.

Integration stage for the service refusals (the in-process services of test_unfreeze_restart's harness; only the
service's launch line is faked). Unit stage for the launch journal proof on its own (a disposable journal with real
processes): a live child, an unreadable entry, a held run with no entry.
"""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements

from tests.support import TEMP_ROOT
from tests.test_launch_journal import BRIDGE, OTHER, TAG, birth, claimed, spawn
from tests.test_unfreeze_restart import COMMAND, WHY, UnfreezeHarness

from codex_agents import launch_journal, service_restart
from codex_agents.host_commands import PRIMARY_HOST_COMMANDS
from codex_agents.launch_journal import JournalError, LaunchJournal
from codex_agents.project_host_client import project_host_serving

UNIT = 'Unit: the journal proof on a disposable journal with real processes; the services are the integration tests.'


class RefusalHarness(UnfreezeHarness):
    def assert_unchanged(self, host, slots):
        """Nothing changed: the same service still serves, holding what it held."""
        self.assertIs(host, self.hosts[-1])
        self.assertFalse(host._closed)
        self.assertTrue(project_host_serving(self.state.root, self.project))
        self.assertEqual(slots, self.account_slots())
        self.assertEqual([], self.replacements)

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
        self.frames('codex', [{'sleep': 6}, {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        self.succeed_result_only()
        run = self.open_run()
        replies = []
        thread = threading.Thread(target=lambda: replies.append(self.dispatch(run)))
        thread.start()
        self.addCleanup(thread.join, 60)
        self.wait_for(lambda: 'watched' in self.journal().values(), seconds=30)
        self.refused('child_alive')
        thread.join(60)
        code, dispatched = replies[0]
        # The child was never stopped: it finished and its result came back.
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)

    def succeed_result_only(self):
        import json
        from tests.test_bridge import null_filled, result
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))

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

    @requirements('UNF-4', why_not_scenario=WHY)
    def test_UNF_4_a_stop_that_does_not_complete_is_reported_and_nothing_else_changes(self):
        self.frozen()
        self.stuck_review()
        from codex_agents import service_host
        with mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', 1.0), \
                mock.patch.object(service_host.ProjectServiceHost, 'stopping_for_update', return_value=False):
            reply = self.refused('service_stop_incomplete')
        self.assertIn('did not stop', reply['message'])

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

    @requirements('UNF-2b', why_not_scenario=UNIT)
    def test_UNF_2b_a_claim_racing_the_decision_waits_for_it_and_is_then_refused(self):
        claimed(self.journal)
        digest = launch_journal.proof_digest(self.directory)
        computed, outcome = launch_journal.proof_digest, []

        def racing(directory):
            claim = threading.Thread(target=lambda: outcome.append(self.attempt_intent()))
            claim.start()
            claim.join(0.3)
            self.assertTrue(claim.is_alive(), 'a journal write waits while the service decides')
            self.addCleanup(claim.join, 5)
            self.racer = claim
            return computed(directory)
        with mock.patch.object(launch_journal, 'proof_digest', racing):
            self.assertTrue(self.journal.close_for_restart(digest))
        self.racer.join(5)
        self.assertEqual(['refused'], outcome)

    def attempt_intent(self):
        try:
            self.intent()
            return 'written'
        except JournalError:
            return 'refused'


if __name__ == '__main__':
    unittest.main()
