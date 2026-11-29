"""S39b: disposable project-owner replay; fixtures do not assert runner custody."""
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
from codex_agents.learning_contracts import canonical_json, content_digest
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

    def paired(self, cost=0):
        outcomes = []
        # Synthetic sealed operational QA from the P1 fixture, one distinct row per outcome.
        for cohort in ('champion', 'candidate'):
            outcome = trial_outcome(self.case, cohort, self.candidate)
            outcome['usage']['cost_microunits'] = cost
            outcome['usage_sources']['cost_microunits'] = dict(
                source='unavailable' if cost is None else 'host_observed', coverage='end_to_end_complete')
            from codex_agents.learning_contracts import keyed_digest
            from codex_agents.project_qa_commit import QA_COLUMNS, _QA_DOMAIN
            from tests.test_project_learning_live import fixture_review
            index = len(outcomes) + 1 + (10 if cost is None else 100 * cost)
            outcome['record_id'] += f'-{cost}'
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
                with self.subTest(kind=kind, imported=imported):
                    from tests.test_learning_store import LearningStoreTests
                    source = LearningStoreTests()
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


if __name__ == '__main__':
    unittest.main()
