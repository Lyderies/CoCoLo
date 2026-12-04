"""Run the S36e goal contract capture with all sockets and external processes forbidden."""
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[2]
sys.argv = [str(root / 'docs/s33b/capture_core_replies.py'), '--core',
            str(Path('~/Code/temp/cocolo-s36e/packages/codex-agents/native-package/.codex/orchestration/codex_agents/core_api.py').expanduser()),
            '--output', str(root / 'docs/s36g/core-replies.json'), '--goals']
with (patch('socket.socket', side_effect=AssertionError('no sockets')),
      patch('subprocess.Popen', side_effect=AssertionError('no external processes')),
      patch('os.system', side_effect=AssertionError('no external commands'))):
    runpy.run_path(sys.argv[0], run_name='__main__')
print('S36e core capture complete; sockets/processes blocked; inherited report inputs retained.')
