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

    def verify_retained(self, recovery, journal):
        journal.settled.assert_not_called()
        self.assertTrue(self.intent.is_file(), 'independent refusal must survive publication failure')
        self.assertEqual(0o600, stat.S_IMODE(self.intent.stat().st_mode))
        self.lock.chmod(0o600)
        before = self.intent.read_bytes(), self.lock.read_bytes()
        [step] = ls.reconciliation_steps(self.state)
        self.assertIn(str(self.intent), step['step'])
        self.assertEqual(before, (self.intent.read_bytes(), self.lock.read_bytes()))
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
        original_finish, original_sync = ls._finish_recovery_intent, os.fsync
        original_unlink, original_open = Path.unlink, os.open
        finishing = False
        directory_syncs = 0

        def finish(path):
            nonlocal finishing
            finishing = True
            try:
                return original_finish(path)
            finally:
                finishing = False

        def sync(fd):
            nonlocal directory_syncs
            if finishing and stat.S_ISDIR(os.fstat(fd).st_mode):
                directory_syncs += 1
                if fault == 'sync' and directory_syncs == 1 or fault == 'post-sync' and not self.intent.exists():
                    raise OSError(5, 'synthetic completion sync failure')
            return original_sync(fd)

        def opened(path, flags, *args, **kwargs):
            if finishing and fault == 'open' and Path(path) == self.lock.parent:
                raise OSError(5, 'synthetic completion directory open failure')
            return original_open(path, flags, *args, **kwargs)

        def unlink(path, *args, **kwargs):
            if finishing and fault == 'unlink' and path == self.intent:
                raise OSError(5, 'synthetic intent removal failure')
            return original_unlink(path, *args, **kwargs)

        recovery, journal = self.recovery()
        with mock.patch.object(ls, '_finish_recovery_intent', side_effect=finish), \
                mock.patch.object(ls.os, 'fsync', side_effect=sync), \
                mock.patch.object(ls.os, 'open', side_effect=opened), \
                mock.patch.object(Path, 'unlink', unlink), \
                mock.patch.object(ls, '_persist_refusal', side_effect=OSError(28, 'synthetic record failure')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')), \
                mock.patch.object(ls.os, 'fchmod', side_effect=OSError(5, 'synthetic chmod failure')):
            self.assertIsNone(self.settle(recovery))
        self.verify_retained(recovery, journal)

    @requirements('GL-ID-4')
    def test_completion_directory_sync_failure_retains_intent(self):
        self.completion_failure('sync')

    @requirements('GL-ID-4')
    def test_completion_directory_open_failure_retains_intent(self):
        self.completion_failure('open')

    @requirements('GL-ID-4')
    def test_post_unlink_sync_failure_restores_intent(self):
        self.completion_failure('post-sync')

    @requirements('GL-ID-4')
    def test_intent_removal_failure_retains_intent(self):
        self.completion_failure('unlink')

    def replacement_failure(self, fault):
        # No container text or sticky mode can conceal lost independent custody.
        self.lock.write_bytes(b'')
        original_open, original_sync, original_unlink = os.open, os.fsync, Path.unlink
        removed = False
        unlinks = []

        def opened(path, flags, *args, **kwargs):
            if removed and Path(path) == self.intent and flags & os.O_CREAT and fault == 'create':
                raise OSError(28, 'synthetic replacement intent create failure')
            return original_open(path, flags, *args, **kwargs)

        def sync(fd):
            if removed:
                info = os.fstat(fd)
                if stat.S_ISDIR(info.st_mode) or fault == 'fsync':
                    raise OSError(5, 'synthetic persistent replacement synchronization failure')
            return original_sync(fd)

        def unlink(path, *args, **kwargs):
            nonlocal removed
            result = original_unlink(path, *args, **kwargs)
            if path == self.intent:
                removed = True
                unlinks.append(path)
            return result

        recovery, journal = self.recovery()
        with mock.patch.object(ls.os, 'open', side_effect=opened), \
                mock.patch.object(ls.os, 'fsync', side_effect=sync), \
                mock.patch.object(Path, 'unlink', unlink), \
                mock.patch.object(ls, '_persist_refusal', side_effect=OSError(28, 'synthetic record failure')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')), \
                mock.patch.object(ls.os, 'fchmod', side_effect=OSError(5, 'synthetic chmod failure')):
            self.assertIsNone(self.settle(recovery))
        self.verify_retained(recovery, journal)
        # Existence after a failed replacement fsync is insufficient: with no
        # durable successor, the original synchronized intent must stay linked.
        self.assertEqual([], unlinks, 'last durable refusal was unlinked without a durable successor')
        self.assertEqual(b'', self.lock.read_bytes())

    @requirements('GL-ID-4')
    def test_replacement_intent_create_failure_retains_durable_refusal(self):
        self.replacement_failure('create')

    @requirements('GL-ID-4')
    def test_persistent_replacement_fsync_failure_retains_durable_refusal(self):
        self.replacement_failure('fsync')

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
