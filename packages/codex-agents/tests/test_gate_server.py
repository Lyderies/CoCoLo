"""S18 pre-effect custody. Only temporary files and fake approvers."""
from copy import deepcopy
import importlib
from pathlib import Path
import tempfile
import threading
import time
import unittest
import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import gate_policy as gp
NOW = 1_800_000_000_000
LAYER = {'write_paths': ['src/'], 'conditional_paths': [], 'commands': [['touch'], ['cat']]}

def policy():
    return gp.build_policy(LAYER, LAYER)

def edit(path='/workspace/src/a'):
    return {'tool_name': 'Write', 'tool_input': {'file_path': path, 'content': 'x'}, 'cwd': '/workspace'}

class MemoryJournal:
    def __init__(self):
        self.rows = []
    def append(self, row):
        self.rows.append(deepcopy(row))
        return True

def server(provider='claude', **options):
    module = importlib.import_module('codex_agents.gate_server')
    journal = options.pop('journal', MemoryJournal())
    return module.GateServer(provider=provider, run_id='run-1', attempt_id='attempt-1', policy=policy(),
                             journal=journal, now_ms=lambda: NOW, **options), journal

class GateServerTests(unittest.TestCase):
    __why_not_scenario__ = "Isolates the gate/transport boundary; admitted container write runs remain disabled pending S26/S28 and live owner proof."
    @requirements('S18-1')
    def test_record_before_allow_single_use_and_attempt_binding(self):
        gate, journal = server()
        ticket = gate.authorize('e', edit())
        self.assertEqual(ticket['outcome'], 'allow')
        self.assertEqual(len(journal.rows), 1)
        for key in ('run_id', 'attempt_id', 'effect_id', 'request_digest'):
            self.assertEqual(journal.rows[0][key], ticket[key])
        self.assertEqual(journal.rows[0]['policy_digest'], policy().digest)
        effect = gate.effect('e', edit())
        for key in ('run_id', 'attempt_id', 'effect_id', 'request_digest'):
            self.assertFalse(gate.consume(dict(effect, **{key: 'wrong'}), ticket, now_ms=NOW))
        self.assertFalse(gate.consume(effect, dict(ticket, expires_at_ms=NOW + 99999), now_ms=NOW))
        self.assertTrue(gate.consume(effect, ticket, now_ms=NOW))
        self.assertFalse(gate.consume(effect, ticket, now_ms=NOW))
        self.assertEqual(gate.authorize('e', edit())['outcome'], 'refuse')
        self.assertEqual(len(journal.rows), 1)

    @requirements('S18-1', 'S18-4')
    def test_missing_record_failure_forgery_and_expiry(self):
        for fault in (None, OSError('closed'), TimeoutError()):
            class BrokenJournal:
                def append(self, row):
                    if isinstance(fault, Exception):
                        raise fault
                    return fault
            gate, _ = server(journal=BrokenJournal())
            ticket = gate.authorize('e', edit())
            self.assertEqual(ticket['outcome'], 'refuse')
            self.assertFalse(gate.consume(gate.effect('e', edit()), dict(ticket, outcome='allow'), now_ms=NOW))
        gate, _ = server()
        ticket = gate.authorize('e', edit())
        self.assertFalse(gate.consume(gate.effect('e', edit()), ticket, now_ms=ticket['expires_at_ms']))

    @requirements('S18-9', 'S18-4')
    def test_owner_exact_question_600_seconds_and_explicit_answer(self):
        for answer, expected in ((True, 'allow'), (False, 'refuse'), (None, 'refuse'), ('allow', 'refuse')):
            calls = []
            def owner(question, *, timeout):
                calls.append((question, timeout))
                return answer
            gate, journal = server(owner=owner)
            request = edit('/workspace/other')
            self.assertEqual(gate.authorize('e', request)['outcome'], expected)
            self.assertEqual(calls[0][1], 600)
            self.assertEqual(calls[0][0]['request_digest'], gate.effect('e', request)['request_digest'])
            self.assertEqual(len(journal.rows), 1)
        gate, journal = server(owner=lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
        self.assertEqual(gate.authorize('e', edit('/workspace/other'))['outcome'], 'refuse')
        self.assertEqual(journal.rows[0]['rule'], 'owner_timeout')

    @requirements('S18-4', 'S18-9', 'S18-12')
    def test_silent_approver_actually_times_out_and_closes_authority(self):
        release = threading.Event()
        try:
            gate, _ = server(owner=lambda *a, **k: release.wait())
            start = time.monotonic()
            self.assertEqual(gate.authorize('e', edit('/workspace/other'), timeout=0.02)['outcome'], 'refuse')
            self.assertLess(time.monotonic() - start, 0.5)
            self.assertTrue(gate.closed)
            self.assertEqual(gate.authorize('e2', edit())['outcome'], 'refuse')
        finally:
            release.set()

    @requirements('S18-1', 'S18-12')
    def test_capacity_private_journal_and_lifetime(self):
        module = importlib.import_module('codex_agents.gate_server')
        gate, journal = server(max_effects=1)
        self.assertEqual(gate.authorize('e', edit())['outcome'], 'allow')
        self.assertEqual(gate.authorize('e2', edit())['outcome'], 'refuse')
        self.assertEqual(len(journal.rows), 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'gate.jsonl'
            with module.DecisionJournal(path, max_records=1, max_bytes=4096) as durable:
                gate, _ = server(journal=durable)
                ticket = gate.authorize('e', edit())
                self.assertEqual(ticket['outcome'], 'allow')
                self.assertIn(ticket['request_digest'].encode(), path.read_bytes())
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(gate.authorize('e2', edit())['outcome'], 'refuse')
            with self.assertRaises((OSError, ValueError)):
                module.DecisionJournal(path)
        gate, _ = server(lifetime_seconds=0.01)
        time.sleep(0.02)
        self.assertEqual(gate.authorize('e', edit())['outcome'], 'refuse')
        for request in (None, {'tool_name': 'Write'}, dict(edit(), unknown=True)):
            gate, _ = server()
            self.assertEqual(gate.authorize('e', request)['outcome'], 'refuse')

    @requirements('S18-12')
    def test_gate_lifetime_byte_cap_exact_limit_accepted_one_past_refused_next_gate_recovers(self):
        from unittest import mock
        module = importlib.import_module('codex_agents.gate_server')
        probe, probe_journal = server()
        self.assertEqual(probe.authorize('e1', edit())['outcome'], 'allow')
        size = len(module.canonical(probe_journal.rows[0]))
        with mock.patch.object(module, 'MAX_LIFETIME_BYTES', size):
            gate, journal = server()
            self.assertEqual(gate.authorize('e1', edit())['outcome'], 'allow')
            self.assertEqual(gate._bytes, size)
            self.assertEqual(gate.authorize('e2', edit())['outcome'], 'refuse')
            self.assertEqual(len(journal.rows), 1)
            self.assertEqual(gate._bytes, size)
        with mock.patch.object(module, 'MAX_LIFETIME_BYTES', size - 1):
            gate, journal = server()
            self.assertEqual(gate.authorize('e1', edit())['outcome'], 'refuse')
            self.assertEqual(journal.rows, [])
        gate, journal = server()
        self.assertEqual(gate.authorize('e1', edit())['outcome'], 'allow')
        self.assertEqual(len(journal.rows), 1)

    @requirements('S18-12')
    def test_socket_service_received_bytes_and_connection_caps_at_the_boundary(self):
        import json
        from unittest import mock
        from tests.support import SHORT_TMP
        module = importlib.import_module('codex_agents.gate_server')
        from tests.test_claude_gate_transport import payload

        def frame(root, effect_id):
            # Padding keeps each frame larger than the journal row so only the service cap is crossed.
            hook = dict(payload(edit()), tool_use_id=effect_id)
            hook['tool_input'] = dict(hook['tool_input'], content='x' * 2000)
            return module.canonical({'run_id': 'run-1', 'attempt_id': 'attempt-1',
                                     'token': (root / 'token').read_text(), 'hook': hook})

        def decision(service, raw):
            return json.loads(service.handle_request(raw))['hookSpecificOutput']['permissionDecision']

        def fresh(directory):
            root = Path(directory).resolve()
            gate, journal = server()
            return root, gate, journal, module.GateSocketServer(gate, root / 'gate.sock', root / 'token')

        for cap_name, limit in (('MAX_LIFETIME_BYTES', None), ('MAX_EFFECTS', 2)):
            with tempfile.TemporaryDirectory(dir=SHORT_TMP, prefix='s18-') as directory:
                root, gate, journal, service = fresh(directory)
                try:
                    frames = [frame(root, name) for name in ('e1', 'e2', 'e3')]
                    cap = limit if limit is not None else len(frames[0]) + len(frames[1])
                    with mock.patch.object(module, cap_name, cap):
                        self.assertEqual(decision(service, frames[0]), 'allow')
                        self.assertEqual(decision(service, frames[1]), 'allow')
                        self.assertFalse(gate.closed)
                        self.assertEqual(decision(service, frames[2]), 'deny')
                        self.assertTrue(gate.closed)
                    self.assertEqual(len(journal.rows), 2)
                finally:
                    service.close()
            if limit is None:
                # One byte past the limit: the second frame itself is refused.
                with tempfile.TemporaryDirectory(dir=SHORT_TMP, prefix='s18-') as directory:
                    root, gate, journal, service = fresh(directory)
                    try:
                        first, second = frame(root, 'e1'), frame(root, 'e2')
                        with mock.patch.object(module, cap_name, len(first) + len(second) - 1):
                            self.assertEqual(decision(service, first), 'allow')
                            self.assertEqual(decision(service, second), 'deny')
                        self.assertTrue(gate.closed)
                        self.assertEqual(len(journal.rows), 1)
                    finally:
                        service.close()
            with tempfile.TemporaryDirectory(dir=SHORT_TMP, prefix='s18-') as directory:
                root, gate, journal, service = fresh(directory)
                try:
                    self.assertEqual(decision(service, frame(root, 'e1')), 'allow')
                    self.assertEqual(len(journal.rows), 1)
                finally:
                    service.close()

    @requirements('S18-1', 'S18-12')
    def test_journal_fsync_failure_and_silent_recorder_never_publish(self):
        from unittest import mock
        from codex_agents.gate_server import DecisionJournal
        with tempfile.TemporaryDirectory() as directory:
            with DecisionJournal(Path(directory) / 'gate') as journal:
                gate, _ = server(journal=journal)
                with mock.patch('codex_agents.gate_server.os.fsync', side_effect=OSError('disk')):
                    self.assertEqual(gate.authorize('e', edit())['outcome'], 'refuse')
                self.assertTrue(gate.closed)
        release = threading.Event()
        class SilentRecorder:
            def append(self, row):
                return release.wait()
        try:
            gate, _ = server(journal=SilentRecorder())
            self.assertEqual(gate.authorize('e', edit(), timeout=0.02)['outcome'], 'refuse')
            self.assertTrue(gate.closed)
        finally:
            release.set()

    @requirements('S18-1')
    def test_registered_gate_checks_attempt_and_never_trusts_json_allow(self):
        from codex_agents.adapters.claude import ClaudeAdapter
        from codex_agents.hook_config import registered_gate
        adapter = ClaudeAdapter()
        gate, _ = server()
        adapter.bind_gate(gate)
        class Registry:
            def pinned_adapter(self, route):
                return adapter
        route = {'provider': 'claude', 'run_id': 'run-1', 'attempt_id': 'attempt-1', 'mode': 'contained-write'}
        ticket = gate.authorize('e', edit())
        effect = gate.effect('e', edit())
        for field in ('run_id', 'attempt_id'):
            self.assertEqual(registered_gate(dict(route, **{field: 'other'}), effect, ticket,
                             now_ms=NOW, registry=Registry(), catalogue=None)['decision'], 'deny')
        self.assertEqual(registered_gate(route, effect, ticket, now_ms=NOW,
                         registry=Registry(), catalogue=None), {'decision': 'allow'})
        self.assertEqual(registered_gate(route, effect, ticket, now_ms=NOW,
                         registry=Registry(), catalogue=None)['decision'], 'deny')

    @requirements('S18-2', 'S18-4', 'S18-6')
    def test_socket_service_protocol_without_opening_a_socket(self):
        import json
        from tests.support import SHORT_TMP
        from codex_agents.gate_server import GateSocketServer, canonical
        from tests.test_claude_gate_transport import payload
        for bad_field in (None, 'token', 'run_id', 'attempt_id'):
            with tempfile.TemporaryDirectory(dir=SHORT_TMP, prefix='s18-') as directory:
                root = Path(directory).resolve()
                gate, journal = server()
                service = GateSocketServer(gate, root / 'gate.sock', root / 'token')
                try:
                    request = {'run_id': 'run-1', 'attempt_id': 'attempt-1',
                               'token': (root / 'token').read_text(), 'hook': payload()}
                    if bad_field:
                        request[bad_field] = 'wrong'
                    response = json.loads(service.handle_request(canonical(request)))
                    self.assertEqual(response['hookSpecificOutput']['permissionDecision'], 'deny' if bad_field else 'allow')
                    self.assertEqual(len(journal.rows), 0 if bad_field else 1)
                    self.assertIsNone(service._listener)
                finally:
                    service.close()
