"""Runner records are upgradeable, bounded, and recoverable without exports."""
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements


class RunnerRecordsTests(unittest.TestCase):
    __why_not_scenario__ = 'Isolated archive faults and retention boundaries complement the process recovery scenario.'
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.archive = importlib.import_module('codex_agents.runner_archive')

    @requirements('S32-RECORDS')
    def test_backup_restore_and_legacy_upgrade_preserve_pending_intake(self):
        original = self.root / 'old'
        (original / 'records').mkdir(parents=True)
        (original / 'state.json').write_text(json.dumps({'command_offset': 17, 'command_ids': ['C-1'],
            'pending_acks': [{'command_id': 'C-1'}], 'held': ['owner full text']}))
        (original / 'records/state.json').write_text(json.dumps({'step': 'S32', 'decisions': []}))
        backup = self.root / 'backup.json'
        self.archive.backup(original, backup)
        self.archive.upgrade(original)
        state = json.loads((original / 'state.json').read_text())
        self.assertEqual(1, state['runner_schema_version'])
        self.assertEqual(['C-1'], state['commands']['ids']['0'])
        self.assertEqual('C-1', state['commands']['pending'][0]['command_id'])
        restored = self.root / 'restored'
        self.archive.restore(backup, restored)
        self.assertEqual(['owner full text'], json.loads((restored / 'state.json').read_text())['held'])
        self.assertEqual('S32', json.loads((restored / 'records/state.json').read_text())['step'])

    @requirements('S32-RECORDS')
    def test_bad_backup_or_future_version_changes_nothing(self):
        original = self.root / 'old'
        original.mkdir()
        p = original / 'state.json'
        p.write_text('{"runner_schema_version":999}')
        before = p.read_bytes()
        with self.assertRaises(ValueError):
            self.archive.upgrade(original)
        self.assertEqual(before, p.read_bytes())
        backup = self.root / 'bad.json'
        backup.write_text('{"format":"cocolo-runner","version":999,"files":{}}')
        dest = self.root / 'restored'
        with self.assertRaises(ValueError):
            self.archive.restore(backup, dest)
        self.assertFalse(dest.exists())

    @requirements('S32-RECORDS', 'TERM-38')
    def test_interrupted_upgrade_has_backup_and_atomic_original(self):
        original = self.root / 'old'
        original.mkdir()
        p = original / 'state.json'
        p.write_text('{"held":["keep"]}')
        before = p.read_bytes()
        original_write = self.archive.atomic_write
        def fail_upgrade(path, data, **options):
            if Path(path) == p:
                raise OSError('crash after backup')
            return original_write(path, data, **options)
        with mock.patch.object(self.archive, 'atomic_write', side_effect=fail_upgrade):
            with self.assertRaises(OSError):
                self.archive.upgrade(original)
        self.assertEqual(before, p.read_bytes())
        self.assertTrue((original.parent / 'old-before-s32.json').exists())

    @requirements('S32-RECORDS', 'RT-18c')
    def test_handoff_lifetime_cap_and_packet_survive_export_loss(self):
        from codex_agents.runner_records import Records, MAX_HANDOFFS
        rec = Records(self.root / 'records', keep_full=2)
        rec.note_decision('keep owner work')
        for i in range(MAX_HANDOFFS + 3):
            rec.write_handoff('state ' + str(i), {'model': 'routine'})
        rows = rec.handoffs()
        self.assertEqual(MAX_HANDOFFS, len(rows))
        self.assertEqual(2, sum(row['kind'] == 'full' for row in rows))
        (self.root / 'records/handoff.json').unlink()
        self.assertIn('state ' + str(MAX_HANDOFFS + 2), rec.resume_packet())

    @requirements('S32-RECORDS')
    def test_backup_refuses_symlinks_and_live_runner_lock(self):
        import fcntl
        import os
        original = self.root / 'old'
        original.mkdir()
        (original / 'state.json').symlink_to(self.root / 'elsewhere')
        with self.assertRaises(ValueError):
            self.archive.backup(original, self.root / 'backup')
        (original / 'state.json').unlink()
        fd = os.open(original / 'runner.lock', os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaises(BlockingIOError):
            self.archive.backup(original, self.root / 'backup')

    @requirements('S32-RECORDS')
    def test_command_generations_continue_past_cap_without_owner_rotation(self):
        from codex_agents import runner_intake
        path = self.root / 'commands.jsonl'
        path.write_text(''.join(json.dumps({'id': 'C-' + str(i)}) + '\n' for i in range(7)))
        ledger = runner_intake.CommandLedger(path)
        done = []

        def take(line):
            cid = json.loads(line)['id']
            if not ledger.seen(cid):
                done.append(cid)
                ledger.performed(cid, {'command_id': cid})

        with mock.patch.object(runner_intake, 'IDS_MAX', 2):
            for _ in range(5):
                ledger.read(take)
                ledger.pending.clear()  # acknowledgements have been durably published
                ledger.compact()
        self.assertEqual(['C-' + str(i) for i in range(7)], done)
        self.assertLessEqual(len(ledger.ids), 2)

    @requirements('S32-RECORDS')
    def test_archive_byte_and_file_bounds_refuse_before_publication(self):
        original = self.root / 'old'
        original.mkdir()
        (original / 'state.json').write_text('x' * 33)
        with mock.patch.object(self.archive, 'MAX_FILE_BYTES', 32), self.assertRaises(ValueError):
            self.archive.backup(original, self.root / 'backup')
        self.assertFalse((self.root / 'backup').exists())
        (original / 'state.json').write_text('x' * 32)
        with mock.patch.object(self.archive, 'MAX_FILE_BYTES', 32):
            self.archive.backup(original, self.root / 'backup')
        with mock.patch.object(self.archive, 'MAX_FILE_BYTES', 31), self.assertRaises(ValueError):
            self.archive.restore(self.root / 'backup', self.root / 'restored')
        self.assertFalse((self.root / 'restored').exists())

    @requirements('S32-RECORDS')
    def test_archive_file_count_and_total_byte_boundaries(self):
        original = self.root / 'old'
        original.mkdir()
        (original / 'one').write_text('x' * 16)
        (original / 'two').write_text('y' * 16)
        with mock.patch.object(self.archive, 'MAX_FILES', 2), mock.patch.object(self.archive, 'MAX_ARCHIVE_BYTES', 32):
            self.archive.backup(original, self.root / 'exact')
            self.archive.restore(self.root / 'exact', self.root / 'exact-restored')
            self.assertEqual('x' * 16, (self.root / 'exact-restored/one').read_text())
        with mock.patch.object(self.archive, 'MAX_FILES', 1), self.assertRaises(ValueError):
            self.archive.backup(original, self.root / 'too-many')
        self.assertFalse((self.root / 'too-many').exists())
        with mock.patch.object(self.archive, 'MAX_FILES', 1), self.assertRaises(ValueError):
            self.archive.restore(self.root / 'exact', self.root / 'restored')
        self.assertFalse((self.root / 'restored').exists())
        (original / 'two').write_text('y' * 17)
        with mock.patch.object(self.archive, 'MAX_ARCHIVE_BYTES', 32), self.assertRaises(ValueError):
            self.archive.backup(original, self.root / 'too-large')
        self.assertFalse((self.root / 'too-large').exists())
        with mock.patch.object(self.archive, 'MAX_ENVELOPE_BYTES', 1), self.assertRaises(ValueError):
            self.archive.backup(original, self.root / 'envelope')
        self.assertFalse((self.root / 'envelope').exists())
        with mock.patch.object(self.archive, 'MAX_ENVELOPE_BYTES', 1), self.assertRaises(ValueError):
            self.archive.restore(self.root / 'exact', self.root / 'bad-envelope')
        self.assertFalse((self.root / 'bad-envelope').exists())
