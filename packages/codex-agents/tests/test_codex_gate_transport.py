"""Codex second: fake owned stdio process; no provider or sockets."""
import importlib
import io
import json
import subprocess
import threading
import tempfile
import unittest
from unittest import mock
import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_gate_server import server
from codex_agents.adapters.codex import CodexAdapter

def message(method, params, identifier=None):
    return dict(method=method, params=params, **({'id': identifier} if identifier is not None else {}))

def started(kind='commandExecution', **extra):
    return message('item/started', {'threadId': 'thread-1', 'turnId': 'turn-1',
                                   'item': {'id': 'item-1', 'type': kind, **extra}})

def approval(method='item/commandExecution/requestApproval', **extra):
    return message(method, {'threadId': 'thread-1', 'turnId': 'turn-1', 'itemId': 'item-1', **extra}, 88)

class FakeProcess:
    pid = 123456789
    def __init__(self, chunks=()):
        self.stdin, self.stdout = io.BytesIO(), io.BytesIO()
        self.chunks, self.events, self.wire = list(chunks), [], b''
    def wait(self, timeout):
        self.events.append(('wait', timeout))
        if ('kill',) not in self.events:
            raise subprocess.TimeoutExpired('fake', timeout)
        return 0
    def terminate(self):
        self.events.append(('terminate',))
    def kill(self):
        self.events.append(('kill',))

class CodexGateTests(unittest.TestCase):
    __why_not_scenario__ = "Isolates the gate/transport boundary; admitted container write runs remain disabled pending S26/S28 and live owner proof."
    def setUp(self):
        self.codex_home = self.enterContext(tempfile.TemporaryDirectory())

    def transport(self, owner=None, **options):
        module = importlib.import_module('codex_agents.adapters.codex_gate')
        gate, journal = server('codex', owner=owner)
        process = FakeProcess()
        return module.CodexGateTransport(gate, process, thread_id='thread-1', turn_id='turn-1', **options), gate, journal, process
    def wire(self, process):
        return [json.loads(line) for line in process.stdin.getvalue().splitlines()]

    @requirements('S18-3', 'S18-10')
    def test_matrix_command_edit_refuse_escalate_mcp_network_and_wire(self):
        for command, allow in [('touch src/a', True), ('touch other', False), ('curl https://invalid', False)]:
            transport, _, journal, process = self.transport()
            transport.handle(started(command=command, cwd='/workspace'))
            transport.handle(approval(command=command, cwd='/workspace'))
            self.assertEqual(self.wire(process)[-1]['result'], {'decision': 'accept' if allow else 'decline'})
            self.assertEqual(len(journal.rows), 1)
        transport, _, journal, process = self.transport()
        changes = [{'path': '/workspace/src/a', 'kind': {'type': 'add'}, 'diff': '+x'}]
        transport.handle(started('fileChange', changes=changes))
        transport.handle(approval('item/fileChange/requestApproval'))
        self.assertEqual(self.wire(process)[-1]['result'], {'decision': 'accept'})
        self.assertEqual(len(journal.rows), 1)
        transport, _, journal, process = self.transport()
        transport.handle(message('mcpServer/elicitation/request', {'threadId': 'thread-1', 'turnId': 'turn-1',
            'serverName': 'fake', 'message': 'write', '_meta': {'codex_approval_kind': 'mcp_tool_call'}, 'requestedSchema': {}}, 89))
        self.assertEqual(self.wire(process)[-1]['result']['action'], 'decline')
        self.assertEqual(journal.rows[0]['outcome'], 'refuse')
        self.assertNotIn('acceptForSession', process.stdin.getvalue().decode())
        self.assertNotIn('execpolicy', process.stdin.getvalue().decode())

    @requirements('S18-4', 'S18-9')
    def test_silent_approver_and_missing_gate_reply_kill_and_reap(self):
        release = threading.Event()
        try:
            transport, gate, _, process = self.transport(owner=lambda *a, **k: release.wait(), approval_timeout=0.02)
            transport.handle(started(command='touch other', cwd='/workspace'))
            with self.assertRaises((TimeoutError, ValueError)):
                transport.handle(approval(command='touch other', cwd='/workspace'))
            self.assertTrue(gate.closed)
            self.assertIn(('kill',), process.events)
            self.assertNotIn(b'accept', process.wire)
        finally:
            release.set()
        for result in (None, {}, {'outcome': 'allow'}):
            transport, gate, _, process = self.transport()
            transport.handle(started(command='touch src/a', cwd='/workspace'))
            with mock.patch.object(gate, 'authorize', return_value=result), self.assertRaises(ValueError):
                transport.handle(approval(command='touch src/a', cwd='/workspace'))
            self.assertIn(('kill',), process.events)

    @requirements('S18-8', 'S18-10', 'S18-12')
    def test_strict_frames_unknown_fields_binding_and_missing_approval(self):
        module = importlib.import_module('codex_agents.adapters.codex_gate')
        for raw in (b'{"id":1,"id":2}\n', b'{"id":NaN}\n', b'[]\n', b'{}\n', b'\xff\n', b'x' * (module.MAX_FRAME_BYTES + 1)):
            transport, _, _, process = self.transport()
            with self.subTest(raw=raw[:40]), self.assertRaises(ValueError):
                transport.feed(raw)
            self.assertIn(('kill',), process.events)
        for bad in (message('unknown', {}), dict(approval(), extra=True), approval(command='touch src/a', cwd='/workspace'),
                    message('item/started', {'threadId': 'other', 'turnId': 'turn-1', 'item': {'id': 'x', 'type': 'commandExecution'}})):
            transport, _, _, process = self.transport()
            with self.assertRaises(ValueError):
                transport.handle(bad)
            self.assertIn(('kill',), process.events)

    @requirements('S18-11', 'S18-3')
    def test_autoapproved_read_record_and_unapproved_write_completion(self):
        transport, _, journal, _ = self.transport()
        transport.handle(started(command='cat src/a', cwd='/workspace'))
        completed = started(command='cat src/a', cwd='/workspace')
        completed['method'] = 'item/completed'
        completed['params']['item']['status'] = 'completed'
        transport.handle(completed)
        self.assertEqual(journal.rows[0]['kind'], 'read')
        self.assertEqual(journal.rows[0]['outcome'], 'observed')
        transport, _, _, _ = self.transport()
        transport.handle(started(command='touch src/a', cwd='/workspace'))
        completed = started(command='touch src/a', cwd='/workspace')
        completed['method'] = 'item/completed'
        completed['params']['item']['status'] = 'completed'
        with self.assertRaises(ValueError):
            transport.handle(completed)
        transport, _, _, process = self.transport()
        transport.handle(started(command='touch src/a', cwd='/workspace'))
        with self.assertRaises(ValueError):
            transport.handle(approval(command='touch src/b', cwd='/workspace'))
        self.assertNotIn(b'accept', process.wire)

    @requirements('S18-7', 'S18-10', 'S18-12')
    def test_owned_launch_untrusted_no_network_and_bounded_kill(self):
        module = importlib.import_module('codex_agents.adapters.codex_gate')
        fake = FakeProcess([b'{"id":1,"result":{"userAgent":"fake"}}\n',
                           b'{"id":2,"result":{"thread":{"id":"thread-1"}}}\n',
                           b'{"id":3,"result":{"turn":{"id":"turn-1","status":"inProgress"}}}\n'])
        launches = []
        def popen(argv, **kw):
            launches.append((argv, kw))
            return fake
        gate, _ = server('codex')
        session = CodexAdapter().open_gate_session(gate, executable='/trusted/codex', cwd='/workspace',
            environ={'CODEX_HOME': self.codex_home}, model='fixture', effort='high', prompt='edit', popen=popen,
            read_chunk=lambda process, timeout: process.chunks.pop(0) if process.chunks else b'')
        argv, kwargs = launches[0]
        self.assertEqual(argv, ['/trusted/codex', 'app-server',
            '--disable', 'apps', '--disable', 'plugins', '--disable', 'remote_plugin',
            '--disable', 'multi_agent', '--disable', 'multi_agent_v2', '--disable', 'image_generation',
            '--disable', 'goals', '--disable', 'browser_use', '--disable', 'browser_use_external',
            '--disable', 'computer_use', '--disable', 'in_app_browser', '--disable', 'hooks',
            '--disable', 'skill_mcp_dependency_install',
            '-c', 'features.multi_agent_v2={enabled=false,disable_native_tools=true}',
            '-c', 'web_search="disabled"', '-c', 'project_doc_max_bytes=0', '--listen', 'stdio://'])
        self.assertTrue(kwargs['start_new_session'])
        emitted = self.wire(fake)
        params = next(m['params'] for m in emitted if m.get('method') == 'thread/start')
        self.assertEqual(params['approvalPolicy'], 'untrusted')
        self.assertEqual(params['sandbox'], 'workspace-write')
        self.assertFalse(params['config']['sandbox_workspace_write.network_access'])
        self.assertEqual(params['config']['web_search'], 'disabled')
        self.assertEqual(params['config']['mcp_servers'], {})
        self.assertNotIn('execpolicy', json.dumps(emitted))
        self.assertEqual(CodexAdapter().modes, ('read-only',))
        session.close()
        self.assertIn(('terminate',), fake.events)
        self.assertIn(('kill',), fake.events)
        self.assertTrue(fake.stdin.closed)
        with self.assertRaises(ValueError):
            module.CodexGateTransport(gate, None)

    @requirements('S18-7', 'S18-8')
    def test_partial_frames_and_eof(self):
        transport, _, _, process = self.transport()
        raw = json.dumps(started(command='cat src/a', cwd='/workspace')).encode() + b'\n'
        transport.feed(raw[:9])
        self.assertEqual(transport.feed(raw[9:]), 1)
        with self.assertRaises(ValueError):
            transport.feed(b'', eof=True)
        self.assertIn(('kill',), process.events)

    @requirements('S18-3', 'S18-10')
    def test_file_content_binding_and_forbidden_amendments_on_wire(self):
        changes = [{'path': '/workspace/src/a', 'kind': {'type': 'add'}, 'diff': '+original'}]
        transport, gate, journal, process = self.transport()
        transport.handle(started('fileChange', changes=changes))
        transport.handle(approval('item/fileChange/requestApproval'))
        completed = started('fileChange', changes=[dict(changes[0], diff='+changed')])
        completed['method'] = 'item/completed'
        completed['params']['item']['status'] = 'completed'
        with self.assertRaises(ValueError):
            transport.handle(completed)
        self.assertEqual(len(journal.rows), 1)
        from codex_agents.adapters.codex_gate import request_for_item
        request = request_for_item(started('fileChange', changes=changes)['params']['item'])
        changed = request_for_item(completed['params']['item'])
        self.assertNotEqual(gate.effect('e', request)['request_digest'], gate.effect('e', changed)['request_digest'])
        for field, value in [('proposedExecpolicyAmendment', ['touch']), ('additionalPermissions', {}),
                             ('networkApprovalContext', {'host': 'invalid'})]:
            transport, _, _, process = self.transport()
            transport.handle(started(command='touch src/a', cwd='/workspace'))
            with self.assertRaises(ValueError):
                transport.handle(approval(command='touch src/a', cwd='/workspace', **{field: value}))
            self.assertNotIn(b'accept', process.wire)
        for kind in ('fileChange', 'commandExecution'):
            transport, _, _, process = self.transport()
            value = started(kind, **({'changes': changes} if kind == 'fileChange' else {'command': 'touch src/a', 'cwd': '/workspace'}))
            transport.handle(value)
            transport.handle(approval('item/fileChange/requestApproval') if kind == 'fileChange' else approval(command='touch src/a', cwd='/workspace'))
            for frame in self.wire(process):
                self.assertEqual(set(frame['result']), {'decision'})
                self.assertIn(frame['result']['decision'], ('accept', 'decline'))

    @requirements('S18-8', 'S18-12')
    def test_item_message_and_byte_caps_and_duplicate_requests(self):
        from codex_agents.adapters import codex_gate as module
        transport, _, _, process = self.transport()
        with mock.patch.object(module, 'MAX_ITEMS', 1):
            transport.handle(started(command='cat src/a', cwd='/workspace'))
            second = started(command='cat src/a', cwd='/workspace')
            second['params']['item']['id'] = 'item-2'
            with self.assertRaises(ValueError):
                transport.handle(second)
        self.assertIn(('kill',), process.events)
        transport, _, _, _ = self.transport()
        with mock.patch.object(module, 'MAX_MESSAGES', 0), self.assertRaises(ValueError):
            transport.handle(started(command='cat src/a', cwd='/workspace'))
        transport, _, _, _ = self.transport()
        with mock.patch.object(module, 'MAX_LIFETIME_BYTES', 1), self.assertRaises(ValueError):
            transport.feed(b'{}\n')
        transport, _, _, _ = self.transport()
        transport.handle(started(command='touch src/a', cwd='/workspace'))
        transport.handle(approval(command='touch src/a', cwd='/workspace'))
        with self.assertRaises(ValueError):
            transport.handle(approval(command='touch src/a', cwd='/workspace'))

    @requirements('S18-7', 'S18-8')
    def test_real_pipe_reader_timeout_on_fake_owned_process(self):
        # No provider: a Python stub sleeps on stdin, using only anonymous pipes.
        import sys
        from codex_agents.adapters.codex_gate import CodexGateTransport
        process = subprocess.Popen([sys.executable, '-I', '-B', '-S', '-c',
                                    'import sys; sys.stdin.buffer.read()'], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        gate, _ = server('codex')
        transport = CodexGateTransport(gate, process, thread_id='thread-1', turn_id='turn-1', lifetime_seconds=0.03)
        with self.assertRaises(TimeoutError):
            transport.run()
        self.assertIsNotNone(process.poll())
        self.assertTrue(gate.closed)

    @requirements('S18-7', 'S18-8', 'S18-10')
    def test_outgoing_rpc_cannot_change_policy_or_send_unreviewed_method(self):
        for method, params in [('thread/start', {'approvalPolicy': 'never'}), ('command/exec', {'command': 'touch x'})]:
            transport, _, _, process = self.transport()
            with self.assertRaises(ValueError):
                transport.rpc(method, params)
            self.assertNotIn(b'never', process.wire)
            self.assertNotIn(b'command/exec', process.wire)

    @requirements('S18-11')
    def test_failed_selfapproved_read_is_still_recorded(self):
        transport, _, journal, _ = self.transport()
        transport.handle(started(command='cat src/a', cwd='/workspace'))
        completed = started(command='cat src/a', cwd='/workspace')
        completed['method'] = 'item/completed'
        completed['params']['item']['status'] = 'failed'
        transport.handle(completed)
        self.assertEqual(len(journal.rows), 1)
        self.assertEqual(journal.rows[0]['kind'], 'read')

    @requirements('S18-7', 'S18-8')
    def test_closed_startup_metadata_and_inert_reasoning_are_validated(self):
        transport, _, _, _ = self.transport()
        transport._expected = (1, 'initialize')
        transport.handle({'id': 1, 'result': {'userAgent': 'fake', 'codexHome': '/isolated',
                                             'platformFamily': 'unix', 'platformOs': 'linux'}})
        transport._expected, transport._response = (2, 'thread/start'), None
        transport.handle({'id': 2, 'result': {'thread': {'id': 'thread-1', 'preview': '', 'ephemeral': True,
                         'modelProvider': 'openai', 'createdAt': 1, 'updatedAt': 1, 'status': {'type': 'idle'},
                         'path': None, 'cwd': '/workspace', 'cliVersion': '0.169.0', 'source': 'appServer',
                         'gitInfo': None, 'turns': []}, 'model': 'fixture', 'modelProvider': 'openai',
                         'cwd': '/workspace', 'approvalPolicy': 'untrusted', 'reasoningEffort': 'high'}})
        transport.handle(started('reasoning', summary=[], content=[]))
        transport.handle(message('item/reasoning/summaryTextDelta', {'threadId': 'thread-1', 'turnId': 'turn-1',
                         'itemId': 'item-1', 'delta': 'thinking', 'summaryIndex': 0}))
        completed = started('reasoning', summary=['thinking'], content=[])
        completed['method'] = 'item/completed'
        transport.handle(completed)
        with self.assertRaises(ValueError):
            transport.handle(message('item/reasoning/summaryTextDelta', {'threadId': 'thread-1', 'turnId': 'turn-1',
                         'itemId': 'other', 'delta': 'unbound', 'summaryIndex': 0}))

    @requirements('S18-4', 'S18-7')
    def test_untrusted_executable_and_start_failure_close_gate_before_effect(self):
        from codex_agents import providers
        for executable in ('/wrong/codex', '/trusted/codex'):
            gate, _ = server('codex')
            with mock.patch.object(providers, 'resolve_client', return_value=('/trusted/codex', 'a' * 64)), \
                    mock.patch('codex_agents.adapters.codex_gate.subprocess.Popen', side_effect=OSError('unavailable')) as popen:
                with self.assertRaises((ValueError, OSError)):
                    CodexAdapter().open_gate_session(gate, executable=executable, cwd='/workspace',
                        environ={'CODEX_HOME': self.codex_home}, model='fixture', effort='high', prompt='edit')
                self.assertTrue(gate.closed)
                self.assertEqual(popen.call_count, 0 if executable.startswith('/wrong') else 1)
