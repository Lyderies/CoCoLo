"""U17f F1-F8: production stream boundaries and persistence."""
import base64
from dataclasses import replace
import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest import mock
from urllib.parse import quote

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs
from tests import test_golive_results as results
from tests import test_golive_results_fix1 as prior
from tests import test_golive_transport as transport

TOKEN = 'isolated-token-17f+/with=padding' * 4


def delta(text, item='answer', kind='agentMessage'):
    return {'method': 'item/' + kind + '/delta', 'params': {'itemId': item, 'delta': text}}


def collect(scrub, frames):
    output = []
    for frame in frames:
        output.extend(scrub.feed(frame))
    return output + scrub.finish()


@requirements('GL-CON-5', why_not_scenario='Real feed pipeline with temporary login files and protocol frames.')
class StreamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))

    def scrub(self):
        return rs.ResultScrubber([self.root], {})

    def test_f1_identity_order_and_final_json(self):
        frames = [delta(TOKEN[:20]), delta('Kai', 'reason', 'reasoning'), delta(TOKEN[20:]),
                  {'method': 'item/completed', 'params': {'item': {'id': 'answer'}}},
                  {'type': 'item.completed', 'item': {'id': 'final', 'type': 'agent_message',
                                                    'text': '{"summary":"Kai"}'}},
                  {'type': 'turn.completed', 'usage': {'input_tokens': 17}}]
        output = collect(self.scrub(), frames)
        self.assertEqual(len(frames), len(output), 'frames duplicated at flush')
        self.assertEqual(frames[1], output[1], 'held text moved to another item')
        self.assertEqual(frames[4:], output[4:], 'final JSON/usage changed')
        self.assertEqual({'summary': 'Kai'}, json.loads(output[4]['item']['text']))
        self.assertEqual([f.get('method', f.get('type')) for f in frames],
                         [f.get('method', f.get('type')) for f in output])
        self.assertNotIn(TOKEN, ''.join(f.get('params', {}).get('delta', '') for f in output))

    def test_f1_boundaries_preserve_prose(self):
        for boundary in ({'type': 'turn.completed'}, {'method': 'turn/completed'},
                         {'type': 'result'}, {'type': 'content_block_stop', 'index': 2},
                         {'method': 'item/completed', 'params': {'item': {'id': 'answer'}}}):
            with self.subTest(boundary=boundary):
                frame = delta('Kai') if 'index' not in boundary else {
                    'type': 'content_block_delta', 'index': 2, 'delta': {'type': 'text_delta', 'text': 'Kai'}}
                self.assertEqual([frame, boundary], collect(self.scrub(), [frame, boundary]))

    def test_f1_claude_blocks_keep_their_own_text(self):
        def block(index, text):
            return {'type': 'content_block_delta', 'index': index,
                    'delta': {'type': 'text_delta', 'text': text}}
        frames = [block(0, TOKEN[:20]), block(1, 'Kai'), block(0, TOKEN[20:]),
                  {'type': 'content_block_stop', 'index': 0},
                  {'type': 'content_block_stop', 'index': 1}]
        output = collect(self.scrub(), frames)
        self.assertEqual(5, len(output))
        self.assertEqual(frames[1], output[1])
        self.assertEqual('[removed]', output[0]['delta']['text'] + output[2]['delta']['text'])
        self.assertEqual(frames[3:], output[3:])

    def test_f2_truncated_prefixes(self):
        for cut in range(8, len(TOKEN)):
            with self.subTest(cut=cut):
                output = collect(self.scrub(), [delta(TOKEN[:cut])])
                self.assertNotIn(TOKEN[:cut], json.dumps(output), 'truncated credential released')
                self.assertIn('[removed]', json.dumps(output))

    def test_f3_all_additional_forms_split(self):
        raw = TOKEN.encode()
        encoded = base64.b64encode(raw).decode()
        forms = [quote(TOKEN), raw.hex(), raw.hex().upper(), quote(quote(TOKEN, safe=''), safe=''),
                 TOKEN.replace('/', r'\/')]
        forms += [quote(TOKEN, safe=safe) for safe in ('=', '+', '/', '=+', '=/', '+/', '=+/')]
        forms += ['\n'.join(encoded[i:i+n] for i in range(0, len(encoded), n)) for n in (64, 76)]
        for value in forms:
            with self.subTest(form=value):
                cut = len(value)//2
                output = collect(self.scrub(), [delta(value[:cut]), delta(value[cut:])])
                text = ''.join(f['params']['delta'] for f in output)
                self.assertNotIn(value, text)
                self.assertIn('[removed]', text)

    def test_f4_short_proxy_password(self):
        password = 'proxy-pass-123!'
        scrub = rs.ResultScrubber([], {'HTTPS_PROXY': 'user:' + password + '@localhost:3128'})
        output = collect(scrub, [delta('safe ' + password[:8]), delta(password[8:] + ' end')])
        self.assertNotIn(password, ''.join(f['params']['delta'] for f in output))
        self.assertIn('[removed]', json.dumps(output))

    def test_f5_shape_split_every_cut(self):
        for secret in ('sk-ant-' + 'Z' * 32, 'Bearer ' + 'Z' * 32):
            for cut in range(1, len(secret)):
                with self.subTest(secret=secret[:7], cut=cut):
                    output = collect(rs.ResultScrubber([], {}), [delta(secret[:cut]), delta(secret[cut:])])
                    text = ''.join(f['params']['delta'] for f in output)
                    self.assertNotIn(secret, text)
                    self.assertNotIn('Z' * 16, text)
                    self.assertIn('[removed]', text)

    def test_f1_same_item_distinct_delta_streams(self):
        frames = [delta(TOKEN[:20]), delta('Kai', 'answer', 'reasoning'), delta(TOKEN[20:])]
        output = collect(self.scrub(), frames)
        self.assertEqual(frames[1], output[1])
        self.assertEqual('[removed]', output[0]['params']['delta'] + output[2]['params']['delta'])
        self.assertNotIn(TOKEN, ''.join(f['params']['delta'] for f in output))
        self.assertIn('[removed]', json.dumps(output))

    def test_f4_short_login_and_camel_case(self):
        for key in ('accessToken', 'refreshToken', 'apiKey', 'password'):
            with self.subTest(key=key):
                (self.root / 'auth.json').write_text(json.dumps({key: 'small-secret'}))
                output = collect(self.scrub(), [delta('small-'), delta('secret end')])
                self.assertEqual('[removed] end', ''.join(f['params']['delta'] for f in output))
                self.assertEqual([delta('prefixsmall-secretSuffix')],
                                 collect(self.scrub(), [delta('prefixsmall-secretSuffix')]))

    def test_f8_metadata_keys_and_protected_shapes(self):
        metadata = {'token_uri': 'https://auth.example/token', 'client_key_id': 'ordinary-key-id-123456',
                    'private_key_path': str(self.root / 'home/private-key.pem')}
        (self.root / 'auth.json').write_text(json.dumps(metadata))
        frame = {'session_id': '7d66b859-51c8-4d20-b245-ea4c5fd3943b',
                 'cwd': str(self.root / 'home' / ('sk-' + 'x' * 32)), 'text': json.dumps(metadata)}
        with mock.patch.dict(os.environ, {'HOME': str(self.root / 'home')}):
            self.assertTrue(Path(frame['cwd']).is_relative_to(Path.home()), 'cwd fixture must be under fake HOME')
            try:
                output = collect(self.scrub(), [frame])
            except ValueError:
                self.fail('protected metadata refused by shape match')
        self.assertEqual([frame], output)


@requirements('GL-CON-5', why_not_scenario='Actual admitted login reservation, two same-provider logins, real stream scrubber.')
class BoundLoginTests(unittest.TestCase):
    setUp = results.ContainedResultsTests.setUp
    admit = results.ContainedResultsTests.admit
    ticket = results.ContainedResultsTests.ticket

    def test_f6_admitted_login_survives_config_change(self):
        from codex_agents.adapters.claude import ClaudeAdapter
        (self.store.login('claude', 'reader').path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
        self.store.login('claude', 'other')
        entry = self.journal.container_entry(self.bridge_id)
        from tests.login_identity_support import PLACEHOLDER
        self.launcher.admit_dispatch(entry['run_handle'], 'claude', PLACEHOLDER)
        self.launcher.config = replace(self.launcher.config, login_names=(('claude', 'other'),))
        registry, ticket = self.ticket()
        ticket.prepare_container(ClaudeAdapter(), {}, Path(self.workspace))
        output = collect(ticket.result_scrubber(), [delta(TOKEN)])
        self.assertNotIn(TOKEN, json.dumps(output))
        self.assertIn('[removed]', json.dumps(output))


@requirements('GL-CON-5', why_not_scenario='Malformed engine line traverses real transport reader and refusal delivery.')
class RefusalTests(unittest.TestCase):
    setUp = transport.TransportTests.setUp
    start = transport.TransportTests.start

    def test_f8_malformed_line_is_plain_credential_refusal(self):
        adapter = self.start()
        adapter.proc.lines.put('not json private credential')
        from tests.support import settle
        settle(adapter._reader)
        event = adapter.poll(0)
        self.assertIsNotNone(event)
        self.assertIn('credential', json.dumps(event).lower())
        self.assertNotIn('transport_lost', json.dumps(event))
        self.assertNotIn('private', json.dumps(event))

    def test_f8_refusal_survives_cleanup_error(self):
        adapter = self.start()
        with mock.patch.object(self.launcher, 'request_stop', side_effect=OSError('private')):
            adapter.proc.lines.put('malformed secret')
            from tests.support import settle
            settle(adapter._reader)
            event = adapter.poll(0)
        self.assertIn('credential', json.dumps(event).lower())
        self.assertNotIn('transport_lost', json.dumps(event))
        self.assertNotIn('private', json.dumps(event))
        self.assertFalse(event['crash'])


@requirements('GL-TEST-1', 'GL-CON-5', why_not_scenario='Production dispatch, registered adapter and real ledger; only engine and process custody are synthetic.')
class DispatchSecretTests(prior.bridge_fixture.BridgeTestCase):
    def tearDown(self):
        # This fixture uses an in-process ledger only; no service/CLI is started.
        self.ledger.close()
        self.temporary.cleanup()

    def test_f7_real_ledger_contains_only_scrubbed_result(self):
        self.check_dispatch_secret()

    def test_c4_split_hex_through_dispatch_is_scrubbed_before_callback_and_recording(self):
        self.check_dispatch_secret(split=True)

    def check_dispatch_secret(self, split=False):
        from types import SimpleNamespace
        from codex_agents import bridge
        from tests.test_container_launch_journal import write_intent, deadline_ms
        route, assigned, handle = self.claude_run()
        case = results.ContainedResultsTests()
        self.addCleanup(case.doCleanups)
        results.ContainedResultsTests.setUp(case)
        self.dispatch_parent = Path(case.workspace).parent / 'dispatch'
        self.dispatch_parent.mkdir(mode=0o700)
        self.enterContext(mock.patch.object(bridge, 'WORKSPACE_PARENT', str(self.dispatch_parent)))
        (case.store.login('claude', 'reader').path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
        registry = self.ledger._capacity_executions
        registry.container_launch = case.launcher
        original = self.ledger._new_owned_execution
        tickets = []
        def issue(*args):
            token = write_intent(case.launcher)
            case.journal.admitted(token, args[2], deadline_ms())
            entry = case.journal.container_entry(args[2])
            case.launcher.admit_dispatch(entry['run_handle'], 'claude')
            ticket = original(*args)
            tickets.append(ticket)
            return ticket
        observed = []
        original_child = bridge.run_child
        def child(*args, **kwargs):
            callback = kwargs['on_frame']
            def observe(frame):
                observed.append(frame)
                callback(frame)
            kwargs['on_frame'] = observe
            return original_child(*args, **kwargs)
        def create(entry, argv, options):
            read, write = os.pipe()
            secret = TOKEN.encode().hex()
            frame = prior.bridge_fixture.result_frame()
            frame['structured_output']['summary'] = 'safe ' + secret
            frame['result'] = json.dumps(frame['structured_output'])
            frame['error'] = secret
            import subprocess
            self.assertEqual(subprocess.DEVNULL, options['stderr'])
            self.engine_export = Path(options['cwd']) / 'engine-export.txt'
            self.engine_export.write_text(secret)
            fragments = []
            if split:
                cut = len(secret) // 2
                fragments = [{'type': 'assistant', 'message': {'id': 'split-answer',
                    'content': [{'type': 'text', 'text': part}]}}
                    for part in (secret[:cut], secret[cut:])]
            frames = [prior.bridge_fixture.init_frame(model=route['model']), *fragments, frame]
            os.write(write, ''.join(json.dumps(f) + '\n' for f in frames).encode())
            os.close(write)
            return SimpleNamespace(pid=99999999, stdout=os.fdopen(read, 'rb'), stdin=None, returncode=0)
        tree = mock.Mock(identified=True, root_birth=1)
        tree.identify.return_value = True
        tree.root_exited.return_value = True
        def get_tree(ticket, process):
            tree.run_tag = registry._entry(ticket).tree.run_tag
            return tree
        with mock.patch.object(bridge, 'run_child', side_effect=child), \
                mock.patch.object(self.ledger, '_new_owned_execution', side_effect=issue), \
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
            try:
                output = self.dispatch(route, assigned, handle)
            except Exception as error:
                self.fail('production dispatch/recording failed: ' + str(error))
        if split:
            fragments = [f for f in observed if f.get('message', {}).get('id') == 'split-answer']
            self.assertEqual(2, len(fragments), 'original split frames must reach the real callback once')
            joined = ''.join(f['message']['content'][0]['text'] for f in fragments)
            self.assertNotIn(TOKEN.encode().hex(), joined)
            self.assertEqual('[removed]', joined)
        self.assertEqual('safe [removed]', output['result']['summary'], output)
        self.assertTrue(case.podman.commands('create'))
        with self.ledger.repository(self.project_id) as repository:
            records = repository.records('dispatch_result')
        self.assertEqual(1, len(records), 'production dispatch did not persist its result')
        self.assertEqual(output['bridge_report']['bridge_run_id'], records[0]['bridge_run_id'])
        kept = output['bridge_report']['raw_answer']
        self.assertTrue(kept['kept'])
        files = list((self.state.artifacts / self.project_id).glob('child_answer_*.json'))
        self.assertEqual(1, len(files))
        path = files[0]
        self.assertEqual(output['result'], json.loads(path.read_text()))

        self.assertFalse(self.engine_export.exists(), 'engine export survived dispatch cleanup')
        recorded = json.dumps(records)
        from codex_agents.learning_store import canonical_json, keyed_digest
        self.assertEqual(keyed_digest(self.state.digest_key(), canonical_json(output['result'])),
                         records[0]['result_digest'])
        self.assertNotIn(TOKEN.encode().hex(), recorded)
        self.assertNotIn(TOKEN.encode().hex(), json.dumps(output))
        for root in (Path(case.workspace), self.dispatch_parent, self.state.artifacts / self.project_id):
            for artifact in root.rglob('*'):
                if artifact.is_file() and artifact.name not in ('auth.json', '.credentials.json'):
                    self.assertNotIn(TOKEN.encode().hex().encode(), artifact.read_bytes(), str(artifact))
