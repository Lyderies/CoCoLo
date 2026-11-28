"""G2 policy and inherited boundary proofs using deterministic adapters."""
import importlib
import json
from unittest import mock

from tests.goal_support import GoalBase, step
from test_framework import requirements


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
