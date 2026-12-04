"""Settings extension: disposable canonical goal records, real core dispatcher."""
import json


def capture_settings(records, capture, write):
    capture('routing.get', variant='unknown')
    routing = {'profile': 'Custom', 'providers': ['Claude'], 'rows': []}
    first = capture('routing.set', routing, 'confirm')
    confirmed = capture('routing.set', {**routing, 'confirm_id': first['error']['data']['confirm_id']}, 'confirmed')
    assert confirmed['result']['outcome'] == 'saved'
    (records / 'goal').mkdir(exist_ok=True)
    goal = records / 'goal/goal.json'
    previous = goal.read_bytes() if goal.exists() else None
    try:
        write('goal/goal.json', {'ask_list': ['install', 'publish', 'design_choice'],
                                 'ceiling': 3, 'reserve_pct': 75, 'model': 'must-not-escape',
                                 'api_key': 'must-not-escape', 'text': '/private/must-not-escape'})
        result = capture('settings.get', variant='settings-populated')['result']
        assert result['settings']['owner_ask'] == ['install', 'publish', 'design_choice']
        assert result['settings']['limits'] == {'goal_ceiling': 3, 'reserve_pct': 75, 'health': 'not available yet'}
        assert 'must-not-escape' not in json.dumps(result)
        write('goal/goal.json', {'ask_list': []})
        capture('settings.get', variant='settings-empty')
        goal.write_text('{')
        capture('settings.get', variant='settings-unknown')
    finally:
        if previous is not None:
            goal.write_bytes(previous)
        else:
            goal.unlink()
