"""S26 go-live U9 support (GL-LAUNCH-2, GL-SCOPE-1): one driver per host provider spawn.

The host provider spawns are the reviewed S1 profile sinks (`tests.s1_launch_structure.PROFILE_SINKS`); each driver
calls its sink's real function with every process factory it could reach replaced by a recording sentinel, so a test
can say whether a provider process would have been started on this computer. Nothing here starts a process, opens a
socket or reads the owner's state: the runner-session records live in a private temporary folder.
"""
from pathlib import Path
import os
import hashlib
import subprocess
import tempfile
from types import SimpleNamespace
from unittest import mock

from tests.support import SHORT_TMP, ORCHESTRATION_ROOT
from tests.learning_support import assignment
from codex_agents import bridge, child_launch, providers
from codex_agents import runner_proc
from codex_agents.adapters import codex_gate
from codex_agents.adapters.app_server import ReadOnlyAppServerSession
from codex_agents.adapters.claude import ClaudeAdapter, GatedLaunch
from codex_agents.adapters.claude_runner import ClaudeTransport
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.adapters.codex_runner import CodexTransport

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
    'runner.py:Runner.codex_unavailable_reason': ('runner', 'codex'),
}


class Sentinel:
    """A process factory that records every call and never starts anything."""

    def __init__(self, name):
        self.name, self.calls = name, []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise AssertionError(f'{self.name} was asked to start a process: {args[:1]!r}')


def private_folder(test):
    folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
    test.addCleanup(folder.cleanup)
    return Path(os.path.realpath(folder.name))


def sessions_root(test):
    """Point the runner-session records at a private folder (never the owner's state)."""
    root = private_folder(test) / child_launch.RUNNER_SESSIONS_FOLDER
    test.enterContext(mock.patch.object(child_launch, 'runner_sessions_root', return_value=root))
    return root


def account_home(test):
    """D1716: a private account home that holds an empty Codex home, so the personal-instructions check passes on a
    machine (a CI runner) that has no ~/.codex. The check itself stays live; only the account home it reads is private."""
    from codex_agents import providers
    home = private_folder(test) / 'account-home'
    (home / '.codex').mkdir(parents=True, mode=0o700)
    test.enterContext(mock.patch.object(providers, '_home', return_value=str(home)))
    codex_home(test, home)
    return home


def codex_home(test, home=None):
    """D1718: a launch built with no explicit environment reads this process's HOME (CODEX_HOME unset), not the account
    database: give it a private home holding an empty .codex, as a CI runner (which has no ~/.codex) needs. Nothing else
    is replaced."""
    if home is None:
        home = private_folder(test) / 'codex-home-parent'
        home.mkdir(mode=0o700)
        (home / '.codex').mkdir(mode=0o700)
    test.enterContext(mock.patch.dict(os.environ, {'HOME': str(home)}))
    return home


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
    folder = private_folder(test)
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

    def runner_version():
        from codex_agents import runner
        instance = runner.Runner.__new__(runner.Runner)
        instance.policy = {'codex_window_stop_pct': 90, 'codex_weights': {'cached': 0.1, 'output': 1.0},
                           'codex_version_min': '0.1.0', 'codex_command': ['codex']}
        instance.codex_unavailable, instance._codex_version, instance.project = None, None, folder
        return instance.codex_unavailable_reason()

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
        # Pass the real private home check during setup so _launch reaches the session refusal.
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
            bridge, ledger=None, project_id='prj_fixture', run_handle='hrn_fixture', route=route, assignment=assignment(),
            role_prompt='', export=folder, control=folder, environ={}, deadline_seconds=1, max_turns=1,
            executable='/fixture/bin/claude', schema=schema, worker_result_path=None, _execution=None, raw_answer={}),
        'adapters/claude.py:ClaudeAdapter.providers_observe_claude': lambda: ClaudeAdapter().providers_observe_claude(
            providers, digest_key=b'k' * 32, observed_at_ms=1, popen=popen, timeout=1, untrusted=(), **common),
        'adapters/claude.py:GatedLaunch.spawn': claude_gate,
        'adapters/claude_runner.py:ClaudeTransport.start':
            lambda: ClaudeTransport({}).start('model', 'low', folder),
        'adapters/codex.py:CodexAdapter.bridge_run_codex': lambda: CodexAdapter().bridge_run_codex(
            bridge, ledger=None, project_id='prj_fixture', route=route, assignment=assignment(), export=folder, control=folder,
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
        'runner.py:Runner.codex_unavailable_reason': runner_version,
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
    if sink == 'runner.py:Runner.codex_unavailable_reason':
        return value
    raise AssertionError(f'{sink} neither refused nor reported a plain reason: {value!r}')
