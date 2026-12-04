"""CAND1-QA-1: the QA field of a close of an orchestration opened before an update, over the real history socket."""
from dataclasses import replace
from pathlib import Path
import queue
import socket
import tempfile
import threading
import unittest
from unittest import mock

import sys

import tests.support  # noqa: F401
from tests.support import SHORT_TMP
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests import test_project_qa_commit  # noqa: E402

from codex_agents import client_runtime
from codex_agents.history_api import history_request_digest
from codex_agents.history_service import HistoryAuthorization, HistoryService
from codex_agents.learning_contracts import parse_bounded_json
from codex_agents.orchestration_api import OrchestrationRequest, SCOPE_FIELDS, OrchestrationScope
from codex_agents.orchestration_store import OrchestrationOwner

B = 'b' * 64


class PreUpdateCloseQATests(unittest.TestCase):
    __why_not_scenario__ = 'Real history service over its unix socket and real owner transactions; native enrollment substituted.'

    def setUp(self):
        self.fixture = test_project_qa_commit.ProjectQACommitTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        fixture = self.fixture
        fixture.report['security_checks'][0]['passed'] = False
        fixture.receipt = fixture.issue(request_id='failed-security')['check_receipt']
        fixture.commit()
        binding = fixture.pair.binding
        self.handle = binding.orchestration_handle
        self.scope_a = OrchestrationScope(**{name: getattr(binding, name) for name in SCOPE_FIELDS})
        self.assertNotEqual(B, self.scope_a.runtime_digest)
        self.scope_b = replace(self.scope_a, runtime_digest=B)
        self.snapshot = parse_bounded_json(fixture.store._connection.execute(
            'SELECT content FROM project_orchestration_checkpoints ORDER BY sequence DESC LIMIT 1').fetchone()[0])['snapshot']
        token = object()

        def authorize(request, caller):
            if caller is not token:
                return None
            return HistoryAuthorization(request.project_id, request.runtime_digest, history_request_digest(request),
                'host', frozenset({'history.orchestration_report'}))
        # The updated service: runtime B, the same store.
        self.service = HistoryService(binding.project_id, B, mock.Mock(return_value=fixture.store), authorizer=authorize)
        self.addCleanup(self.service.close)
        self.temp = tempfile.TemporaryDirectory(prefix='qa1-', dir=SHORT_TMP)
        self.addCleanup(self.temp.cleanup)
        self.endpoint = Path(self.temp.name).resolve() / 'h.sock'
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(self.listener.close)
        self.listener.bind(str(self.endpoint))
        self.listener.listen(4)
        self.listener.settimeout(0.02)
        self.token = token

    def pump(self, work):
        """Run `work` on a client thread; this thread owns the store and the service, so it answers both the
        history socket and the owner transactions the client thread asks for."""
        outcome, asked = {}, queue.Queue()
        self.ask = lambda task: (lambda box: (asked.put((task, box)), box['done'].wait(20), box)[2])(
            {'done': threading.Event()})

        def run():
            try:
                outcome['value'] = work()
            except BaseException as error:  # reported to the test thread
                outcome['error'] = error
        client = threading.Thread(target=run, daemon=True)
        client.start()
        while client.is_alive() or not asked.empty():
            try:
                task, box = asked.get_nowait()
                try:
                    box['value'] = task()
                except BaseException as error:
                    box['error'] = error
                box['done'].set()
            except queue.Empty:
                pass
            try:
                connection, _ = self.listener.accept()
            except (socket.timeout, TimeoutError):
                continue
            with connection:
                connection.settimeout(5)
                data = bytearray()
                while not data.endswith(b'\n') and len(data) < 16384:
                    part = connection.recv(4096)
                    if not part:
                        break
                    data.extend(part)
                connection.sendall(self.service.handle(bytes(data[:-1]), self.token) + b'\n')
        client.join()
        if 'error' in outcome:
            raise outcome['error']
        return outcome['value']

    def cli(self, op, **kwargs):
        outer = self

        class Client:
            def __init__(self, endpoint, scope, **options):
                self.scope = scope

            def call(self, operation, payload, *, request_id):
                request = OrchestrationRequest(1, operation, request_id, self.scope, payload)
                box = outer.ask(lambda: OrchestrationOwner(outer.fixture.store).apply(
                    request, client_version='codex-host-v1', before_commit=lambda: None))
                if 'error' in box:
                    raise box['error']
                return box['value']
        patches = (mock.patch.object(client_runtime, 'CollectorPaths', return_value=object()),
            mock.patch.object(client_runtime, 'read_runtime_hint', return_value=(self.scope_b, Path('/control'), self.endpoint)),
            mock.patch.object(client_runtime, 'enroll_clients'),
            mock.patch.object(client_runtime, 'OrchestrationClient', Client),
            mock.patch.object(client_runtime, 'read_earlier_runtimes', return_value=[self.scope_a.runtime_digest], create=True))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return self.pump(lambda: client_runtime.orchestration_client('/unused', '/unused', 'orchestration.' + op,
            host_client='codex-host-v1', orchestration_handle=self.handle, request_id='cli-' + op,
            **({'status': 'completed'} if op == 'close' else {})))

    @requirements('CAND1-QA-1')
    def test_close_after_update_carries_the_not_accepted_qa(self):
        closed = self.cli('close')
        self.assertTrue(closed['opened_before_update'])
        self.assertEqual('completed', closed['status'])
        self.assertEqual(['security_checks'], list(closed['qa']['not_accepted_reasons'].values())[0])
        self.assertEqual(1, len(closed['qa']['not_accepted_reasons']))

    @requirements('CAND1-QA-1')
    def test_status_after_update_is_refused_as_another_scope_never_a_silent_gap(self):
        # Only a close reads an earlier scope (S37-R8b-4); a status keeps its documented refusal.
        with self.assertRaises(client_runtime.RuntimeOrchestrationError) as caught:
            self.cli('status')
        self.assertEqual('history_orchestration_other_scope', caught.exception.reason_code)


if __name__ == '__main__':
    unittest.main()
