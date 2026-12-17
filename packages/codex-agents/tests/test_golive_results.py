"""U17f: synthetic engine output through real bridge, adapters and disk records."""
import base64
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import bridge, runner_records
from codex_agents import result_scrubbing as rs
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
        # The metadata worker's numeric custody token is test bookkeeping,
        # not a provider credential ("1" otherwise redacts the fake client version).
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop('COCOLO_TEST_UNIT_TOKEN', None)
        self.launcher.attach_arguments = lambda started: ['fake-engine-attach']
        self.root = Path(self.workspace)
        for name in ('control', 'export'):
            (self.root / name).mkdir(mode=0o700)
        self.records = runner_records.Records(self.root / 'recorded', anchor=self.root)

    def run_result(self, provider, text, *, extra_frames=(), observed=None, deadline_seconds=5):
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
            payload = ''.join(json.dumps(f) + '\n' for f in frames).encode()
            def write_frames():
                with os.fdopen(write, 'wb') as stream:
                    stream.write(payload)
            writer = threading.Thread(target=write_frames, daemon=True)
            writer.start()
            self.addCleanup(writer.join, 5)
            return SimpleNamespace(pid=99999999, stdout=os.fdopen(read, 'rb'), stdin=None, returncode=0)
        tree = mock.Mock(identified=True, root_birth=1)
        tree.identify.return_value = True
        tree.root_exited.return_value = True
        def get_tree(_ticket, process):
            tree.run_tag = registry._entry(ticket).tree.run_tag
            return tree
        options = dict(ledger=object(), project_id='probe', route={'model': 'claude-opus-5-5' if provider == 'claude' else 'gpt-6.1-sol', 'effort': 'high'},
            assignment=assignment(), role_prompt='fixture', export=self.root / 'export',
            control=self.root / 'control', environ={}, deadline_seconds=deadline_seconds, executable='/host/forbidden',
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
        # Reuse the existing real-dispatch fixture, including ledger and raw-answer
        # assertions. No test-side write_handoff stands in for production recording.
        from tests.test_golive_results_fix1 import DispatchRecordingTests
        case = DispatchRecordingTests('test_h5_production_dispatch_records_claude_result')
        case.debug()

    def test_wrapped_base64_every_offset_and_wrap_position_on_both_result_paths(self):
        secret = 'login-material-F4+/opaque!\uffff'
        for provider in ('claude', 'codex'):
            for offset in range(4):
                for encode in (base64.b64encode, base64.urlsafe_b64encode):
                    encoded = encode(b'x' * offset + secret.encode() + b'end').decode()
                    for newline in ('\n', '\r\n'):
                        # Every internal wrapping position, including cuts within
                        # the secret's interior base64 match and adjacent bits.
                        forms = [encoded[:cut] + newline + encoded[cut:]
                                 for cut in range(1, len(encoded))]
                        forms += [newline.join(encoded[i:i + width] for i in range(0, len(encoded), width))
                                  for width in (1, 4, 8)]
                        start = (offset * 8 + 5) // 6
                        end = ((offset + len(secret.encode())) * 8) // 6
                        expected_forms = []
                        for value in forms:
                            # Map independent encoded sextets to original source
                            # coordinates; wraps outside that interval survive.
                            positions = [i for i, char in enumerate(value) if char not in '\r\n']
                            expected_forms.append(value[:positions[start]] + '[removed]'
                                                  + value[positions[end - 1] + 1:])
                        text = 'safe answer ' + ' | '.join(forms) + ' safe ending'
                        expected_text = 'safe answer ' + ' | '.join(expected_forms) + ' safe ending'
                        with self.subTest(provider=provider, offset=offset,
                                          encoding=encode.__name__, newline=repr(newline)):
                            case = ContainedResultsTests()
                            try:
                                case.setUp()
                                if provider == 'codex':
                                    case.admit()
                                login = case.store.login(provider, 'reader')
                                (login.path / 'auth.json').write_text(json.dumps({'access_token': secret}))
                                fragments, split_cases = [], []
                                for value, wanted in zip(forms, expected_forms):
                                    for cut in range(len(value) + 1):
                                        identity = 'wrapped-' + str(len(split_cases))
                                        split_cases.append((identity, wanted))
                                        for part in (value[:cut], value[cut:]):
                                            fragments.append(
                                                {'type': 'assistant', 'message': {'id': identity,
                                                 'content': [{'type': 'text', 'text': part}]}}
                                                if provider == 'claude' else
                                                {'type': 'item.updated', 'item': {'id': identity,
                                                 'type': 'agent_message', 'text': part}})
                                        fragments.append({'type': 'message_stop'} if provider == 'claude'
                                                         else {'type': 'item.completed', 'item': {'id': identity, 'type': 'agent_message'}})
                                observed = []
                                result, report, raw, recorded = case.run_result(
                                    provider, text, observed=observed, extra_frames=fragments)
                            finally:
                                case.doCleanups()
                            self.assertEqual({'summary': expected_text}, result)
                            self.assertEqual({'summary': expected_text}, json.loads(raw['bytes']))
                            self.assertEqual(expected_text, recorded['text'])
                            for value in forms:
                                self.assertNotIn(json.dumps(value)[1:-1], json.dumps(report))
                            if provider == 'claude':
                                self.assertIn({'type': 'assistant', 'message': {'content': [
                                    {'type': 'text', 'text': expected_text},
                                    {'type': 'tool_result', 'content': expected_text}]},
                                    'error': expected_text}, observed)
                            else:
                                terminal = next(f['item']['text'] for f in observed
                                                if f.get('item', {}).get('id') == 'final')
                                self.assertEqual({'summary': expected_text}, json.loads(terminal))
                            pieces = {}
                            for frame in observed:
                                node = frame.get('message' if provider == 'claude' else 'item', {})
                                identity = node.get('id')
                                if identity and identity.startswith('wrapped-') and (
                                        'content' in node if provider == 'claude' else 'text' in node):
                                    pieces.setdefault(identity, []).append(
                                        node['content'][0]['text'] if provider == 'claude' else node['text'])
                            self.assertEqual(len(split_cases), len(pieces))
                            for identity, wanted in split_cases:
                                self.assertEqual(2, len(pieces[identity]))
                                self.assertEqual(wanted, ''.join(pieces[identity]))
                            self.assertEqual(len(forms), result['summary'].count('[removed]'))

    def test_fix1_exact_wrapped_surfaces_at_every_split(self):
        # Entire known values, including the final sextet and padding, have no
        # permissible residual. Prefix bytes remain for long embedded values;
        # short values use canonical decoding and remove both boundary sextets.
        for provider in ('claude', 'codex'):
            for secret in ('?', 'q?', 'q?z', 'q?zabcde', 'q?zabcdefghijkl', 'F4-login-material!!',
                           'F4-login-material!!!', 'F4-login-material!!!!'):
                for offset in range(4):
                    with self.subTest(provider=provider, secret_length=len(secret), offset=offset):
                        forms, expected, splits = [], [], []
                        for encode in (base64.b64encode, base64.urlsafe_b64encode):
                            encoded = encode(b'x' * offset + secret.encode()
                                             + (b'end' if len(secret) < 8 else b'')).decode()
                            prefix = encoded[:(offset * 8 + 5) // 6]
                            for newline in ('\n', '\r\n', r'\n', r'\r\n'):
                                variants = [(encoded[:cut] + newline + encoded[cut:], cut)
                                            for cut in range(1, len(encoded))]
                                variants += [(newline.join(encoded[i:i + width]
                                              for i in range(0, len(encoded), width)), None)
                                             for width in (1, 4, 8)]
                                for value, cut in variants:
                                    start = (offset * 8 // 6 if len(secret) < 8 else len(prefix))
                                    end = ((offset + len(secret.encode())) * 8 + 5) // 6
                                    if len(secret) >= 8:
                                        end = len(encoded)
                                    if cut is None:
                                        width = next(w for w in (1, 4, 8)
                                                     if newline.join(encoded[i:i + w]
                                                        for i in range(0, len(encoded), w)) == value)
                                        left = start + (start // width) * len(newline)
                                        right = end + ((end - 1) // width) * len(newline)
                                    else:
                                        left = start + (len(newline) if cut <= start else 0)
                                        right = end + (len(newline) if cut < end else 0)
                                    clean = value[:left] + '[removed]' + value[right:]
                                    forms.append(value)
                                    expected.append(clean)
                                    for split in range(len(value) + 1):
                                        splits.append((value, split, clean))
                        # Batch callbacks in one real attachment. The writer drains
                        # concurrently, so a pipe's capacity cannot limit the matrix.
                        case = ContainedResultsTests()
                        try:
                            case.setUp()
                            if provider == 'codex':
                                case.admit()
                            login = case.store.login(provider, 'reader')
                            (login.path / 'auth.json').write_text(json.dumps({'access_token': secret}))
                            fragments = []
                            for index, (value, split, _) in enumerate(splits):
                                for part in (value[:split], value[split:]):
                                    fragments.append(
                                        {'type': 'assistant', 'message': {'id': str(index),
                                         'content': [{'type': 'text', 'text': part}]}}
                                        if provider == 'claude' else
                                        {'type': 'item.updated', 'item': {'id': str(index),
                                         'type': 'agent_message', 'text': part}})
                                fragments.append({'type': 'message_stop'} if provider == 'claude'
                                                 else {'type': 'item.completed', 'item': {'id': str(index), 'type': 'agent_message'}})
                            prose = 'The reader can explain the basic approach; safe prose survives.'
                            text = prose + ' | ' + ' | '.join(forms) + ' | done.'
                            clean = prose + ' | ' + ' | '.join(expected) + ' | done.'
                            observed = []
                            # The matrix streams thousands of fragments through one real
                            # attachment; 5 s is the production-like default, which a loaded
                            # 12-lane run exceeds (0.8.113 batch). The outcome stays asserted.
                            result, _, raw, recorded = case.run_result(
                                provider, text, observed=observed, extra_frames=fragments,
                                deadline_seconds=60)
                            self.assertEqual({'summary': clean}, result)
                            self.assertEqual({'summary': clean}, json.loads(raw['bytes']))
                            self.assertEqual(clean, recorded['text'])
                            pieces = {}
                            for frame in observed:
                                node = frame.get('message' if provider == 'claude' else 'item', {})
                                identity = node.get('id')
                                if identity is not None and identity.isdecimal() and (
                                        'content' in node if provider == 'claude' else 'text' in node):
                                    pieces.setdefault(int(identity), []).append(
                                        node['content'][0]['text'] if provider == 'claude' else node['text'])
                            self.assertEqual(len(splits), len(pieces))
                            for index, (_, split, wanted) in enumerate(splits):
                                self.assertEqual(2, len(pieces[index]))
                                self.assertEqual(wanted, ''.join(pieces[index]), (index, split))
                        finally:
                            case.doCleanups()

    def test_fix1_exact_encoded_result_reaches_production_ledger(self):
        from tests.test_golive_results_fix1 import DispatchRecordingTests
        for provider in ('claude', 'codex'):
            for secret in ('?', 'F4-login-material!!', 'F4-login-material!!!', 'F4-login-material!!!!'):
                with self.subTest(provider=provider, secret_length=len(secret)):
                    fragments, values, indexes = [], [], []
                    for offset in range(4):
                        for encode in (base64.b64encode, base64.urlsafe_b64encode):
                            encoded = encode(b'x' * offset + secret.encode()).decode()
                            for wrap in ('\n', '\r\n'):
                                # Every wrap position and repeated wraps, each
                                # delivered at every possible two-frame split.
                                variants = [encoded[:cut] + wrap + encoded[cut:]
                                            for cut in range(1, len(encoded))]
                                variants += [wrap.join(encoded)]
                                for value in variants:
                                    value_index = len(values)
                                    values.append(value)
                                    for split in range(len(value) + 1):
                                        index = str(len(indexes))
                                        indexes.append(value_index)
                                        for part in (value[:split], value[split:]):
                                            fragments.append(
                                                {'type': 'assistant', 'message': {'id': index,
                                                 'content': [{'type': 'text', 'text': part}]}}
                                                if provider == 'claude' else
                                                {'type': 'item.updated', 'item': {'id': index,
                                                 'type': 'agent_message', 'text': part}})
                                        fragments.append({'type': 'message_stop'} if provider == 'claude'
                                                         else {'type': 'item.completed', 'item': {'id': index, 'type': 'agent_message'}})
                    # Exact result expectation includes safe prefix sextets for
                    # long embedded secrets; short credentials remove both boundary sextets.
                    expected_values = []
                    for value in values:
                        positions = [i for i, char in enumerate(value) if char not in '\r\n']
                        unwrapped = ''.join(value[i] for i in positions)
                        # Prefix count is identifiable independently from the
                        # synthetic bytes, without using production form helpers.
                        decoded = base64.b64decode(unwrapped.replace('-', '+').replace('_', '/'))
                        offset = decoded.index(secret.encode())
                        start = (offset * 8 + 5) // 6 if len(secret) >= 8 else offset * 8 // 6
                        expected_values.append(value[:positions[start]] + '[removed]')
                    text = 'safe prose | ' + ' | '.join(values) + ' | done.'
                    expected = 'safe prose | ' + ' | '.join(expected_values) + ' | done.'
                    case = DispatchRecordingTests()
                    try:
                        case.setUp()
                        observed = []
                        case.check_recorded_result(provider, secret=secret, text=text,
                                                   expected=expected, extra_frames=fragments, observed=observed)
                        pieces = {}
                        for frame in observed:
                            node = frame.get('message' if provider == 'claude' else 'item', {})
                            identity = node.get('id')
                            if identity is not None and identity.isdecimal() and (
                                    'content' in node if provider == 'claude' else 'text' in node):
                                pieces.setdefault(int(identity), []).append(
                                    node['content'][0]['text'] if provider == 'claude' else node['text'])
                        self.assertEqual(len(indexes), len(pieces))
                        for index, value_index in enumerate(indexes):
                            wanted = expected_values[value_index]
                            self.assertEqual(2, len(pieces[index]))
                            self.assertEqual(wanted, ''.join(pieces[index]))
                    finally:
                        try:
                            case.tearDown()
                        finally:
                            case.doCleanups()

    def test_fix1_complete_base64_has_exact_residual_for_each_remainder(self):
        for length in (18, 19, 20, 78, 79, 80):
            secret = 'F4-credential-' + '!' * (length - 14)
            self.assertEqual(length, len(secret))
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                encoded = encode(secret.encode()).decode()
                for width in (1, 4, 64, 76):
                    for newline in ('\n', '\r\n'):
                        value = newline.join(encoded[i:i + width] for i in range(0, len(encoded), width))
                        with self.subTest(remainder=length % 3, width=width, newline=repr(newline)):
                            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
                            self.assertEqual('safe [removed] end.', scrub('safe ' + value + ' end.'))

    def test_fix1_repetitive_tail_budget_and_exact_pending_boundary(self):
        # Eight 40K-character scans must fit a 3-second CPU budget. Isolating
        # tail work from regex construction and scheduler waits makes the
        # algorithmic regression reproducible under parallel metadata workers.
        secret = 'A' * 4095 + '!'
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
        repetitive = 'Q' * 40000
        started = time.process_time()
        for _ in range(8):
            self.assertEqual(1, scrub._tail(repetitive))
        self.assertLess(time.process_time() - started, 3.0)
        near = base64.b64encode(secret.encode()).decode()[:-8]
        wrapped = '\n'.join(near)
        held = {'text': wrapped}
        held_size = len(json.dumps(held, ensure_ascii=False).encode()) + 2
        with mock.patch.object(rs, 'MAX_INSPECTION_BYTES', held_size + 32):
            self.assertEqual([], scrub.feed(held))
            filler = {'padding': '.' * (32 - len(json.dumps({'padding': ''}).encode()) - 2)}
            self.assertEqual(32, len(json.dumps(filler).encode()) + 2)
            self.assertEqual([], scrub.feed(filler))
            self.assertEqual(held_size + 32, scrub._pending_bytes)
            self.assertEqual([{'text': '[removed]'}, filler], scrub.finish())
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
        with mock.patch.object(rs, 'MAX_INSPECTION_BYTES', held_size + 31):
            self.assertEqual([], scrub.feed(held))
            with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                scrub.feed(filler)
            self.assertEqual(0, scrub._pending_bytes)
            self.assertEqual([], list(scrub._pending))
            with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                scrub.finish()

        # Released safe sextets keep only their modulo-four decoding context.
        # The shared context budget includes these bytes and clears on refusal.
        short = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abc'})
        self.assertEqual([{'text': 'q'}], short.feed({'text': 'q'}))
        self.assertEqual(['q'], list(short._base64_context.values()))
        self.assertEqual(2, short._left_context_bytes)
        self.assertEqual([], short.feed({'text': 'GFiYw=='}))
        self.assertEqual([{'text': '[removed]'}], short.finish())
        self.assertEqual({}, short._base64_context)
        short = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abc'})
        self.assertEqual([{'text': 'q'}], short.feed({'text': 'q'}))
        budget = short._left_context_bytes + short._left_context_key_bytes
        with mock.patch.object(rs, 'MAX_INSPECTION_BYTES', budget):
            with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                short.feed({'type': 'content_block_delta', 'index': 1, 'text': 'q'})
        self.assertEqual({}, short._base64_context)
        self.assertEqual(0, short._pending_bytes)
        for offset in (2, 3):
            encoded = base64.b64encode(b'x' * offset + b'?' + b'end').decode()
            for wrap in ('\n', '\r\n', r'\n', r'\r\n'):
                for cut in range(1, len(encoded)):
                    value = encoded[:cut] + wrap + encoded[cut:]
                    left = offset * 8 // 6
                    right = ((offset + 1) * 8 + 5) // 6
                    expected = encoded[:left] + '[removed]' + encoded[right:]
                    if cut <= left:
                        expected = expected[:cut] + wrap + expected[cut:]
                    elif cut >= right:
                        position = cut - (right - left) + len('[removed]')
                        expected = expected[:position] + wrap + expected[position:]
                    for split in range(len(value) + 1):
                        short = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
                        output = short.feed({'text': value[:split]})
                        output += short.feed({'text': value[split:]}) + short.finish()
                        self.assertEqual(expected, ''.join(frame['text'] for frame in output))
        for split in range(5):
            short = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
            value = 'Pz8/'  # Three adjacent copies of the exact one-byte value.
            output = short.feed({'text': value[:split]})
            output += short.feed({'text': value[split:]}) + short.finish()
            self.assertEqual('[removed]' * 3, ''.join(frame['text'] for frame in output))
            self.assertEqual('[removed]' * 3, rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})(value))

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
