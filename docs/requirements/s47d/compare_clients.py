"""S47D-4 comparison (no model call, no credentials; copied from docs/requirements/s47c/compare_clients.py): run the
exact builds against Phase B's loopback mock through Phase B's native driver, in memory only, and print a scrubbed
summary. PHASE_B_EXPORT is `git archive test/phase-b-cli-contract` with THIS branch's
packages/codex-agents/native-package/.codex/orchestration copied over it (and tests/s47c_launch.py), so the driver
runs CoCoLo's current launch (its launch digest checked equal before the run, G1).
Usage: python -B compare_clients.py PHASE_B_EXPORT CLIS_DIR OUT_JSON claude:2.1.332,2.1.337
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PB, CLIS, OUT = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, str(PB / 'packages/codex-agents'))
from tests import cli_contract_native as native  # noqa: E402
from tests.cli_contract_cases import CASES  # noqa: E402

SELECTED = dict(arg.split(':', 1) for arg in sys.argv[4:]) or {'claude': '2.1.332,2.1.337'}
CODEX = {v: CLIS / f'codex-{v}/node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin/bin/codex'
         for v in SELECTED.get('codex', '').split(',') if v}
CLAUDE = {v: CLIS / f'claude-{v}/node_modules/@anthropic-ai/claude-code-darwin-arm64/claude'
          for v in SELECTED.get('claude', '').split(',') if v}
DISABLED = ('apps', 'plugins', 'remote_plugin', 'multi_agent', 'multi_agent_v2', 'image_generation', 'goals',
            'browser_use', 'browser_use_external', 'computer_use', 'in_app_browser', 'hooks',
            'skill_mcp_dependency_install')
HOME = re.compile(r'/(?:Users|home)/[^/\s"]+')


def scrub(value):
    return json.loads(HOME.sub('~', json.dumps(value)))


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def case(cid):
    return next(c for c in CASES if c.id == cid)


def run_case(provider, executable, cid):
    driver = native.NativeDriver({provider: str(executable)})
    with tempfile.TemporaryDirectory(prefix='s47c-cmp-') as folder:
        obs = driver.run(case(cid), Path(folder))
        launches = [list(a) for a in getattr(driver, '_launches', [])]
    return obs, launches


def sandboxed(executable, args, home):
    env = {'HOME': home, 'CODEX_HOME': home + '/codex', 'PATH': '/usr/bin:/bin', 'TMPDIR': home + '/tmp', 'LANG': 'C.UTF-8'}
    os.makedirs(home + '/codex', exist_ok=True)
    os.makedirs(home + '/tmp', exist_ok=True)
    out = subprocess.run(['sandbox-exec', '-p', '(version 1)(allow default)(deny network-outbound (remote ip))',
                          str(executable), *args], env=env, capture_output=True, text=True, timeout=60)
    return out.returncode, out.stdout, out.stderr


def features(executable, flags):
    with tempfile.TemporaryDirectory(prefix='s47c-f-', dir='/tmp/claude-501/s47d') as home:
        rc, out, _ = sandboxed(executable, [*flags, 'features', 'list'], home)
    rows = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[-1] in ('true', 'false'):
            rows[parts[0]] = {'stage': ' '.join(parts[1:-1]), 'enabled': parts[-1] == 'true'}
    return rc, rows


def frame_names(frames):
    events, items = set(), set()
    for f in frames:
        if isinstance(f, dict):
            events.add(f.get('type'))
            item = f.get('item')
            if isinstance(item, dict):
                items.add(item.get('type'))
    return sorted(e for e in events if e), sorted(i for i in items if i)


def codex_summary(version):
    exe = CODEX[version]
    obs, _ = run_case('codex', exe, 'codex.SO-ACCEPT')
    t = obs.transcript
    req = t['requests'][0]['body'] if t['requests'] else {}
    tools = sorted((x.get('name') or x.get('type')) for x in req.get('tools', []) if isinstance(x, dict))
    roles = [(m.get('role'), m.get('type')) for m in req.get('input', []) if isinstance(m, dict)]
    developer_has_role = any(m.get('role') == 'developer' and 'contract role' in json.dumps(m).lower()
                             for m in req.get('input', []) if isinstance(m, dict))
    events, items = frame_names(t['stdout_frames'])
    launch_flags = []
    for f in DISABLED:
        launch_flags += ['--disable', f]
    launch_flags += ['-c', 'features.multi_agent_v2={enabled=false,disable_native_tools=true}', '-c', 'web_search="disabled"']
    rc_default, default = features(exe, [])
    rc_eff, effective = features(exe, launch_flags)
    with tempfile.TemporaryDirectory(prefix='s47c-h-', dir='/tmp/claude-501/s47d') as home:
        _, help_text, _ = sandboxed(exe, ['exec', '--help'], home)
    options = sorted(set(re.findall(r'^\s+(?:-[A-Za-z0-9], )?(--[a-z0-9][a-z0-9-]*)', help_text, re.M)))
    return {
        'version': version, 'executable_sha256': sha(exe),
        'so_accept_state': t['state'], 'exit_code': t['exit_code'], 'outcome': t['outcome'],
        'request_tools': tools, 'request_input_roles': roles, 'request_input': req.get('input'), 'request_keys': sorted(req), 'developer_message_carries_role_prompt': developer_has_role,
        'events': events, 'items': items, 'outside_attempts': len(t['outside_attempts']),
        'unexpected_paths': t['unexpected_paths'],
        'features_rc': [rc_default, rc_eff],
        'disabled_features': {f: {'exists': f in default, 'effective_enabled': effective.get(f, {}).get('enabled')}
                              for f in DISABLED},
        'code_mode_host': effective.get('code_mode_host'),
        'default_on': sorted(k for k, v in default.items() if v['enabled']),
        'effective_on': sorted(k for k, v in effective.items() if v['enabled']),
        'features_default': default,
        'exec_help_options': options,
    }


def claude_summary(version):
    exe = CLAUDE[version]
    obs, _ = run_case('claude', exe, 'claude.INIT-FRAME')
    t = obs.transcript
    init = next((f for f in t['stdout_frames'] if isinstance(f, dict) and f.get('subtype') == 'init'), {})
    req = t['requests'][0]['body'] if t['requests'] else {}
    tools = sorted(x.get('name') for x in req.get('tools', []) if isinstance(x, dict))
    with tempfile.TemporaryDirectory(prefix='s47c-h-', dir='/tmp/claude-501/s47d') as home:
        env = {'HOME': home, 'CLAUDE_CONFIG_DIR': home + '/c', 'PATH': '/usr/bin:/bin', 'TMPDIR': home, 'LANG': 'C.UTF-8'}
        out = subprocess.run(['sandbox-exec', '-p', '(version 1)(allow default)(deny network-outbound (remote ip))',
                              str(exe), '--help'], env=env, capture_output=True, text=True, timeout=60)
    options = sorted(set(re.findall(r'^\s+(?:-[A-Za-z0-9], )?(--[a-zA-Z0-9][a-zA-Z0-9-]*)', out.stdout, re.M)))
    return {
        'version': version, 'executable_sha256': sha(exe), 'state': t['state'], 'exit_code': t['exit_code'],
        'frame_sequence': ['%s/%s' % (f.get('type'), f.get('subtype')) for f in t['stdout_frames'] if isinstance(f, dict)][:12],
        'ui_invalidate_keys': sorted({k for f in t['stdout_frames'] if isinstance(f, dict) and f.get('subtype') == 'ui_invalidate'
                                      for k in f}),
        'outcome': t['outcome'], 'init_keys': sorted(init), 'init': {k: init.get(k) for k in (
            'permissionMode', 'plugins', 'tools', 'mcp_servers', 'apiKeySource', 'claude_code_version',
            'additional_directories', 'agents', 'skills', 'slash_commands', 'memory_paths', 'capabilities')},
        'request_tools': tools, 'request_count': len(t['requests']), 'request_keys': sorted(req), 'request_system': req.get('system'), 'outside_attempts': len(t['outside_attempts']),
        'unexpected_paths': t['unexpected_paths'], 'help_options': options,
    }


result = {'codex': {v: codex_summary(v) for v in CODEX}, 'claude': {v: claude_summary(v) for v in CLAUDE}}
OUT.write_text(json.dumps(scrub(result), indent=1, sort_keys=True))
print('written')
