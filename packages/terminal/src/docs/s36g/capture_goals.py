"""Goal extension for the inherited capture_core_replies.py; disposable records only."""
import json


def capture_goals(records, capture, write):
    capture('goal.get', variant='missing-goal')
    write('decisions.jsonl', {'id': 'D-contract-goal', 'text': 'Continue?', 'options': ['Yes', 'Later'], 'reason': 'Owner decides', 'recommended': 'Yes'})
    goal_dir = records / 'goal'
    goal_dir.mkdir()
    checks = [{'id': 'C-1', 'text': 'Tests pass', 'kind': 'check', 'status': 'evidence'},
              {'id': 'C-2', 'text': 'Review ready', 'kind': 'review', 'status': 'open'}]
    write('goal/goal.json', {'id': 'G-1', 'text': 'Contract goal', 'state': 'draft', 'iteration': 3,
                             'ceiling': 6, 'checks': checks})
    write('goal/steps.json', {'steps': [
        {'id': 'S-1', 'title': 'Contract step', 'state': 'RUNNING', 'pct': 50,
         'checks': ['C-1', 'C-2'], 'blocks': [{'kind': 'owner', 'ref': 'D-contract', 'recheck': 'answer'}]}]})
    write('goal/evidence.jsonl', {'id': 'E-1', 'check': 'C-1', 'kind': 'test_green', 'ref': 'abc123', 'source': 'U-contract'})
    write('goal/units.jsonl', {'id': 'U-contract', 'step': 'S-1', 'task_kind': 'review', 'state': 'running',
                              'author_provider': 'claude', 'extra': {'route': {'provider': 'codex', 'model': 'gpt-6.1-sol', 'effort': 'medium'}}})
    write('goal/log.jsonl', {'step': 'S-1', 'text': 'Contract log', 'ts': 1795269600})
    for method, params in [('goal.get', {}), ('goal.steps', {'goal_id': 'G-1'}),
                           ('goal.step', {'id': 'S-1'}), ('goal.log', {'goal_id': 'G-1', 'limit': 200}),
                           ('decisions.list', {})]:
        capture(method, params, 'goal-populated')
    commands = [('goal.create', {'text': 'Owner request'}),
                ('goal.create', {'text': 'Draft request', 'draft': True}),
                ('goal.import', {'markdown': '# Imported goal\n- check'}),
                ('goal.approve', {'id': 'G-1'}),
                ('goal.update', {'id': 'G-1', 'change': {'text': 'Revised goal'}}),
                ('goal.update', {'id': 'G-1', 'change': {'step_order': ['S-1']}}),
                ('goal.pause', {'id': 'G-1'}), ('goal.resume', {'id': 'G-1'}),
                ('goal.stop', {'id': 'G-1', 'reason': 'Owner requested stop'})]
    for method, params in commands:
        first = capture(method, params, 'goal-first')
        if 'error' in first:
            assert first['error']['data']['code'] == 'confirm_required', first
            token = first['error']['data']['confirm_id']
            capture(method, {**params, 'confirm_id': token}, 'goal-confirmed')
        else:
            assert method == 'goal.create', first
            assert first['result']['outcome'] == 'requested'
    assert json.loads((goal_dir / 'goal.json').read_text())['state'] == 'draft'
