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
from tests.test_unfreeze_restart import WHY, UnfreezeHarness

from codex_agents import launch_journal, service_restart
from codex_agents.launch_journal import LaunchJournal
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

    def refused(self, reason, **options):
        host, slots = self.hosts[-1], self.account_slots()
        code, reply = self.owner(**options)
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

    @requirements('UNF-4', why_not_scenario=WHY)
    def test_UNF_4_a_command_from_an_agent_host_class_is_refused(self):
        for env in ({'CODEX_THREAD_ID': 'primary'}, {'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'primary'},
                    {'CLAUDECODE': '1'}, {'COCOLO_CHILD_SESSION': '1'}):
            with self.subTest(env=sorted(env)):
                self.refused('owner_host_required', env=env)
        host, slots = self.hosts[-1], self.account_slots()
        code, reply = self.owner('--host-client', 'codex-host-v1', env={'CODEX_THREAD_ID': 'primary'})
        self.assertEqual((2, 'owner_host_required'), (code, reply.get('reason_code')), reply)
        self.assert_unchanged(host, slots)

    @requirements('UNF-5', why_not_scenario=WHY)
    def test_UNF_5_refusals_are_recorded_and_shown_in_learning_status(self):
        self.refused('owner_host_required', env={'CODEX_THREAD_ID': 'primary'})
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


if __name__ == '__main__':
    unittest.main()
