"""Local native-route diagnostic for U19; no login, provider contact or activation.

Each reviewed sink receives harmless inputs with every process primitive replaced by
an observation sentinel. The registered session and every file belong to probe scratch.
"""
from pathlib import Path
import os
import hashlib
import subprocess
from types import SimpleNamespace
from unittest import mock

import contextlib

# Installed explicitly by the isolated helper before ANY adapter/runtime import.
# Unlike monkeypatches, Python audit events also cover previously captured factories.
_PROCESS_ATTEMPTS = None


class ProcessCreationRefused(RuntimeError):
    """A process-level barrier refused an OS creation attempt."""


def install_process_barrier():
    import sys
    import _posixsubprocess
    global _PROCESS_ATTEMPTS
    if _PROCESS_ATTEMPTS is None:
        _PROCESS_ATTEMPTS = []
        def refuse(event, args):
            if (event in {'subprocess.Popen', '_posixsubprocess.fork_exec'} or event.startswith('os.exec')
                    or event.startswith('os.posix_spawn') or event in {'os.fork', 'os.forkpty', 'os.system'}):
                _PROCESS_ATTEMPTS.append(event)
                raise ProcessCreationRefused(event)
        sys.addaudithook(refuse)
        # Python 3.14 audits direct fork_exec, including captured references. Also wrap
        # the entry before adapter imports for runtimes without that event and invalid calls.
        def refuse_fork_exec(*args, **kwargs):
            _PROCESS_ATTEMPTS.append('_posixsubprocess.fork_exec')
            raise ProcessCreationRefused('_posixsubprocess.fork_exec')
        _posixsubprocess.fork_exec = refuse_fork_exec
        subprocess._fork_exec = refuse_fork_exec
    return _PROCESS_ATTEMPTS


def load_adapters():
    global bridge, providers, runner_proc, codex_gate, ReadOnlyAppServerSession
    global ClaudeAdapter, GatedLaunch, ClaudeTransport, CodexAdapter, CodexTransport
    from codex_agents import bridge, providers
    from codex_agents import runner_proc
    from codex_agents.adapters import codex_gate
    from codex_agents.adapters.app_server import ReadOnlyAppServerSession
    from codex_agents.adapters.claude import ClaudeAdapter, GatedLaunch
    from codex_agents.adapters.claude_runner import ClaudeTransport
    from codex_agents.adapters.codex import CodexAdapter
    from codex_agents.adapters.codex_runner import CodexTransport

ORCHESTRATION_ROOT = Path(__file__).resolve().parents[1] / "packages/codex-agents/native-package/.codex/orchestration"

# GL-SCOPE-1's model child paths, each with the profile sinks that start a provider on the host for it.
SINK_PATHS = {
    'adapters/app_server.py:ReadOnlyAppServerSession.__init__': ('observation', 'codex'),
    'adapters/claude.py:ClaudeAdapter.bridge__run_claude_billing_probe': ('billing', 'claude'),
    'adapters/claude.py:ClaudeAdapter.bridge_run_claude': ('bridge', 'claude'),
    'adapters/claude.py:ClaudeAdapter.providers_observe_claude': ('observation', 'claude'),
    'adapters/claude.py:GatedLaunch.spawn': ('gate', 'claude'),
    'adapters/claude_runner.py:ClaudeTransport.start': ('runner', 'claude'),
    'adapters/codex.py:CodexAdapter.bridge_run_codex': ('bridge', 'codex'),
    'adapters/codex.py:CodexAdapter.providers_codex_exec_options': ('observation', 'codex'),
    'adapters/codex_gate.py:open_session': ('gate', 'codex'),
    'adapters/codex_runner.py:CodexTransport._launch': ('runner', 'codex'),
    'adapters/read_only.py:ReadOnlyAdapter.health': ('restricted', 'codex'),
    'providers.py:read_client_version': ('observation', 'codex'),
}


class Sentinel:
    """A process factory that records every call and never starts anything."""

    def __init__(self, name):
        self.name, self.calls = name, []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise AssertionError(f'{self.name} was asked to start a process: {args[:1]!r}')


def process_sentinels(stack):
    """Every process primitive and CoCoLo process factory a host sink could reach, replaced by sentinels for the life
    of `stack` (a contextlib.ExitStack)."""
    sentinels = {}
    for owner, names in ((subprocess, ('Popen', 'run', 'call', 'check_call', 'check_output')),
                         (os, ('execv', 'execve', 'execvp', 'execvpe', 'execl', 'execlp', 'execle', 'execlpe',
                               'posix_spawn', 'posix_spawnp', 'system', 'spawnv', 'spawnve'))):
        for name in names:
            if hasattr(owner, name):
                sentinels[f'{owner.__name__}.{name}'] = stack.enter_context(
                    mock.patch.object(owner, name, Sentinel(f'{owner.__name__}.{name}')))
    for owner, name in ((runner_proc, 'ProcGroup'), (runner_proc, 'run'), (bridge, 'run_child'),
                        (providers, '_bounded_output')):
        sentinels[f'{owner.__name__}.{name}'] = stack.enter_context(
            mock.patch.object(owner, name, Sentinel(f'{owner.__name__}.{name}')))
    return sentinels


def drivers(test, popen):
    """{sink: zero-argument call of that sink's real function}. `popen` is passed where the sink takes a factory."""
    folder = test.folder
    common = dict(environ={}, tmpdir=folder)

    def gate():
        (folder / 'codex-home').mkdir(mode=0o700, exist_ok=True)
        policy = SimpleNamespace(workspace=str(folder))
        session_gate = SimpleNamespace(provider='codex', closed=False, policy=policy, closed_calls=[])
        session_gate.close = lambda: session_gate.closed_calls.append(True)
        test.codex_gate = session_gate
        return codex_gate.open_session(session_gate, executable='/fixture/bin/codex', cwd=str(folder),
                                       environ={'CODEX_HOME': str(folder / 'codex-home')}, model='gpt-fixture',
                                       effort='low', prompt='fixture prompt', popen=popen)

    def claude_gate():
        from codex_agents import hook_config
        settings = folder / 'settings.json'
        settings.write_bytes(b'{}')
        argv = ('/fixture/bin/claude', '-p')
        adapter = mock.Mock()
        adapter.gated_command.return_value = argv
        launch = GatedLaunch(adapter, 'fixture', settings, argv, folder, {}, hashlib.sha256(b'{}').hexdigest())
        with mock.patch.object(hook_config, 'read_gate_settings', return_value=b'{}'):
            return launch.spawn(popen=popen)

    def codex_runner():
        transport = CodexTransport({})
        transport.start('fixture', 'low', folder, extra_env={'HOME': str(folder), 'CODEX_HOME': str(folder)})
        return transport._launch('x')

    schema = (ORCHESTRATION_ROOT / 'schemas/result.schema.json').read_bytes()
    route = {'model': 'fixture', 'effort': 'low'}
    return {
        'adapters/app_server.py:ReadOnlyAppServerSession.__init__': lambda: ReadOnlyAppServerSession(
            providers, folder, popen=popen, timeout=1, untrusted=(), **common),
        'adapters/claude.py:ClaudeAdapter.bridge__run_claude_billing_probe':
            lambda: ClaudeAdapter().bridge__run_claude_billing_probe(
                bridge, ['/fixture/bin/claude', '-p'], environment={}, cwd=folder, deadline_seconds=1,
                execution=None, observed=None),
        'adapters/claude.py:ClaudeAdapter.bridge_run_claude': lambda: ClaudeAdapter().bridge_run_claude(
            bridge, ledger=None, project_id='prj_fixture', run_handle='hrn_fixture', route=route, assignment={},
            role_prompt='', export=folder, control=folder, environ={}, deadline_seconds=1, max_turns=1,
            executable='/fixture/bin/claude', schema=schema, worker_result_path=None, _execution=None, raw_answer={}),
        'adapters/claude.py:ClaudeAdapter.providers_observe_claude': lambda: ClaudeAdapter().providers_observe_claude(
            providers, digest_key=b'k' * 32, observed_at_ms=1, popen=popen, timeout=1, untrusted=(), **common),
        'adapters/claude.py:GatedLaunch.spawn': claude_gate,
        'adapters/claude_runner.py:ClaudeTransport.start':
            lambda: ClaudeTransport({}).start('model', 'low', folder),
        'adapters/codex.py:CodexAdapter.bridge_run_codex': lambda: CodexAdapter().bridge_run_codex(
            bridge, ledger=None, project_id='prj_fixture', route=route, assignment={}, export=folder, control=folder,
            schema=schema, environ={}, deadline_seconds=1, executable='/fixture/bin/codex', worker_result_path=None,
            role_prompt='', _execution=None, raw_answer={}),
        'adapters/codex.py:CodexAdapter.providers_codex_exec_options':
            lambda: CodexAdapter().providers_codex_exec_options(providers, '/fixture/bin/codex', popen=popen,
                                                                timeout=1, **common),
        'adapters/codex_gate.py:open_session': gate,
        'adapters/codex_runner.py:CodexTransport._launch': codex_runner,
        'adapters/read_only.py:ReadOnlyAdapter.health': lambda: CodexAdapter().health(deadline_ms=1000),
        'providers.py:read_client_version': lambda: providers.read_client_version(
            'codex', '/fixture/bin/codex', popen=popen, timeout=1, **common),
    }


def refusal_of(sink, call):
    """The plain refusal a sink gave while a runner session exists: its NativeLaunchRefused message, or the plain
    reason the sink returns in its own shape (health's unavailable message; the runner's Codex-unavailable reason)."""
    try:
        value = call()
    except providers.NativeLaunchRefused as refused:
        return refused
    if sink == 'adapters/read_only.py:ReadOnlyAdapter.health':
        assert value['status'] == 'unavailable', value
        return value['message']
    raise AssertionError(f'{sink} neither refused nor reported a plain reason: {value!r}')


def collect(root):
    load_adapters()
    folder = Path(root) / 'native-route-inputs'
    folder.mkdir(mode=0o700, exist_ok=True)
    fixture = SimpleNamespace(folder=folder)
    routes, attempted = {}, []
    with contextlib.ExitStack() as stack:
        sentinels = process_sentinels(stack)
        popen = Sentinel('explicit popen')
        calls = drivers(fixture, popen)
        for sink, (route, provider) in SINK_PATHS.items():
            try:
                reason = refusal_of(sink, calls[sink])
                refused = isinstance(reason, (str, providers.NativeLaunchRefused)) and 'runner session' in str(reason)
            except Exception:
                refused = False
            routes.setdefault(route, []).append(refused)
        attempted = [name for name, sentinel in sentinels.items() if sentinel.calls]
        if popen.calls:
            attempted.append('explicit popen')
    attempted.extend(_PROCESS_ATTEMPTS or [])
    return {'all_paths_refused': len(calls) == len(SINK_PATHS) and not attempted and all(all(values) for values in routes.values()),
            'no_host_provider_spawn': not attempted, 'routes': routes, 'attempted': attempted}
