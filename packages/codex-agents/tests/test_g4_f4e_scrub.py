"""D1894 activation blockers: fake credentials and deterministic work counters."""
from re import _parser as parser
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs


class ShapeSearch:
    """Execute the parsed shape regex, charging every character read.

    This small backtracking interpreter supports exactly the regex operations
    used by the shape matcher, and rejects unknown operations. Every search is
    checked against the real engine before its real Match is returned. It counts
    executed probes, not a cost inferred from the regex's spelling.
    """
    def __init__(self, pattern):
        self.pattern = pattern
        self.tree = parser.parse(pattern.pattern, pattern.flags)
        self.work = 0

    def char(self, text, index):
        self.work += 1
        return text[index].lower() if 0 <= index < len(text) else ''

    def run(self, ops, text, pos):
        if not ops:
            yield pos
            return
        (op, arg), *rest = ops
        ends = []
        if op is parser.LITERAL:
            if self.char(text, pos) == chr(arg).lower():
                ends = [pos + 1]
        elif op is parser.IN:
            char = self.char(text, pos)
            for kind, value in arg:
                if kind is parser.LITERAL:
                    matches = char == chr(value).lower()
                elif kind is parser.RANGE:
                    matches = bool(char) and chr(value[0]).lower() <= char <= chr(value[1]).lower()
                else:
                    raise AssertionError(('unsupported character class', kind))
                if matches:
                    ends = [pos + 1]
                    break
        elif op is parser.BRANCH:
            for branch in arg[1]:
                ends.extend(self.run(list(branch), text, pos))
        elif op is parser.MAX_REPEAT:
            low, high, body = arg
            # Shape suffix repeats a single character class; avoid recursion
            # proportional to the input, just as the engine's REPEAT_ONE does.
            if len(body) != 1 or body[0][0] is not parser.IN:
                raise AssertionError('unsupported repeat')
            end = pos
            while end - pos < high and list(self.run(list(body), text, end)):
                end += 1
            ends = range(end, pos + low - 1, -1)
        elif op is parser.AT:
            if arg is parser.AT_BOUNDARY:
                left, right = self.char(text, pos - 1), self.char(text, pos)
                def word(c):
                    return bool(c) and (c.isalnum() or c == '_')
                if word(left) != word(right):
                    ends = [pos]
            elif arg is parser.AT_END:
                self.work += 1
                if pos == len(text) or pos == len(text) - 1 and self.char(text, pos) == '\n':
                    ends = [pos]
            else:
                raise AssertionError(('unsupported anchor', arg))
        else:
            raise AssertionError(('unsupported regex operation', op))
        for end in ends:
            yield from self.run(rest, text, end)

    def search(self, text, start=0):
        span = None
        for pos in range(start, len(text) + 1):
            end = next(self.run(list(self.tree), text, pos), None)
            if end is not None:
                span = (pos, end)
                break
        actual = self.pattern.search(text, start)
        if span != (actual.span() if actual else None):
            raise AssertionError(('interpreter disagrees with regex engine', span, actual))
        return actual


class ShapeChars(frozenset):
    def __new__(cls, chars, counter):
        value = super().__new__(cls, chars)
        value.counter = counter
        return value

    def __contains__(self, char):
        self.counter.work += 1
        return super().__contains__(char)


STATE = ('_context_keys', '_state_keys', '_state_families', '_blocked_frames',
         '_auth_whitespace', '_continuation_emitted')


class StateWork:
    """Charge construction, point operations and each iterated nested entry."""
    def __init__(self):
        self.work = 0
        self.constructed = 0

    def charge(self, count=1):
        self.work += count

    def new_set(self, values=()):
        owner = self
        class CountedSet(set):
            _f4e_counter = owner

            def __iter__(self):
                for value in super().__iter__():
                    owner.charge()
                    yield value

            def add(self, value):
                owner.charge()
                return super().add(value)

            def discard(self, value):
                owner.charge()
                return super().discard(value)

            def remove(self, value):
                owner.charge()
                return super().remove(value)

            def __contains__(self, value):
                owner.charge()
                return super().__contains__(value)

            def update(self, *values):
                for entries in values:
                    for entry in entries:
                        self.add(entry)

            def clear(self):
                owner.charge(len(self))
                return super().clear()

        value = CountedSet(values)
        self.constructed += 1 + len(value)
        return value

    def mapping(self):
        owner = self
        class CountedDict(dict):
            def __iter__(self):
                for key in super().__iter__():
                    owner.charge()
                    yield key

            def items(self):
                for key in self:
                    yield key, self[key]

            def keys(self):
                return iter(self)

            def values(self):
                for key in self:
                    yield self[key]

            def __getitem__(self, key):
                owner.charge()
                return super().__getitem__(key)

            def __setitem__(self, key, value):
                owner.charge()
                return super().__setitem__(key, value)

            def __delitem__(self, key):
                owner.charge()
                return super().__delitem__(key)

            def __contains__(self, key):
                owner.charge()
                return super().__contains__(key)

            def get(self, key, default=None):
                owner.charge()
                return super().get(key, default)

            def setdefault(self, key, default=None):
                owner.charge()
                return super().setdefault(key, default)

            def pop(self, key, *default):
                owner.charge()
                return super().pop(key, *default)

            def clear(self):
                owner.charge(len(self))
                return super().clear()

        self.constructed += 1
        return CountedDict()

    @staticmethod
    def shape(mapping):
        # Observation must not inflate the measured production work.
        return len(mapping) + sum(len(value) for value in dict.values(mapping)
                                  if isinstance(value, set))


@requirements('GL-CON-5', why_not_scenario='Real result scrubber with fake environment credentials; deterministic regex and state instrumentation.')
class F4eScrubTests(unittest.TestCase):
    def test_marker_collision_refuses_protected_raw_on_detection(self):
        secret = '[removed]'
        for frame in ({'id': secret}, {secret: 'safe'}, {'usage': {'label': secret}},
                      {'id': [secret]}, {'id': 'before ' + secret + ' after'}):
            for streaming in (False, True):
                with self.subTest(frame=frame, streaming=streaming):
                    scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': secret})
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        (scrub.feed if streaming else scrub)(frame)
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub('safe')
        self.assertEqual(secret, rs.ResultScrubber([], {'ACCESS_TOKEN': secret})({'text': secret})['text'])

    def test_shape_search_has_nonzero_linear_work(self):
        for count in (100, 400):
            counter = ShapeSearch(rs._SHAPE_TAIL)
            value = 'sk-' * count + '!ordinary'
            # Exercise the regex itself on the hostile source as well as its
            # production call. Restoring just the historical regex must fail,
            # even with the newer call site's backward scan still present.
            counter.search(value)
            with mock.patch.object(rs, '_SHAPE_TAIL', counter), mock.patch.object(
                    rs, '_SHAPE_CHARS', ShapeChars(rs._SHAPE_CHARS, counter)):
                scrub = rs.ResultScrubber([], {})
                out = scrub.feed({'text': value}) + scrub.finish()
            self.assertEqual('[removed]!ordinary', ''.join(frame['text'] for frame in out))
            self.assertGreater(counter.work, 0, 'must execute and count real character probes')
            self.assertLess(counter.work, len(value) * 20, 'shape character probes')

    def test_six_active_state_indices_have_bounded_work_and_shape(self):
        for count in (40, 160):
            work = StateWork()
            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'q!q'})
            tracked = {name: work.mapping() for name in STATE}
            for name, mapping in tracked.items():
                self.assertFalse(getattr(scrub, name))
                setattr(scrub, name, mapping)
            output, peaks, touched = [], [], set()
            cumulative = 0
            with mock.patch.object(rs, 'set', work.new_set, create=True):
                for piece in ('q', '!q!', 'Bearer ', 'Z' * 20, '!', 'safe!'):
                    for index in range(count):
                        output += scrub.feed({'method': 'item/outputText/delta',
                                              'params': {'itemId': f'item-{index}', 'delta': piece}})
                        sizes = {name: work.shape(mapping) for name, mapping in tracked.items()}
                        for name, mapping in tracked.items():
                            self.assertIs(mapping, getattr(scrub, name), 'instrumentation must remain attached')
                            for state in dict.values(mapping):
                                if isinstance(state, set):
                                    self.assertIs(work, getattr(state, '_f4e_counter', None),
                                                  'nested state sets must also be instrumented')
                        touched.update(name for name, size in sizes.items() if size)
                        size = sum(sizes.values())
                        cumulative += size
                        peaks.append(size)
                output += scrub.finish()
            self.assertEqual(set(STATE), touched, 'exercise every new state/context structure')
            self.assertGreater(work.work, count)
            self.assertGreater(work.constructed, count, 'include transient set() defaults')
            self.assertLess(work.work + work.constructed, count * 500, 'cumulative operations and construction')
            self.assertLess(max(peaks), count * 20, 'retained shape')
            self.assertLess(cumulative, count * count * 100, 'cumulative retained shape across all frames')
            self.assertTrue(all(not mapping for mapping in tracked.values()), 'finish clears all six indices')
            for index in range(count):
                actual = ''.join(frame['params']['delta'] for frame in output
                                 if frame['params']['itemId'] == f'item-{index}')
                expected = rs.ResultScrubber([], {'ACCESS_TOKEN': 'q!q'})('q!q!Bearer ' + 'Z' * 20 + '!safe!')
                self.assertEqual(expected, actual)
