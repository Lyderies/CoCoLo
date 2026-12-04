"""Validate a captured full terminal routing.set request in the real core, entirely in process.

Run with python3 -I -B -S; input is emitted by TestS33fR2TerminalPayload.
"""
import hashlib
import importlib
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


def main():
    root = Path(__file__).resolve().parents[2]
    core = Path('~/Code/temp/orchestrator-child-liveness/.codex/orchestration/codex_agents/core_api.py').expanduser()
    routing = json.loads((root / '.gocache/round2-routing-payload.json').read_text())
    assert len(routing['rows']) == 9
    assert all(row['effort'] and row['fallback'] for row in routing['rows'])
    sys.path.insert(0, str(core.parent.parent))
    with (patch('socket.socket', side_effect=AssertionError('no sockets')),
          patch('subprocess.Popen', side_effect=AssertionError('no external processes')),
          patch('os.system', side_effect=AssertionError('no external commands')),
          tempfile.TemporaryDirectory(prefix='s33f-r2-') as temp):
        api = importlib.import_module('codex_agents.core_api')
        api.CoreService._validate_routing(routing)
        records = Path(temp)
        token = 'round2-owner-fixture-token'
        (records / 'tokens.json').write_text(json.dumps({'tokens': [{'id': api._hash_token(token), 'scope': 'owner'}]}))
        (records / 'tokens.json').chmod(0o600)
        service = api.CoreService(records, records / 'NEVER.sock')
        session = api.Session()
        service.handle(session, 'initialize', {'protocol': '1.0', 'token': token})
        try:
            service.handle(session, 'routing.set', routing)
        except api.ApiError as error:
            assert error.code == 'confirm_required'
            confirm = service._error_reply(1, error)['error']['data']['confirm_id']
        else:
            raise AssertionError('owner confirmation was bypassed')
        assert not (records / 'routing.json').exists()
        reply = service.handle(session, 'routing.set', {**routing, 'confirm_id': confirm})
        assert reply['outcome'] == 'saved'
        saved = service.handle(session, 'routing.get', {})['routing']
        assert all(saved[key] == value for key, value in routing.items())
    evidence = {'core': str(core), 'sha256': hashlib.sha256(core.read_bytes()).hexdigest(),
                'routing': routing, 'outcome': reply['outcome'], 'read_back': saved,
                'sockets': 0, 'external_processes': 0}
    (root / 'docs/s33f/round2-core-contract.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print('Full nine-row terminal payload: actual core validator, owner confirmation and read-back passed; 0 sockets/tools.')


if __name__ == '__main__':
    main()
