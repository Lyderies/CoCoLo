"""G2 policy and inherited boundary proofs using deterministic adapters."""
import importlib
import json
from unittest import mock

from tests.goal_support import GoalBase, step
from test_framework import requirements


class GoalEvidence(GoalBase):
    __why_not_scenario__ = 'Deterministic evidence records and fake adapters exercise goal policy without live clients.'

    @requirements('GOAL-EVIDENCE-LIVE', 'GL-11', 'GL-21')
    def test_live_requires_live_record_and_stale_collector_still_blocks(self):
        self.prepare_goal()
        self.new_goal(step('Live', {'text': 'real installed run', 'kind': 'live'}))
        self.store.set_step_state('S-1', 'RUNNING')
        green = self.engine.record_evidence('C-1', 'test_green', 'unit-tests')
        self.engine.iterate()
        self.assertEqual('RUNNING', self.step_state('S-1'))
        self.assertIn(green, self.data()['goal']['checks'][0]['evidence'])
        self.collector.running_digest = 'old'
        self.collector.merged_digest = 'new'
        self.engine.record_evidence('C-1', 'live', 'real-install-run')
        self.engine.iterate()
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.collector.running_digest = 'new'
        self.engine.iterate()
        self.store.set_step_state('S-1', 'RUNNING')
        self.engine.iterate()
        self.assertEqual('DONE', self.step_state('S-1'))

    def findings(self, number, check='C-1'):
        return self.engine.record_evidence(check, 'review', 'review-' + str(number),
                                           provider='claude', commit='c' + str(number), verdict='findings')

    def assert_two_review_rounds_available(self):
        for number in (1, 2):
            self.findings(number)
            self.engine.iterate()
            fixes = [u for u in self.data()['units'] if u.get('fixes_evidence')]
            self.assertEqual(number, len(fixes))
            self.assertEqual(number, self.data()['steps'][0]['review_fix_rounds'])
            self.assertEqual([], self.data()['questions'])
            self.launcher.finish(fixes[-1]['id'])
            self.engine.iterate()
            self.engine = self.make_engine()
        self.findings(3)
        self.engine.iterate()
        self.assertEqual(2, sum(bool(u.get('fixes_evidence')) for u in self.data()['units']))
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.assertIn('2 fix rounds', self.data()['questions'][0]['why'])

    @requirements('GOAL-EVIDENCE-CAP', 'GL-11')
    def test_failed_check_fix_does_not_consume_review_round(self):
        self.prepare_goal()
        self.new_goal(step('Fix', {'text': 'passes', 'kind': 'check', 'command': 'cmd'}))
        self.store.set_step_state('S-1', 'RUNNING')
        self.checker.results['cmd'] = False
        self.engine.record_evidence('C-1', 'test_green', 'failed-rerun')
        self.engine.iterate()
        fix = next(u for u in self.data()['units'] if u.get('escalated_check'))
        self.launcher.finish(fix['id'])
        self.engine.iterate()
        self.assert_two_review_rounds_available()

    @requirements('GOAL-EVIDENCE-CAP')
    def test_proposed_fix_does_not_consume_review_round(self):
        self.prepare_goal()
        self.new_goal(step('Fix'))
        self.routing.rows = {**self.routing.rows, 'fix': self.routing.rows['code']}
        uid = self.queue('S-1', 'fix')[0]
        self.engine.iterate()
        self.launcher.finish(uid)
        self.engine.iterate()
        self.store.caps['units'] = 1
        with self.store.transaction() as data:
            self.engine._unit(data, 'S-1', 'mechanical', 'Other work', state='done')
        self.assertTrue(self.unit(uid)['summary'])
        self.assertIs(False, self.unit(uid).get('review_fix'))
        self.assert_two_review_rounds_available()

    @requirements('GOAL-EVIDENCE-CAP')
    def test_legacy_escalated_summary_does_not_consume_review_round(self):
        self.prepare_goal()
        self.new_goal(step('Legacy'))
        with self.store.transaction() as data:
            self.engine._unit(data, 'S-1', 'fix', 'Old failed check fix',
                              state='done', summary=True, escalated_check='C-1')
            data['units'][-1].pop('review_fix', None)
        self.assert_two_review_rounds_available()

    @requirements('GOAL-EVIDENCE-CAP', 'GL-19')
    def test_compaction_preserves_review_and_failed_check_fix_identity(self):
        self.prepare_goal()
        self.new_goal(step('Compact'))
        eid = self.findings(1)
        self.store.caps['units'] = 1
        with self.store.transaction() as data:
            escalation = self.engine._unit(data, 'S-1', 'fix', 'Failed check',
                                           state='done', escalated_check='C-1')['id']
            review = self.engine._unit(data, 'S-1', 'fix', 'Review fix',
                                       state='done', fixes_evidence=eid)['id']
            self.engine._unit(data, 'S-1', 'mechanical', 'Other work', state='done')
        self.assertTrue(self.unit(escalation)['summary'])
        self.assertEqual('C-1', self.unit(escalation).get('escalated_check'))
        self.assertTrue(self.unit(review)['summary'])
        self.assertEqual(eid, self.unit(review).get('fixes_evidence'))
        # Reproduce an older summary that lost review links and had no tag.
        with self.store.transaction() as data:
            unit = next(u for u in data['units'] if u['id'] == review)
            unit.pop('fixes_evidence')
            unit.pop('review_fix')
        self.engine = self.make_engine()
        self.engine.iterate()
        self.assertEqual(1, self.data()['steps'][0]['review_fix_rounds'])
        self.assertEqual(review, next(e for e in self.data()['evidence'] if e['id'] == eid)['fix_unit'])
        self.assertEqual([], self.data()['questions'])

    @requirements('GOAL-EVIDENCE-CAP', 'GL-10')
    def test_done_step_ready_review_still_queues_merge_but_findings_do_not_queue_fix(self):
        self.prepare_goal()
        self.new_goal(step('Done'))
        with self.store.transaction() as data:
            self.engine._unit(data, 'S-1', 'code', 'Completed code',
                              state='done', commit='c1', author_provider='codex')
        self.engine.record_evidence('C-1', 'test_green', 'completed-tests')
        self.store.set_step_state('S-1', 'DONE')
        self.engine.record_evidence('C-1', 'review', 'ready', provider='claude', commit='c1', verdict='ready')
        self.engine.iterate()
        merges = [u for u in self.data()['units'] if u.get('merge')]
        self.assertEqual(1, len(merges))
        self.assertEqual('c1', merges[0]['commit'])
        self.findings(2)
        self.engine.iterate()
        self.assertEqual(1, sum(bool(u.get('merge')) for u in self.data()['units']))
        self.assertEqual([], [u for u in self.data()['units'] if u['task_kind'] == 'fix'])
        self.assertEqual('DONE', self.step_state('S-1'))

    @requirements('GOAL-EVIDENCE-CAP', 'GL-5')
    def test_full_block_cap_retains_reason_and_blocked_state_until_owner_answer(self):
        self.prepare_goal()
        self.new_goal(step('Fix'), ask_list=[])
        with self.store.transaction() as data:
            data['steps'][0]['review_fix_rounds'] = 2
        for number in range(self.goal_mod.BLOCKS_MAX):
            self.store.add_block('S-1', 'external', 'hold-' + str(number))
            self.checker.results['hold-' + str(number)] = False
        self.findings(3)
        self.engine.iterate()
        reason = self.data()['steps'][0].get('review_fix_reason', '')
        self.assertIn('owner', reason)
        self.assertEqual(self.goal_mod.BLOCKS_MAX, len(self.data()['steps'][0]['blocks']))
        self.engine = self.make_engine()
        self.checker.results.update({'hold-' + str(n): True for n in range(self.goal_mod.BLOCKS_MAX)})
        with self.store.transaction() as data:
            self.engine._blocks(data)
            self.assertEqual('BLOCKED', data['steps'][0]['state'])
            self.assertEqual(reason, data['steps'][0]['review_fix_reason'])
        self.engine.iterate()
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.assertEqual(1, len(self.alerts))
        self.store.update({'ask_list': ['design_choice']})
        self.engine.iterate()
        self.engine.answer(self.data()['questions'][0]['id'], 'Review findings and revise the step')
        self.engine.iterate()
        self.assertEqual('TODO', self.step_state('S-1'))
        self.assertNotIn('review_fix_reason', self.data()['steps'][0])

    @requirements('GOAL-EVIDENCE-CAP')
    def test_existing_owner_block_recovers_missing_durable_reason(self):
        self.prepare_goal()
        self.new_goal(step('Legacy'), ask_list=[])
        with self.store.transaction() as data:
            data['steps'][0]['review_fix_rounds'] = 2
        self.store.add_block('S-1', 'owner', 'review-fix-limit')
        self.findings(3)
        self.engine.iterate()
        self.assertIn('owner', self.data()['steps'][0].get('review_fix_reason', ''))
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.engine.iterate()
        self.assertEqual(1, len(self.alerts))

    @requirements('GOAL-EVIDENCE-CAP', 'GL-10')
    def test_two_review_fixes_then_owner_decision_across_restart(self):
        self.prepare_goal()
        self.new_goal(step('Fix'), step('Independent'))
        for number in (1, 2):
            self.findings(number)
            self.engine.iterate()
            fixes = [u for u in self.data()['units'] if u.get('fixes_evidence')]
            self.assertEqual(number, len(fixes))
            self.assertIn('red', fixes[-1]['test_first_plan'])
            self.launcher.finish(fixes[-1]['id'])
            self.engine.iterate()
            self.engine = self.make_engine()
        self.findings(3)
        self.engine.iterate()
        self.assertEqual(2, len([u for u in self.data()['units'] if u['task_kind'] == 'fix']))
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        question = next(q for q in self.data()['questions'] if q['step'] == 'S-1')
        self.assertEqual('design_choice', question['kind'])
        self.assertIn('2 fix rounds', question['why'])
        self.assertIn('owner', question['why'].lower())
        self.queue('S-2', 'research')
        self.assertIn('S-2', self.engine.iterate()['picked'])
        self.engine = self.make_engine()
        self.findings(4)
        self.engine.iterate()
        self.assertEqual(1, len(self.data()['questions']))
        self.assertEqual(2, len([u for u in self.data()['units'] if u['task_kind'] == 'fix']))

    @requirements('GOAL-EVIDENCE-CAP', 'GL-19')
    def test_fix_cap_survives_compaction_backup_restore_and_new_goal(self):
        self.prepare_goal()
        self.new_goal(step('Fix'))
        for number in (1, 2):
            self.findings(number)
            self.engine.iterate()
            fix = next(u for u in reversed(self.data()['units']) if u['task_kind'] == 'fix')
            self.launcher.finish(fix['id'])
            self.engine.iterate()
        self.store.caps['units'] = 1
        with self.store.transaction():
            pass
        self.assertTrue(any(u.get('summary') for u in self.data()['units']))
        archive = importlib.import_module('codex_agents.runner_archive')
        archive.backup(self.root.parent, self.tmp / 'backup.json')
        archive.restore(self.tmp / 'backup.json', self.tmp / 'restored')
        restored = self.goal_mod.GoalStore(self.tmp / 'restored' / 'goal', self.clock)
        restored.upgrade()
        self.assertEqual(self.data(), restored.load())
        self.store = restored
        self.engine = self.make_engine()
        self.engine.iterate()
        self.assertEqual([], self.data()['questions'])
        self.findings(3)
        self.engine.iterate()
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.assertEqual(2, self.data()['steps'][0]['review_fix_rounds'])
        self.store.finish('stopped')
        self.new_goal(step('Fresh'))
        self.findings(1)
        self.engine.iterate()
        self.assertEqual(1, sum(u['task_kind'] == 'fix' for u in self.data()['units']))

    @requirements('GOAL-EVIDENCE-CAP')
    def test_legacy_summarized_fixes_seed_cap_without_replaying_old_findings(self):
        self.prepare_goal()
        self.new_goal(step('Legacy'))
        for number in (1, 2):
            eid = self.findings(number)
            with self.store.transaction() as data:
                self.engine._unit(data, 'S-1', 'fix', 'Old completed fix', fixes_evidence=eid)
                data['units'][-1].update(state='done')
        self.store.caps['units'] = 1
        with self.store.transaction():
            pass
        before = self.data()
        self.assertNotIn('review_fix_rounds', before['steps'][0])
        legacy = self.goal_mod.GoalStore(self.root, self.clock)
        self.assertEqual(before, legacy.load())
        self.engine = self.make_engine(store=legacy)
        self.engine.iterate()
        self.assertEqual([], self.data()['questions'])
        self.findings(3)
        self.engine.iterate()
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.assertEqual(2, sum(u['task_kind'] == 'fix' for u in self.data()['units']))

    @requirements('GOAL-EVIDENCE-CAP', 'GL-5')
    def test_cap_waits_for_allowed_question_and_question_room_without_silent_drop(self):
        self.prepare_goal()
        self.new_goal(step('Fix'), ask_list=[])
        with self.store.transaction() as data:
            data['steps'][0]['review_fix_rounds'] = 2
        self.findings(3)
        self.engine.iterate()
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.assertEqual([], self.data()['questions'])
        self.assertEqual(1, len(self.alerts))
        self.assertIn('owner', self.alerts[0])
        self.engine.iterate()
        self.assertEqual(1, len(self.alerts))
        self.store.update({'ask_list': ['design_choice']})
        with self.store.transaction() as data:
            for _ in range(self.goal_mod.QUESTIONS_MAX):
                data['questions'].append({'id': self.store._id(data, 'Q'), 'kind': 'design_choice',
                                          'text': 'Other decision', 'step': None, 'state': 'open'})
            data['steps'][0]['blocks'] = [
                {'id': self.store._id(data, 'B'), 'kind': 'external', 'ref': 'hold-' + str(n), 'since': self.clock()}
                for n in range(self.goal_mod.BLOCKS_MAX)]
        self.checker.results.update({'hold-' + str(n): False for n in range(self.goal_mod.BLOCKS_MAX)})
        self.engine.iterate()
        self.assertEqual(self.goal_mod.QUESTIONS_MAX, len(self.data()['questions']))
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.engine.answer(self.data()['questions'][0]['id'], 'Later')
        self.engine.iterate()
        question = next(q for q in self.data()['questions'] if q.get('step') == 'S-1')
        self.assertIn('2 fix rounds', question['why'])
        self.assertEqual(self.goal_mod.BLOCKS_MAX, len(self.data()['steps'][0]['blocks']))
        self.assertEqual('BLOCKED', self.step_state('S-1'))
        self.checker.results['hold-0'] = True
        self.engine.iterate()
        self.assertTrue(any(b['ref'] == question['id'] for b in self.data()['steps'][0]['blocks']))
        self.engine.answer(question['id'], 'Review findings and revise the step')
        self.checker.results.update({'hold-' + str(n): True for n in range(self.goal_mod.BLOCKS_MAX)})
        self.engine.iterate()
        self.assertEqual('TODO', self.step_state('S-1'))
        self.assertEqual([], self.data()['units'])


class RoundFour(GoalBase):
    __why_not_scenario__ = 'Installed catalogue snapshots and fake children exercise provider policy without clients.'

    def bind_catalogue(self, **limits):
        from codex_agents.installed_catalogue import using_context
        from codex_agents.model_catalogue import load_catalogue
        from codex_agents.provider_registry import load_registry
        from tests.test_s17c_provider_adapters import configuration
        registry_data, catalogue_data, adapters = configuration()
        for provider, limit in limits.items():
            catalogue_data['provider_policy'][provider]['children_per_account'] = limit
        registry_path, catalogue_path = self.tmp / 'registry.json', self.tmp / 'catalogue.json'
        registry_path.write_text(json.dumps(registry_data))
        catalogue_path.write_text(json.dumps(catalogue_data))
        registry = load_registry(registry_path, trusted_adapters=adapters)
        catalogue = load_catalogue(catalogue_path, registry=registry)
        self.enterContext(using_context(registry, catalogue))

    def route_to(self, provider):
        self.routing.rows = {**self.routing.rows, 'code': (provider, 'opaque-model', 'high', None,
                                                         (provider, 'opaque-model', 'high'))}
        self.windows.set(provider, 20)

    @requirements('S36D-R4-PLUGGABLE', 'GL-10')
    def test_third_catalogue_provider_reviews_exact_commit_but_author_and_unknown_cannot(self):
        self.prepare_goal()
        self.bind_catalogue()
        self.new_goal(step('S'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.launcher.finish(uid, commit='c1', provider='codex')
        self.engine.iterate()
        proposal = {'kind': 'unit', 'step': 'S-1', 'task_kind': 'mechanical', 'merge': True, 'commit': 'c1'}
        for provider in ('codex', 'uninstalled'):
            self.engine.record_evidence('C-1', 'review', provider, provider=provider, commit='c1', verdict='ready')
            self.assertEqual('refused', self.engine.propose(proposal)['state'])
        self.engine.record_evidence('C-1', 'review', 'third', provider='stubprov', commit='c1', verdict='ready')
        self.assertEqual('applied', self.engine.propose(proposal)['state'])

    @requirements('S36D-R4-PLUGGABLE', 'GL-12')
    def test_third_provider_without_policy_limit_can_fill_all_slots(self):
        self.prepare_goal()
        self.bind_catalogue()
        self.route_to('stubprov')
        self.new_goal(step('S'))
        ids = self.queue('S-1', 'code', n=6)
        self.assertEqual(ids, self.engine.iterate()['launched'])

    @requirements('S36D-R4-PLUGGABLE', 'GL-12')
    def test_third_provider_policy_limits_children_and_releases_slots_on_completion(self):
        self.prepare_goal()
        self.bind_catalogue(stubprov=2)
        self.route_to('stubprov')
        self.new_goal(step('S'))
        ids = self.queue('S-1', 'code', n=4)
        self.assertEqual(ids[:2], self.engine.iterate()['launched'])
        self.engine = self.make_engine()
        self.assertEqual([], self.engine.iterate()['launched'])
        self.launcher.finish(ids[0])
        self.assertEqual([ids[2]], self.engine.iterate()['launched'])

    @requirements('S36D-R4-PLUGGABLE', 'GL-12')
    def test_third_provider_can_request_the_serial_policy(self):
        self.prepare_goal()
        self.bind_catalogue(stubprov=1)
        self.route_to('stubprov')
        self.new_goal(step('S'))
        ids = self.queue('S-1', 'code', n=3)
        self.assertEqual(ids[:1], self.engine.iterate()['launched'])

    @requirements('S36D-R4-PLUGGABLE', 'GL-12')
    def test_historical_serial_provider_has_no_limit_when_catalogue_omits_it(self):
        self.prepare_goal()
        self.bind_catalogue()
        self.new_goal(step('S'))
        ids = self.queue('S-1', 'research', n=3)
        self.assertEqual(ids, self.engine.iterate()['launched'])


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


class RoundTwo(GoalBase):
    __why_not_scenario__ = 'Reviewer probes use fake result delivery, clocks and ledger failures.'

    @requirements('S36D-MED1')
    def test_failed_recurring_analysis_releases_other_steps_and_retries_on_cadence(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.engine.report_failure('same')
        self.engine.report_failure('same')
        self.engine.iterate()
        analysis = next(u for u in self.data()['units'] if u['task_kind'] == 'recurring_bug')
        other = self.queue('S-1', 'code')[0]
        self.launcher.finish(analysis['id'], ok=False, failure_class='analysis_failed')
        self.engine.iterate()
        self.assertEqual('running', self.unit(other)['state'])
        for _ in range(5):
            self.engine.iterate()
        self.assertEqual(1, sum(u['task_kind'] == 'recurring_bug' for u in self.data()['units']))
        for delay in (60, 120, 240):
            self.clock.advance(delay)
            self.engine = self.make_engine()
            self.engine.iterate()
            retry = [u for u in self.data()['units'] if u['task_kind'] == 'recurring_bug'][-1]
            self.assertEqual('running', retry['state'])
            self.launcher.finish(retry['id'], ok=False)
            self.engine.iterate()
        self.clock.advance(86400)
        self.engine.iterate()
        self.assertEqual(4, sum(u['task_kind'] == 'recurring_bug' for u in self.data()['units']))

    @requirements('S36D-MED2')
    def test_check_runs_once_per_evidence_even_across_restart_and_fix(self):
        self.prepare_goal()
        self.new_goal(step('S', {'text': 'passes', 'kind': 'check', 'command': 'cmd'}))
        self.queue('S-1', 'code')
        self.engine.iterate()
        self.checker.results['cmd'] = False
        self.engine.record_evidence('C-1', 'test_green', 'same-commit')
        for _ in range(5):
            self.engine.iterate()
            self.engine = self.make_engine()
        self.assertEqual([('cmd', 300)], self.checker.calls)
        check = self.data()['goal']['checks'][0]
        self.assertFalse(check['rerun']['ok'])
        self.assertEqual('E-1', check['rerun']['evidence'])
        self.engine.record_evidence('C-1', 'test_green', 'same-commit')
        self.checker.results['cmd'] = True
        self.engine.iterate()
        self.assertEqual([('cmd', 300), ('cmd', 300)], self.checker.calls)
        self.assertEqual('DONE', self.step_state('S-1'))

    @requirements('S36D-MED3')
    def test_done_outbox_survives_outage_refusal_and_postcommit_crash(self):
        self.prepare_goal()
        for failure in (ConnectionError('down'), self.goal_mod.GoalRefused('collector_old'), SystemExit('crash')):
            with self.subTest(failure=type(failure).__name__):
                self.tmp = self.tmp / type(failure).__name__
                self.tmp.mkdir()
                self.prepare_goal()
                self.new_goal(step('S'))
                self.queue('S-1', 'code')
                self.engine.iterate()
                self.engine.record_evidence('C-1', 'test_green', 'c1')
                with mock.patch.object(self.ledger, 'write', side_effect=failure):
                    if isinstance(failure, SystemExit):
                        with self.assertRaises(SystemExit):
                            self.engine.iterate()
                    else:
                        self.engine.iterate()
                self.assertEqual('DONE', self.step_state('S-1'))
                outbox = self.root / 'ledger-outbox.jsonl'
                self.assertIn('goal_evidence', outbox.read_text())
                self.engine = self.make_engine()
                self.engine.iterate()
                self.assertEqual(['goal', 'goal_evidence'], self.ledger.types())  # decision 606 (follows 601)
                self.assertEqual('', outbox.read_text())
                self.engine.iterate()
                self.assertEqual(2, len(self.ledger.records))  # decision 606 (follows 601)

    @requirements('S36D-MED3')
    def test_failure_report_is_in_result_commit_even_if_postcommit_crashes(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.launcher.finish(uid, ok=False, failure_class='failed_check')
        publish = self.store._publish
        def commit_then_crash(data):
            publish(data)
            raise SystemExit('after commit')
        with mock.patch.object(self.store, '_publish', side_effect=commit_then_crash):
            with self.assertRaises(SystemExit):
                self.engine.iterate()
        self.assertEqual('failed', self.unit(uid)['state'])
        self.assertEqual(1, self.data()['failures']['failed_check']['count'])
        self.engine = self.make_engine()
        self.engine.iterate()
        self.assertEqual(1, self.data()['failures']['failed_check']['count'])

    @requirements('S36D-MED3')
    def test_pending_outbox_survives_backup_restore_upgrade(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.queue('S-1', 'code')
        self.engine.iterate()
        self.engine.record_evidence('C-1', 'test_green', 'c1')
        self.ledger.accept = False
        self.engine.iterate()
        archive = importlib.import_module('codex_agents.runner_archive')
        backup = self.tmp / 'backup.json'
        archive.backup(self.root.parent, backup)
        restored = self.tmp / 'restored'
        archive.restore(backup, restored)
        store = self.goal_mod.GoalStore(restored / 'goal', self.clock)
        store.upgrade()
        self.ledger.accept = True
        self.make_engine(store=store).iterate()
        self.assertEqual(['goal', 'goal_evidence'], self.ledger.types())  # decision 606 (follows 601)
        self.assertEqual('', (store.root / 'ledger-outbox.jsonl').read_text())

    @requirements('S36D-MED3')
    def test_outbox_past_500_summarises_then_drains_without_evidence_growth(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.ledger.accept = False
        with self.store.transaction() as data:
            data['ledger-outbox'].extend({'record_type': 'goal_evidence', 'record_id': str(i)} for i in range(1500))
        self.engine.iterate()
        outbox = self.store._snapshot()['ledger-outbox']
        self.assertEqual(500, len(outbox))
        self.assertTrue(outbox[0]['summary'])
        self.assertEqual(1501, sum(r.get('count', 1) for r in outbox))  # decision 601: 1500 seeded + the running milestone
        self.assertEqual([], self.data()['evidence'])
        self.ledger.accept = True
        self.engine.iterate()
        self.assertEqual(500, len(self.ledger.records))
        self.assertEqual([], self.store._snapshot()['ledger-outbox'])

    @requirements('S36D-LOW6')
    def test_reserve_alert_resets_after_window_recovery_without_a_launch(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        self.queue('S-1', 'code')
        for provider in ('codex', 'claude'):
            self.windows.set(provider, 80)
        self.engine.iterate()
        self.engine.iterate()
        self.assertEqual(1, len(self.alerts))
        self.windows.set('codex', 79)
        self.windows.set('claude', 79)
        self.launcher.native_extra = 6
        self.engine.iterate()
        self.windows.set('codex', 80)
        self.windows.set('claude', 80)
        self.launcher.native_extra = 0
        self.engine = self.make_engine()
        self.engine.iterate()
        self.assertEqual(2, len(self.alerts))
        self.assertEqual(2, sum('provider reserve reached' in r['text'] for r in self.store.log_rows()))

    @requirements('S36D-LOW7')
    def test_heavy_proposal_waits_until_review_finishes(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        review = self.queue('S-1', 'review')[0]
        self.engine.iterate()
        heavy = self.engine.propose({'kind': 'unit', 'step': 'S-1', 'task_kind': 'code', 'heavy': True})['id']
        self.engine.iterate()
        self.assertEqual('queued', self.unit(heavy)['state'])
        self.launcher.finish(review, ok=False)
        self.engine.iterate()
        self.assertEqual('running', self.unit(heavy)['state'])

    @requirements('S36D-LOW8')
    def test_silent_review_dead_ends_alert_once_and_request_judgement(self):
        for index, result in enumerate(({'ok': False}, {'verdict': None, 'commit': 'c1'}, {'verdict': 'ready', 'commit': 'other'})):
            with self.subTest(result=result):
                self.tmp = self.tmp / str(index)
                self.tmp.mkdir()
                self.prepare_goal()
                self.new_goal(step('S'))
                uid = self.queue('S-1', 'code')[0]
                self.engine.iterate()
                self.launcher.finish(uid, commit='c1', provider='codex')
                self.engine.iterate()
                review = next(u for u in self.data()['units'] if u['task_kind'] == 'review')
                self.launcher.finish(review['id'], **result)
                outcome = self.engine.iterate()
                self.assertTrue(outcome['messaged'])
                self.assertEqual(1, len(self.alerts))
                self.assertIn('Review needs attention', self.alerts[0])
                self.engine = self.make_engine()
                self.assertFalse(self.engine.iterate()['messaged'])
                self.assertEqual(1, len(self.alerts))


class RoundThree(GoalBase):
    __why_not_scenario__ = 'Reviewer reserve and alert-cap probes use deterministic adapters and committed records.'

    def waiting_review(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        uid = self.queue('S-1', 'code')[0]
        self.engine.iterate()
        self.windows.set('claude', 90)
        self.launcher.finish(uid, commit='c1', provider='codex')

    @requirements('S36D-R3-MED1')
    def test_cross_provider_reserve_wait_alerts_and_logs_once_in_four_iterations(self):
        self.waiting_review()
        for _ in range(4):
            self.engine.iterate()
            self.engine = self.make_engine()
        self.assertEqual(1, len(self.alerts))
        self.assertEqual(1, sum('provider reserve reached' in r['text'] for r in self.store.log_rows()))
        self.assertEqual([], [u for u in self.data()['units'] if u['task_kind'] == 'review' and u['state'] != 'queued'])

    @requirements('S36D-R3-MED1')
    def test_unrelated_launch_does_not_reset_review_wait_and_wait_launch_does(self):
        self.waiting_review()
        self.engine.iterate()
        self.queue('S-1', 'mechanical')
        self.engine.iterate()
        self.engine.iterate()
        self.assertEqual(1, len(self.alerts))
        self.windows.set('codex', 90)
        self.windows.set('claude', 20)
        self.engine.iterate()
        self.assertFalse(self.data()['goal']['reserve_alerted'])
        self.queue('S-1', 'review')
        self.windows.set('claude', 90)
        self.engine.iterate()
        self.assertEqual(2, len(self.alerts))

    @requirements('S36D-R3-MED1')
    def test_unknown_or_missing_provider_usage_does_not_end_a_wait(self):
        self.waiting_review()
        self.engine.iterate()
        for value in (None, 90):
            self.windows.set('claude', value)
            self.windows.pct.pop('codex', None)
            self.launcher.native_extra = 6
            self.engine.iterate()
            self.assertTrue(self.data()['goal']['reserve_alerted'])

    @requirements('S36D-R3-LOW1')
    def test_pending_alerts_past_500_summarise_oldest_and_drain_after_restore(self):
        self.prepare_goal()
        self.new_goal(step('S'))
        for start in (0, 750):
            with self.store.transaction() as data:
                for i in range(start, start + 750):
                    self.engine._alert(data, 'alert-%d' % i)
        pending = self.store._snapshot()['meta']['pending_alerts']
        self.assertEqual(500, len(pending))
        self.assertEqual(1001, pending[0]['count'])
        self.assertTrue(pending[0]['summary'])
        self.assertEqual(['alert-%d' % i for i in range(1001, 1500)], pending[1:])
        archive = importlib.import_module('codex_agents.runner_archive')
        backup = self.tmp / 'backup.json'
        archive.backup(self.root.parent, backup)
        restored = self.tmp / 'restored'
        archive.restore(backup, restored)
        store = self.goal_mod.GoalStore(restored / 'goal', self.clock)
        store.upgrade()
        engine = self.make_engine(store=store)
        engine.iterate()
        self.assertEqual(500, len(self.alerts))
        self.assertEqual('Summary: 1001 earlier alerts.', self.alerts[0])
        self.assertEqual(pending[1:], self.alerts[1:])
        self.assertEqual([], store._snapshot()['meta']['pending_alerts'])
        engine.iterate()
        self.assertEqual(500, len(self.alerts))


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
