"""Decision 908: real project/account transactions, synthetic native enrollment only."""
from contextlib import ExitStack, contextmanager
from copy import copy
import hashlib
import json
from pathlib import Path
import shutil
import time
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_record_context as rc
from codex_agents import collector_client, learning_store, project_history, project_takeover, takeover_owner
from codex_agents.account_cleanup import release_capacity
from codex_agents.health_monitor import CheckContext
from codex_agents.learning_contracts import canonical_json, keyed_digest
from codex_agents.orchestration_api import OrchestrationRequest, OrchestrationScope, SCOPE_FIELDS
from codex_agents.owned_execution import OwnedExecutionKey
from codex_agents.terminal_delivery import TerminalSubmissionInput


class StaleBindingTests(rc.RecordedContextFixture):
    __why_not_scenario__ = 'Real isolated stores and update owner operations; only native enrollment/custody is synthetic.'

    def setUp(self):
        # Fixture (D1679, 109-A): the installed-engine fixture is built once per process, by whichever test needs it first,
        # and records the package version current at that moment. Built under the 0.8.78 patch below it records 0.8.78
        # while the validator still reads the real version, so the module failed whenever it ran first in a process.
        # Build it before the patch; the patched modules and every assertion are unchanged.
        from tests import helper_pins
        for slot in range(3):   # nested fixtures take up to three slots
            helper_pins._fixed_fixture(slot)
        self.old_digest = collector_client.COLLECTOR_RUNTIME_DIGEST
        with ExitStack() as stack:
            for module in (collector_client, learning_store, project_history, project_takeover):
                stack.enter_context(mock.patch.object(module, 'PACKAGE_VERSION', '0.8.78'))
            super().setUp()
        self.ledger = self.fixture.ledger
        self.key = self.fixture.key
        self.handle_digest = keyed_digest(self.key, self.binding.run_handle)

    def sibling(self):
        """A second real recorded run in these same account/project stores."""
        from tests import test_account_claim_operation as operations
        from codex_agents.account_service import AccountOwnerViews
        original = self.fixture.base

        def shared_account(case):
            case.fixture = copy(original.fixture)
            case.fixture.assignment = {**original.fixture.assignment, "assignment_id": "sibling-assignment"}
            case.ledger, case.project, case.stamp = self.ledger, original.project, original.stamp
            case.handle, case.launch = original.handle, original.launch
            case.request = lambda identity, payload=None: operations.AccountClaimOperationTests.request(
                case, "sibling-" + identity, payload)
            case.token = object()
            case.views = AccountOwnerViews(case.ledger)
            case.service = case.make_service()

        mkdir = Path.mkdir
        def shared_directory(path, *args, **kwargs):
            if path != self.directory:
                return mkdir(path, *args, **kwargs)

        sibling = StaleBindingTests(methodName='runTest')
        with mock.patch.object(operations.AccountClaimOperationTests, 'setUp', shared_account), \
                mock.patch.object(rc, 'seven_day_store', return_value=self.store), \
                mock.patch.object(self.store, '_allow_legacy_orchestration_reference', True), \
                mock.patch.object(Path, 'mkdir', shared_directory):
            sibling.setUp()
        self.addCleanup(sibling.doCleanups)
        return sibling

    def adopt_again(self):
        self.store.close()
        self.ledger.close()
        with self.successor():
            self.operations.adopt_ledger(self.intent)
            self.fixture.store = project_history.ProjectHistory(self.target, self.binding.project_id,
                result_key=self.key, result_capacity=self.capacity, orchestration_limits=self.orchestration_limits,
                result_clock_ms=lambda: self.fixture.base.stamp)
            self.ledger = learning_store.LearningLedger(self.operations.state)
            self.addCleanup(self.ledger.close)

    def binding_state(self):
        return self.ledger._connection.execute('SELECT binding_state FROM host_run_bindings WHERE handle_digest=?',
                                                (self.handle_digest,)).fetchone()[0]

    def release(self, *, acknowledge=False):
        self.submission = TerminalSubmissionInput(self.base.base.registration, self.base.grant.registration_digest,
            self.delivery.record_id, self.delivery.record_content_digest, self.delivery.result_digest)
        options = dict(runtime_digest=self.old_digest, caller_scope='a' * 64, submission=self.submission,
            storage_binding=self.fixture.scope, storage_evidence=self.base.base.evidence,
            terminal_evidence=self.store.attest_terminal_delivery(self.binding))
        receipt = self.ledger._accept_project_terminal(self.binding.project_id, **options)
        self.store.acknowledge_account_terminal(self.binding, canonical_json(receipt))
        snapshot = dict(key=OwnedExecutionKey(self.binding.project_id, self.handle_digest, self.binding.run_id,
                                             self.binding.claim_id), deadline_ns=self.base.grant.deadline_ns)
        with mock.patch('codex_agents.project_cleanup._cleanup_snapshot', return_value=snapshot):
            cleanup = self.store.issue_cleanup(self.fixture.scope, registry=None, custody=None)
            released = release_capacity(self.ledger, self.binding.project_id, **options, cleanup_evidence=cleanup,
                                        before_commit=lambda: None)
            if acknowledge:
                self.store.record_account_release(self.fixture.scope, canonical_json(released), registry=None, custody=None)
        return released

    def close_completed(self, *, request_id='fixture-close'):
        scope = OrchestrationScope(**{name: getattr(self.binding, name) for name in SCOPE_FIELDS})
        owner = self.store._orchestration_owner()
        snapshot = owner._current(scope, self.binding.orchestration_handle)['snapshot']
        request = OrchestrationRequest(1, 'orchestration.close', request_id, scope,
            dict(orchestration_handle=self.binding.orchestration_handle, expected_sequence=snapshot['sequence'],
                 status='completed', goal_tokens_used=None, goal_time_used_seconds=None))
        owner.apply(request, client_version=self.host_class, before_commit=lambda: None)

    def legacy_pending(self):
        # Preserve the 0.8.78 shape even once the normal release path is repaired.
        self.ledger._connection.execute("UPDATE host_run_bindings SET binding_state='pending',consumed_at_ms=NULL "
                                        'WHERE handle_digest=?', (self.handle_digest,))
        self.ledger._connection.execute("UPDATE run_holds SET state='held',release_kind=NULL,released_at_ms=NULL,"
                                        'receipt=NULL,evidence=NULL '
                                        "WHERE kind='binding' AND identity=?", (self.handle_digest,))

    @contextmanager
    def successor(self):
        with ExitStack() as stack:
            for module in (collector_client, learning_store, project_history, project_takeover, takeover_owner):
                stack.enter_context(mock.patch.object(module, 'COLLECTOR_RUNTIME_DIGEST', 'b' * 64))
            stack.enter_context(mock.patch('codex_agents.runtime_lineage.release_versions',
                                          return_value={self.old_digest: '0.8.78'}))
            yield

    def update(self, *, empty_project=False):
        self.capacity, self.orchestration_limits = self.store._result_capacity, self.store._orchestration_limits
        state = self.ledger.state
        target = state.root / 'projects' / self.binding.project_id
        self.store.close()
        self.ledger.close()
        target.parent.mkdir(mode=0o700, exist_ok=True)
        if empty_project:
            target.mkdir(mode=0o700)
            with mock.patch.object(project_history, 'PACKAGE_VERSION', '0.8.78'):
                project_history.ProjectHistory(target, self.binding.project_id, result_key=self.key,
                    result_capacity=self.store._result_capacity).close()
        else:
            shutil.copytree(self.directory, target)
        intent = dict(takeover_id='1' * 32, project_id=self.binding.project_id, recorded_at_ms=self.fixture.base.stamp,
            updated_at_ms=self.fixture.base.stamp, schema_version=1, phase='store_adopting', root_digest='d' * 64,
            prior_authorization='', runs_unlisted=0,
            predecessor_collector=dict(version='0.8.78', digest=self.old_digest),
            predecessor_service=dict(version='0.8.78', digest=self.old_digest, entry_b64='b2xkL2NsaS5weQ=='),
            successor=dict(version=collector_client.PACKAGE_VERSION, digest='b' * 64), runs=[])
        operations = takeover_owner.OwnerOperations(state, __file__, state.root, lambda: None)
        self.operations, self.intent, self.target = operations, intent, target
        with self.successor():
            operations.adopt_project(intent)
            operations.adopt_ledger(intent)
            self.fixture.store = project_history.ProjectHistory(target, self.binding.project_id, result_key=self.key,
                result_capacity=self.store._result_capacity, orchestration_limits=self.store._orchestration_limits,
                result_clock_ms=lambda: self.fixture.base.stamp)
            self.ledger = learning_store.LearningLedger(state)
            self.addCleanup(self.ledger.close)

    def findings(self, *, all_runs=False):
        from codex_agents import health_holds, health_spiral
        self.fixture.base.stamp += 86_400_001
        context = CheckContext(time.monotonic() + 5, self.fixture.base.stamp, 60_000)
        check = health_spiral.SpiralCheck(self.directory / 'records', self.binding.project_id,
            ledger=lambda context, read: read(self.ledger._connection))
        found = check.run(context)
        found += health_holds.HoldsCheck(None, sweep_interval_seconds=60).check_project(
            self.store._connection, self.binding.project_id, context, self.key)
        return [f for f in found if all_runs or f.reason_code != 'run_stalled' or f.subject == self.binding.run_id]

    @requirements('STALE-BINDING-908')
    def test_recorded_project_result_and_normal_account_release_consume_the_binding(self):
        self.recorded()
        self.release(acknowledge=True)
        self.assertEqual('terminal', self.binding_state())

    @requirements('STALE-BINDING-908')
    def test_update_repairs_a_recorded_completed_0878_run_and_later_status_is_clean(self):
        self.recorded()
        self.release(acknowledge=True)
        self.close_completed()
        self.legacy_pending()
        self.update()
        for _ in range(2):
            found = self.findings()
            self.assertFalse({'run_stalled', 'orchestration_close_blocked'} & {f.reason_code for f in found}, found)
            from tests.test_health_hygiene import classify
            self.assertEqual([], classify(found)['attention'])  # the learning-status health projection, on a later pass too
        self.assertEqual('terminal', self.binding_state())
        self.assertTrue(self.store._orchestration_owner()._account_released(self.binding))

    @requirements('STALE-BINDING-908')
    def test_update_recovers_a_release_ack_lost_after_project_record_and_allows_idle_close(self):
        self.recorded()
        self.release()  # interrupted after account commit, before the project's release ACK
        self.legacy_pending()
        self.update()
        self.assertTrue(self.store._orchestration_owner()._account_released(self.binding))
        self.fixture.base.stamp += 86_400_001
        self.assertEqual(1, self.store._orchestration_owner().end_idle(self.fixture.base.stamp))
        self.assertEqual('terminal', self.binding_state())
        self.assertFalse({'run_stalled', 'orchestration_close_blocked'} & {f.reason_code for f in self.findings()})

    @requirements('STALE-BINDING-908')
    def test_a_live_pending_run_is_not_settled_and_still_alarms(self):
        self.open_and_consume()
        self.update()
        self.assertEqual('pending', self.binding_state())
        self.assertIn('run_stalled', {f.reason_code for f in self.findings()})

    @requirements('STALE-BINDING-908')
    def test_a_project_that_does_not_know_the_account_run_cannot_settle_it(self):
        self.recorded()
        self.release(acknowledge=True)
        self.legacy_pending()
        self.update(empty_project=True)
        self.assertEqual('pending', self.binding_state())
        self.assertIn('run_stalled', {f.reason_code for f in self.findings()})

    @requirements('STALE-BINDING-908')
    def test_a_recorded_terminal_without_account_cleanup_remains_pending(self):
        self.recorded()
        self.update()
        self.assertEqual('pending', self.binding_state())
        self.assertFalse(self.store._orchestration_owner()._account_released(self.binding))
        self.assertIn('run_stalled', {f.reason_code for f in self.findings()})

    @requirements('STALE-BINDING-908')
    def test_one_row_pages_advance_past_unknown_runs_and_replay_keeps_the_same_release(self):
        from codex_agents import pending_binding_reconcile
        self.recorded()
        self.release()
        self.legacy_pending()
        self.ledger._connection.execute(
            'INSERT INTO host_run_bindings(project_id,handle_digest,run_id,assignment_digest,task_digest,route_digest,'
            'configuration_digest,client_version,created_at_ms,expires_at_ms,binding_state) '
            "VALUES(?,?,'unknown-run',?,?,?,?,?,0,9999999999999,'pending')",
            (self.binding.project_id, '0' * 64, 'a' * 64, 'b' * 64, 'c' * 64, 'd' * 64, 'bridge-v1'))
        self.assertLess('0' * 64, self.handle_digest)
        with mock.patch.object(pending_binding_reconcile, 'PAGE_ROWS', 1):
            self.update()
        self.assertEqual('terminal', self.binding_state())
        original = self.store.account_release_receipt(self.fixture.scope)
        self.assertEqual('pending', self.ledger._connection.execute(
            "SELECT binding_state FROM host_run_bindings WHERE handle_digest=?", ('0' * 64,)).fetchone()[0])
        with self.successor():
            cursor = ''
            while cursor is not None:
                cursor = pending_binding_reconcile.reconcile_page(self.ledger, self.store, after=cursor)
        self.assertEqual(original, self.store.account_release_receipt(self.fixture.scope))
        row = self.ledger._connection.execute("SELECT state,release_kind,evidence FROM run_holds "
            "WHERE kind='binding' AND identity=?", (self.handle_digest,)).fetchone()
        self.assertEqual(('released', 'consumed'), tuple(row)[:2])
        self.assertIn(self.delivery.record_id, row['evidence'])

    @requirements('STALE-BINDING-908')
    def test_corrupt_project_record_does_not_block_neighbor_repair_and_still_alarms(self):
        self.recorded()
        self.release(acknowledge=True)
        self.close_completed()
        self.legacy_pending()
        corrupt = self.sibling()
        def sibling_request(version, op, request_id, *args):
            return OrchestrationRequest(version, op, "sibling-" + request_id, *args)
        result = {**rc.result(), "assignment_id": corrupt.assigned["assignment_id"]}
        with mock.patch.object(rc.provenance, "OrchestrationRequest", side_effect=sibling_request), \
                mock.patch.object(rc, "result", return_value=result):
            corrupt.recorded()
        corrupt.release(acknowledge=True)
        corrupt.close_completed(request_id='corrupt-close')
        corrupt.legacy_pending()
        good, corrupt = sorted((self, corrupt), key=lambda case: case.handle_digest, reverse=True)
        self.assertLess(corrupt.handle_digest, good.handle_digest)
        from codex_agents.service_record import _receipt_id
        receipt_id = _receipt_id(self.store, corrupt.binding)
        receipt = json.loads(self.store.record(receipt_id).content)
        # A valid record of the wrong kind at the admission identity reaches the receipt decoder's KeyError.
        wrong = json.loads(self.store.record(receipt['event_record_id']).content)
        wrong['record_id'] = receipt_id
        raw = canonical_json(wrong)
        self.store._connection.execute('UPDATE records SET record_type=?,content=?,content_digest=? WHERE record_id=?',
            (wrong['record_type'], raw, hashlib.sha256(raw).hexdigest(), receipt_id))
        good.update()
        self.assertEqual('terminal', good.binding_state())
        self.assertEqual('pending', good.ledger._connection.execute(
            'SELECT binding_state FROM host_run_bindings WHERE handle_digest=?', (corrupt.handle_digest,)).fetchone()[0])
        self.assertIn(corrupt.binding.run_id, {f.subject for f in good.findings(all_runs=True) if f.reason_code == 'run_stalled'})
        self.assertNotIn(good.binding.run_id, {f.subject for f in good.findings(all_runs=True) if f.reason_code == 'run_stalled'})

    @requirements('STALE-BINDING-908')
    def test_busy_offline_history_skips_repair_without_blocking_ledger_adoption(self):
        from codex_agents.history_contracts import HistoryError
        from codex_agents import project_service
        self.recorded()
        self.release(acknowledge=True)
        self.close_completed()
        self.legacy_pending()
        original = project_service.open_offline_history
        calls = []
        def busy_only_during_ledger(*args, **kwargs):
            calls.append(None)
            if len(calls) == 2:
                raise HistoryError('history_writer_busy')
            return original(*args, **kwargs)
        with mock.patch.object(project_service, 'open_offline_history', side_effect=busy_only_during_ledger):
            self.update()
        self.assertEqual(2, len(calls))
        self.assertEqual('pending', self.binding_state())
        self.assertIn('run_stalled', {f.reason_code for f in self.findings()})
        self.assertEqual(learning_store.LEDGER_SCHEMA_VERSION,
                         self.ledger._connection.execute('PRAGMA user_version').fetchone()[0])

    @requirements('STALE-BINDING-908')
    def test_update_row_budget_resumes_after_unrepairable_rows_and_replay_is_idempotent(self):
        from codex_agents import pending_binding_reconcile
        self.recorded()
        self.release()
        self.close_completed()
        self.legacy_pending()
        # Two unrepairable rows sort before the real repairable one.
        for digest in ('0' * 64, '0' * 63 + '1'):
            self.ledger._connection.execute(
                'INSERT INTO host_run_bindings(project_id,handle_digest,run_id,assignment_digest,task_digest,route_digest,'
                'configuration_digest,client_version,created_at_ms,expires_at_ms,binding_state) '
                "VALUES(?,?,?, ?,?,?,?, ?,0,9999999999999,'pending')",
                (self.binding.project_id, digest, 'unknown-' + digest, 'a' * 64, 'b' * 64, 'c' * 64, 'd' * 64, 'bridge-v1'))
        self.assertLess('0' * 63 + '1', self.handle_digest)
        with mock.patch.object(pending_binding_reconcile, 'MAX_UPDATE_ROWS', 2, create=True):
            self.update()
            self.assertEqual('pending', self.binding_state())
            self.assertFalse(self.store._orchestration_owner()._account_released(self.binding))
            self.adopt_again()
            self.assertEqual('terminal', self.binding_state())
            original = self.store.account_release_receipt(self.fixture.scope)
            self.adopt_again()
            self.assertEqual('terminal', self.binding_state())
            self.assertEqual(original, self.store.account_release_receipt(self.fixture.scope))
        self.assertEqual(2, self.ledger._connection.execute(
            "SELECT COUNT(*) FROM host_run_bindings WHERE binding_state='pending' AND handle_digest IN (?,?)",
            ('0' * 64, '0' * 63 + '1')).fetchone()[0])
