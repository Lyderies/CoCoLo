"""G2 policy and inherited boundary proofs using deterministic adapters."""
import importlib
from unittest import mock

from tests.goal_support import GoalBase, step
from test_framework import requirements


class EngineBoundaries(GoalBase):
    __why_not_scenario__ = 'Fake clocks, launchers and checkers exercise policy and record transactions.'

    @requirements('GL-19', 'S36B-LOW4')
    def test_full_ended_payloads_age_out_but_five_identities_remain(self):
        self.prepare_goal()
        for i in range(8):
            self.new_goal(step('S'))
            self.store.add_evidence('C-1', 'test_green', 'old-private-evidence')
            self.store.finish('stopped')
        self.clock.advance(90 * 86400 + 1)
        self.store.retain()
        ended = self.store.ended()
        self.assertEqual(5, len(ended))
        self.assertTrue(all(set(row) <= {'id', 'text', 'state', 'summary'} for row in ended))
        self.assertNotIn('old-private-evidence', str(ended))
        self.assertEqual([], self.data()['evidence'])
        self.assertEqual('G-9', self.new_goal(step('Next'))['id'])

    @requirements('GL-6.G2')
    def test_failure_bin_expires_from_its_latest_event(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.clock.now = self.goal_mod.FAILURE_BIN_SECONDS * 100 + 1
        self.engine.report_failure('same')
        self.clock.advance(10)
        self.engine.report_failure('same')
        self.clock.advance(14 * 86400 - 5)
        self.engine.report_failure('same')
        self.assertEqual(3, self.data()['failures']['same']['count'])
        self.clock.advance(14 * 86400 + 1)
        self.engine.report_failure('same')
        self.assertEqual(1, self.data()['failures']['same']['count'])

    @requirements('GL-27.G2')
    def test_paused_result_records_failure_without_launch_or_message(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.engine.pause('G-1')
        self.launcher.finish(uid, ok=False, failure_class='failed_check')
        self.engine.iterate()
        self.assertEqual('failed', self.unit(uid)['state'])
        self.assertEqual(1, self.data()['failures']['failed_check']['count'])
        self.assertEqual('paused', self.data()['goal']['state'])
        self.assertEqual([], self.session.messages)
        self.assertEqual([uid], self.launcher.launched_ids())

    @requirements('GL-27.G2')
    def test_wrong_goal_ids_never_mutate(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        before = self.data()
        for operation in (lambda: self.engine.pause('G-999'), lambda: self.engine.resume('G-999'),
                          lambda: self.engine.stop('reason', goal_id='G-999'), lambda: self.store.approve('G-999')):
            self.assertEqual('goal_not_found', self.refused(operation))
            self.assertEqual(before, self.data())

    @requirements('GL-11')
    def test_failed_executable_check_escalates_only_once_across_restart(self):
        self.prepare_goal()
        self.new_goal(step('S', {'text': 'passes', 'kind': 'check', 'command': 'cmd'}))
        self.queue('S-1', 'code')
        self.engine.iterate()
        self.engine.record_evidence('C-1', 'test_green', 'c1')
        self.checker.results['cmd'] = False
        self.engine.iterate()
        self.engine = self.make_engine()
        self.engine.iterate()
        fixes = [u for u in self.data()['units'] if u.get('escalated_check') == 'C-1']
        self.assertEqual(1, len(fixes))
        self.assertEqual(('high', 'after a failed attempt'), (fixes[0]['route']['effort'], fixes[0]['route']['reason']))
        self.assertEqual('RUNNING', self.step_state('S-1'))
        self.assertTrue(any('escalated once' in r['text'] for r in self.store.log_rows()))

    @requirements('GL-10')
    def test_review_evidence_on_another_step_cannot_authorize_merge(self):
        self.prepare_goal()
        self.new_goal(step('A'), step('B'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.launcher.finish(uid, commit='c1', provider='codex')
        self.engine.iterate()
        self.engine.record_evidence('C-2', 'review', 'review', provider='claude', commit='c1', verdict='ready')
        proposal = {'kind': 'unit', 'step': 'S-1', 'task_kind': 'mechanical', 'merge': True, 'commit': 'c1'}
        self.assertEqual({'state': 'refused', 'reason': 'no_cross_review'}, self.engine.propose(proposal))

    @requirements('GL-11')
    def test_wrong_evidence_kind_cannot_finish_a_step(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.queue('S-1', 'code')
        self.engine.iterate()
        self.engine.record_evidence('C-1', 'review', 'ready', verdict='ready', provider='claude')
        self.engine.iterate()
        self.assertEqual('RUNNING', self.step_state('S-1'))

    @requirements('GL-12')
    def test_queued_review_blocks_heavy_check_before_it_launches(self):
        self.prepare_goal()
        self.new_goal(step('S', {'text': 'heavy', 'kind': 'check', 'command': 'heavy'}))
        self.queue('S-1', 'code')
        self.engine.iterate()
        self.engine.record_evidence('C-1', 'test_green', 'c1')
        self.queue('S-1', 'review')
        self.engine.iterate()
        self.assertEqual([], self.checker.calls)

    @requirements('GL-10')
    def test_ready_review_queues_one_merge(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.launcher.finish(uid, commit='c1', provider='codex')
        self.engine.iterate()
        review = next(u for u in self.data()['units'] if u['task_kind'] == 'review')
        self.launcher.finish(review['id'], commit='c1', verdict='ready', provider='claude')
        self.engine.iterate()
        self.engine.iterate()
        merges = [u for u in self.data()['units'] if u.get('merge')]
        self.assertEqual(1, len(merges))
        self.assertEqual('c1', merges[0]['commit'])

    @requirements('GL-8')
    def test_nested_route_override_refused_and_input_detached(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.assertEqual('model_named', self.engine.propose({'kind': 'unit', 'task_kind': 'code', 'step': 'S-1',
                                                           'extra': {'Route': {'model': 'x'}}})['reason'])
        proposal = {'kind': 'unit', 'step': 'S-1', 'task_kind': 'code', 'requirements': ['A']}
        uid = self.engine.propose(proposal)['id']
        proposal['requirements'].append('B')
        self.assertEqual(['A'], self.unit(uid)['requirements'])

    @requirements('GL-1')
    def test_import_has_no_io(self):
        self.prepare_goal()
        with mock.patch('builtins.open', side_effect=AssertionError('import I/O')), \
                mock.patch('os.open', side_effect=AssertionError('import I/O')):
            importlib.reload(self.engine_mod)

    @requirements('GL-19', 'GL-11')
    def test_engine_policy_records_survive_backup_restore_upgrade(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.queue('S-1', 'code')
        self.engine.iterate()
        self.engine.record_evidence('C-1', 'test_green', 'c1')
        self.checker.results['true'] = False
        self.engine.iterate()
        before = self.data()
        archive = importlib.import_module('codex_agents.runner_archive')
        backup = self.tmp / 'backup.json'
        archive.backup(self.root.parent, backup)
        restored = self.tmp / 'restored'
        archive.restore(backup, restored)
        store = self.goal_mod.GoalStore(restored / 'goal', self.clock)
        store.upgrade()
        self.assertEqual(before, store.load())
        engine = self.make_engine(store=store)
        engine.iterate()
        self.assertEqual(1, sum('escalated_check' in u for u in store.load()['units']))

    @requirements('GL-6.G2')
    def test_completed_recurring_analysis_does_not_repeat_without_a_new_failure(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.engine.report_failure('same')
        self.engine.report_failure('same')
        self.engine.iterate()
        recurring = self.data()['steps'][0]
        self.assertTrue(recurring['checks'])
        for cid in recurring['checks']:
            self.store.add_evidence(cid, 'record', 'resolved')
        self.store.set_step_state(recurring['id'], 'DONE')
        self.engine.iterate()
        self.engine.iterate()
        self.assertEqual(1, sum(s['recurring'] for s in self.data()['steps']))

    @requirements('GL-10')
    def test_later_findings_revoke_ready_for_the_same_commit(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.launcher.finish(uid, commit='c1', provider='codex')
        self.engine.iterate()
        self.engine.record_evidence('C-1', 'review', 'ready', commit='c1', provider='claude', verdict='ready')
        self.engine.record_evidence('C-1', 'review', 'findings', commit='c1', provider='claude', verdict='findings')
        proposal = {'kind': 'unit', 'step': 'S-1', 'task_kind': 'mechanical', 'merge': True, 'commit': 'c1'}
        self.assertEqual('refused', self.engine.propose(proposal)['state'])
        self.engine.iterate()
        fixes = [u for u in self.data()['units'] if u['task_kind'] == 'fix']
        self.assertEqual(1, len(fixes))
        self.assertIn('red before fixing', fixes[0]['test_first_plan'])

    @requirements('GL-10')
    def test_failed_review_cannot_authorize_a_merge(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.launcher.finish(uid, commit='c1', provider='codex')
        self.engine.iterate()
        review = next(u for u in self.data()['units'] if u['task_kind'] == 'review')
        self.launcher.finish(review['id'], ok=False, commit='c1', verdict='ready', provider='claude')
        self.engine.iterate()
        proposal = {'kind': 'unit', 'step': 'S-1', 'task_kind': 'mechanical', 'merge': True, 'commit': 'c1'}
        self.assertEqual('refused', self.engine.propose(proposal)['state'])
        self.assertFalse(any(e['kind'] == 'review' for e in self.data()['evidence']))

    @requirements('GL-5')
    def test_long_question_is_still_asked_once(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.engine.ask('install', 'x' * 600, 'S-1')
        self.assertEqual('already_asked', self.refused(self.engine.ask, 'install', 'x' * 600, 'S-1'))
        self.assertEqual(1, len(self.data()['questions']))

    @requirements('GL-7')
    def test_other_running_children_count_against_the_ceiling(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        for i in range(2):
            self.launcher.launch({'id': 'other-' + str(i), 'route': {'provider': 'codex'}})
        self.queue('S-1', 'code', n=9)
        result = self.engine.iterate()
        self.assertEqual(6, len(self.launcher.running()))
        self.assertEqual(6, result['slots_used'])

    @requirements('GL-27.G2')
    def test_stop_drain_cannot_be_resumed_into_new_launches(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.engine.stop('end')
        self.assertEqual('goal_not_paused', self.refused(self.engine.resume))
        self.engine.iterate()
        self.assertEqual([uid], self.launcher.launched_ids())
        self.launcher.finish(uid, commit='c1', provider='codex')
        self.engine.iterate()
        self.assertEqual('stopped', self.data()['goal']['state'])


from tests.test_core_api_goal import GoalCase  # noqa: E402


class GoalIdBoundaries(GoalCase):
    @requirements('GL-27.G4', 'GL-2.G4')
    def test_control_commands_require_the_current_goal_id(self):
        owner = self.client('owner')
        for method in ('goal.pause', 'goal.resume', 'goal.approve', 'goal.stop'):
            params = {'id': 'G-999'}
            if method == 'goal.stop':
                params['reason'] = 'end'
            self.assertEqual('not_found', self.error_code(owner, method, params), method)
        self.assertFalse(any(r.get('action', '').startswith('goal.') for r in self.audit()))
