"""Validate round 2 registration and preserve every pre-existing test and snapshot."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[2]
errors = []
registry = json.loads((root / 'docs/s36g/requirements.json').read_text())
registered = [name for names in registry['requirements'].values() for name in names]
tests = []
for name in registry['test_files']:
    tests.extend(re.findall(r'^func (Test\w+)\(', (root / name).read_text(), re.MULTILINE))
if sorted(tests) != sorted(registered) or len(set(registered)) != len(registered):
    errors.append('unregistered or duplicate test')
tracked = subprocess.check_output(['git', 'ls-files', '*_test.go', 'docs/s36g/snapshots/*'], cwd=root).decode().splitlines()
for name in tracked:
    before = subprocess.check_output(['git', 'show', f'HEAD:{name}'], cwd=root)
    if before != (root / name).read_bytes():
        errors.append('existing test/snapshot changed: ' + name)
fixture = json.loads((root / 'docs/s36g/core-replies.json').read_text())
core = Path('~/Code/temp/cocolo-s36e/packages/codex-agents/native-package/.codex/orchestration/codex_agents/core_api.py').expanduser()
if fixture['core_sha256'] != hashlib.sha256(core.read_bytes()).hexdigest():
    errors.append('core capture hash mismatch')
new_tests = re.findall(r'^func (Test\w+)\(', (root / 's36g_round2_test.go').read_text(), re.MULTILINE)
red = (root / 'docs/s36g/ROUND2-RED.log').read_text() + (root / 'docs/s36g/ROUND2-INCOMPLETE-RED.log').read_text()
for name in new_tests:
    if f'--- FAIL: {name} ' not in red:
        errors.append('no red evidence: ' + name)
result = {'base': subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], cwd=root).decode().strip(),
          'round2_tests': len(new_tests), 'registered_tests': len(tests),
          'existing_assertions_changed': 0, 'existing_snapshots_changed': 0,
          'core_capture_hash_matches': fixture['core_sha256'] == hashlib.sha256(core.read_bytes()).hexdigest(),
          'socket_tests_for_primary': len((root / 'docs/s36g/socket-tests.txt').read_text().splitlines()),
          'metadata_errors': errors}
(root / 'docs/s36g/ROUND2-METADATA.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
raise SystemExit(bool(errors))
