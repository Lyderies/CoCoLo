"""D1896 / GL-ID-4: synthetic recovery custody, no engine or credentials."""
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import container_recovery, container_runtime, login_store as ls

CONTAINER = 'cocolo-run-' + 'a' * 12


class RecoveryIntentTests(unittest.TestCase):
    __why_not_scenario__ = 'Synthetic store and real recovery entry with journal/engine services replaced.'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.owner = self.root / 'owner'
        self.owner.mkdir()
        self.state = self.root / 'state'
        self.store = ls.LoginStore(self.state, owner_home=self.owner)
        self.store.login('claude', 'other')
        self.lock = self.state / 'login-locks' / 'claude-other.lock'
        self.marker = f'container:{CONTAINER}\n'.encode()
        self.lock.write_bytes(self.marker)
        self.lock.chmod(0o600)
        self.intent = self.lock.with_suffix('.recovering')

    def recovery(self):
        runtime = container_runtime.ContainerRuntime('prj_' + 'a' * 32,
            runner=mock.Mock(), host_files=mock.Mock(), state_root=str(self.state))
        journal = mock.Mock()
        recovery = container_recovery.ContainerRecovery(
            SimpleNamespace(runtime=runtime, release_runner_binding=mock.Mock()), journal,
            fence=mock.Mock(return_value={'receipt': {'state': 'denied'}}),
            settle=mock.Mock(), remove_workspace=mock.Mock(return_value=True))
        return recovery, journal

    def settle(self, recovery):
        return recovery._settle_gone({'token': 'gone-run', 'bridge_run_id': None,
                                     'container_name': CONTAINER, 'workspace': None})

    def verify_retained(self, recovery, journal, *, custody=None):
        journal.settled.assert_not_called()
        custody = self.intent if custody is None else custody
        self.assertTrue(custody.is_file(), 'independent refusal must survive publication failure')
        self.assertEqual(0o600, stat.S_IMODE(custody.stat().st_mode))
        records = {path: path.read_bytes() for path in (self.intent, self.lock.with_suffix('.refused'))
                   if path.exists()}
        for path in records:
            self.assertEqual(0o600, stat.S_IMODE(path.stat().st_mode))
        self.lock.chmod(0o600)
        before = custody.read_bytes(), self.lock.read_bytes()
        [step] = ls.reconciliation_steps(self.state)
        self.assertIn(str(custody), step['step'])
        self.assertEqual(before, (custody.read_bytes(), self.lock.read_bytes()))
        self.assertEqual(records, {path: path.read_bytes() for path in records})
        fresh = ls.LoginStore(self.state, owner_home=self.owner)
        with self.assertRaises(ls.LoginBusy):
            fresh.reserve('claude', 'other')
        # A fresh production recovery must convert old intent to permanent refusal,
        # never reinterpret an empty/normalized marker as authorization.
        next_recovery, next_journal = self.recovery()
        self.assertEqual('fenced', self.settle(next_recovery))
        next_journal.settled.assert_called_once_with('gone-run', 'fenced')
        self.assertTrue(self.lock.with_suffix('.refused').is_file())
        self.assertEqual(before[1], self.lock.read_bytes())
        with self.assertRaises(ls.LoginBusy):
            fresh.reserve('claude', 'other')

    def completion_failure(self, fault):
        # Empty marker and failed fallback publication cannot conceal lost custody.
        self.lock.write_bytes(b'')
        original_finish, original_sync = ls._finish_recovery_intent, os.fsync
        original_unlink, original_open = Path.unlink, os.open
        original_persist = ls._persist_refusal
        successor = self.lock.with_suffix('.refused')
        finishing = removed = False
        fd_paths = {}
        events = []
        failed_operations = []
        unlinks = []
        restored_syncs = []

        def fail(operation):
            failed_operations.append(operation)
            raise OSError(5, 'synthetic ' + operation + ' failure')

        def finish(path):
            nonlocal finishing
            finishing = True
            try:
                return original_finish(path)
            finally:
                finishing = False

        def persist(path):
            self.assertEqual(self.lock, path)
            if not finishing:
                return fail('fallback-record')
            # Exercise the real successor file AND directory synchronization.
            result = original_persist(path)
            events.append('successor-durable')
            return result

        def sync(fd):
            target = fd_paths.get(fd)
            if finishing:
                if removed:
                    if stat.S_ISDIR(os.fstat(fd).st_mode):
                        if 'post-unlink-sync' not in failed_operations or fault == 'fsync':
                            return fail('post-unlink-sync')
                    elif target == self.intent and fault == 'fsync':
                        return fail('replacement-fsync')
                elif target == successor and fault == 'successor-sync':
                    self.assertTrue(self.intent.is_file())
                    return fail('successor-sync')
                elif fault == 'sync' and not events:
                    return fail('directory-sync')
            result = original_sync(fd)
            if finishing:
                events.append(('synced', target))
                if removed:
                    restored_syncs.append(target)
            return result

        def opened(path, flags, *args, **kwargs):
            target = Path(path)
            if finishing and fault == 'open' and target == self.lock.parent:
                return fail('directory-open')
            if removed and target == self.intent and flags & os.O_CREAT:
                self.assertTrue(finishing)
                events.append('replacement-create')
                if fault == 'create':
                    return fail('replacement-create')
            fd = original_open(path, flags, *args, **kwargs)
            fd_paths[fd] = target
            return fd

        def unlink(path, *args, **kwargs):
            nonlocal removed
            if path == self.intent:
                self.assertTrue(finishing)
                self.assertIn(('synced', successor), events)
                self.assertIn('successor-durable', events)
                self.assertEqual(('synced', self.lock.parent), events[events.index('successor-durable') - 1])
                unlinks.append(path)
                if fault == 'unlink':
                    return fail('intent-unlink')
                result = original_unlink(path, *args, **kwargs)
                removed = True
                return result
            return original_unlink(path, *args, **kwargs)

        recovery, journal = self.recovery()
        with mock.patch.object(ls, '_finish_recovery_intent', side_effect=finish), \
                mock.patch.object(ls.os, 'fsync', side_effect=sync), \
                mock.patch.object(ls.os, 'open', side_effect=opened), \
                mock.patch.object(Path, 'unlink', unlink), \
                mock.patch.object(ls, '_persist_refusal', side_effect=persist), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')) as note, \
                mock.patch.object(ls.os, 'fchmod', side_effect=OSError(5, 'synthetic chmod failure')) as chmod:
            self.assertIsNone(self.settle(recovery))
        note.assert_called_once()
        chmod.assert_called_once()
        self.assertEqual(self.lock.name, note.call_args.args[1].replace('.json', '.lock'))
        self.assertEqual(stat.S_ISVTX, chmod.call_args.args[1] & stat.S_ISVTX)
        expected_faults = {
            'open': ['directory-open'], 'sync': ['directory-sync'],
            'successor-sync': ['successor-sync'], 'unlink': ['intent-unlink'],
            'post-sync': ['post-unlink-sync'],
            'create': ['post-unlink-sync', 'replacement-create'],
            'fsync': ['post-unlink-sync', 'replacement-fsync'],
        }
        self.assertEqual(expected_faults[fault] + ['fallback-record'], failed_operations)
        if fault in ('open', 'sync', 'successor-sync'):
            self.assertEqual([], unlinks, 'last durable intent must remain linked before successor durability')
            self.assertTrue(self.intent.is_file())
        else:
            self.assertEqual([self.intent], unlinks, 'intended unlink phase must be reached exactly once')
            self.assertTrue(successor.is_file(), 'durable successor must survive all later failures')
            self.assertEqual(fault != 'unlink', removed)
        if fault in ('post-sync', 'create', 'fsync'):
            self.assertEqual(1, events.count('replacement-create'))
            self.assertEqual(fault != 'create', self.intent.exists())
            self.assertEqual([self.intent, self.lock.parent] if fault == 'post-sync' else [], restored_syncs)
        custody = successor if removed else self.intent
        self.verify_retained(recovery, journal, custody=custody)
        self.assertEqual(b'', self.lock.read_bytes())

    @requirements('GL-ID-4')
    def test_completion_directory_sync_failure_retains_intent(self):
        for phase in ('sync', 'successor-sync'):
            with self.subTest(phase=phase):
                self.completion_failure(phase)
                # Each phase needs a fresh empty marker and no earlier refusal.
                self.intent.unlink(missing_ok=True)
                self.lock.with_suffix('.refused').unlink(missing_ok=True)
                for note in (self.state / ls.RECONCILE_FOLDER).glob('*.json'):
                    note.unlink()

    @requirements('GL-ID-4')
    def test_completion_directory_open_failure_retains_intent(self):
        self.completion_failure('open')

    @requirements('GL-ID-4')
    def test_post_unlink_sync_failure_restores_intent(self):
        self.completion_failure('post-sync')

    @requirements('GL-ID-4')
    def test_intent_removal_failure_retains_intent(self):
        self.completion_failure('unlink')

    @requirements('GL-ID-4')
    def test_replacement_intent_create_failure_retains_durable_refusal(self):
        self.completion_failure('create')

    @requirements('GL-ID-4')
    def test_persistent_replacement_fsync_failure_retains_durable_refusal(self):
        self.completion_failure('fsync')

    def unavailable_marker(self, fault):
        original_open, original_flock = os.open, ls.fcntl.flock
        marker_fds = set()

        def opened(path, flags, *args, **kwargs):
            if Path(path) == self.lock and fault == 'open':
                raise OSError(5, 'synthetic marker open failure')
            fd = original_open(path, flags, *args, **kwargs)
            if Path(path) == self.lock:
                marker_fds.add(fd)
            else:
                marker_fds.discard(fd)
            return fd

        def flock(fd, flags):
            if fd in marker_fds:
                raise OSError(5, 'synthetic operational flock failure')
            return original_flock(fd, flags)

        recovery, journal = self.recovery()
        with mock.patch.object(ls.os, 'open', side_effect=opened), \
                mock.patch.object(ls.fcntl, 'flock', side_effect=flock), \
                mock.patch.object(ls, '_persist_refusal', side_effect=OSError(28, 'synthetic record failure')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')):
            self.assertIsNone(self.settle(recovery))
        self.assertEqual(self.marker, self.lock.read_bytes())
        self.verify_retained(recovery, journal)

    @requirements('GL-ID-4')
    def test_open_and_record_and_note_failure_retain_intent(self):
        self.unavailable_marker('open')

    @requirements('GL-ID-4')
    def test_operational_flock_and_record_and_note_failure_retain_intent(self):
        self.unavailable_marker('flock')
