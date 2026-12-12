"""Audit A3 (stored records and privacy): docs/requirements/audit-a3/REQUIREMENTS.md.

Receipts keep no raw output or private arguments (A3-RECEIPT-PRIVACY), launch-authorising usage is sealed outside
the project (A3-USAGE-SEAL), an oversized literal is refused before decompression (A3-LITERAL-CAP), corrupt review
history is refused (A3-REVIEW-CORRUPT), an unknown recorder is shown as unknown (A3-RECORDER-UNKNOWN) and crash
leftovers in the receipt store are bounded (A3-RECEIPT-LEFTOVERS). Older (0.8.85) records still read (A3-UPGRADE).
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements
from tests.support import TEMP_ROOT
from tests.test_test_receipt import COMMAND, IMAGE, Candidate, FakeRunner

NOW = 1_800_000_000_000
PROV = 'prov-a'
WHY = 'Real stores in disposable folders; each finding is exercised at the storage boundary it concerns.'
SECRET_LINE = 'PRIVATE-FILE-CONTENT-marker-7f3a'
TOKEN = 'sk-' + 'Q' * 24


def tr():
    from codex_agents import test_receipt as module
    return module


def sr():
    from codex_agents import spiral_records as module
    return module


class ReceiptPrivacyTests(Candidate):
    __why_not_scenario__ = WHY

    def private_run(self):
        home = os.path.expanduser('~')
        stdout = ('%s\n%s/project/src/app.py line 3\napi_key = %s\n...\n' % (SECRET_LINE, home, TOKEN)).encode()
        stderr = ('Traceback: %s\n%s\n----------------------------------------------------------------------\n'
                  'Ran 3 tests in 0.001s\n\nOK\n' % (home, SECRET_LINE)).encode()
        command = COMMAND + ('--token=supersecretvalue123', home + '/private/fixture.json')
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        return self.ensure(runner=FakeRunner(output=stdout, stderr=stderr), command=command), command, home

    def assert_private_free(self, raw, home):
        for text in (SECRET_LINE, TOKEN, 'supersecretvalue123', home):
            self.assertNotIn(text.encode(), raw)

    @requirements('A3-RECEIPT-PRIVACY', why_not_scenario=WHY)
    def test_new_receipt_keeps_only_redacted_summary_and_command(self):
        module = tr()
        issued, command, home = self.private_run()
        self.assertTrue(issued.ok, repr(issued))
        self.assert_private_free(issued.to_bytes(), home)
        self.assert_private_free((self.store_root / (issued.body['key'] + '.json')).read_bytes(), home)
        self.assertEqual('Ran 3 tests in 0.001s\nOK', issued.body['output_tail'])
        self.assertEqual(module.REDACTION, issued.body['redaction'])
        self.assertTrue(issued.passed)
        # The key still binds the exact command: the same command verifies, a different one does not.
        verified = module.verify_envelope(self.envelope())
        self.assertTrue(self.store().verify(issued, verified, command, IMAGE).ok)
        other = command[:-1] + (home + '/private/other.json',)
        self.assertFalse(self.store().verify(issued, verified, other, IMAGE).ok)
        # Reuse goes through the redacted, reloaded receipt.
        self.assertTrue(self.ensure(command=command, runner=FakeRunner()).reused)

    def legacy(self, store, issued, home, command=None):
        """A 0.8.85 receipt: no `redaction`, the raw tail and the literal command it was made for (so its binding key
        still matches it: B0886R1-UPGRADE), sealed with the store's key."""
        body = {k: v for k, v in issued.body.items() if k != 'redaction'}
        body.update(output_tail='%s\n%s\nRan 3 tests in 0.001s\nOK' % (SECRET_LINE, home),
                    command=list(issued.body['command'] if command is None else command))
        return store.sign(body)

    @requirements('A3-RECEIPT-PRIVACY', 'A3-UPGRADE', 'B0886R1-UPGRADE', why_not_scenario=WHY)
    def test_a_0885_receipt_still_reads_and_is_rewritten_redacted(self):
        module = tr()
        issued, command, home = self.private_run()  # made for a command with private arguments (literal in 0.8.85)
        store = self.store()
        old = self.legacy(store, issued, home, command)
        self.assertIn('--token=supersecretvalue123', old.body['command'])
        self.assertTrue(store.parse(old.to_bytes()).ok, 'an older receipt still parses')
        path = self.store_root / (issued.body['key'] + '.json')
        path.write_bytes(old.to_bytes())
        self.assertIn(SECRET_LINE.encode(), path.read_bytes())
        # Not usable or exportable as it is.
        verified = module.verify_envelope(self.envelope())
        self.assertEqual('receipt_not_redacted', store.verify(old, verified, command, IMAGE).reason)
        loaded = store.load(issued.body['key'])
        self.assertTrue(loaded.ok, repr(loaded))
        self.assertEqual(module.REDACTION, loaded.body['redaction'])
        self.assertEqual('Ran 3 tests in 0.001s\nOK', loaded.body['output_tail'])
        self.assert_private_free(path.read_bytes(), home)
        self.assert_private_free(loaded.to_bytes(), home)
        # B0886R1-UPGRADE: after migration it verifies for the very command it was made for, and is reused.
        self.assertTrue(store.verify(loaded, verified, command, IMAGE).ok)
        reused = self.ensure(command=command, runner=FakeRunner())
        self.assertTrue(reused.ok and reused.reused, repr(reused))
        # Shown records are redacted too (a review bundle published before the audit).
        shown = module.redacted_body(json.loads(old.to_bytes()))
        self.assert_private_free(json.dumps(shown).encode(), home)

    @requirements('A3-RECEIPT-PRIVACY', 'A3-UPGRADE', why_not_scenario=WHY)
    def test_the_first_save_after_upgrade_rewrites_every_older_receipt(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        issued = self.ensure()
        store, home = self.store(), os.path.expanduser('~')
        old = self.legacy(store, dict_receipt(issued, key='e' * 64), home)
        path = self.store_root / ('e' * 64 + '.json')
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(old.to_bytes())
        (self.store_root / 'receipt.redacted').unlink()  # the store as 0.8.85 left it
        self.ensure(command=COMMAND + ('-v',))
        self.assert_private_free(path.read_bytes(), home)
        self.assertEqual(tr().REDACTION, json.loads(path.read_bytes())['redaction'])


    def unusable_legacy(self, store, issued, home, key, mode=0o644, padding=0, extra=b''):
        """An older receipt the upgrade cannot rewrite (not 0600, or oversized), holding raw output."""
        raw = self.legacy(store, dict_receipt(issued, key=key), home).to_bytes() + b' ' * padding + extra
        path = self.store_root / (key + '.json')
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
        os.chmod(path, mode)
        return path, raw

    def kept_root(self):
        return self.store_root.parent / 'kept-receipts'  # in the owner's state, beside the store, never the project

    @requirements('A3-RECEIPT-PRIVACY', 'A3-UPGRADE', 'B0886R1-RECEIPT-SKIPPED', why_not_scenario=WHY)
    def test_an_older_receipt_the_upgrade_cannot_rewrite_is_moved_aside_whole_never_deleted(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        issued = self.ensure()
        store, home = self.store(), os.path.expanduser('~')
        made = {name: self.unusable_legacy(store, issued, home, letter * 64, mode, padding)
                for name, letter, mode, padding in (('shared', 'a', 0o644, 0),
                                                    ('oversized', 'b', 0o600, tr().MAX_RECEIPT_BYTES))}
        (self.store_root / 'receipt.redacted').unlink()  # the store as 0.8.85 left it
        log = io.StringIO()
        with mock.patch('sys.stderr', log):
            self.assertTrue(self.ensure(command=COMMAND + ('-v',)).ok)
        for name, (path, raw) in made.items():
            with self.subTest(receipt=name):
                self.assertFalse(path.exists(), 'an unusable older receipt stayed in the store with its raw output')
                (kept,) = self.kept_root().glob('*/' + path.name)
                self.assertEqual(raw, kept.read_bytes())  # nothing lost
                self.assertEqual(0o600, stat.S_IMODE(kept.stat().st_mode))
                self.assertEqual(0o700, stat.S_IMODE(kept.parent.stat().st_mode))
                self.assertRegex(kept.parent.name, r'^[0-9]{8}$')  # dated
                self.assertIn(str(kept), log.getvalue())
        self.assertEqual(0o700, stat.S_IMODE(self.kept_root().stat().st_mode))
        self.assertEqual(2, len([line for line in log.getvalue().splitlines() if 'kept-receipts' in line]))
        self.assertTrue((self.store_root / 'receipt.redacted').exists())
        # A later one with the same name never overwrites what was kept.
        path, again = self.unusable_legacy(store, issued, home, 'a' * 64, extra=b'\n')
        (self.store_root / 'receipt.redacted').unlink()
        with mock.patch('sys.stderr', io.StringIO()):
            self.assertTrue(self.ensure(command=COMMAND + ('-y',)).ok)
        kept = sorted(self.kept_root().glob('*/' + path.name + '*'))
        self.assertEqual(sorted([made['shared'][1], again]), sorted(item.read_bytes() for item in kept))

    @requirements('A3-RECEIPT-PRIVACY', 'B0886R1-RECEIPT-SKIPPED', why_not_scenario=WHY)
    def test_the_upgrade_marker_waits_until_the_move_is_confirmed_and_a_failed_move_is_retried(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        issued = self.ensure()
        store, home = self.store(), os.path.expanduser('~')
        path, raw = self.unusable_legacy(store, issued, home, 'c' * 64)
        (self.store_root / 'receipt.redacted').unlink()
        with mock.patch.object(tr().os, 'link', side_effect=PermissionError('not movable')), \
                mock.patch('sys.stderr', io.StringIO()):
            self.ensure(command=COMMAND + ('-w',))
        self.assertFalse((self.store_root / 'receipt.redacted').exists())  # retried on the next save
        self.assertEqual(raw, path.read_bytes())  # never deleted
        with mock.patch('sys.stderr', io.StringIO()):
            self.assertTrue(self.ensure(command=COMMAND + ('-x',)).ok)
        self.assertFalse(path.exists())
        (kept,) = self.kept_root().glob('*/' + path.name)
        self.assertEqual(raw, kept.read_bytes())
        self.assertTrue((self.store_root / 'receipt.redacted').exists())

    @requirements('A3-RECEIPT-PRIVACY', 'A3-UPGRADE', 'B0886R1-RECEIPT-SKIPPED', why_not_scenario=WHY)
    def test_an_older_receipt_that_fails_its_seal_is_moved_aside_whole_never_deleted(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        issued = self.ensure()
        store, home = self.store(), os.path.expanduser('~')
        path, raw = self.unusable_legacy(store, issued, home, 'd' * 64, mode=0o600)
        raw = raw.replace(SECRET_LINE.encode(), SECRET_LINE.encode()[::-1])  # edited after sealing: fails its seal
        path.write_bytes(raw)
        self.assertFalse(store.parse(raw).ok)
        (self.store_root / 'receipt.redacted').unlink()
        log = io.StringIO()
        with mock.patch('sys.stderr', log):
            self.assertTrue(self.ensure(command=COMMAND + ('-z',)).ok)
        self.assertFalse(path.exists())
        (kept,) = self.kept_root().glob('*/' + path.name)
        self.assertEqual(raw, kept.read_bytes())  # nothing lost
        self.assertEqual(0o600, stat.S_IMODE(kept.stat().st_mode))
        self.assertIn(str(kept), log.getvalue())
        self.assertTrue((self.store_root / 'receipt.redacted').exists())

    @requirements('A3X4-2', 'B0886R1-RECEIPT-SKIPPED', why_not_scenario=WHY)
    def test_the_owner_command_lists_a_receipt_the_upgrade_moved_aside(self):
        """Batch 0.8.87 merge: one rule, nothing is ever deleted. `cli.py kept-receipts` reports both kinds: a
        receipt the 0.8.86 upgrade moved whole into `<store parent>/kept-receipts/<YYYYMMDD>/` and one set aside in the
        store as `<key>.unsound-<hex>` (A3X4-1). --move takes the set-aside one out; the moved one stays, unchanged."""
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        issued = self.good(self.ensure(envelope))
        store, home = self.store(), os.path.expanduser('~')
        path, raw = self.unusable_legacy(store, issued, home, 'e' * 64)
        (self.store_root / 'receipt.redacted').unlink()  # the store as 0.8.85 left it
        with mock.patch('sys.stderr', io.StringIO()):
            self.assertTrue(self.ensure(command=COMMAND + ('-q',)).ok)
        (moved,) = self.kept_root().glob('*/' + path.name)
        stored = self.store_root / (issued.body['key'] + '.json')
        body = json.loads(stored.read_bytes())
        body['exit_code'] = 7
        stored.write_bytes(json.dumps(body, sort_keys=True, separators=(',', ':')).encode())
        self.assertEqual('receipt_tampered', self.good(self.ensure(envelope)).replaced_unsound)
        (aside,) = self.store_root.glob('*.unsound-*')
        lines = []
        self.assertEqual(0, tr().kept_receipts_command(self.store_root, out=lines.append), lines)
        (line,) = [line for line in lines if str(moved) in line]
        self.assertIn('moved', line)
        self.assertEqual(1, len([line for line in lines if aside.name in line]), lines)
        self.assertEqual(raw, moved.read_bytes(), 'listing changed a moved receipt')
        chosen = self.root / 'owner-chosen'
        self.assertEqual(0, tr().kept_receipts_command(self.store_root, move=True, to=chosen, yes=True,
                                                       out=lines.append), lines)
        self.assertEqual([], list(self.store_root.glob('*.unsound-*')))
        self.assertTrue((chosen / aside.name).exists())
        self.assertEqual(raw, moved.read_bytes(), 'the receipt the upgrade moved was moved again or changed')

    @requirements('A3-RECEIPT-PRIVACY', 'B0886R2-N1', why_not_scenario=WHY)
    def test_every_directory_on_the_kept_path_is_synced_before_the_source_is_unlinked(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        issued = self.ensure()
        store, home = self.store(), os.path.expanduser('~')
        path, raw = self.unusable_legacy(store, issued, home, 'e' * 64)
        (self.store_root / 'receipt.redacted').unlink()
        events = []
        real_sync, real_unlink = tr()._sync_directory, os.unlink

        def sync(folder):
            events.append(('sync', Path(folder)))
            real_sync(folder)

        def unlink(target, *args, **kwargs):
            events.append(('unlink', Path(target)))
            return real_unlink(target, *args, **kwargs)
        with mock.patch.object(tr(), '_sync_directory', sync), mock.patch.object(tr().os, 'unlink', unlink), \
                mock.patch('sys.stderr', io.StringIO()):
            self.assertTrue(self.ensure(command=COMMAND + ('-s',)).ok)
        (kept,) = self.kept_root().glob('*/' + path.name)
        self.assertEqual(raw, kept.read_bytes())
        gone = events.index(('unlink', path))
        before = {folder for kind, folder in events[:gone] if kind == 'sync'}
        for folder in (kept.parent, self.kept_root(), self.store_root.parent):  # each new entry's parent
            self.assertIn(folder, before)
        self.assertIn(('sync', self.store_root), events[gone + 1:])  # the source's removal, made durable

    @requirements('A3-RECEIPT-PRIVACY', 'B0886R2-N1', why_not_scenario=WHY)
    def test_a_failed_directory_sync_leaves_the_source_in_place_and_the_move_is_retried(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        issued = self.ensure()
        store, home = self.store(), os.path.expanduser('~')
        path, raw = self.unusable_legacy(store, issued, home, 'f' * 64)
        (self.store_root / 'receipt.redacted').unlink()
        real_sync = tr()._sync_directory
        for failing in (lambda: self.kept_root(), lambda: self.store_root.parent):
            with self.subTest(folder=str(failing())):
                def sync(folder, failing=failing):
                    if Path(folder) == failing():
                        raise OSError('injected: the directory sync failed')
                    real_sync(folder)
                with mock.patch.object(tr(), '_sync_directory', sync), mock.patch('sys.stderr', io.StringIO()):
                    self.ensure(command=COMMAND + ('-f', str(len(failing().parts))))
                self.assertEqual(raw, path.read_bytes())  # never removed before the kept path is durable
                self.assertFalse((self.store_root / 'receipt.redacted').exists())
        with mock.patch('sys.stderr', io.StringIO()):
            self.assertTrue(self.ensure(command=COMMAND + ('-r',)).ok)
        self.assertFalse(path.exists())
        self.assertEqual(raw, sorted(self.kept_root().glob('*/' + path.name + '*'))[0].read_bytes())
        self.assertTrue((self.store_root / 'receipt.redacted').exists())


def dict_receipt(receipt, **changes):
    return tr().Receipt({**receipt.body, **changes}, receipt.seal)


class ReceiptLeftoverTests(Candidate):
    __why_not_scenario__ = WHY

    @requirements('A3-RECEIPT-LEFTOVERS', why_not_scenario=WHY)
    def test_crash_leftovers_are_removed_under_the_lock_and_bounded(self):
        module = tr()
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        self.assertTrue(self.ensure().ok)
        leftovers = [self.store_root / ('.tmp-%016x' % number) for number in range(3)]
        for path in leftovers:
            path.write_bytes(b'{"output_tail":"half a receipt"}')
        unrelated = self.store_root / '.tmp-notours'
        unrelated.write_bytes(b'x')
        with mock.patch.object(module, 'MAX_LEFTOVERS_SWEPT', 2):
            refused = self.ensure(command=COMMAND + ('-a',))
            self.assertEqual('receipt_not_stored', refused.reason)  # capacity: more than one save removes
            self.assertEqual(1, sum(path.exists() for path in leftovers))
            self.assertTrue(self.ensure(command=COMMAND + ('-b',)).ok)
        self.assertFalse(any(path.exists() for path in leftovers))
        self.assertTrue(unrelated.exists())


class LiteralCapTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('A3-LITERAL-CAP', why_not_scenario=WHY)
    def test_an_oversized_declared_literal_is_refused_before_decompression(self):
        from codex_agents import patch_out as po
        module = tr()
        lines = po._literal(b'x' * 64, 1 << 20).split(b'\n')
        lines[0] = b'literal %d' % (po.MAX_FILE_BYTES + 1)
        calls = []
        real = module.zlib.decompressobj

        def recording():
            calls.append(1)
            return real()
        with mock.patch.object(module.zlib, 'decompressobj', recording):
            with self.assertRaises(ValueError):
                module._literal_bytes(lines, 0)
        self.assertEqual([], calls, 'nothing is decompressed for a size over the file cap')
        # A literal within the cap still decodes.
        good = po._literal(b'x' * 64, 1 << 20).split(b'\n')
        self.assertEqual(b'x' * 64, module._literal_bytes(good, 0)[0])


class SpiralCase(unittest.TestCase):
    __why_not_scenario__ = WHY

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temp.cleanup)
        self.root = Path(os.path.realpath(temp.name))
        self.records = self.root / 'project' / '.orch' / 'records'
        self.state = self.root / 'account-state'
        self.state.mkdir(mode=0o700)

    def note(self, used, records=None, observed_ms=NOW, **options):
        sr().note_usage(records or self.records, PROV, dict(primary=dict(used_percent=used,
                        resets_at=NOW / 1000 + 3600), observed=observed_ms / 1000), NOW, **options)

    def block(self, records=None):
        return sr().launch_block(records or self.records, NOW, PROV, sr().limits(), 0, seal_root=self.state)

    def usage_file(self, records=None):
        return (records or self.records) / 'usage.json'


class UsageSealTests(SpiralCase):
    def assert_stopped(self, reason):
        self.assertIsNotNone(reason)
        self.assertTrue(reason.startswith('USAGE LIMIT'), reason)

    @requirements('A3-USAGE-SEAL', why_not_scenario=WHY)
    def test_an_edited_usage_record_stops_launches(self):
        self.note(99, seal_root=self.state)
        self.assert_stopped(self.block())
        record = json.loads(self.usage_file().read_text())
        record['providers'][PROV]['used_pct'] = 0  # only the value; the time and the seal stay
        self.usage_file().write_text(json.dumps(record))
        self.assert_stopped(self.block())
        self.assertNotIn('usage.key', os.listdir(self.records))  # the key is kept outside the project
        self.assertTrue((self.state / 'usage-seal' / 'usage.key').is_file())

    @requirements('A3-USAGE-SEAL', why_not_scenario=WHY)
    def test_a_replayed_removed_downgraded_or_foreign_record_stops_launches(self):
        self.note(10, seal_root=self.state)
        self.assertIsNone(self.block())
        earlier = self.usage_file().read_bytes()
        self.note(99, observed_ms=NOW + 1, seal_root=self.state)
        self.assert_stopped(self.block())
        self.usage_file().write_bytes(earlier)  # replay of the earlier, lower reading
        self.assert_stopped(self.block())
        self.usage_file().unlink()  # removed
        self.assert_stopped(self.block())
        self.usage_file().write_text(json.dumps(dict(v=1, providers={PROV: dict(
            used_pct=0, checked_ms=NOW, handoff_planned=False, resets_ms=None, unknown_ms=None)})))  # unsealed
        self.assert_stopped(self.block())
        other = self.root / 'other' / '.orch' / 'records'
        other.mkdir(parents=True, mode=0o700)
        (other / 'usage.json').write_bytes(earlier)  # another project's sealed record
        self.assert_stopped(self.block(other))

    @requirements('A3-USAGE-SEAL', why_not_scenario=WHY)
    def test_unsealed_writers_cannot_lower_a_sealed_record(self):
        self.note(95, seal_root=self.state)
        with self.assertRaises(ValueError):
            self.note(5, observed_ms=NOW + 5)  # no seal: refused, nothing written
        snapshot = dict(v=1, steps=[], reviews=[], runs=[], last_merge_ms=None,
                        usage={PROV: dict(used_pct=1, checked_ms=NOW + 9, handoff_planned=True)})
        sr().write_project(self.records, snapshot)  # the primary's snapshot without the seal
        self.assertEqual(95, sr().read_usage(self.records, seal_root=self.state)[PROV]['used_pct'])
        sr().write_project(self.records, snapshot, seal_root=self.state)  # with it: may raise, never lower
        self.assertEqual(95, sr().read_usage(self.records, seal_root=self.state)[PROV]['used_pct'])
        self.assert_stopped(self.block())

    @requirements('A3-USAGE-SEAL', why_not_scenario=WHY)
    def test_the_runner_seals_with_its_account_state_folder(self):
        from codex_agents.runner import Runner, load_policy
        project = self.records.parent.parent
        runner = Runner(project, load_policy(), out=io.StringIO(), clock=lambda: NOW / 1000,
                        settings_root=self.state)
        runner.session.provider = PROV
        runner._note_window(dict(primary=dict(used_percent=97, resets_at=NOW / 1000 + 3600), observed=NOW / 1000))
        self.assertIn('seal', json.loads(self.usage_file().read_text()))
        self.assert_stopped(runner._launch_usage_block(PROV))
        record = json.loads(self.usage_file().read_text())
        record['providers'][PROV]['used_pct'] = 1
        self.usage_file().write_text(json.dumps(record))
        self.assert_stopped(runner._launch_usage_block(PROV))

    @requirements('A3-USAGE-SEAL', 'A3-UPGRADE', why_not_scenario=WHY)
    def test_a_0885_usage_record_reads_until_the_first_sealed_write(self):
        self.records.mkdir(parents=True, mode=0o700)
        self.usage_file().write_text(json.dumps(dict(v=1, providers={PROV: dict(
            used_pct=96, checked_ms=NOW, handoff_planned=False, resets_ms=None, unknown_ms=None)})))
        os.chmod(self.usage_file(), 0o600)
        self.assertEqual(96, sr().read_usage(self.records, seal_root=self.state)[PROV]['used_pct'])
        self.assert_stopped(self.block())
        self.note(20, observed_ms=NOW + 1, seal_root=self.state)
        self.assertIn('seal', json.loads(self.usage_file().read_text()))
        self.assertIsNone(self.block())
        # Unsealed readers (the health display) still read the sealed shape.
        self.assertEqual(20, sr().read_usage(self.records)[PROV]['used_pct'])


class Crash(Exception):
    """An interruption injected between two durable writes of a sealed usage publication."""


class SealCrashTests(SpiralCase):
    """B0886R1-SEAL: an interruption between any two writes never lets a lower, removed or unsealed record authorise."""

    def crash_during(self, when, used, observed_ms):
        """note_usage interrupted right before ('before') or right after ('after') usage.json is published."""
        real = sr()._publish

        def publish(fd, name, data, limit):
            if name == 'usage.json' and when == 'before':
                raise Crash
            real(fd, name, data, limit)
            if name == 'usage.json' and when == 'after':
                raise Crash
        with mock.patch.object(sr(), '_publish', publish), self.assertRaises(Crash):
            self.note(used, observed_ms=observed_ms, seal_root=self.state)

    def assert_stopped(self, reason):
        self.assertIsNotNone(reason)
        self.assertTrue(reason.startswith('USAGE LIMIT'), reason)

    def substitutes(self, earlier):
        unsealed = json.dumps(dict(v=1, providers={PROV: dict(
            used_pct=0, checked_ms=NOW, handoff_planned=False, resets_ms=None, unknown_ms=None)}))
        return (('restore the earlier lower record', lambda: earlier is not None and self.usage_file().write_bytes(earlier)),
                ('remove the record', lambda: self.usage_file().unlink(missing_ok=True)),
                ('substitute an unsealed record', lambda: self.usage_file().write_text(unsealed)))

    @requirements('A3-USAGE-SEAL', 'B0886R1-SEAL', why_not_scenario=WHY)
    def test_an_interruption_between_any_two_writes_never_authorises_a_lower_removed_or_unsealed_record(self):
        for when in ('before', 'after'):
            for attack in range(3):
                with self.subTest(when=when, attack=attack):
                    self.setUp()
                    self.note(10, seal_root=self.state)
                    self.assertIsNone(self.block())
                    earlier = self.usage_file().read_bytes()
                    self.crash_during(when, 99, NOW + 1)
                    self.assert_stopped(self.block())  # the interrupted 99% reading already counts
                    name, substitute = self.substitutes(earlier)[attack]
                    substitute()
                    self.assert_stopped(self.block())
                    self.assertNotEqual(10, (sr().read_usage(self.records, seal_root=self.state).get(PROV) or {})
                                        .get('used_pct'), name)
                    # recovery: the next sealed writer completes the interrupted publication and goes on
                    self.note(50, observed_ms=NOW + 2, seal_root=self.state)
                    self.assertEqual(50, sr().read_usage(self.records, seal_root=self.state)[PROV]['used_pct'])
                    self.assertIsNone(self.block())
                    for _name, again in self.substitutes(earlier):  # after recovery the old ways still fail
                        before = self.usage_file().read_bytes()
                        again()
                        self.assert_stopped(self.block())
                        self.usage_file().write_bytes(before)
                    self.assertIsNone(self.block())

    @requirements('A3-USAGE-SEAL', 'B0886R1-SEAL', why_not_scenario=WHY)
    def test_an_interrupted_first_sealed_write_cannot_be_undone_by_removal_or_an_unsealed_record(self):
        for when in ('before', 'after'):
            for attack in (1, 2):
                with self.subTest(when=when, attack=attack):
                    self.setUp()
                    self.crash_during(when, 99, NOW + 1)
                    self.assert_stopped(self.block())
                    self.substitutes(None)[attack][1]()
                    self.assert_stopped(self.block())


    @requirements('A3-USAGE-SEAL', 'B0886R1-SEAL', why_not_scenario=WHY)
    def test_a_usage_record_over_its_size_limit_is_refused_before_anything_is_written(self):
        self.note(10, seal_root=self.state)
        record, generation = self.usage_file().read_bytes(), (self.state / 'usage-seal').iterdir()
        kept = {path.name: path.read_bytes() for path in generation}
        with mock.patch.object(sr(), 'MAX_USAGE_BYTES', len(record) + 4):  # the next record is just past the limit
            with self.assertRaises(ValueError):
                self.note(10.123456789, observed_ms=NOW + 1, seal_root=self.state)
        self.assertEqual(record, self.usage_file().read_bytes())  # neither the record nor the pending one written
        self.assertEqual(kept, {path.name: path.read_bytes() for path in (self.state / 'usage-seal').iterdir()})
        self.assertIsNone(self.block())


class SealRootTests(SpiralCase):
    """V4 (verifier, round 1): the runner seals with its --state-root; `orch record project` with a different state
    root, or none, can never lock out the runner's launches."""

    def runner(self):
        from codex_agents.runner import Runner, load_policy
        runner = Runner(self.records.parent.parent, load_policy(), out=io.StringIO(), clock=lambda: NOW / 1000,
                        settings_root=self.state)
        runner.session.provider = PROV
        return runner

    def record_project(self, state_root, used, checked_ms):
        # Registry lookup requires an existing project; the seal remains uninitialized.
        self.records.parent.parent.mkdir(exist_ok=True)
        from codex_agents.runner import main
        snapshot = dict(v=1, steps=[], reviews=[], runs=[], last_merge_ms=None,
                        usage={PROV: dict(used_pct=used, checked_ms=checked_ms, handoff_planned=False)})
        argv = ['record', 'project ' + json.dumps(snapshot), '--project', str(self.records.parent.parent)]
        if state_root is not None:
            argv += ['--state-root', str(state_root)]
        with mock.patch('sys.stderr', io.StringIO()):
            try:
                return main(argv)
            except SystemExit as stop:
                return stop.code

    @requirements('A3-USAGE-SEAL', 'B0886R1-SEAL', why_not_scenario=WHY)
    def test_a_snapshot_with_another_or_no_state_root_never_locks_out_the_runner(self):
        for named in (True, False):  # another state root, or none
            with self.subTest(another_root=named):
                self.setUp()
                other = self.root / 'other-state'
                other.mkdir(mode=0o700)
                root = other if named else None
                # before the runner's first sealed write: a snapshot never starts the seal under another root
                self.assertEqual(0, self.record_project(root, 30, NOW - 10))
                runner = self.runner()
                self.assertIsNone(runner._launch_usage_block(PROV))
                runner._note_window(dict(primary=dict(used_percent=40, resets_at=NOW / 1000 + 3600),
                                         observed=NOW / 1000))
                self.assertIn('seal', json.loads(self.usage_file().read_text()))
                self.assertIsNone(runner._launch_usage_block(PROV))
                # after it: the snapshot is refused or takes only the hand-off plan; the runner still launches
                self.record_project(root, 1, NOW + 5)
                self.assertIsNone(runner._launch_usage_block(PROV))
                self.assertEqual(40, sr().read_usage(self.records, seal_root=self.state)[PROV]['used_pct'])
                self.assertFalse((other / 'usage-seal').exists())  # nothing sealed under another root


class ReviewHistoryTests(SpiralCase):
    @requirements('A3-REVIEW-CORRUPT', 'A3-UPGRADE', why_not_scenario=WHY)
    def test_corrupt_review_history_is_refused_reported_and_never_rewritten(self):
        module = sr()
        for number in range(2):
            module.write_review(self.records, review_id='r%d' % number, step_id='S35', ended_ms=NOW + number,
                                severity=2)
        self.assertEqual(['r0', 'r1'], [row['review_id'] for row in module.read_reviews(self.records)])
        path = self.records / 'reviews.jsonl'
        for bad in ('not json\n', json.dumps(dict(v=2, review_id='r9', step_id=None, ended_ms=NOW, severity=1)) + '\n'):
            with self.subTest(bad=bad[:12]):
                good = path.read_bytes()
                path.write_bytes(good + bad.encode())
                with self.assertRaises(ValueError):
                    module.read_reviews(self.records)
                before = path.read_bytes()
                with self.assertRaises(ValueError):
                    module.write_review(self.records, review_id='r2', step_id='S35', ended_ms=NOW + 2, severity=1)
                self.assertEqual(before, path.read_bytes(), 'the corrupt history is kept as evidence')
                from codex_agents import health_spiral
                from codex_agents.health_monitor import CheckContext
                found = health_spiral.SpiralCheck(self.records, 'prj_' + 'a' * 32).run(
                    CheckContext(time.monotonic() + 2, NOW, None))
                self.assertIn('spiral_input_invalid', [f.reason_code for f in found])
                path.write_bytes(good)
        self.assertEqual(2, len(module.read_reviews(self.records)))


class RecorderAttributionTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    def history(self, records=(), recorders=()):
        connection = sqlite3.connect(':memory:')
        connection.execute('CREATE TABLE records(project_id TEXT, record_id TEXT, ingested_at_ms INTEGER)')
        connection.execute('CREATE TABLE project_result_recorders(project_id TEXT, record_id TEXT, recorded_by TEXT,'
                           ' recorded_at_ms INTEGER)')
        connection.executemany('INSERT INTO records VALUES("p",?,?)', records)
        connection.executemany('INSERT INTO project_result_recorders VALUES("p",?,?,?)', recorders)
        self.addCleanup(connection.close)
        return mock.Mock(_connection=connection, project_id='p')

    @requirements('A3-RECORDER-UNKNOWN', why_not_scenario=WHY)
    def test_missing_attribution_is_unknown_and_never_counted_as_the_primary(self):
        from codex_agents import service_record
        rid = 'host_result_admission:' + 'a' * 64
        # The receipt's own record is missing: no evidence of its age, so not "before B2".
        self.assertEqual('unknown', service_record._legacy_label(self.history(), rid))
        self.assertEqual('unknown', service_record._legacy_label(
            self.history(recorders=[('host_result_admission:' + 'b' * 64, 'service', 5)]), rid))
        # Older than the first recorder row: before B2; newer with no row: unknown (unchanged).
        self.assertEqual('primary (before B2)', service_record._legacy_label(
            self.history(records=[(rid, 1)], recorders=[('host_result_admission:' + 'b' * 64, 'service', 5)]), rid))
        self.assertEqual('unknown', service_record._legacy_label(
            self.history(records=[(rid, 9)], recorders=[('host_result_admission:' + 'b' * 64, 'service', 5)]), rid))
        status = {'recorded': [dict(recorded_by='unknown', automatic=False), dict(recorded_by='primary', automatic=False),
                               dict(recorded_by='service', automatic=True)], 'awaiting_record': 0, 'unrecordable': {}}
        lines = service_record._lines(status)
        self.assertIn('1 result(s) recorded by the primary.', lines)
        self.assertTrue(any('1 result(s) recorded by an unknown recorder' in line for line in lines), lines)


if __name__ == '__main__':
    unittest.main()
