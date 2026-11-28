"""TERM-20 settings projection, real records and in-process API only."""
import json
import os
from unittest import mock

from tests.core_api_support import CoreCase
from test_framework import requirements


class SettingsReadTests(CoreCase):
    start_service = False
    __why_not_scenario__ = 'Canonical temporary records through the real in-process dispatcher; no services/tools.'

    def setUp(self):
        super().setUp()
        for target in ('socket.socket', 'subprocess.Popen', 'os.system'):
            guard = mock.patch(target, side_effect=AssertionError('S33h forbids sockets and tools'))
            guard.start()
            self.addCleanup(guard.stop)
        self.service = self.mod.CoreService(self.records, self.socket)
        self.addCleanup(self.service.stop)
        self.reader = self.mod.in_process(self.service, self.mod._mint_token(self.records, 'read'))
        self.addCleanup(self.reader.close)
        self.reader.call('initialize', {'protocol': '1.0'})
        self.goal = self.records / 'goal'
        self.goal.mkdir()

    def save(self, **fields):
        (self.goal / 'goal.json').write_text(json.dumps(fields))

    def settings(self):
        return self.reader.call('settings.get')['settings']

    @requirements('S33H-READ', 'S33H-BOUND')
    def test_real_goal_records_round_trip_read_only_without_extra_fields(self):
        from codex_agents.orch_goal import GoalStore
        GoalStore(self.goal, self.clock).create('Secret goal text', [{'title': 'Ship'}],
                                               ask_list=['install', 'publish', 'design_choice'], ceiling=3)
        before = {p.relative_to(self.records): p.read_bytes() for p in self.records.rglob('*') if p.is_file()}
        self.assertEqual({'owner_ask': ['install', 'publish', 'design_choice'],
                          'limits': {'goal_ceiling': 3, 'reserve_pct': 80, 'health': 'not available yet'}},
                         self.settings())
        after = {p.relative_to(self.records): p.read_bytes() for p in self.records.rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        methods = self.reader.call('schema.get')['methods']
        self.assertEqual('read', methods['settings.get']['scope'])
        self.assertNotIn('settings.set', methods)

    @requirements('S33H-READ')
    def test_empty_and_changed_records_are_not_cached_or_defaulted(self):
        self.save(ask_list=[], ceiling=1, reserve_pct=72)
        self.assertEqual([], self.settings()['owner_ask'])
        self.assertEqual(72, self.settings()['limits']['reserve_pct'])
        self.save(ask_list=['merge'], ceiling=5)
        self.assertEqual(['merge'], self.settings()['owner_ask'])
        self.assertEqual(5, self.settings()['limits']['goal_ceiling'])
        self.assertEqual('unknown', self.settings()['limits']['reserve_pct'])

    @requirements('S33H-BOUND')
    def test_missing_damaged_oversized_and_unsafe_records_are_unknown(self):
        expected = {'owner_ask': 'unknown', 'limits': {
            'goal_ceiling': 'unknown', 'reserve_pct': 'unknown', 'health': 'not available yet'}}
        self.assertEqual(expected, self.settings())
        path = self.goal / 'goal.json'
        for content in ('{', '[]', 'null', ' ' * (self.mod.READ_MAX_BYTES + 1)):
            path.write_text(content)
            self.assertEqual(expected, self.settings())
        path.unlink()
        target = self.records / 'outside.json'
        target.write_text('{"ask_list": ["publish"], "ceiling": 6, "reserve_pct": 80}')
        path.symlink_to(target)
        self.assertEqual(expected, self.settings())
        path.unlink()
        self.goal.rmdir()
        self.goal.symlink_to(self.records, target_is_directory=True)
        self.assertEqual(expected, self.settings())

    @requirements('S33H-BOUND')
    def test_bad_field_shapes_and_sensitive_extras_never_escape(self):
        for value in (True, -1, 0, 7, '6', {}, float('inf')):
            self.save(ceiling=value)
            self.assertEqual('unknown', self.settings()['limits']['goal_ceiling'])
        for value in (True, -1, 101, '80', {}, float('nan')):
            self.save(reserve_pct=value)
            self.assertEqual('unknown', self.settings()['limits']['reserve_pct'])
        for value in ('install', ['install'] * 21, ['x' * 81], [None],
                      ['sk-abcdefghijk'], ['gpt-6.1-sol'], ['sonnet'], ['/private/secret'], ['api_key=hidden']):
            self.save(ask_list=value)
            self.assertEqual('unknown', self.settings()['owner_ask'])
        self.save(ask_list=['install'], ceiling=4, reserve_pct=75,
                  model='gpt-6.1-sol', api_key='hidden', budget_usd=123, text='/private/owner')
        self.assertEqual({'owner_ask': ['install'], 'limits': {
            'goal_ceiling': 4, 'reserve_pct': 75, 'health': 'not available yet'}}, self.settings())

    @requirements('S33H-BOUND')
    def test_deadline_and_closed_parameter_allowlist(self):
        self.save(ask_list=['install'], ceiling=3, reserve_pct=80)
        with self.assertRaises(self.mod.ApiError) as caught:
            self.reader.call('settings.get', {'path': '/private/owner'})
        self.assertEqual('invalid_params', caught.exception.code)
        self.service.method_seconds = .02
        original = self.mod._read_json
        monotonic = [1.0]
        def expired(path, **kwargs):
            result = original(path, **kwargs)
            if path.name == 'goal.json':
                monotonic[0] += 1
            return result
        with (mock.patch.object(self.mod, '_read_json', side_effect=expired),
              mock.patch.object(self.mod.time, 'monotonic', side_effect=lambda: monotonic[0])):
            with self.assertRaises(self.mod.ApiError) as caught:
                self.reader.call('settings.get')
        self.assertEqual('timeout', caught.exception.code)

    @requirements('S33H-BOUND')
    def test_special_record_cannot_block_the_reader(self):
        path = self.goal / 'goal.json'
        os.mkfifo(path)
        original = self.mod._open_nofollow
        def guarded(path, flags, *args, **kwargs):
            if path.name == 'goal.json':
                self.assertTrue(flags & os.O_NONBLOCK, 'a FIFO must never block a settings read')
            return original(path, flags, *args, **kwargs)
        with mock.patch.object(self.mod, '_open_nofollow', side_effect=guarded):
            self.assertEqual('unknown', self.settings()['owner_ask'])
