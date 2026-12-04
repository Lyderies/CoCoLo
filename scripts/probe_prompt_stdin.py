#!/usr/bin/env python3
"""Primary-only live owner-927 probe. No project/state writes; two short status lines."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading


ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATION = ROOT / 'packages/codex-agents/native-package/.codex/orchestration'
sys.path.insert(0, str(ORCHESTRATION))

from codex_agents import bridge, providers  # noqa: E402
from codex_agents.adapters import installed_adapters  # noqa: E402

MARKER = 'PROMPT_STDIN_927_LIVE_MARKER_7b3f2'


def build_launch(provider, executable, root, model):
    """The adapter creates every option, settings file, schema, and stdin byte."""
    export, control = root / 'export', root / 'control'
    for directory in (export, control, root / 'tmp'):
        directory.mkdir(mode=0o700)
    assignment = {
        'assignment_id': 'prompt-stdin-probe', 'task_id': 'prompt-stdin-probe',
        'objective': f'{MARKER}. Reply with the word PROBE-OK in the summary. Do not use tools or change files.',
        'role': 'probe', 'model': model, 'effort': 'low', 'attempt': 1, 'meaningful': True,
        'owned_paths': [], 'context': [],
        'permissions': {'tools': [], 'filesystem': [], 'network': False, 'mcps': [], 'external_effects': False},
        'expected_output': 'PROBE-OK',
        'required_evidence': [{'id': 'reply', 'description': 'Report PROBE-OK without using tools.'}],
        'verification_required': True,
        'bounds': {'max_attempts': 1, 'max_steers_per_attempt': 0, 'max_no_progress_events': 1,
                   'wait_seconds': 1, 'timeout_seconds': 120, 'max_tool_calls': 1},
        'stopping_conditions': ['Reply delivered'], 'prohibited_actions': ['writes', 'network', 'sub-agents'],
    }
    options = dict(route={'model': model, 'effort': 'low'}, assignment=assignment,
        role_prompt='Read-only probe. Do not use tools, write files, or contact external services.',
        export=export, control=control, executable=executable,
        schema=(ORCHESTRATION / 'schemas/result.schema.json').read_bytes())
    if provider == 'claude':
        options['max_turns'] = 1
    adapter = next(value for value in installed_adapters().values() if value.provider_id == provider)
    argv, stdin_data, _ = adapter.bridge_launch(bridge, **options)
    return argv, stdin_data, export, control


def isolated_environment(root, provider):
    """The same client environment a real CoCoLo child gets (providers.client_environment). Login files are never
    copied: a token refresh in a copy could leave the owner's real login stale."""
    return providers.client_environment(os.environ, root / 'tmp')


def probe(provider, model):
    contains_ok = False
    samples = 0
    leaked = False
    stop = threading.Event()
    monitor = None

    def inspect(process):
        nonlocal samples, leaked
        while not stop.is_set():
            try:
                result = subprocess.run(['/bin/ps', '-o', 'args=', '-p', str(process.pid)],
                    capture_output=True, timeout=1, check=False)
                if result.returncode == 0 and result.stdout.strip():
                    samples += 1
                    leaked |= MARKER.encode() in result.stdout
            except (OSError, subprocess.TimeoutExpired):
                pass
            stop.wait(0.1)

    def popen(argv, **kwargs):
        nonlocal monitor
        process = subprocess.Popen(argv, **kwargs)
        monitor = threading.Thread(target=inspect, args=(process,))
        monitor.start()
        return process

    def on_frame(frame):
        nonlocal contains_ok
        if provider == 'claude' and frame.get('type') == 'result':
            contains_ok |= 'PROBE-OK' in json.dumps(frame.get('structured_output', frame.get('result', '')))
        elif provider == 'codex' and frame.get('type') == 'item.completed':
            item = frame.get('item')
            if isinstance(item, dict) and item.get('type') == 'agent_message':
                contains_ok |= 'PROBE-OK' in str(item.get('text', ''))

    outcome = {'returncode': None, 'abort': 'launch_failed'}
    try:
        with tempfile.TemporaryDirectory(prefix='prompt-stdin-927-') as directory:
            root = Path(directory).resolve()
            executable, _ = providers.resolve_client(provider, untrusted=(ROOT,))
            argv, stdin_data, export, control = build_launch(provider, executable, root, model)
            outcome = bridge.run_child(argv, stdin_data=stdin_data,
                environment=isolated_environment(root, provider), cwd=export,
                deadline_seconds=120, on_frame=on_frame, popen=popen)
            if provider == 'codex':
                last = control / 'last-message.json'
                if last.is_file():
                    with last.open('rb') as handle:
                        contains_ok |= b'PROBE-OK' in handle.read(bridge.MAX_RESULT_BYTES + 1)
    except Exception:
        # Never print provider output, credentials, arguments, paths, or exception text.
        pass
    finally:
        stop.set()
        if monitor is not None:
            monitor.join(timeout=2)
    leak_status = str(leaked).lower() if samples else 'unknown'
    code = outcome['returncode']
    abort = outcome['abort'] or 'none'
    print(f'{provider}: exit={code} PROBE-OK={str(contains_ok).lower()} ps_marker={leak_status} abort={abort}', flush=True)
    return code == 0 and contains_ok and samples > 0 and not leaked and outcome['abort'] is None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=('codex', 'claude'), action='append')
    parser.add_argument('--codex-model', default='gpt-6.1-sol')
    parser.add_argument('--claude-model', default='claude-sonnet-5-5')
    args = parser.parse_args()
    success = True
    for provider in args.provider or ('codex', 'claude'):
        success = probe(provider, getattr(args, provider + '_model')) and success
    return 0 if success else 1


if __name__ == '__main__':
    raise SystemExit(main())
