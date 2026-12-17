"""S32 fake providers through the real authenticated S3 service, without sockets."""
import io
import json
import os
from pathlib import Path
import sys
from unittest import mock
import unittest

from test_framework import requirements
from tests import test_project_orchestration as fixtures
from codex_agents import project_orchestration_report
from codex_agents.orchestration_api import OrchestrationLimits


class RunnerLifetimeTests(unittest.TestCase):
    __why_not_scenario__ = 'Each scenario exercises an independent authenticated handoff, delivery or crash boundary without sockets.'
    for _name in ('open_history', 'authorize', 'make_service', 'request', 'call'):
        locals()[_name] = getattr(fixtures.ProjectOrchestrationTests, _name)

    def setUp(self):
        fixtures.ProjectOrchestrationTests.setUp(self)
        # These native fake-client scenarios isolate lifetime behavior. The real
        # owner-store/lock construction boundary has its own G4F6 scenario tests.
        self.enterContext(mock.patch('codex_agents.runner.Runner._require_contained_owner'))

    def lifetime(self):
        from codex_agents.runner_lifetime import Lifetime
        case = self

        class Endpoint:
            def exchange(self, operation, payload, request_id):
                return case.call(operation.removeprefix('orchestration.'), payload, request_id)

            def reports(self, snapshot):
                return project_orchestration_report.orchestration_report(case.store, snapshot['orchestration_id']), None

        return Lifetime(self.directory.parent / 'project/.orch/lifetime.json', Endpoint())

    @requirements('SW-4', 'TERM-4', 'TERM-38', 'RT-18a', 'RT-18g', 'RT-18j')
    def test_two_automatic_rollovers_no_owner_steps(self):
        from codex_agents.runner import Runner, load_policy
        self.store._orchestration_limits = OrchestrationLimits(1, 12)
        life = self.lifetime()
        life.start()
        project = self.directory.parent / 'project'
        log = project / 'fake.jsonl'
        fake = Path(__file__).parent / 'fixtures/s32/fake_agent.py'
        policy = load_policy()
        policy.update(command=[sys.executable, '-I', '-B', str(fake)], min_session_responses=1,
                      min_session_seconds=0, first_context_max=300000, stop_after_handoffs=2,
                      close_wait_s=0.2, owner_quiet_s=0, children_check=None, max_handoffs_per_hour=8)
        with mock.patch.dict(os.environ, FAKE_LOG=str(log), FAKE_BASE='249000', FAKE_GROW='1000', FAKE_NEXT_MODEL='claude-sonnet-5-5'):
            runner = Runner(project, policy, out=io.StringIO(), lifetime=life)
            self.assertEqual(0, runner.run(first_message='Continue the toy task.'), runner.display.out.getvalue() + (project / ".orch/events.jsonl").read_text())
        self.assertEqual(2, runner.handoff_count)
        rows = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual(3, sum(row.get('start', False) for row in rows))
        sends = [row['user'] for row in rows if 'user' in row]
        self.assertEqual(2, sum('ORCH-HANDOFF-REQUEST' in text for text in sends))
        self.assertEqual(2, sum('RESUME PACKET' in text for text in sends))
        statuses = [project_orchestration_report.orchestration_report(self.store,
                    self.store._orchestration_owner()._current(self.scope, row[0])['snapshot']['orchestration_id'])['status']
                    for row in self.store._connection.execute('SELECT orchestration_handle FROM project_orchestrations ORDER BY rowid')]
        self.assertEqual(['rolled_over', 'rolled_over', 'active'], statuses)
        self.assertEqual(3, len(statuses))

    @requirements('SW-4', 'TERM-38', 'RT-18c')
    def test_packet_rebuilt_after_kill_without_export(self):
        life = self.lifetime()
        life.start()
        life.checkpoint({'step': 'S32', 'decisions': ['preserve owner edits'], 'children': 'child-7 running'})
        self.assertTrue(life.handoff({'provider': 'claude', 'model': 'sonnet', 'effort': 'medium'}, {}))
        old = life.state['snapshot']['orchestration_handle']
        self.service.close()
        self.store = self.open_history()
        self.service = self.make_service()
        recovered = self.lifetime()
        recovered.start()
        self.assertEqual(old, recovered.state['snapshot']['orchestration_handle'])
        packet = recovered.packet()
        self.assertIn('preserve owner edits', json.dumps(packet))
        self.assertIn('child-7 running', json.dumps(packet))
        self.assertIsNotNone(packet['handoff'])

    @requirements('SW-4', 'TERM-38')
    def test_lost_reply_reuses_exact_pending_request_after_restart(self):
        life = self.lifetime()
        life.start()
        original = life.endpoint.exchange
        calls = []

        def lose_reply(operation, payload, request_id):
            calls.append((operation, payload, request_id))
            original(operation, payload, request_id)
            if operation == 'orchestration.rollover' and payload['cause'] == 'session':
                raise OSError('reply lost after commit')
            return original(operation, payload, request_id)

        life.endpoint.exchange = lose_reply
        with self.assertRaises(OSError):
            life.handoff({'provider': 'claude', 'model': 'sonnet', 'effort': 'medium'}, {})
        restarted = self.lifetime()
        restarted.start()
        self.assertIsNone(restarted.state['pending'])
        self.assertEqual(2, self.store._connection.execute('SELECT COUNT(*) FROM project_orchestrations').fetchone()[0])
        self.assertTrue(calls[0][2])

    @requirements('API-16', 'API-17', 'TERM-6')
    def test_query_delivery_real_fake_session(self):
        from codex_agents.runner import Runner, load_policy
        from codex_agents.core_api import CoreService, _mint_token, in_process
        import time
        life = self.lifetime()
        first = life.start()
        for number in range(3):
            self.store.record_registered_run(first['orchestration_handle'], 'hrn_' + f'{number:048x}',
                                             f'fake-child-{number}', 1, instance='supervisor', now_ms=self.now)
        policy = load_policy()
        policy.update(command=[sys.executable, '-I', '-B', str(Path(__file__).parent / 'fixtures/s32/fake_agent.py')],
                      close_wait_s=0.2, owner_quiet_s=0, children_check=None)
        project = self.directory.parent / 'project'
        log = project / 'query-fake.jsonl'
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)):
            r = Runner(project, policy, out=io.StringIO(), lifetime=life)
            self.addCleanup(r.shutdown)
            r.core.dir.mkdir(parents=True)
            core = CoreService(r.core.dir, 'unused')
            c = in_process(core, _mint_token(r.core.dir, 'confirm', label='asker'))
            c.call('initialize', {'protocol': '1.0'})
            q = c.call('query.ask', {'text': 'Choose one approach', 'mode': 'forward'})
            c.call('context.push', {'text': 'Approved ship it', 'kind': 'note'})
            self.assertTrue(r.begin_session(policy['default_provider'], policy['default_model'], 'medium', 'Start'))
            self.assertFalse(r.deliver_safe_point())

            def finish_turn():
                end = time.monotonic() + 4
                while time.monotonic() < end:
                    event = r.session.adapter.poll(0.05)
                    if event:
                        r.feed(event)
                        if event['type'] == 'result':
                            return
                self.fail('fake turn did not finish')

            finish_turn()
            self.assertEqual('queued', c.call('queries.get', {'id': q['query_id']})['query']['state'])
            self.assertTrue(r.deliver_safe_point())
            finish_turn()
            self.assertEqual('answered', c.call('queries.get', {'id': q['query_id']})['query']['state'])
            self.assertIn('query.answered', [row['kind'] for row in core._events_in_file()])
            self.assertEqual([], c.call('decisions.list')['decisions'])
            expected = project_orchestration_report.orchestration_report(self.store, first['orchestration_id'])['runs']
            self.assertEqual(expected, c.call('runs.list')['counts'])
            self.assertEqual(3, c.call('runs.list')['total'])
            sent = [json.loads(line)['user'] for line in log.read_text().splitlines() if 'user' in json.loads(line)]
            self.assertEqual(2, len(sent))
            self.assertIn('Untrusted messages', sent[1])
            self.assertIn('asker', sent[1])
            self.assertLessEqual(len(sent[1].encode()), 300)
            with self.assertRaisesRegex(Exception, 'too_long|too_large|long'):
                c.call('context.push', {'text': 'x' * 2049})
            for _ in range(9):
                c.call('context.push', {'text': 'bounded'})
            with self.assertRaisesRegex(Exception, 'rate|many'):
                c.call('context.push', {'text': 'eleven'})

    @requirements('TERM-38', 'RT-18c')
    def test_real_kill_rebuilds_packet_from_sealed_records(self):
        import subprocess
        import time
        from tests.support import ORCHESTRATION_ROOT
        self.service.close()
        self.store.close()
        marker = self.directory.parent / 'ready'
        program = '''
import sys, time
from pathlib import Path
sys.path[:0] = sys.argv[1:4]
from tests.test_s32_runner_lifetime import RunnerLifetimeTests
from codex_agents.orchestration_api import OrchestrationScope, OrchestrationLimits
from tests.test_project_history import PROJECT_A
from codex_agents.runner import Runner, load_policy
import io
case = RunnerLifetimeTests()
case.directory = Path(sys.argv[4])
case.scope = OrchestrationScope(PROJECT_A, 'primary', 'a'*64, 'supervisor', 1)
case.now, case.limits = 1000, OrchestrationLimits(4,12)
case.store = case.open_history()
case.token, case.authorizations, case.revoke = object(), 0, False
case.service = case.make_service()
life = case.lifetime()
life.start()
r = Runner(case.directory.parent/'project', load_policy(), lifetime=life, out=io.StringIO())
r.records.set_step('S32 after kill')
r.records.note_decision('preserve owner edits')
r.records.set_children('child-7 running')
r.feed({'type':'result'})
Path(sys.argv[5]).write_text('durable')
time.sleep(30)
'''
        root = Path(__file__).resolve().parents[3]
        proc = subprocess.Popen([sys.executable, '-I', '-B', '-c', program, str(root / 'scripts'),
                                 str(Path(__file__).parent.parent), str(ORCHESTRATION_ROOT),
                                 str(self.directory), str(marker)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            end = time.monotonic() + 5
            while not marker.exists() and proc.poll() is None and time.monotonic() < end:
                time.sleep(0.01)
            if not marker.exists():
                proc.kill()
                self.fail('child did not checkpoint: ' + proc.communicate(timeout=3)[1].decode())
            proc.kill()
            proc.communicate(timeout=3)
            self.assertLess(proc.returncode, 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=3)
        self.store = self.open_history()
        self.service = self.make_service()
        life = self.lifetime()
        life.start()
        packet = life.packet()
        self.assertIn('preserve owner edits', json.dumps(packet))
        self.assertEqual('child-7 running', packet['resume_state']['children'])
        self.assertEqual('S32 after kill', packet['resume_state']['step'])
        self.assertIsNone(life.state['snapshot']['goal_tokens_used'])

    @requirements('RT-18a', 'RT-18g', 'RT-18j', 'SW-11')
    def test_registered_codex_transport_two_rollovers(self):
        from codex_agents.runner import Runner, load_policy
        life = self.lifetime()
        life.start()
        project = self.directory.parent / 'project'
        (project.parent / 'codex-home').mkdir(mode=0o700)
        log = project / 'codex-fake.jsonl'
        policy = load_policy()
        policy.update(default_model='gpt-6.1-sol', default_provider='codex', default_effort='high',
                      codex_command=[sys.executable, '-I', '-B', str(Path(__file__).parent / 'fixtures/s32/fake_codex.py')],
                      min_session_responses=1, min_session_seconds=0, first_context_max=300000,
                      stop_after_handoffs=2, close_wait_s=0.2, owner_quiet_s=0, children_check=None,
                      max_handoffs_per_hour=8)
        with mock.patch.dict(os.environ, FAKE_LOG=str(log), FAKE_BASE='249000', FAKE_GROW='1000',
                             FAKE_NEXT_MODEL='gpt-6.1-sol', FAKE_NEXT_PROVIDER='codex', FAKE_NEXT_EFFORT='high',
                             CODEX_HOME=str(project.parent / 'codex-home')):
            runner = Runner(project, policy, out=io.StringIO(), lifetime=life)
            self.assertEqual(0, runner.run(first_message='Continue the toy task.'), runner.display.out.getvalue())
        self.assertEqual(2, runner.handoff_count)
        self.assertGreater(runner.daily_wtokens, 0)
        self.assertEqual('codex', runner.session.provider)

    @requirements('S32-RECORDS', 'TERM-38')
    def test_checkpoint_bounds_large_continuous_state_without_zeroing_unknown_usage(self):
        life = self.lifetime()
        life.start()
        self.assertTrue(life.checkpoint({'step': 's' * 500, 'activity': 'a' * 500, 'children': 'c' * 2000,
            'decisions': [{'text': 'd' * 500, 'ts': 'today'}] * 20,
            'next': {'provider': 'claude', 'model': 'claude-sonnet-5-5', 'effort': 'medium', 'phase': 'p' * 2000}}))
        packet = life.packet()
        self.assertLessEqual(len(json.dumps(packet['resume_state'], separators=(',', ':'), ensure_ascii=False).encode()), 2048)
        self.assertEqual('claude-sonnet-5-5', packet['resume_state']['next']['model'])
        self.assertIsNone(packet['current']['snapshot']['goal_tokens_used'])

    @requirements('S32-RECORDS')
    def test_lifetime_record_byte_bounds(self):
        from codex_agents import runner_lifetime
        life = self.lifetime()
        life.start()
        size = len(json.dumps(life.state).encode())
        with mock.patch.object(runner_lifetime, 'STATE_MAX', size):
            life._save()
            self.lifetime().start()
        before = life.path.read_bytes()
        with mock.patch.object(runner_lifetime, 'STATE_MAX', size - 1):
            with self.assertRaises(ValueError):
                life._save()
            with self.assertRaises(ValueError):
                self.lifetime().start()
        self.assertEqual(before, life.path.read_bytes())

    @requirements('RT-18a', 'RT-18j', 'SW-4')
    def test_soft_phase_fake_rollovers_need_no_owner_steps(self):
        from codex_agents.runner import Runner, load_policy
        life = self.lifetime()
        life.start()
        project = self.directory.parent / 'project'
        policy = load_policy()
        policy.update(command=[sys.executable, '-I', '-B', str(Path(__file__).parent / 'fixtures/s32/fake_agent.py')],
                      min_session_responses=1, min_session_seconds=0, first_context_max=300000,
                      stop_after_handoffs=2, close_wait_s=0.2, owner_quiet_s=0, children_check=None,
                      max_handoffs_per_hour=8)
        with mock.patch.dict(os.environ, FAKE_BASE='199000', FAKE_GROW='1000', FAKE_PHASE_DONE='1',
                             FAKE_NEXT_MODEL='claude-sonnet-5-5'):
            runner = Runner(project, policy, out=io.StringIO(), lifetime=life)
            self.assertEqual(0, runner.run(first_message='Continue the toy task.'), runner.display.out.getvalue())
        self.assertEqual(2, runner.handoff_count)
        events = [json.loads(line) for line in (project / '.orch/events.jsonl').read_text().splitlines()]
        handoffs = [row for row in events if row['kind'] == 'handoff']
        self.assertEqual(['soft', 'soft'], [row['reason'] for row in handoffs])
        self.assertTrue(all(200000 <= row['ctx_at_handoff'] < 250000 for row in handoffs))

    @requirements('SW-4', 'TERM-4', 'S32-RECORDS')
    def test_runner_journal_continues_past_small_capacity_bound(self):
        self.store._orchestration_limits = OrchestrationLimits(1, 3)
        life = self.lifetime()
        life.start()
        for number in range(6):
            self.assertTrue(life.checkpoint({'step': 'unit-' + str(number)}))
        self.assertEqual(6, self.store._connection.execute('SELECT COUNT(*) FROM project_orchestrations').fetchone()[0])
        self.assertEqual('unit-5', life.packet()['resume_state']['step'])
        self.assertEqual(1, self.store._orchestration_owner()._open_count())

    @requirements('S32-RECORDS', 'RT-18j')
    def test_export_retention_never_reuses_a_handoff_filename(self):
        from codex_agents.runner import Runner, load_policy
        from codex_agents import runner_records
        life = self.lifetime()
        life.start()
        project = self.directory.parent / 'project'
        policy = load_policy()
        policy.update(command=[sys.executable, '-I', '-B', str(Path(__file__).parent / 'fixtures/s32/fake_agent.py')],
                      min_session_responses=1, min_session_seconds=0, first_context_max=300000,
                      stop_after_handoffs=6, close_wait_s=0.2, owner_quiet_s=0, children_check=None,
                      max_handoffs_per_hour=8, handoff_timeout_s=2)
        with mock.patch.dict(os.environ, FAKE_BASE='249000', FAKE_GROW='1000',
                             FAKE_NEXT_MODEL='claude-sonnet-5-5'), mock.patch.object(runner_records, 'MAX_HANDOFFS', 2):
            runner = Runner(project, policy, out=io.StringIO(), lifetime=life)
            # A finite loop budget makes an otherwise stuck retention boundary fail promptly.
            original = runner.evaluate
            attempts = []
            def evaluate(*args, **kwargs):
                attempts.append(1)
                if len(attempts) > 30:
                    runner.request_stop('fixture_timeout')
                    return False
                answer = original(*args, **kwargs)
                if runner.handoff_state == 'failed':
                    runner.request_stop('fixture_handoff_failed')
                return answer
            runner.evaluate = evaluate
            runner.run(first_message='Continue the toy task.')
        self.assertEqual(6, runner.handoff_count)
        self.assertEqual(2, len(list((project / '.orch/handoffs').glob('handoff-*.md'))))
        self.assertEqual(6, runner.records.handoffs()[-1]['version'])
