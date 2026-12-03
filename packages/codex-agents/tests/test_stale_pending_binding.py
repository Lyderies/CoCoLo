"""Decision 908: real project/account transactions, synthetic native enrollment only."""
from contextlib import ExitStack, contextmanager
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
        self.old_digest = collector_client.COLLECTOR_RUNTIME_DIGEST
        with ExitStack() as stack:
            for module in (collector_client, learning_store, project_history, project_takeover):
                stack.enter_context(mock.patch.object(module, 'PACKAGE_VERSION', '0.8.78'))
            super().setUp()
        self.ledger = self.fixture.ledger
        self.key = self.fixture.key
        self.handle_digest = keyed_digest(self.key, self.binding.run_handle)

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

    def close_completed(self):
        scope = OrchestrationScope(**{name: getattr(self.binding, name) for name in SCOPE_FIELDS})
        owner = self.store._orchestration_owner()
        snapshot = owner._current(scope, self.binding.orchestration_handle)['snapshot']
        request = OrchestrationRequest(1, 'orchestration.close', 'fixture-close', scope,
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
        with self.successor():
            operations.adopt_project(intent)
            operations.adopt_ledger(intent)
            self.fixture.store = project_history.ProjectHistory(target, self.binding.project_id, result_key=self.key,
                result_capacity=self.store._result_capacity, orchestration_limits=self.store._orchestration_limits,
                result_clock_ms=lambda: self.fixture.base.stamp)
            self.ledger = learning_store.LearningLedger(state)
            self.addCleanup(self.ledger.close)

    def findings(self):
        from codex_agents import health_holds, health_spiral
        self.fixture.base.stamp += 86_400_001
        context = CheckContext(time.monotonic() + 5, self.fixture.base.stamp, 60_000)
        check = health_spiral.SpiralCheck(self.directory / 'records', self.binding.project_id,
            ledger=lambda context, read: read(self.ledger._connection))
        found = check.run(context)
        found += health_holds.HoldsCheck(None, sweep_interval_seconds=60).check_project(
            self.store._connection, self.binding.project_id, context, self.key)
        return [f for f in found if f.reason_code != 'run_stalled' or f.subject == self.binding.run_id]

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
