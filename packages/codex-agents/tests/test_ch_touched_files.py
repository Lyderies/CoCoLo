"""CH-U1 (decision 697): which files each agent changed, from the agent's own actions, handled purely as text.

Claude Write/Edit/MultiEdit/NotebookEdit tool calls and Codex file_change items (fixtures recorded from codex-cli
0.169.0) become a bounded per-agent list in records/changes.json (format 2). No file, git or link is ever opened.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401
from codex_agents.adapters.codex_runner import CodexTransport
from codex_agents.runner_core_records import CoreRecords, touched_path
from test_framework import requirements

FIXTURES = Path(__file__).parent / 'fixtures' / 'changes'
ROOT = '/proj'
NOTE = 'Line-by-line'


def use(tid, name, **inp):
    return {'type': 'assistant', 'parent_tool_use_id': None,
            'message': {'content': [{'type': 'tool_use', 'id': tid, 'name': name, 'input': inp}]}}


def result(tid, parent=None, **extra):
    return {'type': 'user', 'parent_tool_use_id': parent,
            'message': {'content': [dict({'type': 'tool_result', 'tool_use_id': tid}, **extra)]}}


class Base(unittest.TestCase):
    __why_not_scenario__ = 'Records are written from events fed directly; no runner process or provider session is needed.'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = [100]
        self.core = CoreRecords(Path(self.tmp.name) / 'core', clock=lambda: self.now[0])

    def feed(self, *events):
        for ev in events:
            self.core.observe_changes(ev, Path(ROOT))

    def read(self):
        self.core.sync_changes(Path(ROOT))
        return json.loads((self.core.dir / 'changes.json').read_text())

    def agent(self, unit='orchestrator'):
        for a in self.read()['agents']:
            if a['unit_id'] == unit:
                return a
        self.fail('no agent %s in %s' % (unit, self.read()))

    def files(self, unit='orchestrator'):
        return [(f['path'], f['kind']) for f in self.agent(unit)['files']]


class TouchedPathTests(Base):
    @requirements('CH-6')
    def test_the_path_table(self):
        ok = lambda p: ('ok', p)  # noqa: E731
        table = [
            ('/proj/a.txt', ok('a.txt')), ('a.txt', ok('a.txt')), ('./a/./b.txt', ok('a/b.txt')),
            ('/proj//a//b', ok('a/b')), ('/proj/Ünï.txt', ok('Ünï.txt')),
            ('/proj/a/../b', ('unreadable', None)), ('~/x', ('unreadable', None)), ('/proj/~x', ok('~x')),
            ('/proj/a\x00b', ('unreadable', None)), ('/proj/a‮b', ('unreadable', None)),
            ('/proj/a b', ('unreadable', None)), ('/proj/a b', ('unreadable', None)),
            ('/proj/a\ud800b', ('unreadable', None)), ('/proj/a\x1fb', ('unreadable', None)),
            ('/proj/' + 'a' * 1025, ('unreadable', None)), ('', ('unreadable', None)),
            (None, ('unreadable', None)), (7, ('unreadable', None)), (b'/proj/a', ('unreadable', None)),
            ('/proj-evil/x', ('outside', None)), ('/PROJ/a', ('outside', None)), ('/proj', ('outside', None)),
            ('/proj/', ('outside', None)), ('.', ('outside', None)), ('/etc/passwd', ('outside', None)),
            ('/proj/é.txt', ok('é.txt')),
        ]
        for raw, want in table:
            self.assertEqual(want, touched_path(raw, ROOT, ROOT), repr(raw))
        self.assertEqual(('ok', 'x/y'), touched_path('y', ROOT, '/proj/x'))
        self.assertEqual(('outside', None), touched_path('y', ROOT, '/elsewhere'))
        self.assertEqual(('ok', 'a' * 1000), touched_path('/proj/' + 'a' * 1000, ROOT, ROOT))

    @requirements('CH-6')
    def test_no_file_git_or_link_is_touched(self):
        def trip(*_a, **_k):
            raise AssertionError('the path rule touched the filesystem or a process')
        names = ['stat', 'lstat', 'open', 'readlink', 'listdir', 'scandir']
        with mock.patch.multiple(os, **{n: trip for n in names}), \
                mock.patch.object(os.path, 'realpath', trip), mock.patch.object(os.path, 'exists', trip), \
                mock.patch.object(subprocess, 'Popen', trip), mock.patch.object(subprocess, 'run', trip):
            self.assertEqual(('ok', 'a/b'), touched_path('/proj/a/b', ROOT, ROOT))
            self.assertEqual(('outside', None), touched_path('/etc/x', ROOT, ROOT))
            self.assertEqual(('unreadable', None), touched_path('../x', ROOT, ROOT))
            self.feed(use('t1', 'Write', file_path='/proj/z'), result('t1'))


class ClaudeTests(Base):
    @requirements('CH-1')
    def test_exact_tool_names_and_a_successful_result_list_the_file(self):
        self.feed(use('a', 'Write', file_path='/proj/w.txt'), use('b', 'Edit', file_path='/proj/e.txt'),
                  use('c', 'MultiEdit', file_path='/proj/m.txt'),
                  use('d', 'NotebookEdit', notebook_path='/proj/n.ipynb'),
                  use('e', 'WriteX', file_path='/proj/x1'), use('f', 'xEdit', file_path='/proj/x2'),
                  use('g', 'Read', file_path='/proj/x3'), use('h', 'Edit', path='/proj/x4', other='/proj/x5'))
        self.feed(*[result(i) for i in 'abcdefgh'])
        self.assertEqual([('w.txt', 'written'), ('e.txt', 'edited'), ('m.txt', 'edited'), ('n.ipynb', 'edited')],
                         self.files())
        self.assertEqual(1, self.agent()['unreadable'])        # only the Edit that named no file_path

    @requirements('CH-1')
    def test_error_replayed_and_other_unit_results_do_not_list(self):
        self.feed(use('a', 'Write', file_path='/proj/bad'), use('b', 'Write', file_path='/proj/once'),
                  use('c', 'Write', file_path='/proj/other'))
        self.feed(result('a', is_error=True), result('b'), result('b'), result('c', parent='another-unit'))
        self.assertEqual([('once', 'written')], self.files())
        self.feed(use('b', 'Write', file_path='/proj/replayed'), result('b'))     # a replayed tool id is ignored
        self.assertEqual([('once', 'written')], self.files())

    @requirements('CH-1')
    def test_the_unit_is_the_frames_parent_tool_use_id(self):
        ev = use('a', 'Edit', file_path='/proj/child.txt')
        ev['parent_tool_use_id'] = 'toolu_child'
        self.feed(ev, result('a', parent='toolu_child'))
        self.assertEqual([('child.txt', 'edited')], self.files('toolu_child'))

    @requirements('CH-3')
    def test_malformed_events_are_dropped_and_counted_once_each(self):
        self.feed(use('a', 'Write', file_path=['/proj/x']), result('a'))
        self.feed({'type': 'assistant', 'message': {'content': 'nonsense'}}, {'type': 'user', 'message': 7},
                  {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': 5, 'name': 'Write',
                                                                   'input': {'file_path': '/proj/y'}}]}})
        self.feed(use('b', 'Write', file_path='/proj/ok'), result('b', is_error='yes'))
        a = self.agent()
        self.assertEqual([], a['files'])
        self.assertEqual(4, a['unreadable'])   # list path, non-list content, non-text id, odd is_error
        self.assertNotIn('/proj/x', json.dumps(self.read()))

    @requirements('CH-4')
    def test_bash_is_counted_never_named(self):
        self.feed(use('a', 'Bash', command='rm -rf secret-name'), use('b', 'Bash', command='ls'),
                  result('a'), result('b'), result('b'))
        a = self.agent()
        self.assertEqual(2, a['commands'])
        self.assertNotIn('secret-name', json.dumps(self.read()))

    @requirements('CH-6')
    def test_outside_and_unreadable_paths_are_counted_never_named(self):
        self.feed(use('a', 'Write', file_path='/etc/passwd'), use('b', 'Write', file_path='/proj/a/../../x'),
                  use('c', 'Write', file_path='/proj/ok'))
        self.feed(result('a'), result('b'), result('c'))
        a = self.agent()
        self.assertEqual((1, 1, [('ok', 'written')]), (a['outside'], a['unreadable'], self.files()))
        text = json.dumps(self.read())
        self.assertNotIn('passwd', text)
        self.assertNotIn('..', text)


class CodexTests(Base):
    def lines(self, name):
        return [json.loads(x) for x in (FIXTURES / name).read_text().splitlines()]

    def transport(self):
        t = CodexTransport({})
        self.addCleanup(lambda: None)
        return t

    def observe(self, transport, name):
        for ev in self.lines(name):
            if ev.get('type') == 'item.completed':
                transport._observe_item(ev['item'])
        out = []
        while not transport.events.empty():
            out.append(transport.events.get())
        return out

    @requirements('CH-2')
    def test_the_recorded_file_change_item_lists_added_edited_and_deleted(self):
        events = self.observe(self.transport(), 'codex-0.169.0-add-update-delete.jsonl')
        self.assertEqual([{'type': 'files_changed', 'changes': [
            {'path': '/proj/del.txt', 'kind': 'delete'}, {'path': '/proj/new.txt', 'kind': 'add'},
            {'path': '/proj/upd.txt', 'kind': 'update'}]}], events)
        self.feed(*events)
        self.assertEqual([('del.txt', 'deleted'), ('new.txt', 'added'), ('upd.txt', 'edited')], self.files())

    @requirements('CH-2', 'CH-4')
    def test_a_recorded_move_and_commands(self):
        events = self.observe(self.transport(), 'codex-0.169.0-move-and-commands.jsonl')
        self.assertEqual(['command_observed', 'files_changed', 'command_observed'], [e['type'] for e in events])
        self.assertNotIn('echo hello', json.dumps(events))
        self.feed(*events)
        self.assertEqual([('mv.txt', 'edited')], self.files())
        self.assertEqual(2, self.agent()['commands'])

    @requirements('CH-2')
    def test_a_repeated_item_id_and_a_failed_status_are_not_listed_twice(self):
        t = self.transport()
        item = {'id': 'i1', 'type': 'file_change', 'status': 'completed',
                'changes': [{'path': '/proj/a', 'kind': 'add'}]}
        t._observe_item(item)
        t._observe_item(dict(item))
        t._observe_item(dict(item, id='i2', status='failed'))
        t._observe_item({'id': 'c1', 'type': 'command_execution', 'status': 'completed', 'command': 'x'})
        t._observe_item({'id': 'c1', 'type': 'command_execution', 'status': 'completed', 'command': 'x'})
        events = []
        while not t.events.empty():
            events.append(t.events.get()['type'])
        self.assertEqual(['files_changed', 'command_observed'], events)

    @requirements('CH-3')
    def test_unknown_kinds_shapes_and_more_than_64_changes(self):
        self.feed({'type': 'files_changed', 'changes': [
            {'path': '/proj/ok', 'kind': 'add'}, {'path': '/proj/b', 'kind': 'rename'}, {'path': 5, 'kind': 'add'},
            'text', {'path': '/proj/c', 'kind': {'type': 'update', 'move_path': '/proj/d'}},
            {'path': '/outside/x', 'kind': 'add'}]})
        a = self.agent()
        self.assertEqual(([('ok', 'added')], 4, 1), (self.files(), a['unreadable'], a['outside']))
        self.feed({'type': 'files_changed', 'changes': 'nonsense'})
        self.feed({'type': 'files_changed', 'changes': [{'path': '/proj/f%d' % i, 'kind': 'add'} for i in range(70)]})
        a = self.agent()
        self.assertEqual(65, len(a['files']))        # ok + 64 of the 70
        self.assertEqual(4 + 1 + 1, a['unreadable'])

    @requirements('CH-7', 'CH-3')
    def test_the_transport_copies_at_most_64_bounded_rows_before_queueing(self):
        t = self.transport()
        t._observe_item({'id': 'big', 'type': 'file_change', 'status': 'completed',
                         'changes': [{'path': '/proj/f%d' % i, 'kind': 'add', 'extra': 'x' * 5000} for i in range(5000)]})
        ev = t.events.get_nowait()
        self.assertEqual(64, len(ev['changes']))
        self.assertTrue(all(set(r) == {'path', 'kind'} for r in ev['changes']))
        t._observe_item({'id': 'long', 'type': 'file_change', 'status': 'completed',
                         'changes': [{'path': '/proj/' + 'a' * 5000, 'kind': 'add'}]})
        self.assertEqual([], t.events.get_nowait()['changes'])
        t._flush_unread()
        self.assertEqual(2, t.events.get_nowait()['count'])

    @requirements('CH-3')
    def test_unknown_statuses_and_surrogate_ids_are_counted_not_claimed(self):
        t = self.transport()
        t._observe_item({'id': 'a', 'type': 'file_change', 'status': 'weird', 'changes': [{'path': '/proj/a', 'kind': 'add'}]})
        t._observe_item({'id': 'b', 'type': 'command_execution', 'status': 'weird'})
        t._observe_item({'id': 'c\ud800', 'type': 'command_execution', 'status': 'completed'})
        t._observe_item({'id': 'd', 'type': 'file_change', 'status': 'failed', 'changes': [{'path': '/proj/a', 'kind': 'add'}]})
        self.assertTrue(t.events.empty())
        t._flush_unread()
        self.assertEqual(3, t.events.get_nowait()['count'])

    @requirements('CH-11')
    def test_the_transports_replay_state_stops_at_its_bound_and_reports_incomplete(self):
        t = self.transport()
        for i in range(t.OBSERVED_MAX + 5):
            t._observe_item({'id': 'i%d' % i, 'type': 'command_execution', 'status': 'completed'})
        kinds = []
        while not t.events.empty():
            kinds.append(t.events.get()['type'])
        self.assertEqual(t.OBSERVED_MAX, kinds.count('command_observed'))
        self.assertEqual(0, kinds.count('changes_unreadable'))     # coalesced: one event per turn, not per item
        t._flush_unread()
        self.assertEqual({'type': 'changes_unreadable', 'count': 5}, t.events.get_nowait())
        self.assertTrue(t.events.empty())


class ReviewFixTests(Base):
    @requirements('CH-1', 'CH-3')
    def test_non_string_tool_names_never_crash_and_are_counted(self):
        for name in ([], {}, 5, None):
            self.feed(use('n', name, file_path='/proj/x'))
        self.core.observe_changes({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': 1, 'name': []}]}}, ROOT)
        self.core.observe_changes(object(), ROOT)            # even a non-event cannot stop the runner
        self.assertEqual(([], 5), (self.agent()['files'], self.agent()['unreadable']))   # 4 names and 1 id

    @requirements('CH-1', 'CH-11')
    def test_a_new_session_retires_the_old_scope_and_reuses_ids(self):
        self.core.observe_changes(use('a', 'Write', file_path='/proj/old'), ROOT, 1)
        self.core.observe_changes(result('a'), ROOT, 2)              # the result belongs to a later session
        self.assertEqual(([], 1), (self.agent()['files'], self.agent()['unreadable']))
        self.core.observe_changes(use('a', 'Write', file_path='/proj/new'), ROOT, 2)
        self.core.observe_changes(result('a'), ROOT, 2)              # the same id, legitimately reused
        self.assertEqual([('new', 'written')], self.files())

    @requirements('CH-7')
    def test_one_claude_event_applies_at_most_64_actions(self):
        ev = {'type': 'assistant', 'parent_tool_use_id': None, 'message': {'content': [
            {'type': 'tool_use', 'id': 't%d' % i, 'name': 'Write', 'input': {'file_path': '/proj/f%d' % i}}
            for i in range(70)]}}
        res = {'type': 'user', 'parent_tool_use_id': None, 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 't%d' % i} for i in range(70)]}}
        self.feed(ev, res)
        a = self.agent()
        self.assertEqual((64, 2), (len(a['files']), a['unreadable']))

    @requirements('CH-3')
    def test_is_error_must_be_a_boolean(self):
        self.feed(use('a', 'Write', file_path='/proj/a'), use('b', 'Write', file_path='/proj/b'),
                  result('a', is_error=0), result('b', is_error=False))
        self.assertEqual(([('b', 'written')], 1), (self.files(), self.agent()['unreadable']))


class RoundTwoTests(Base):
    @requirements('CH-3')
    def test_a_present_nonboolean_is_error_including_null_is_unreadable_but_absent_is_fine(self):
        self.feed(use('a', 'Write', file_path='/proj/a'), use('b', 'Write', file_path='/proj/b'),
                  use('c', 'Write', file_path='/proj/c'), result('a', is_error=None), result('b'),
                  result('c', is_error=[]))
        self.assertEqual(([('b', 'written')], 2), (self.files(), self.agent()['unreadable']))

    @requirements('CH-2')
    def test_a_missing_or_null_codex_status_is_counted_never_claimed(self):
        t = CodexTransport({})
        import queue
        t.events = queue.Queue()
        t._closed = False   # __init__ is bypassed; U13's offer() asks whether the session ended before queueing (D1245)
        row = [{'path': '/proj/a', 'kind': 'add'}]
        t._observe_item({'id': 'a', 'type': 'file_change', 'changes': row})
        t._observe_item({'id': 'b', 'type': 'file_change', 'status': None, 'changes': row})
        t._observe_item({'id': 'c', 'type': 'command_execution'})
        self.assertTrue(t.events.empty())
        t._flush_unread()
        self.assertEqual(3, t.events.get_nowait()['count'])


class RunnerRecordsStayCleanTests(unittest.TestCase):
    __why_not_scenario__ = 'The runner object is fed events directly; no session or provider process starts.'

    @requirements('CH-4', 'CH-6')
    def test_no_command_text_or_rejected_path_reaches_any_written_record(self):
        from codex_agents.runner import Runner
        from tests.goal_runner_support import base_policy
        canary, secret_path = 'CANARY-SECRET-TOKEN-9917', '/outside/secret-9917/file.txt'
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / 'project'
            project.mkdir()
            runner = Runner(project, base_policy())
            self.addCleanup(runner.shutdown)
            for ev in (use('b1', 'Bash', command='curl -H "token: %s" x' % canary), result('b1'),
                       use('w1', 'Write', file_path=secret_path), result('w1'),
                       use('w2', 'Write', file_path=str(project / '..' / 'secret-9917')), result('w2'),
                       use('w3', 'Edit', file_path=str(project / 'ok.py')), result('w3'),
                       use('x', [], command=canary)):
                runner.feed(ev)
            runner.core.sync_changes(project)
            blob = ''
            for path in Path(temporary).rglob('*'):
                if path.is_file():
                    blob += path.read_text(errors='replace')
            self.assertNotIn(canary, blob)
            self.assertNotIn('secret-9917', blob)
            self.assertIn('ok.py', blob)
            activity = [json.loads(x) for x in (runner.core.dir / 'activity.jsonl').read_text().splitlines()]
            self.assertIn('Bash', [r['text'] for r in activity if r.get('name') == 'Bash'])


class BoundsTests(Base):
    @requirements('CH-7')
    def test_pending_ids_are_bounded_per_session_oldest_dropped_and_counted(self):
        for i in range(257):
            self.feed(use('t%d' % i, 'Write', file_path='/proj/f%d' % i))
        self.feed(*[result('t%d' % i) for i in range(257)])
        a = self.agent()
        self.assertEqual(256, len(a['files']) + a['more'])
        self.assertEqual(1, a['unreadable'])
        self.assertNotIn(('f0', 'written'), self.files())

    @requirements('CH-7')
    def test_newest_200_files_per_agent_and_16_agents(self):
        for i in range(210):
            self.now[0] += 1
            self.feed(use('t%d' % i, 'Write', file_path='/proj/f%d' % i), result('t%d' % i))
        a = self.agent()
        self.assertEqual((200, 10, 'f209'), (len(a['files']), a['more'], a['files'][-1]['path']))
        for u in range(20):
            self.now[0] += 1
            ev = use('u%d' % u, 'Write', file_path='/proj/g%d' % u)
            ev['parent_tool_use_id'] = 'unit%d' % u
            self.feed(ev, result('u%d' % u, parent='unit%d' % u))
        data = self.read()
        self.assertEqual(16, len(data['agents']))
        self.assertNotIn('orchestrator', [x['unit_id'] for x in data['agents']])     # the oldest agent went first
        self.assertEqual(5, data['dropped_agents']['count'])
        self.assertEqual(200 + 10 + 4, data['dropped_agents']['files'])

    @requirements('CH-7', 'CH-11')
    def test_one_mib_on_the_final_bytes_and_dropped_totals_keep_counts(self):
        for u in range(16):
            for i in range(200):
                self.now[0] += 1
                tid = 'u%d-%d' % (u, i)
                ev = use(tid, 'Write', file_path='/proj/' + 'd/' * 20 + ('x' * 900) + '%d-%d' % (u, i))
                ev['parent_tool_use_id'] = 'unit%d' % u
                self.feed(ev, result(tid, parent='unit%d' % u))
            self.feed(use('b%d' % u, 'Bash', command='ls'))
        self.core.sync_changes(Path(ROOT))
        raw = (self.core.dir / 'changes.json').read_bytes()
        self.assertLessEqual(len(raw), 1 << 20)
        data = json.loads(raw)
        self.assertEqual(2, data['v'])
        total = sum(len(a['files']) + a['more'] for a in data['agents']) + data['dropped_agents']['files']
        self.assertEqual(3200, total)       # evicted files are counted, never lost silently

    @requirements('CH-11')
    def test_dropped_agent_totals_keep_commands_outside_unreadable_and_files(self):
        for u in range(17):
            self.now[0] += 1
            unit = 'unit%d' % u
            for k, (name, tid) in enumerate((('Bash', 'b'), ('Write', 'o'), ('Write', 'u'), ('Write', 'f'))):
                path = {'b': None, 'o': '/etc/x', 'u': '../x', 'f': '/proj/f'}[tid]
                ev = use(tid, name, **({'command': 'ls'} if path is None else {'file_path': path}))
                ev['parent_tool_use_id'] = unit
                self.feed(ev, result(tid, parent=unit))
            self.now[0] += 1
        d = self.read()['dropped_agents']
        self.assertEqual({'count': 1, 'files': 1, 'commands': 1, 'outside': 1, 'unreadable': 1}, {
            k: d[k] for k in ('count', 'files', 'commands', 'outside', 'unreadable')})

    @requirements('CH-11')
    def test_identifier_bytes_and_replay_state_are_bounded(self):
        self.feed(use('x' * 201, 'Write', file_path='/proj/a'), use('a', 'Write', file_path='/proj/b'))
        bad = use('c', 'Write', file_path='/proj/c')
        bad['parent_tool_use_id'] = 'u' * 201
        self.feed(bad)
        self.feed(result('a'))
        a = self.agent()
        self.assertEqual([('b', 'written')], self.files())
        self.assertEqual(2, a['unreadable'])
        limit = self.core.changes.REPLAY_MAX
        for i in range(limit + 3):
            self.feed(use('r%d' % i, 'Write', file_path='/proj/r'), result('r%d' % i))
        a = self.agent()
        self.assertGreaterEqual(a['unreadable'], 5)         # past the bound the scope stops accepting, and says so
        self.assertLessEqual(len(self.core.changes.replay_state()), limit + 1)

    @requirements('CH-7')
    def test_the_record_is_format_2_and_the_diffs_file_stays_empty(self):
        self.feed(use('a', 'Write', file_path='/proj/a'), result('a'))
        data = self.read()
        self.assertEqual({'v', 'agents', 'dropped_agents'}, set(data))
        self.assertEqual({'unit_id', 'files', 'commands', 'outside', 'unreadable', 'more'}, set(data['agents'][0]))
        self.assertEqual({'path', 'kind', 'ts'}, set(data['agents'][0]['files'][0]))
        self.assertEqual('', (self.core.dir / 'diffs.jsonl').read_text())
        self.assertEqual([], [p.name for p in self.core.dir.iterdir() if p.name.startswith('changes.json.')])

    @requirements('CH-7')
    def test_a_stored_format_1_record_is_replaced_at_first_sync(self):
        self.core.dir.mkdir(parents=True)
        (self.core.dir / 'changes.json').write_text(json.dumps({'worktrees': 'unknown', 'reason': 'x'}))
        self.assertEqual({'v': 2, 'agents': [], 'dropped_agents': {
            'count': 0, 'files': 0, 'commands': 0, 'outside': 0, 'unreadable': 0}}, self.read())


class RunnerFeedTests(unittest.TestCase):
    __why_not_scenario__ = 'The runner object is fed events directly; no session or provider process starts.'

    @requirements('CH-1', 'CH-2', 'CH-4')
    def test_the_runner_routes_claude_and_codex_events_into_the_record(self):
        from codex_agents.runner import Runner
        from tests.goal_runner_support import base_policy
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / 'project'
            project.mkdir()
            runner = Runner(project, base_policy())
            self.addCleanup(runner.shutdown)
            for ev in (use('t1', 'Write', file_path=str(project / 'a.py')), result('t1'),
                       use('t2', 'Bash', command='make'), {'type': 'command_observed'},
                       {'type': 'files_changed', 'changes': [{'path': str(project / 'b.py'), 'kind': 'add'}]}):
                runner.feed(ev)
            runner.core.sync_changes(project)
            data = json.loads((runner.core.dir / 'changes.json').read_text())
            self.assertEqual([('a.py', 'written'), ('b.py', 'added')],
                             [(f['path'], f['kind']) for f in data['agents'][0]['files']])
            self.assertEqual(2, data['agents'][0]['commands'])


if __name__ == '__main__':
    unittest.main()
