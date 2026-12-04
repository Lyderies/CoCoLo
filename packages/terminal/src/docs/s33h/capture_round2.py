"""Capture current settings contracts without sockets, tools, or unrelated recapture."""
import hashlib
import importlib
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[2]
core = root.parent / 'cocolo-s33h-pkg/packages/codex-agents/native-package/.codex/orchestration/codex_agents/core_api.py'
sys.path.insert(0, str(core.parent.parent))
api = importlib.import_module('codex_agents.core_api')
cases = []
with (patch('socket.socket', side_effect=AssertionError('no sockets')),
      patch('subprocess.Popen', side_effect=AssertionError('no tools')),
      patch('os.system', side_effect=AssertionError('no tools')),
      tempfile.TemporaryDirectory(prefix='s33h-round2-') as directory):
    records = Path(directory)
    service = api.CoreService(records, records / 'NEVER-START.sock')
    client = api.in_process(service, api._mint_token(records, 'read'))
    try:
        client.call('initialize', {'protocol': '1.0'})
        goal = records / 'goal/goal.json'
        goal.parent.mkdir()
        for variant, value in (
                ('missing', None),
                ('settings-populated', {'state': 'running', 'ask_list': [
                    'install', 'publish', 'design_choice', 'design-choice', 'Install', 'claude_login'],
                    'ceiling': 3, 'reserve_pct': 75, 'model': 'must-not-escape',
                    'api_key': 'must-not-escape', 'text': '/private/must-not-escape'}),
                ('settings-empty', {'ask_list': []}),
                ('settings-unknown', '{'),
                ('settings-mixed', {'state': 'running', 'ask_list': [
                    'design-choice', 'Install', 'api_key', None, '/private/path']}),
                ('settings-stopped', {'state': 'stopped', 'ask_list': ['design-choice']}),
                ('settings-draft', {'state': 'draft', 'ask_list': ['design-choice']})):
            if value is not None:
                goal.write_text(value if isinstance(value, str) else json.dumps(value))
            result = client.call('settings.get')
            assert result['settings']['limits']['reserve_pct'] == 80
            assert 'must-not-escape' not in json.dumps(result)
            cases.append({'method': 'settings.get', 'variant': variant, 'params': {}, 'result': result})
    finally:
        client.close()
        service.stop()

sha = hashlib.sha256(core.read_bytes()).hexdigest()
fresh = {'contract': 'Current settings.get through real in-process core; sockets/tools blocked',
         'core_sha256': sha, 'cases': cases}
(root / 'docs/s33h/round2-core-replies.json').write_text(json.dumps(fresh, indent=2, sort_keys=True) + '\n')
path = root / 'testdata/core-replies.json'
prior = json.loads(path.read_text())
unchanged = [c for c in prior['cases'] if c['method'] != 'settings.get']
prior['cases'] = unchanged + cases
prior['settings_core_sha256'] = sha
prior['settings_contract'] = 'S33h round 2 in-process core; other cases retain their earlier core provenance'
path.write_text(json.dumps(prior, indent=2, sort_keys=True) + '\n')
assert [c for c in json.loads(path.read_text())['cases'] if c['method'] != 'settings.get'] == unchanged
print(f'{len(cases)} settings cases captured; {len(unchanged)} unrelated cases retained; core SHA {sha}')
