"""S39b: disposable project-owner replay; fixtures do not assert runner custody."""
from contextlib import ExitStack
import json
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tests import support  # noqa: F401
from test_framework import requirements
from tests import test_s39a_project_evaluation as p1_tests
from tests.test_project_learning_live import fixture_record, project_store, stored
from tests.learning_support import sign_owner_grant, trial_outcome, verification_outcome
from codex_agents import learning_migration, project_learning_owner
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_contracts import canonical_json, content_digest, route_identity
from codex_agents.learning_engine import CandidateLifecycle, OwnerGrantAuthority
from tests.test_bridge import cli

WHY = 'Disposable project owner and signed grants; replay only, no provider execution.'


class ProjectLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.p1 = p1_tests.ProjectEvaluationTests()
        self.p1.setUp()
        self.addCleanup(self.p1.doCleanups)
        self.store, self.candidate = self.p1.store, self.p1.candidate
        self.p1.test_evaluate_candidate_records_decision_in_project()
        self.comparison = json.loads(stored(self.store, 'comparison')[0])
        self.authority = OwnerGrantAuthority.for_state(self.p1.fixture.state)
        self.case = {**self.p1.cases[0], 'record_id': 'canary-case', 'corpus_state': 'canary'}
        fixture_record(self.store, self.case, 'evaluator', 601)
        self.bounds = [content_digest(self.case)]
        # Synthetic custody for the existing replay fixtures. Production custody
        # is exercised separately by ProductionBillingTests with real stores.
        self.billing = mock.patch.object(project_learning_owner, '_canary_billing_route',
            side_effect=lambda history, outcome: (
                None if outcome['record_id'].endswith('-None') else
                'paid' if outcome['record_id'].endswith('-1') else 'subscription'))
        self.billing.start()
        self.addCleanup(self.billing.stop)
        for cost in (0, 1, None):
            self.paired(cost, champion_only=True)

    def call(self, action, now_ms=700, **arguments):
        return project_learning_owner.project_lifecycle(
            self.store, action, {'candidate_digest': self.candidate['candidate_digest'], **arguments},
            authority=self.authority, now_ms=now_ms)

    def grant(self, kind, evidence):
        return sign_owner_grant(self.authority, self.p1.fixture.owner_private_key,
            digest_key=self.store._result_key, kind=kind, project_id=self.store.project_id,
            candidate_digest_value=self.candidate['candidate_digest'], champion_digest=self.candidate['base_digest'],
            review_digest=evidence, bounds_digest=content_digest(self.bounds),
            issued_at_ms=650 if kind == 'canary' else 850, expires_at_ms=2000, nonce=kind.encode().ljust(32, b'x'))

    def start(self):
        digest = content_digest(self.comparison)
        return self.call('start_canary', comparison_digest=digest, case_digests=self.bounds,
                         grant=self.grant('canary', digest))

    def paired(self, cost=0, *, champion_only=False):
        outcomes = []
        # Synthetic sealed operational QA from the P1 fixture, one distinct row per outcome.
        for cohort in (('champion',) if champion_only else ('champion', 'candidate')):
            outcome = trial_outcome(self.case, cohort, self.candidate)
            if not getattr(self, 'production_usage', False):
                outcome['usage']['cost_microunits'] = cost
                outcome['usage_sources']['cost_microunits'] = dict(
                    source='unavailable' if cost is None else 'host_observed', coverage='end_to_end_complete')
            from codex_agents.learning_contracts import keyed_digest
            from codex_agents.project_qa_commit import QA_COLUMNS, _QA_DOMAIN
            from tests.test_project_learning_live import fixture_review
            index = len(outcomes) + 1 + (10 if cost is None else 100 * cost)
            index += 1000 if getattr(self, 'production_usage', False) else 0
            outcome['record_id'] += f'-{cost}'
            previous = self.store._connection.execute('SELECT content FROM records WHERE project_id=? AND record_id=?',
                (self.store.project_id, outcome['record_id'])).fetchone()
            if previous is not None:
                outcomes.append(json.loads(previous[0]))
                continue
            qa = dict(schema_version=1, record_type='operational_qa',
                host_outcome_digest=f'{index+10000:064x}', verifier_host_outcome_digest=f'{index+20000:064x}',
                evaluator_assignment_digest='c'*64, evaluator_result_digest='d'*64,
                verifier_assignment_digest='e'*64, verifier_result_digest='f'*64,
                deterministic_check_digests=['1'*64], security_check_digests=['2'*64],
                deterministic_pass=True, security_pass=True, required_criteria_total=1,
                required_criteria_passed=1, verifier_disagreement=False, accepted=True, observed_at_ms=3)
            qa['record_id'] = 'operational_qa:' + content_digest(qa)
            outcome['evidence_digests'] = [content_digest(qa)]
            fixture_record(self.store, outcome, 'verifier', 750)
            fixture_review(self.store, index, qa)
            row = dict(self.store._connection.execute(
                'SELECT * FROM project_operational_qa WHERE outcome_record_id=?', (f'qa-outcome-{index}',)).fetchone())
            row.update(qa=qa, outcome_record_id=outcome['record_id'], outcome_digest=content_digest(outcome))
            row['record_seal'] = keyed_digest(self.store._result_key, _QA_DOMAIN + canonical_json(
                {k: row[k] for k in QA_COLUMNS['project_operational_qa'] if k != 'record_seal'}))
            with self.store._transaction():
                self.store._connection.execute(
                    'UPDATE project_operational_qa SET outcome_record_id=?,outcome_digest=?,record_seal=? '
                    'WHERE worker_outcome_digest=?',
                    (row['outcome_record_id'], row['outcome_digest'], row['record_seal'], row['worker_outcome_digest']))
            outcomes.append(outcome)
        if champion_only:
            return
        review = self.p1.call('review', subject_digests=sorted(content_digest(o) for o in outcomes))['record']
        return dict(comparison_digest=content_digest(self.comparison),
                    independent_review_digest=content_digest(review), observed_at_ms=800,
                    case_results=[dict(case_digest=self.bounds[0],
                        champion_outcome_digest=content_digest(outcomes[0]),
                        candidate_outcome_digest=content_digest(outcomes[1]))])

    def promote(self):
        self.start()
        completed = self.call('complete_canary', **self.paired())
        report = json.loads(stored(self.store, 'canary_report')[0])
        digest = content_digest(report)
        promoted = self.call('promote', now_ms=900, canary_report_digest=digest,
                             grant=self.grant('promotion', digest))
        return completed, promoted

    def lifecycle(self):
        return CandidateLifecycle.restore(candidate=self.candidate, champion_digest=self.candidate['base_digest'],
            project_id=self.store.project_id, authority=self.authority, digest_key=self.store._result_key,
            promotions=[json.loads(raw) for raw in stored(self.store, 'promotion')])

    @requirements('S39B-1', why_not_scenario=WHY)
    def test_canary_and_promotion_record_in_project_shared_refuses(self):
        completed, promoted = self.promote()
        self.assertEqual('canary_passed', completed['record']['action'])
        self.assertEqual('promoted', promoted['record']['action'])
        self.assertEqual(self.candidate['candidate_digest'], self.lifecycle().resolve_digest(''))
        self.assertEqual(2, len(stored(self.store, 'owner_grant')))
        self.p1.assert_shared_refuses(promoted['record'])
        for kind in ('canary_report', 'owner_grant'):
            self.p1.assert_shared_refuses(json.loads(stored(self.store, kind)[0]))

    @requirements('S39B-2', why_not_scenario=WHY)
    def test_paid_or_unknown_canary_refused_plainly_without_writes(self):
        self.start()
        for cost in (1, None):
            arguments = self.paired(cost)
            before = self.store._connection.total_changes
            with self.assertRaisesRegex(HistoryError, 'canary never spends paid usage'):
                self.call('complete_canary', **arguments)
            self.assertEqual(before, self.store._connection.total_changes)
            self.assertEqual([], stored(self.store, 'canary_report'))

    @requirements('S39B-3', why_not_scenario=WHY)
    def test_rollback_restores_previous_promoted_configuration(self):
        self.promote()
        answer = self.call('rollback', now_ms=1000, evidence_digest=content_digest(self.comparison), observed_at_ms=1000)
        self.assertEqual('reverted', answer['record']['action'])
        self.assertEqual(self.candidate['base_digest'], self.lifecycle().resolve_digest(''))
        self.p1.assert_shared_refuses(answer['record'])
        with self.assertRaises(HistoryError):
            self.call('rollback', evidence_digest=content_digest(self.comparison), observed_at_ms=1001)

    @requirements('S39B-4', why_not_scenario=WHY)
    def test_drift_reads_indexed_evidence_past_lifetime_cap_and_fails_back(self):
        self.promote()
        from codex_agents.learning_cycle_core import MAX_OUTCOMES
        with self.store._transaction():
            for index in range(MAX_OUTCOMES + 1):
                record = verification_outcome(f'unrelated-{index}')
                self.store._append_locked(record, canonical_json(record), 'verifier', 950)
        drift = {**self.comparison, 'decision': 'reject', 'reasons': ['case_quality_regression']}
        drift.pop('record_id')
        drift['record_id'] = 'comparison:' + content_digest(drift)
        fixture_record(self.store, drift, 'evaluator', 951)
        sql = []
        self.store._connection.set_trace_callback(sql.append)
        try:
            answer = self.call('drift', now_ms=1000, comparison_digest=content_digest(drift), observed_at_ms=1000)
        finally:
            self.store._connection.set_trace_callback(None)
        self.assertEqual('drift_detected', answer['record']['action'])
        self.assertEqual(self.candidate['base_digest'], self.lifecycle().resolve_digest(''))
        self.p1.assert_shared_refuses(answer['record'])
        reads = [s for s in sql if s.startswith('SELECT record_id,content,content_digest,source,source_sequence')]
        self.assertTrue(reads)
        for statement in reads:
            plan = ' '.join(str(tuple(r)) for r in self.store._connection.execute('EXPLAIN QUERY PLAN '+statement))
            self.assertNotIn('SCAN ', plan)
            self.assertNotIn('TEMP B-TREE', plan)
            self.assertIn('LIMIT ', statement)

    @requirements('S39B-5', why_not_scenario=WHY)
    def test_migration_rollback_protects_each_p2_type(self):
        self.promote()
        for kind in ('canary_report', 'owner_grant', 'promotion'):
            for imported in (False, True):
                with self.subTest(kind=kind, imported=imported), ExitStack() as cleanup:
                    from tests.test_learning_store import LearningStoreTests
                    from tests import helper_pins
                    enclosing = helper_pins._fixture_users.copy()
                    source = LearningStoreTests()
                    cleanup.callback(lambda case=source: self.assertTrue(case.doCleanups()))
                    source.setUp()
                    try:
                        if imported:
                            source._admit_reviewed_cases(source.project_a_id, self.p1.cases)
                        target = project_store(source.state_root.parent/'p2-rollback', source.project_a_id,
                                               source.state.digest_key())
                        try:
                            source.ledger._allow_schema_upgrade = target._allow_schema_upgrade = True
                            learning_migration.migrate_project(source.ledger, target, source.project_a_id, now_ms=time.time_ns() // 1_000_000)
                            record = json.loads(stored(self.store, kind)[0])
                            fixture_record(target, record, 'lifecycle', 1001)
                            with self.assertRaisesRegex(learning_migration.MigrationError, 'migration_reconciliation_required'):
                                learning_migration.rollback_project(source.ledger, target, source.project_a_id)
                            self.assertEqual(1, len(stored(target, kind)))
                        finally:
                            target.close()
                    finally:
                        source.tearDown()
                self.assertEqual(enclosing, helper_pins._fixture_users)

    @requirements('S39B-1', 'S39B-6', why_not_scenario=WHY)
    def test_grant_must_postdate_durable_evidence_not_just_its_claimed_time(self):
        with self.store._transaction():
            self.store._connection.execute('UPDATE records SET ingested_at_ms=680 WHERE record_type=?', ('comparison',))
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError):
            self.start()
        self.assertEqual(before, self.store._connection.total_changes)

    @requirements('S39B-1', 'S39B-6', why_not_scenario=WHY)
    def test_missing_authority_and_failed_atomic_commit_cannot_activate_canary(self):
        digest = content_digest(self.comparison)
        arguments = dict(candidate_digest=self.candidate['candidate_digest'], comparison_digest=digest,
                         case_digests=self.bounds, grant=self.grant('canary', digest))
        with self.assertRaisesRegex(HistoryError, 'history_not_authorized'):
            project_learning_owner.project_lifecycle(self.store, 'start_canary', arguments, now_ms=700)
        original = self.store._append_locked
        def fail_transition(record, *args):
            if record['record_type'] == 'promotion':
                raise HistoryError('history_unavailable')
            return original(record, *args)
        with mock.patch.object(self.store, '_append_locked', side_effect=fail_transition):
            with self.assertRaises(HistoryError):
                self.start()
        self.assertEqual([], stored(self.store, 'owner_grant'))
        self.assertEqual('evaluated', self.lifecycle().status)
        self.assertTrue(self.start()['stored'])
        self.assertFalse(self.start()['stored'])

    @requirements('S39B-2', 'S39B-6', why_not_scenario=WHY)
    def test_canary_requires_checked_qa_and_complete_review(self):
        self.start()
        arguments = self.paired()
        with self.store._transaction():
            self.store._connection.execute("UPDATE project_operational_qa SET record_seal=?", ('0'*64,))
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError):
            self.call('complete_canary', **arguments)
        self.assertEqual(before, self.store._connection.total_changes)
        self.assertEqual([], stored(self.store, 'canary_report'))

    @requirements('S39B-6', why_not_scenario=WHY)
    def test_wire_requires_exact_authorized_grant_and_emits_promotion_reply(self):
        from dataclasses import replace
        from codex_agents.history_api import HistoryClient
        from codex_agents.history_service import HistoryService
        from tests.test_history_api import fixture_authorizer, FIXTURE_CONTEXT
        digest = content_digest(self.comparison)
        grant = self.grant('canary', digest)
        arguments = dict(candidate_digest=self.candidate['candidate_digest'], comparison_digest=digest,
                         case_digests=self.bounds, grant=grant)
        grant_proof = [None]
        def authorize(request, context):
            answer = fixture_authorizer(request, context)
            return None if answer is None else replace(answer, learning_grant_digest=grant_proof[0])
        service = HistoryService(self.store.project_id, 'a'*64, lambda: self.store,
                                 authorizer=authorize, clock_ms=lambda: 700, close_history=False)
        self.addCleanup(service.close)
        client = HistoryClient(self.p1.fixture.state_root/'unused.sock', self.store.project_id, 'a'*64, timeout=1)
        with mock.patch('codex_agents.history_api.exchange_frame',
                side_effect=lambda endpoint, raw, **kw: service.handle(raw, FIXTURE_CONTEXT)):
            with self.assertRaisesRegex(HistoryError, 'history_not_authorized'):
                client.learning_evaluation('start_canary', arguments)
            grant_proof[0] = 'f'*64
            with self.assertRaisesRegex(HistoryError, 'history_not_authorized'):
                client.learning_evaluation('start_canary', arguments)
            grant_proof[0] = content_digest(grant)
            answer = client.learning_evaluation('start_canary', arguments)
        self.assertTrue(answer['stored'])
        self.assertEqual('canary_started', answer['record']['action'])

    @requirements('S39B-1', 'S39B-6', why_not_scenario=WHY)
    def test_native_adapter_and_collector_verify_exact_project_grant(self):
        import base64
        from codex_agents.learning_store import CollectorServer, COLLECTOR_PROTOCOL_VERSION
        from codex_agents.service_host import ProjectServiceHost
        from codex_agents.history_api import (decode_history_request, encode_history_request,
                                             HistoryRequest, HISTORY_PROTOCOL_VERSION)
        from codex_agents.hosts import OWNER_CLIENT
        grant = self.grant('canary', content_digest(self.comparison))
        server = object.__new__(CollectorServer)
        server.ledger = self.p1.fixture.ledger
        request = dict(protocol=COLLECTOR_PROTOCOL_VERSION, op='verify_owner_record',
                       project_root=str(self.p1.fixture.project_a), record=grant, signature_b64=grant['signature_b64'])
        self.assertTrue(server._dispatch(request)['valid'])
        self.assertFalse(server._dispatch({**request, 'project_root': str(self.p1.fixture.project_b)})['valid'])
        self.assertFalse(server._dispatch({**request, 'signature_b64': base64.b64encode(b'fake').decode()})['valid'])
        payload = dict(action='start_canary', arguments=dict(candidate_digest=self.candidate['candidate_digest'],
            comparison_digest=content_digest(self.comparison), case_digests=self.bounds, grant=grant))
        # Exact request identity as used by HistoryClient.
        import hashlib
        wire = decode_history_request(encode_history_request(HistoryRequest(HISTORY_PROTOCOL_VERSION, 'history.learning_evaluation',
            hashlib.sha256(canonical_json(payload)).hexdigest(), self.store.project_id, 'a'*64, payload)))
        entry = SimpleNamespace(kind='project', enrolled=SimpleNamespace(role='host', host_client=OWNER_CLIENT))
        host = object.__new__(ProjectServiceHost)
        host._frontend = SimpleNamespace(context=lambda token: entry)
        host._state = self.p1.fixture.state
        host._project_root = self.p1.fixture.project_a
        for valid in (False, True):
            with mock.patch('codex_agents.service_host.CollectorClient') as collector:
                collector.return_value.verify_owner_record.return_value = valid
                authorized = host._authorize_history(wire, object())
            if valid:
                self.assertEqual(content_digest(grant), authorized.learning_grant_digest)
            else:
                self.assertIsNone(authorized)

    @requirements('S39B-6', why_not_scenario=WHY)
    def test_request_capacity_releases_and_refuses_without_writes(self):
        digest = content_digest(self.comparison)
        before = self.store._connection.total_changes
        with mock.patch.object(project_learning_owner, 'MAX_CASES', 0):
            with self.assertRaises(HistoryError):
                self.start()
        from codex_agents import learning_cycle_core
        with mock.patch.object(learning_cycle_core, 'MAX_SNAPSHOT_BYTES', 1):
            with self.assertRaisesRegex(HistoryError, 'history_learning_capacity'):
                self.start()
        self.assertEqual(before, self.store._connection.total_changes)
        self.assertTrue(self.start()['stored'])
        self.assertEqual(digest, self.lifecycle().audit[-1]['evidence_digest'])

    @requirements('S39B-2', 'S39B-6', why_not_scenario=WHY)
    def test_cli_failed_canary_is_not_ready_and_paid_reason_is_plain(self):
        args = SimpleNamespace(command='learning-complete-canary', state_root=self.p1.fixture.state_root,
            project_root=self.p1.fixture.project_a, candidate_digest=self.candidate['candidate_digest'],
            comparison_digest='a'*64, independent_review_digest='b'*64, case_results='[]', observed_at_ms=800)
        with mock.patch.object(cli, '_start_project_host'), mock.patch.object(cli, '_json_input', return_value=[]):
            with mock.patch.object(cli, 'owner_learning_client', return_value={
                    'stored': True, 'record': {'action': 'canary_failed'}}):
                self.assertFalse(cli._moved_learning_command(args)['ready'])
            with mock.patch.object(cli, 'owner_learning_client', side_effect=HistoryError('history_canary_paid_usage')):
                answer = cli._moved_learning_command(args)
            self.assertFalse(answer['ready'])
            self.assertIn('canary never spends paid usage', answer['error'])

    @requirements('S39B-1', 'S39B-6', why_not_scenario=WHY)
    def test_promotion_refuses_canary_outcome_invalidated_after_report(self):
        from codex_agents.learning_engine import build_feedback
        self.start()
        self.call('complete_canary', **self.paired())
        report = json.loads(stored(self.store, 'canary_report')[0])
        outcome = json.loads(self.store._connection.execute(
            'SELECT content FROM records WHERE content_digest=?',
            (report['case_outcomes'][0]['candidate_outcome_digest'],)).fetchone()[0])
        feedback = build_feedback(digest_key=self.store._result_key, run_id=outcome['run_id'],
                                 label='rejected', reason_code='incorrect', observed_at_ms=850)
        fixture_record(self.store, feedback, 'owner', 850)
        digest = content_digest(report)
        grant = self.grant('promotion', digest)
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError):
            self.call('promote', now_ms=900, canary_report_digest=digest, grant=grant)
        self.assertEqual(before, self.store._connection.total_changes)
        self.assertEqual('canary_passed', self.lifecycle().status)

    @requirements('S39B-1', 'S39B-6', why_not_scenario=WHY)
    def test_promotion_refuses_missing_or_unchecked_canary_evidence(self):
        self.start()
        self.call('complete_canary', **self.paired())
        report = json.loads(stored(self.store, 'canary_report')[0])
        digest = content_digest(report)
        grant = self.grant('promotion', digest)
        outcome_digest = report['case_outcomes'][0]['candidate_outcome_digest']
        for missing in (True, False):
            with self.subTest(missing=missing):
                with self.store._transaction():
                    if missing:
                        self.store._connection.execute('UPDATE records SET record_type=? WHERE content_digest=?',
                                                       ('event', outcome_digest))
                    else:
                        self.store._connection.execute('UPDATE project_operational_qa SET record_seal=?', ('0'*64,))
                before = self.store._connection.total_changes
                with self.assertRaises(HistoryError):
                    self.call('promote', now_ms=900, canary_report_digest=digest, grant=grant)
                self.assertEqual(before, self.store._connection.total_changes)
                if missing:
                    with self.store._transaction():
                        self.store._connection.execute('UPDATE records SET record_type=? WHERE content_digest=?',
                                                       ('outcome', outcome_digest))
        self.assertEqual('canary_passed', self.lifecycle().status)

    @requirements('S39B-2', why_not_scenario=WHY)
    def test_production_shaped_canary_passes_without_recorded_cost(self):
        from codex_agents.learning_engine import build_outcome
        from codex_agents.learning_adapters import empty_usage
        from tests.learning_support import assignment, result
        original = trial_outcome

        def production_outcome(case, cohort, candidate):
            shape = original(case, cohort, candidate)
            assigned = assignment()
            assigned.update({k: shape[k] for k in ('model', 'effort', 'role')})
            assigned['assignment_id'] = shape['record_id']
            body = result()
            body['assignment_id'] = assigned['assignment_id']
            return build_outcome(assignment=assigned, result=body, digest_key=self.store._result_key,
                run_id=shape['run_id'], task_slice=shape['task_slice'], fixture_digest=shape['fixture_digest'],
                **{k: shape[k] for k in ('topology', 'max_parallel', 'verification_required', 'verifier_digest',
                    'bounds_digest', 'package_digest', 'policy_digest', 'agent_digest', 'skill_digests',
                    'prompt_digest', 'client_digest', 'evaluation_candidate_digest', 'evaluation_case_digest')},
                deterministic_pass=True, security_pass=True, quality_score=1.0, repairs=0, repair_reason_codes=[],
                delegation_overhead_tokens=0, no_progress_events=0, terminal_failure=False,
                verifier_disagreement=False, accepted=True, coverage='end_to_end_complete',
                workflow_usage={**empty_usage(),
                    'input_tokens': 100, 'cached_tokens': 0, 'output_tokens': 50}, observed_at_ms=750)

        # Synthetic native custody is separate from the real outcome producer.
        # No numeric cost value is assigned in this path.
        with mock.patch(__name__ + '.trial_outcome', side_effect=production_outcome), \
                mock.patch.object(project_learning_owner, '_canary_billing_route', return_value='subscription', create=True):
            self.production_usage = True
            self.paired(champion_only=True)
            self.start()
            answer = self.call('complete_canary', **self.paired())
        self.assertEqual('canary_passed', answer['record']['action'])
        outcomes = [json.loads(raw) for raw in stored(self.store, 'outcome')]
        self.assertTrue(any(o['usage']['cost_microunits'] is None for o in outcomes))

    @requirements('S39B-2', why_not_scenario=WHY)
    def test_zero_cost_without_subscription_proof_refuses_every_coverage(self):
        from codex_agents.contracts import ContractError
        from codex_agents.learning_engine import require_free_canary_outcome
        for coverage in ('partial', 'handshake_only', 'conflicting', 'unknown', 'end_to_end_complete', None):
            with self.subTest(coverage=coverage):
                outcome = trial_outcome(self.case, 'candidate', self.candidate)
                outcome['usage']['cost_microunits'] = 0
                if coverage is None:
                    outcome.pop('usage_sources')
                else:
                    outcome['usage_sources']['cost_microunits'] = dict(source='host_observed', coverage=coverage)
                with self.assertRaisesRegex(ContractError, 'canary never spends paid usage'):
                    require_free_canary_outcome(outcome)

    @requirements('S39B-1', why_not_scenario=WHY)
    def test_candidate_outcome_before_canary_start_is_refused_without_writes(self):
        arguments = self.paired()
        self.start()
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError):
            self.call('complete_canary', **arguments)
        self.assertEqual(before, self.store._connection.total_changes)

    @requirements('S39B-1', why_not_scenario=WHY)
    def test_comparison_trial_outcome_reuse_is_refused_independently_of_order(self):
        self.start()
        arguments = self.paired()
        trial = json.loads(stored(self.store, 'evaluation_trial')[0])
        trial['outcome_digest'] = arguments['case_results'][0]['candidate_outcome_digest']
        trial.pop('record_id')
        trial['record_id'] = 'trial:' + content_digest(trial)
        # A later evaluation ingestion must not permit the same outcome to
        # count again as canary evidence, even though its sequence is later.
        fixture_record(self.store, trial, 'evaluator', 790)
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError):
            self.call('complete_canary', **arguments)
        self.assertEqual(before, self.store._connection.total_changes)

    @requirements('S39B-1', 'S39B-6', why_not_scenario=WHY)
    def test_completion_returns_report_for_promotion_grant_on_repeat_and_wire(self):
        from codex_agents.history_api import HistoryRequest, encode_history_request, decode_history_request, _validate_result
        self.start()
        arguments = self.paired()
        answer = self.call('complete_canary', **arguments)
        self.assertEqual(answer['record']['evidence_digest'], content_digest(answer['canary_report']))
        self.assertEqual(answer['canary_report'], self.call('complete_canary', **arguments)['canary_report'])
        payload = dict(action='complete_canary', arguments=dict(
            candidate_digest=self.candidate['candidate_digest'], **arguments))
        request = decode_history_request(encode_history_request(HistoryRequest(1, 'history.learning_evaluation',
            content_digest(payload), self.store.project_id, 'a'*64, payload)))
        _validate_result(request, answer)
        for bad in ({'stored': True, 'record': answer['record']},
                    {**answer, 'canary_report': self.comparison},
                    {**answer, 'record': {**answer['record'], 'evidence_digest': '0'*64}}):
            with self.subTest(bad=bad), self.assertRaises(HistoryError):
                _validate_result(request, bad)
        args = SimpleNamespace(command='learning-complete-canary', state_root=self.p1.fixture.state_root,
            project_root=self.p1.fixture.project_a, candidate_digest=self.candidate['candidate_digest'], **arguments)
        with mock.patch.object(cli, '_start_project_host'), mock.patch.object(cli, '_json_input', return_value=arguments['case_results']), \
                mock.patch.object(cli, 'owner_learning_client', return_value=answer):
            self.assertEqual(answer['canary_report'], cli._moved_learning_command(args)['canary_report'])

    @requirements('S39B-6', why_not_scenario=WHY)
    def test_cli_routes_all_p2_commands(self):
        for command, action in [('learning-start-canary', 'start_canary'),
                                ('learning-complete-canary', 'complete_canary'),
                                ('learning-promote', 'promote'), ('learning-rollback', 'rollback'),
                                ('learning-record-drift', 'drift')]:
            with self.subTest(command=command):
                self.assertIn(command, cli._MOVED_LEARNING_COMMANDS)
                args = SimpleNamespace(command=command, state_root=self.p1.fixture.state_root,
                    project_root=self.p1.fixture.project_a, candidate_digest=self.candidate['candidate_digest'],
                    comparison_digest='a'*64, canary_report_digest='b'*64, evidence_digest='c'*64,
                    independent_review_digest='d'*64, case_digests='[]', case_results='[]', grant='{}', observed_at_ms=800)
                with mock.patch.object(cli, '_start_project_host'), mock.patch.object(cli, '_json_input', return_value=[]), \
                        mock.patch.object(cli, '_bounded_json_input', return_value={}), \
                        mock.patch.object(cli, 'owner_learning_client', return_value={'stored': True, 'record': {}}) as send:
                    self.assertTrue(cli._moved_learning_command(args)['ready'])
                self.assertEqual('evaluation', send.call_args.args[2])
                self.assertEqual(action, send.call_args.kwargs['action'])


class ProductionBillingTests(unittest.TestCase):
    @requirements('S39B-2', why_not_scenario=WHY)
    def test_original_subscription_admission_proves_production_outcome_without_cost(self):
        from tests.test_b2_service_outcome import B2Fixture
        from codex_agents.learning_engine import require_free_canary_outcome
        fixture = B2Fixture(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.primary_record()
        outcome = json.loads(stored(fixture.store, 'outcome')[0])
        self.assertIsNone(outcome['usage']['cost_microunits'])
        route = project_learning_owner._canary_billing_route(fixture.store, outcome)
        self.assertEqual('subscription', route)
        require_free_canary_outcome(outcome, billing_route=route)
        # No original admission, an altered run, and a missing proof are unknown.
        with mock.patch.object(fixture.store, '_execution_provenance', side_effect=HistoryError('history_conflict')):
            self.assertIsNone(project_learning_owner._canary_billing_route(fixture.store, outcome))
        changed = {**outcome, 'run_id': 'another-run'}
        self.assertIsNone(project_learning_owner._canary_billing_route(fixture.store, changed))

    @requirements('S39B-2', why_not_scenario=WHY)
    def test_corrupt_subscription_consumption_is_unknown(self):
        from tests.test_b2_service_outcome import B2Fixture
        fixture = B2Fixture(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.primary_record()
        outcome = json.loads(stored(fixture.store, 'outcome')[0])
        fixture.store._connection.execute('UPDATE project_execution_consumptions SET grant=?', (b'{}',))
        self.assertIsNone(project_learning_owner._canary_billing_route(fixture.store, outcome))

    @requirements('S39B-2', why_not_scenario=WHY)
    def test_checked_production_qa_resolves_original_subscription_without_cost(self):
        from tests.test_project_qa_commit import ProjectQACommitTests
        from codex_agents.learning_engine import require_free_canary_outcome
        fixture = ProjectQACommitTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        committed = fixture.commit()
        outcome = json.loads(fixture.store.record(committed['outcome_record_id']).content)
        self.assertTrue(committed['accepted'])
        self.assertIsNone(outcome['usage']['cost_microunits'])
        route = project_learning_owner._canary_billing_route(fixture.store, outcome)
        self.assertEqual('subscription', route)
        require_free_canary_outcome(outcome, billing_route=route)
        fixture.store._connection.execute("UPDATE project_operational_qa SET record_seal=?", ('0'*64,))
        self.assertIsNone(project_learning_owner._canary_billing_route(fixture.store, outcome))

    @requirements('S39B-2', why_not_scenario=WHY)
    def test_paid_credits_and_unknown_routes_refuse_even_with_complete_zero_cost(self):
        from codex_agents.contracts import ContractError
        from codex_agents.learning_engine import require_free_canary_outcome
        outcome = verification_outcome()
        outcome['usage']['cost_microunits'] = 0
        outcome['usage_sources']['cost_microunits'] = dict(source='host_observed', coverage='end_to_end_complete')
        for route in ('paid', 'credits', 'unknown', None):
            with self.subTest(route=route), self.assertRaises(ContractError):
                require_free_canary_outcome(outcome, billing_route=route)


if __name__ == '__main__':
    unittest.main()


class MovedRoutingTests(unittest.TestCase):
    """Synthetic durable promotions; actual routing, migration and project rollback."""

    NOTE = ('learned routing is paused for this project until its '
            'project store routing is available')

    def setUp(self):
        from tests.test_learning_store import LearningStoreTests
        from tests.test_routing import RoutingTests
        from codex_agents.contracts import routing_task_slice, model_selection_slice
        from codex_agents.learning_engine import generate_candidate
        from tests import helper_pins
        self.addCleanup(self.assertEqual, helper_pins._fixture_users.copy(), helper_pins._fixture_users)
        self.fixture = LearningStoreTests()
        self.addCleanup(lambda: self.assertTrue(self.fixture.doCleanups()))
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.ledger = self.fixture.ledger
        self.project = self.fixture.project_a_id
        self.task = RoutingTests().task(risk='low')
        self.policy = cli.load_policy(cli.ORCHESTRATION_ROOT / 'config' / 'routing-policy.json')
        # Routing starts the project service in production. This fixture keeps
        # its in-process migrated owner seam and never starts installed services.
        start = mock.patch.object(cli, '_start_project_host')
        start.start()
        self.addCleanup(start.stop)
        policy_reader = mock.patch.object(cli, 'load_effective_policy', return_value=self.policy)
        policy_reader.start()
        self.addCleanup(policy_reader.stop)
        self.selection_slice = model_selection_slice(self.task)
        self.releases = mock.patch.object(cli, 'load_released_candidate_digests', return_value=frozenset())
        self.release_reader = self.releases.start()
        self.addCleanup(self.releases.stop)
        self.baseline = self.route()
        champion = self.baseline['execution_configuration']
        before = {k: champion[k] for k in ('model', 'effort')}
        after = {**before, 'effort': 'high'}
        template = generate_candidate(
            digest_key=self.fixture.state.digest_key(), scope='general',
            task_slice=routing_task_slice(self.task), target='model_effort', effect='optimize',
            base_digest=content_digest(champion), champion_configuration=champion,
            change_manifest=[dict(path_code='routing.model_effort', before_digest=content_digest(before),
                                  after_digest=content_digest(after), before_value=before, after_value=after)],
            evidence_digests=['c'*64])
        self.candidate = self.fixture._candidate_cohort(self.project, proposed=template)
        self.ledger.append(self.project, self.candidate, producer='evaluator', now_ms=200)
        # The cohort's synthetic QA is an eligibility seam, not transferable QA.
        with self.ledger._connection:
            self.ledger._connection.execute('DELETE FROM operational_qa WHERE project_id=?', (self.project,))
        lifecycle = CandidateLifecycle(
            candidate=self.candidate, champion_digest=self.candidate['base_digest'],
            project_id=self.project, authority=OwnerGrantAuthority.for_state(self.fixture.state),
            digest_key=self.fixture.state.digest_key())
        # Synthetic internal transition seam: routing custody, not canary qualification.
        for index, action in enumerate(('evaluated', 'canary_started', 'canary_passed', 'promoted')):
            record = lifecycle._audit(action=action, now_ms=300+index, grant_id=self.candidate['record_id']
                                      if action in {'canary_started', 'promoted'} else None,
                                      evidence_digest='c'*64, case_digests=['b'*64])
            with self.ledger._held(), self.ledger._connection:
                self.ledger._append_checked_locked(self.project, record, producer='lifecycle', timestamp=300+index)
        self.release_reader.return_value = frozenset({self.candidate['candidate_digest']})

    def route(self):
        return cli._trusted_host_route(self.ledger, self.project, self.fixture.project_a,
                                       self.task, provider_snapshot=None)[0]

    def move(self):
        store = project_store(self.fixture.state_root.parent / 'routing-project', self.project,
                              self.fixture.state.digest_key())
        self.addCleanup(store.close)
        self.ledger._allow_schema_upgrade = store._allow_schema_upgrade = True
        learning_migration.migrate_project(self.ledger, store, self.project, now_ms=time.time_ns() // 1_000_000)
        from codex_agents.project_learning_live import project_routing
        transport = mock.patch('codex_agents.client_runtime.owner_learning_client',
            side_effect=lambda state, root, operation, host_client=None, **payload: project_routing(store, payload))
        transport.start()
        self.addCleanup(transport.stop)
        return store

    @requirements('S39B-7', why_not_scenario=WHY)
    def test_pre_move_shared_promotion_rolled_back_in_project_is_not_routed(self):
        self.assertEqual([self.candidate['candidate_digest']], self.route()['learning_candidate_digests'])
        store = self.move()
        rolled_back = project_learning_owner.project_lifecycle(
            store, 'rollback', dict(candidate_digest=self.candidate['candidate_digest'],
                                    evidence_digest='c'*64, observed_at_ms=600),
            authority=OwnerGrantAuthority.for_state(self.fixture.state), now_ms=600)
        self.assertEqual('reverted', rolled_back['record']['action'])
        self.assertEqual([], self.ledger.routing_candidates(
            self.project, self.selection_slice,
            released_candidate_digests=frozenset({self.candidate['candidate_digest']})))
        route = self.route()
        self.assertEqual(self.baseline['execution_configuration'], route['execution_configuration'])
        self.assertEqual([], route['learning_candidate_digests'])
        self.assertNotIn('learning_routing_note', route)

    @requirements('S39B-7', why_not_scenario=WHY)
    def test_moved_shared_promotion_routes_project_candidate_without_pause(self):
        self.move()
        route = self.route()
        self.assertEqual(self.candidate['candidate_configuration'], route['execution_configuration'])
        from codex_agents.learning_engine import apply_candidate_to_route
        expected = apply_candidate_to_route(self.baseline, self.candidate,
            self.baseline['execution_configuration'], self.policy)
        self.assertEqual(expected['selection'], route['selection'])
        self.assertEqual([self.candidate['candidate_digest']], route['learning_candidate_digests'])
        self.assertNotIn('learning_routing_note', route)

    @requirements('S39B-7', why_not_scenario=WHY)
    def test_non_moved_shared_promotion_routes_exactly_as_before(self):
        from codex_agents.learning_engine import apply_candidate_to_route
        policy = cli.load_effective_policy(self.fixture.project_a,
            cli.ORCHESTRATION_ROOT / 'config' / 'routing-policy.json',
            cli.ORCHESTRATION_ROOT / 'config' / 'discovery-policy.json')
        expected = apply_candidate_to_route(self.baseline, self.candidate,
                                            self.baseline['execution_configuration'], policy)
        expected['learning_candidate_digests'] = [self.candidate['candidate_digest']]
        self.assertEqual(expected, self.route())
        self.assertEqual([self.candidate], self.ledger.routing_candidates(
            self.project, self.selection_slice,
            released_candidate_digests=frozenset({self.candidate['candidate_digest']})))

    @requirements('S39B-7', why_not_scenario=WHY)
    def test_moved_cli_route_reports_project_candidate_without_pause(self):
        self.move()
        task_path = self.fixture.state_root.parent / 'routing-task.json'
        task_path.write_text(json.dumps(self.task))
        # Only replace collector ownership and its provider snapshot; run main's
        # actual ledger route, release lookup, candidate application and reply.
        with mock.patch.object(cli, '_store_free_route', return_value=None), \
                mock.patch.object(cli, '_ledger_route_recheck', return_value=None), \
                mock.patch.object(cli, '_learning_ledger', return_value=(self.ledger, self.project)), \
                mock.patch.object(cli, '_close_ledger'), \
                mock.patch.object(self.ledger, 'provider_state_snapshot', return_value=None), \
                mock.patch.object(cli, '_print') as output, \
                mock.patch('sys.argv', ['cli.py', 'learning-route', '--project-root', str(self.fixture.project_a),
                                       '--state-root', str(self.fixture.state_root), '--task', str(task_path)]):
            status = cli.main()
        self.assertEqual(0, status)
        report = output.call_args.args[0]
        self.assertEqual(self.candidate['candidate_configuration'], report['execution_configuration'])
        self.assertEqual([self.candidate['candidate_digest']], report['learning_candidate_digests'])
        self.assertNotIn('learning_routing_note', report)

    @requirements('S39B-7', why_not_scenario=WHY)
    def test_empty_release_fast_route_has_no_pause_without_ledger(self):
        self.move()
        self.release_reader.return_value = frozenset()
        with mock.patch.object(cli, '_project_moved', return_value=True), \
                mock.patch.object(cli, '_learning_ledger', side_effect=AssertionError('ledger opened')):
            route = cli._store_free_route(self.fixture.project_a, self.task,
                state_root=self.fixture.state_root, provider_snapshot=None)[0]
        self.assertEqual(self.baseline['execution_configuration'], route['execution_configuration'])
        self.assertEqual([], route['learning_candidate_digests'])
        self.assertNotIn('learning_routing_note', route)

    @requirements('S39B-7', why_not_scenario=WHY)
    def test_moved_routing_requires_versioned_release_and_project_state(self):
        self.move()
        route = self.route()
        self.release_reader.assert_called()
        self.assertEqual(self.candidate['candidate_configuration'], route['execution_configuration'])
        self.assertNotIn('learning_routing_note', route)

    def baseline_routes_across_move(self):
        self.release_reader.return_value = frozenset()
        # The collector read is the only service seam; route both sides of an
        # actual cutover through the empty-release fast path, without sockets.
        with mock.patch.object(cli, '_project_moved',
                side_effect=lambda *_: self.ledger.learning_moved(self.project)):
            before = cli._store_free_route(self.fixture.project_a, self.task,
                state_root=self.fixture.state_root, provider_snapshot=None)[0]
            self.move()  # Opening an orchestration can perform this cutover.
            after = cli._store_free_route(self.fixture.project_a, self.task,
                state_root=self.fixture.state_root, provider_snapshot=None)[0]
        self.assertNotIn('learning_routing_note', before)
        self.assertNotIn('learning_routing_note', after)
        self.assertEqual(before['execution_configuration'], after['execution_configuration'])
        self.assertEqual([], after['learning_candidate_digests'])
        return before, after

    @requirements('S39B-7', why_not_scenario=WHY)
    def test_baseline_route_reaches_admission_after_orchestration_moves_learning(self):
        before, after = self.baseline_routes_across_move()
        args = SimpleNamespace(command='learning-open-host-run', host_client=None,
            project_root=self.fixture.project_a, task='task', route='route',
            assignment='assignment', parent_grant=None, fallback_receipt=None)
        with mock.patch.object(cli, 'build_parser') as parser, \
                mock.patch.object(cli, '_require_protected_runtime'), \
                mock.patch.object(cli, '_require_own_roots'), \
                mock.patch.object(cli, '_json_input', side_effect=[self.task, before, {}, None]), \
                mock.patch.object(cli, 'validate_assignment'), \
                mock.patch.object(cli, '_refuse_uncommitted_read_paths'), \
                mock.patch.object(cli, '_installed_route', return_value=after), \
                mock.patch.object(cli, '_start_project_host'), \
                mock.patch.object(cli, 'api_keys_present', return_value=True), \
                mock.patch.object(cli, '_print') as output:
            parser.return_value.parse_args.return_value = args
            self.assertEqual(2, cli.main())
        reply = output.call_args.args[0]
        self.assertEqual(('provider admission denied', 'provider_api_key_present'),
                         (reply['error'], reply['reason_code']))

    @requirements('S39B-7', why_not_scenario=WHY)
    def test_baseline_route_binding_survives_pause_note_at_cutover(self):
        before, after = self.baseline_routes_across_move()
        self.assertEqual(content_digest(route_identity(before)), content_digest(route_identity(after)))
        # Advisory text cannot hide a changed learned choice or configuration.
        for field, value in (('learning_candidate_digests', [self.candidate['candidate_digest']]),
                             ('execution_configuration', {**after['execution_configuration'], 'package_digest': 'f' * 64}),
                             ('model', 'gpt-6-astra')):
            changed = {**after, field: value}
            with self.subTest(field=field):
                self.assertFalse(cli._same_route(before, changed))
                self.assertNotEqual(content_digest(route_identity(before)), content_digest(route_identity(changed)))
