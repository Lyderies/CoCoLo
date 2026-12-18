"""D1911 reporting through real sweep, history wire and CLI with synthetic custody."""
import contextlib
import io
import json
import sqlite3
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests import test_deadlines_retention as dr
from tests import test_holds_report as b7a
from tests.learning_support import assignment
from tests.test_result_leases import lease_binding
from tests.test_review_runner import FakeCli
from codex_agents import client_runtime, history_api, installed_helpers, launch_journal, project_driver as pd
from codex_agents import refusal_steps, review_runner, runner_proc, service_restart
from codex_agents.capacity_diagnostics_contracts import MAX_DIAGNOSTIC_RUNS
from codex_agents.dispatch_api import DispatchError
from codex_agents.history_contracts import HistoryError
from codex_agents.hosts import CODEX_HOST_CLIENT, OWNER_CLIENT
from codex_agents.learning_contracts import canonical_json
from codex_agents.project_capacity_report import result_holders
from codex_agents.recovery_report import RECOVERY_REASONS, RecoveryNotes
from codex_agents.result_contracts import MAX_RESULT_BODY_BYTES
from codex_agents.service_host import ProjectServiceHost
from test_framework import requirements

WHY = 'The real store, sweep and CLI use injected account, process and transport boundaries.'


class ReportingTests(dr.LeaseBackedFixture):
    @contextlib.contextmanager
    def history_transport(self, *, older=False):
        service = b7a.service_for(self.store)
        scope = SimpleNamespace(project_id=self.store.project_id, runtime_digest=b7a.RUNTIME)
        endpoint = self.fixture.directory / 'project.sock'

        def exchange(_endpoint, raw, **_limits):
            request = history_api.decode_history_request(raw)
            if older and request.operation == 'history.capacity_diagnostics':
                return service._reply(request.request_id, request_digest=history_api.history_request_digest(request),
                                      project_id=request.project_id, runtime_digest=request.runtime_digest,
                                      reason='history_invalid_request')
            return service.handle(raw, b7a.TOKEN)

        with contextlib.ExitStack() as stack:
            stack.callback(service.close)
            stack.enter_context(mock.patch.object(history_api, 'exchange_frame', side_effect=exchange))
            stack.enter_context(mock.patch.object(client_runtime, 'read_runtime_hint',
                                                  return_value=(scope, None, endpoint)))
            stack.enter_context(mock.patch.object(client_runtime, 'enroll_clients'))
            yield history_api.HistoryClient(endpoint, scope.project_id, scope.runtime_digest, timeout=2)

    def learning_status(self, *, older=False):
        import cli
        args = cli.build_parser().parse_args(['learning-status', '--state-root', str(self.fixture.directory),
                                              '--project-root', str(self.fixture.directory)])
        with self.history_transport(older=older), \
             mock.patch.object(cli, '_require_protected_runtime'), mock.patch.object(cli, '_require_own_roots'), \
             mock.patch.object(cli, '_start_collector_quietly'), \
             mock.patch.object(cli, 'status_client', return_value={'ready': True}), \
             mock.patch.object(cli, 'run_usage_client', return_value=None), \
             mock.patch.object(cli, '_service_restarts', return_value=None), \
             mock.patch('codex_agents.project_takeover.journal_notice', return_value=[]), \
             contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(0, cli.main.__wrapped__(args))
        return json.loads(stdout.getvalue())

    def recovery_fixture(self):
        lease = lease_binding()
        handle = lease.run_handle
        entry = dict(version=1, state='gone', instance='old', lease=lease.as_data(), host_client=CODEX_HOST_CLIENT,
                     run_handle=handle, attempt=lease.attempt, identity_digest='c' * 64,
                     claim_request_id=lease.claim_request_id, bridge_run_id='brg_' + 'd' * 32,
                     workspace='/tmp/unused-workspace', storage_evidence=canonical_json(
                         {'lease': {'lease_digest': 'a' * 64}}).hex())
        notes = self.store._recovery_notes = RecoveryNotes()
        driver = object.__new__(pd.RunDriver)
        driver._call = pd._Call()
        driver._runtime = SimpleNamespace(persistence=SimpleNamespace(recovery_notes=notes))
        driver._scope = SimpleNamespace(project_id=self.store.project_id)
        driver._account = Path('/tmp/unused-account.sock')
        driver._containers = None
        driver._container_recovery = lambda: None
        driver._settled_retry, driver._settled_checked = {}, frozenset()
        driver._journal = mock.Mock(instance='current')
        driver._journal.entries.return_value = [entry]
        driver._journal.instance_stopped.return_value = True
        driver._journal.prune.return_value = []
        driver._journal.instances.return_value = []
        return driver, entry

    @requirements('RSV-P2', why_not_scenario=WHY)
    def test_learning_status_lists_pending_lost_run_without_known_reason(self):
        driver, entry = self.recovery_fixture()
        handle = entry['run_handle']
        driver._journal.entries.return_value = launch_journal.Listing([dict(entry, state='started')])
        driver._journal.entries.return_value.complete = True
        driver._settle_entry = mock.Mock()
        with mock.patch.object(pd, 'tree_state', return_value='unknown'):
            sweep = driver._settle_lost(False)
        self.assertTrue(sweep.complete)
        self.assertIn(handle, sweep.pending)
        driver._settle_entry.assert_not_called()
        pending = self.learning_status()['recovery_pending']
        self.assertEqual(1, pending['reasons']['needs_process_evidence'])
        self.assertEqual([{'run_handle': handle[:16], 'reason': 'reason_unknown'}], pending['runs'])

    def test_successful_settlement_clears_reason_even_when_sweep_is_incomplete(self):
        driver, entry = self.recovery_fixture()
        handle = entry['run_handle']
        driver._journal.entries.return_value = [dict(entry, state='settled')]
        driver._clock = mock.Mock(return_value=1.0)
        driver._settlement_step = mock.Mock(side_effect=[RuntimeError('synthetic failure'), {'state': 'settled'}])
        self.assertIn(handle, driver._settle_lost(False).pending)
        expected = [{'run_handle': handle[:16], 'reason': 'settle_failed:open_account_settlement'}]
        self.assertEqual(expected, self.learning_status()['recovery_pending']['runs'])
        self.assertIn(handle, driver._settle_lost(False).pending)
        driver._settlement_step.assert_called_once()

        driver._clock.return_value = next(iter(driver._settled_retry.values()))[1]
        driver._journal.entries.return_value.append({'state': None})
        sweep = driver._settle_lost(False)
        self.assertFalse(sweep.complete)
        self.assertNotIn(handle, sweep.pending)
        self.assertEqual(2, driver._settlement_step.call_count)
        self.assertEqual([], self.learning_status()['recovery_pending']['runs'])

    @requirements('RSV-P2', why_not_scenario=WHY)
    def test_sweep_reports_fixed_reasons_through_learning_status(self):
        driver, entry = self.recovery_fixture()
        handle = entry['run_handle']
        private = RuntimeError('synthetic-private-exception')
        for stage, code in (
            ('arbitrate_publication', 'settle_failed:arbitrate_publication'),
            ('open_account_settlement', 'settle_failed:open_account_settlement'),
            ('settle_lost_run', 'settle_failed:settle_lost_run'),
            ('lost_run_closure', 'settle_failed:lost_run_closure'),
            ('record_account_settlement', 'settle_failed:record_account_settlement'),
            ('unverified', 'unverified_skipped'),
            ('workspace', 'workspace_not_removed'),
            ('journal', 'journal_not_settled'),
            ('stop', 'stop_failed'),
        ):
            with self.subTest(stage=stage), mock.patch.object(pd, 'tree_state', return_value='gone'), \
                 mock.patch.object(pd, 'AccountClient') as client:
                def settlement_step(operation, *args, **kwargs):
                    if stage == operation:
                        raise private
                    return {'state': 'releasing'}

                driver._unverified_known = (entry['bridge_run_id'],) if stage == 'unverified' else ()
                driver._journal.entries.return_value = (
                    [dict(entry, state='stop_failed', version=2, instance='current')] if stage == 'stop' else [entry])
                driver._arbitrate_publication = mock.Mock(
                    side_effect=private if stage == 'arbitrate_publication' else None)
                driver._settlement_step = settlement_step
                client.return_value.settle_lost_run.return_value = {'state': 'settled'}
                client.return_value.lost_run_closure.return_value = {}
                if stage in {'settle_lost_run', 'lost_run_closure'}:
                    getattr(client.return_value, stage).side_effect = private
                driver._remove_workspace = mock.Mock(return_value=stage != 'workspace')
                driver._journal.settled.side_effect = launch_journal.JournalError() if stage == 'journal' else None
                for _ in range(2):
                    self.assertIn(handle, driver._settle_lost(False).pending)
                status = self.learning_status()
                pending = status['recovery_pending']
                self.assertEqual(1, pending['reasons']['stop_failed' if stage == 'stop' else 'needs_settlement'])
                self.assertEqual([{'run_handle': handle[:16], 'reason': code}], pending.get('runs'))
                self.assertNotIn(str(private), json.dumps(status))
                self.assertEqual(0 if stage in {'arbitrate_publication', 'open_account_settlement', 'unverified', 'stop'}
                                 else 2, client.return_value.settle_lost_run.call_count)

    def releasing_reservation(self):
        self.bound()
        handle = self.attempt()[0]
        self.store._connection.execute(
            "UPDATE project_holds SET state='releasing', request_id='lost-test', request_digest=? "
            "WHERE project_id=? AND kind='reservation'", ('abcdef01' + '0' * 56, self.store.project_id))
        return handle

    def busy_refusal(self, handle, *, older=False):
        import cli
        args = SimpleNamespace(command='dispatch', host_client=None, project_root=self.fixture.directory,
                               state_root=self.fixture.directory, fallback_receipt=None,
                               task='fake', route='fake', assignment='fake', parent_grant='fake',
                               run_handle=handle, expected_export_commit=None)
        with self.history_transport(older=older), \
             mock.patch.object(cli, '_require_protected_runtime'), mock.patch.object(cli, '_require_own_roots'), \
             mock.patch.object(cli, '_json_input', return_value={}), mock.patch.object(cli, 'validate_assignment'), \
             mock.patch.object(cli, '_host_driven', return_value=True), \
             mock.patch.object(cli, '_host_client', return_value=CODEX_HOST_CLIENT), \
             mock.patch.object(cli, 'dispatch_codex_client', side_effect=DispatchError('result_capacity_busy', known={'result_capacity_busy'})), \
             contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(2, cli.main.__wrapped__(args))
        return json.loads(stdout.getvalue())

    @requirements('RSV-P5', why_not_scenario=WHY)
    def test_busy_refusal_and_learning_status_name_releasing_run(self):
        handle = self.releasing_reservation()
        self.store._result_capacity = replace(self.store._result_capacity, max_reserved_bytes=MAX_RESULT_BODY_BYTES)
        with self.assertRaisesRegex(HistoryError, 'history_result_capacity_busy'):
            self.store._check_result_capacity()
        expected = [{'run_handle': handle[:16], 'hold_state': 'releasing', 'request_digest_prefix': 'abcdef01',
                     'reason': 'releasing'}]
        changes = self.store._connection.total_changes
        refusal = self.busy_refusal(handle)
        self.assertEqual('result_capacity_busy', refusal['reason_code'])
        self.assertEqual(expected, refusal.get('result_blockers'))
        self.assertEqual(0, refusal.get('admission_room'))
        diagnostics = self.learning_status().get('capacity_diagnostics')
        self.assertEqual({'admission_room': 0, 'result_blockers': expected}, diagnostics)
        self.assertEqual(changes, self.store._connection.total_changes)
        self.assertEqual({k: v for k, v in refusal.items() if k not in ('admission_room', 'result_blockers')},
                         self.busy_refusal(handle, older=True))
        with self.history_transport() as client:
            legacy_capacity, legacy_holds = client.capacity_report(), client.holds_report()
        older = self.learning_status(older=True)
        self.assertEqual(legacy_capacity, older['project_capacity'])
        self.assertEqual(legacy_holds['recovery_pending'], older['recovery_pending'])
        self.assertNotIn('capacity_diagnostics', older)

    @requirements('RSV-P5', why_not_scenario=WHY)
    def test_learning_status_project_capacity_contains_only_limit_entries(self):
        capacity = self.learning_status()['project_capacity']
        self.assertTrue(capacity)
        for name, entry in capacity.items():
            with self.subTest(name=name):
                self.assertIsInstance(entry, dict)
                self.assertEqual({'limit', 'live'}, entry.keys())

    @requirements('RSV-P5', why_not_scenario=WHY)
    def test_review_step_recognizes_the_enriched_busy_refusal(self):
        import cli

        handle = self.releasing_reservation()
        self.store._result_capacity = replace(self.store._result_capacity, max_reserved_bytes=MAX_RESULT_BODY_BYTES)
        refusal = self.busy_refusal(handle)
        legacy = self.busy_refusal(handle, older=True)
        expected = {'ready': False, 'reason_code': 'result_capacity_busy', 'step': 'dispatch',
                    'next_step': refusal_steps.next_step('result_capacity_busy')}
        enriched = {**expected, 'admission_room': refusal['admission_room'], 'result_blockers': refusal['result_blockers']}
        unreadable = {'ready': False, 'reason_code': 'review_step_unreadable', 'step': 'dispatch',
                      'rejection_rule': 'invalid_envelope', 'next_step': refusal_steps.next_step('review_step_unreadable')}

        root = self.fixture.directory / 'review-project'
        (root / 'packet').mkdir(parents=True)
        work = self.fixture.directory / 'review-work'
        state = self.fixture.directory / 'review-state'
        state.mkdir(mode=0o700)
        key = state / 'digest.key'
        key.write_bytes(bytes(range(32)))
        key.chmod(0o600)
        spec = self.fixture.directory / 'review-spec.json'
        spec.write_text(json.dumps({
            'id': 'capacity-review', 'summary': 'check capacity', 'packet': 'packet', 'context': [],
            'objective': 'review', 'verify_objective': 'verify', 'expected_output': 'findings',
            'evidence': [{'id': 'capacity', 'description': 'capacity diagnostics'}],
            'task': {'type': 'code_review', 'risk': 'medium', 'reason': '', 'prior_findings': []},
        }))
        args = cli.build_parser().parse_args(['learning-review', 'worker', '--project-root', str(root),
                                             '--spec', str(spec), '--work-dir', str(work), '--state-root', str(state)])
        caller = review_runner.project_cli(root, diagnose_refusals=True)
        fake = FakeCli()

        def invoke(name, *args):
            if name == 'dispatch':
                return caller(name, *args)
            if name == 'learning-route':
                return {**fake(name, *args), 'provider': 'codex'}
            return fake(name, *args)

        invalid_replies = (
            {**refusal, 'reason_code': 'result_capacity_full'},
            {**refusal, 'result_blockers': [{'private': 'synthetic'}]},
            {k: v for k, v in refusal.items() if k != 'admission_room'},
        )
        cases = [(legacy, expected), (refusal, enriched)]
        cases.extend((invalid, unreadable) for invalid in invalid_replies)
        for child_reply, expected_reply in cases:
            result = runner_proc.Result(2, json.dumps(child_reply).encode(), b'', False, False)
            with self.subTest(reply=child_reply), contextlib.redirect_stdout(io.StringIO()) as stdout, \
                 mock.patch.object(review_runner, 'project_cli', return_value=invoke), \
                 mock.patch.object(review_runner, '_claude_primary_caller', return_value=False), \
                 mock.patch.object(review_runner, 'provider_adapter', return_value=SimpleNamespace(needs_billing_probe=False)), \
                 mock.patch.object(installed_helpers, 'protected_helper', return_value=contextlib.nullcontext(root / 'cli.py')), \
                 mock.patch.object(runner_proc, 'run', return_value=result), \
                 mock.patch.object(cli, '_require_protected_runtime'), mock.patch.object(cli, '_require_own_roots'):
                self.assertEqual(2, cli.main.__wrapped__(args))
                self.assertEqual({**expected_reply, 'error': 'review stopped'}, json.loads(stdout.getvalue()))
                saved = json.loads((work / 'dispatch.json').read_text())
                self.assertEqual(expected_reply['reason_code'], saved['reason_code'])
                for field in ('admission_room', 'result_blockers'):
                    self.assertEqual(expected_reply.get(field), saved.get(field))

    @requirements('RSV-P5', why_not_scenario=WHY)
    def test_retiring_null_body_is_still_charged(self):
        handle = self.releasing_reservation()
        self.store._connection.execute("UPDATE result_reservations SET state='retiring' WHERE run_handle=?", (handle,))
        self.assertEqual(1, self.store._result_counts()[1])
        self.assertEqual(1, result_holders(self.store)['live'])

    @requirements('RSV-P5', why_not_scenario=WHY)
    def test_kept_result_bytes_reduce_admission_room(self):
        self.bound()
        self.publish()
        self.store._result_capacity = replace(self.store._result_capacity,
                                              max_reserved_bytes=MAX_RESULT_BODY_BYTES)
        with self.assertRaisesRegex(HistoryError, 'history_result_capacity$'):
            self.store._check_result_capacity()
        status = self.learning_status()
        self.assertEqual(0, status['project_capacity']['results_in_flight']['live'])
        self.assertEqual(0, status.get('capacity_diagnostics', {}).get('admission_room'))
        self.store._result_capacity = replace(self.store._result_capacity, max_reserved_bytes=3 * MAX_RESULT_BODY_BYTES)
        self.store._check_result_capacity()
        self.assertEqual(2, self.learning_status()['capacity_diagnostics']['admission_room'])
        self.store._result_capacity = replace(self.store._result_capacity, max_entries=2)
        self.assertEqual(1, self.learning_status()['capacity_diagnostics']['admission_room'])

    @requirements('RSV-P5', why_not_scenario=WHY)
    def test_blocker_reports_stop_failure_and_durable_unverified_reason(self):
        handle = self.releasing_reservation()
        self.store._result_capacity = replace(self.store._result_capacity, max_reserved_bytes=MAX_RESULT_BODY_BYTES)
        notes = self.store._recovery_notes = RecoveryNotes()
        counts = dict.fromkeys(RECOVERY_REASONS, 0)
        counts.update(needs_settlement=1, stop_failed=1)
        notes.publish(counts, runs={'needs_settlement': {handle}, 'stop_failed': {handle}},
                      details={handle: 'stop_failed'})
        with self.history_transport() as client:
            blocker, = client.capacity_diagnostics()['result_blockers']
            self.assertEqual('stop_failed', blocker['reason'])
            db = self.store._connection
            db.execute("INSERT INTO takeover_record VALUES ('fake-takeover', ?, '1', ?, '2', 'adopted', 0, 0, 0)",
                       ('b' * 64, b7a.RUNTIME))
            db.execute("INSERT INTO takeover_obligations SELECT kind, identity, 'fake-takeover', request_id, "
                       "'unverified', ? FROM project_holds WHERE kind='reservation'", ('b' * 64,))
            self.assertEqual([{**blocker, 'reason': 'unverified'}], client.capacity_diagnostics()['result_blockers'])
        self.assertEqual('unverified', self.busy_refusal(handle)['result_blockers'][0]['reason'])

    @requirements('RSV-P2', 'RSV-P5', why_not_scenario=WHY)
    def test_diagnostics_wire_rejects_private_fields_and_overlong_lists(self):
        request = history_api.HistoryRequest(1, 'history.capacity_diagnostics', 'capacity-diagnostics',
                                             self.store.project_id, b7a.RUNTIME, {})
        host = ProjectServiceHost.__new__(ProjectServiceHost)
        host._driver = None
        enrolled = SimpleNamespace(role='host', host_client=OWNER_CLIENT)
        host._frontend = SimpleNamespace(context=lambda _: SimpleNamespace(kind='project', enrolled=enrolled))
        self.assertEqual(frozenset({request.operation}), host._authorize_history(request, object()).allowed_operations)
        enrolled.role = 'hook'
        self.assertIsNone(host._authorize_history(request, object()))
        self.assertEqual(MAX_DIAGNOSTIC_RUNS, launch_journal.MAX_ENTRIES)
        pending = {'run_handle': 'hrn_' + 'a' * 12, 'reason': 'settle_failed:record_account_settlement'}
        blocker = {**pending, 'hold_state': 'releasing', 'request_digest_prefix': 'abcd1234'}
        value = {'admission_room': 0, 'recovery_runs': [pending] * MAX_DIAGNOSTIC_RUNS,
                 'result_blockers': [blocker] * MAX_DIAGNOSTIC_RUNS}
        service = b7a.service_for(self.store)
        self.addCleanup(service.close)
        envelope = json.loads(service.handle(history_api.encode_history_request(request), b7a.TOKEN))

        def decode(result):
            return history_api.decode_history_response(canonical_json({**envelope, 'result': result}), request)

        self.assertEqual(value, decode(value))
        for bad in (
            {**value, 'private': 'synthetic'},
            {**value, 'admission_room': True},
            {**value, 'recovery_runs': [pending] * (MAX_DIAGNOSTIC_RUNS + 1)},
            {**value, 'recovery_runs': [{**pending, 'reason': 'synthetic-private-failure'}]},
            {**value, 'recovery_runs': [{**pending, 'run_handle': self.attempt()[0]}]},
            {**value, 'result_blockers': [{**blocker, 'request_digest_prefix': 'a' * 64}]},
        ):
            with self.assertRaisesRegex(HistoryError, 'history_invalid_response'):
                decode(bad)
        with self.assertRaisesRegex(HistoryError, 'history_invalid_request'):
            history_api.encode_history_request(replace(request, payload={'private': 'synthetic'}))

    def restart_reply(self, *, released=False):
        state = SimpleNamespace(root=self.fixture.directory, digest_key=lambda: self.store._result_key)
        directory = state.root / 'projects' / self.store.project_id / 'launches'
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        directory.parent.chmod(0o700)
        directory.parent.parent.chmod(0o700)
        with contextlib.closing(sqlite3.connect(directory.parent / 'history.sqlite3')) as copy:
            self.store._connection.backup(copy)
        (directory.parent / 'history.sqlite3').chmod(0o600)
        held = [('brg_' + 'a' * 32, 'run_slot')]
        with mock.patch.object(service_restart, '_host_refusal', return_value=None), \
             mock.patch.object(service_restart, '_owner_state'), \
             mock.patch('codex_agents.learning_store.LearningState', return_value=state), \
             mock.patch.object(service_restart, '_held_runs', side_effect=[
                 (self.store.project_id, held), (self.store.project_id, [] if released else held)]), \
             mock.patch.object(service_restart, '_service', return_value=('fake',)), \
             mock.patch.object(launch_journal, 'proof_digest', return_value='fake'), \
             mock.patch.object(service_restart, 'prove_no_child', return_value=set()), \
             mock.patch.object(service_restart, '_stop', return_value='stopped'), \
             mock.patch.object(service_restart, '_record', return_value=True):
            return service_restart.restart_service(state.root, state.root)

    @requirements('RSV-P7', why_not_scenario=WHY)
    def test_restart_reports_reservations_when_stop_released_nothing(self):
        self.releasing_reservation()
        reply = self.restart_reply()
        self.assertEqual(('stopped', 0), (reply['outcome'], reply['released_at_stop']))
        self.assertIn('stays charged until the fresh service completes settlement', reply['message'])
        self.assertEqual(1, reply.get('needs_settlement'))
        self.assertEqual(1, reply.get('results_in_flight'))

    def test_restart_and_blockers_use_admissions_verified_leases(self):
        self.releasing_reservation()
        lease = self.store.reserve_result_lease(replace(lease_binding(2), run_handle='hrn_' + 'b' * 48), assignment())
        self.store._result_capacity = replace(self.store._result_capacity, max_reserved_bytes=2 * MAX_RESULT_BODY_BYTES)
        handle = lease.binding.run_handle
        with self.history_transport() as client:
            diagnostics = client.capacity_diagnostics()
            self.assertEqual(0, diagnostics['admission_room'])
            self.assertIn(handle[:16], {blocker['run_handle'] for blocker in diagnostics['result_blockers']})
        reply = self.restart_reply(released=True)
        self.assertEqual(('stopped', 1, 2), (reply['outcome'], reply['released_at_stop'], reply['results_in_flight']))
        self.assertIn('1 of them was released as it stopped.', reply['message'])
        self.assertIn('stays charged until the fresh service completes settlement', reply['message'])

        self.store._connection.execute("UPDATE result_leases SET state_digest=? WHERE run_handle=?", ('0' * 64, handle))
        with self.assertRaisesRegex(HistoryError, 'history_incompatible'):
            self.store._check_result_capacity()
        with self.history_transport() as client, self.assertRaisesRegex(HistoryError, 'history_incompatible'):
            client.capacity_diagnostics()
        reply = self.restart_reply()
        self.assertEqual(('stopped', None, None), (reply['outcome'], reply['needs_settlement'], reply['results_in_flight']))
        self.assertIn('stays charged until the fresh service completes settlement', reply['message'])

    def test_restart_verifies_bound_lease_with_a_kept_result(self):
        self.bound()
        self.publish()
        # A held register row forces admission to verify the bound lease and its retained result record.
        self.store._connection.execute(
            "UPDATE project_holds SET state='held', released_at_ms=NULL, release_kind=NULL WHERE kind='lease'")
        self.base.reserve(2)
        self.assertEqual(1, self.store._result_counts()[1])
        self.assertEqual(1, self.restart_reply()['results_in_flight'])
