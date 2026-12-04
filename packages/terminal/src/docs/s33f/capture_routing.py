"""Append only new routing contract cases; preserve every pre-S33f assertion/fixture.
No daemon, sockets, host tools or provider. Import the core read-only with -I -B -S.
"""
import hashlib
import importlib
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[2]
core = Path('~/Code/temp/orchestrator-child-liveness/.codex/orchestration/codex_agents/core_api.py')
sys.path.insert(0, str(core.parent.parent))
api = importlib.import_module('codex_agents.core_api')
assert api.SCOPES == ('read', 'agent', 'orchestrator', 'confirm', 'owner')
assert 'routing.set' in api.OWNER_ONLY and 'routing.set' in api.NEEDS_CONFIRM
assert all('routing.get' in api.SCOPE_METHODS[s] for s in api.SCOPES)
assert all('routing.set' not in api.SCOPE_METHODS[s] for s in api.SCOPES if s != 'owner')
cases = []
with tempfile.TemporaryDirectory(prefix='s33f-core-') as temp, patch('socket.socket', side_effect=AssertionError('no sockets')):
    records = Path(temp)
    tokens = [{'id': api._hash_token(s+'-fixture-token'), 'scope': s} for s in api.SCOPES]
    (records/'tokens.json').write_text(json.dumps({'tokens': tokens}))
    (records/'tokens.json').chmod(0o600)
    service = api.CoreService(records, records/'NEVER.sock')
    owner = api.Session()
    service.handle(owner, 'initialize', {'protocol':'1.0', 'token':'owner-fixture-token'})
    def capture(method, params, variant):
        try:
            result = {'result':service.handle(owner, method, params)}
        except api.ApiError as error:
            result = service._error_reply(1,error)
            del result['id'], result['jsonrpc']
        cases.append({'method':method,'params':params,'variant':variant,**result})
        return result
    capture('routing.get', {}, 'unknown')
    routing = {'profile':'Custom', 'providers':['Claude'], 'rows':[]}
    for scope in api.SCOPES:
        if scope == 'owner':
            continue
        session = api.Session()
        service.handle(session,'initialize',{'protocol':'1.0','token':scope+'-fixture-token'})
        try:
            service.handle(session,'routing.set',routing)
        except api.ApiError as error:
            assert error.code == 'forbidden', error.code
        else:
            raise AssertionError('non-owner routing write accepted')
        assert not (records/'routing.json').exists()
    first = capture('routing.set', routing, 'confirm')
    assert not (records/'routing.json').exists()
    confirmed = capture('routing.set', {**routing,'confirm_id':first['error']['data']['confirm_id']}, 'confirmed')
    assert confirmed['result']['outcome'] == 'saved'
    assert json.loads((records/'routing.json').read_text())['profile'] == 'Custom'
path = root/'testdata/core-replies.json'
doc = json.loads(path.read_text())
old = [c for c in doc['cases'] if c['method'] not in ('routing.get','routing.set')]
doc['cases'] = old + cases
path.write_text(json.dumps(doc,indent=2,sort_keys=True)+'\n')
(root/'docs/s33f/core-contract.json').write_text(json.dumps({'core':str(core),'sha256':hashlib.sha256(core.read_bytes()).hexdigest(),'scope_checks':'routing.get all scopes; routing.set owner + two-step only','cases':cases},indent=2)+'\n')
print('Core routing scopes and confirmation: passed; sockets blocked; existing cases preserved.')
