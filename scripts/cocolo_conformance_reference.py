"""Process-free reference ledger fixtures for the portable C3 runner.

Only setup authority (git, owner signature, provider observation) is synthetic.
Result publication, stored bytes, admission, result recording and QA remain shipped code.
These seams confer no native identity, signature, provider or cleanup evidence.
"""
from __future__ import annotations

import base64
import hashlib
import json
from contextlib import contextmanager, ExitStack
from dataclasses import asdict
from pathlib import Path
from unittest import mock


@contextmanager
def ledger_seams():
    from tests import test_bridge as bridge
    from codex_agents import providers
    from codex_agents.learning_engine import OwnerGrantAuthority
    import subprocess

    def fake_tools(directory):
        directory.mkdir(parents=True, exist_ok=True)
        for name in ('codex', 'claude'):
            path = directory / name
            path.write_text('#!/bin/sh\nexit 1\n')
            path.chmod(0o700)
        from tests.learning_support import provider_fixture
        (directory / 'codex-result.json').write_bytes(provider_fixture('codex-rate-limits.json'))
        (directory / 'claude-status.json').write_bytes(provider_fixture('claude-auth-status.json'))
        return {'PATH': str(directory)}

    def key(directory):
        fields = (b'ssh-ed25519', b'x' * 32)
        blob = b''.join(len(field).to_bytes(4, 'big') + field for field in fields)
        private = directory / 'synthetic-owner'
        private.write_bytes(b'no signing authority')
        public = 'ssh-ed25519 ' + base64.b64encode(blob).decode() + ' fixture\n'
        return private, public

    class Observation:
        def __init__(self, project_root, **options):
            directory = Path(providers.TRUSTED_SEARCH_DIRECTORIES[0])
            self.client_path = str(directory / 'codex')
            self.client_sha256 = hashlib.sha256(Path(self.client_path).read_bytes()).hexdigest()
            self.directory = directory
        def request(self, method, params):
            return json.loads((self.directory / 'codex-result.json').read_text()) if method == 'account/rateLimits/read' else {}
        def notify(self, *args):
            pass
        def close(self):
            pass

    def sign(arguments, **options):
        # Only the existing fixture's payload signing helper is permitted. No process is executed.
        if arguments[:3] != ['ssh-keygen', '-Y', 'sign']:
            raise AssertionError('unexpected fixture process request')
        Path(str(arguments[-1]) + '.sig').write_bytes(b'synthetic-signature')
        return subprocess.CompletedProcess(arguments, 0, b'', b'')

    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(bridge, 'git', lambda *args: None))
        stack.enter_context(mock.patch.object(bridge, 'fake_provider_tools', fake_tools))
        stack.enter_context(mock.patch.object(bridge, 'generate_test_owner_key', key))
        stack.enter_context(mock.patch.object(OwnerGrantAuthority, '_verify_payload', return_value=True))
        stack.enter_context(mock.patch.object(providers, 'AppServerSession', Observation))
        stack.enter_context(mock.patch.object(providers, 'read_client_version', return_value='0.164.0'))
        stack.enter_context(mock.patch.object(providers, 'codex_exec_options', return_value=frozenset(
            {'--model', '--ephemeral', '--ignore-user-config', '--ignore-rules', '--json'})))
        stack.enter_context(mock.patch.object(subprocess, 'run', side_effect=sign))
        # Fail closed if a fixture ever grows a process or socket dependency.
        stack.enter_context(mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('C3 process forbidden')))
        yield


def recording_evidence(adapter):
    from tests.test_project_worker_result import ProjectWorkerResultTests
    from tests.test_project_qa_commit import ProjectQACommitTests
    from codex_agents import client_runtime as client
    from codex_agents.history_contracts import HistoryError
    from codex_agents.history_api import HistoryClient
    from codex_agents.orchestration_api import OrchestrationClient, OrchestrationScope, SCOPE_FIELDS
    from codex_agents.result_read_api import ResultReadClient

    from tests.learning_support import assignment
    from codex_agents.bridge import _fenced_result

    with ledger_seams(), ExitStack() as stack:
        worker = ProjectWorkerResultTests('runTest')
        stack.callback(worker.doCleanups)
        # Use a stopped dispatch so omission of its non-null terminal state is observable.
        from tests import test_project_worker_result as worker_module
        observation_type = worker_module.ResultObservation
        with mock.patch.object(worker_module, 'result', return_value=_fenced_result(assignment(), 'cancelled', 'fixture')), \
                mock.patch.object(worker_module, 'ResultObservation', side_effect=lambda claim, stamp, *args:
                                  observation_type(claim, stamp, True, False, 'cancelled')):
            worker.setUp()
        store, binding = worker.store, worker.binding
        scope = OrchestrationScope(**{name: getattr(binding, name) for name in SCOPE_FIELDS})
        endpoint = worker.fixture.directory / 'unused.sock'
        inputs = worker.fixture.assigned
        parent = inputs['permissions']
        terminal = json.loads(store.record(worker.delivery.record_id).content)
        found = {'binding': binding.as_data(), 'delivery': asdict(worker.delivery)}

        # Match exactly the existing HistoryService response metadata (no invented record evidence).
        def read_record(_, record_id):
            from codex_agents.history_api import HistoryRequest, decode_history_response, encode_history_request
            from codex_agents.history_service import HistoryAuthorization, HistoryService
            from codex_agents.history_api import history_request_digest
            token = object()
            def authorize(command, context):
                return HistoryAuthorization(binding.project_id, binding.runtime_digest, history_request_digest(command),
                    'host', frozenset({'history.read_record'})) if context is token else None
            service = HistoryService(binding.project_id, binding.runtime_digest, lambda: store,
                                     authorizer=authorize, close_history=False)
            try:
                command = HistoryRequest(1, 'history.read_record', 'read', binding.project_id,
                                         binding.runtime_digest, {'record_id': record_id})
                return decode_history_response(service.handle(encode_history_request(command), token), command)
            finally:
                service.close()

        def admit(_, reference):
            return store.admit_host_result(reference, assignment=inputs, task=worker.original_task, route=worker.route,
                client_capability=worker.fixture.base.fixture.fixture.clients['bridge-v1'], before_commit=lambda: None)

        stack.enter_context(mock.patch.object(client, 'CollectorPaths'))
        stack.enter_context(mock.patch.object(client, 'read_runtime_hint', return_value=(scope, endpoint, endpoint)))
        stack.enter_context(mock.patch.object(client, 'enroll_clients', return_value={}))
        stack.enter_context(mock.patch.object(HistoryClient, 'result_reference', return_value=found))
        stack.enter_context(mock.patch.object(HistoryClient, 'read_record', read_record))
        stack.enter_context(mock.patch.object(HistoryClient, 'admit_host_result', admit))
        stack.enter_context(mock.patch.object(HistoryClient, 'orchestration_report', side_effect=HistoryError('history_not_found')))
        stack.enter_context(mock.patch.object(ResultReadClient, 'read_result', side_effect=lambda *args: store.read_result(binding)))
        stack.enter_context(mock.patch.object(OrchestrationClient, 'call', return_value={
            'current': {'snapshot': {'client_version': 'codex-host-v1', 'orchestration_id': 'fixture'}}}))
        observation = {'run_handle': binding.run_handle, 'terminal_state': terminal['terminal_state'],
                       'result_attempts': [{'status': 'accepted', 'reason_code': None, 'receipt_id': None}]}
        body = json.loads(worker.body)
        def record(body, observation):
            try:
                reply = client.record_codex_result_client(None, None, worker.original_task, worker.route, inputs, parent,
                                                           body, observation, host_client='codex-host-v1')
            except (client.RuntimeResultError, HistoryError):
                return False
            return reply['ready']
        evidence = {'original': record(body, observation),
                    'edited': record(dict(body, summary=body['summary'] + 'x'), observation),
                    'missing_terminal': record(body, {k: v for k, v in observation.items() if k != 'terminal_state'})}

    with ledger_seams():
        for key, claims in (('failed_check', False), ('unverified_claim', True)):
            qa = ProjectQACommitTests('runTest')
            if claims:
                qa.verifier_changes = {'unverified_claims': ['fixture unverified claim']}
            try:
                qa.setUp()
                if not claims:
                    # Exercise the verifier OPEN boundary, with the same project dependency
                    # seam used by the accepted QA fixture's successful verifier open.
                    from codex_agents.host_result_contracts import WorkerResultContext
                    from codex_agents.learning_store import LedgerError
                    pair = qa.pair
                    wrong_digest = 'f' * 64
                    task = dict(pair.verifier_task, verification_for_outcome=wrong_digest)
                    assigned = dict(pair.verifier_context.assignment, context=[wrong_digest])
                    route = pair.verifier_context.route
                    def dependency(project, task, **options):
                        return pair.store.verification_worker_reference(WorkerResultContext(pair.binding, task),
                            task['verification_for_outcome'], before_reply=lambda: None)
                    with mock.patch.object(pair.ledger, 'verification_worker_result', side_effect=dependency):
                        try:
                            pair.ledger.open_host_run(pair.binding.project_id, assignment=assigned, task=task,
                                route=route, execution_configuration=route['execution_configuration'],
                                client_version='bridge-v1', orchestration_handle=pair.binding.orchestration_handle,
                                now_ms=pair.fixture.base.stamp)
                        except (HistoryError, LedgerError):
                            evidence['wrong_verifier'] = False
                        else:
                            evidence['wrong_verifier'] = True
                    qa.report['deterministic_checks'][0]['passed'] = False
                    qa.receipt = qa.issue(request_id='c3-failed-check')['check_receipt']
                evidence[key] = qa.commit()['accepted']
            finally:
                qa.doCleanups()
    return evidence
