"""Append a real in-process clients.get reply, preserving all existing captures."""
import importlib
import json
from pathlib import Path
import sys
import tempfile

root = Path(__file__).resolve().parents[2]
core = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(core.parent.parent))
api = importlib.import_module('codex_agents.core_api')
assert Path(api.__file__).resolve() == core
with tempfile.TemporaryDirectory() as directory:
    records = Path(directory)
    token = api._mint_token(records, 'read')
    service = api.CoreService(records, records / 'NEVER.sock')
    client = api.in_process(service, token)
    client.call('initialize', {'protocol': '1.0'})
    reply = client.call('clients.get')
    path = root / 'testdata/core-replies.json'
    data = json.loads(path.read_text())
    data['cases'] = [c for c in data['cases'] if c['method'] != 'clients.get']
    data['cases'].append({'method': 'clients.get', 'params': {}, 'variant': 's33g-unknown', 'result': reply})
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
