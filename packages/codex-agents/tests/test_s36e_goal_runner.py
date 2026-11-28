"""S36e goal runner integration: proposals drained by the runner, event triggers and the idle heartbeat, the digest
message, crash-safe launch records and refusal backoff. Fakes only; no provider, network, socket or container."""
import json
import os
from unittest import mock

from tests.goal_runner_support import Env, base_policy
from tests.goal_support import (FakeChecker, FakeClock, FakeLauncher, FakeLedger, FakeRouting, FakeWindows, GoalBase,
                                step)
from test_framework import requirements


class RunnerGoalBase(Env):
    __why_not_scenario__ = 'The runner object is driven directly with fakes; no session process is started.'

    def build(self, **over):
        from codex_agents import orch_goal, orch_goal_engine, runner
        self.clock = FakeClock()
        self.runner = r = runner.Runner(self.proj, base_policy(**over), clock=self.clock)
        self.root = r.core.dir / 'goal'
        self.store = orch_goal.GoalStore(self.root, self.clock)
        self.store.create('Ship', [step('One')], ask_list=['install'], origin='owner')
        self.launcher, self.alerts = FakeLauncher(), []
        self.engine = orch_goal_engine.GoalEngine(
            self.store, clock=self.clock, routing=FakeRouting(), windows=FakeWindows(), launcher=self.launcher,
            session=r.goal_session(), checker=FakeChecker(), ledger=FakeLedger(), alerts=self.alerts)
        r.attach_goal(self.engine)
        return r

    def proposals(self, *rows):
        path = self.root / 'proposals.jsonl'
        path.write_text(''.join(json.dumps({'id': 'P-%d' % n, 'by': 'orchestrator', 'untrusted': True, 'state': 'open',
                                            'ts': 1, **row}, separators=(',', ':')) + '\n'
                                for n, row in enumerate(rows, 1)))
        return path

    def rows(self):
        return [json.loads(line) for line in (self.root / 'proposals.jsonl').read_text().splitlines()]


class ProposalDrain(RunnerGoalBase):
    @requirements('S36E-1', 'GL-17')
    def test_open_proposals_are_decided_by_the_engine_and_recorded_once(self):
        r = self.build()
        self.proposals({'kind': 'unit', 'body': {'step': 'S-1', 'task_kind': 'code', 'text': 'x'}},
                       {'kind': 'check', 'body': {'step': 'S-1', 'text': 'new check'}},
                       {'kind': 'unit', 'body': {'step': 'S-1', 'task_kind': 'code', 'text': 'x', 'model': 'named'}})
        r.goal_step()
        states = [(row['state'], row.get('outcome'), row.get('reason')) for row in self.rows()]
        self.assertEqual([('applied', None, None), ('applied', 'owner_question', None), ('refused', None, 'model_named')],
                         states)
        data = self.store.load()
        self.assertEqual(1, len(data['units']))
        self.assertEqual(['goal_change'], [q['kind'] for q in data['questions']])
        before = (self.root / 'proposals.jsonl').read_bytes()
        r.goal_step()
        self.assertEqual(before, (self.root / 'proposals.jsonl').read_bytes())     # a decided proposal is never run again
        self.assertEqual(1, len(self.store.load()['units']))

    @requirements('S36E-1')
    def test_a_damaged_or_linked_proposal_record_is_left_alone(self):
        r = self.build()
        path = self.root / 'proposals.jsonl'
        path.write_text('{"id":"P-1","kind":"unit","state":"open","body":{"step":"S-1","task_kind":"code"}}\nnot json\n')
        before = path.read_bytes()
        r.goal_step()
        self.assertEqual(before, path.read_bytes())
        self.assertEqual([], self.store.load()['units'])
        path.unlink()
        target = self.tmp / 'elsewhere.jsonl'
        target.write_text('{"id":"P-1","kind":"unit","state":"open","body":{"step":"S-1","task_kind":"code"}}\n')
        os.symlink(target, path)
        r.goal_step()
        self.assertEqual('open', json.loads(target.read_text())['state'])
        self.assertEqual([], self.store.load()['units'])

    @requirements('S36E-1')
    def test_each_pass_decides_a_bounded_number_and_leaves_the_rest_open(self):
        from codex_agents import runner
        r = self.build()
        row = {'kind': 'failure', 'body': {'failure_class': 'x'}}
        self.proposals(*[row] * (runner.GOAL_PROPOSALS_PER_PASS + 5))
        r.goal_step()
        states = [x['state'] for x in self.rows()]
        self.assertEqual((runner.GOAL_PROPOSALS_PER_PASS, 5), (states.count('applied'), states.count('open')))
        r.goal_step()
        self.assertEqual(0, [x['state'] for x in self.rows()].count('open'))


class EventTriggers(RunnerGoalBase):
    @requirements('GL-14')
    def test_the_heartbeat_ticks_each_minute_and_only_an_event_starts_an_iteration(self):
        r = self.build()
        with mock.patch.object(self.engine, 'tick', wraps=self.engine.tick) as tick, \
                mock.patch.object(self.engine, 'iterate', wraps=self.engine.iterate) as iterate:
            for _ in range(120):
                self.clock.advance(60)
                r.goal_step()
            self.assertEqual((120, 0), (tick.call_count, iterate.call_count))
            r.goal_event('owner_message')
            r.goal_step()
            self.assertEqual(['owner_message'], [c.args[0] for c in iterate.call_args_list])
            r.goal_step()
            self.assertEqual(1, iterate.call_count)

    @requirements('GL-13')
    def test_a_new_session_is_not_a_phase_boundary_but_an_event_iteration_is(self):
        r = self.build()
        r.goal_event('session_start')
        r.goal_step()
        self.assertFalse(r.phase_done)
        r.goal_event('unit_finished')
        r.goal_step()
        self.assertTrue(r.phase_done)

    @requirements('GL-14', 'GL-23')
    def test_the_heartbeat_collects_a_result_and_the_digest_is_held_for_the_gate(self):
        r = self.build()
        u = self.engine.propose({'kind': 'unit', 'step': 'S-1', 'task_kind': 'code', 'text': 'x'})['id']
        self.engine.iterate()
        self.launcher.finish(u, commit='c1', provider='codex')
        self.clock.advance(60)
        r.goal_step()                       # no event arrived; the sweep finds the result and tells the session once
        self.assertEqual('done', next(x for x in self.store.load()['units'] if x['id'] == u)['state'])
        self.assertEqual(1, len(r.held))
        self.assertIn('Goal G-1', r.held[0])
        self.assertIn(u + ' done code commit c1', r.held[0])
        self.clock.advance(60)
        r.goal_step()
        self.assertEqual(1, len(r.held))

    @requirements('GL-13')
    def test_the_resume_packet_and_the_fallback_carry_the_goal_digest(self):
        r = self.build()
        r.last_handoff_text = '# Hand-off\nToy state.\n'
        text = r.resume_text()
        self.assertIn('goal_digest', text)
        self.assertIn('Goal G-1', text)
        self.assertIn('Goal G-1', r.preamble_text('# Hand-off'))
        self.assertLessEqual(len(json.dumps(json.loads(text[text.index('{'):])).encode()), 20_000)

    @requirements('GL-14')
    def test_a_goal_loop_problem_is_alerted_once_and_never_stops_the_runner(self):
        r = self.build()
        shown = []
        r.display.on_alert = shown.append
        with mock.patch.object(self.engine, 'tick', side_effect=RuntimeError('boom')):
            for _ in range(3):
                self.clock.advance(60)
                r.goal_step()
        self.assertEqual(1, len(shown))
        self.assertFalse(r.stopping())


class CrashSafety(GoalBase):
    __why_not_scenario__ = 'Fake clock, launcher, routing and records isolate deterministic goal policy.'

    def revive(self):
        return self.make_engine(store=self.goal_mod.GoalStore(self.root, self.clock))

    @requirements('S36E-2', 'GL-23')
    def test_results_taken_before_a_crashing_launch_are_not_lost(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        first = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        second = self.queue('S-1', 'mechanical')[0]
        self.launcher.finish(first, commit='c1', provider='codex')
        self.launcher.crash_next = True
        with self.assertRaises(FakeLauncher.SimulatedCrash):
            self.engine.iterate()
        self.assertEqual('done', self.unit(first)['state'])             # the result was committed before the launch
        self.revive().iterate()
        self.assertEqual('running', self.unit(second)['state'])
        self.assertEqual(1, self.launcher.launched_ids().count(second))

    @requirements('S36E-2', 'GL-23')
    def test_a_child_that_finished_before_the_restart_is_recorded_not_started_again(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        u = self.queue('S-1', 'code')[0]
        self.launcher.crash_next = True
        with self.assertRaises(FakeLauncher.SimulatedCrash):
            self.engine.iterate()
        self.launcher.finish(u, commit='c9', provider='codex')
        self.revive().iterate()
        self.assertEqual('done', self.unit(u)['state'])
        self.assertEqual(1, self.launcher.launched_ids().count(u))

    @requirements('S36E-2', 'GL-22')
    def test_a_refusal_backoff_survives_a_restart_and_a_silent_refusal_is_not_retried(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        a, b = self.queue('S-1', 'code', n=2)
        self.launcher.refuse_next('capacity')
        self.engine.iterate()
        self.assertEqual(1, len(self.launcher.launches))
        self.revive().iterate()
        self.assertEqual(1, len(self.launcher.launches))                # the wait is in the records, not in memory
        self.clock.advance(3600)
        self.launcher.refuse_next(None)
        engine = self.revive()
        engine.iterate()
        self.assertEqual('failed', self.unit(a)['state'] if self.unit(a)['state'] == 'failed' else self.unit(b)['state'])
        failed = [u for u in self.data()['units'] if u['state'] == 'failed']
        self.assertEqual(['silent_refusal'], [u['failure_class'] for u in failed])
        before = len(self.launcher.launches)
        self.clock.advance(7200)
        engine.iterate()
        self.assertEqual(before, len([x for x in self.launcher.launches if x['unit'] == failed[0]['id']]))

    @requirements('S36E-2', 'GL-23')
    def test_a_lost_unit_that_actually_finished_is_a_result_not_a_loss(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        u = self.queue('S-1', 'mechanical', native=True)[0]
        self.engine.iterate()
        self.launcher.finish(u, commit='c1', provider='claude')       # gone from the session, with its result waiting
        self.engine.iterate()
        self.assertEqual('done', self.unit(u)['state'])
        self.assertNotIn('unit_lost', self.data()['failures'])


class ProposalKinds(GoalBase):
    __why_not_scenario__ = 'Fake clock, launcher, routing and records isolate deterministic goal policy.'

    @requirements('S36E-1', 'GL-17')
    def test_a_goal_change_question_does_not_block_the_step_and_is_asked_once(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.assertEqual('owner_question', self.engine.propose({'kind': 'check', 'step': 'S-1', 'text': 'more'})['state'])
        self.assertEqual('already_asked', self.engine.propose({'kind': 'check', 'step': 'S-1', 'text': 'more'})['reason'])
        self.assertEqual('step_not_found', self.engine.propose({'kind': 'check', 'step': 'S-9', 'text': 'x'})['reason'])
        self.assertEqual('TODO', self.step_state('S-1'))
        row = self.data()['questions'][0]
        self.assertEqual(('goal_change', ['approve', 'decline']), (row['kind'], row['options']))
        self.assertEqual(1, len(self.data()['questions']))

    @requirements('S36E-1', 'GL-17')
    def test_open_questions_waiting_never_pause_the_goal(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        for i in range(10):
            self.assertEqual('owner_question', self.engine.propose({'kind': 'step', 'title': 'step %d' % i})['state'])
        self.assertEqual('too_many_open_questions_waiting', self.engine.propose({'kind': 'step', 'title': 'one more'})['reason'])
        self.assertEqual('running', self.data()['goal']['state'])

    @requirements('S36E-1', 'GL-17')
    def test_question_and_failure_proposals_use_the_engine_rules(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        out = self.engine.propose({'kind': 'question', 'question_kind': 'install', 'step': 'S-1', 'text': 'install it?'})
        self.assertEqual('applied', out['state'])
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.assertEqual('not_on_ask_list', self.engine.propose({'kind': 'question', 'question_kind': 'x', 'step': 'S-1',
                                                                  'text': 'y'})['reason'])
        self.assertEqual('applied', self.engine.propose({'kind': 'failure', 'failure_class': 'flaky', 'step': 'S-1'})['state'])
        self.assertEqual(1, self.data()['failures']['flaky']['count'])
        self.assertEqual('refused', self.engine.propose({'kind': 'failure'})['state'])
        self.assertEqual('unknown_proposal_kind', self.engine.propose({'kind': 'nope'})['reason'])

    @requirements('S36E-1', 'GL-17')
    def test_a_new_session_counts_refused_proposals_from_zero(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        for _ in range(9):
            self.engine.propose({'kind': 'unit', 'step': 'S-1', 'task_kind': 'nope', 'text': 'x'})
        self.engine.session_started()
        for _ in range(9):
            self.engine.propose({'kind': 'unit', 'step': 'S-1', 'task_kind': 'nope', 'text': 'x'})
        self.assertEqual(('running', 0), (self.data()['goal']['state'], len(self.alerts)))

    @requirements('S36E-3', 'GL-14')
    def test_the_message_is_one_bounded_digest_and_names_each_result_once(self):
        self.prepare_goal()
        self.new_goal(*[step('Step %d ' % i + 'x' * 250) for i in range(40)])
        ids = self.queue('S-1', 'code', n=3)
        self.engine.iterate()
        for u in ids:
            self.launcher.finish(u, commit='c' + u, provider='codex')
        self.session.messages.clear()
        self.engine.iterate()
        self.assertEqual(1, len(self.session.messages))
        text = self.session.messages[0]
        self.assertLessEqual(len(text.encode()), 1500)
        self.assertTrue(text.startswith('Goal G-1'))
        self.assertEqual(text, text.encode()[:1500].decode('utf-8', errors='ignore'))

    @requirements('S36E-3', 'GL-14')
    def test_the_idle_sweep_runs_at_most_every_five_minutes_and_only_while_busy(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.assertIsNone(self.engine.tick())                       # nothing queued, running or blocked: nothing is due
        self.queue('S-1', 'code')
        self.assertIsNotNone(self.engine.tick())
        n = self.data()['goal']['iteration']
        for _ in range(4):
            self.clock.advance(60)
            self.assertIsNone(self.engine.tick())
        self.clock.advance(60)
        self.assertIsNotNone(self.engine.tick())
        self.assertEqual(n + 1, self.data()['goal']['iteration'])
