"""S37g real owner transactions and authorizers; socket-free native transport substitute."""
from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.learning_support import assignment
from tests.test_project_history import PROJECT_A
from codex_agents import client_runtime, project_takeover
from codex_agents.history_contracts import HistoryError
from codex_agents.orchestration_api import (ORCHESTRATION_OPERATIONS, OrchestrationLimits, OrchestrationRequest,
    OrchestrationScope, decode_orchestration_response, encode_orchestration_request, orchestration_request_digest)
from codex_agents.orchestration_service import OrchestrationAuthorization, OrchestrationService
from codex_agents.project_history import ProjectHistory
from codex_agents.result_contracts import MAX_RESULT_BODY_BYTES, ResultCapacity, ResultLeaseBinding
from codex_agents.service_host import ProjectServiceHost

A, B, C = ('a' * 64, 'b' * 64, 'c' * 64)


class CloseAfterUpdateTests(unittest.TestCase):
    __why_not_scenario__ = 'Real sealed lifecycle and both service authorizers; substituted native transport only.'
    host_class = 'codex-host-v1'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='s37g-', dir='/tmp')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve() / 'history'
        self.directory.mkdir(mode=0o700)
        self.now = 1000
        self.releases = {A: '0.8.65', B: '0.8.66', C: '0.8.67'}
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(self.build_identity(A))
        self.runtime = A
        self.scope = OrchestrationScope(PROJECT_A, 'primary', A, 'supervisor', 1)
        self.store = self.open_history()
        self.addCleanup(lambda: self.store.close())
        self.token = object()
        self.entry = SimpleNamespace(kind='project', enrolled=SimpleNamespace(role='host', host_client=self.host_class))
        self.host = ProjectServiceHost.__new__(ProjectServiceHost)
        self.host._scope = self.scope
        self.host._frontend = mock.Mock()
        self.host._frontend.context.side_effect = lambda token: self.entry if token is self.token else None
        self.host._stored = lambda read: read(SimpleNamespace(adopted_orchestration_scope=lambda *args:
            project_takeover.adopted_orchestration_scope(self.store, *args)))
        self.service = self.make_service()
        self.opened = self.call('open', {}, 'open')['current']['snapshot']
        self.handle = self.opened['orchestration_handle']

    @contextmanager
    def build_identity(self, digest):
        from codex_agents import collector_client, project_history
        with ExitStack() as stack:
            for module in (collector_client, project_history, project_takeover, client_runtime):
                stack.enter_context(mock.patch.object(module, 'COLLECTOR_RUNTIME_DIGEST', digest))
                if hasattr(module, 'PACKAGE_VERSION'):
                    stack.enter_context(mock.patch.object(module, 'PACKAGE_VERSION', self.releases[digest]))
            stack.enter_context(mock.patch('codex_agents.runtime_lineage.release_versions', return_value=self.releases))
            yield

    def open_history(self, takeover=None):
        return ProjectHistory(self.directory, PROJECT_A, result_key=b'j' * 32,
            result_capacity=ResultCapacity(8, 4 * MAX_RESULT_BODY_BYTES, 60_000, 120_000),
            result_clock_ms=lambda: self.now, orchestration_limits=OrchestrationLimits(8, 12),
            allow_schema_upgrade=True, takeover=takeover)

    def make_service(self, authorizer=None):
        service = OrchestrationService(PROJECT_A, self.runtime, lambda: self.store,
            authorizer=authorizer or self.host._authorize_orchestration, close_history=False)
        self.addCleanup(service.close)
        return service

    def update(self, digest=B, *, record=True):
        old = self.runtime
        self.store.close()
        self.stack.close()
        self.stack.enter_context(self.build_identity(digest))
        self.runtime = digest
        intent = dict(takeover_id=digest[:32], project_id=self.scope.project_id, recorded_at_ms=self.now,
            predecessor_service=dict(version=self.releases[old], digest=old),
            successor=dict(version=self.releases[digest], digest=digest), runs=[])
        self.store = self.open_history(intent if record else None)
        self.host._scope = replace(self.scope, runtime_digest=digest)
        self.service = self.make_service()

    def payload(self, **extra):
        return dict(orchestration_handle=self.handle, expected_sequence=self.opened['sequence'], **extra)

    def close_payload(self, **extra):
        return self.payload(status='completed', goal_tokens_used=None, goal_time_used_seconds=None) | extra

    def call(self, op, payload, identity='request', scope=None, service=None):
        request = OrchestrationRequest(1, 'orchestration.' + op, identity, scope or self.scope, payload)
        return decode_orchestration_response((service or self.service).handle(
            encode_orchestration_request(request), self.token), request)

    def records(self):
        # Decision 640 permits only the trusted clock-floor cell to change on a refusal.
        records = {}
        for (name,) in self.store._connection.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            columns = [row[1] for row in self.store._connection.execute('PRAGMA table_info(' + name + ')')
                       if name != 'result_identity' or row[1] != 'last_observed_at_ms']
            records[name] = [tuple(r) for r in self.store._connection.execute(
                'SELECT ' + ','.join(columns) + ' FROM ' + name + ' ORDER BY rowid')]
        return records

    def refused(self, code, action):
        before = self.records()
        with self.assertRaises(HistoryError) as caught:
            action()
        self.assertEqual(code, caught.exception.reason_code)
        self.assertEqual(before, self.records())

    @contextmanager
    def transport(self, candidates):
        outer = self
        class Client:
            def __init__(self, endpoint, scope, **kwargs):
                self.scope = scope
            def call(self, operation, payload, *, request_id):
                return outer.call(operation.removeprefix('orchestration.'), payload, request_id, self.scope)
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(client_runtime, 'CollectorPaths', return_value=object()))
            stack.enter_context(mock.patch.object(client_runtime, 'read_runtime_hint',
                return_value=(self.host._scope, Path('/control'), Path('/project'))))
            enrolled = stack.enter_context(mock.patch.object(client_runtime, 'enroll_clients'))
            stack.enter_context(mock.patch.object(client_runtime, 'OrchestrationClient', Client))
            stack.enter_context(mock.patch.object(client_runtime, 'read_earlier_runtimes', return_value=candidates, create=True))
            yield enrolled

    def cli(self, op='close', **kwargs):
        return client_runtime.orchestration_client('/unused', '/unused', 'orchestration.' + op,
            host_client=self.host_class, orchestration_handle=self.handle, request_id='cli-close',
            **(({'status': 'completed'} if op == 'close' else {}) | kwargs))

    @requirements('S37-R8b-1')
    def test_R8b_1_close_after_update_active(self):
        self.update()
        before = self.records()
        with self.transport([A]):
            result = self.cli()
        self.assertTrue(result['opened_before_update'])
        self.assertEqual(self.opened['sequence'] + 1, result['sequence'])
        self.assertEqual('completed', result['status'])
        for table in ('project_orchestration_checkpoints', 'project_orchestration_requests'):
            self.assertEqual(len(before[table]) + 1, len(self.records()[table]))
        hold = self.store._connection.execute("SELECT state,release_kind,evidence FROM project_holds WHERE kind='orchestration'").fetchone()
        self.assertEqual(('released', 'closed', 'primary'), (hold[0], hold[1], json.loads(hold[2])['by']))

    @requirements('S37-R8b-1')
    def test_R8b_1_close_after_update_paused(self):
        self.opened = self.call('pause', self.payload(), 'pause')['current']['snapshot']
        self.test_R8b_1_close_after_update_active()

    @requirements('S37-R8b-1')
    def test_R8b_1_close_after_update_two_updates(self):
        self.update()
        self.update(C)
        with self.transport([B, A]):
            self.assertTrue(self.cli()['opened_before_update'])

    @requirements('S37-R8b-2', 'S37-R8b-13')
    def test_R8b_2_unfinished_reserved_and_claim_pending(self):
        binding = ResultLeaseBinding(**self.scope.as_data(), orchestration_handle=self.handle,
            run_handle='hrn_' + '1' * 48, run_id='run:' + '1' * 64, attempt=1,
            claim_request_id='claim-1', claim_request_digest='e' * 64)
        self.store.reserve_result_lease(binding, assignment())
        self.update()
        self.now += 1
        self.refused('history_orchestration_pending', lambda: self.call('close', self.close_payload()))
        self.assertEqual(self.now, self.store._connection.execute(
            'SELECT last_observed_at_ms FROM result_identity').fetchone()[0])
        self.store.arm_result_lease(binding)
        self.refused('history_orchestration_pending', lambda: self.call('close', self.close_payload()))
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_pending'):
                self.cli()

    @requirements('S37-R8b-3')
    def test_R8b_3_provenance_and_revocation(self):
        self.update()
        for scope in (replace(self.scope, primary_session_id='another'), replace(self.scope, supervisor_instance_id='another'),
                      replace(self.scope, supervisor_generation=2)):
            self.refused('history_not_authorized', lambda: self.call('close', self.close_payload(), scope=scope))
        count = 0
        def revoke(request, token):
            nonlocal count
            count += 1
            return self.host._authorize_orchestration(request, token) if count == 1 else None
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload(), service=self.make_service(revoke)))
        self.store._connection.execute('UPDATE takeover_record SET predecessor_version=?', ('0.0.1',))
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload()))
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                self.cli()

        self.store._connection.execute('UPDATE takeover_record SET predecessor_version=?', (self.releases[A],))
        with self.transport([A]):
            self.assertTrue(self.cli()['ready'])

    @requirements('S37-R8b-4')
    def test_R8b_4_only_close_retries(self):
        self.update()
        for op in ('status', 'checkpoint', 'pause', 'resume'):
            with self.transport([A]) as enrolled:
                with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                    self.cli(op)
                self.assertEqual(1, enrolled.call_count)
        with self.transport(['d' * 64, A]) as enrolled:
            self.assertTrue(self.cli()['ready'])
            self.assertEqual(3, enrolled.call_count)

    @requirements('S37-R8b-5')
    def test_R8b_5_exact_replay_after_another_update(self):
        self.update()
        with self.transport([A]):
            first = self.cli(expected_sequence=1)
        self.update(C)
        before = self.records()
        with self.transport([B, A]):
            again = self.cli(expected_sequence=1)
            self.assertTrue(again['known'])
            self.assertEqual(first['receipt'], again['receipt'])
            for extra in ({'goal_tokens_used': 1}, {'goal_time_used_seconds': 1}, {'status': 'failed'}, {'expected_sequence': 2}):
                with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_conflict'):
                    self.cli(**({'expected_sequence': 1} | extra))
        self.assertEqual(before, self.records())
        self.refused('history_orchestration_state', lambda: self.call('close', self.close_payload(expected_sequence=2), 'new'))

    @requirements('S37-R8b-7')
    def test_R8b_7_strict_decoder(self):
        for op in ('status', 'close'):
            payload = {'orchestration_handle': self.handle} if op == 'status' else self.close_payload()
            request = OrchestrationRequest(1, 'orchestration.' + op, op, self.scope, payload)
            value = json.loads(self.service.handle(encode_orchestration_request(request), self.token))
            value['result']['current']['snapshot']['scope']['runtime_digest'] = B
            with self.assertRaisesRegex(HistoryError, 'history_invalid_response'):
                decode_orchestration_response(json.dumps(value).encode(), request)

    @requirements('S37-R8b-8')
    def test_R8b_8_hint_chain(self):
        self.update()
        self.update(C)
        self.assertEqual([B, A], project_takeover.earlier_runtime_chain(self.store))
        self.store._connection.execute('UPDATE takeover_record SET successor_digest=?,successor_version=? WHERE predecessor_digest=?', (C, self.releases[C], A))
        self.assertEqual([B, A], project_takeover.earlier_runtime_chain(self.store))
        self.store._connection.execute('UPDATE takeover_record SET successor_digest=? WHERE predecessor_digest=?', (A, A))
        self.assertEqual([B], project_takeover.earlier_runtime_chain(self.store))

    @requirements('S37-R8b-9')
    def test_R8b_9_plain_words(self):
        from codex_agents.refusal_steps import EXACT
        self.assertIn('24 idle hours', EXACT['history_orchestration_other_scope'])
        self.assertEqual("This change does not fit the orchestration's current state or recorded usage. Nothing was changed. "
                         'Run learning-orchestration-status to check it.', EXACT['history_orchestration_state'])
        self.update()
        with self.transport([A]):
            self.assertTrue(self.cli()['opened_before_update'])

    @requirements('S37-R8b-10')
    def test_R8b_10_restore_retained_history_and_before_copy(self):
        self.update(record=False)
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload()))
        self.refused('history_orchestration_other_scope', lambda: self.call('close', self.close_payload(), scope=self.host._scope))
        with self.store._transaction():
            project_takeover.adopt_project(self.store, dict(takeover_id='b' * 32, project_id=PROJECT_A,
                recorded_at_ms=self.now, predecessor_service=dict(version=self.releases[A], digest=A),
                successor=dict(version=self.releases[B], digest=B), runs=[]))
        with self.transport([A]):
            self.assertTrue(self.cli()['ready'])

    @requirements('S37-R8b-11')
    def test_R8b_11_missing_pre_B4t_link(self):
        self.update(record=False)
        self.update(C)
        self.assertEqual([B], project_takeover.earlier_runtime_chain(self.store))
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload()))
        with self.transport([B, A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                self.cli()

    @requirements('S37-R8b-12')
    def test_R8b_12_forgery_and_identity(self):
        from codex_agents.hosts import OWNER_CLIENT
        self.update()
        for kind, role, host in (('control', 'host', self.host_class), ('driver', 'host', self.host_class),
                                ('project', 'child', self.host_class), ('project', 'host', OWNER_CLIENT)):
            self.entry = SimpleNamespace(kind=kind, enrolled=SimpleNamespace(role=role, host_client=host))
            self.refused('history_not_authorized', lambda: self.call('close', self.close_payload()))
        self.entry = SimpleNamespace(kind='project', enrolled=SimpleNamespace(role='host', host_client=self.host_class))
        with self.transport(['d' * 64]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                self.cli()

    @requirements('S37-R8b-13')
    def test_R8b_13_serialized_close_and_dispatch(self):
        self.update()
        owner = self.store._orchestration_owner()
        original, observed = owner.__class__._unfinished, []
        def unfinished(instance, scope, handle, **kwargs):
            observed.append((scope, instance._db.in_transaction))
            return original(instance, scope, handle, **kwargs)
        with mock.patch.object(owner.__class__, '_unfinished', unfinished), self.transport([A]):
            self.assertTrue(self.cli()['ready'])
        self.assertEqual([(self.scope, True)], observed)
        self.refused('history_orchestration_other_scope', lambda: owner.active_for(SimpleNamespace(**self.host._scope.as_data(), orchestration_handle=self.handle)))

    @requirements('S37-R8b-14')
    def test_R8b_14_usage_and_limits(self):
        self.opened = self.call('checkpoint', self.payload(goal_tokens_used=10, goal_time_used_seconds=2), 'usage')['current']['snapshot']
        self.update()
        self.refused('history_orchestration_state', lambda: self.call('close', self.close_payload(goal_tokens_used=9)))
        with self.transport([A]):
            result = self.cli()
        self.assertEqual(10, result['goal_tokens_used'])
        self.assertEqual(0, self.store._orchestration_owner()._open_count())

    @requirements('S37-R8b-15')
    def test_R8b_15_status_and_rollover(self):
        self.update()
        self.assertIsNone(self.call('status', {'orchestration_handle': self.handle})['receipt'])
        rolled = self.call('rollover', self.payload(cause='session', session_id='s1', next_session_id='s2'), 'roll')
        self.assertTrue(rolled['rolled_over'])
        self.assertEqual(self.scope.as_data(), rolled['current']['snapshot']['scope'])
        self.handle = rolled['current']['snapshot']['orchestration_handle']
        with self.transport([A]):
            self.assertTrue(self.cli()['ready'])


    @requirements('S37-R8b-3')
    def test_R8b_3_corrupt_checkpoint_and_missing_predecessor(self):
        self.opened = self.call('checkpoint', self.payload(goal_tokens_used=1, goal_time_used_seconds=1), 'cp')['current']['snapshot']
        self.update()
        rows = list(self.store._connection.execute('SELECT sequence,content FROM project_orchestration_checkpoints'))
        for sequence, content in rows:
            self.store._connection.execute('UPDATE project_orchestration_checkpoints SET content=? WHERE sequence=?', (b'{}', sequence))
            self.refused('history_not_authorized', lambda: self.call('close', self.close_payload()))
            with self.transport([A]):
                with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                    self.cli()
            self.store._connection.execute('UPDATE project_orchestration_checkpoints SET content=? WHERE sequence=?', (content, sequence))
        self.store._connection.execute('PRAGMA foreign_keys=OFF')
        self.store._connection.execute('DELETE FROM project_orchestration_checkpoints WHERE sequence=1')
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload()))

    @requirements('S37-R8b-4', 'S37-R8b-14')
    def test_R8b_4_candidate_budget_and_other_reasons(self):
        import time
        self.update()
        candidates = [f'{n:064x}' for n in range(1, 18)]
        with self.transport(candidates) as enrolled:
            start = time.monotonic()
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                self.cli()
            self.assertEqual(17, enrolled.call_count)
            self.assertLess(time.monotonic() - start, 2)
        original = self.call
        seen = []
        def call(op, payload, identity='request', scope=None, service=None):
            seen.append(scope.runtime_digest)
            if scope.runtime_digest == candidates[0]:
                raise HistoryError('history_conflict')
            return original(op, payload, identity, scope, service)
        with mock.patch.object(self, 'call', side_effect=call), self.transport(candidates):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_conflict'):
                self.cli()
        self.assertEqual([B, candidates[0]], seen)

    @requirements('S37-R8b-5', 'S37-R8b-10')
    def test_R8b_5_idle_close_and_new_request(self):
        from codex_agents.orchestration_store import ORCHESTRATION_IDLE_MS
        self.update(record=False)
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                self.cli()
        self.now += ORCHESTRATION_IDLE_MS
        self.assertEqual(1, self.store._orchestration_owner().end_idle(self.now))
        self.assertEqual('interrupted_unattended', self.store._connection.execute(
            "SELECT release_kind FROM project_holds WHERE kind='orchestration'").fetchone()[0])
        # A local rerun can establish authority, but cannot reopen the terminal row.
        with self.store._transaction():
            project_takeover.adopt_project(self.store, dict(takeover_id=B[:32], project_id=PROJECT_A,
                recorded_at_ms=self.now, predecessor_service=dict(version=self.releases[A], digest=A),
                successor=dict(version=self.releases[B], digest=B), runs=[]))
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_state'):
                self.cli()

    @requirements('S37-R8b-2')
    def test_R8b_2_unfinished_orphan_consumption(self):
        self.update()
        grant = json.dumps({'protocol_version': 1, 'grant': {'binding': {'orchestration_handle': self.handle}}},
                           sort_keys=True, separators=(',', ':')).encode()
        self.store._connection.execute('PRAGMA foreign_keys=OFF')
        self.store._connection.execute('INSERT INTO project_execution_consumptions VALUES(?,?,?,?,?)',
            (PROJECT_A, 'clm-orphan', 'reg-orphan', grant, 1))
        self.refused('history_incompatible', lambda: self.call('close', self.close_payload()))
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_incompatible'):
                self.cli()

    @requirements('S37-R8b-2')
    def test_R8b_2_unfinished_other_scope_lease(self):
        from codex_agents import orchestration_store
        binding = ResultLeaseBinding(**replace(self.scope, supervisor_instance_id='foreign').as_data(),
            orchestration_handle=self.handle, run_handle='hrn_' + '2' * 48, run_id='run:' + '2' * 64,
            attempt=1, claim_request_id='claim-foreign', claim_request_digest='e' * 64)
        # An authentic inconsistent retained lease: bypass only the admission-time state guard, then run the full close check.
        with mock.patch.object(orchestration_store.OrchestrationOwner, 'active_for'):
            self.store.reserve_result_lease(binding, assignment())
        self.update()
        self.refused('history_conflict', lambda: self.call('close', self.close_payload()))
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_conflict'):
                self.cli()

    @requirements('S37-R8b-8')
    def test_R8b_8_publish_and_reader(self):
        import os
        import stat
        from codex_agents.collector_paths import CollectorPaths
        from codex_agents.result_persistence import ResultPersistenceLane
        self.update()
        root = Path(self.temp.name).resolve()
        (root / 'state').mkdir(mode=0o700)
        state = CollectorPaths(root / 'state')
        state.key_path.write_bytes(b'k' * 32)
        state.key_path.chmod(0o600)
        project = root / 'project'
        project.mkdir(mode=0o700)
        runtime = client_runtime.runtime_directory(state, project)
        runtime.mkdir(parents=True, mode=0o700)
        self.host._state, self.host._project_root = state, project
        self.host._hint = client_runtime.runtime_hint_path(state, project)
        self.host._hint.parent.mkdir(mode=0o700)
        self.host._endpoints = {'control': runtime / 'control.sock', 'project': runtime / 'project.sock'}
        lane = ResultPersistenceLane.__new__(ResultPersistenceLane)
        lane._writer_store = mock.Mock(return_value=self.store)
        self.host._stored = lambda read: read(lane)
        self.host._publish()
        lane._writer_store.assert_called_once_with()
        value = json.loads(self.host._hint.read_bytes())
        self.assertEqual([A], value['earlier_runtime_digests'])
        self.assertLess(len(self.host._hint.read_bytes()), 8192)
        real_stat = Path.lstat
        endpoints = set(self.host._endpoints.values()) | {runtime / 'account.sock'}
        def lstat(path):
            if path in endpoints:
                return SimpleNamespace(st_mode=stat.S_IFSOCK | 0o600, st_nlink=1, st_uid=os.getuid())
            return real_stat(path)
        def write_hint(document):
            self.host._hint.write_text(json.dumps(document))
            self.host._hint.chmod(0o600)
        with mock.patch.object(Path, 'lstat', lstat):
            for version in (1, 2):
                valid = value | {'schema_version': version}
                if version == 2:
                    valid['account_endpoint'] = str(runtime / 'account.sock')
                write_hint(valid)
                self.assertEqual([A], client_runtime.read_earlier_runtimes(state, project, self.host._scope))
                for bad in ([], [A] * 2, [B], ['x'], [None], 'x', [f'{i:064x}' for i in range(17)]):
                    write_hint(valid | {'earlier_runtime_digests': bad})
                    with self.assertRaises(client_runtime.DispatchError):
                        client_runtime.read_runtime_hint(state, project)
                sixteen = [f'{i:064x}' for i in range(16)]
                write_hint(valid | {'earlier_runtime_digests': sixteen})
                self.assertEqual(sixteen, client_runtime.read_earlier_runtimes(state, project, self.host._scope))
                self.assertLess(self.host._hint.stat().st_size, 8192)
                write_hint({key: val for key, val in valid.items() if key != 'earlier_runtime_digests'})
                self.assertEqual([], client_runtime.read_earlier_runtimes(state, project, self.host._scope))

        self.store._connection.execute('DELETE FROM takeover_record')
        self.host._publish()
        self.assertNotIn('earlier_runtime_digests', json.loads(self.host._hint.read_bytes()))

    @requirements('S37-R8b-8', 'S37-R8b-5')
    def test_R8b_8_bounds_ambiguous_and_cycles(self):
        self.update()
        db = self.store._connection
        db.execute('DELETE FROM takeover_record')
        digests = [f'{n:064x}' for n in range(1, 19)] + [B]
        self.releases.update({digest: f'0.7.{n}' for n, digest in enumerate(digests[:-1])})
        for n, (old, new) in enumerate(zip(digests, digests[1:])):
            db.execute("INSERT INTO takeover_record VALUES(?,?,?,?,?,'complete',0,0,0)",
                (f'{n:032x}', old, self.releases[old], new, self.releases[new]))
        trace = []
        db.set_trace_callback(trace.append)
        listed = project_takeover.earlier_runtime_chain(self.store)
        db.set_trace_callback(None)
        self.assertEqual(list(reversed(digests[-17:-1])), listed)
        self.assertTrue(any('ORDER BY rowid DESC LIMIT 64' in sql for sql in trace))
        with self.transport([digests[0]]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                self.cli()
        # A second valid predecessor of B is retained and closable, independently of the first branch.
        db.execute("INSERT INTO takeover_record VALUES(?,?,?,?,?,'complete',0,0,0)",
                   ('f' * 32, A, self.releases[A], B, self.releases[B]))
        listed = project_takeover.earlier_runtime_chain(self.store)
        self.assertEqual(A, listed[0])
        with self.transport(listed):
            self.assertTrue(self.cli()['ready'])
        db.execute('UPDATE takeover_record SET successor_digest=predecessor_digest WHERE predecessor_digest=?', (A,))
        self.assertNotIn(A, project_takeover.earlier_runtime_chain(self.store))

    @requirements('S37-R8b-10')
    def test_R8b_10_portable_formats(self):
        import sqlite3
        from tests.test_learning_source_image import LearningSourceImageTests
        from codex_agents import learning_store
        # The account ledger this fixture opens takes its floor version from learning_store's own PACKAGE_VERSION, but
        # build_identity patches only collector_client (read by the fence check): alone, learning_store was first
        # imported here under that patch and bound the patched value; after any earlier module imported it, it kept the
        # real one and the floor check refused. Pin it to the patched release so the result does not depend on import order.
        self.enterContext(mock.patch.object(learning_store, 'PACKAGE_VERSION', self.releases[self.runtime]))
        case = LearningSourceImageTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.refresh()
        self.assertTrue(case.source.verify_sanitized_backup(case.project, file_id=case.file_id)['verified'])
        with closing(sqlite3.connect(case.backup)) as backup:
            tables = {row[0] for row in backup.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        body = learning_store._snapshot_project_partition(case.connection, case.project,
            ledger_schema_version=learning_store.LEDGER_SCHEMA_VERSION)
        learning_store._verify_project_backup_body(body, expected_project_id=case.project)
        image = case.capture()
        excluded = {'takeover_record', 'project_orchestrations', 'project_orchestration_checkpoints', 'project_orchestration_requests'}
        for name, exported in (('format3', tables), ('format2', body['tables']), ('source_image', dict(image['counts']))):
            with self.subTest(format=name):
                self.assertFalse(excluded.intersection(exported))
        self.update(record=False)
        # The portable ledger partition supplies no project lifecycle row to import.
        self.store.close()
        self.directory = self.directory.with_name('restored-history')
        self.directory.mkdir(mode=0o700)
        self.store = self.open_history()
        self.refused('history_orchestration_unavailable', lambda: self.call('status',
            {'orchestration_handle': self.handle}, scope=self.host._scope))
        with self.transport([]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_unavailable'):
                self.cli()
        self.opened = self.call('open', {}, 'restoring-open', scope=self.host._scope)['current']['snapshot']
        self.handle = self.opened['orchestration_handle']
        with self.transport([]):
            self.assertTrue(self.cli()['ready'])

    @requirements('S37-R8b-12', 'S37-R8b-15')
    def test_R8b_15_other_host_and_foreign_handle(self):
        from tests.test_project_history import PROJECT_B
        self.update()
        self.entry.enrolled.host_client = 'claude-host-v1' if self.host_class == 'codex-host-v1' else 'codex-host-v1'
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload()))
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                self.cli()
        self.entry.enrolled.host_client = self.host_class
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload(),
            scope=replace(self.scope, project_id=PROJECT_B)))
        self.refused('history_orchestration_unavailable', lambda: self.call('status',
            {'orchestration_handle': 'orc_' + 'f' * 48}, scope=self.host._scope))
        with self.transport([A]):
            self.assertTrue(self.cli()['ready'])

    @requirements('S37-R8b-14')
    def test_R8b_14_event_ceiling(self):
        for sequence in range(1, 11):
            self.opened = self.call('checkpoint', self.payload(goal_tokens_used=sequence, goal_time_used_seconds=sequence),
                f'cp-{sequence}')['current']['snapshot']
        self.assertEqual(11, self.opened['sequence'])
        self.update()
        with self.transport([A]):
            self.assertEqual(12, self.cli()['sequence'])
        # Lowering the configured ceiling to the retained active sequence exercises the existing refusal.
        fresh = self.call('open', {}, 'next-open', scope=self.host._scope)['current']['snapshot']
        self.handle = fresh['orchestration_handle']
        self.store._orchestration_limits = OrchestrationLimits(8, 4)
        for sequence in range(1, 3):
            fresh = self.call('checkpoint', dict(orchestration_handle=self.handle, expected_sequence=sequence,
                goal_tokens_used=sequence, goal_time_used_seconds=sequence), f'next-{sequence}', scope=self.host._scope)['current']['snapshot']
        self.store._orchestration_limits = OrchestrationLimits(8, 3)
        self.refused('history_orchestration_full', lambda: self.call('close', self.close_payload(expected_sequence=3),
            'full', scope=self.host._scope))


    @requirements('S37-R8b-7')
    def test_R8b_7_strict_decoder_on_candidate_status(self):
        self.update()
        original = self.service.handle
        def mismatched(raw, token):
            request = json.loads(raw)
            reply = json.loads(original(raw, token))
            if reply['ready'] and request['scope']['runtime_digest'] == A:
                reply['result']['current']['snapshot']['scope']['runtime_digest'] = B
            return json.dumps(reply).encode()
        with mock.patch.object(self.service, 'handle', side_effect=mismatched), self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_invalid_response'):
                self.cli()

    @requirements('S37-R8b-9')
    def test_R8b_9_plain_terminal(self):
        import io
        import sys
        from contextlib import redirect_stdout
        from tests.test_bridge import cli
        self.update()
        output = io.StringIO()
        argv = ['cli.py', 'learning-close-orchestration', '--project-root', '/unused', '--state-root', '/unused',
            '--orchestration-handle', self.handle, '--status', 'completed', '--request-id', 'terminal-close']
        with self.transport([A]), mock.patch.object(cli, '_start_project_host'), \
                mock.patch.object(cli, '_host_client', return_value=self.host_class), \
                mock.patch.object(sys, 'argv', argv), redirect_stdout(output):
            self.assertEqual(0, cli.main())
        report = json.loads(output.getvalue())
        self.assertTrue(report['opened_before_update'])
        self.assertEqual('Closed. It was opened before CoCoLo was updated.', report['message'])
        self.assertNotIn('\x1b', output.getvalue())


    @requirements('S37-R8b-8')
    def test_R8b_8_ambiguous_predecessors_both_close_and_row_bound(self):
        self.update()
        other = self.call('open', {}, 'b-open', scope=self.host._scope)['current']['snapshot']
        self.update(C)
        db = self.store._connection
        db.execute('UPDATE takeover_record SET successor_digest=?,successor_version=? WHERE predecessor_digest=?',
                   (C, self.releases[C], A))
        self.assertEqual([B, A], project_takeover.earlier_runtime_chain(self.store))
        with self.transport([B, A]):
            self.assertTrue(self.cli()['ready'])
        self.handle = other['orchestration_handle']
        with self.transport([B, A]):
            self.assertTrue(self.cli()['ready'])
        for n in range(65):
            db.execute("INSERT INTO takeover_record VALUES(?,?,?,?,?,'complete',0,0,0)",
                (f'{100+n:032x}', f'{100+n:064x}', '0.1.0', f'{200+n:064x}', '0.2.0'))
        self.assertEqual([], project_takeover.earlier_runtime_chain(self.store))

    @requirements('S37-R8b-14')
    def test_R8b_14_adopted_active_at_ceiling(self):
        for sequence in (1, 2):
            self.opened = self.call('checkpoint', self.payload(goal_tokens_used=sequence, goal_time_used_seconds=sequence),
                f'cp-{sequence}')['current']['snapshot']
        self.update()
        self.store._orchestration_limits = OrchestrationLimits(8, 3)
        self.refused('history_orchestration_full', lambda: self.call('close', self.close_payload()))
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_full'):
                self.cli()


    @requirements('S37-R8b-12')
    def test_R8b_12_real_foreign_project_and_unenrolled_process(self):
        from tests.test_project_history import PROJECT_B
        self.update()
        root = self.directory.with_name('Q-history')
        root.mkdir(mode=0o700)
        other = ProjectHistory(root, PROJECT_B, result_key=b'q' * 32, result_clock_ms=lambda: self.now,
            result_capacity=ResultCapacity(8, 4 * MAX_RESULT_BODY_BYTES, 60_000, 120_000),
            orchestration_limits=OrchestrationLimits(8, 12))
        self.addCleanup(other.close)
        foreign_scope = replace(self.scope, project_id=PROJECT_B, runtime_digest='d' * 64)
        result = other._orchestration_owner().apply(OrchestrationRequest(1, 'orchestration.open', 'q-open', foreign_scope, {}),
            client_version=self.host_class, before_commit=lambda: None)
        with self.transport([foreign_scope.runtime_digest]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                self.cli()
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload(), scope=foreign_scope))
        saved = self.entry
        self.entry = None
        self.refused('history_not_authorized', lambda: self.call('close', self.close_payload()))
        self.entry = saved
        self.handle = result['current']['snapshot']['orchestration_handle']
        self.refused('history_orchestration_unavailable', lambda: self.call('status', {'orchestration_handle': self.handle},
            scope=self.host._scope))
        with self.transport([A]):
            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_unavailable'):
                self.cli()


    @contextmanager
    def real_lane(self):
        """S37-R8b-8a: this store behind a real runtime and writer thread (no substituted lane, `_stored` or store)."""
        import threading
        import time
        from tests.test_project_runtime import limits
        from codex_agents import project_runtime
        self.store.close()
        with mock.patch.object(project_runtime, 'COLLECTOR_RUNTIME_DIGEST', self.runtime):  # this build's identity
            runtime = project_runtime.ProjectRuntime(self.host._scope, self.open_history, limits())
        try:
            host = ProjectServiceHost.__new__(ProjectServiceHost)
            host._driver, host._runtime = object(), runtime
            yield host, runtime.persistence
        finally:
            runtime.request_close()
            end = time.monotonic() + 6
            while not runtime.threads_stopped():
                self.assertLess(time.monotonic(), end)
                time.sleep(.002)
            self.assertIsNot(threading.current_thread(), runtime.persistence._writer)
            self.store = self.open_history()

    @requirements('S37-R8b-8a', 'S37-R8b-8')
    def test_R8b_8a_owner_thread_hint_read_runs_on_the_real_writer(self):
        import threading
        self.update()
        with self.real_lane() as (host, lane):
            ran = []
            def read(given):
                ran.append(threading.current_thread())
                return given.earlier_runtimes()
            # The host's startup publication asks from its owner thread (this one); the read runs on the writer.
            self.assertEqual([A], ProjectServiceHost._stored(host, read))
            self.assertEqual([lane._writer], ran)
            # The writer-only store is still refused off the writer, and so is a read from a thread not the owner's.
            with self.assertRaises(HistoryError) as caught:
                lane.earlier_runtimes()
            self.assertEqual('history_wrong_owner', caught.exception.reason_code)
            other = []
            thread = threading.Thread(target=lambda: other.append(ProjectServiceHost._stored(host, read)))
            thread.start()
            thread.join(10)
            self.assertEqual([None], other)
            self.assertEqual([lane._writer], ran)

    @requirements('S37-R8b-8a')
    def test_R8b_8a_owner_thread_read_is_bounded_while_the_writer_is_busy(self):
        import threading
        from codex_agents import result_persistence
        self.update()
        with self.real_lane() as (host, lane):
            release, started = threading.Event(), threading.Event()
            def blocking(given):
                started.set()
                return release.wait(10)
            with mock.patch.object(result_persistence, 'WRITER_READ_SECONDS', 0.05):
                with self.assertRaises(HistoryError) as caught:
                    lane.read_on_writer(blocking)
                self.assertEqual('history_writer_busy', caught.exception.reason_code)
                self.assertTrue(started.wait(5))
                # A host read while the writer is held gives the plain refusal (None), never a hang.
                self.assertIsNone(ProjectServiceHost._stored(host, lambda given: given.earlier_runtimes()))
            release.set()
            self.assertEqual([A], ProjectServiceHost._stored(host, lambda given: given.earlier_runtimes()))

    def exact_records(self):
        records = {}
        for (name,) in self.store._connection.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            records[name] = [tuple(r) for r in self.store._connection.execute('SELECT * FROM ' + name + ' ORDER BY rowid')]
        return records

    @requirements('S37-R8b-3', 'S37-R8b-6', 'S37-R8b-12')
    def test_R8b_refusals_before_the_store_keep_every_cell_including_the_clock_floor(self):
        # Review LOW-2: decision 640 allows the clock-floor write only to refusals made by the store. A refusal by
        # either authorizer never reaches it, so every cell, the clock floor too, stays as it was.
        self.update()
        self.now += 5000
        payload = self.payload(goal_tokens_used=1, goal_time_used_seconds=0)
        refusals = [('history_orchestration_other_scope', lambda: self.call('checkpoint', payload, 'early')),
                    ('history_not_authorized', lambda: self.call('open', {}, 'early'))]
        for scope in (replace(self.scope, primary_session_id='another'), replace(self.scope, runtime_digest='d' * 64)):
            refusals.append(('history_not_authorized', lambda scope=scope: self.call('close', self.close_payload(),
                                                                                       'early', scope)))
        for code, action in refusals:
            before = self.exact_records()
            with self.assertRaises(HistoryError) as caught:
                action()
            self.assertEqual(code, caught.exception.reason_code)
            self.assertEqual(before, self.exact_records())
        self.entry = SimpleNamespace(kind='control', enrolled=SimpleNamespace(role='host', host_client=self.host_class))
        before = self.exact_records()
        with self.assertRaises(HistoryError) as caught:
            self.call('close', self.close_payload(), 'early')
        self.assertEqual(('history_not_authorized', before), (caught.exception.reason_code, self.exact_records()))

def matrix_test(operation, replay):
    @requirements('S37-R8b-6')
    def test(self):
        payload = self.payload()
        if operation in {'checkpoint', 'close'}:
            payload.update(goal_tokens_used=1 if operation == 'checkpoint' else None, goal_time_used_seconds=0 if operation == 'checkpoint' else None)
        if operation == 'close':
            payload['status'] = 'completed'
        if operation in {'packet', 'status'}:
            payload.pop('expected_sequence')
        if operation == 'open':
            payload = {}
        if operation == 'rollover':
            payload.update(cause='session', session_id='s1', next_session_id='s2')
        if operation == 'resume':
            self.opened = self.call('pause', self.payload(), 'pause-first')['current']['snapshot']
            payload['expected_sequence'] = self.opened['sequence']
        if replay:
            self.call(operation, payload, 'matrix')
        self.update()
        if operation in {'open', 'checkpoint', 'pause', 'resume', 'packet'}:
            code = 'history_not_authorized' if operation == 'open' else 'history_orchestration_other_scope'
            self.refused(code, lambda: self.call(operation, payload, 'matrix'))
            def auth(request, token):
                return OrchestrationAuthorization(request.scope, orchestration_request_digest(request),
                                                   self.host_class, ORCHESTRATION_OPERATIONS)
            self.refused(code, lambda: self.call(operation, payload, 'matrix', service=self.make_service(auth)))
            def narrower(request, token):
                return OrchestrationAuthorization(request.scope, orchestration_request_digest(request),
                                                   self.host_class, frozenset())
            self.refused('history_not_authorized', lambda: self.call(
                operation, payload, 'matrix', service=self.make_service(narrower)))
        else:
            self.assertIsInstance(self.call(operation, payload, 'matrix'), dict)
    return test


for _operation in ('open', 'close', 'status', 'rollover', 'checkpoint', 'pause', 'resume', 'packet'):
    for _replay in (False, True):
        setattr(CloseAfterUpdateTests, f'test_R8b_6_adopted_matrix_{_operation}_{"replay" if _replay else "fresh"}',
                matrix_test(_operation, _replay))


class ClaudeCloseAfterUpdateTests(CloseAfterUpdateTests):
    host_class = 'claude-host-v1'


class WorkCloseAfterUpdateTests(unittest.TestCase):
    __why_not_scenario__ = 'Real account claim, consumption, committed result and admission in isolated owner stores.'
    host_class = 'codex-host-v1'

    def prepare(self, *, consume=True, publish=True):
        from tests.test_record_context import RecordedContextFixture
        from codex_agents import collector_client
        from codex_agents.orchestration_store import OrchestrationOwner
        self.case = RecordedContextFixture('runTest')
        self.case.host_class = self.host_class
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        apply = OrchestrationOwner.apply
        def host_open(owner, request, **kwargs):
            if request.operation == 'orchestration.open':
                kwargs['client_version'] = self.host_class
            return apply(owner, request, **kwargs)
        with mock.patch.object(OrchestrationOwner, 'apply', host_open):
            self.case.base.managed_project()
        if consume:
            self.case.base.base.consume(self.case.base.grant, provenance=self.case.base.proof())
        if publish:
            self.case.publish()
        h = self.h = CloseAfterUpdateTests('runTest')
        self.addCleanup(h.doCleanups)
        h.host_class = self.host_class
        h.runtime = self.case.binding.runtime_digest
        h.scope = OrchestrationScope(**{name: getattr(self.case.binding, name) for name in
            ('project_id', 'primary_session_id', 'runtime_digest', 'supervisor_instance_id', 'supervisor_generation')})
        h.store = self.case.store
        h.now = self.case.fixture.base.stamp
        h.directory = self.case.directory
        h.releases = {h.runtime: collector_client.PACKAGE_VERSION, B: '0.9.0'}
        h.stack = ExitStack()
        h.addCleanup(h.stack.close)
        h.token = object()
        h.entry = SimpleNamespace(kind='project', enrolled=SimpleNamespace(role='host', host_client=self.host_class))
        h.host = ProjectServiceHost.__new__(ProjectServiceHost)
        h.host._scope = h.scope
        h.host._frontend = mock.Mock()
        h.host._frontend.context.side_effect = lambda token: h.entry if token is h.token else None
        h.host._stored = lambda read: read(SimpleNamespace(adopted_orchestration_scope=lambda *args:
            project_takeover.adopted_orchestration_scope(h.store, *args)))
        h.opened = h.store._orchestration_owner().metadata_for(self.case.binding)['snapshot']
        h.handle = self.case.binding.orchestration_handle
        # Use this real project's identity/key/clock when the successor opens its owned history.
        def open_history(takeover=None):
            return ProjectHistory(h.directory, h.scope.project_id, result_key=self.case.fixture.key,
                result_capacity=self.case.store._result_capacity, result_clock_ms=lambda: h.now,
                orchestration_limits=OrchestrationLimits(8, 12), allow_schema_upgrade=True, takeover=takeover)
        h.open_history = open_history
        def make_service(authorizer=None):
            service = OrchestrationService(h.scope.project_id, h.runtime, lambda: h.store,
                authorizer=authorizer or h.host._authorize_orchestration, close_history=False)
            h.addCleanup(service.close)
            return service
        h.make_service = make_service
        # update()'s intent must name this fixture's project.
        h.update()
        self.case.fixture.store = h.store
        return h

    def close(self):
        with self.h.transport([self.h.scope.runtime_digest]):
            return self.h.cli()

    @requirements('S37-R8b-2')
    def test_R8b_2_unfinished_reservation_without_terminal(self):
        h = self.prepare(publish=False)
        h.refused('history_orchestration_pending', lambda: h.call('close', h.close_payload()))
        with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_pending'):
            self.close()

    @requirements('S37-R8b-2')
    def test_R8b_2_unfinished_committed_without_consumption(self):
        h = self.prepare()
        h.store._connection.execute('DELETE FROM project_execution_consumptions')
        h.refused('history_orchestration_pending', lambda: h.call('close', h.close_payload()))
        with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_pending'):
            self.close()

    @requirements('S37-R8b-2', 'S37-R8b-13')
    def test_R8b_13_pending_then_verified_admission(self):
        h = self.prepare()
        h.refused('history_orchestration_pending', lambda: h.call('close', h.close_payload()))
        self.case.admit_from_store()
        self.assertTrue(self.close()['ready'])

    @requirements('S37-R8b-2')
    def test_R8b_2_verified_account_release_without_admission(self):
        from codex_agents.lost_run_contracts import SettleLostInput
        from codex_agents.lost_run_closure import lost_run_closure
        from codex_agents.learning_contracts import canonical_json
        h = self.prepare(publish=False)
        scope = self.case.fixture.scope
        lease = h.store.result_lease(scope)
        h.store.arbitrate_publication(scope.run_handle, scope.attempt, 'lost-s37g')
        payload = SettleLostInput(scope.run_handle, 'd' * 64, scope.claim_request_id,
            self.case.binding.claim_id, lease.lease_digest).payload()
        outbox = h.store.open_account_settlement(scope.run_handle, scope.attempt, 'lost-s37g', payload,
            runtime_digest=h.runtime)
        raw = canonical_json(lost_run_closure(self.case.fixture.key, scope, lease_digest=lease.lease_digest,
            assignment_digest=lease.assignment_digest, bridge_run_id=self.case.binding.claim_id,
            release_kind='lost', released_at_ms=h.now, request_digest=outbox['request_digest']))
        h.store.record_account_settlement(scope, raw)
        self.assertTrue(self.close()['ready'])

    @requirements('S37-R8b-13')
    def test_R8b_13_nested_admission_cannot_slip_into_close(self):
        h = self.prepare()
        self.case.admit_from_store()
        attempts = []
        def authorize(request, token):
            if h.store._connection.in_transaction:
                attempts.append(True)
                # Force a fresh admission attempt inside the close's transaction; its deletion must roll back too.
                h.store._connection.execute("DELETE FROM records WHERE record_type='host_result_admission'")
                self.case.admit_from_store()
            return h.host._authorize_orchestration(request, token)
        h.service = h.make_service(authorize)
        h.refused('history_not_authorized', lambda: h.call('close', h.close_payload()))
        self.assertEqual([True], attempts)
        h.service = h.make_service()
        self.assertTrue(self.close()['ready'])


class ClaudeWorkCloseAfterUpdateTests(WorkCloseAfterUpdateTests):
    host_class = 'claude-host-v1'


class ArchivedCloseAfterUpdateTests(unittest.TestCase):
    __why_not_scenario__ = 'Unmodified archived business methods create and upgrade disposable project histories.'

    @classmethod
    def setUpClass(cls):
        import os
        import subprocess
        import sys
        cls.temp = tempfile.TemporaryDirectory(prefix='s37g-archives-', dir='/tmp')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name).resolve()
        top = Path(__file__).parents[3]
        cls.archives = {}
        for revision in ('v0.3.4', '07ed7d14', '6521c40e'):
            archive = cls.root / revision
            archive.mkdir()
            packed = subprocess.run(['git', '-C', str(top), 'archive', revision,
                'packages/codex-agents', 'scripts'], capture_output=True, check=True)
            subprocess.run(['tar', '-x', '-C', str(archive)], input=packed.stdout, check=True)
            cls.archives[revision] = archive
        cls.sources = {}
        for origin in ('v0.3.4', '07ed7d14'):
            source = cls.root / ('source-' + origin)
            source.mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith(('CODEX_', 'CLAUDE', 'PYTHON'))}
            env['PYTHONPATH'] = str(cls.archives[origin] / 'scripts')
            if origin == '07ed7d14':
                subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('b4t_fixture.py')),
                    str(cls.archives[origin]), str(source), 'build'], env=env, check=True, capture_output=True, timeout=30)
            code = '''import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import tests.support
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST,PACKAGE_VERSION
from codex_agents.orchestration_api import OrchestrationRequest,OrchestrationScope,OrchestrationLimits
from codex_agents.project_history import ProjectHistory
from codex_agents.result_contracts import ResultCapacity,MAX_RESULT_BODY_BYTES
root=Path(sys.argv[2]); path=root/'manifest.json'
data=json.loads(path.read_bytes()) if path.exists() else dict(project='prj_'+'1'*32,key=(b'j'*32).hex(),now=1000)
folder=root/'history'; folder.mkdir(mode=0o700,exist_ok=True)
store=ProjectHistory(folder,data['project'],result_key=bytes.fromhex(data['key']),allow_schema_upgrade=True,
 allow_legacy_orchestration_reference=True,result_clock_ms=lambda:data['now'],
 result_capacity=ResultCapacity(256,256*MAX_RESULT_BODY_BYTES,1800000,604800000),orchestration_limits=OrchestrationLimits(8,12))
scope=OrchestrationScope(data['project'],'primary',COLLECTOR_RUNTIME_DIGEST,'supervisor',1)
if sys.argv[3]=='open':
 data.update(original=scope.as_data(),original_version=PACKAGE_VERSION,handles={})
 for host in ('codex-host-v1','claude-host-v1'):
  reply=store._orchestration_owner().apply(OrchestrationRequest(1,'orchestration.open',host,scope,{}),client_version=host,before_commit=lambda:None)
  data['handles'][host]=reply['current']['snapshot']
if sys.argv[3]=='upgrade':
 data['b_handles']={}
 for host in ('codex-host-v1','claude-host-v1'):
  reply=store._orchestration_owner().apply(OrchestrationRequest(1,'orchestration.open','b-'+host,scope,{}),client_version=host,before_commit=lambda:None)
  data['b_handles'][host]=reply['current']['snapshot']
data.update(runtime=COLLECTOR_RUNTIME_DIGEST,version=PACKAGE_VERSION)
store.close(); path.write_text(json.dumps(data))
'''
            for revision, phase in ((origin, 'open'), ('6521c40e', 'upgrade')):
                subprocess.run([sys.executable, '-B', '-c', code, str(cls.archives[revision] / 'packages/codex-agents'),
                    str(source), phase], env=env | {'PYTHONPATH': str(cls.archives[revision] / 'scripts')},
                    capture_output=True, check=True, timeout=30)
            cls.sources[origin] = source

    @requirements('S37-R8b-11')
    def test_R8b_11_real_archived_builds(self):
        import shutil
        for origin, source in self.sources.items():
            data = json.loads((source / 'manifest.json').read_bytes())
            for host_class in ('codex-host-v1', 'claude-host-v1'):
                with self.subTest(archive=origin, host=host_class):
                    h = CloseAfterUpdateTests('runTest')
                    h.setUp()
                    try:
                        h.store.close()
                        h.directory = h.directory.with_name('archived-history')
                        shutil.copytree(source / 'history', h.directory)
                        h.runtime = data['runtime']
                        h.now = data['now']
                        h.releases.update({data['runtime']: data['version'], data['original']['runtime_digest']: data['original_version'], C: '0.9.0'})
                        h.scope = OrchestrationScope(**data['original'])
                        h.host_class = host_class
                        h.entry.enrolled.host_client = host_class
                        h.opened = data['handles'][host_class]
                        h.handle = h.opened['orchestration_handle']
                        def open_history(takeover=None):
                            return ProjectHistory(h.directory, h.scope.project_id, result_key=bytes.fromhex(data['key']),
                                result_capacity=ResultCapacity(256, 256 * MAX_RESULT_BODY_BYTES, 1_800_000, 604_800_000),
                                result_clock_ms=lambda: h.now, orchestration_limits=OrchestrationLimits(8, 12),
                                allow_legacy_orchestration_reference=True, allow_schema_upgrade=True, takeover=takeover)
                        h.open_history = open_history
                        def make_service(authorizer=None):
                            service = OrchestrationService(h.scope.project_id, h.runtime, lambda: h.store,
                                authorizer=authorizer or h.host._authorize_orchestration, close_history=False)
                            h.addCleanup(service.close)
                            return service
                        h.make_service = make_service
                        h.update(C)
                        self.assertEqual([data['runtime']], project_takeover.earlier_runtime_chain(h.store))
                        h.refused('history_not_authorized', lambda: h.call('close', h.close_payload()))
                        h.refused('history_orchestration_other_scope', lambda: h.call('close', h.close_payload(), scope=h.host._scope))
                        with h.transport([data['runtime'], h.scope.runtime_digest]):
                            with self.assertRaisesRegex(client_runtime.RuntimeOrchestrationError, 'history_orchestration_other_scope'):
                                h.cli()
                        # Opened under B after the missing A->B update; the verified B->C link suffices.
                        h.handle = data['b_handles'][host_class]['orchestration_handle']
                        with h.transport([data['runtime']]):
                            self.assertTrue(h.cli()['ready'])
                    finally:
                        h.doCleanups()
