"""G1 record-only proofs, independent of the future engine and core API."""
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.goal_support import FakeClock, step


class GoalRecordsTests(unittest.TestCase):
    __why_not_scenario__ = 'Record faults and fake-clock cap boundaries require no sessions or sockets.'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.mod = importlib.import_module('codex_agents.orch_goal')
        self.clock = FakeClock()
        self.store = self.mod.GoalStore(self.root / 'records/goal', self.clock)

    @requirements('S9-HM4-4', why_not_scenario='Real goal record files on disk read by the store; no process or socket is used.')
    def test_deeply_nested_goal_records_are_malformed_input_not_a_crash(self):
        # S9-HM4-4 (P6 fourth full run): deep nesting in a JSON Lines or JSON goal file is refused like any malformed
        # record (ValueError), in the fast one-call read and the per-line read alike; RecursionError never escapes.
        self.store.create('Ship', [step('One')], origin='owner')
        deep = '[' * 300000 + ']' * 300000
        for name, text in (('log.jsonl', '{"ts":1,"text":"ok"}\n' + deep + '\n'), ('log.jsonl', deep + '\n'),
                           ('goal.json', deep + '\n')):
            with self.subTest(name=name, lines=text.count('\n')):
                path = self.store.root / name
                kept = path.read_text()
                path.write_text(text)
                try:
                    with self.assertRaises(ValueError) as refused:
                        self.store.load()
                    self.assertNotIsInstance(refused.exception, RecursionError)
                finally:
                    path.write_text(kept)
        self.assertEqual('Ship', self.store.load()['goal']['text'])

    @requirements('GL-19.G1', why_not_scenario='Real goal record files on disk read by the store; no process or socket is used.')
    def test_a_json_value_spanning_lines_is_a_malformed_record_as_before(self):
        # Decision 686: a speed-up never changes what the store accepts. Each JSON Lines line is one record, parsed on
        # its own (780adfd2): a value spanning lines is malformed, even where the lines joined would parse.
        self.store.create('Ship', [step('One')], origin='owner')
        path = self.store.root / 'log.jsonl'
        kept = path.read_text()
        path.write_text('{"ts":1,"text":[1\n2]}\n{"ts":2,"text":"b"},{"ts":3,"text":"c"}\n')
        try:
            with self.assertRaises(ValueError):
                self.store.load()
            with self.assertRaises(ValueError):
                self.store.log('more')
            self.assertEqual('{"ts":1,"text":[1\n2]}\n{"ts":2,"text":"b"},{"ts":3,"text":"c"}\n', path.read_text())
        finally:
            path.write_text(kept)
        self.assertEqual('Ship', self.store.load()['goal']['text'])

    @requirements('GL-19.G1', why_not_scenario='Real goal record files on disk written by the store; no process or socket is used.')
    def test_a_non_list_iterable_record_is_written_as_before_and_nothing_fails_after_the_journal(self):
        # Decision 689: every value 780adfd2 accepted is written identically. A dict assigned as a JSON Lines record
        # was written as its keys, one per line; the speed-up must neither refuse it nor fail after the journal.
        self.store.create('Ship', [step('One')], origin='owner')
        self.store.log('seed')
        with self.store.transaction() as data:
            data['log'] = {'a': 1}
        self.assertEqual('"a"\n', (self.store.root / 'log.jsonl').read_text())
        self.assertFalse((self.store.root / 'transaction.json').exists())
        with self.store.transaction() as data:
            data['log'] = {}
        self.assertEqual('', (self.store.root / 'log.jsonl').read_text())

    @requirements('S36B-MED1', 'GL-19.G1')
    def test_moving_clock_failure_history_has_a_window_and_a_bin_cap(self):
        self.store.create('Ship', [step('One')], origin='owner')
        for _ in range(1500):
            self.store.record_failure('silent_refusal', step='S-1')
            self.clock.advance(1)
        rec = self.store.load()['failures']['silent_refusal']
        self.assertEqual(1500, rec['count'])
        self.assertLessEqual(len(rec['seen']), 100)
        self.assertLess((self.store.root / 'failures.json').stat().st_size, 8192)
        self.assertEqual('running', self.store.load()['goal']['state'])
        self.clock.advance(14 * 86400 + 1)
        self.store.record_failure('silent_refusal')
        self.assertEqual(1, self.store.load()['failures']['silent_refusal']['count'])

    @requirements('S36B-MED2', 'GL-19.G1')
    def test_every_transaction_cap_pauses_and_preserves_the_previous_records(self):
        cases = {
            'too_many_steps': lambda d: d['steps'].extend([dict(d['steps'][0])] * 40),
            'too_many_checks': lambda d: d['goal']['checks'].extend([dict(d['goal']['checks'][0])] * 40),
            'step_checks': lambda d: d['steps'][0]['checks'].extend(['C-1'] * 10),
            'too_many_blocks': lambda d: d['steps'][0]['blocks'].extend([{}] * 6),
            'evidence_cap': lambda d: d['evidence'].extend([{}] * 401),
            'decision_cap': lambda d: d['decisions'].extend([{}] * 201),
            'too_many_open_questions': lambda d: d['questions'].extend([{}] * 11),
            'unit_cap': lambda d: d['units'].extend([{'state': 'running'}] * 201),
            'ceiling_over_6': lambda d: d['goal'].update(ceiling=7),
            'record_bytes_cap': lambda d: d['goal'].update(text='x' * 5000),
        }
        for name, mutate in cases.items():
            with self.subTest(cap=name):
                store = self.mod.GoalStore(self.root / name, self.clock)
                store.create('Ship', [step('One')], origin='owner')
                before = store.load()
                with mock.patch.object(self.mod, 'STORE_BYTES_MAX', 4096):
                    with self.assertRaises(self.mod.GoalRefused) as cm:
                        with store.transaction() as data:
                            mutate(data)
                self.assertEqual('too_many_checks' if name == 'step_checks' else name, cm.exception.code)
                after = store.load()
                self.assertEqual('paused', after['goal']['state'])
                self.assertIn(' ', after['goal']['pause_reason'])
                before['goal'].update(state='paused', pause_reason=after['goal']['pause_reason'])
                self.assertEqual(before, after)

    @requirements('S36B-MED2', 'GL-19.G1')
    def test_public_cap_write_paths_pause_without_losing_existing_records(self):
        for path in ('add_block', 'add_evidence', 'answer', 'update', 'import_markdown'):
            with self.subTest(path=path):
                store = self.mod.GoalStore(self.root / path, self.clock, caps={'blocks': 1, 'evidence': 1, 'decisions': 1})
                store.create('Ship', [step('One')], origin='owner')
                if path == 'add_block':
                    store.add_block('S-1', 'external', 'first')
                    def action():
                        store.add_block('S-1', 'external', 'overflow')
                elif path == 'add_evidence':
                    store.add_evidence('C-1', 'test_green', 'first')
                    def action():
                        store.add_evidence('C-1', 'test_green', 'overflow')
                elif path == 'answer':
                    with store.transaction() as data:
                        data['decisions'] = [{'id': 'Q-1', 'answer': 'yes'}]
                        data['questions'] = [{'id': 'Q-2', 'text': 'Proceed?'}]
                    def action():
                        store.answer('Q-2', 'yes')
                elif path == 'update':
                    def action():
                        store.update({'text': 'x' * 4000})
                else:
                    store.finish('stopped')
                    def action():
                        store.import_markdown('## Goal\n' + 'x' * 4000 + '\n## Steps\n| 1 | One | TODO | check |')
                before = store.load()
                with mock.patch.object(self.mod, 'STORE_BYTES_MAX', 4096):
                    with self.assertRaises(self.mod.GoalRefused):
                        action()
                after = store.load()
                if path == 'import_markdown':
                    self.assertEqual(before, after)
                else:
                    self.assertEqual('paused', after['goal']['state'])
                    self.assertIn(' ', after['goal']['pause_reason'])
                    before['goal'].update(state='paused', pause_reason=after['goal']['pause_reason'])
                    self.assertEqual(before, after)

    @requirements('S36B-LOW1')
    def test_done_refuses_empty_unknown_or_unevidenced_checks(self):
        for checks, code in (([], 'no_checks'), (['C-missing'], 'check_not_found'), (['C-1'], 'no_evidence')):
            with self.subTest(checks=checks):
                store = self.mod.GoalStore(self.root / code, self.clock)
                store.create('Ship', [step('One')], origin='owner')
                with store.transaction() as data:
                    data['steps'][0]['checks'] = checks
                with self.assertRaises(self.mod.GoalRefused) as cm:
                    store.set_step_state('S-1', 'DONE')
                self.assertEqual(code, cm.exception.code)
                self.assertEqual('TODO', store.load()['steps'][0]['state'])
        self.store.create('Ship', [step('One')], origin='owner')
        self.store.add_evidence('C-1', 'test_green', 'proof')
        self.store.set_step_state('S-1', 'DONE')
        self.assertEqual('DONE', self.store.load()['steps'][0]['state'])

    @requirements('S36B-LOW1')
    def test_draft_and_paused_goals_refuse_step_transitions(self):
        for state in ('draft', 'paused'):
            with self.subTest(state=state):
                store = self.mod.GoalStore(self.root / state, self.clock)
                store.create('Ship', [step('One')], origin='owner', draft=True)
                with store.transaction() as data:
                    data['goal']['state'] = state
                with self.assertRaises(self.mod.GoalRefused) as cm:
                    store.set_step_state('S-1', 'RUNNING')
                self.assertEqual('goal_not_running', cm.exception.code)

    @requirements('S36B-LOW2', 'GL-26.G1')
    def test_malformed_and_active_goal_imports_refuse_atomically(self):
        valid = '## Goal\nShip\n## Steps\n| 1 | One | TODO | check |'
        cases = [('invalid_import_status', valid.replace('TODO', 'UNKNOWN')),
                 ('invalid_import', '## Goal\nShip'),
                 ('too_many_steps', '## Steps\n' + '\n'.join('| %d | One | TODO | check |' % i for i in range(1, 42)))]
        for code, text in cases:
            with self.subTest(code=code):
                with self.assertRaises(self.mod.GoalRefused) as cm:
                    self.store.import_markdown(text)
                self.assertEqual(code, cm.exception.code)
                self.assertIsNone(self.store.load()['goal'])
        self.store.create('Existing', [step('One')], origin='owner')
        before = self.store.load()
        with self.assertRaises(self.mod.GoalRefused) as cm:
            self.store.import_markdown(valid)
        self.assertEqual('goal_active', cm.exception.code)
        self.assertEqual(before, self.store.load())

    @requirements('S36B-LOW2', 'GL-26.G1')
    def test_import_unescapes_table_pipes_before_export(self):
        self.store.import_markdown(r'## Steps' + '\n' + r'| 1 | One \| Two | TODO | pass \| record |')
        self.assertEqual('One | Two', self.store.load()['steps'][0]['title'])
        self.assertEqual('pass | record', self.store.load()['goal']['checks'][0]['text'])
        self.assertIn(r'One \| Two', self.store.export().read_text())

    @requirements('S36B-LOW3', 'GL-26.G1')
    def test_file_import_is_bounded_and_refuses_symlinks_and_nonregular_files(self):
        source = self.root.resolve() / 'source.md'
        source.write_text('## Steps\n| 1 | One | TODO | check |')
        link = self.root.resolve() / 'link.md'
        link.symlink_to(source)
        for path in (link, self.root):
            with self.subTest(path=path):
                with self.assertRaises(self.mod.GoalRefused) as cm:
                    self.store.import_file(path)
                self.assertEqual('invalid_import_file', cm.exception.code)
                self.assertIsNone(self.store.load()['goal'])
        source.write_bytes(b'x' * (128 * 1024 + 1))
        with self.assertRaises(self.mod.GoalRefused) as cm:
            self.store.import_file(source)
        self.assertEqual('too_large', cm.exception.code)
        self.assertIsNone(self.store.load()['goal'])
        source.write_text('## Steps\n| 1 | One | TODO | check |')
        self.assertEqual('G-1', self.store.import_file(source))

    @requirements('GL-26.G1')
    def test_import_preserves_17_step_statuses_as_an_inert_draft(self):
        fixture = Path(__file__).parent / 'fixtures/LOOP-0.4.0-run.md'
        gid = self.store.import_markdown(fixture.read_text())
        data = self.store.load()
        self.assertEqual(('G-1', 'draft', None), (gid, data['goal']['state'], data['goal']['approved_by']))
        self.assertEqual(17, len(data['steps']))
        self.assertEqual(['RUNNING', 'DONE'], [s['state'] for s in data['steps'][:2]])
        self.assertEqual(['BLOCKED'] * 3, [data['steps'][i]['state'] for i in (6, 10, 15)])
        self.assertTrue(all(s['checks'] for s in data['steps']))
        self.assertFalse(data['evidence'])
        with self.assertRaises(self.mod.GoalRefused):
            self.store.approve(gid, by='agent')

    @requirements('GL-26.G1')
    def test_export_is_generated_and_tampering_does_not_change_records(self):
        self.store.create('Ship', [step('One')], origin='owner')
        before = self.store.load()
        path = self.store.export()
        self.assertEqual(self.root / 'records/GOAL-G-1.md', path)
        path.write_text('tampered')
        self.store.export()
        self.assertIn('One', path.read_text())
        self.assertNotIn('tampered', path.read_text())
        self.assertEqual(before, self.store.load())

    @requirements('GL-19.G1')
    def test_evidence_cap_pauses_without_dropping_any_evidence(self):
        self.store.create('Ship', [step('One')], origin='owner')
        for i in range(400):
            self.store.add_evidence('C-1', 'test_green', str(i))
        with self.assertRaises(self.mod.GoalRefused) as cm:
            self.store.add_evidence('C-1', 'test_green', 'overflow')
        self.assertEqual('evidence_cap', cm.exception.code)
        data = self.store.load()
        self.assertEqual('paused', data['goal']['state'])
        self.assertEqual([str(i) for i in range(400)], [e['ref'] for e in data['evidence']])

    @requirements('GL-19.G1')
    def test_ended_retention_and_ids_survive_expiry_and_restart(self):
        for i in range(8):
            self.store.create('Ship ' + str(i), [step('One')], origin='owner')
            self.store.finish('stopped')
        ended = self.store.ended()
        self.assertEqual(8, len(ended))
        self.assertEqual(5, sum('steps' in r for r in ended))
        self.assertTrue(all(set(r) <= {'id', 'text', 'state', 'summary'} for r in ended[:3]))
        self.clock.advance(91 * 86400)
        self.store.retain()
        self.assertEqual(5, len(self.store.ended()))
        again = self.mod.GoalStore(self.store.root, self.clock)
        self.assertEqual('G-9', again.create('Next', [step('One')], origin='owner')['id'])

    @requirements('GL-19.G1')
    def test_units_are_compacted_and_have_a_lifetime_bound(self):
        self.store.create('Ship', [step('One')], origin='owner')
        with self.store.transaction() as data:
            data['units'] = [{'id': 'U-' + str(i), 'state': 'done', 'step': 'S-1',
                              'text': 'work', 'extra': {'route': {'provider': 'codex'}}} for i in range(6000)]
        units = self.store.load()['units']
        self.assertLessEqual(sum('extra' in u for u in units), 200)
        self.assertLessEqual(len(units), self.mod.UNIT_ROWS_MAX)
        self.assertEqual(6000, sum(u.get('count', 1) for u in units))

    @requirements('GL-1', 'GL-19.G1')
    def test_backup_restore_upgrade_and_future_version_refusal(self):
        archive = importlib.import_module('codex_agents.runner_archive')
        self.store.create('Ship', [step('One')], origin='owner')
        self.store.add_evidence('C-1', 'test_green', 'abc')
        archive.backup(self.root / 'records', self.root / 'backup')
        archive.restore(self.root / 'backup', self.root / 'restored')
        restored = self.mod.GoalStore(self.root / 'restored/goal', self.clock)
        self.assertEqual(self.store.load(), restored.load())
        meta = restored.root / 'meta.json'
        meta.write_text('{"schema_version":999}')
        before = meta.read_bytes()
        with self.assertRaises(ValueError):
            restored.upgrade()
        self.assertEqual(before, meta.read_bytes())
        legacy = self.mod.GoalStore(self.root / 'legacy', self.clock)
        legacy.root.mkdir()
        (legacy.root / 'goal.json').write_text(json.dumps(self.store.load()['goal']))
        (legacy.root / 'steps.json').write_text(json.dumps({'steps': self.store.load()['steps']}))
        legacy.upgrade()
        self.assertEqual('G-1', legacy.load()['goal']['id'])
        self.assertTrue(legacy.root.with_name('legacy-before-s36b.json').exists())

    @requirements('GL-1')
    def test_recovery_repairs_all_flat_files_after_interrupted_publication(self):
        self.store.create('Ship', [step('One')], origin='owner')
        real = self.mod.atomic_write
        def interrupt(path, value, **kw):
            if Path(path).name == 'steps.json':
                raise OSError('interrupted projection')
            return real(path, value, **kw)
        with mock.patch.object(self.mod, 'atomic_write', side_effect=interrupt):
            with self.assertRaises(OSError):
                self.store.set_step_state('S-1', 'RUNNING')
        self.store.recover()
        self.assertEqual(self.store.load()['steps'], json.loads((self.store.root / 'steps.json').read_text())['steps'])
        self.assertFalse((self.store.root / 'transaction.json').exists())

    @requirements('GL-19.G1', 'GL-26.G1')
    def test_oversized_input_and_global_check_cap_leave_no_partial_goal(self):
        for action in (lambda: self.store.import_markdown('x' * (128 * 1024 + 1)),
                       lambda: self.store.create('Ship', [step(str(i), *['c'] * 10) for i in range(5)], origin='owner')):
            with self.assertRaises(self.mod.GoalRefused):
                action()
            self.assertIsNone(self.store.load()['goal'])

    @requirements('GL-1')
    def test_legacy_upgrade_continues_ids_and_restore_rejects_future_goals(self):
        archive = importlib.import_module('codex_agents.runner_archive')
        self.store.create('Ship', [step('One')], origin='owner')
        self.store.add_evidence('C-1', 'test_green', 'original')
        evidence = self.store.root / 'evidence.jsonl'
        row = json.loads(evidence.read_text())
        row['id'] = 'E-31'
        evidence.write_text(json.dumps(row) + '\n')
        (self.store.root / 'meta.json').unlink()
        self.store.upgrade()
        self.assertEqual('E-32', self.store.add_evidence('C-1', 'test_green', 'new'))
        (self.store.root / 'meta.json').write_text('{"schema_version":999}')
        archive.backup(self.root / 'records', self.root / 'future-backup')
        with self.assertRaises(ValueError):
            archive.restore(self.root / 'future-backup', self.root / 'future-restore')
        self.assertFalse((self.root / 'future-restore').exists())

    @requirements('GL-1')
    def test_readers_and_writers_share_a_lock_and_never_read_partial_projections(self):
        from concurrent.futures import ThreadPoolExecutor
        self.store.create('Ship', [step('One')], origin='owner')
        def write(i):
            self.mod.GoalStore(self.store.root, self.clock).add_evidence('C-1', 'test_green', str(i))
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(write, range(20)))
        data = self.store.load()
        self.assertEqual(20, len(data['evidence']))
        self.assertEqual(20, len({e['id'] for e in data['evidence']}))
        with mock.patch.object(self.mod, 'locked', wraps=self.mod.locked) as lock:
            self.store.load()
        self.assertEqual(1, lock.call_count)

    @requirements('GL-19.G1')
    def test_decision_cap_keeps_the_question_and_all_prior_answers(self):
        self.store.create('Ship', [step('One')], origin='owner')
        with self.store.transaction() as data:
            data['decisions'] = [{'id': 'Q-' + str(i), 'answer': 'yes'} for i in range(200)]
            data['questions'] = [{'id': 'Q-201', 'text': 'Proceed?', 'step': 'S-1'}]
        with self.assertRaises(self.mod.GoalRefused) as cm:
            self.store.answer('Q-201', 'yes')
        self.assertEqual('decision_cap', cm.exception.code)
        data = self.store.load()
        self.assertEqual('paused', data['goal']['state'])
        self.assertEqual(200, len(data['decisions']))
        self.assertEqual('Q-201', data['questions'][0]['id'])

    @requirements('GL-19.G1')
    def test_byte_cap_pauses_the_previous_state_and_oversized_reads_refuse(self):
        self.store.create('Ship', [step('One')], origin='owner')
        with mock.patch.object(self.mod, 'STORE_BYTES_MAX', 4096):
            with self.assertRaises(self.mod.GoalRefused) as cm:
                with self.store.transaction() as data:
                    data['goal']['text'] = 'x' * 5000
        self.assertEqual('record_bytes_cap', cm.exception.code)
        self.assertEqual('Ship', self.store.load()['goal']['text'])
        self.assertEqual('paused', self.store.load()['goal']['state'])
        with mock.patch.object(self.mod, 'STORE_BYTES_MAX', 8):
            with self.assertRaises(ValueError):
                self.store.load()

    @requirements('GL-19.G1')
    def test_failure_counts_do_not_saturate_and_expire_at_the_14_day_boundary(self):
        self.store.create('Ship', [step('One')], origin='owner')
        for _ in range(600):
            self.store.record_failure('same')
        self.assertEqual(600, self.store.load()['failures']['same']['count'])
        self.clock.advance(14 * 86400 + 1)
        self.store.record_failure('same')
        self.assertEqual(1, self.store.load()['failures']['same']['count'])

    @requirements('GL-19.G1')
    def test_open_question_cap_refuses_without_dropping_existing_questions(self):
        self.store.create('Ship', [step('One')], origin='owner')
        with self.store.transaction() as data:
            data['questions'] = [{'id': 'Q-' + str(i)} for i in range(10)]
        with self.assertRaises(self.mod.GoalRefused) as cm:
            with self.store.transaction() as data:
                data['questions'].append({'id': 'Q-11'})
        self.assertEqual('too_many_open_questions', cm.exception.code)
        self.assertEqual(10, len(self.store.load()['questions']))

    @requirements('GL-19.G1', 'GL-26.G1')
    def test_generated_exports_expire_with_their_record_summaries(self):
        for i in range(8):
            self.store.create('Ship ' + str(i), [step('One')], origin='owner')
            self.store.export()
            self.store.finish('stopped')
        self.clock.advance(91 * 86400)
        self.store.retain()
        self.assertEqual(5, len(list(self.store.root.parent.glob('GOAL-G-*.md'))))
