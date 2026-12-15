"""U17f: synthetic engine output through real bridge, adapters and disk records."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import bridge, runner_records
from tests import golive_native_paths
from tests import test_s26_container_dispatch as dispatch_fixture
from tests.test_bridge import init_frame
from tests.learning_support import assignment


@requirements('GL-CON-5', 'GL-TEST-1', why_not_scenario='Real bridge stream parsing, adapters and anchored records; injected engine/process custody only, no provider or socket.')
class ContainedResultsTests(unittest.TestCase):
    admit = dispatch_fixture.DispatchTests.admit
    ticket = dispatch_fixture.DispatchTests.ticket

    def setUp(self):
        dispatch_fixture.DispatchTests.setUp(self)
        self.launcher.attach_arguments = lambda started: ['fake-engine-attach']
        self.root = Path(self.workspace)
        for name in ('control', 'export'):
            (self.root / name).mkdir(mode=0o700)
        self.records = runner_records.Records(self.root / 'recorded', anchor=self.root)

    def run_result(self, provider, text, *, extra_frames=(), observed=None):
        golive_native_paths.account_home(self)  # D1718: a runner has no ~/.codex for the personal-instructions check
        frames = ([init_frame(), {'type': 'assistant', 'message': {'content': [
            {'type': 'text', 'text': text}, {'type': 'tool_result', 'content': text}]},
            'error': text}, {'type': 'result', 'subtype': 'success', 'is_error': False,
            'structured_output': {'summary': text}}] if provider == 'claude' else [
                {'type': 'item.completed', 'item': {'id': 'final', 'type': 'agent_message',
                'text': json.dumps({'summary': text})}}])
        frames[-1:-1] = extra_frames
        entry = self.journal.container_entry(self.bridge_id)
        self.launcher.admit_dispatch(entry['run_handle'], provider)
        registry, ticket = self.ticket()
        # The fake engine's attachment is an OS pipe. The bridge itself reads and parses it.
        def create(entry, argv, options):
            read, write = os.pipe()
            os.write(write, ''.join(json.dumps(f) + '\n' for f in frames).encode())
            os.close(write)
            return SimpleNamespace(pid=99999999, stdout=os.fdopen(read, 'rb'), stdin=None, returncode=0)
        tree = mock.Mock(identified=True, root_birth=1)
        tree.identify.return_value = True
        tree.root_exited.return_value = True
        def get_tree(_ticket, process):
            tree.run_tag = registry._entry(ticket).tree.run_tag
            return tree
        options = dict(ledger=object(), project_id='probe', route={'model': 'claude-opus-5-5' if provider == 'claude' else 'gpt-6.1-sol', 'effort': 'high'},
            assignment=assignment(), role_prompt='fixture', export=self.root / 'export',
            control=self.root / 'control', environ={}, deadline_seconds=5, executable='/host/forbidden',
            schema=b'{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"],"additionalProperties":false}',
            _execution=ticket, raw_answer={})
        if provider == 'claude':
            options.update(run_handle='probe', max_turns=1)
        original_child = bridge.run_child
        def child(*args, **kwargs):
            callback = kwargs['on_frame']
            def observe(frame):
                if observed is not None:
                    observed.append(frame)
                callback(frame)
            kwargs['on_frame'] = observe
            return original_child(*args, **kwargs)
        with mock.patch.object(bridge, 'run_child', side_effect=child), \
                mock.patch.object(registry, '_create', side_effect=create), \
                mock.patch.object(registry, 'tree', side_effect=get_tree), \
                mock.patch.object(registry, 'watchdog_container', return_value=None), \
                mock.patch.object(registry, 'watchdog_marker', return_value=None), \
                mock.patch.object(registry, 'bind'), mock.patch.object(registry, 'watched'), \
                mock.patch.object(registry, 'finish'), \
                mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(bridge, 'process_table', return_value={}), \
                mock.patch.object(bridge, '_stop_child'), \
                mock.patch.object(bridge, '_WatchdogOwner') as watchdog:
            watchdog.return_value.reap.return_value = True
            result, report = getattr(bridge, 'run_' + provider)(**options)
        self.assertEqual('result', report['outcome'], report)
        self.assertIsInstance(result, dict)
        self.records.write_handoff(result['summary'], {'provider': provider}, reason='contained result')
        return result, report, options['raw_answer'], self.records.handoffs()[-1]

    def test_contained_claude_result_is_recorded(self):
        result, report, raw, recorded = self.run_result('claude', 'U17f Claude final answer')
        self.assertEqual('U17f Claude final answer', recorded['text'])
        self.assertEqual(result, json.loads(raw['bytes']))
        self.assertTrue(self.podman.commands('create'))
        self.assertEqual('claude', recorded['next']['provider'])

    def test_contained_results_scrub_login_material(self):
        secrets = ['opaque-access-u17f', 'opaque-refresh-u17f', 'proxy-user:proxy-pass-u17f',
                   'sk-ant-' + 'x' * 32, 'bearer-canary-' + 'y' * 24]
        text = 'safe answer ' + ' '.join(secrets[:3]) + ' ' + secrets[3] + ' Bearer ' + secrets[4]
        for provider in ('claude', 'codex'):
            with self.subTest(provider=provider):
                if provider == 'codex':
                    self.admit()
                login = self.store.login(provider, 'reader')
                (login.path / ('auth.json' if provider == 'codex' else '.credentials.json')).write_text(
                    json.dumps({'tokens': {'access_token': secrets[0], 'refresh_token': secrets[1]}}))
                with mock.patch.dict(os.environ, {'HTTPS_PROXY': 'http://' + secrets[2] + '@127.0.0.1:3128'}):
                    result, report, raw, recorded = self.run_result(provider, text)
                for secret in secrets:
                    self.assertNotIn(secret, json.dumps([result, report, recorded]) + str(raw),
                                     'login material reached contained result recording')
                self.assertIn('safe answer', recorded['text'])
                self.assertIn('[removed]', recorded['text'])


@requirements('GL-CON-5', why_not_scenario='Real contained transport and record writer with synthetic attachment output.')
class TransportResultTests(unittest.TestCase):
    def test_transport_events_errors_and_tool_output_are_scrubbed(self):
        from tests import test_golive_transport as fixture
        for provider in ('claude', 'codex'):
            case = unittest.TestCase()
            try:
                fixture.TransportTests.setUp(case)
                adapter = fixture.TransportTests.start(case, provider)
                value = 'safe sk-ant-' + 'z' * 32
                frame = ({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': value},
                         {'type': 'tool_result', 'content': value}]}, 'error': value} if provider == 'claude'
                         else {'method': 'item/agentMessage/delta', 'params': {'threadId': adapter.thread_id,
                                                                          'delta': value}})
                adapter.proc.lines.put(json.dumps(frame))
                event = adapter.poll(1)
                self.assertIsNotNone(event)
                self.assertNotIn('z' * 32, json.dumps(event))
                self.assertIn('safe', json.dumps(event))
                records = runner_records.Records(Path(case.workspace) / 'records', anchor=Path(case.workspace))
                records.write_handoff(json.dumps(event), {})
                self.assertNotIn('z' * 32, records.handoffs()[-1]['text'])
            finally:
                case.doCleanups()
