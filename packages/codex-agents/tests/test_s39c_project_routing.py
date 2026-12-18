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

    @requirements('S39C-1', why_not_scenario=WHY)
    def test_calibration_conflicting_record_id_is_a_wire_conflict_without_writes(self):
        self.wire(content_digest(self.record))
        with self.store._transaction():
            self.store._connection.execute("UPDATE records SET source='evaluator' WHERE record_id=?",
                                           (self.record['record_id'],))
        before = self.store._connection.total_changes
        with self.assertRaises(HistoryError) as refused:
            self.wire(content_digest(self.record))
        self.assertEqual('history_conflict', refused.exception.reason_code)
        self.assertEqual(before, self.store._connection.total_changes)

    @requirements('S39C-1', why_not_scenario=WHY)
    def test_moved_calibration_cli_refuses_wrong_input_types_plainly(self):
        from types import SimpleNamespace
        from tests.test_bridge import cli
        from codex_agents.contracts import ContractError
        args = SimpleNamespace(command='learning-calibrate-grader', project_root=self.p1.fixture.project_a,
            state_root=self.p1.fixture.state_root, labels='labels', configuration='configuration',
            observed_at_ms=400, signature=None)
        for labels, configuration in (({}, self.record['configuration']), (self.record['labels'], [])):
            with self.subTest(labels=type(labels).__name__, configuration=type(configuration).__name__), \
                    mock.patch.object(cli, '_start_project_host'), \
                    mock.patch.object(cli, '_json_input', side_effect=[labels, configuration]), \
                    self.assertRaisesRegex(ContractError, 'grader inputs must be an array and an object'):
                cli._moved_learning_command(args)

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

    @requirements('S39C-3', why_not_scenario=WHY)
    def test_routing_read_enrolls_as_the_calling_host(self):
        from types import SimpleNamespace
        from codex_agents import client_runtime
        from codex_agents.hosts import CODEX_HOST_CLIENT, CLAUDE_HOST_CLIENT
        scope = SimpleNamespace(project_id=self.store.project_id, runtime_digest='a'*64)
        payload = dict(action='canary', case_id='canary-case')
        for host in (CODEX_HOST_CLIENT, CLAUDE_HOST_CLIENT):
            with self.subTest(host=host), mock.patch.object(client_runtime, 'read_runtime_hint',
                    return_value=(scope, None, 'unused.sock')), \
                    mock.patch.object(client_runtime, 'HistoryClient') as history, \
                    mock.patch.object(client_runtime, 'enroll_clients') as enroll:
                client_runtime.owner_learning_client(self.p1.fixture.state_root,
                    self.p1.fixture.project_a, 'routing', host_client=host, **payload)
                self.assertEqual(host, enroll.call_args.kwargs['host_client'])
                history.return_value.learning_routing.assert_called_once_with(**payload)


class ProjectRoutingTests(unittest.TestCase):
    def setUp(self):
        from tests import helper_pins
        self.addCleanup(self.assertEqual, helper_pins._fixture_users.copy(), helper_pins._fixture_users)
        self.p2 = p2.MovedRoutingTests()
        self.addCleanup(lambda: self.assertTrue(self.p2.doCleanups()))
        self.p2.setUp()
        self.store = self.p2.move()

    def cli_route(self, command='learning-route', **extra):
        from types import SimpleNamespace
        from tests.test_bridge import cli
        args = SimpleNamespace(command=command, project_root=self.p2.fixture.project_a,
            state_root=self.p2.fixture.state_root, task='task', case_id='canary-case',
            host_client=None, client_version=None, fallback_from_run_handle=None, **extra)
        with mock.patch.object(cli, 'build_parser') as parser, \
                mock.patch.object(cli, '_store_free_route', return_value=None), \
                mock.patch.object(cli, '_ledger_route_recheck', return_value=None), \
                mock.patch.object(cli, '_learning_ledger', return_value=(self.p2.ledger, self.store.project_id)), \
                mock.patch.object(cli, '_close_ledger'), \
                mock.patch.object(cli, '_json_input', return_value=self.p2.task), \
                mock.patch.object(self.p2.ledger, 'provider_state_snapshot', return_value=None), \
                mock.patch.object(cli, '_start_project_host') as start, \
                mock.patch.object(cli, '_print') as output:
            parser.return_value.parse_args.return_value = args
            status = cli.main()
        return status, output.call_args.args[0], start

    @requirements('CC-1', why_not_scenario=WHY)
    def test_incompatible_learning_candidate_keeps_the_baseline_or_refuses_the_canary(self):
        from tests.test_bridge import cli
        from codex_agents.contracts import routing_task_slice
        from codex_agents.learning_engine import generate_candidate, runtime_fixture_digest

        task = self.p2.task
        task_slice = routing_task_slice(task)
        key = self.p2.fixture.state.digest_key()
        baseline = self.p2.baseline
        champion = baseline['execution_configuration']
        before = {key: champion[key] for key in ('model', 'effort')}
        after = {'model': 'gpt-6.3-astra', 'effort': before['effort']}
        candidate = generate_candidate(
            digest_key=key, scope='general', task_slice=task_slice, target='model_effort', effect='optimize',
            base_digest=content_digest(champion), champion_configuration=champion, evidence_digests=['c'*64],
            change_manifest=[dict(path_code='routing.model_effort', before_digest=content_digest(before),
                                  after_digest=content_digest(after), before_value=before, after_value=after)],
        )
        case = dict(record_id=task['id'], task_slice=task_slice, fixture_digest=runtime_fixture_digest(key, task))
        for version in ('0.169.0', None):
            with self.subTest(version=version), \
                    mock.patch.object(cli, '_available_route', side_effect=lambda *args, **kwargs: {
                        **baseline, 'reason': 'hard_end_to_end_evidence',
                        'availability': {'providers': {'codex': {'client_version': version}}},
                    }), \
                    mock.patch.object(self.p2.ledger, 'routing_candidates', return_value=[candidate]), \
                    mock.patch.object(self.p2.ledger, 'canary_routing_candidate', return_value=(case, candidate)):
                status, report, _ = self.cli_route()
                self.assertEqual(0, status, report)
                self.assertTrue(report['ready'])
                self.assertEqual(champion, report['execution_configuration'])
                self.assertEqual(baseline['selection'], report['selection'])
                self.assertEqual([], report['learning_candidate_digests'])
                reason = f"codex model gpt-6.3-astra requires client >= 0.177.0; resolved version is {version or 'unknown'}"
                self.assertEqual(
                    f"Skipped learning candidate {candidate['candidate_digest']} because {reason}.",
                    report['learning_routing_note'],
                )
                self.assertEqual(report, self.p2.route())

                status, report, _ = self.cli_route('learning-route-canary')
                self.assertEqual(2, status, report)
                self.assertEqual({'ready': False, 'error': 'learning candidate refused', 'reason': reason}, report)

    @requirements('S39C-3', 'S39C-4', why_not_scenario=WHY)
    def test_unavailable_project_routing_keeps_baseline_and_recovery_changes_binding(self):
        from tests.test_bridge import cli
        note = ('learned routing is unavailable for this project right now: its project service '
                'did not answer; the default route was used')
        for reason in ('history_service_unavailable', 'service_refused_unavailable'):
            with self.subTest(reason=reason), mock.patch(
                    'codex_agents.client_runtime.owner_learning_client', side_effect=HistoryError(reason)):
                status, route, start = self.cli_route()
                self.assertEqual(0, status)
                self.assertEqual(self.p2.baseline['execution_configuration'], route['execution_configuration'])
                self.assertEqual(self.p2.baseline['selection'], route['selection'])
                self.assertEqual([], route['learning_candidate_digests'])
                self.assertEqual(note, route['learning_routing_note'])
                start.assert_called_once()
                with mock.patch.object(cli, '_start_project_host'):
                    self.assertEqual(route, self.p2.route())
        recovered = self.p2.route()
        self.assertEqual([self.p2.candidate['candidate_digest']], recovered['learning_candidate_digests'])
        self.assertFalse(cli._same_route(route, recovered))

    @requirements('S39C-3', why_not_scenario=WHY)
    def test_project_routing_refusals_keep_the_store_reason_at_ledger_and_cli(self):
        from codex_agents.learning_store import LedgerError
        for reason, message in (
                ('history_conflict', 'model selection candidate is ambiguous across risk variants'),
                ('history_learning_capacity', "the project's learning service refused routing exceeding its request budget"),
                ('history_not_authorized', "the project's learning service refused unauthorized routing")):
            with self.subTest(reason=reason), mock.patch(
                    'codex_agents.client_runtime.owner_learning_client', side_effect=HistoryError(reason)):
                with self.subTest(reader='ledger'):
                    with self.assertRaisesRegex(LedgerError, message):
                        self.p2.ledger.routing_candidates(self.store.project_id, self.p2.selection_slice,
                            released_candidate_digests=frozenset({self.p2.candidate['candidate_digest']}))
                with self.subTest(reader='cli'):
                    status, report, _ = self.cli_route()
                    self.assertEqual(2, status)
                    self.assertEqual(message, report['error'])
                    self.assertFalse(report['ready'])

    @requirements('S39C-5', why_not_scenario=WHY)
    def test_moved_canary_ledger_and_cli_refuse_frozen_shared_canary_after_project_rollback(self):
        import json
        from codex_agents.learning_engine import CandidateLifecycle
        from codex_agents.learning_store import LedgerError
        from codex_agents import project_learning_owner
        # Freeze the shared copy at canary_approved; the project has advanced to
        # promotion and then rollback. Neither reader may consult those old rows.
        with self.p2.ledger._connection:
            self.p2.ledger._connection.execute(
                "DELETE FROM records WHERE project_id=? AND record_type='promotion' "
                "AND json_extract(CAST(content AS TEXT),'$.action') IN ('canary_passed','promoted')",
                (self.store.project_id,))
        transitions = [json.loads(row[0]) for row in self.p2.ledger._connection.execute(
            "SELECT content FROM records WHERE project_id=? AND record_type='promotion' ORDER BY source_sequence",
            (self.store.project_id,))]
        frozen = CandidateLifecycle.restore(candidate=self.p2.candidate,
            champion_digest=self.p2.candidate['base_digest'], project_id=self.store.project_id,
            authority=None, digest_key=self.store._result_key, promotions=transitions)
        self.assertEqual('canary_approved', frozen.status)
        case = {**p1.heldout_cases()[0], 'record_id':'canary-case', 'corpus_state':'canary',
                'task_slice':self.p2.candidate['task_slice']}
        fixture_record(self.store, case, 'evaluator', 500)
        project_learning_owner.project_lifecycle(self.store, 'rollback',
            dict(candidate_digest=self.p2.candidate['candidate_digest'], evidence_digest='c'*64, observed_at_ms=600),
            authority=p2.OwnerGrantAuthority.for_state(self.p2.fixture.state), now_ms=600)
        statements = []
        self.p2.ledger._connection.set_trace_callback(statements.append)
        try:
            with mock.patch('codex_agents.client_runtime.owner_learning_client',
                    side_effect=lambda state, root, op, host_client=None, **payload: project_learning_live.project_routing(
                        self.store, payload)) as reader:
                with self.subTest(reader='ledger'):
                    with self.assertRaisesRegex(LedgerError, 'canary case does not resolve to exactly one candidate'):
                        self.p2.ledger.canary_routing_candidate(self.store.project_id, case['record_id'])
                with self.subTest(reader='cli'):
                    status, report, start = self.cli_route('learning-route-canary')
                    self.assertEqual(2, status)
                    self.assertEqual('canary case does not resolve to exactly one candidate', report['error'])
                    self.assertFalse(report['ready'])
                    start.assert_called_once()
                self.assertEqual(2, reader.call_count)
                for call in reader.call_args_list:
                    self.assertEqual('routing', call.args[2])
                    self.assertEqual('canary', call.kwargs['action'])
                    self.assertEqual(case['record_id'], call.kwargs['case_id'])
        finally:
            self.p2.ledger._connection.set_trace_callback(None)
        self.assertFalse(any('FROM records' in sql for sql in statements), statements)

    @requirements('S39C-3', 'S39C-4', why_not_scenario=WHY)
    def test_nonempty_release_registry_omitting_candidate_keeps_baseline(self):
        self.p2.release_reader.return_value = frozenset({'f'*64})
        route = self.p2.route()
        self.assertEqual(self.p2.baseline['execution_configuration'], route['execution_configuration'])
        self.assertEqual(self.p2.baseline['selection'], route['selection'])
        self.assertEqual([], route['learning_candidate_digests'])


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
    def test_ledger_canary_reads_current_project_then_refuses_completed_state(self):
        from codex_agents.learning_store import LedgerError
        self.p2.start()
        ledger = self.p2.p1.fixture.ledger
        with mock.patch('codex_agents.client_runtime.owner_learning_client',
                side_effect=lambda state, root, op, host_client=None, **payload: project_learning_live.project_routing(
                    self.store, payload)) as reader:
            self.assertEqual((self.p2.case, self.p2.candidate), ledger.canary_routing_candidate(
                self.store.project_id, self.p2.case['record_id']))
            self.assertEqual('canary', reader.call_args.kwargs['action'])
            self.p2.call('complete_canary', **self.p2.paired())
            with self.assertRaisesRegex(LedgerError, 'canary case does not resolve to exactly one candidate'):
                ledger.canary_routing_candidate(self.store.project_id, self.p2.case['record_id'])

    @requirements('S39C-6', 'L19.1', why_not_scenario=WHY)
    def test_pipeline_request_bounds_refuse_plainly_without_writes(self):
        from types import SimpleNamespace
        from tests.test_bridge import cli
        # The real assignment succeeds within its aggregate dependency budget;
        # a one-byte budget refuses before any append.
        arguments = self.p2.p1.assignment_args()
        accepted = self.p2.p1.call('assignment', **arguments)
        self.assertEqual(self.p2.p1.assignment, accepted['record'])
        before = self.store._connection.total_changes
        with mock.patch('codex_agents.learning_cycle_core.MAX_SNAPSHOT_BYTES', 1):
            with self.assertRaises(HistoryError) as refused:
                self.p2.p1.call('assignment', **arguments)
            args = SimpleNamespace(command='learning-create-evaluation-assignment',
                state_root=self.p2.p1.fixture.state_root, project_root=self.p2.p1.fixture.project_a,
                **{**arguments, 'case_ids':'cases'})
            with mock.patch.object(cli, '_start_project_host'), \
                    mock.patch.object(cli, '_json_input', return_value=arguments['case_ids']), \
                    mock.patch.object(cli, 'owner_learning_client', side_effect=lambda state, root, op, **kw:
                        self.p2.p1.call(kw['action'], **kw['arguments'])):
                report = cli._moved_learning_command(args)
        self.assertEqual('history_learning_capacity', refused.exception.reason_code)
        self.assertFalse(report['ready'])
        self.assertEqual('history_learning_capacity', report['reason_code'])
        self.assertEqual("the project's learning service refused an evaluation exceeding its request budget",
                         report['error'])
        self.assertEqual(before, self.store._connection.total_changes)

    @requirements('S39C-6', 'L19.2', why_not_scenario=WHY)
    def test_pipeline_records_each_step_in_dependency_order(self):
        import json
        self.p2.promote()
        rows = [(json.loads(row[0]), row[1]) for row in self.store._connection.execute(
            'SELECT content,source_sequence FROM records ORDER BY source_sequence')]
        def sequences(kind):
            return [seq for record, seq in rows if record['record_type'] == kind]
        self.assertTrue(sequences('evaluation_assignment'))
        self.assertTrue(sequences('evaluation_trial'))
        self.assertTrue(sequences('comparison'))
        self.assertLess(max(sequences('evaluation_assignment')), min(sequences('evaluation_trial')))
        self.assertLess(max(sequences('evaluation_trial')), min(sequences('comparison')))
        transitions = [(record['action'], seq) for record, seq in rows if record['record_type'] == 'promotion']
        self.assertEqual(['evaluated', 'canary_started', 'canary_passed', 'promoted'],
                         [action for action, _ in transitions])
        self.assertLess(max(sequences('comparison')), transitions[0][1])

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
