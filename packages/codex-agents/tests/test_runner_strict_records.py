"""U14 acceptance B1: refused existing runner records retain their holds."""
import math
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_s32_runner as fixture


@requirements('GL-STORE-11', why_not_scenario='Disposable record files exercise strict reads and durable holds without a provider, process or socket.')
class StrictRecordsTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RunnerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.r = self.case.runner()
        self.r.clock = lambda: 1000
        self.path = self.r.state_dir / 'state.json'
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def test_refused_existing_state_keeps_both_holds_and_original_bytes(self):
        for raw in (b'{broken', b'null', b'[]', b'{"daily":{"cost_usd":NaN}}',
                    b'{"daily":{"codex_wtokens":Infinity}}', b'{"x":-Infinity}',
                    b'[' * 80 + b'0' + b']' * 80,
                    b' ' * (self.case.mod.RUNNER_STATE_MAX + 1)):
            with self.subTest(raw=raw[:60]):
                self.path.write_bytes(raw)
                for now in (1000, 100000):
                    r = self.case.runner()
                    r.clock = lambda: now
                    r.load_state()
                    self.assertEqual((True, True), (r._daily_cost_invalid, r._daily_wtokens_invalid))
                    self.assertEqual(math.inf, r.daily_total())
                    r.save_state()
                    self.assertEqual(raw, self.path.read_bytes(), 'save destroyed refused evidence')

    def test_unreadable_state_holds_but_absence_is_a_fresh_start(self):
        self.r.load_state()
        self.assertEqual(0, self.r.daily_total())
        self.assertEqual((False, False), (self.r._daily_cost_invalid, self.r._daily_wtokens_invalid))
        self.path.write_bytes(b'{"daily":{"cost_usd":5}}')
        with mock.patch.object(self.case.mod.orch_records, 'read_bounded', side_effect=PermissionError('denied')):
            self.r.load_state()
        self.assertEqual((True, True), (self.r._daily_cost_invalid, self.r._daily_wtokens_invalid))
        self.r.save_state()
        self.assertEqual(b'{"daily":{"cost_usd":5}}', self.path.read_bytes())

    def test_state_vanishing_after_it_was_read_holds_not_fresh_start(self):
        # Decision 2 (D1324): a state file opened and read whose name is gone before the identity check is a refused read,
        # never the fresh start that only true absence gives; the same for a parent folder that vanishes then.
        from codex_agents import immutable_import
        real_stat = immutable_import.os.stat
        for vanished in ('state.json', self.path.parent.name):
            with self.subTest(vanished=vanished):
                self.path.write_bytes(b'{"daily":{"cost_usd":5}}')
                opened = []
                real_open = immutable_import.os.open

                def tracking_open(name, *args, **kwargs):
                    fd = real_open(name, *args, **kwargs)
                    if name == 'state.json':
                        opened.append(fd)
                    return fd

                def stat(name, *args, **kwargs):
                    if opened and name == vanished and kwargs.get('dir_fd') is not None:
                        raise FileNotFoundError(2, 'gone', name)
                    return real_stat(name, *args, **kwargs)
                r = self.case.runner()
                with mock.patch.object(immutable_import.os, 'open', tracking_open), \
                        mock.patch.object(immutable_import.os, 'stat', stat):
                    r.load_state()
                self.assertTrue(opened, 'the state file was never opened through the snapshot')
                self.assertEqual((True, True), (r._daily_cost_invalid, r._daily_wtokens_invalid))
                self.assertEqual(math.inf, r.daily_total())

    def test_disappearing_state_refusal_survives_restart_and_rollover(self):
        import shutil
        from codex_agents import immutable_import
        real_read = immutable_import.os.read
        for ancestor in (False, True):
            with self.subTest(ancestor=ancestor):
                owner = self.case.owner_state / str(ancestor)
                owner.mkdir(mode=0o700)
                self.enterContext(mock.patch('codex_agents.collector_paths.default_state_root', return_value=owner))
                self.r = self.case.runner()
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_bytes(b'{"daily":{"cost_usd":5}}')
                removed = []

                def disappear(fd, count):
                    raw = real_read(fd, count)
                    if raw == b'{"daily":{"cost_usd":5}}' and not removed:
                        removed.append(True)
                        if ancestor:
                            shutil.rmtree(self.path.parent)
                        else:
                            self.path.unlink()
                    return raw

                with mock.patch.object(immutable_import.os, 'read', disappear):
                    self.r.load_state()
                self.assertTrue(removed)
                self.assertTrue(self.r._state_refused)
                self.r.save_state()
                marker = self.r._state_refusal_path()
                self.assertEqual(owner, marker.parent)
                self.assertEqual(0o600, marker.stat().st_mode & 0o777)
                self.assertFalse(marker.is_relative_to(self.path.parent))
                self.assertFalse(self.path.exists())
                for now in (1000, 100000):
                    restarted = self.case.runner()
                    restarted.clock = lambda: now
                    restarted.load_state()
                    self.assertTrue(restarted._state_refused, 'lost durable refusal after disappearance')
                    self.assertEqual((True, True), (restarted._daily_cost_invalid, restarted._daily_wtokens_invalid))
                    self.assertEqual(math.inf, restarted.daily_total())
                    restarted.save_state()
                    self.assertFalse(self.path.exists())

    def test_true_first_start_remains_clean_across_restart(self):
        for now in (1000, 100000):
            restarted = self.case.runner()
            restarted.clock = lambda: now
            restarted.load_state()
            self.assertFalse(restarted._state_refused)
            self.assertEqual((False, False), (restarted._daily_cost_invalid, restarted._daily_wtokens_invalid))
            self.assertEqual(0, restarted.daily_total())

    def test_refused_state_never_closes_orphans_at_zero(self):
        from codex_agents import spiral_records
        self.path.write_bytes(b'{broken')
        with mock.patch.object(spiral_records, 'close_orphans', return_value=0) as close:
            self.r._close_orphan_launches()
        close.assert_not_called()
        self.assertEqual(math.inf, self.r.daily_total())

    def test_decision_reader_refuses_malformed_records_instead_of_empty_rows(self):
        path = self.path.with_name('decisions.jsonl')
        for raw in (b'{broken\n', b'{"id":"Q-1","answer":"yes"}\n{"id":NaN}\n'):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    self.r._decision_rows(path)
        with mock.patch.object(self.case.mod.orch_records, 'read_tail', side_effect=PermissionError('denied')):
            with self.assertRaises(OSError):
                self.r._decision_rows(path)

    def test_custody_refused_records_remain_unknown(self):
        self.path.write_bytes(b'{broken')
        self.assertEqual(({'unreadable': True}, []), self.case.mod.read_custody(self.path.parent))
        self.path.with_name('custody.json').write_bytes(b'{"version":NaN}')
        self.assertEqual(({'unreadable': True}, []), self.case.mod.read_custody(self.path.parent))

    def test_status_distinguishes_refused_state_from_absence(self):
        self.assertEqual('no runner state', self.case.mod.cmd_status(self.path.parent))
        self.path.write_bytes(b'{broken')
        self.assertIn('refused', self.case.mod.cmd_status(self.path.parent))


    def test_refusal_marker_survives_owner_state_copy(self):
        import os
        from codex_agents import learning_store, collector_paths
        self.path.write_bytes(b'{broken')
        self.r.load_state()
        marker = self.r._state_refusal_path()
        destination = self.case.owner_state.parent / (self.case.owner_state.name + '-copy')
        destination.mkdir(mode=0o700)
        import shutil
        self.addCleanup(shutil.rmtree, destination)
        source_fd = os.open(self.case.owner_state, os.O_RDONLY | os.O_DIRECTORY)
        target_fd = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
        try:
            learning_store._copy_state_tree(source_fd, target_fd, top=True)
        finally:
            os.close(source_fd)
            os.close(target_fd)
        self.assertEqual(marker.read_bytes(), (destination / marker.name).read_bytes())
        self.path.unlink()
        with mock.patch.object(collector_paths, 'default_state_root', return_value=destination):
            restarted = self.case.runner()
            restarted.load_state()
            self.assertEqual(math.inf, restarted.daily_total())

    def test_refusal_evidence_never_uses_project_writable_state(self):
        with mock.patch.object(self.r, '_settings_root', self.path.parent.resolve()):
            with self.assertRaisesRegex(ValueError, 'outside runner and project'):
                self.r.load_state()
        self.assertEqual([], list(self.path.parent.iterdir()))
