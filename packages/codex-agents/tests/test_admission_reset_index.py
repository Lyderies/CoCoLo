"""USAGE-RECHECK-3 early-reset proof: the indexed check gives the same admission result as the former scan, cheaply."""
import unittest
from unittest import mock

from hypothesis import given, settings, strategies as st

import tests.support  # noqa: F401 -- the source import path
from codex_agents import admission_metadata as metadata
from codex_agents.learning_contracts import content_digest
from test_framework import requirements

NOW = 10_000_000_000
ACCOUNT = 'a' * 64
FAR = metadata.USAGE_RECHECK_FAR_RESET_MS
PURE = 'Pure classifier checks have no service or persistence effects.'
WEEK = ('seven_day', 10_080)


def reference_reset_early_check(provider, own, reported, now_ms):
    """The former per-call scan over every record, kept verbatim as the test-only reference."""
    def reset_early(record, window):
        key = (window.get("scope"), window.get("window_minutes"))
        if key == (None, None):
            return False
        blocking = {window["resets_at"], reported.get(id(window), window["resets_at"])}
        for later, _ in own:
            if not record["observed_at_ms"] < later["observed_at_ms"] <= now_ms:
                continue
            if window["resets_at"] - later["observed_at_ms"] <= metadata.USAGE_RECHECK_FAR_RESET_MS:
                continue
            for candidate in later["windows"]:
                own_reset = reported.get(id(candidate), candidate["resets_at"])
                if ((candidate.get("scope"), candidate.get("window_minutes")) == key
                        and own_reset is not None and own_reset not in blocking
                        and metadata._headroom_state(provider, {**later, "windows": [candidate]},
                                                     later["observed_at_ms"], unknown_when_unmeasured=True)
                        in {"ample", "constrained"}):
                    return True
        return False
    return reset_early


def window(scope, minutes, used, reset):
    return {'scope': scope, 'window_minutes': minutes, 'used_percent': used, 'resets_at': reset}


def record(at, status, *windows, provider='claude'):
    return {'provider': provider, 'account_fingerprint': ACCOUNT, 'observed_at_ms': at, 'status': status,
            'windows': list(windows)}


def classify(provider, records, now=NOW, use_reference=False):
    headroom = [(r, content_digest(r)) for r in records]
    if use_reference:
        with mock.patch.object(metadata, '_reset_early_check', reference_reset_early_check):
            return metadata.classify_provider_state(provider, ACCOUNT, headroom, [], now)
    return metadata.classify_provider_state(provider, ACCOUNT, headroom, [], now)


SCOPES = st.sampled_from([WEEK, ('five_hour', 300), (None, 300), ('five_hour', None), (None, None)])
TIMES = st.sampled_from([NOW - 5 * FAR, NOW - 2 * FAR, NOW - FAR, NOW - 1, NOW, NOW + 1, NOW + FAR])
RESETS = st.one_of(st.none(), st.sampled_from([NOW - 1, NOW + 1, NOW + FAR, NOW + 2 * FAR, NOW + 3 * FAR,
                                               NOW - FAR, NOW - FAR + 1, NOW - 2 * FAR + FAR + 1]))
USED = st.sampled_from([0, 10, 74.99, 75, 90, 100, None])


@st.composite
def windows(draw):
    scope, minutes = draw(SCOPES)
    return window(scope, minutes, draw(USED), draw(RESETS))


@st.composite
def records(draw):
    status = draw(st.sampled_from(['allowed', 'allowed_warning', 'rejected', None]))
    return record(draw(TIMES), status, *draw(st.lists(windows(), max_size=3)))


class EquivalenceTests(unittest.TestCase):
    def assert_same(self, recs, now=NOW):
        self.assertEqual(classify('claude', recs, now, use_reference=True), classify('claude', recs, now))

    @requirements('USAGE-RECHECK-3', why_not_scenario=PURE)
    @settings(derandomize=True, max_examples=300, deadline=None)
    @given(st.lists(records(), max_size=7))
    def test_generated_record_sets_classify_identically_to_the_former_scan(self, recs):
        self.assert_same(recs)

    @requirements('USAGE-RECHECK-3', why_not_scenario=PURE)
    @settings(derandomize=True, max_examples=200, deadline=None)
    @given(st.lists(records(), max_size=6), st.sampled_from([NOW - FAR, NOW, NOW + FAR]))
    def test_generated_record_sets_classify_identically_at_other_evaluation_times(self, recs, now):
        self.assert_same(recs, now)

    @requirements('USAGE-RECHECK-3', why_not_scenario=PURE)
    def test_edge_cases_classify_identically_and_keep_their_meaning(self):
        old_reset = NOW + 3 * FAR
        cases = {
            'early reset proven': [record(NOW - 3 * FAR, 'rejected', window(*WEEK, 100, old_reset)),
                                   record(NOW - FAR, 'allowed', window(*WEEK, 10, old_reset + 9))],
            'equal timestamps': [record(NOW - FAR, 'rejected', window(*WEEK, 100, old_reset)),
                                 record(NOW - FAR, 'allowed', window(*WEEK, 10, old_reset + 9))],
            'None resets': [record(NOW - 3 * FAR, 'rejected', window(*WEEK, 100, old_reset)),
                            record(NOW - FAR, 'allowed', window(*WEEK, 10, None))],
            'unnamed windows': [record(NOW - 3 * FAR, 'rejected', window(None, None, 100, old_reset)),
                                record(NOW - FAR, 'allowed', window(None, None, 10, old_reset + 9))],
            'reading after now': [record(NOW - 3 * FAR, 'rejected', window(*WEEK, 100, old_reset)),
                                  record(NOW + FAR, 'allowed', window(*WEEK, 10, old_reset + 9))],
            'same reset is not proof': [record(NOW - 3 * FAR, 'rejected', window(*WEEK, 100, old_reset)),
                                        record(NOW - FAR, 'allowed', window(*WEEK, 10, old_reset))],
        }
        clear_at = NOW - 1000
        for boundary in (-1, 0, 1):
            # the old reset is exactly USAGE_RECHECK_FAR_RESET_MS (+/- 1) from the clearing reading
            reset = clear_at + FAR + boundary
            cases[f'far boundary {boundary}'] = [
                record(clear_at - FAR, 'rejected', window(*WEEK, 100, reset)),
                record(clear_at, 'allowed', window(*WEEK, 10, reset + 5 * FAR))]
        for name, recs in cases.items():
            with self.subTest(name):
                self.assert_same(recs)
        self.assertNotEqual('exhausted', classify('claude', cases['early reset proven'])['state'])
        self.assertEqual('exhausted', classify('claude', cases['same reset is not proof'])['state'])
        self.assertEqual('exhausted', classify('claude', cases['far boundary 0'])['state'])
        self.assertNotEqual('exhausted', classify('claude', cases['far boundary 1'])['state'])


class CostTests(unittest.TestCase):
    def evaluations(self, count, impl):
        far = NOW + 30 * FAR
        # Every reading restricts with its own far reset: none proves an early reset, so the former scan
        # rated every later reading for every window (quadratic) before answering "no".
        recs = [record(NOW - 100 * FAR + index * 1000, 'rejected', window(*WEEK, 100, far + index))
                for index in range(count)]
        headroom = [(r, content_digest(r)) for r in recs]
        calls = []
        real = metadata._headroom_state

        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)
        with mock.patch.object(metadata, '_headroom_state', counting), \
                mock.patch.object(metadata, '_reset_early_check', impl):
            result = metadata.classify_provider_state('claude', ACCOUNT, headroom, [], NOW)
        return len(calls), result

    @requirements('USAGE-RECHECK-3', why_not_scenario=PURE)
    def test_the_check_grows_linearly_not_quadratically_and_matches_the_scan(self):
        small_new, small_result = self.evaluations(250, metadata._reset_early_check)
        big_new, _ = self.evaluations(1000, metadata._reset_early_check)
        small_old, small_old_result = self.evaluations(250, reference_reset_early_check)
        self.assertEqual(small_old_result, small_result)
        # 4x the records: linear work is about 4x; the former scan did about 16x.
        self.assertLessEqual(big_new, 5 * small_new)
        self.assertGreater(small_old, 3 * small_new)


if __name__ == '__main__':
    unittest.main()
