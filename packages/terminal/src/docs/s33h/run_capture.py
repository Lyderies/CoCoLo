"""Re-capture from this S33h core with all sockets/external processes forbidden."""
import json
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[2]
sys.argv = [str(root / 'docs/s33b/capture_core_replies.py'), '--core',
            str(root.parent / 'cocolo-s33h-pkg/packages/codex-agents/native-package/.codex/orchestration/codex_agents/core_api.py'),
            '--output', str(root / 'docs/s33h/core-replies.json'), '--settings']
with (patch('socket.socket', side_effect=AssertionError('no sockets')),
      patch('subprocess.Popen', side_effect=AssertionError('no external processes')),
      patch('os.system', side_effect=AssertionError('no external commands'))):
    runpy.run_path(sys.argv[0], run_name='__main__')
fresh = json.loads((root / 'docs/s33h/core-replies.json').read_text())
path = root / 'testdata/core-replies.json'
prior = json.loads(path.read_text())
settings = [c for c in fresh['cases'] if c['method'] == 'settings.get']
prior['cases'] = [c for c in prior['cases'] if c['method'] != 'settings.get'] + settings
prior['settings_core_sha256'] = fresh['core_sha256']
prior['settings_contract'] = 'S33h core handle(); other cases retain their earlier core provenance'
path.write_text(json.dumps(prior, indent=2, sort_keys=True) + '\n')
print('S33h settings capture complete; sockets/processes blocked; earlier method contracts/oracles retained.')
