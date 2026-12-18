"""U17f R1: hostile output at the real contained delivery boundaries."""
import base64
import json
import os
import shutil
import ast
import inspect
import sys
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import quote

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs
from codex_agents import runner_records
from tests import test_bridge as bridge_fixture
from tests import test_golive_results as results
from tests import test_golive_transport as transport

TOKEN = 'isolated-token-17f+/with=padding'


def forms(secret):
    raw = secret.encode()
    out = [secret, quote(secret, safe=''), ''.join('%%%02X' % b for b in raw),
           ''.join('\\u%04x' % ord(c) for c in secret)]
    for offset in range(3):
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            encoded = encode(b'x' * offset + raw).decode()
            out.extend((encoded, encoded.rstrip('=')))
    out.extend((''.join('%%%02x' % b if i % 2 else '%%%02X' % b for i, b in enumerate(raw)),
                ''.join('\\u%04X' % ord(c) if i % 2 else '\\u%04x' % ord(c) for i, c in enumerate(secret))))
    return out


class StringWork:
    """Count evaluated string slices, irrespective of spelling or source line."""
    def __init__(self, function):
        self.filename = inspect.getsourcefile(function)
        tree = ast.parse(Path(self.filename).read_text())
        self.slices = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
                # Read-only expressions only; never re-execute a production call.
                calls = [part for part in ast.walk(node) if isinstance(part, ast.Call)]
                if any(not (isinstance(call.func, ast.Name) and call.func.id == 'len'
                            or isinstance(call.func, ast.Attribute)
                            and call.func.attr in ('start', 'end')
                            and isinstance(call.func.value, ast.Name)) for call in calls):
                    continue
                self.slices.setdefault(node.lineno, []).append(
                    compile(ast.Expression(node), '<slice-counter>', 'eval'))
        self.copied = 0

    def trace(self, frame, event, arg):
        if event == 'line' and frame.f_code.co_filename == self.filename:
            for expression in self.slices.get(frame.f_lineno, ()):
                try:
                    value = eval(expression, frame.f_globals, frame.f_locals)
                except (NameError, KeyError, IndexError, TypeError, AttributeError):
                    continue
                if isinstance(value, str):
                    self.copied += len(value)
        return self.trace

    def __enter__(self):
        self.previous = sys.gettrace()
        sys.settrace(self.trace)
        return self

    def __exit__(self, *args):
        sys.settrace(self.previous)


class VisitedDict(dict):
    def __init__(self, values):
        super().__init__(values)
        self.visits = 0

    def keys(self):
        self.visits += len(self)
        return super().keys()

    def values(self):
        self.visits += len(self)
        return super().values()

    def __iter__(self):
        self.visits += len(self)
        return super().__iter__()


@requirements('GL-CON-5', why_not_scenario='Real credential files and scrubber; hostile structures and rotation are injected locally.')
class ScrubberFixTests(unittest.TestCase):
    def test_acceptance_overlapping_credentials_use_original_text(self):
        raw = 'P0FBQUFBQUFBQUFB'
        self.assertEqual(b'?' + b'A' * 11, base64.b64decode(raw))
        long_secret = 'isolated-overlap-credential'
        encoded = base64.b64encode(long_secret.encode()).decode()
        # Reverse direction: a raw short credential occurs inside the encoded
        # long credential, so replacing the raw match first would also leak.
        short = encoded[:16]
        for secrets, value in ((('?', raw), raw), ((short, long_secret), encoded)):
            environment = dict(zip(('ACCESS_TOKEN', 'OTHER_TOKEN'), secrets))
            for text, expected in ((value, '[removed]'),
                                   ('safe ' + value + ' end.', 'safe [removed] end.')):
                with self.subTest(secrets=secrets, path='_text', text=text):
                    self.assertEqual(expected, rs.ResultScrubber([], environment)._text(text))
                for cut in range(len(text) + 1):
                    with self.subTest(secrets=secrets, path='_resolve', text=text, cut=cut):
                        scrub = rs.ResultScrubber([], environment)
                        output = []
                        for piece in (text[:cut], text[cut:]):
                            output.extend(scrub.feed({'text': piece}))
                        output.extend(scrub.finish())
                        self.assertEqual(expected, ''.join(frame['text'] for frame in output))

    def test_f4d_deferred_overlap_every_split_and_order(self):
        secrets = ('abcdefghijklmnop', 'ijklmnopqrstuvwx')
        for order in (secrets, secrets[::-1]):
            for value, expected in (('abcdefghijklmnopqrstuvwx', '[removed]'),
                                    ('safe abcdefghijklmnopqrstuvwx end.', 'safe [removed] end.')):
                for cut in range(len(value) + 1):
                    with self.subTest(order=order, cut=cut, value=value):
                        scrub = rs.ResultScrubber([], dict(zip(('ACCESS_TOKEN', 'OTHER_TOKEN'), order)))
                        out = scrub.feed({'text': value[:cut]})
                        out += scrub.feed({'text': value[cut:]}) + scrub.finish()
                        self.assertEqual(expected, ''.join(f['text'] for f in out))
                        self.assertEqual(0, scrub._pending_bytes)

    def test_f4d_reverse_overlap_discriminates_original_head(self):
        secret = 'isolated-overlap-credential'
        encoded = base64.b64encode(secret.encode()).decode()
        raw = encoded[-16:] + 'Z' * 40
        value = encoded + 'Z' * 40
        for order in ((secret, raw), (raw, secret)):
            environment = dict(zip(('ACCESS_TOKEN', 'OTHER_TOKEN'), order))
            with self.subTest(order=order, path='direct'):
                self.assertEqual('[removed]', rs.ResultScrubber([], environment)(value))
            for cut in range(len(value) + 1):
                with self.subTest(order=order, cut=cut):
                    scrub = rs.ResultScrubber([], environment)
                    out = scrub.feed({'text': value[:cut]})
                    out += scrub.feed({'text': value[cut:]}) + scrub.finish()
                    self.assertEqual('[removed]', ''.join(f['text'] for f in out))

    def test_f4d_undecided_prefix_empty_frames_do_no_rescans(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
        self.assertEqual([], scrub.feed({'text': 'P'}))
        with mock.patch.object(scrub, '_resolve', wraps=scrub._resolve) as resolve:
            for _ in range(1000):
                self.assertEqual([], scrub.feed({'text': ''}))
            self.assertEqual(0, resolve.call_count, 'empty frames rescanned undecided prefix')
            self.assertEqual(1, sum(map(len, scrub._carry.values())))
        out = scrub.feed({'text': 'w==!'}) + scrub.finish()
        self.assertEqual('[removed]!', ''.join(f['text'] for f in out))
        self.assertEqual({}, scrub._short_token_suffix)
        self.assertEqual(0, scrub._pending_bytes)

    def test_f4d_encoded_context_normalization_is_linear(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
        self.assertEqual([{'text': 'C'}], scrub.feed({'text': 'C'}))
        value = 'QUFB!' * 2000
        scanned = 0
        original = rs._BASE64_WRAPS
        def counted_sub(replacement, text, *args):
            nonlocal scanned
            scanned += len(text)
            return original.sub(replacement, text, *args)
        with mock.patch.object(rs, '_BASE64_WRAPS', wraps=original) as wraps:
            wraps.sub.side_effect = counted_sub
            out = scrub.feed({'text': value}) + scrub.finish()
        self.assertEqual(value, ''.join(f['text'] for f in out))
        self.assertLess(scanned, len(value) * 20, 'prefix normalization must be linear')

    def test_f4d_raw_replacements_size_each_field_once(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
        value = '? ' * 2000
        scanned = 0
        original = json.dumps
        def counted_dumps(value, *args, **kwargs):
            nonlocal scanned
            result = original(value, *args, **kwargs)
            scanned += len(result)
            return result
        with mock.patch.object(rs.json, 'dumps', side_effect=counted_dumps):
            out = scrub.feed({'text': value}) + scrub.finish()
        self.assertEqual('[removed] ' * 2000, ''.join(f['text'] for f in out))
        self.assertLess(scanned, len(value) * 30, 'per-occurrence field sizing')

    def test_f4d_round1_overlapping_starts(self):
        value = 'a' * 17
        for path in ('whole', 'stream'):
            with self.subTest(path=path):
                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'a' * 16})
                if path == 'whole':
                    actual = scrub(value)
                else:
                    out = scrub.feed({'text': value[:16]}) + scrub.feed({'text': value[16:]}) + scrub.finish()
                    actual = ''.join(f['text'] for f in out)
                self.assertEqual('[removed]', actual)

    def test_f4d_round1_raw_overlap_preserves_short_encoded_candidate(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?', 'OTHER_TOKEN': 'abcdefghijklmnop!P'})
        out = scrub.feed({'text': 'abcdefghijklmnop!P'})
        out += scrub.feed({'text': 'w==!'}) + scrub.finish()
        self.assertEqual('[removed]!', ''.join(f['text'] for f in out))

    def test_f4d_round1_auth_carry_work_and_release(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'isolated-credential-9'})
        visited = 0
        original = scrub._replace_short_spans
        def counted(slots, spans):
            nonlocal visited
            visited += len(slots)
            return original(slots, spans)
        out = []
        with mock.patch.object(scrub, '_replace_short_spans', side_effect=counted):
            out += scrub.feed({'text': 'Bearer ' + 'Z' * 20 + 'a'})
            for _ in range(400):
                out += scrub.feed({'text': 'a'})
            self.assertLess(visited, 400 * 30, 'cumulative carry slot visits')
            self.assertGreater(len(out), 380, 'releasable auth frames must drain')
            out += scrub.feed({'text': '!'}) + scrub.finish()
        self.assertEqual('[removed]!', ''.join(f['text'] for f in out))

    def test_f4d_round1_cyclic_credential_work(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'a' * 8 + 'b' * 8,
                                       'OTHER_TOKEN': 'b' * 8 + 'a' * 8})
        scanned = 0
        original = scrub._tail
        def counted(text, *args):
            nonlocal scanned
            scanned += len(text)
            return original(text, *args)
        out = []
        with mock.patch.object(scrub, '_tail', side_effect=counted):
            for _ in range(200):
                out += scrub.feed({'text': 'a' * 8})
                out += scrub.feed({'text': 'b' * 8})
            self.assertLess(scanned, 3200 * 30, 'cumulative original text scanned')
            out += scrub.feed({'text': '!'}) + scrub.finish()
        self.assertEqual('[removed]!', ''.join(f['text'] for f in out))

    def test_f4d_round1_auth_occurrences_have_linear_suffix_work(self):
        scrub = rs.ResultScrubber([], {})
        value = ('Bearer ' + 'Z' * 20 + '! ') * 1000
        with StringWork(rs.ResultScrubber._resolve) as counter:
            out = scrub.feed({'text': value}) + scrub.finish()
        work = counter.copied
        self.assertGreater(work, 0, 'counter must observe real copies')
        self.assertEqual('[removed]! ' * 1000, ''.join(f['text'] for f in out))
        self.assertLess(work, len(value) * 20, 'per-match suffix copying is quadratic')

    def test_f4d_round1_shape_continuation_preserves_leading_prose(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'isolated-credential-9'})
        out = scrub.feed({'text': 'see sk-' + 'Z' * 20 + 'a'})
        out += scrub.feed({'text': 'more!'}) + scrub.finish()
        self.assertEqual('see [removed]!', ''.join(f['text'] for f in out))

    def test_f4d_round1_uppercase_escape_forms_every_split(self):
        secret = 'isolated-é-credential'
        for value in (quote(secret, safe=''), ''.join('\\u%04X' % ord(c) for c in secret)):
            self.assertEqual('[removed]', rs.ResultScrubber([], {'ACCESS_TOKEN': secret})(value))
            for cut in range(len(value) + 1):
                with self.subTest(value=value, cut=cut):
                    scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
                    out = scrub.feed({'text': value[:cut]})
                    out += scrub.feed({'text': value[cut:]}) + scrub.finish()
                    self.assertEqual('[removed]', ''.join(f['text'] for f in out))

    def test_f4d_round2_init_fields_are_whole_values(self):
        secret = 'F4-login-material!!'
        value = bridge_fixture.init_frame()
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
        self.assertEqual(scrub(value), value)
        self.assertEqual([value], scrub.feed(value))
        self.assertEqual([], scrub.finish())

    def test_f4d_round2_message_boundaries_preserve_accounting(self):
        secret = 'F4-login-material!!'
        encoded = base64.b64encode(b'x' + secret.encode()).decode()
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
        index = 0
        for newline in ('\n', '\r\n', r'\n', r'\r\n'):
            for wrap in range(1, len(encoded)):
                value = encoded[:wrap] + newline + encoded[wrap:]
                for cut in range(len(value) + 1):
                    out = []
                    for piece in (value[:cut], value[cut:]):
                        out += scrub.feed({'type': 'assistant', 'message': {'id': str(index),
                            'content': [{'type': 'text', 'text': piece}]}})
                    out += scrub.feed({'type': 'message_stop'})
                    actual = ''.join(f['message']['content'][0]['text'] for f in out if 'message' in f)
                    self.assertEqual(rs.ResultScrubber([], {'ACCESS_TOKEN': secret})(value), actual)
                    self.assertEqual(0, scrub._pending_bytes)
                    index += 1
        self.assertEqual([], scrub.finish())

    def test_f4d_round2_private_suffix_charges_its_stream_key(self):
        environment = {'ACCESS_TOKEN': 'abcdefghijklmnop', 'OTHER_TOKEN': 'ijklmnopqrstuvwx'}
        scrub = rs.ResultScrubber([], environment)
        def frame(piece):
            return {'method': 'item/delta', 'params': {'itemId': 'X' * 512, 'text': piece}}
        out = scrub.feed(frame('abcdefghijklmnop'))
        self.assertEqual(1, len(out))
        self.assertEqual(0, scrub._continuation_bytes)
        key = next(iter(scrub._carry))
        self.assertGreaterEqual(scrub._pending_bytes, scrub._key_size(key),
                                'private source must charge its retained identity and path')
        out += scrub.feed(frame('qrstuvwx!')) + scrub.finish()
        self.assertEqual(rs.ResultScrubber([], environment)('abcdefghijklmnopqrstuvwx!'),
                         ''.join(f['params']['text'] for f in out))
        self.assertEqual(0, scrub._pending_bytes)
        self.assertEqual(set(), scrub._virtual_frames)

    def test_f4d_round2_covered_shape_prefix_does_not_block_delivery(self):
        secret = '3333333333333333'
        value = 'safe sk-' + 'z' * 32
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
        first = scrub.feed({'text': value})
        self.assertEqual([{'text': 'safe [removed]'}], first)
        out = first + scrub.feed({'text': 'Z!'}) + scrub.finish()
        self.assertEqual(rs.ResultScrubber([], {'ACCESS_TOKEN': secret})(value + 'Z!'),
                         ''.join(f['text'] for f in out))
        self.assertEqual(0, scrub._pending_bytes)

    def test_f4d_round2_short_boundary_failure_links(self):
        value = 'xq!q!q!'
        expected = 'xq![removed]!'
        self.assertEqual(expected, rs.ResultScrubber([], {'ACCESS_TOKEN': 'q!q'})(value))
        for cut in range(len(value) + 1):
            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'q!q'})
            out = scrub.feed({'text': value[:cut]})
            out += scrub.feed({'text': value[cut:]}) + scrub.finish()
            with self.subTest(cut=cut):
                self.assertEqual(expected, ''.join(frame['text'] for frame in out))

    def test_f4d_round2_short_raw_protected_values(self):
        for secret in ('?', 'ab', 'abc', 'four', '1234567'):
            for frame in ({'id': secret}, {secret: 'safe'}, {'usage': {'label': secret}}):
                for stream in (False, True):
                    scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
                    with self.subTest(secret=secret, stream=stream, frame=frame):
                        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                            (scrub.feed if stream else scrub)(frame)

    def test_f4d_round2_embedded_base64_boundary_sextets(self):
        secret = 'isolated-long-fake-credential'
        raw = secret.encode()
        # Nonzero context bits on both sides, all three byte alignments.
        for offset in range(3):
            value = base64.b64encode(b'\xff' * offset + raw + b'\xff').decode()
            left, right = offset * 8 // 6, ((offset + len(raw)) * 8 + 5) // 6
            expected = value[:left] + '[removed]' + value[right:]
            self.assertEqual(expected, rs.ResultScrubber([], {'ACCESS_TOKEN': secret})(value))
            for cut in range(len(value) + 1):
                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
                out = scrub.feed({'text': value[:cut]})
                out += scrub.feed({'text': value[cut:]}) + scrub.finish()
                with self.subTest(offset=offset, cut=cut):
                    self.assertEqual(expected, ''.join(f['text'] for f in out))

    def test_f4d_round2_fully_deferred_auth_marker(self):
        value = 'Bearer ' + 'Z' * 16 + 'X!'
        secret = 'Bearer ' + 'Z' * 16 + 'Q!'
        self.assertEqual('[removed]!', rs.ResultScrubber([], {'ACCESS_TOKEN': secret})(value))
        for cut in range(len(value) + 1):
            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
            out = scrub.feed({'text': value[:cut]})
            out += scrub.feed({'text': value[cut:]}) + scrub.finish()
            with self.subTest(cut=cut):
                self.assertEqual('[removed]!', ''.join(f['text'] for f in out))

    def test_f4d_round2_partial_shape_covers_this_tail(self):
        value = 'sk-' + 'Z' * 20 + '! sk-abcd'
        scrub = rs.ResultScrubber([], {})
        whole = scrub.feed({'type': 'result', 'text': value}) + scrub.finish()
        self.assertEqual('[removed]! [removed]', ''.join(f['text'] for f in whole))
        # Whole closing field is the comparison oracle for all split frames.
        for cut in (len(value), *range(len(value))):
            scrub = rs.ResultScrubber([], {})
            out = scrub.feed({'text': value[:cut]})
            out += scrub.feed({'text': value[cut:]}) + scrub.finish()
            with self.subTest(cut=cut):
                self.assertEqual('[removed]! [removed]', ''.join(f['text'] for f in out))

    def test_f4d_round2_whitespace_auth_work_and_release(self):
        for marker in ('Bearer ', 'Basic '):
            scrub = rs.ResultScrubber([], {})
            out = []
            scanned = 0
            original = scrub._tail
            def counted(text, *args):
                nonlocal scanned
                scanned += len(text)
                return original(text, *args)
            with mock.patch.object(scrub, '_tail', side_effect=counted):
                out += scrub.feed({'text': marker})
                for _ in range(300):
                    out += scrub.feed({'text': ' '})
                self.assertLess(scanned, 307 * 20)
                self.assertLess(sum(len(node[field]) for slots in scrub._carry.values()
                                    for _, node, field in slots), rs.MAX_SECRET_BYTES)
                out += scrub.feed({'text': 'Z' * 20 + '!'}) + scrub.finish()
            expected = '[removed]!'
            self.assertEqual(expected, rs.ResultScrubber([], {})(marker + ' ' * 300 + 'Z' * 20 + '!'))
            self.assertEqual(expected, ''.join(f['text'] for f in out))
            scrub = rs.ResultScrubber([], {})
            scrub.feed({'text': marker})
            with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                for _ in range(rs.MAX_SECRET_BYTES + 1):
                    scrub.feed({'text': ' '})
            scrub = rs.ResultScrubber([], {})
            released = scrub.feed({'text': marker + 'Z' * 20})
            for _ in range(300):
                released += scrub.feed({'text': ' '})
            self.assertGreater(len(released), 280, 'resolved auth must not hold whitespace')

    def test_f4d_round2_shape_regex_work(self):
        # Expose actual regex attempts: anchored matching at each word boundary
        # has the same search semantics, and charges the attempted token bytes.
        original = rs._SHAPE_TAIL
        work = 0
        class CountedSearch:
            def search(self, text, start_at=0, end_at=None):
                nonlocal work
                for start in range(start_at, len(text) if end_at is None else end_at):
                    if start and text[start - 1].isalnum():
                        continue
                    end = start
                    while original.pattern.endswith('$') and end < len(text) and text[end] in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._~+/=-':
                        end += 1
                    work += end - start + 12
                    match = original.match(text, start)
                    if match:
                        return match
        value = 'sk-' * 400 + '!'
        with mock.patch.object(rs, '_SHAPE_TAIL', CountedSearch()):
            scrub = rs.ResultScrubber([], {})
            out = scrub.feed({'text': value}) + scrub.finish()
        self.assertEqual('[removed]!', ''.join(f['text'] for f in out))
        self.assertLess(work, len(value) * 20, 'regex token bytes attempted')

    def test_f4d_round2_active_keys_are_incremental(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'q!q'})
        tracked = []
        for name in ('_carry', '_left_context', '_base64_context'):
            mapping = VisitedDict(getattr(scrub, name))
            setattr(scrub, name, mapping)
            tracked.append(mapping)
        out = []
        for piece in ('q', '!q!'):
            for index in range(200):
                out += scrub.feed({'method': 'item/outputText/delta',
                                   'params': {'itemId': f'item-{index}', 'delta': piece}})
        self.assertLess(sum(mapping.visits for mapping in tracked), 400 * 30)
        out += scrub.finish()
        for index in range(200):
            value = ''.join(f['params']['delta'] for f in out
                            if f['params']['itemId'] == f'item-{index}')
            self.assertEqual(rs.ResultScrubber([], {'ACCESS_TOKEN': 'q!q'})('q!q!'), value)

    def test_fix2_protected_encoded_values_and_keys_refuse(self):
        for secret in ('?', 'ab', 'abc', 'four', '1234567', TOKEN):
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                encoded = encode(secret.encode()).decode()
                for value in (encoded, encoded.rstrip('='), '\n'.join(encoded)):
                    for frame in ({'id': value}, {value: 'safe'},
                                  {'usage': {'label': value}}, {'id': [value]}):
                        for stream in (False, True):
                            with self.subTest(secret=secret, frame=frame, stream=stream):
                                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
                                with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                                    (scrub.feed if stream else scrub)(frame)
                                with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                                    scrub('safe')

    def test_fix2_many_decoded_occurrences_have_linear_overlap_work(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
        count = 12000
        value = 'Pz8/' * count
        started = time.process_time()
        spans = list(scrub._short_base64_spans(value))
        elapsed = time.process_time() - started
        self.assertEqual(3 * count, len(spans))
        self.assertEqual((0, 1), spans[0])
        self.assertEqual(len(value), spans[-1][1])
        self.assertLess(elapsed, 3.0)
        self.assertEqual('[removed]' * (3 * count), scrub(value))
        for width in (len(value), 64):
            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
            started = time.process_time()
            output = []
            for start in range(0, len(value), width):
                output.extend(scrub.feed({'text': value[start:start + width]}))
            output.extend(scrub.finish())
            elapsed = time.process_time() - started
            self.assertEqual('[removed]' * (3 * count), ''.join(f['text'] for f in output))
            self.assertLess(elapsed, 3.0)

    def test_fix2_streamed_short_token_budget(self):
        for wrap, width, count in (('', 64, 1000), ('\n', 64, 1000),
                                   (r'\r\n', 64, 1000), ('', 1, 16000)):
            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
            # One secret, then a long safe encoded suffix. No pending limit is
            # raised; the entire stream fits below the existing aggregate cap.
            chunks = ['Pz8/'] + [piece for _ in range(count) for piece in ('A' * width, *wrap)]
            started = time.process_time()
            output = []
            for piece in chunks:
                output.extend(scrub.feed({'text': piece}))
            output.extend(scrub.finish())
            elapsed = time.process_time() - started
            self.assertEqual('[removed]' * 3 + ''.join(chunks[1:]),
                             ''.join(frame['text'] for frame in output))
            self.assertLess(elapsed, 3.0)
            self.assertEqual(0, scrub._pending_bytes)
            self.assertEqual({}, scrub._short_token_suffix)
            self.assertEqual(0, scrub._short_token_bytes)

    def test_fix2_incremental_state_shares_exact_pending_budget(self):
        for excess in (0, 1):
            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
            self.assertEqual([], scrub.feed({'text': 'Pz8/'}))
            self.assertTrue(scrub._short_token_suffix)
            self.assertGreater(scrub._short_token_bytes, 0)
            charge = (scrub._pending_bytes + scrub._short_token_bytes
                      + scrub._left_context_bytes + scrub._left_context_key_bytes
                      + scrub._continuation_bytes)
            frame = {'text': 'QUFB'}
            size = len(json.dumps(frame).encode()) + 2
            with mock.patch.object(rs, 'MAX_INSPECTION_BYTES', charge + size - excess):
                if excess:
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub.feed(frame)
                    self.assertEqual([], list(scrub._pending))
                    self.assertEqual({}, scrub._carry)
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub.finish()
                else:
                    self.assertEqual([], scrub.feed(frame))
                    self.assertEqual('[removed]' * 3 + 'QUFB',
                                     ''.join(f['text'] for f in scrub.finish()))
            self.assertEqual({}, scrub._short_token_suffix)
            self.assertEqual(0, scrub._short_token_bytes)

    def test_fix2_assignment_tokens_keep_alignment_at_every_offset(self):
        for offset in range(4):
            raw = b'x' * offset + b'?end'
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                token = encode(raw).decode()
                left, right = offset * 8 // 6, ((offset + 1) * 8 + 5) // 6
                expected = 'key=' + token[:left] + '[removed]' + token[right:]
                value = 'key=' + token
                for split in range(len(value) + 1):
                    with self.subTest(offset=offset, split=split):
                        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
                        self.assertEqual(expected, scrub(value))
                        output = scrub.feed({'text': value[:split]})
                        output += scrub.feed({'text': value[split:]}) + scrub.finish()
                        self.assertEqual(expected, ''.join(frame['text'] for frame in output))
                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
                self.assertEqual(' '.join([expected] * 200), scrub(' '.join([value] * 200)))
        # Alphabet characters cannot start an arbitrary fresh decoding alignment.
        for alphabet in ('+', '/', '-', '_'):
            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': '?'})
            self.assertEqual(alphabet + 'Pw==', scrub(alphabet + 'Pw=='))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / 'auth.json'
        self.write(TOKEN)

    def write(self, token):
        self.path.write_text(json.dumps({'tokens': {'access_token': token}}))

    def test_h1_encoded_values_and_uninspectable_values(self):
        scrub = rs.ResultScrubber([self.root], {})
        for value in forms(TOKEN):
            with self.subTest(encoding=value):
                self.assertNotEqual(value, scrub(value), 'encoded credential escaped scrubbing')
        for value in (b'\xff', object(), {'text': 'x' * (1024 * 1024 + 1)}):
            with self.subTest(kind=type(value).__name__):
                with self.assertRaises(ValueError):
                    scrub(value)

    def test_h1_non_object_frames_refuse_plainly(self):
        for value in ([], None, 'not a frame'):
            scrub = rs.ResultScrubber([self.root], {})
            try:
                scrub.feed(value)
            except ValueError:
                pass
            except Exception as error:
                self.fail('malformed frame escaped plain refusal: ' + type(error).__name__)
            else:
                self.fail('malformed frame was accepted')

    def test_h2_every_split_and_three_frames(self):
        for secret in forms(TOKEN):
            for split in range(1, len(secret)):
                scrub = rs.ResultScrubber([self.root], {})
                self.assertTrue(callable(getattr(scrub, 'feed', None)), 'stream carry window is missing')
                frames = []
                for piece in (secret[:split], secret[split:]):
                    frames.extend(scrub.feed({'method': 'item/agentMessage/delta', 'params': {'delta': piece}}))
                frames.extend(scrub.finish())
                text = ''.join(f['params']['delta'] for f in frames)
                self.assertNotIn(secret, text)
                self.assertIn('[removed]', text)
        scrub = rs.ResultScrubber([self.root], {})
        frames = []
        for piece in (TOKEN[:7], TOKEN[7:15], TOKEN[15:]):
            frames.extend(scrub.feed({'text': piece}))
        frames.extend(scrub.finish())
        self.assertNotIn(TOKEN, ''.join(f['text'] for f in frames))

    def test_h3_malformed_json_refuses_setup_and_refresh(self):
        scrub = rs.ResultScrubber([self.root], {})
        self.path.write_text('{"access_token": "' + TOKEN + '",')
        for action in (lambda: rs.ResultScrubber([self.root], {}), lambda: scrub(TOKEN)):
            with self.subTest(action=action):
                with self.assertRaisesRegex(ValueError, 'could not be'):
                    action()

    def test_h4_rotation_union_and_identity_cache(self):
        scrub = rs.ResultScrubber([self.root], {})
        second = 'rotation-B-' + 'b' * 20
        third = 'rotation-C-' + 'c' * 20
        self.write(second)
        scrub('frame')
        self.write(third)
        scrub('frame')
        for token in (TOKEN, second, third):
            self.assertNotIn(token, scrub(token), 'an intermediate rotation escaped')
        with mock.patch.object(rs, 'read_bounded', wraps=rs.read_bounded) as read:
            for _ in range(5):
                scrub('ordinary frame')
            self.assertEqual(0, read.call_count, 'unchanged credentials must not be reread per frame')

    def test_h4_union_bound_refuses_output(self):
        self.assertTrue(hasattr(rs, 'MAX_CREDENTIAL_VALUES'), 'credential union has no bound')
        with mock.patch.object(rs, 'MAX_CREDENTIAL_VALUES', 2):
            scrub = rs.ResultScrubber([self.root], {})
            self.write('rotation-B-' + 'b' * 20)
            scrub('second')
            self.write('rotation-C-' + 'c' * 20)
            with self.assertRaises(ValueError):
                scrub('third')

    def test_m1_metadata_short_values_usage_and_prose_unchanged(self):
        metadata = {'type': 'oauth', 'expires_at': 999999999, 'scopes': ['read-account-scope'],
                    'account_label': 'ordinary-account-label', 'access_token': TOKEN, 'id_token': 'abc'}
        self.path.write_text(json.dumps(metadata))
        scrub = rs.ResultScrubber([self.root], {})
        frame = {'type': 'oauth', 'usage': {'input_tokens': 123, 'output_tokens': 456},
                 'text': 'abc ordinary-account-label read-account-scope the basic approach; bearer of news'}
        expected = {**frame, 'text': frame['text'].replace('abc ', '[removed] ')}
        self.assertEqual(expected, scrub(frame))
        for frame in ({TOKEN: 'value'}, {'type': TOKEN}, {'usage': {'label': TOKEN}}):
            with self.subTest(frame=frame):
                with self.assertRaises(ValueError):
                    scrub(frame)

    def test_m1_stream_end_preserves_ordinary_prose(self):
        scrub = rs.ResultScrubber([self.root], {})
        text = 'the basic approach explained by Kai'
        frames = scrub.feed({'text': text}) + scrub.finish()
        self.assertEqual(text, ''.join(frame['text'] for frame in frames))

    def test_m2_schemeless_proxy_credentials(self):
        value = 'proxy-user:proxy-password-u17f'
        scrub = rs.ResultScrubber([], {'HTTPS_PROXY': value + '@localhost:3128'})
        self.assertNotIn(value, scrub(value))

    def test_bounds_refuse_depth_secret_size_and_pending_output(self):
        value = 'leaf'
        for _ in range(200):
            value = [value]
        scrub = rs.ResultScrubber([self.root], {})
        with self.assertRaises(ValueError):
            scrub(value)
        # Independent of the depth failure: every frame is valid on its own.
        scrub = rs.ResultScrubber([self.root], {})
        held = {'type': 'assistant', 'message': {'id': 'm', 'text': TOKEN[:12]}}
        large = {'type': 'ping', 'text': 'z' * 550000}
        for frame in (held, large):
            self.assertLess(len(json.dumps(frame).encode()), rs.MAX_INSPECTION_BYTES)
        self.assertGreater(len(json.dumps([held, large, large]).encode()), rs.MAX_INSPECTION_BYTES)
        self.assertEqual([], scrub.feed(held))
        self.assertEqual([], scrub.feed(large))
        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
            scrub.feed(large)
        self.write('x' * (64 * 1024 + 1))
        with self.assertRaises(ValueError):
            rs.ResultScrubber([self.root], {})


@requirements('GL-CON-5', why_not_scenario='Real bridge and adapters with fake engine attachment and temporary credential files.')
class BridgeFixTests(unittest.TestCase):
    setUp = results.ContainedResultsTests.setUp
    admit = results.ContainedResultsTests.admit
    ticket = results.ContainedResultsTests.ticket
    run_result = results.ContainedResultsTests.run_result

    def test_h1_encodings_on_both_contained_bridges(self):
        for provider in ('claude', 'codex'):
            with self.subTest(provider=provider):
                if provider == 'codex':
                    self.admit()
                login = self.store.login(provider, 'reader')
                (login.path / ('auth.json' if provider == 'codex' else '.credentials.json')).write_text(
                    json.dumps({'access_token': TOKEN}))
                output = self.run_result(provider, 'safe ' + ' | '.join(forms(TOKEN)))
                recorded = json.dumps(output, default=str)
                for value in forms(TOKEN):
                    self.assertNotIn(value, recorded)

    def test_h2_split_frames_reach_neither_bridge_callback_nor_records(self):
        for provider in ('claude', 'codex'):
            login = self.store.login(provider, 'reader')
            (login.path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
            splits = [(TOKEN[:cut], TOKEN[cut:]) for cut in range(1, len(TOKEN))]
            splits.append((TOKEN[:5], TOKEN[5:12], TOKEN[12:]))
            for pieces in splits:
                with self.subTest(provider=provider, pieces=len(pieces), cut=len(pieces[0])):
                    self.admit()
                    shutil.rmtree(self.root / 'control')
                    (self.root / 'control').mkdir(mode=0o700)
                    frames = ([{'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': p}]}}
                               for p in pieces] if provider == 'claude' else
                              [{'type': 'item.updated', 'item': {'id': 'split', 'type': 'agent_message', 'text': p}} for p in pieces])
                    observed = []
                    self.run_result(provider, 'safe final', extra_frames=frames, observed=observed)
                    text = ''.join(f['message']['content'][0]['text'] if provider == 'claude'
                                   else f['item']['text'] for f in observed
                                   if (provider == 'claude' and f.get('type') == 'assistant')
                                   or (provider == 'codex' and f.get('item', {}).get('id') == 'split'))
                    self.assertNotIn(TOKEN, text)
                    self.assertIn('[removed]', text)

    def test_h4_only_selected_login_is_read(self):
        # A broken other-provider login must not block this run or supply secrets.
        other = self.store.login('codex', 'reader').path / 'auth.json'
        other.write_text('{"access_token": "half-written')
        with mock.patch.object(rs, 'read_bounded', wraps=rs.read_bounded) as read:
            self.run_result('claude', 'safe final')
        self.assertNotIn(other, [call.args[0] for call in read.call_args_list])

    def test_l1_bridge_setup_failures_are_clean_and_release_custody(self):
        from codex_agents import bridge
        from codex_agents.runner_records import UnsafeRecord
        for error in (RecursionError('private'), UnsafeRecord('private'), ValueError('private')):
            self.admit()
            registry, ticket = self.ticket()
            from codex_agents.adapters.claude import ClaudeAdapter
            ticket.prepare_container(ClaudeAdapter(), {}, Path(self.workspace))
            with mock.patch.object(self.launcher, 'result_scrubber', side_effect=error), \
                    mock.patch.object(bridge, 'tracking_available', return_value=True), \
                    mock.patch.object(registry, 'abort_handoff', wraps=registry.abort_handoff) as cleanup:
                try:
                    outcome = bridge.run_child(['fake'], environment={}, cwd=Path(self.workspace),
                        deadline_seconds=1, on_frame=lambda frame: None, _execution=ticket)
                except Exception as caught:
                    self.fail('setup escaped clean refusal: ' + type(caught).__name__)
                self.assertEqual('launch_failed', outcome['abort'])
                self.assertNotIn('private', str(outcome))
                cleanup.assert_called_once()


@requirements('GL-CON-5', why_not_scenario='Real transport queue with fake engine attachment, including login-derived secrets.')
class TransportFixTests(unittest.TestCase):
    def setUp(self):
        # The metadata worker's numeric custody marker is fixture bookkeeping,
        # as in ContainedResultsTests, rather than a provider login credential.
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop('COCOLO_TEST_UNIT_TOKEN', None)
        transport.TransportTests.setUp(self)
    start = transport.TransportTests.start

    def claude_terminal_answers(self, case, adapter, answers):
        from tests import test_golive_accounting as accounting
        runner_case = accounting.AccountingTests()
        accounting.AccountingTests.setUp(runner_case)
        case.addCleanup(runner_case.doCleanups)
        runner = runner_case.r
        runner.session.adapter = adapter
        self.assertIsInstance(adapter._scrub_result, rs.ResultScrubber)
        display = case.enterContext(mock.patch.object(runner.display, 'on_text', wraps=runner.display.on_text))
        completion = case.enterContext(mock.patch.object(runner, 'sync_records', wraps=runner.sync_records))
        # Suppress only Attachment's automatic 'done' response. The real reader,
        # scrubber, queue, receipt and Runner recording/display paths remain active.
        with mock.patch.object(adapter.proc, 'write'):
            for answer in answers:
                with self.subTest(answer=answer):
                    adapter.send('host request')
                    output = {'cocolo_request_id': adapter._claude_request_id, 'answer': answer}
                    adapter.proc.lines.put(json.dumps({'type': 'result', 'subtype': 'success',
                        'is_error': False, 'session_id': adapter.claude_session_id,
                        'structured_output': output, 'result': json.dumps(output)}))
                    event = adapter.poll(1)
                    self.assertIsNotNone(event)
                    self.assertEqual(output['cocolo_request_id'], event['structured_output']['cocolo_request_id'])
                    self.assertIn('[removed]', event['structured_output']['answer'])
                    for value in forms(TOKEN):
                        self.assertNotIn(value, json.dumps(event))
                    display.reset_mock()
                    completion.reset_mock()
                    before = len(runner.core._rows('messages.jsonl'))
                    runner.feed(event)
                    kept = runner.core._rows('messages.jsonl')
                    self.assertEqual(before + 1, len(kept))
                    text = event['structured_output']['answer']
                    self.assertEqual(text, kept[-1]['text'])
                    display.assert_called_once_with(text)
                    completion.assert_called_once_with(answered=True, failed=False)
                    for observed in (kept[-1]['text'], display.call_args.args[0], runner.session.last_text):
                        self.assertIn('[removed]', observed)
                        for value in forms(TOKEN):
                            self.assertNotIn(value, observed)

    @requirements('GL-CON-5', 'GL-U15-B1')
    def test_structured_answer_login_scrubbed_through_real_scrubber_and_runner(self):
        from codex_agents.login_store import LoginStore
        login = LoginStore(self.launcher.runtime.state_root).login('claude', 'reader')
        (login.path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
        self.claude_terminal_answers(self, self.start('claude'), ['safe ' + TOKEN + ' end'])

    @requirements('GL-CON-5', 'GL-U15-B1', 'GL-U15-C3')
    def test_m3_login_values_encodings_and_h2_splits_on_both_transports(self):
        # One isolated fixture per provider, no mocked scrubber or event queue.
        from codex_agents.login_store import LoginStore
        from dataclasses import replace
        for provider in ('claude', 'codex'):
            with self.subTest(provider=provider):
                case = unittest.TestCase()
                try:
                    transport.TransportTests.setUp(case)
                    store = LoginStore(case.launcher.runtime.state_root)
                    login = store.login(provider, 'reader')
                    (login.path / 'auth.json').write_text(json.dumps({'access_token': TOKEN}))
                    case.launcher.config = replace(case.launcher.config, login_names=((provider, 'reader'),))
                    a = transport.TransportTests.start(case, provider)
                    if provider == 'claude':
                        # Stage A delivers a whole correlated terminal answer. Test
                        # each encoding once; joining token slices adds no split coverage.
                        answers = list(dict.fromkeys('safe ' + value + ' end' for value in forms(TOKEN)))
                        self.assertEqual(len(answers), len(set(answers)), 'Claude terminal cases must be distinct')
                        self.claude_terminal_answers(case, a, answers)
                        continue
                    def frame(text):
                        return ({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
                                if provider == 'claude' else {'method': 'item/agentMessage/delta',
                                    'params': {'threadId': a.thread_id, 'delta': text}})
                    for value in forms(TOKEN):
                        a.proc.lines.put(json.dumps(frame('safe ' + value + ' end.')))
                        event = a.poll(1)
                        self.assertIsNotNone(event)
                        self.assertNotIn(value, json.dumps(event))
                    for cut in range(1, len(TOKEN)):
                        output = []
                        for piece in (TOKEN[:cut], TOKEN[cut:] + ' end.'):
                            a.proc.lines.put(json.dumps(frame(piece)))
                        output.extend((a.poll(1), a.poll(1)))
                        texts = ''.join(event['message']['content'][0]['text'] for event in output)
                        self.assertNotIn(TOKEN, texts)
                        self.assertIn('[removed]', texts)
                    records = runner_records.Records(Path(case.workspace) / 'recorded', anchor=Path(case.workspace))
                    records.write_handoff(json.dumps(output), {})
                    self.assertNotIn(TOKEN, records.handoffs()[-1]['text'])
                finally:
                    case.doCleanups()

    def test_l1_transport_constructor_failure_is_plain(self):
        from codex_agents.runner_records import UnsafeRecord
        for error in (RecursionError('private'), UnsafeRecord('private'), ValueError('private')):
            with mock.patch.object(self.launcher, 'result_scrubber', side_effect=error):
                try:
                    self.start()
                except OSError as caught:
                    self.assertNotIn('private', str(caught))
                    self.assertIn('Login material', str(caught))
                except Exception as caught:
                    self.fail('setup escaped clean refusal: ' + type(caught).__name__)
                else:
                    self.fail('unsafe setup was accepted')
            self.assertEqual([], self.podman.commands('create'))


@requirements('GL-TEST-1', 'GL-CON-5', why_not_scenario='Production dispatch, registered adapter and real ledger; only engine and process custody are synthetic.')
class DispatchRecordingTests(bridge_fixture.BridgeTestCase):
    def tearDown(self):
        # This fixture uses an in-process ledger only; no service/CLI is started.
        self.ledger.close()
        self.temporary.cleanup()

    def test_h5_production_dispatch_records_claude_result(self):
        self.check_recorded_result()

    def check_recorded_result(self, provider='claude', *, secret=None, text=None,
                              expected=None, extra_frames=(), observed=None):
        from types import SimpleNamespace
        from codex_agents import bridge
        from codex_agents.learning_contracts import canonical_json, keyed_digest
        from tests.test_container_launch_journal import write_intent, deadline_ms
        route, assigned, handle = (self.claude_run() if provider == 'claude'
                                   else bridge_fixture.CodexBridgeTests.codex_run(self))
        answer = bridge_fixture.result()
        expected_result = bridge_fixture.result()
        if text is not None:
            answer['summary'] = text
            expected_result['summary'] = expected
        case = results.ContainedResultsTests()
        self.addCleanup(case.doCleanups)
        results.ContainedResultsTests.setUp(case)
        if secret is not None:
            login = case.store.login(provider, 'reader')
            (login.path / 'auth.json').write_text(json.dumps({'access_token': secret}))
        self.dispatch_parent = Path(case.workspace).parent / 'dispatch'
        self.dispatch_parent.mkdir(mode=0o700)
        self.enterContext(mock.patch.object(bridge, 'WORKSPACE_PARENT', str(self.dispatch_parent)))
        registry = self.ledger._capacity_executions
        registry.container_launch = case.launcher
        original = self.ledger._new_owned_execution
        tickets = []
        def issue(*args):
            token = write_intent(case.launcher)
            case.journal.admitted(token, args[2], deadline_ms())
            entry = case.journal.container_entry(args[2])
            case.launcher.admit_dispatch(entry['run_handle'], provider)
            ticket = original(*args)
            tickets.append(ticket)
            return ticket
        def create(entry, argv, options):
            read, write = os.pipe()
            frames = ([bridge_fixture.init_frame(model=route['model']), *extra_frames,
                       bridge_fixture.result_frame(json.dumps(answer))] if provider == 'claude' else
                      [*extra_frames, {'type': 'item.completed', 'item': {'id': 'final',
                       'type': 'agent_message', 'text': json.dumps(answer)}}])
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
        def get_tree(ticket, process):
            tree.run_tag = registry._entry(ticket).tree.run_tag
            return tree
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
                mock.patch.object(self.ledger, 'record_dispatch_result',
                                  wraps=self.ledger.record_dispatch_result) as recorded, \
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
        self.assertEqual(expected_result, output['result'], output)
        recorded.assert_called_once()
        self.assertEqual(expected_result, recorded.call_args.kwargs['result'])
        self.assertTrue(case.podman.commands('create'))
        with self.ledger.repository(self.project_id) as repository:
            records = repository.records('dispatch_result')
        self.assertEqual(1, len(records), 'production dispatch did not persist its result')
        self.assertEqual(output['bridge_report']['bridge_run_id'], records[0]['bridge_run_id'])
        self.assertEqual(keyed_digest(self.state.digest_key(), canonical_json(expected_result)),
                         records[0]['result_digest'])
        kept = output['bridge_report']['raw_answer']
        self.assertTrue(kept['kept'])
        files = list((self.state.artifacts / self.project_id).glob('child_answer_*.json'))
        self.assertEqual(1, len(files))
        path = files[0]
        self.assertEqual(expected_result, json.loads(path.read_text()))
