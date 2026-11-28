"""S18 PRIMARY ONLY: actual Unix sockets; builder sandbox must not run this module.

TMPDIR=/private/tmp/s18-primary COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=../../scripts
  $PY -B -m unittest tests.test_gate_socket
"""
import json
from pathlib import Path
import tempfile
import threading
import unittest
import tests.support  # noqa: F401
from tests.support import SHORT_TMP
from tests.test_gate_server import edit, server
from tests.test_claude_gate_transport import payload
from test_framework import requirements
from codex_agents.gate_server import GateSocketServer
from codex_agents.gate_hook import exchange_hook, run_hook

class GateSocketTests(unittest.TestCase):
    __why_not_scenario__ = "Isolates the gate/transport boundary; admitted container write runs remain disabled pending S26/S28 and live owner proof."
    @requirements('S18-2', 'S18-4', 'S18-6')
    def test_live_unix_hook_allow_refuse_and_server_disappearance(self):
        for request, expected in ((edit(), 0), (edit('/outside/file'), 2)):
            with tempfile.TemporaryDirectory(dir=SHORT_TMP, prefix='s18-') as directory:
                root = Path(directory).resolve()
                gate, journal = server()
                with GateSocketServer(gate, root / 'gate.sock', root / 'token') as service:
                    errors = []
                    def serve():
                        try:
                            service.serve_once(timeout=1)
                        except Exception as exc:
                            errors.append(exc)
                    worker = threading.Thread(target=serve, daemon=True)
                    worker.start()
                    try:
                        code, _ = run_hook(json.dumps(payload(request)).encode(), exchange=lambda raw: exchange_hook(raw,
                            socket_path=root / 'gate.sock', token_file=root / 'token', run_id='run-1', attempt_id='attempt-1'))
                        self.assertEqual(code, expected)
                    finally:
                        worker.join(2)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(errors, [])
                    self.assertEqual(len(journal.rows), 1)
                code, _ = run_hook(json.dumps(payload()).encode(), exchange=lambda raw: exchange_hook(raw,
                    socket_path=root / 'gate.sock', token_file=root / 'token', run_id='run-1', attempt_id='attempt-1'))
                self.assertEqual(code, 2)

    @requirements('S18-4', 'S18-12')
    def test_disconnected_and_silent_hook_close_gate(self):
        import socket
        for silent in (False, True):
            with tempfile.TemporaryDirectory(dir=SHORT_TMP, prefix='s18-') as directory:
                root = Path(directory).resolve()
                gate, _ = server(lifetime_seconds=0.08)
                with GateSocketServer(gate, root / 'gate.sock', root / 'token') as service:
                    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    client.connect(str(root / 'gate.sock'))
                    if not silent:
                        client.close()
                    try:
                        with self.assertRaises((TimeoutError, ValueError)):
                            service.serve_once(timeout=0.05)
                        self.assertTrue(gate.closed)
                    finally:
                        client.close()
