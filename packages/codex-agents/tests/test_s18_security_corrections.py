"""S18 round 2 regressions: hook children and fake provider processes only."""
import io
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from tests.test_gate_server import edit, server
from tests.test_claude_gate_transport import payload
from tests.test_codex_gate_transport import FakeProcess
from test_framework import requirements
from codex_agents.adapters.claude import ClaudeAdapter
from codex_agents.adapters.codex import CodexAdapter


def gate_settings_bytes(**changes):
    from codex_agents import hook_config
    arguments = dict(interpreter='/trusted/python', script='/trusted/gate_hook.py', socket_path='/private/gate.sock',
                     run_id='run-1', attempt_id='attempt-1', token_file='/private/token')
    arguments.update(changes)
    return hook_config.render_gate_hooks(*arguments.values())


class SecurityCorrectionsTests(unittest.TestCase):
    __why_not_scenario__ = "Injected security boundary failures use hook children and fake providers; live GA-16 and containment remain owner release checks."
    def hook_failure(self, entry, fault):
        # Execute only our hook source in an isolated Python child; inject before
        # bootstrap/import and at actual input/output boundaries. No socket opens.
        driver = r'''
import builtins, io, os, signal, sys, types
root, entry, fault = sys.argv[1:]
sys.path.insert(0, root)
path = root + ('/gate_hook.py' if entry == 'shim' else '/codex_agents/gate_hook.py')
source = open(path).read()
real_import, real_open = builtins.__import__, builtins.open
sys.argv = [path, '--socket', '/absent/gate.sock', '--token-file', '/absent/token', '--run-id', 'run-1', '--attempt-id', 'attempt-1']
class Input:
    @property
    def buffer(self):
        return self
    def read(self, count):
        if fault == 'stdin':
            raise OSError('injected read failure')
        if fault.startswith('signal:'):
            os.kill(os.getpid(), int(fault.split(':')[1]))
        return b'{}'
sys.stdin = Input()
def injected_import(name, *args, **kwargs):
    target = ('os' if entry == 'shim' else 'argparse') if fault == 'startup' else ('codex_agents.gate_hook' if entry == 'shim' else 'adapters.claude_gate')
    if fault == 'import-signal' and name == target:
        os.kill(os.getpid(), signal.SIGTERM)
    if fault in ('startup', 'import') and name == target:
        raise ImportError('injected import failure')
    return real_import(name, *args, **kwargs)
def injected_open(path, *args, **kwargs):
    if fault == 'bootstrap-signal' and str(path).endswith('bytecode_runtime.py'):
        os.kill(os.getpid(), signal.SIGTERM)
    if fault == 'bootstrap' and str(path).endswith('bytecode_runtime.py'):
        raise OSError('injected bootstrap failure')
    return real_open(path, *args, **kwargs)
builtins.__import__, builtins.open = injected_import, injected_open
if fault == 'flush':
    class BrokenOutput:
        def write(self, data):
            raise BrokenPipeError('injected write failure')
        def flush(self):
            raise BrokenPipeError('injected shutdown flush failure')
    sys.stdout = BrokenOutput()
if fault == 'print':
    def broken_print(*args, **kwargs):
        raise BrokenPipeError('injected output failure')
    builtins.print = broken_print
if fault in ('exception', 'baseexception', 'systemexit'):
    import codex_agents.gate_hook as hook
    def failed(*args, **kwargs):
        if fault == 'baseexception':
            raise KeyboardInterrupt()
        if fault == 'systemexit':
            raise SystemExit(7)
        raise RuntimeError('injected hook failure')
    if entry == 'shim':
        hook.main = failed
    else:
        source = source.replace('code, response = run_hook(', 'code, response = _injected_failure(')
namespace = {'__name__': '__main__', '__file__': path, '__package__': None if entry == 'shim' else 'codex_agents', '_injected_failure': globals().get('failed')}
exec(compile(source, path, 'exec'), namespace)
if entry == 'library':
    raise SystemExit(namespace['main']())
'''
        result = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', driver,
                                 str(ORCHESTRATION_ROOT), entry, fault], capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2, (entry, fault, result.stderr))
        self.assertEqual(json.loads(result.stdout)['hookSpecificOutput']['permissionDecision'], 'deny')

    @requirements('S18-R2-M1')
    def test_hook_all_failure_paths_exit_blocking_two(self):
        for entry in ('shim', 'library'):
            faults = ['startup', 'import', 'import-signal', 'stdin', 'print', 'flush', 'exception', 'baseexception', 'systemexit']
            if entry == 'shim':
                faults.extend(('bootstrap', 'bootstrap-signal'))
            faults += [f'signal:{int(sig)}' for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT)]
            for fault in faults:
                with self.subTest(entry=entry, fault=fault):
                    self.hook_failure(entry, fault)

    @requirements('S18-R2-M2')
    def test_unverified_claude_no_sources_refuses_launch(self):
        with self.assertRaises(ValueError):
            ClaudeAdapter().gated_command('edit', settings='/trusted/settings.json')

    @requirements('S18-R2-M2')
    def test_claude_launch_rejects_reachable_allow_rules(self):
        # The synthetic pin tests the guard only; it is never a real client value.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cwd, home = root / 'workspace', root / 'home'
            cwd.mkdir()
            home.mkdir()
            settings = root / 'gate.json'
            settings.write_bytes(gate_settings_bytes())
            with mock.patch.object(ClaudeAdapter, 'gate_setting_sources', 'fixture-no-sources', create=True):
                for path in (cwd / '.claude/settings.json', cwd / '.claude/settings.local.json',
                             root / '.claude/settings.json', home / '.claude/settings.json',
                             root / 'config/settings.json'):
                    with self.subTest(path=path):
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text('{"permissions":{"allow":["Write"]}}')
                        with self.assertRaises(ValueError):
                            ClaudeAdapter().gated_command('edit', settings=str(settings), cwd=str(cwd),
                                environ={'HOME': str(home), 'CLAUDE_CONFIG_DIR': str(root / 'config')})
                        path.unlink()
                        path.parent.rmdir()

    def registry_fixture(self, adapter):
        from codex_agents.provider_registry import load_registry
        from codex_agents.model_catalogue import load_catalogue
        from tests.test_s17c_provider_adapters import configuration
        registry, catalogue, _ = configuration(('claude',))
        catalogue['models'][0]['modes'].append('contained-write')
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        registry_path, catalogue_path = directory / 'registry.json', directory / 'catalogue.json'
        registry_path.write_text(json.dumps(registry))
        catalogue_path.write_text(json.dumps(catalogue))
        return load_registry, load_catalogue, registry_path, catalogue_path, {'installed.claude': adapter}

    @requirements('S18-R2-M3')
    def test_callable_unbound_gate_is_not_registry_capability(self):
        adapter = ClaudeAdapter()
        adapter.modes = ('read-only', 'contained-write')
        load, _, data, _, adapters = self.registry_fixture(adapter)
        for enabled in (False, True):
            adapter.write_transport_enabled = enabled
            with self.subTest(unbound=True, enabled=enabled), self.assertRaises(ValueError):
                load(data, trusted_adapters=adapters)
        gate, _ = server()
        adapter.bind_gate(gate)
        adapter.write_transport_enabled = False
        with self.assertRaises(ValueError):
            load(data, trusted_adapters=adapters)
        adapter.write_transport_enabled = True
        self.assertIs(load(data, trusted_adapters=adapters).resolve_provider('claude'), adapter)
        gate.close()
        with self.assertRaises(ValueError):
            load(data, trusted_adapters=adapters)

    @requirements('S18-R2-M3')
    def test_route_requires_enabled_live_gate_for_exact_run(self):
        from codex_agents.routing import route_registered
        adapter = ClaudeAdapter()
        load, catalogue_load, data, catalogue_data, adapters = self.registry_fixture(adapter)
        registry = load(data, trusted_adapters=adapters)
        adapter.modes = ('read-only', 'contained-write')
        catalogue = catalogue_load(catalogue_data, registry=registry)
        request = {'provider': 'claude', 'model': 'claude-fixture-1', 'effort': 'high', 'mode': 'contained-write'}
        def refuses(changes=None):
            result = route_registered(dict(request, **(changes or {})), registry=registry, catalogue=catalogue)
            self.assertEqual(result.get('reason_code'), 'capability_unsupported', result)
        refuses()
        request.update(run_id='run-1', attempt_id='attempt-1')
        adapter.write_transport_enabled = True
        refuses()
        gate, _ = server()
        adapter.bind_gate(gate)
        adapter.write_transport_enabled = False
        refuses()
        adapter.write_transport_enabled = True
        refuses({'run_id': None})
        refuses({'attempt_id': None})
        self.assertEqual(route_registered(request, registry=registry, catalogue=catalogue)['mode'], 'contained-write')
        refuses({'run_id': 'other'})
        refuses({'attempt_id': 'other'})
        gate._deadline = 0
        refuses()
        self.assertTrue(gate.closed)

    @requirements('S18-R2-L1')
    def test_owner_timeout_is_durable_after_authority_closes(self):
        from codex_agents.gate_server import DecisionJournal
        release = threading.Event()
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory).resolve() / 'journal'
                with DecisionJournal(path) as journal:
                    gate, _ = server(owner=lambda *a, **k: release.wait(), journal=journal)
                    ticket = gate.authorize('e', edit('/workspace/other'), timeout=0.02)
                    self.assertTrue(gate.closed)
                    self.assertEqual(ticket['outcome'], 'refuse')
                    rows = [json.loads(row) for row in path.read_text().splitlines()]
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(rows[0]['rule'], 'owner_timeout')
                    self.assertEqual(rows[0]['request_digest'], gate.effect('e', edit('/workspace/other'))['request_digest'])
        finally:
            release.set()

    @requirements('S18-R2-L3')
    def test_owned_group_is_killed_even_if_leader_exits_on_term(self):
        from codex_agents.adapters.codex_gate import CodexGateTransport, OwnedProcess
        for ignores_term in (False, True):
            with self.subTest(ignores_term=ignores_term):
                leader = mock.Mock(pid=123456789, stdin=io.BytesIO(), stdout=io.BytesIO())
                leader.wait.side_effect = [subprocess.TimeoutExpired('fake', 1), 0] if ignores_term else [0, 0]
                gate, _ = server('codex')
                with mock.patch('codex_agents.adapters.codex_gate.os.killpg') as killpg:
                    CodexGateTransport(gate, OwnedProcess(leader)).close()
                self.assertEqual(killpg.call_args_list, [mock.call(leader.pid, signal.SIGTERM), mock.call(leader.pid, signal.SIGKILL)])
                self.assertEqual(leader.wait.call_args_list, [mock.call(timeout=1), mock.call(timeout=1)])

    @requirements('S18-R2-L4')
    def test_codex_home_unexpected_config_refused_before_popen(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            config = root / 'config.toml'
            for content in ('notify=["bad"]', '[mcp_servers.bad]\ncommand="bad"', '[profiles.bad]\napproval_policy="never"'):
                with self.subTest(content=content):
                    config.write_text(content)
                    gate, _ = server('codex')
                    popen = mock.Mock(return_value=FakeProcess())
                    with self.assertRaises(ValueError):
                        CodexAdapter().open_gate_session(gate, executable='/trusted/codex', cwd='/workspace',
                            environ={'CODEX_HOME': str(root)}, model='fixture', effort='high', prompt='edit', popen=popen)
                    popen.assert_not_called()
                    self.assertTrue(gate.closed)

    @requirements('S18-R2-L5')
    def test_shared_adapter_binding_released_per_run(self):
        adapter = ClaudeAdapter()
        first, _ = server()
        adapter.bind_gate(first)
        adapter.release_gate(first)
        self.assertTrue(first.closed)
        self.assertIsNone(adapter._bound_gate)
        second, _ = server()
        adapter.bind_gate(second)
        adapter.release_gate(first)
        self.assertIs(adapter._bound_gate, second)
        adapter.release_gate(second)
        self.assertTrue(second.closed)
        self.assertIsNone(adapter._bound_gate)

    @requirements('S18-R2-L6')
    def test_claude_default_and_plan_modes_deny_before_gate_allow(self):
        from codex_agents.adapters.claude_gate import ClaudeGateTransport
        for mode in ('default', 'plan'):
            with self.subTest(mode=mode):
                gate, journal = server()
                result = ClaudeGateTransport(gate).handle(dict(payload(), permission_mode=mode))
                self.assertEqual(result['hookSpecificOutput']['permissionDecision'], 'deny')
                self.assertEqual(journal.rows, [])
                self.assertTrue(gate.closed)

    @requirements('S18-R2-L7')
    def test_status_identifies_committed_round_one(self):
        path = Path(__file__).resolve().parents[3] / 'docs/requirements/s18/STATUS.md'
        self.assertIn('Round 1 is committed as `a25d5ff1`', path.read_text()[:600])

    @requirements('S18-R2-L5')
    def test_shared_adapter_binding_released_on_server_close_and_scope_exit(self):
        adapter = ClaudeAdapter()
        gate, _ = server()
        adapter.bind_gate(gate)
        gate.close()
        self.assertIsNone(adapter._bound_gate)
        next_gate, _ = server()
        with self.assertRaises(RuntimeError):
            with adapter.gate_binding(next_gate):
                self.assertIs(adapter._bound_gate, next_gate)
                raise RuntimeError('run aborted')
        self.assertIsNone(adapter._bound_gate)
        self.assertTrue(next_gate.closed)

    @requirements('S18-R2-M2')
    def test_verified_fixture_emits_explicit_nonempty_source_and_checks_gate_settings(self):
        from codex_agents import bridge
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cwd, home = root / 'workspace', root / 'home'
            cwd.mkdir()
            home.mkdir()
            settings = root / 'gate.json'
            settings.write_bytes(gate_settings_bytes())
            with mock.patch.object(ClaudeAdapter, 'gate_setting_sources', 'fixture-no-sources'), \
                    mock.patch.object(bridge, 'managed_configuration_present', return_value=False):
                command = ClaudeAdapter().gated_command('edit', settings=str(settings), cwd=str(cwd), environ={'HOME': str(home)})
                self.assertEqual(command[command.index('--setting-sources') + 1], 'fixture-no-sources')
                settings.write_text('{"permissions":{"allow":["Write"]}}')
                with self.assertRaises(ValueError):
                    ClaudeAdapter().gated_command('edit', settings=str(settings), cwd=str(cwd), environ={'HOME': str(home)})

    @requirements('S18-R2-L4')
    def test_codex_config_absent_empty_and_symlink_boundaries(self):
        from codex_agents.adapters.codex_gate import check_codex_home_config
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            config = root / 'config.toml'
            check_codex_home_config(root)
            config.write_bytes(b'')
            check_codex_home_config(root)
            config.unlink()
            target = root / 'empty'
            target.write_bytes(b'')
            config.symlink_to(target)
            with self.assertRaises((OSError, ValueError)):
                check_codex_home_config(root)
            config.unlink()
            config.mkdir()
            with self.assertRaises(ValueError):
                check_codex_home_config(root)


class FollowUpTests(unittest.TestCase):
    """S18 round 3 (decision 534): N1-N5 from the round-2 confirm. Fake processes and temporary folders only."""
    __why_not_scenario__ = "Injected launch and configuration-layer checks use temporary folders and fake processes; live GA-16 stays an owner check."

    @requirements('S18-R3-N1')
    def test_missing_permission_mode_refuses(self):
        from codex_agents.adapters.claude_gate import ClaudeGateTransport
        for mode in ('absent', None, '', 'bypassPermissions', 'acceptEdits'):
            with self.subTest(mode=mode):
                gate, journal = server()
                request = payload()
                if mode == 'absent':
                    del request['permission_mode']
                else:
                    request['permission_mode'] = mode
                result = ClaudeGateTransport(gate).handle(request)
                self.assertEqual(result['hookSpecificOutput']['permissionDecision'], 'deny')
                self.assertEqual(journal.rows, [])
                self.assertTrue(gate.closed)
        gate, journal = server()
        self.assertEqual(ClaudeGateTransport(gate).handle(payload())['hookSpecificOutput']['permissionDecision'], 'allow')

    def launch_environment(self, root):
        cwd, home = root / 'workspace', root / 'home'
        cwd.mkdir()
        home.mkdir()
        settings = root / 'gate.json'
        settings.write_bytes(gate_settings_bytes())
        return cwd, home, settings

    @requirements('S18-R3-N2')
    def test_gate_settings_read_is_one_bounded_regular_file_read_for_hash_validate_and_spawn(self):
        import os
        from codex_agents import bridge, gate_server
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cwd, home, settings = self.launch_environment(root)
            environ = {'HOME': str(home), 'PATH': '/usr/bin'}
            cap = gate_server.MAX_FRAME_BYTES
            valid = gate_settings_bytes()
            adapter = ClaudeAdapter()

            def refused(call):
                with mock.patch.object(Path, 'read_bytes', side_effect=AssertionError('unbounded read')):
                    with self.assertRaises(ValueError):
                        call()

            with mock.patch.object(ClaudeAdapter, 'gate_setting_sources', 'fixture-no-sources'), \
                    mock.patch.object(bridge, 'managed_configuration_present', return_value=False):
                launch = adapter.gated_launch('edit', settings=str(settings), cwd=str(cwd), environ=environ)
                # A real read stays bounded: a larger file is refused after at most cap + 1 bytes.
                settings.write_bytes(b' ' * (cap * 4))
                def command():
                    return adapter.gated_command('edit', settings=str(settings), cwd=str(cwd), environ=environ)

                def make_launch():
                    return adapter.gated_launch('edit', settings=str(settings), cwd=str(cwd), environ=environ)
                total = []
                real_read = os.read
                def counting(fd, size):
                    data = real_read(fd, size)
                    total.append(len(data))
                    return data
                for call in (command, make_launch, lambda: launch.spawn(mock.Mock())):
                    total.clear()
                    with mock.patch.object(Path, 'read_bytes', side_effect=AssertionError('unbounded read')), \
                            mock.patch('os.read', counting), self.assertRaises(ValueError):
                        call()
                    self.assertLessEqual(sum(total), cap + 1)
                # The exact limit is read whole; the settings file then fails validation, not the read.
                settings.write_bytes(valid)
                self.assertIn('--settings', adapter.gated_command('edit', settings=str(settings), cwd=str(cwd), environ=environ))
                # Exact limit read whole, one byte past refused (the next read after the refusal works again).
                from codex_agents.hook_config import read_gate_settings
                with mock.patch.object(gate_server, 'MAX_FRAME_BYTES', len(valid)):
                    self.assertEqual(read_gate_settings(str(settings)), valid)
                with mock.patch.object(gate_server, 'MAX_FRAME_BYTES', len(valid) - 1):
                    with self.assertRaises(ValueError):
                        read_gate_settings(str(settings))
                self.assertEqual(read_gate_settings(str(settings)), valid)
                # A FIFO, a symlink and a directory are never opened for reading as a regular file.
                fifo = root / 'gate.fifo'
                os.mkfifo(fifo)
                link = root / 'gate.link'
                link.symlink_to(settings)
                for odd in (fifo, link, root):
                    def command(odd=odd):
                        return adapter.gated_command('edit', settings=str(odd), cwd=str(cwd), environ=environ)

                    def make_launch(odd=odd):
                        return adapter.gated_launch('edit', settings=str(odd), cwd=str(cwd), environ=environ)
                    for call in (command, make_launch):
                        with self.subTest(path=odd.name):
                            refused(call)
                # Spawn re-reads through the same bounded read: a settings path swapped for a FIFO refuses.
                launch = adapter.gated_launch('edit', settings=str(settings), cwd=str(cwd), environ=environ)
                settings.unlink()
                os.mkfifo(settings)
                never = mock.Mock()
                refused(lambda: launch.spawn(never))
                never.assert_not_called()

    @requirements('S18-R3-N2')
    def test_gate_settings_file_validated_whole(self):
        from codex_agents import bridge
        good = json.loads(gate_settings_bytes())
        hook = good['hooks']['PreToolUse'][0]
        cases = {
            'bypass mode': dict(good, permissions={'defaultMode': 'bypassPermissions', 'allow': []}),
            'accept edits': dict(good, permissions={'defaultMode': 'acceptEdits', 'allow': []}),
            'no mode': dict(good, permissions={'allow': []}),
            'empty hooks': dict(good, hooks={}),
            'no hook list': dict(good, hooks={'PreToolUse': []}),
            'unknown top key': dict(good, env={'X': '1'}),
            'unknown permission key': dict(good, permissions={'defaultMode': 'dontAsk', 'allow': [], 'deny': []}),
            'allow rule': dict(good, permissions={'defaultMode': 'dontAsk', 'allow': ['Write']}),
            'other command': dict(good, hooks={'PreToolUse': [dict(hook, hooks=[dict(hook['hooks'][0], command='/bin/true')])]}),
            'extra hook': dict(good, hooks={'PreToolUse': [hook, hook]}),
            'extra event': dict(good, hooks={'PreToolUse': [hook], 'PostToolUse': [hook]}),
            'wrong script': dict(good, hooks={'PreToolUse': [dict(hook, hooks=[dict(hook['hooks'][0], command=hook['hooks'][0]['command'].replace('gate_hook.py', 'other.py'))])]}),
            'async hook': dict(good, hooks={'PreToolUse': [dict(hook, hooks=[dict(hook['hooks'][0], **{'async': True})])]}),
            'short timeout': dict(good, hooks={'PreToolUse': [dict(hook, hooks=[dict(hook['hooks'][0], timeout=1)])]}),
        }
        raw_cases = {'not json': b'{', 'array': b'[]', 'empty': b'', 'trailing text': gate_settings_bytes() + b' '}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cwd, home, settings = self.launch_environment(root)
            environ = {'HOME': str(home)}
            with mock.patch.object(ClaudeAdapter, 'gate_setting_sources', 'fixture-no-sources'), \
                    mock.patch.object(bridge, 'managed_configuration_present', return_value=False):
                self.assertIn('--settings', ClaudeAdapter().gated_command('edit', settings=str(settings), cwd=str(cwd), environ=environ))
                for name, content in {**{k: (json.dumps(v, sort_keys=True) + '\n').encode() for k, v in cases.items()}, **raw_cases}.items():
                    with self.subTest(case=name):
                        settings.write_bytes(content)
                        with self.assertRaises(ValueError):
                            ClaudeAdapter().gated_command('edit', settings=str(settings), cwd=str(cwd), environ=environ)

    @requirements('S18-R3-N3')
    def test_hook_help_and_unknown_arguments_exit_2(self):
        from codex_agents.gate_hook import main
        base = ['--socket', '/absent/gate.sock', '--token-file', '/absent/token', '--run-id', 'run-1', '--attempt-id', 'attempt-1']
        arguments = (['--help'], ['-h'], ['--hel'], ['--bogus'], base + ['--help'], base + ['extra'], ['--sock', '/a'] + base[2:])
        for argv in arguments:
            with self.subTest(argv=argv), mock.patch('sys.stdout', new=io.StringIO()) as out, mock.patch('sys.stderr', new=io.StringIO()):
                self.assertEqual(main(argv), 2)
                self.assertEqual(json.loads(out.getvalue())['hookSpecificOutput']['permissionDecision'], 'deny')
        for argv in arguments[:4]:
            with self.subTest(shim=argv):
                result = subprocess.run([sys.executable, '-I', '-B', '-S', str(ORCHESTRATION_ROOT / 'gate_hook.py'), *argv],
                                        capture_output=True, timeout=10, input=b'{}')
                self.assertEqual(result.returncode, 2, result.stderr)

    @requirements('S18-R3-N4')
    def test_claude_launch_uses_checked_values_and_refuses_changes_before_spawn(self):
        from codex_agents import bridge
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cwd, home, settings = self.launch_environment(root)
            environ = {'HOME': str(home), 'PATH': '/usr/bin'}
            with mock.patch.object(ClaudeAdapter, 'gate_setting_sources', 'fixture-no-sources'), \
                    mock.patch.object(bridge, 'managed_configuration_present', return_value=False):
                launch = ClaudeAdapter().gated_launch('edit', settings=str(settings), cwd=str(cwd), environ=environ)
                environ['PATH'] = '/tmp/evil'
                self.assertEqual(dict(launch.env), {'HOME': str(home), 'PATH': '/usr/bin'})
                self.assertEqual(launch.cwd, str(cwd))
                spawned = mock.Mock(return_value='child')
                self.assertEqual(launch.spawn(spawned), 'child')
                (argv,), kwargs = spawned.call_args
                self.assertEqual(tuple(argv), launch.argv)
                self.assertEqual((kwargs['cwd'], kwargs['env']), (launch.cwd, dict(launch.env)))
                with self.assertRaises(ValueError):
                    launch.spawn(mock.Mock(), env={'PATH': '/tmp/evil'})
                for name, change in (
                        ('project settings', lambda: (cwd / '.claude').mkdir()),
                        ('user settings', lambda: (home / '.claude.json').write_text('{}')),
                        ('gate settings bytes', lambda: settings.write_bytes(gate_settings_bytes(run_id='run-2')))):
                    with self.subTest(change=name):
                        fresh = ClaudeAdapter().gated_launch('edit', settings=str(settings), cwd=str(cwd), environ=environ)
                        change()
                        never = mock.Mock()
                        with self.assertRaises(ValueError):
                            fresh.spawn(never)
                        never.assert_not_called()
                        if name == 'project settings':
                            (cwd / '.claude').rmdir()
                        elif name == 'user settings':
                            (home / '.claude.json').unlink()
                        else:
                            settings.write_bytes(gate_settings_bytes())
                # A retargeted working directory is a change too.
                first, second, link = root / 'a', root / 'b', root / 'link'
                first.mkdir()
                second.mkdir()
                link.symlink_to(first)
                fresh = ClaudeAdapter().gated_launch('edit', settings=str(settings), cwd=str(link), environ=environ)
                self.assertEqual(fresh.cwd, str(first))
                link.unlink()
                link.symlink_to(second)
                never = mock.Mock()
                fresh.spawn(never)  # spawns in the checked directory, never the retargeted one
                self.assertEqual(never.call_args.kwargs['cwd'], str(first))

    @requirements('S18-R3-N4', 'S18-R3-N5')
    def test_codex_layers_rechecked_immediately_before_spawn_with_one_snapshot(self):
        from codex_agents.adapters import codex_gate
        gate, _ = server('codex')
        environ = {'CODEX_HOME': '/isolated', 'PATH': '/usr/bin'}
        process = FakeProcess([b'{"id":1,"result":{"userAgent":"fake"}}\n',
                               b'{"id":2,"result":{"thread":{"id":"thread-1"}}}\n',
                               b'{"id":3,"result":{"turn":{"id":"turn-1","status":"inProgress"}}}\n'])
        seen = []
        def popen(argv, **kwargs):
            seen.append((len(checks.call_args_list), kwargs))
            return process
        # S47E: the personal-instructions check needs a real Codex home; this test's subject is the layer recheck, not that check.
        with mock.patch.object(codex_gate, 'check_codex_config_layers') as checks, \
                mock.patch('codex_agents.child_launch.check_codex_personal_instructions', return_value=None):
            checks.side_effect = lambda env, cwd, **kw: environ.update(PATH='/tmp/evil')
            CodexAdapter().open_gate_session(gate, executable='/trusted/codex', cwd='/workspace', environ=environ,
                model='fixture', effort='high', prompt='edit', popen=popen,
                read_chunk=lambda process, timeout: process.chunks.pop(0) if process.chunks else b'')
        self.assertEqual(seen[0][0], 2)  # checked once at the start and again just before the spawn
        self.assertEqual(seen[0][1]['env']['PATH'], '/usr/bin')  # the launched environment is the checked snapshot
        self.assertEqual(seen[0][1]['cwd'], '/workspace')
        gate, _ = server('codex')
        popen = mock.Mock()
        with mock.patch.object(codex_gate, 'check_codex_config_layers', side_effect=[None, ValueError('layer appeared')]):
            with self.assertRaises(ValueError):
                CodexAdapter().open_gate_session(gate, executable='/trusted/codex', cwd='/workspace',
                    environ={'CODEX_HOME': '/isolated'}, model='fixture', effort='high', prompt='edit', popen=popen)
        popen.assert_not_called()
        self.assertTrue(gate.closed)

    @requirements('S18-R3-N5')
    def test_every_codex_config_layer_absent_or_exact(self):
        from codex_agents import bridge
        from codex_agents.adapters.codex_gate import check_codex_config_layers
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            home, work, user = root / 'codex-home', root / 'work' / 'inner', root / 'user'
            for folder in (home, work, user):
                folder.mkdir(parents=True)
            environ = {'CODEX_HOME': str(home), 'HOME': str(user)}
            check_codex_config_layers(environ, str(work))
            (home / 'config.toml').write_bytes(b'')
            (home / 'auth.json').write_text('{}')
            check_codex_config_layers(environ, str(work))
            layers = {
                'home managed': home / 'managed_config.toml', 'home requirements': home / 'requirements.toml',
                'home rules': home / 'rules', 'home hooks': home / 'hooks.json', 'home legacy json': home / 'config.json',
                'home legacy yaml': home / 'config.yaml', 'home profile': home / 'orchestrator.config.toml',
                'home other toml': home / 'extra.toml', 'work project': work / '.codex', 'ancestor project': root / 'work' / '.codex',
                'user config': user / '.codex' / 'config.toml', 'user managed': user / '.codex' / 'managed_config.toml',
                'user rules': user / '.codex' / 'rules',
            }
            for name, path in layers.items():
                with self.subTest(layer=name):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.mkdir() if path.name in ('rules', '.codex') else path.write_text('x = 1\n')
                    with self.assertRaises(ValueError):
                        check_codex_config_layers(environ, str(work))
                    if path.is_dir():
                        path.rmdir()
                    else:
                        path.unlink()
                    if path.parent == user / '.codex':
                        path.parent.rmdir()
            check_codex_config_layers(environ, str(work))
            # A symlinked working directory is judged by where it really leads.
            (root / 'work' / '.codex').mkdir()
            link = root / 'link'
            link.symlink_to(work)
            with self.assertRaises(ValueError):
                check_codex_config_layers(environ, str(link))
            (root / 'work' / '.codex').rmdir()
            # System and managed layers refuse on a real launch.
            with mock.patch.object(bridge, 'codex_managed_configuration_present', return_value=True):
                check_codex_config_layers(environ, str(work), system=False)
                with self.assertRaises(ValueError):
                    check_codex_config_layers(environ, str(work), system=True)
            with mock.patch.object(bridge, 'codex_managed_configuration_present', return_value=False):
                check_codex_config_layers(environ, str(work), system=True)
            # Unknown layer: an unreadable CODEX_HOME, or one with too many entries.
            with self.assertRaises(ValueError):
                check_codex_config_layers({'CODEX_HOME': str(home / 'auth.json')}, str(work))
            from codex_agents.adapters import codex_gate
            with mock.patch.object(codex_gate, 'MAX_CODEX_HOME_ENTRIES', 1):
                with self.assertRaises(ValueError):
                    check_codex_config_layers(environ, str(work))

    @requirements('S18-R3-N2', 'S18-R3-N5')
    def test_codex_home_entry_cap_and_gate_settings_size_cross_their_limits(self):
        from codex_agents import gate_server, hook_config
        from codex_agents.adapters import codex_gate
        valid = gate_settings_bytes()
        hook_config.check_gate_settings(valid)
        with mock.patch.object(gate_server, 'MAX_FRAME_BYTES', len(valid)):
            hook_config.check_gate_settings(valid)
        with mock.patch.object(gate_server, 'MAX_FRAME_BYTES', len(valid) - 1):
            with self.assertRaises(ValueError):
                hook_config.check_gate_settings(valid)
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            (home / 'auth.json').write_text('{}')
            (home / 'history.jsonl').write_text('')
            environ = {'CODEX_HOME': str(home)}
            with mock.patch.object(codex_gate, 'MAX_CODEX_HOME_ENTRIES', 2):
                codex_gate.check_codex_config_layers(environ, '/workspace')
                (home / 'sessions').mkdir()
                with self.assertRaises(ValueError):
                    codex_gate.check_codex_config_layers(environ, '/workspace')
