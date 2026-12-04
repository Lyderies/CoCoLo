"""Claude first: synchronous PreToolUse matrix with in-memory transport."""
import importlib
import json
import unittest
from unittest import mock
import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_gate_server import NOW, edit, server
from codex_agents.adapters.claude import ClaudeAdapter

def payload(request=None):
    return dict(request or edit(), hook_event_name='PreToolUse', session_id='session', tool_use_id='e',
                permission_mode='dontAsk')

class ClaudeGateTests(unittest.TestCase):
    __why_not_scenario__ = "Isolates the gate/transport boundary; admitted container write runs remain disabled pending S26/S28 and live owner proof."
    def transport(self, **options):
        gate, journal = server(**options)
        module = importlib.import_module('codex_agents.adapters.claude_gate')
        return module.ClaudeGateTransport(gate), gate, journal

    @requirements('S18-2', 'S18-6')
    def test_matrix_permitted_refused_escalated_command_edit_mcp_network(self):
        cases = [(edit(), True), (edit('/outside/a'), False), (edit('/workspace/other'), False)]
        cases += [({'tool_name': tool, 'tool_input': data, 'cwd': '/workspace'}, False)
                  for tool, data in [('Bash', {'command': 'touch src/a'}), ('mcp__fake__write', {}),
                                     ('WebFetch', {'url': 'https://invalid'})]]
        for request, allowed in cases:
            with self.subTest(tool=request['tool_name'], allowed=allowed):
                transport, _, journal = self.transport()
                answer = transport.handle(payload(request))['hookSpecificOutput']['permissionDecision']
                self.assertEqual(answer, 'allow' if allowed else 'deny')
                self.assertEqual(len(journal.rows), 1)
                effects = []
                if answer == 'allow':
                    effects.append('edit')
                self.assertEqual(effects, ['edit'] if allowed else [])

    @requirements('S18-2', 'S18-4', 'S18-9')
    def test_missing_malformed_disconnected_timeout_and_owner_refusal(self):
        for fault in (None, {}, {'outcome': 'allow'}, TimeoutError(), OSError('closed')):
            transport, gate, _ = self.transport()
            patch = mock.patch.object(gate, 'authorize', side_effect=fault) if isinstance(fault, Exception) else mock.patch.object(gate, 'authorize', return_value=fault)
            with self.subTest(fault=fault), patch:
                self.assertEqual(transport.handle(payload())['hookSpecificOutput']['permissionDecision'], 'deny')
        transport, _, _ = self.transport(owner=lambda *a, **k: None)
        self.assertEqual(transport.handle(payload(edit('/workspace/other')))['hookSpecificOutput']['permissionDecision'], 'deny')
        for bad in ({}, dict(payload(), hook_event_name='PostToolUse'), dict(payload(), extra='bypass')):
            transport, _, _ = self.transport()
            self.assertEqual(transport.handle(bad)['hookSpecificOutput']['permissionDecision'], 'deny')

    @requirements('S18-6', 'S18-12')
    def test_synchronous_hook_config_no_shell_and_writes_disabled(self):
        from codex_agents import hook_config
        settings = json.loads(hook_config.render_gate_hooks('/trusted/python', '/trusted/gate_hook.py',
                                  '/private/gate.sock', 'run-1', 'attempt-1', '/private/token'))
        hook = settings['hooks']['PreToolUse'][0]
        self.assertEqual(hook['matcher'], '.*')
        self.assertEqual(hook['hooks'][0]['timeout'], 601)
        self.assertNotIn('async', hook['hooks'][0])
        adapter = ClaudeAdapter()
        # Construction-only fixture; no reviewed real-client no-sources value is recorded.
        with mock.patch.object(adapter, '_gate_settings_sources', return_value='fixture-no-sources'):
            command = adapter.gated_command('hello', settings='/trusted/settings.json')
        self.assertEqual(set(command[command.index('--tools') + 1].split(',')),
                         {'Read', 'Glob', 'Grep', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit'})
        self.assertEqual(adapter.modes, ('read-only',))
        with self.assertRaises(ValueError):
            adapter.prepare({'mode': 'contained-write'})

    @requirements('S18-1')
    def test_adapter_interface_requires_bound_gate_and_consumes_once(self):
        adapter = ClaudeAdapter()
        self.assertEqual(adapter.gate({}, {}, now_ms=NOW), {'decision': 'deny'})
        gate, _ = server()
        adapter.bind_gate(gate)
        ticket = gate.authorize('e', edit())
        effect = gate.effect('e', edit())
        route = {'provider': 'claude', 'run_id': 'run-1', 'attempt_id': 'attempt-1', 'mode': 'contained-write'}
        self.assertTrue(adapter.verify_gate_authority(route, effect, ticket, now_ms=NOW))
        self.assertEqual(adapter.gate(effect, ticket, now_ms=NOW), {'decision': 'allow'})
        self.assertEqual(adapter.gate(effect, ticket, now_ms=NOW), {'decision': 'deny'})

    @requirements('S18-2', 'S18-6')
    def test_workspace_reads_not_recorded_and_hook_client_failure_blocks(self):
        transport, _, journal = self.transport()
        read = {'tool_name': 'Read', 'tool_input': {'file_path': '/workspace/src/a'}, 'cwd': '/workspace'}
        self.assertEqual(transport.handle(payload(read))['hookSpecificOutput']['permissionDecision'], 'allow')
        self.assertEqual(journal.rows, [])
        module = importlib.import_module('codex_agents.gate_hook')
        for response in (b'', b'{}', b'{"allow":true}', b'[]'):
            with self.subTest(response=response):
                self.assertEqual(module.run_hook(json.dumps(payload()).encode(), exchange=lambda data: response)[0], 2)
        self.assertEqual(module.run_hook(b'{}', exchange=lambda data: (_ for _ in ()).throw(TimeoutError()))[0], 2)
        self.assertEqual(module.run_hook(b'{"x":1,"x":2}', exchange=lambda data: b'{}')[0], 2)

    @requirements('S18-4', 'S18-6')
    def test_hook_entrypoint_isolated_help_and_malformed_input_block(self):
        import subprocess
        import sys
        from tests.support import ORCHESTRATION_ROOT
        script = ORCHESTRATION_ROOT / 'gate_hook.py'
        help_result = subprocess.run([sys.executable, '-I', '-B', '-S', str(script), '--help'],
                                     capture_output=True, timeout=5)
        self.assertEqual(help_result.returncode, 2, help_result.stderr)
        self.assertEqual(json.loads(help_result.stdout)['hookSpecificOutput']['permissionDecision'], 'deny')
        command = [sys.executable, '-I', '-B', '-S', str(script), '--socket', '/absent/gate.sock',
                   '--token-file', '/absent/token', '--run-id', 'run-1', '--attempt-id', 'attempt-1']
        result = subprocess.run(command, input=b'{}', capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['hookSpecificOutput']['permissionDecision'], 'deny')
