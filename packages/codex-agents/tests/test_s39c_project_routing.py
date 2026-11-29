"""P3 project-store calibration, grant enforcement and routing (no launches)."""
import base64
from dataclasses import replace
import unittest
from unittest import mock

from tests import support  # noqa: F401
from test_framework import requirements
from tests import test_s39a_project_evaluation as p1
from tests import test_s39b_project_lifecycle as p2
from tests.test_project_learning_live import fixture_record, stored
from codex_agents import evaluation, project_learning_live
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_contracts import canonical_json, content_digest
from codex_agents.learning_engine import calibrate_grader

WHY = 'Disposable project owners, signed records and real wire codecs; no provider launches.'


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.p1 = p1.ProjectEvaluationTests()
        self.p1.setUp()
        self.addCleanup(self.p1.doCleanups)
        self.store = self.p1.store
        self.record = calibrate_grader([dict(owner='a', grader='a', swapped='b')]*30,
            configuration=dict(model='gpt-6-astra', effort='high', masking=True,
                **{k: 'a'*64 for k in ('prompt_digest','rubric_digest','drift_digest','owner_override_digest')}),
            observed_at_ms=400)

    def wire(self, proof):
        from codex_agents.history_api import HistoryClient
        from codex_agents.history_service import HistoryService
        from tests.test_history_api import fixture_authorizer, FIXTURE_CONTEXT
        service = HistoryService(self.store.project_id, 'a'*64, lambda: self.store,
            authorizer=lambda request, context: replace(fixture_authorizer(request, context),
                                                       learning_grant_digest=proof),
            clock_ms=lambda: 500, close_history=False)
        self.addCleanup(service.close)
        client = HistoryClient(self.p1.fixture.state_root/'unused.sock', self.store.project_id, 'a'*64, timeout=1)
        arguments = dict(record=self.record, signature_b64=base64.b64encode(b'fixture-signature').decode())
        with mock.patch('codex_agents.history_api.exchange_frame',
                side_effect=lambda endpoint, raw, **kw: service.handle(raw, FIXTURE_CONTEXT)):
            return client.learning_evaluation('calibrate', arguments)

    @requirements('S39C-1', 'S39C-6', why_not_scenario=WHY)
    def test_signed_calibration_wire_stores_exact_record_and_attestation(self):
        answer = self.wire(content_digest(self.record))
        self.assertEqual(self.record, answer['record'])
        self.assertTrue(answer['stored'])
        self.assertFalse(self.wire(content_digest(self.record))['stored'])
        self.assertEqual([canonical_json(self.record)], stored(self.store, 'grader_calibration'))
        self.assertEqual(1, self.store._connection.execute(
            'SELECT count(*) FROM project_owner_attestations WHERE subject_record_id=?',
            (self.record['record_id'],)).fetchone()[0])
        self.p1.assert_shared_refuses(self.record)

    @requirements('S39C-1', why_not_scenario=WHY)
    def test_missing_or_wrong_calibration_authority_appends_nothing(self):
        for proof in (None, 'f'*64):
            before = self.store._connection.total_changes
            with self.assertRaisesRegex(HistoryError, 'history_not_authorized'):
                self.wire(proof)
            self.assertEqual(before, self.store._connection.total_changes)

    @requirements('S39C-6', why_not_scenario=WHY)
    def test_calibration_blocks_migration_rollback(self):
        from codex_agents import learning_migration
        self.wire(content_digest(self.record))
        with self.assertRaisesRegex(learning_migration.MigrationError, 'migration_reconciliation_required'):
            learning_migration.rollback_project(self.p1.fixture.ledger, self.store, self.store.project_id)

    @requirements('S39C-1', why_not_scenario=WHY)
    def test_calibration_cli_uses_project_owner(self):
        from types import SimpleNamespace
        from tests.test_bridge import cli
        args = SimpleNamespace(command='learning-calibrate-grader', project_root=self.p1.fixture.project_a,
            state_root=self.p1.fixture.state_root, labels='labels', configuration='config',
            observed_at_ms=400, signature=mock.Mock())
        args.signature.read_bytes.return_value = b'signed'
        with mock.patch.object(cli, '_start_project_host'), \
                mock.patch.object(cli, '_json_input', side_effect=[self.record['labels'], self.record['configuration']]), \
                mock.patch.object(cli, 'owner_learning_client', return_value={'record':self.record,'stored':True}) as owner:
            answer = cli._moved_learning_command(args)
        self.assertTrue(answer['ready'])
        self.assertEqual('calibrate', owner.call_args.kwargs['action'])
        self.assertIn(args.command, cli._MOVED_LEARNING_COMMANDS)

    @requirements('S39C-1', 'S39C-6', why_not_scenario=WHY)
    def test_newly_stored_calibration_is_used_by_subjective_project_comparison(self):
        self.wire(content_digest(self.record))
        original = self.p1.call
        def with_calibration(action, **arguments):
            if action == 'comparison':
                arguments.update(grader_calibration_digest=content_digest(self.record),
                                 subjective_grading_required=True)
            return original(action, **arguments)
        with mock.patch.object(self.p1, 'call', side_effect=with_calibration):
            self.p1.test_comparison_records_complete_population_in_project_and_shared_still_refuses()
        self.assertEqual(1, len(stored(self.store, 'comparison')))

    @requirements('S39C-6', why_not_scenario=WHY)
    def test_imports_perform_no_persistence_access(self):
        import subprocess
        import sys
        from tests.support import ORCHESTRATION_ROOT
        script = """
import sys, sqlite3, pathlib, builtins, runpy
sys.path.insert(0, sys.argv[1])
# Existing code/version fingerprint reads are outside persistence access.
import codex_agents.collector_client
def forbidden(*args, **kwargs):
    raise AssertionError('persistence I/O at import')
builtins.open = pathlib.Path.open = sqlite3.connect = forbidden
for name in ('learning_contracts','learning_store','project_learning_live','evaluation',
             'history_api','history_service','client_runtime','service_host'):
    __import__('codex_agents.' + name)
runpy.run_path(str(pathlib.Path(sys.argv[1]) / 'cli.py'), run_name='s39c_import')
"""
        result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ORCHESTRATION_ROOT)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stderr)

    @requirements('S39C-1', 'S39C-2', why_not_scenario=WHY)
    def test_native_adapter_checks_actual_owner_calibration_signature(self):
        import hashlib
        from types import SimpleNamespace
        from codex_agents.learning_engine import OwnerGrantAuthority
        from codex_agents.learning_store import CollectorServer, COLLECTOR_PROTOCOL_VERSION
        from codex_agents.history_api import HistoryRequest, HISTORY_PROTOCOL_VERSION
        from codex_agents.service_host import ProjectServiceHost
        from codex_agents.hosts import OWNER_CLIENT
        from tests.learning_support import sign_owner_payload
        authority = OwnerGrantAuthority.for_state(self.p1.fixture.state)
        signature = sign_owner_payload(self.p1.fixture.owner_private_key,
            authority.owner_record_payload(self.store.project_id, self.record), 's39c-calibration').read_bytes()
        server = object.__new__(CollectorServer)
        server.ledger = self.p1.fixture.ledger
        def verify(root, record, raw_signature):
            return server._dispatch(dict(protocol=COLLECTOR_PROTOCOL_VERSION, op='verify_owner_record',
                project_root=str(root), record=record, signature_b64=base64.b64encode(raw_signature).decode()))['valid']
        payload = dict(action='calibrate', arguments=dict(record=self.record,
            signature_b64=base64.b64encode(signature).decode()))
        request = HistoryRequest(HISTORY_PROTOCOL_VERSION, 'history.learning_evaluation',
            hashlib.sha256(canonical_json(payload)).hexdigest(), self.store.project_id, 'a'*64, payload)
        host = object.__new__(ProjectServiceHost)
        host._frontend = SimpleNamespace(context=lambda token: SimpleNamespace(kind='project',
            enrolled=SimpleNamespace(role='host', host_client=OWNER_CLIENT)))
        host._state, host._project_root = self.p1.fixture.state, self.p1.fixture.project_a
        with mock.patch('codex_agents.service_host.CollectorClient') as client:
            client.return_value.verify_owner_record.side_effect = verify
            authorized = host._authorize_history(request, object())
            self.assertEqual(content_digest(self.record), authorized.learning_grant_digest)
            host._project_root = self.p1.fixture.project_b
            self.assertIsNone(host._authorize_history(request, object()))
            host._project_root = self.p1.fixture.project_a
            payload['arguments']['signature_b64'] = base64.b64encode(b'forged').decode()
            self.assertIsNone(host._authorize_history(request, object()))


class ProjectRoutingTests(unittest.TestCase):
    def setUp(self):
        self.p2 = p2.MovedRoutingTests()
        self.p2.setUp()
        self.addCleanup(self.p2.doCleanups)
        self.store = self.p2.move()

    def candidates(self):
        return project_learning_live.project_routing_candidates(self.store, self.p2.selection_slice,
            released_candidate_digests=frozenset({self.p2.candidate['candidate_digest']}))

    @requirements('S39C-3', 'S39C-4', why_not_scenario=WHY)
    def test_imported_promotion_routes_then_project_rollback_defeats_shared_promotion(self):
        self.assertEqual([self.p2.candidate], self.candidates())
        from codex_agents import project_learning_owner
        project_learning_owner.project_lifecycle(self.store, 'rollback',
            dict(candidate_digest=self.p2.candidate['candidate_digest'], evidence_digest='c'*64, observed_at_ms=600),
            authority=p2.OwnerGrantAuthority.for_state(self.p2.fixture.state), now_ms=600)
        self.assertEqual([], self.candidates())

    @requirements('S39C-3', why_not_scenario=WHY)
    def test_project_drift_and_unreleased_candidates_never_route(self):
        self.assertEqual([], project_learning_live.project_routing_candidates(
            self.store, self.p2.selection_slice, released_candidate_digests=frozenset()))
        from codex_agents.learning_engine import CandidateLifecycle
        imported = evaluation._project_evaluation_rows(self.store,
            references=[('promotion','reference',self.p2.candidate['candidate_digest'])], follow=False)
        lifecycle = CandidateLifecycle.restore(candidate=self.p2.candidate,
            champion_digest=self.p2.candidate['base_digest'], project_id=self.store.project_id,
            authority=p2.OwnerGrantAuthority.for_state(self.p2.fixture.state), digest_key=self.store._result_key,
            promotions=[entry[0] for entry in sorted(imported.values(), key=lambda e:e[3])])
        transition = lifecycle._audit(action='drift_detected', now_ms=600, grant_id=None, evidence_digest='c'*64)
        fixture_record(self.store, transition, 'lifecycle', 600)
        self.assertEqual([], self.candidates())

    @requirements('S39C-3', why_not_scenario=WHY)
    def test_routing_reads_are_bounded_indexed_and_ignore_unrelated_lifetime(self):
        from tests.learning_support import verification_outcome
        from codex_agents.learning_cycle_core import MAX_OUTCOMES
        with self.store._transaction():
            for index in range(MAX_OUTCOMES+1):
                record = verification_outcome(f'unrelated-routing-{index}')
                self.store._append_locked(record, canonical_json(record), 'verifier', 800)
        sql = []
        self.store._connection.set_trace_callback(sql.append)
        try:
            self.assertEqual([self.p2.candidate], self.candidates())
        finally:
            self.store._connection.set_trace_callback(None)
        reads = [s for s in sql if s.startswith('SELECT record_id,content,content_digest,source,source_sequence')]
        self.assertTrue(reads)
        for statement in reads:
            plan = ' '.join(str(tuple(r)) for r in self.store._connection.execute('EXPLAIN QUERY PLAN '+statement))
            self.assertNotIn('SCAN ', plan)
            self.assertNotIn('TEMP B-TREE', plan)
            self.assertIn('LIMIT ', statement)
        with mock.patch('codex_agents.learning_cycle_core.MAX_SNAPSHOT_BYTES', 1):
            with self.assertRaisesRegex(HistoryError, 'history_learning_capacity'):
                self.candidates()

    @requirements('S39C-3', 'S39C-6', why_not_scenario=WHY)
    def test_ledger_moved_reader_calls_project_service_and_fails_closed(self):
        with mock.patch('codex_agents.client_runtime.owner_learning_client',
                return_value={'candidates':[self.p2.candidate], 'case':None}) as client:
            self.assertEqual([self.p2.candidate], self.p2.ledger.routing_candidates(
                self.store.project_id, self.p2.selection_slice,
                released_candidate_digests=frozenset({self.p2.candidate['candidate_digest']})))
        self.assertEqual('routing', client.call_args.args[2])
        from codex_agents.learning_store import LedgerError
        with mock.patch('codex_agents.client_runtime.owner_learning_client', side_effect=HistoryError('history_service_unavailable')):
            with self.assertRaises(LedgerError):
                self.p2.ledger.routing_candidates(self.store.project_id, self.p2.selection_slice,
                    released_candidate_digests=frozenset({self.p2.candidate['candidate_digest']}))

    @requirements('S39C-3', why_not_scenario=WHY)
    def test_shared_refs_refuse_after_move_while_route_uses_project_evidence(self):
        from tests.test_bridge import cli
        from codex_agents.learning_store import LedgerError, LEARNING_MOVED_ERROR
        from codex_agents.contracts import validate_task
        task = {**self.p2.task, 'routing_evidence_refs':['outcome:'+'e'*64]}
        trusted = frozenset(task['routing_evidence_refs'])
        with self.subTest(reader='shared'), mock.patch(
                'codex_agents.client_runtime.routing_evidence_client') as reader:
            with self.assertRaises(LedgerError) as refused:
                self.p2.ledger.trusted_routing_evidence_refs(self.store.project_id, task)
            self.assertEqual(LEARNING_MOVED_ERROR, str(refused.exception))
            reader.assert_not_called()
        with self.subTest(reader='project'), \
                mock.patch.object(self.p2.ledger, 'trusted_routing_evidence_refs',
                                  side_effect=LedgerError(LEARNING_MOVED_ERROR)) as shared, \
                mock.patch.object(cli, 'routing_evidence_client', return_value=trusted) as reader, \
                mock.patch.object(cli, '_available_route', wraps=cli._available_route) as route:
            answer = cli._trusted_host_route(self.p2.ledger, self.store.project_id,
                self.p2.fixture.project_a, task, provider_snapshot=None)[0]
            self.assertEqual([self.p2.candidate['candidate_digest']], answer['learning_candidate_digests'])
            self.assertEqual(trusted, route.call_args.kwargs['trusted_routing_evidence_refs'])
            reader.assert_called_once_with(self.p2.fixture.state_root, self.p2.fixture.project_a,
                                           validate_task(task), host_client=cli._host_client())
            shared.assert_not_called()

    @requirements('S39C-3', why_not_scenario=WHY)
    def test_moved_trusted_refs_use_project_authority_and_never_frozen_ledger(self):
        from tests.test_bridge import cli
        from codex_agents.learning_store import LedgerError
        task = {**self.p2.task, 'routing_evidence_refs':['outcome:'+'e'*64]}
        with mock.patch.object(cli, 'routing_evidence_client',
                return_value=frozenset(task['routing_evidence_refs'])) as reader:
            self.assertEqual(frozenset(task['routing_evidence_refs']),
                cli._trusted_route_evidence(self.p2.ledger, self.store.project_id, self.p2.fixture.project_a, task))
        self.assertEqual(self.p2.fixture.project_a, reader.call_args.args[1])
        with mock.patch.object(cli, 'routing_evidence_client', return_value=None):
            with self.assertRaisesRegex(LedgerError, 'could not be checked'):
                cli._trusted_route_evidence(self.p2.ledger, self.store.project_id, self.p2.fixture.project_a, task)

    @requirements('S39C-3', why_not_scenario=WHY)
    def test_owner_invalidation_in_project_prevents_pre_move_promotion_routing(self):
        from codex_agents.learning_engine import build_feedback
        outcome_rows = evaluation._project_evaluation_rows(self.store, references=[
            ('outcome','content_digest',self.p2.candidate['evidence_digests'][0])], follow=False)
        outcome = next(iter(outcome_rows.values()))[0]
        feedback = build_feedback(digest_key=self.store._result_key, run_id=outcome['run_id'],
            label='rejected', reason_code='incorrect', observed_at_ms=900)
        fixture_record(self.store, feedback, 'owner', 900)
        self.assertEqual([], self.candidates())

    @requirements('S39C-3', 'S39C-6', why_not_scenario=WHY)
    def test_routing_request_and_reply_are_closed_and_release_bound(self):
        payload = dict(action='promoted', selection_slice=self.p2.selection_slice,
                       released_candidate_digests=[self.p2.candidate['candidate_digest']])
        project_learning_live.validate_routing_request(payload)
        project_learning_live.validate_routing_result(payload, {'case':None,'candidates':[self.p2.candidate]})
        for changed in ({**payload,'extra':True}, {**payload,'released_candidate_digests':['f'*64]*257},
                        {**payload,'action':[]}, {**payload,'released_candidate_digests':['bad']}):
            with self.assertRaises(HistoryError):
                project_learning_live.validate_routing_request(changed)
        for result in ({'case':None,'candidates':[self.p2.candidate],'extra':True},
                       {'case':None,'candidates':[self.p2.candidate,self.p2.candidate]}):
            with self.assertRaises(HistoryError):
                project_learning_live.validate_routing_result(payload, result)
        with self.assertRaises(HistoryError):
            project_learning_live.validate_routing_result({**payload,'released_candidate_digests':[]},
                                                          {'case':None,'candidates':[self.p2.candidate]})


class CanaryAndGrantTests(unittest.TestCase):
    def setUp(self):
        self.p2 = p2.ProjectLifecycleTests()
        # P1's original fixtures predate the seven-axis routing contract. Build
        # the same population with the current task slice for this pipeline test.
        from tests import learning_support as fixtures
        from codex_agents.learning_engine import generate_candidate
        task_slice = 'coding-medium-low-implementation-known-repository-executable'
        def modern_candidate():
            original = fixtures.candidate()
            return generate_candidate(digest_key=fixtures.DIGEST_KEY, scope=original['scope'],
                task_slice=task_slice, target=original['target'], effect=original['effect'],
                base_digest=original['base_digest'], champion_configuration=original['champion_configuration'],
                change_manifest=original['change_manifest'], evidence_digests=original['evidence_digests'],
                eligibility_receipt=fixtures.eligibility_receipt(task_slice, original['evidence_digests']))
        with mock.patch.object(p1, 'candidate', side_effect=modern_candidate), \
                mock.patch.object(p1, 'heldout_cases', side_effect=lambda: [
                    {**case, 'task_slice':task_slice} for case in fixtures.heldout_cases()]):
            self.p2.setUp()
        self.addCleanup(self.p2.doCleanups)
        self.store = self.p2.store

    @requirements('S39C-5', why_not_scenario=WHY)
    def test_project_canary_routes_only_current_state_with_checked_champion(self):
        self.p2.start()
        case, candidate = project_learning_live.project_canary_routing_candidate(self.store, self.p2.case['record_id'])
        self.assertEqual(self.p2.case, case)
        self.assertEqual(self.p2.candidate, candidate)
        with self.store._transaction():
            self.store._connection.execute("UPDATE project_operational_qa SET record_seal=?", ('0'*64,))
        with self.assertRaises(HistoryError):
            project_learning_live.project_canary_routing_candidate(self.store, self.p2.case['record_id'])

    @requirements('S39C-5', why_not_scenario=WHY)
    def test_canary_reads_indexed_rows_and_one_attested_champion_qa(self):
        import json
        from codex_agents.learning_contracts import validate_qa_evidence
        # Replace only the pre-grant champion's operational QA with an exact
        # owner-attested formal QA, as a migrated legacy corpus can contain.
        outcome = json.loads(self.store._connection.execute(
            "SELECT content FROM records WHERE record_type='outcome' AND record_id LIKE '%champion%-0'"
        ).fetchone()[0])
        row = self.store._connection.execute('SELECT qa FROM project_operational_qa WHERE outcome_record_id=?',
                                             (outcome['record_id'],)).fetchone()
        material = json.loads(row[0])
        material.update(record_type='qa_evidence', evaluation_assignment_digest='3'*64,
                        case_digest=self.p2.bounds[0], trial_id='champion-routing',
                        deterministic_checks=[dict(check_id='deterministic',passed=True,evidence_digest='5'*64)],
                        security_checks=[dict(check_id='security',passed=True,evidence_digest='6'*64)])
        for field in ('deterministic', 'security'):
            material[field+'_check_digests'] = [content_digest(c) for c in material[field+'_checks']]
        material.pop('record_id')
        qa = validate_qa_evidence({**material, 'record_id':'qa_evidence:'+content_digest(material)})
        outcome['evidence_digests'] = [content_digest(qa)]
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM project_operational_qa')
            self.store._connection.execute('DELETE FROM records WHERE record_id=?', (outcome['record_id'],))
        fixture_record(self.store, outcome, 'verifier', 640)
        fixture_record(self.store, qa, 'verifier', 641)
        with self.store._transaction():
            self.store._connection.execute('INSERT INTO project_owner_attestations VALUES(?,?,?,?,?)',
                (self.store.project_id, qa['record_id'], b'signed-fixture', 'a'*64, 642))
        self.p2.start()
        statements = []
        self.store._connection.set_trace_callback(statements.append)
        try:
            self.assertEqual(self.p2.candidate, project_learning_live.project_canary_routing_candidate(
                self.store, self.p2.case['record_id'])[1])
        finally:
            self.store._connection.set_trace_callback(None)
        for sql in [s for s in statements if s.startswith('SELECT record_id,content,content_digest,source,source_sequence')]:
            plan = ' '.join(str(tuple(r)) for r in self.store._connection.execute('EXPLAIN QUERY PLAN '+sql))
            self.assertNotIn('SCAN ', plan)
            self.assertNotIn('TEMP B-TREE', plan)
            self.assertIn('LIMIT ', sql)
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM project_owner_attestations WHERE subject_record_id=?',
                                            (qa['record_id'],))
        with self.assertRaises(HistoryError):
            project_learning_live.project_canary_routing_candidate(self.store, self.p2.case['record_id'])

    @requirements('S39C-5', 'S39C-6', why_not_scenario=WHY)
    def test_canary_wire_refuses_completed_lifecycle_and_is_read_only(self):
        from codex_agents.history_api import HistoryClient
        from codex_agents.history_service import HistoryService
        from tests.test_history_api import fixture_authorizer, FIXTURE_CONTEXT
        self.p2.start()
        service = HistoryService(self.store.project_id, 'a'*64, lambda: self.store,
            authorizer=fixture_authorizer, close_history=False)
        self.addCleanup(service.close)
        client = HistoryClient(self.p2.p1.fixture.state_root/'unused.sock', self.store.project_id, 'a'*64, timeout=1)
        before = self.store._connection.total_changes
        with mock.patch('codex_agents.history_api.exchange_frame',
                side_effect=lambda endpoint, raw, **kw: service.handle(raw, FIXTURE_CONTEXT)):
            result = client.learning_routing(action='canary', case_id=self.p2.case['record_id'])
            self.assertEqual([self.p2.candidate], result['candidates'])
            self.assertEqual(before, self.store._connection.total_changes)
            completed = client.learning_evaluation('complete_canary',
                dict(candidate_digest=self.p2.candidate['candidate_digest'], **self.p2.paired()))
            self.assertEqual('canary_passed', completed['record']['action'])
            with self.assertRaises(HistoryError):
                client.learning_routing(action='canary', case_id=self.p2.case['record_id'])

    @requirements('S39C-2', why_not_scenario=WHY)
    def test_grant_scope_signature_time_and_single_use_are_enforced(self):
        from tests.learning_support import sign_owner_grant
        digest = content_digest(self.p2.comparison)
        baseline = dict(kind='canary', project_id=self.store.project_id,
            candidate_digest_value=self.p2.candidate['candidate_digest'],
            champion_digest=self.p2.candidate['base_digest'], review_digest=digest,
            bounds_digest=content_digest(self.p2.bounds), issued_at_ms=650, expires_at_ms=2000)
        for changed in (dict(kind='promotion'), dict(project_id='prj_'+'f'*32),
                dict(candidate_digest_value='f'*64), dict(champion_digest='f'*64),
                dict(review_digest='f'*64), dict(bounds_digest='f'*64),
                dict(issued_at_ms=701), dict(issued_at_ms=100), dict(expires_at_ms=699)):
            grant = sign_owner_grant(self.p2.authority, self.p2.p1.fixture.owner_private_key,
                digest_key=self.store._result_key, **{**baseline, **changed})
            before = self.store._connection.total_changes
            with self.subTest(changed=changed), self.assertRaises(HistoryError):
                self.p2.call('start_canary', comparison_digest=digest, case_digests=self.p2.bounds, grant=grant)
            self.assertEqual(before, self.store._connection.total_changes)
        grant = self.p2.grant('canary', digest)
        grant['signature_b64'] = base64.b64encode(b'forged').decode()
        with self.assertRaises(HistoryError):
            self.p2.call('start_canary', comparison_digest=digest, case_digests=self.p2.bounds, grant=grant)
        self.assertTrue(self.p2.start()['stored'])
        self.assertFalse(self.p2.start()['stored'])
        self.assertEqual(1, len(stored(self.store, 'owner_grant')))

    @requirements('S39C-1', 'S39C-2', 'S39C-3', 'S39C-6', 'L19.1', 'L19.2', 'L19.3', why_not_scenario=WHY)
    def test_p1_p3_end_state_is_recorded_and_routes_from_project(self):
        from codex_agents.project_learning_owner import AuthorizedLearningGrant
        calibration = calibrate_grader([dict(owner='a', grader='a', swapped='b')]*30,
            configuration=dict(model='gpt-6-astra', effort='high', masking=True,
                **{k:'a'*64 for k in ('prompt_digest','rubric_digest','drift_digest','owner_override_digest')}),
            observed_at_ms=600)
        evaluation.project_evaluation(self.store, 'calibrate',
            dict(record=calibration, signature_b64=base64.b64encode(b'adapter-verified').decode()),
            clients=self.p2.p1.clients, now_ms=600,
            authority=AuthorizedLearningGrant(content_digest(calibration)))
        _, promoted = self.p2.promote()
        self.assertEqual('promoted', promoted['record']['action'])
        self.assertEqual(2, len(stored(self.store, 'owner_grant')))
        self.assertEqual(1, len(stored(self.store, 'grader_calibration')))
        parts = self.p2.candidate['task_slice'].split('-')
        selection_slice = '-'.join((parts[0], parts[1], *parts[3:]))
        self.assertEqual([self.p2.candidate], project_learning_live.project_routing_candidates(
            self.store, selection_slice, released_candidate_digests=frozenset({self.p2.candidate['candidate_digest']})))
        self.p2.p1.assert_shared_refuses(promoted['record'])


if __name__ == '__main__':
    unittest.main()
