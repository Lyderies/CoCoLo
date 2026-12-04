"""Check round 3 registration, red proof, and unchanged existing assertions."""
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

# The only old-test edit allowed is this fixture expression and its explanation.
# Exact whole-file comparison after substituting it also preserves all assertions.
old_fixture = ('\t\t\treturn map[string]any{"steps": []any{map[string]any{"id": "S-1", '
               '"state": "DONE", "checks": []any{"C-1"}}}}, nil\n')
new_fixture = ('\t\t\t// Round 3: DONE now requires evidence in addition to the runner status.\n'
               '\t\t\treturn map[string]any{"steps": []any{map[string]any{"id": "S-1", '
               '"state": "DONE", "checks": []any{"C-1"}, "evidence": []any{map[string]any{'
               '"check": "C-1", "id": "E-1", "ref": "commit"}}}}}, nil\n')
tracked = subprocess.check_output(
    ['git', 'ls-files', '*_test.go', 'docs/s36g/snapshots/*'], cwd=root).decode().splitlines()
fixture_changes = 0
for name in tracked:
    before = subprocess.check_output(['git', 'show', f'HEAD:{name}'], cwd=root)
    after = (root / name).read_bytes()
    if name == 's36g_round2_test.go':
        expected = before.decode().replace(old_fixture, new_fixture)
        if before.decode().count(old_fixture) != 1 or after.decode() != expected:
            errors.append('unexpected old-test edit: ' + name)
        elif before != after:
            fixture_changes += 1
    elif before != after:
        errors.append('existing test/snapshot changed: ' + name)

new_tests = re.findall(r'^func (Test\w+)\(', (root / 's36g_round3_test.go').read_text(), re.MULTILINE)
red = (root / 'docs/s36g/ROUND3-RED.log').read_text()
for name in new_tests:
    if f'--- FAIL: {name} ' not in red:
        errors.append('no red evidence: ' + name)
fixture = json.loads((root / 'docs/s36g/core-replies.json').read_text())
core = Path('~/Code/temp/cocolo-s36e/packages/codex-agents/native-package/.codex/'
            'orchestration/codex_agents/core_api.py').expanduser()
core_matches = fixture['core_sha256'] == hashlib.sha256(core.read_bytes()).hexdigest()
if not core_matches:
    errors.append('core capture hash mismatch')
result = {
    'base': subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], cwd=root).decode().strip(),
    'round3_tests': len(new_tests), 'registered_tests': len(tests),
    'existing_assertions_changed': 0, 'existing_snapshots_changed': 0,
    'evidence_fixture_changes': fixture_changes, 'core_capture_hash_matches': core_matches,
    'socket_tests_for_primary': len((root / 'docs/s36g/socket-tests.txt').read_text().splitlines()),
    'metadata_errors': errors,
}
(root / 'docs/s36g/ROUND3-METADATA.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
raise SystemExit(bool(errors))
