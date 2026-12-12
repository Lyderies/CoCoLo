"""P1 owner workflows on disposable project stores; no provider executions."""
from contextlib import ExitStack
import unittest
import time
from unittest import mock
from types import SimpleNamespace

from tests.support import TEMP_ROOT  # noqa: F401
from test_framework import requirements
from tests import test_learning_store as legacy
from tests.learning_support import (
    candidate, evaluation_assignment, heldout_cases, trial_outcome,
    END_TO_END_CAPABILITY, FIXTURE_CLIENT_VERSION,
)
from tests.test_project_learning_live import fixture_record, project_store, stored
from tests.test_bridge import cli
from codex_agents import evaluation, learning_migration
from codex_agents.learning_contracts import content_digest
from codex_agents.learning_store import LedgerError, LEARNING_MOVED_ERROR
from codex_agents.history_contracts import HistoryError


class ProjectEvaluationTests(unittest.TestCase):
    def setUp(self):
        from tests import helper_pins
        self.addCleanup(self.assertEqual, helper_pins._fixture_users.copy(), helper_pins._fixture_users)
        self.fixture = legacy.LearningStoreTests()
        self.addCleanup(lambda: self.assertTrue(self.fixture.doCleanups()))
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.project = self.fixture.project_a_id
        self.store = project_store(self.fixture.state_root.parent / 'p1', self.project,
                                   self.fixture.state.digest_key())
        self.addCleanup(self.store.close)
        self.fixture.ledger._allow_schema_upgrade = True
        self.store._allow_schema_upgrade = True
        learning_migration.migrate_project(self.fixture.ledger, self.store, self.project, now_ms=100)
        self.cases = heldout_cases()
        self.candidate = candidate()
        for case in self.cases:
            fixture_record(self.store, case, 'evaluator', 1)
        fixture_record(self.store, self.candidate, 'evaluator', 2)
        self.assignment = evaluation_assignment(self.cases, self.candidate)
        self.clients = {FIXTURE_CLIENT_VERSION: END_TO_END_CAPABILITY}

    def call(self, action, **arguments):
        return evaluation.project_evaluation(self.store, action, arguments,
                                             clients=self.clients, now_ms=500)

    def assignment_args(self):
        return dict(candidate_digest=self.candidate['candidate_digest'],
                    case_ids=[case['record_id'] for case in self.cases],
                    client_version=FIXTURE_CLIENT_VERSION, observed_at_ms=0)

    def trial_args(self, planned):
        case = next(case for case in self.cases if case['record_id'] == planned['case_id'])
        outcome = trial_outcome(case, planned['cohort'], self.candidate, trial_id=planned['trial_id'])
        fixture_record(self.store, outcome, 'evaluator', 3)
        return dict(evaluation_assignment_digest=content_digest(self.assignment),
                    trial_id=planned['trial_id'], outcome_digest=content_digest(outcome))

    def assert_shared_refuses(self, record):
        with self.assertRaisesRegex(LedgerError, LEARNING_MOVED_ERROR):
            self.fixture.ledger.run_learning_cycle(self.project, as_of_ms=500)
        with self.fixture.ledger._connection, self.assertRaisesRegex(LedgerError, LEARNING_MOVED_ERROR):
            self.fixture.ledger._append_checked_locked(self.project, record, producer='evaluator', timestamp=500)

    @requirements('S39A-1', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_evaluate_assignment_records_in_project_and_shared_still_refuses(self):
        answer = self.call('assignment', **self.assignment_args())
        self.assertEqual(self.assignment, answer['record'])
        self.assertTrue(answer['stored'])
        self.assertFalse(self.call('assignment', **self.assignment_args())['stored'])
        self.assertEqual(1, len(stored(self.store, 'evaluation_assignment')))
        self.assert_shared_refuses(answer['record'])

    @requirements('S39A-2', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_trial_records_in_project_and_shared_still_refuses(self):
        fixture_record(self.store, self.assignment, 'evaluator', 2)
        args = self.trial_args(self.assignment['trial_plan'][0])
        answer = self.call('trial', **args)
        self.assertTrue(answer['stored'])
        self.assertEqual(args['outcome_digest'], answer['record']['outcome_digest'])
        self.assertFalse(self.call('trial', **args)['stored'])
        self.assertEqual(1, len(stored(self.store, 'evaluation_trial')))
        self.assert_shared_refuses(answer['record'])

    @requirements('S39A-3', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_comparison_records_complete_population_in_project_and_shared_still_refuses(self):
        fixture_record(self.store, self.assignment, 'evaluator', 2)
        trials = [self.call('trial', **self.trial_args(plan))['record']
                  for plan in self.assignment['trial_plan']]
        material = dict(schema_version=1, record_type='evidence_review',
                        subject_digests=sorted(content_digest(t) for t in trials),
                        accepted=True, observed_at_ms=500)
        record = {**material, 'record_id': 'evidence_review:' + content_digest(material)}
        fixture_record(self.store, record, 'verifier', 501)
        answer = self.call('comparison', evaluation_assignment_digest=content_digest(self.assignment),
                           independent_review_digest=content_digest(record),
                           grader_calibration_digest=None, subjective_grading_required=False)
        self.assertTrue(answer['stored'])
        self.assertEqual('promote', answer['record']['decision'])
        self.assertEqual(1, len(stored(self.store, 'comparison')))
        self.assert_shared_refuses(answer['record'])

    @requirements('S39A-1', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_evaluate_candidate_records_decision_in_project(self):
        import json
        self.test_comparison_records_complete_population_in_project_and_shared_still_refuses()
        comparison = json.loads(stored(self.store, 'comparison')[0])
        answer = self.call('evaluate', candidate_digest=self.candidate['candidate_digest'],
                           comparison_digest=content_digest(comparison), observed_at_ms=600)
        self.assertEqual('evaluated', answer['record']['action'])
        self.assertEqual(1, len(stored(self.store, 'promotion')))
        self.assert_shared_refuses(answer['record'])

    @requirements('S39A-4', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_missing_outcome_fails_without_writes(self):
        fixture_record(self.store, self.assignment, 'evaluator', 2)
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError):
            self.call('trial', evaluation_assignment_digest=content_digest(self.assignment),
                      trial_id=self.assignment['trial_plan'][0]['trial_id'], outcome_digest='f' * 64)
        self.assertEqual(before, self.store._connection.total_changes)

    @requirements('S39A-4', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_moved_cli_routes_each_p1_command_to_project_owner(self):
        for command, action in [('learning-create-evaluation-assignment', 'assignment'),
                                ('learning-record-trial', 'trial'),
                                ('learning-record-comparison', 'comparison'),
                                ('learning-record-evidence-review', 'review')]:
            with self.subTest(command=command):
                self.assertIn(command, cli._MOVED_LEARNING_COMMANDS)
                args = SimpleNamespace(command=command, state_root=self.fixture.state_root,
                                       project_root=self.fixture.project_a, **self.assignment_args(),
                                       evaluation_assignment_digest='a' * 64, trial_id='trial', outcome_digest='b' * 64,
                                       independent_review_digest='c' * 64, grader_calibration_digest=None,
                                       subjective_grading_required=False, subject_digests='subjects')
                with mock.patch.object(cli, '_start_project_host'), \
                        mock.patch.object(cli, '_json_input', return_value=['d' * 64]), \
                        mock.patch.object(cli, 'owner_learning_client', return_value={
                            'stored': True, 'record': {**self.assignment, 'decision': 'promote'}}) as send:
                    answer = cli._moved_learning_command(args)
                self.assertTrue(answer['ready'])
                self.assertEqual('evaluation', send.call_args.args[2])
                self.assertEqual(action, send.call_args.kwargs['action'])

    @requirements('S39A-1', 'S39A-4', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_activated_import_supplies_cases_and_candidate_for_live_assignment(self):
        other = self.fixture.project_b_id
        self.fixture._admit_reviewed_cases(other, self.cases)
        proposed = self.fixture._candidate_cohort(other, now_ms=100)
        self.fixture.ledger.append(other, proposed, producer='evaluator', now_ms=200)
        # Cohort fixture QA is a synthetic eligibility oracle, not an importable QA record.
        with self.fixture.ledger._connection:
            self.fixture.ledger._connection.execute('DELETE FROM operational_qa WHERE project_id=?', (other,))
        target = project_store(self.fixture.state_root.parent / 'imported-p1', other,
                               self.fixture.state.digest_key())
        self.addCleanup(target.close)
        target._allow_schema_upgrade = True
        learning_migration.migrate_project(self.fixture.ledger, target, other, now_ms=time.time_ns() // 1_000_000)
        changes = self.fixture.ledger._connection.total_changes
        answer = evaluation.project_evaluation(target, 'assignment', {
            **self.assignment_args(), 'candidate_digest': proposed['candidate_digest']},
            clients=self.clients, now_ms=500)
        self.assertTrue(answer['stored'])
        self.assertEqual(1, len(stored(target, 'evaluation_assignment')))
        self.assertEqual(changes, self.fixture.ledger._connection.total_changes)
        with self.assertRaisesRegex(LedgerError, LEARNING_MOVED_ERROR):
            self.fixture.ledger.run_learning_cycle(other, as_of_ms=500)

    @requirements('S39A-4', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_snapshot_capacity_refuses_without_writes_and_releases_after_request(self):
        from codex_agents import learning_cycle_core
        before = self.store._connection.total_changes
        for bound in ('MAX_CASES', 'MAX_SNAPSHOT_BYTES'):
            with self.subTest(bound=bound), mock.patch.object(learning_cycle_core, bound, 1):
                with self.assertRaisesRegex(HistoryError, 'history_learning_capacity'):
                    self.call('assignment', **self.assignment_args())
                self.assertEqual(before, self.store._connection.total_changes)
        self.assertTrue(self.call('assignment', **self.assignment_args())['stored'])

    @requirements('S39A-3', 'S39A-4', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_review_requires_durable_qa_and_records_verified_project_review(self):
        fixture_record(self.store, self.assignment, 'evaluator', 2)
        trial = self.call('trial', **self.trial_args(self.assignment['trial_plan'][0]))['record']
        arguments = {'subject_digests': [content_digest(trial)]}
        with self.assertRaises(HistoryError):
            self.call('review', **arguments)
        import json
        outcome = json.loads(self.store._connection.execute(
            'SELECT content FROM records WHERE content_digest=?',
            (trial['outcome_digest'],)).fetchone()[0])
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM records WHERE record_id=?', (outcome['record_id'],))
        outcome, _ = self.sealed_review_fixture(outcome)
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM records WHERE record_id=?', (trial['record_id'],))
        trial = self.call('trial', evaluation_assignment_digest=content_digest(self.assignment),
                          trial_id=trial['trial_id'], outcome_digest=content_digest(outcome))['record']
        arguments = {'subject_digests': [content_digest(trial)]}
        answer = self.call('review', **arguments)
        self.assertTrue(answer['stored'])
        self.assertEqual(arguments['subject_digests'], answer['record']['subject_digests'])
        self.assertEqual(1, len(stored(self.store, 'evidence_review')))
        self.assert_shared_refuses(answer['record'])

    @requirements('S39A-4', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_in_process_history_wire_authorizes_and_records_project_trial(self):
        from codex_agents.history_api import HistoryClient
        from codex_agents.history_service import HistoryService
        from tests.test_history_api import fixture_authorizer, FIXTURE_CONTEXT
        from codex_agents import learning_adapters
        fixture_record(self.store, self.assignment, 'evaluator', 2)
        arguments = self.trial_args(self.assignment['trial_plan'][0])
        service = HistoryService(self.project, 'a' * 64, lambda: self.store,
                                 authorizer=fixture_authorizer, clock_ms=lambda: 500, close_history=False)
        self.addCleanup(service.close)
        client = HistoryClient(self.store.directory / 'unused.sock' if hasattr(self.store, 'directory')
                               else self.fixture.state_root / 'unused.sock', self.project, 'a' * 64, timeout=1)
        with mock.patch('codex_agents.history_api.exchange_frame',
                        side_effect=lambda endpoint, raw, **kwargs: service.handle(raw, FIXTURE_CONTEXT)), \
                mock.patch.object(learning_adapters, 'load_client_capabilities', return_value=self.clients):
            answer = client.learning_evaluation('trial', arguments)
        self.assertTrue(answer['stored'])
        self.assertEqual(1, len(stored(self.store, 'evaluation_trial')))
        with mock.patch('codex_agents.history_api.exchange_frame',
                        side_effect=lambda endpoint, raw, **kwargs: service.handle(raw, object())):
            with self.assertRaisesRegex(HistoryError, 'history_not_authorized'):
                client.learning_evaluation('trial', arguments)

    @requirements('S39A-4', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_assignment_refuses_unfrozen_case_without_writes(self):
        from codex_agents.learning_contracts import canonical_json
        case = {**self.cases[0], 'frozen': False}
        with self.store._transaction():
            self.store._connection.execute('UPDATE records SET content=?,content_digest=? WHERE record_id=?',
                                           (canonical_json(case), content_digest(case), case['record_id']))
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError):
            self.call('assignment', **self.assignment_args())
        self.assertEqual(before, self.store._connection.total_changes)

    @requirements('S39A-4', why_not_scenario='Disposable owner and protocol fixtures; no installed services or provider execution.')
    def test_candidate_feedback_and_incomplete_population_refuse_without_writes(self):
        from tests.learning_support import verification_outcome
        from codex_agents.learning_engine import build_feedback
        # Synthetic owner evidence in the candidate's exact evidence set.
        outcome = verification_outcome('invalidated')
        fixture_record(self.store, outcome, 'verifier', 2)
        self.candidate['evidence_digests'] = [content_digest(outcome)]
        from codex_agents.learning_contracts import canonical_json
        with self.store._transaction():
            self.store._connection.execute('UPDATE records SET content=?,content_digest=? WHERE record_id=?',
                (canonical_json(self.candidate), content_digest(self.candidate), self.candidate['record_id']))
        feedback = build_feedback(digest_key=self.fixture.state.digest_key(), run_id=outcome['run_id'],
                                  label='rejected', reason_code='incorrect', observed_at_ms=3)
        fixture_record(self.store, feedback, 'owner', 3)
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError):
            self.call('assignment', **self.assignment_args())
        self.assertEqual(before, self.store._connection.total_changes)
        fixture_record(self.store, self.assignment, 'evaluator', 4)
        with self.assertRaises(HistoryError):
            self.call('comparison', evaluation_assignment_digest=content_digest(self.assignment),
                      independent_review_digest='f' * 64, grader_calibration_digest=None,
                      subjective_grading_required=False)
        self.assertEqual([], stored(self.store, 'comparison'))

    @requirements('S39A-3', why_not_scenario='Historical attested calibration is read by the project owner; P3 admission is separate.')
    def test_comparison_reads_existing_attested_ready_calibration(self):
        import hashlib
        import json
        from tests.learning_support import GRADER_CONFIG
        from codex_agents.learning_engine import calibrate_grader
        self.test_comparison_records_complete_population_in_project_and_shared_still_refuses()
        comparison = json.loads(stored(self.store, 'comparison')[0])
        calibration = calibrate_grader([{'owner': 'a', 'grader': 'a', 'swapped': 'b'}] * 30,
                                      configuration=GRADER_CONFIG, observed_at_ms=10)
        fixture_record(self.store, calibration, 'owner', 10)
        arguments = dict(evaluation_assignment_digest=content_digest(self.assignment),
                         independent_review_digest=comparison['independent_review_digest'],
                         grader_calibration_digest=content_digest(calibration), subjective_grading_required=True)
        with self.assertRaises(HistoryError):
            self.call('comparison', **arguments)
        with self.store._transaction():
            self.store._connection.execute('INSERT INTO project_owner_attestations VALUES(?,?,?,?,?)',
                (self.project, calibration['record_id'], b'signature', hashlib.sha256(b'signature').hexdigest(), 10))
        answer = self.call('comparison', **arguments)
        self.assertEqual('promote', answer['record']['decision'])
        self.assertEqual(content_digest(calibration), answer['record']['grader_digest'])

    @requirements('S39A-2', why_not_scenario='Exact binding from durable project corpus, without executing a provider.')
    def test_live_result_binding_requires_exact_assigned_configuration_and_fixture(self):
        fixture_record(self.store, self.assignment, 'evaluator', 2)
        planned = self.assignment['trial_plan'][0]
        case = next(case for case in self.cases if case['record_id'] == planned['case_id'])
        configuration = self.candidate[planned['cohort'] + '_configuration']
        answer = evaluation.project_evaluation_binding(
            self.store, planned['trial_id'], configuration,
            fixture_digest=case['fixture_digest'], task_slice=case['task_slice'])
        self.assertEqual({'evaluation_candidate_digest': planned['configuration_digest'],
                          'evaluation_case_digest': content_digest(case)}, answer)
        for changed, fixture in [({**configuration, 'max_parallel': 2}, case['fixture_digest']),
                                 (configuration, 'f' * 64)]:
            with self.subTest(configuration=changed, fixture=fixture), self.assertRaises(HistoryError):
                evaluation.project_evaluation_binding(self.store, planned['trial_id'], changed,
                                                      fixture_digest=fixture, task_slice=case['task_slice'])
        self.assertEqual({'evaluation_candidate_digest': None, 'evaluation_case_digest': None},
                         evaluation.project_evaluation_binding(self.store, 'ordinary-result', configuration,
                             fixture_digest=case['fixture_digest'], task_slice=case['task_slice']))

    @requirements('S39A-2', why_not_scenario='Real project result admission with synthetic original custody; no socket or provider.')
    def test_project_result_owner_passes_evaluation_binding_to_original_outcome(self):
        from tests.test_project_host_result import ProjectHostResultTests
        fixture = ProjectHostResultTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        expected = {'evaluation_candidate_digest': 'a' * 64, 'evaluation_case_digest': 'b' * 64}
        with mock.patch.object(evaluation, 'project_evaluation_binding', return_value=expected) as bind:
            admitted = fixture.call()
        import json
        outcome = json.loads(fixture.fixture.store.record(admitted['admission']['outcome_record_id']).content)
        self.assertEqual(expected, {name: outcome[name] for name in expected})
        self.assertEqual(fixture.inputs.assignment['assignment_id'], bind.call_args.args[1])
        self.assertEqual(fixture.inputs.route['execution_configuration'], bind.call_args.args[2])

    @requirements('S39A-1', why_not_scenario='Project evaluation keeps the existing lifecycle producer attribution.')
    def test_evaluation_decision_keeps_lifecycle_provenance(self):
        self.test_evaluate_candidate_records_decision_in_project()
        self.assertEqual('lifecycle', self.store._connection.execute(
            "SELECT source FROM records WHERE record_type='promotion'").fetchone()[0])

    @requirements('S39A-1', 'S39A-3', why_not_scenario='Disposable migration rollback guard for every P1 record kind.')
    def test_rollback_refuses_each_p1_record(self):
        import json
        self.test_evaluate_candidate_records_decision_in_project()
        for activated in (False, True):
            for kind in ('evaluation_assignment', 'evaluation_trial', 'evidence_review', 'comparison', 'promotion'):
                with self.subTest(activated=activated, kind=kind), ExitStack() as cleanup:
                    from tests import helper_pins
                    enclosing = helper_pins._fixture_users.copy()
                    source = legacy.LearningStoreTests()
                    cleanup.callback(lambda case=source: self.assertTrue(case.doCleanups()))
                    source.setUp()
                    try:
                        if activated:
                            source._admit_reviewed_cases(source.project_a_id, self.cases)
                        target = project_store(source.state_root.parent / 'rollback-p1', source.project_a_id,
                                               source.state.digest_key())
                        try:
                            source.ledger._allow_schema_upgrade = target._allow_schema_upgrade = True
                            learning_migration.migrate_project(source.ledger, target, source.project_a_id,
                                                               now_ms=time.time_ns() // 1_000_000)
                            record = json.loads(stored(self.store, kind)[0])
                            fixture_record(target, record, 'evaluator', 600)
                            with self.assertRaisesRegex(learning_migration.MigrationError,
                                                        'migration_reconciliation_required'):
                                learning_migration.rollback_project(source.ledger, target, source.project_a_id)
                            self.assertTrue(source.ledger.learning_moved(source.project_a_id))
                            self.assertEqual(1, len(stored(target, kind)))
                        finally:
                            target.close()
                    finally:
                        source.tearDown()
                self.assertEqual(enclosing, helper_pins._fixture_users)

    @requirements('S39A-1', 'S39A-2', 'S39A-3', why_not_scenario='Past the real outcome cap, observing the actual request SQL plans.')
    def test_p1_calls_and_binding_ignore_outcomes_past_lifetime_cap(self):
        from codex_agents.learning_contracts import canonical_json
        from codex_agents.learning_cycle_core import MAX_OUTCOMES
        from tests.learning_support import verification_outcome
        outcome = verification_outcome('unrelated')
        with self.store._transaction():
            for index in range(MAX_OUTCOMES + 1):
                row = {**outcome, 'record_id': f'unrelated-{index}', 'run_id': f'unrelated-{index}'}
                self.store._append_locked(row, canonical_json(row), 'verifier', 3)
        statements = []
        self.store._connection.set_trace_callback(statements.append)
        try:
            self.assertTrue(self.call('assignment', **self.assignment_args())['stored'])
            plan = self.assignment['trial_plan'][0]
            case = next(c for c in self.cases if c['record_id'] == plan['case_id'])
            self.assertEqual(content_digest(case), evaluation.project_evaluation_binding(
                self.store, plan['trial_id'], self.candidate[plan['cohort'] + '_configuration'],
                fixture_digest=case['fixture_digest'], task_slice=case['task_slice'])['evaluation_case_digest'])
            import json
            trials = [self.call('trial', **self.trial_args(p))['record'] for p in self.assignment['trial_plan']]
            material = dict(schema_version=1, record_type='evidence_review',
                            subject_digests=sorted(content_digest(t) for t in trials),
                            accepted=True, observed_at_ms=500)
            review = {**material, 'record_id': 'evidence_review:' + content_digest(material)}
            fixture_record(self.store, review, 'verifier', 501)
            comparison = self.call('comparison', evaluation_assignment_digest=content_digest(self.assignment),
                independent_review_digest=content_digest(review), grader_calibration_digest=None,
                subjective_grading_required=False)['record']
            self.assertEqual('evaluated', self.call('evaluate', candidate_digest=self.candidate['candidate_digest'],
                comparison_digest=content_digest(comparison), observed_at_ms=600)['record']['action'])
            reviewed, _ = self.sealed_review_fixture(verification_outcome('after-cap'))
            self.assertTrue(self.call('review', subject_digests=[content_digest(reviewed)])['stored'])
            self.assertEqual(1, len(stored(self.store, 'promotion')))
            self.assertEqual('evaluated', json.loads(stored(self.store, 'promotion')[0])['action'])
        finally:
            self.store._connection.set_trace_callback(None)
        reads = [sql for sql in statements if sql.startswith('SELECT record_id,content,content_digest,source,source_sequence')]
        self.assertTrue(reads)
        for sql in reads:
            with self.subTest(sql=sql):
                self.assertIn('LIMIT', sql)
                plan = ' '.join(row[3] for row in self.store._connection.execute('EXPLAIN QUERY PLAN ' + sql))
                self.assertNotIn('SCAN records', plan)
                self.assertNotIn('SCAN project_learning_records', plan)
                self.assertNotIn('USE TEMP B-TREE', plan)

    @requirements('S39A-2', why_not_scenario='EXPLAIN of the actual ordinary-result query pins its record-type index.')
    def test_ordinary_result_binding_uses_assignment_index(self):
        statements = []
        self.store._connection.set_trace_callback(statements.append)
        evaluation.project_evaluation_binding(self.store, 'ordinary-result', {}, fixture_digest='a'*64,
                                               task_slice=self.cases[0]['task_slice'])
        self.store._connection.set_trace_callback(None)
        queries = [s for s in statements if s.startswith('SELECT content FROM records')]
        self.assertEqual(1, len(queries))
        for sql in queries:
            plan = ' '.join(r[3] for r in self.store._connection.execute('EXPLAIN QUERY PLAN ' + sql))
            self.assertIn('records_evaluation_digest', plan)
            self.assertNotIn('SCAN records', plan)

    def sealed_review_fixture(self, outcome, *, accepted=True):
        from codex_agents.learning_contracts import canonical_json, keyed_digest
        from codex_agents.project_qa_commit import QA_COLUMNS, _QA_DOMAIN
        from tests.test_project_learning_live import fixture_review
        qa = dict(schema_version=1, record_type='operational_qa', host_outcome_digest='a'*64,
                  verifier_host_outcome_digest='b'*64, evaluator_assignment_digest='c'*64,
                  evaluator_result_digest='d'*64, verifier_assignment_digest='e'*64,
                  verifier_result_digest='f'*64, deterministic_check_digests=['1'*64],
                  security_check_digests=['2'*64], deterministic_pass=accepted, security_pass=True,
                  required_criteria_total=1, required_criteria_passed=1, verifier_disagreement=False,
                  accepted=accepted, observed_at_ms=3)
        qa['record_id'] = 'operational_qa:' + content_digest(qa)
        outcome = {**outcome, 'evidence_digests': [content_digest(qa)]}
        fixture_record(self.store, outcome, 'verifier', 3)
        fixture_review(self.store, 1, qa)
        row = dict(self.store._connection.execute('SELECT * FROM project_operational_qa').fetchone())
        row.update(qa=qa, worker_outcome_digest=qa['host_outcome_digest'],
                   verifier_outcome_digest=qa['verifier_host_outcome_digest'],
                   outcome_record_id=outcome['record_id'], outcome_digest=content_digest(outcome))
        row['record_seal'] = keyed_digest(self.store._result_key, _QA_DOMAIN + canonical_json(
            {k: row[k] for k in QA_COLUMNS['project_operational_qa'] if k != 'record_seal'}))
        fields = QA_COLUMNS['project_operational_qa']
        with self.store._transaction():
            self.store._connection.execute('UPDATE project_operational_qa SET ' + ','.join(k+'=?' for k in fields),
                tuple(canonical_json(qa) if k == 'qa' else row[k] for k in fields))
        return outcome, qa

    @requirements('S39A-3', 'S39A-4', why_not_scenario='Rejection/tamper probes on sealed QA fixtures; no runner authority claim.')
    def test_review_rejects_rejected_bad_digest_and_bad_seal_operational_qa(self):
        from tests.learning_support import verification_outcome
        outcome, _ = self.sealed_review_fixture(verification_outcome('checked-review'), accepted=False)
        with self.subTest(rejected=True), self.assertRaises(HistoryError):
            self.call('review', subject_digests=[content_digest(outcome)])
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM project_operational_qa')
        outcome, _ = self.sealed_review_fixture(verification_outcome('checked-review-accepted'))
        for column in ('qa_digest', 'record_seal'):
            old = self.store._connection.execute('SELECT '+column+' FROM project_operational_qa').fetchone()[0]
            with self.store._transaction():
                self.store._connection.execute('UPDATE project_operational_qa SET '+column+'=?', ('0'*64,))
            with self.subTest(column=column), self.assertRaises(HistoryError):
                self.call('review', subject_digests=[content_digest(outcome)])
            with self.store._transaction():
                self.store._connection.execute('UPDATE project_operational_qa SET '+column+'=?', (old,))
        self.assertTrue(self.call('review', subject_digests=[content_digest(outcome)])['stored'])

    @requirements('S39A-4', why_not_scenario='CLI routing and refusal wording with a synthetic transport boundary.')
    def test_evaluate_cli_route_and_p1_refusal_text(self):
        args = SimpleNamespace(command='learning-evaluate-candidate', state_root=self.fixture.state_root,
            project_root=self.fixture.project_a, candidate_digest='a'*64, comparison_digest='b'*64, observed_at_ms=600)
        with mock.patch.object(cli, '_start_project_host'), mock.patch.object(cli, 'owner_learning_client',
                return_value={'stored': True, 'record': {'action': 'evaluated'}}) as send:
            self.assertTrue(cli._moved_learning_command(args)['ready'])
            self.assertEqual('evaluate', send.call_args.kwargs['action'])
        for reason in ('history_conflict', 'history_invalid_input', 'history_learning_capacity'):
            with self.subTest(reason=reason), mock.patch.object(cli, '_start_project_host'), \
                    mock.patch.object(cli, 'owner_learning_client', side_effect=HistoryError(reason)):
                answer = cli._moved_learning_command(args)
                self.assertEqual(reason, answer['reason_code'])
                self.assertIn('refused', answer['error'])
                self.assertNotIn('did not answer', answer['error'])

    @requirements('S39A-2', why_not_scenario='SQLite backup copy and reopen of original and copied stores, with missing and forged indexes.')
    def test_evaluation_indexes_survive_backup_and_are_rebuilt_on_reopen(self):
        import os
        import sqlite3
        from codex_agents.project_history import ProjectHistory
        target_dir = self.fixture.state_root.parent / 'evaluation-backup'
        target_dir.mkdir(mode=0o700)
        path = target_dir / 'history.sqlite3'
        backup = sqlite3.connect(path)
        try:
            self.store._connection.backup(backup)
        finally:
            backup.close()
        os.chmod(path, 0o600)
        for directory in (target_dir, self.store._directory):
            if directory == self.store._directory:
                self.store.close()
            connection = sqlite3.connect(directory / 'history.sqlite3')
            try:
                self.assertTrue(set(evaluation.EVALUATION_INDEXES) <= {
                    r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")})
                for name in evaluation.EVALUATION_INDEXES:
                    connection.execute('DROP INDEX ' + name)
                connection.commit()
            finally:
                connection.close()
            reopened = ProjectHistory(directory, self.project)
            try:
                self.assertTrue(set(evaluation.EVALUATION_INDEXES) <= {
                    r[0] for r in reopened._connection.execute("SELECT name FROM sqlite_master WHERE type='index'")})
                self.assertEqual(1, len(stored(reopened, 'candidate')))
            finally:
                reopened.close()
        forged = sqlite3.connect(path)
        try:
            forged.execute('DROP INDEX records_evaluation_digest')
            forged.execute('CREATE INDEX records_evaluation_digest ON records(project_id)')
            forged.commit()
        finally:
            forged.close()
        with self.assertRaisesRegex(HistoryError, 'history_incompatible'):
            ProjectHistory(target_dir, self.project)

    @requirements('S39A-3', why_not_scenario='Valid linked attested QA plus a sealed operational row pins exactly-one semantics.')
    def test_review_requires_exactly_one_checked_source(self):
        import hashlib
        from codex_agents.learning_contracts import canonical_json, keyed_digest, validate_qa_evidence
        from codex_agents.project_qa_commit import QA_COLUMNS, _QA_DOMAIN
        from tests.learning_support import verification_outcome
        outcome, qa = self.sealed_review_fixture(verification_outcome('ambiguous-review'))
        attestations = []
        for index in range(2):
            material = {k: v for k, v in qa.items() if k != 'record_id'}
            material.update(record_type='qa_evidence', evaluation_assignment_digest='3'*64,
                            trial_id=f'review-trial-{index}', case_digest='4'*64,
                            deterministic_checks=[{'check_id': 'deterministic', 'passed': True, 'evidence_digest': '5'*64}],
                            security_checks=[{'check_id': 'security', 'passed': True, 'evidence_digest': '6'*64}])
            for field in ('deterministic', 'security'):
                material[field+'_check_digests'] = [content_digest(c) for c in material[field+'_checks']]
            attested = validate_qa_evidence({**material, 'record_id': 'qa_evidence:' + content_digest(material)})
            fixture_record(self.store, attested, 'verifier', 3)
            attestations.append(attested)
            with self.store._transaction():
                self.store._connection.execute('INSERT INTO project_owner_attestations VALUES(?,?,?,?,?)',
                    (self.project, attested['record_id'], b'signature', hashlib.sha256(b'signature').hexdigest(), 3))
        outcome['evidence_digests'] = sorted([content_digest(qa), *(content_digest(a) for a in attestations)])
        with self.store._transaction():
            self.store._connection.execute('UPDATE records SET content=?,content_digest=? WHERE record_id=?',
                (canonical_json(outcome), content_digest(outcome), outcome['record_id']))
            row = dict(self.store._connection.execute('SELECT * FROM project_operational_qa').fetchone())
            row.update(qa=qa, outcome_digest=content_digest(outcome))
            seal = keyed_digest(self.store._result_key, _QA_DOMAIN + canonical_json(
                {k: row[k] for k in QA_COLUMNS['project_operational_qa'] if k != 'record_seal'}))
            self.store._connection.execute('UPDATE project_operational_qa SET outcome_digest=?,record_seal=?',
                (content_digest(outcome), seal))
        with self.assertRaises(HistoryError):
            self.call('review', subject_digests=[content_digest(outcome)])
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM project_operational_qa')
        with self.assertRaises(HistoryError):
            self.call('review', subject_digests=[content_digest(outcome)])
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM project_owner_attestations WHERE subject_record_id=?',
                (attestations[0]['record_id'],))
        with self.assertRaisesRegex(HistoryError, '^history_conflict$'):
            self.call('review', subject_digests=[content_digest(outcome)])
        self.assertEqual([], stored(self.store, 'evidence_review'))

    @requirements('CAND2-3', why_not_scenario='Identical synthetic QA graphs in disposable project and shared stores pin the ledger refusal rule without services or providers.')
    def test_two_linked_qa_with_only_one_attested_refuses_like_shared_ledger(self):
        import hashlib
        from codex_agents.learning_contracts import canonical_json, validate_qa_evidence
        from tests.learning_support import verification_outcome
        outcome, qa = self.sealed_review_fixture(verification_outcome('ledger-parity'))
        evidence = []
        for index in range(2):
            material = {k: v for k, v in qa.items() if k != 'record_id'}
            material.update(record_type='qa_evidence', evaluation_assignment_digest='3'*64,
                trial_id=f'parity-trial-{index}', case_digest='4'*64,
                deterministic_checks=[{'check_id': 'deterministic', 'passed': True, 'evidence_digest': '5'*64}],
                security_checks=[{'check_id': 'security', 'passed': True, 'evidence_digest': '6'*64}])
            for field in ('deterministic', 'security'):
                material[field+'_check_digests'] = [content_digest(c) for c in material[field+'_checks']]
            record = validate_qa_evidence({**material, 'record_id': 'qa_evidence:' + content_digest(material)})
            fixture_record(self.store, record, 'verifier', 3)
            evidence.append(record)
        outcome['evidence_digests'] = sorted(content_digest(record) for record in evidence)
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM project_operational_qa')
            self.store._connection.execute('UPDATE records SET content=?,content_digest=? WHERE record_id=?',
                (canonical_json(outcome), content_digest(outcome), outcome['record_id']))
            self.store._connection.execute('INSERT INTO project_owner_attestations VALUES(?,?,?,?,?)',
                (self.project, evidence[0]['record_id'], b'signature', hashlib.sha256(b'signature').hexdigest(), 3))
        # Synthetic owner rows isolate the shared rule: count all linked QA before checking attestation.
        ledger = self.fixture.ledger
        with ledger._connection:
            for sequence, record in enumerate([*evidence, outcome], 1):
                ledger._connection.execute(
                    'INSERT INTO records(project_id,record_id,record_type,source,source_sequence,observed_at_ms,'
                    'ingested_at_ms,expires_at_ms,content,content_digest,late,probe_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (self.project, record['record_id'], record['record_type'], 'verifier', sequence, 3,
                     3, None, canonical_json(record), content_digest(record), 0, None))
            ledger._connection.execute('INSERT INTO owner_attestations VALUES(?,?,?,?)',
                (self.project, evidence[0]['record_id'], b'signature', 3))
        before = (self.store._connection.total_changes, ledger._connection.total_changes)
        with self.assertRaisesRegex(LedgerError, 'evidence review subject lacks attested QA'):
            ledger.commit_evidence_review(self.project, subject_digests=[content_digest(outcome)], now_ms=500)
        with self.assertRaisesRegex(HistoryError, 'history_conflict'):
            self.call('review', subject_digests=[content_digest(outcome)])
        self.assertEqual(before, (self.store._connection.total_changes, ledger._connection.total_changes))
        self.assertEqual([], stored(self.store, 'evidence_review'))

    @requirements('CAND2-3', why_not_scenario='A sole linked QA record and owner attestation in a disposable project store exercise the positive ledger-parity case without operational QA or services.')
    def test_one_linked_qa_with_its_attestation_is_accepted_on_project_store(self):
        import hashlib
        import json
        from codex_agents.learning_contracts import canonical_json, validate_qa_evidence
        from tests.learning_support import verification_outcome
        outcome, qa = self.sealed_review_fixture(verification_outcome('single-attested-qa'))
        material = {k: v for k, v in qa.items() if k != 'record_id'}
        material.update(record_type='qa_evidence', evaluation_assignment_digest='3'*64,
            trial_id='single-qa-trial', case_digest='4'*64,
            deterministic_checks=[{'check_id': 'deterministic', 'passed': True, 'evidence_digest': '5'*64}],
            security_checks=[{'check_id': 'security', 'passed': True, 'evidence_digest': '6'*64}])
        for field in ('deterministic', 'security'):
            material[field+'_check_digests'] = [content_digest(c) for c in material[field+'_checks']]
        evidence = validate_qa_evidence({**material, 'record_id': 'qa_evidence:' + content_digest(material)})
        fixture_record(self.store, evidence, 'verifier', 3)
        outcome['evidence_digests'] = [content_digest(evidence)]
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM project_operational_qa')
            self.store._connection.execute('UPDATE records SET content=?,content_digest=? WHERE record_id=?',
                (canonical_json(outcome), content_digest(outcome), outcome['record_id']))
            self.store._connection.execute('INSERT INTO project_owner_attestations VALUES(?,?,?,?,?)',
                (self.project, evidence['record_id'], b'signature', hashlib.sha256(b'signature').hexdigest(), 3))
        answer = self.call('review', subject_digests=[content_digest(outcome)])
        self.assertTrue(answer['stored'])
        self.assertTrue(answer['record']['accepted'])
        self.assertEqual([content_digest(outcome)], answer['record']['subject_digests'])
        self.assertEqual([answer['record']], [json.loads(record) for record in stored(self.store, 'evidence_review')])
        self.assertFalse(self.call('review', subject_digests=[content_digest(outcome)])['stored'])
