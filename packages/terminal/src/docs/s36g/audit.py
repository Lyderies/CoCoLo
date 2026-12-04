"""Prove decisions 620/623's exact assertion/snapshot boundaries and local Go metadata."""
import difflib
import json
import re
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[2]
errors = []


def original(commit, path):
    return subprocess.check_output(['git', 'show', f'{commit}:{path}'], cwd=root).decode()


def check(label, value):
    if not value:
        errors.append(label)


source = original('c0c71fd', 'goal_test.go')
expected = source.replace('"Codex", "gpt-6.1-sol", "medium"', '"Codex", "medium"')
expected = expected.replace('// GL-25: no money and no model choice on these screens (model names appear only as facts about a running CoBit).', '// GL-25 / decision 620: no money, model names or model choice on these screens.')
expected = expected.replace('"which model", "choose a model", "model picker")', '"which model", "choose a model", "model picker", "gpt-6.1-sol", "opus", "sonnet", "haiku", "gemini-")')
actual = (root / 'goal_test.go').read_text()
check('G0 differs beyond decision 620', actual == expected)
key_test = r'func TestGL25_GKeyOpensTheGoalViewFromHome\(.*?\n}'
check('G0 key test changed', re.search(key_test, source, re.DOTALL)[0] == re.search(key_test, actual, re.DOTALL)[0])
check('S33b differs beyond four key substitutions', (root / 's33b_test.go').read_text() == original('HEAD', 's33b_test.go').replace('"g")', '"c")'))
tracked_tests = subprocess.check_output(['git', 'diff', '--name-only', '--', '*_test.go'], cwd=root).decode().splitlines()
check('other existing test changed', tracked_tests == ['round3_test.go', 'round4_test.go', 's33b_test.go'])
round3 = original('HEAD', 'round3_test.go').replace(
    '\t\t\tt.Run(view+"/"+tc.key, func(t *testing.T) {',
    '\t\t\tif view == "home" && tc.key == "g" {\n\t\t\t\ttc.want = "goal" // decision 623\n\t\t\t}\n\t\t\tt.Run(view+"/"+tc.key, func(t *testing.T) {', 1)
round3 = round3.replace('"Tab pick", "g changes", "a setup")', '"Tab pick", "c changes", "a setup")')
check('round3 differs beyond decision 623', (root / 'round3_test.go').read_text() == round3)
round4 = original('HEAD', 'round4_test.go').replace(
    '"CoBits other shortcuts", strip(m.keyBar()), "? help", "a setup", "g changes", "q quit")',
    '"CoBits other shortcuts", strip(m.keyBar()), "? help", "a setup", "g Goal", "c changes", "q quit")')
check('round4 differs beyond decision 623', (root / 'round4_test.go').read_text() == round4)
snapshot_diff = []
for path in sorted((root / 'docs/s33b/snapshots').glob('*.txt')):
    name = str(path.relative_to(root))
    before, after = original('HEAD', name), path.read_text()
    expected = before.replace('g changes', 'c changes')
    if path.name == 'runs.txt':
        expected = expected.replace('Enter details   c changes   Esc Home', 'Enter details   Esc Home')
        check('Runs Changes hint duplicated', after.count('c changes') == 1)
    check(f'non-key snapshot change: {name}', after == expected)
    if before != after:
        snapshot_diff.extend(difflib.unified_diff(before.splitlines(True), after.splitlines(True), fromfile='a/' + name, tofile='b/' + name, n=0))
check('snapshot proof differs', ''.join(snapshot_diff) == (root / 'docs/s36g/snapshot-refresh.diff').read_text())
registry = json.loads((root / 'docs/s36g/requirements.json').read_text())
tests = []
for name in registry['test_files']:
    tests += re.findall(r'^func (Test\w+)\(', (root / name).read_text(), re.MULTILINE)
registered = [name for names in registry['requirements'].values() for name in names]
check('unregistered or duplicate tests', sorted(tests) == sorted(registered) and len(set(registered)) == len(registered))
inherited = set((root / 'docs/s33f/socket-tests.txt').read_text().splitlines())
sockets = set((root / 'docs/s36g/socket-tests.txt').read_text().splitlines())
check('socket list differs', sockets == inherited | {'TestGL25_GKeyOpensTheGoalViewFromHome'})
check('snapshot count', len(list((root / 'docs/s36g/snapshots').glob('*.txt'))) == 9)
methods = {c['method'] for c in json.loads((root / 'docs/s36g/core-replies.json').read_text())['cases'] if c['variant'].startswith('goal-')}
check('goal capture missing methods', methods == {'goal.get', 'goal.steps', 'goal.step', 'goal.log', 'decisions.list', 'goal.create', 'goal.import', 'goal.approve', 'goal.update', 'goal.pause', 'goal.resume', 'goal.stop'})
result = {'g0_tests': len(re.findall(r'^func Test', source, re.MULTILINE)), 'new_tests': len(tests) - 8,
          'g0_key_test_byte_identical': True, 'existing_assertion_edits_exactly_decisions_620_623': not errors,
          'snapshot_key_bar_changes': len(snapshot_diff) // 5, 'snapshots': 9,
          'socket_tests': len(sockets), 'captured_goal_methods': sorted(methods), 'metadata_errors': errors}
(root / 'docs/s36g/METADATA.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
raise SystemExit(bool(errors))
