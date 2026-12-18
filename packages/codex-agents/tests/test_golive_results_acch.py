"""Stage H: equal numeric identities release exactly their recorded charge."""
import json
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs


def frame(field, identity, text):
    if field == 'index':
        value = {'type': 'content_block_delta', 'index': identity, 'delta': {'text': text}}
    elif field == 'message.id':
        value = {'type': 'message', 'message': {'id': identity, 'text': text}}
    elif field == 'item.id':
        value = {'type': 'item.updated', 'item': {'id': identity, 'text': text}}
    else:
        value = {'method': 'item/agentMessage/delta',
                 'params': {'itemId': 'one', field: identity, 'delta': text}}
    # Use precisely the numeric values a child JSON line delivers.
    return json.loads(json.dumps(value))


FIELDS = ('index', 'message.id', 'item.id', 'threadId', 'turnId', 'itemId')
PAIRS = ((1, 1.0), (2**1000, 2.0**1000))


@requirements('GL-CON-5', why_not_scenario='Production feed/finish with child JSON numeric identities and synthetic credentials; no engine.')
class ContextChargeTests(unittest.TestCase):
    def test_h1_equal_numeric_identity_replacement_keeps_exact_charge(self):
        for field in FIELDS:
            for pair in PAIRS:
                for identities in (pair, pair[::-1]):
                    with self.subTest(field=field, identities=identities):
                        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abcdefghijk'})
                        for identity in identities * 3:
                            value = frame(field, identity, 'é')
                            self.assertEqual([value], scrub.feed(value))
                            self.assertEqual(1, len(scrub._left_context))
                            self.assertEqual(2, scrub._left_context_bytes)
                            self.assertEqual(sum(scrub._key_size(key) for key in scrub._left_context),
                                             scrub._left_context_key_bytes,
                                             'replacement must charge the retained key exactly once')
                        self.assertEqual([], scrub.finish())
                        self.assertEqual(0, scrub._left_context_key_bytes)

    def test_h1_equal_numeric_identity_release_never_goes_negative(self):
        for field in FIELDS:
            for pair in PAIRS:
                for identities in (pair, pair[::-1]):
                    with self.subTest(field=field, identities=identities):
                        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abcdefghijk'})
                        for _ in range(3):
                            for identity, text in ((identities[0], 'q'), (identities[1], '!')):
                                value = frame(field, identity, text)
                                self.assertEqual([value], scrub.feed(value))
                                self.assertGreaterEqual(scrub._left_context_key_bytes, 0,
                                                        'equal identity released more bytes than charged')
                            self.assertFalse(scrub._left_context)
                            self.assertEqual(0, scrub._left_context_bytes)
                            self.assertEqual(0, scrub._left_context_key_bytes,
                                             'released context left a phantom budget credit or charge')
                        self.assertEqual([], scrub.finish())

    def test_h1_recorded_sizes_clear_on_finish_and_both_refusal_paths(self):
        for ending in ('finish', 'feed_refusal', 'call_refusal'):
            with self.subTest(ending=ending):
                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abcdefghijk'})
                value = frame('index', 1.0, 'q')
                self.assertEqual([value], scrub.feed(value))
                sizes = getattr(scrub, '_left_context_sizes', {})
                self.assertTrue(sizes, 'context must retain its original charge for release')
                self.assertEqual(scrub._left_context_key_bytes, sum(sizes.values()))
                if ending == 'finish':
                    self.assertEqual([], scrub.finish())
                elif ending == 'feed_refusal':
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub.feed([])
                else:
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub({'id': 'abcdefghijk'})
                self.assertFalse(scrub._left_context)
                self.assertFalse(scrub._left_context_sizes)
                self.assertEqual(0, scrub._left_context_key_bytes)
                self.assertEqual(0, scrub._left_context_bytes)
