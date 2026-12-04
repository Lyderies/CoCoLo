"""Capture CONTRACT replies without starting a service or opening sockets.

Exact command, from this worktree:
~/Code/temp/cocolo-tfvenv/bin/python -I -B -S -X pycache_prefix=/dev/null docs/s33b/capture_core_replies.py --core ~/Code/temp/cocolo-s33c-pkg/packages/codex-agents/native-package/.codex/orchestration/codex_agents/core_api.py --output testdata/core-replies.json
"""
import argparse
import hashlib
import importlib
import json
import os
import runpy
import sys
import tempfile
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--core', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--goals', action='store_true')
parser.add_argument('--settings', action='store_true')
args = parser.parse_args()
clock = 1795269600.0
cases = []
if args.goals or args.settings:
    # Reuse the prior report inputs; this run recaptures core dispatch and goal contracts, not report CLI oracles.
    sys.path.insert(0, str(args.core.resolve().parent.parent))
    oracles = json.loads((Path(__file__).resolve().parents[2] / 'testdata/core-replies.json').read_text())['report_oracles']
else:
    oracles = runpy.run_path(str(Path(__file__).resolve().parents[1] / 's33c/capture_reports.py'))['reports'](args.core.resolve())
api = vars(importlib.import_module('codex_agents.core_api'))
assert Path(api['__file__']).resolve() == args.core.resolve()
with tempfile.TemporaryDirectory(prefix='s33b-contract-') as directory:
    records = Path(directory)
    def write(name, value):
        (records / name).write_text(json.dumps(value) + '\n')
        os.utime(records / name, (clock, clock))
    write('tokens.json', {'tokens': [{'id': api['_hash_token']('owner-token'), 'scope': 'owner'}]})
    (records / 'tokens.json').chmod(0o600)
    service = api['CoreService'](records, records / 'NEVER-START.sock', clock=lambda: clock)
    session = api['Session']()
    def capture(method, params=None, variant='populated'):
        params = params or {}
        try:
            reply = {'result': service.handle(session, method, params)}
        except api['ApiError'] as error:
            reply = service._error_reply(1, error)
            del reply['id']
            del reply['jsonrpc']
        cases.append({'method': method, 'variant': variant, 'params': params, **reply})
        return reply
    capture('initialize', {'protocol': '1.0', 'token': 'owner-token'})
    for method in ['state.get', 'usage.get', 'units.list', 'decisions.list', 'queries.list', 'health.get', 'changes.list']:
        capture(method, variant='unknown')
    write('units.jsonl', {'id': 'U-contract', 'kind': 'child', 'state': 'done', 'title': 'Contract run', 'role': 'verifier', 'started': clock, 'last': 'finished', 'result': 'RESULT.txt'})
    capture('units.activity', {'id': 'U-contract'}, 'unknown')
    write('state.json', {'phase': 'build', 'session': 'contract', 'ctx': 10, 'window': 100, 'now': 'Contract capture', 'handoff_replies': 2, 'usage': {'input': 20, 'output': 3, 'windows': [{'label': 'Codex', 'pct': 22}]}})
    write('decisions.jsonl', {'id': 'D-contract', 'text': 'Continue?', 'options': ['Yes', 'Later'], 'reason': 'Owner decides', 'why': {'Yes': 'Continue'}, 'recommended': 'Yes'})
    write('inbox.jsonl', {'query_id': 'Q-contract', 'text': 'Status?', 'ts': clock, 'source': 'owner'})
    write('queries.jsonl', {'query_id': 'Q-contract', 'text': 'Ready', 'tokens_used': 3})
    (records / 'activity.jsonl').write_text(''.join(json.dumps({'unit_id': 'U-contract', 'ts': clock, 'kind': kind, 'text': text}) + '\n' for kind, text in [('tool', 'contract tool call'), ('output', 'contract output')]))
    write('changes.json', {'worktrees': [{'name': 'contract', 'branch': 'feature', 'files': [{'path': 'main.go', 'status': 'M'}], 'commits': [{'id': 'abc123', 'summary': 'Contract commit'}]}]})
    write('diffs.jsonl', {'path': 'main.go', 'diff': '--- a/main.go\n+++ b/main.go\n+contract diff\n'})
    for method in ['state.get', 'usage.get', 'units.list', 'decisions.list', 'queries.list', 'health.get', 'changes.list']:
        capture(method)
    capture('units.activity', {'id': 'U-contract'})
    capture('changes.diff', {'path': 'main.go'})
    (records / 'activity.jsonl').write_text('')
    capture('units.activity', {'id': 'U-contract'}, 'empty')
    write('changes.json', {'worktrees': []})
    capture('changes.list', variant='empty')
    (records / 'units.jsonl').write_text('')
    capture('units.list', variant='empty')
    write('units.jsonl', {'id': 'U-contract', 'kind': 'child', 'state': 'done', 'title': 'Contract run', 'role': 'verifier', 'started': clock, 'last': 'finished', 'result': 'RESULT.txt'})
    capture('runs.list', variant='unit-counts')
    # S33c: real report projections, captured by the same CoreService.handle.
    write('state.json', {'run_counts': oracles['counts'], 'usage': oracles['usage'], 'report_saved_at': clock})
    for method in ['runs.list', 'usage.get', 'health.get']:
        capture(method, variant='reports')
    write('state.json', {'run_counts': 'unknown', 'usage': 'unknown', 'report_saved_at': clock})
    for method in ['runs.list', 'usage.get']:
        capture(method, variant='reports-unknown')
    capture('health.get', {'include_capacity': True}, variant='reports-unknown')
    # Inject only the project-service diagnostic boundary; the core still handles/cleans the reply.
    from unittest.mock import patch
    service.project_root = records
    capacity = {**oracles['capacity'], 'run_slots': {'stuck': 1, 'limit': 6, 'cleanup_pending': 1}}
    with patch('codex_agents.client_runtime.capacity_report_client', return_value=capacity):
        capture('health.get', {'include_capacity': True}, variant='reports-pending')
    capacity['run_slots']['cleanup_pending'] = 0
    with patch('codex_agents.client_runtime.capacity_report_client', return_value=capacity):
        capture('health.get', {'include_capacity': True}, variant='reports-cleared')
    service.project_root = None
    for method in ['install.get', 'settings.get']:
        capture(method, variant='missing')
    capture('query.ask', {'text': 'Contract question', 'mode': 'forward'})
    capture('decision.answer', {'id': 'D-contract', 'choice': 'Yes'})
    for method in ['unit.cancel', 'control.pause', 'control.resume', 'control.handoff', 'control.stop']:
        params = {'id': 'U-contract'} if method == 'unit.cancel' else {}
        first = capture(method, params, 'confirm')
        capture(method, {**params, 'confirm_id': first['error']['data']['confirm_id']}, 'confirmed')
    if args.goals:
        extension = runpy.run_path(str(Path(__file__).resolve().parents[1] / 's36g/capture_goals.py'))
        extension['capture_goals'](records, capture, write)
    if args.settings:
        extension = runpy.run_path(str(Path(__file__).resolve().parents[1] / 's33h/capture_settings.py'))
        extension['capture_settings'](records, capture, write)
args.output.write_text(json.dumps({'contract': 'Shipped core handle(); no sockets or external tools', 'report_oracles': oracles, 'core_sha256': hashlib.sha256(args.core.read_bytes()).hexdigest(), 'cases': cases}, indent=2, sort_keys=True) + '\n')
