"""P1 owner workflows on disposable project stores; no provider executions."""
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
        self.fixture = legacy.LearningStoreTests()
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
        from tests.test_project_learning_live import fixture_review
        fixture_record(self.store, self.assignment, 'evaluator', 2)
        trial = self.call('trial', **self.trial_args(self.assignment['trial_plan'][0]))['record']
        arguments = {'subject_digests': [content_digest(trial)]}
        with self.assertRaises(HistoryError):
            self.call('review', **arguments)
        fixture_review(self.store, 1, {'accepted': True})
        with self.store._transaction():
            self.store._connection.execute('UPDATE project_operational_qa SET outcome_digest=?',
                                           (trial['outcome_digest'],))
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
