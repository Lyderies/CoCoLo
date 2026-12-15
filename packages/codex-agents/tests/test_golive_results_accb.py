"""U17f acceptance Stage B: token boundaries and false matches via feed()."""
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs


def delta(text, index=0):
    return {'type': 'content_block_delta', 'index': index, 'delta': {'text': text}}


@requirements('GL-CON-5', why_not_scenario='Production feed/finish with synthetic credentials and provider frames; no engine or persistence.')
class FormsAcceptanceTests(unittest.TestCase):
    def collect(self, scrub, frames):
        output = []
        for frame in frames:
            output.extend(scrub.feed(frame))
        return output + scrub.finish()

    def test_b1_short_right_boundary_waits_for_next_character(self):
        for suffix in ('def', '_suffix', 'é'):
            with self.subTest(suffix=suffix):
                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abc'})
                first = delta('abc')
                self.assertEqual([], scrub.feed(first), 'buffer end is not a token boundary')
                second = delta(suffix + '.')
                self.assertEqual([first, second], scrub.feed(second))
                self.assertEqual([], scrub.finish())

    def test_b1_short_left_boundary_survives_released_frames(self):
        for parts in (('def', 'abc.'), ('def', 'a', 'bc.'), ('_', 'abc.'), ('é', 'abc.'),
                      ('x', 'abcdefgh.'), ('x', 'abcdefgh', 'i.')):
            with self.subTest(parts=parts):
                frames = [delta(part) for part in parts]
                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abc', 'API_KEY': 'abcdefghijk'})
                self.assertEqual(frames, self.collect(scrub, frames), 'lost left whole-token context')

    def test_b1_true_short_tokens_close_at_delimiter_or_boundary(self):
        for parts in (('a', 'bc'), ('abc', ''), ('abc', ' def.'), ('!', 'abc'), ('abc', '!')):
            with self.subTest(parts=parts):
                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abc'})
                output = self.collect(scrub, [delta(part) for part in parts])
                joined = ''.join(frame['delta']['text'] for frame in output)
                self.assertEqual(''.join(parts).replace('abc', '[removed]'), joined)
                self.assertEqual(len(parts), len(output))
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abc'})
        self.assertEqual([], scrub.feed(delta('abc')))
        stop = {'type': 'content_block_stop', 'index': 0}
        self.assertEqual([delta('[removed]'), stop], scrub.feed(stop))
        self.assertEqual([], scrub.finish())

    def test_b1_left_context_isolated_and_reset_at_boundaries(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abc'})
        frames = [delta('x', 0), delta('abc', 1), {'type': 'content_block_stop', 'index': 1},
                  {'type': 'content_block_stop', 'index': 0}, delta('abc', 0),
                  {'type': 'content_block_stop', 'index': 0}]
        expected = [frames[0], delta('[removed]', 1), frames[2], frames[3], delta('[removed]', 0), frames[5]]
        self.assertEqual(expected, self.collect(scrub, frames))

    def test_b2_short_credentials_preserve_protected_fields_and_keys(self):
        scrub = rs.ResultScrubber([], {'HTTPS_PROXY': 'user:password-long@example.test:3128', 'API_KEY': '1'})
        frames = [{'type': 'user', 'message': {'role': 'user', 'content': 'user 1 userland'},
                   'user': 'plain.', '1': 'plain.', 'usage': {'label': '1', 'input_tokens': 1}}]
        expected = [{**frames[0], 'message': {'role': 'user', 'content': '[removed] [removed] userland'}}]
        try:
            output = self.collect(scrub, frames)
        except ValueError:
            self.fail('short remembered value refused protected metadata')
        self.assertEqual(expected, output)

    def test_b2_protected_refusal_threshold_is_eight_characters(self):
        for secret in ('abcdefg', 'abcdefgh', 'abcdefghijklmnop'):
            for frame in ({'type': secret}, {'role': secret}, {secret: 'plain.'}, {'usage': {'label': secret}}):
                with self.subTest(secret=secret, frame=frame):
                    scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
                    if len(secret) >= 8:
                        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                            scrub.feed(frame)
                    else:
                        try:
                            output = self.collect(scrub, [frame])
                        except ValueError:
                            self.fail('seven-character credential refused a protected field/key')
                        self.assertEqual([frame], output)

    def test_b3_bearer_basic_prose_survives_close(self):
        for prose in ('Send a Bearer token.', 'uses HTTP basic auth.', 'Bearer short', 'Basic short',
                      'Bearer ', 'Basic '):
            for cut in range(1, len(prose)):
                with self.subTest(prose=prose, cut=cut):
                    frames = [delta(prose[:cut]), delta(prose[cut:]),
                              {'type': 'content_block_stop', 'index': 0}]
                    self.assertEqual(frames, self.collect(rs.ResultScrubber([], {}), frames))

    def test_b3_real_split_auth_token_redacted_and_punctuation_preserved(self):
        for scheme in ('Bearer', 'Basic'):
            for token in ('Z' * 15, 'Z' * 16, 'Z' * 32, 'Z' * 16 + '.' + 'Q' * 16):
                length = len(token)
                text = scheme + ' ' + token
                for cut in range(1, len(text)):
                    with self.subTest(scheme=scheme, length=length, cut=cut):
                        scrub = rs.ResultScrubber([], {})
                        first = delta(text[:cut])
                        output = scrub.feed(first)
                        if cut < len(scheme) + 1 + 16:
                            self.assertEqual([], output, 'short auth tail released before boundary')
                        output += scrub.feed(delta(text[cut:] + '.')) + scrub.finish()
                        joined = ''.join(frame['delta']['text'] for frame in output)
                        self.assertEqual(text + '.' if length < 16 else '[removed].', joined)
