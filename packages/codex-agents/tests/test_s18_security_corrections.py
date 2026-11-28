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
            settings.write_text('{"permissions":{"allow":[]}}')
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
            settings.write_text('{"permissions":{"allow":[]}}')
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
