"""S26 go-live U3 (GL-ID-4, BLK-13): a login whose writer marker could not be recovered shows a plain owner
reconciliation step in status, and is never guessed away.

S26 round 1 made `LoginStore.recover_container` skip an unsafe or unreadable lock file (never clearing it, so its login
stays refused as an unsettled writer). U3 makes that skip durable and visible: the login store writes an owner-only note
beside `login-locks/` (only after OS proof of the container's death, i.e. never while containers are switched off), and
status reads those notes without opening or locking any lock file and shows one plain step per refused login until the
owner has actually reconciled it.

Synthetic state roots only: no engine, no container, no sign-in, no owner credentials.
"""
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from codex_agents import client_runtime, container_recovery, container_runtime as cr, login_store as ls

CONTAINER = 'cocolo-run-' + 'a' * 12
PROJECT_ID = 'prj_' + 'a' * 32


class MarkerCase(unittest.TestCase):
    __why_not_scenario__ = ('Synthetic login state roots and a status read with its services replaced; the skipped '
                            'marker is planted on disk, no engine or sign-in is used.')

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        self.owner = self.root / 'owner'
        self.owner.mkdir()
        self.state = self.state_root(self.root / 'state')
        self.store = ls.LoginStore(self.state, owner_home=self.owner)
        self.store.login('claude', 'other')
        self.lock = self.state / 'login-locks' / 'claude-other.lock'
        self.project = self.root / 'project'
        (self.project / '.git').mkdir(parents=True)

    @staticmethod
    def state_root(path):
        """A real collector state root (status reads its digest key), as an installed project has."""
        from codex_agents.learning_store import LearningState, authorize_collector_runtime
        state = LearningState(path)
        authorize_collector_runtime(state, ORCHESTRATION_ROOT / 'cli.py')
        return Path(state.root)

    def plant(self, content=f'container:{CONTAINER}\n', mode=0o600):
        self.lock.write_text(content)
        os.chmod(self.lock, mode)

    def status(self):
        with mock.patch.object(client_runtime, '_account_target', side_effect=OSError('no account here')), \
                mock.patch.object(client_runtime.CollectorClient, 'health',
                                  side_effect=client_runtime.CollectorError('x')):
            return client_runtime.status_client(self.state, self.project)

    def snapshot(self):
        """Every file under the state root with its bytes and mode, to prove status wrote nothing."""
        found = {}
        for path in sorted(self.state.rglob('*')):
            info = os.lstat(path)
            found[str(path)] = (stat.S_IMODE(info.st_mode), path.read_bytes() if stat.S_ISREG(info.st_mode) else None)
        return found

    def steps(self, report):
        items = report.get('login_reconciliation')
        self.assertIsInstance(items, list, report.get('login_reconciliation'))
        return items



class SkippedMarkerTests(MarkerCase):
    def settle_unreadable_without_note(self, content=f'container:{CONTAINER}\n'):
        self.plant(content=content)
        runtime = cr.ContainerRuntime(PROJECT_ID, runner=mock.Mock(), host_files=mock.Mock(),
                                      state_root=str(self.state))
        recovery = container_recovery.ContainerRecovery(
            SimpleNamespace(runtime=runtime, release_runner_binding=mock.Mock()), mock.Mock(),
            fence=mock.Mock(return_value={'receipt': {'state': 'denied'}}),
            settle=mock.Mock(), remove_workspace=mock.Mock(return_value=True))
        entry = {'token': 'gone-run', 'bridge_run_id': None, 'container_name': CONTAINER,
                 'workspace': None}
        with mock.patch.object(ls.os, 'pread', side_effect=OSError(5, 'input/output error')) as read, \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'no space left on device')) as write:
            self.assertEqual('fenced', recovery._settle_gone(entry))
        read.assert_called_once()
        write.assert_called_once()
        self.assertFalse(any((self.state / ls.RECONCILE_FOLDER).iterdir()))
        return runtime

    @requirements('GL-ID-4')
    def test_settle_gone_unreadable_without_note_shows_owner_step(self):
        self.settle_unreadable_without_note()
        before = self.snapshot()
        [item] = self.steps(self.status())
        self.assertEqual(('claude', 'other', str(self.lock)),
                         (item['provider'], item['login'], item['lock']))
        self.assertEqual('unreadable', item['reason'])
        self.assertIn('the lock file could not be read or cleared', item['step'])
        self.assertIn("CoCoLo login claude 'other' stays refused", item['step'])
        self.assertIn('its note could not be written', item['step'])
        self.assertIn('make sure no CoCoLo run on this machine is still using this login', item['step'])
        self.assertIn(f'delete {self.lock}', item['step'])
        report = self.status()
        self.assertIn(item['step'], report['account_health']['attention'])
        self.assertNotEqual('ok', report['account_health']['state'])
        self.assertEqual([item], self.steps(report))
        self.assertEqual(before, self.snapshot())

    @requirements('GL-ID-4')
    def test_settle_gone_unreadable_without_note_survives_later_recovery_until_owner_removal(self):
        runtime = self.settle_unreadable_without_note()
        marker = self.lock.read_bytes()
        # The read error has cleared; even another real runtime/store cannot forget the skip.
        runtime.recover_login(CONTAINER)
        self.assertEqual(marker, self.lock.read_bytes())
        runtime = cr.ContainerRuntime(PROJECT_ID, runner=mock.Mock(), host_files=mock.Mock(),
                                      state_root=str(self.state))
        runtime.recover_login(CONTAINER)
        self.assertEqual(marker, self.lock.read_bytes())
        store = ls.LoginStore(self.state, owner_home=self.owner)
        with self.assertRaises((ValueError, ls.LoginBusy)):
            store.reserve('claude', 'other')
        self.assertEqual(1, len(self.steps(self.status())))
        self.lock.unlink()  # explicit owner reconciliation, as the status step directs
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        self.assertEqual([], self.steps(self.status()))
        lease = store.reserve('claude', 'other').writer
        self.addCleanup(lease.finish, gone=True)

    @requirements('GL-ID-4')
    def test_settle_gone_unreadable_empty_lock_without_note_stays_refused(self):
        runtime = self.settle_unreadable_without_note(content='')
        with self.assertRaises((ValueError, ls.LoginBusy)):
            self.store.reserve('claude', 'other')
        with mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'no space left on device')):
            with self.assertRaises(ls.ReconcileNoteError):
                runtime.recover_login(CONTAINER)
        self.assertEqual(b'', self.lock.read_bytes())
        self.assertEqual(1, len(self.steps(self.status())))
        with self.assertRaises((ValueError, ls.LoginBusy)):
            self.store.reserve('claude', 'other')
        self.lock.unlink()
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        lease = self.store.reserve('claude', 'other').writer
        self.addCleanup(lease.finish, gone=True)

    @requirements('GL-ID-4')
    def test_settle_gone_note_write_failure_keeps_owner_step_in_status(self):
        self.plant(mode=0o644)
        marker = self.lock.read_bytes()
        runtime = cr.ContainerRuntime(PROJECT_ID, runner=mock.Mock(), host_files=mock.Mock(),
                                      state_root=str(self.state))
        launcher = SimpleNamespace(runtime=runtime, release_runner_binding=mock.Mock())
        journal = mock.Mock()
        recovery = container_recovery.ContainerRecovery(
            launcher, journal, fence=mock.Mock(return_value={'receipt': {'state': 'denied'}}),
            settle=mock.Mock(), remove_workspace=mock.Mock(return_value=True))
        # Enter the production settlement path with its caller's established death proof.
        entry = {'token': 'gone-run', 'bridge_run_id': None, 'container_name': CONTAINER,
                 'workspace': None}
        with mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'no space left on device')) as write:
            self.assertEqual('fenced', recovery._settle_gone(entry))
        write.assert_called_once()
        journal.settled.assert_called_once_with('gone-run', 'fenced')
        self.assertFalse(any((self.state / ls.RECONCILE_FOLDER).iterdir()))
        self.assertEqual(marker, self.lock.read_bytes())
        with self.assertRaises(ValueError):
            self.store.reserve('claude', 'other')
        before = self.snapshot()
        report = self.status()
        [item] = self.steps(report)
        self.assertEqual(('claude', 'other', 'unsafe', str(self.lock)),
                         (item['provider'], item['login'], item['reason'], item['lock']))
        step = item['step']
        self.assertIn("CoCoLo login claude 'other' stays refused", step)
        self.assertIn('its note could not be written', step)
        self.assertIn('make sure no CoCoLo run on this machine is still using this login', step)
        self.assertIn(f'delete {self.lock}', step)
        self.assertIn('never clears it by guessing', step)
        self.assertIn(step, report['account_health']['attention'])
        self.assertNotEqual('ok', report['account_health']['state'])
        self.assertEqual(report['login_reconciliation'], self.status()['login_reconciliation'])
        self.assertEqual(before, self.snapshot())
        self.assertEqual(marker, self.lock.read_bytes())

    @requirements('GL-ID-4')
    def test_skipped_marker_shows_owner_reconciliation_step(self):
        self.plant(mode=0o644)  # unsafe: readable by others, so recovery must skip it
        self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        # Never guessed away: the marker is unchanged and the login stays refused.
        self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
        with self.assertRaises(ValueError):
            self.store.reserve('claude', 'other')
        before = self.snapshot()
        report = self.status()
        [item] = self.steps(report)
        self.assertEqual(('claude', 'other', CONTAINER, 'unsafe', str(self.lock)),
                         (item['provider'], item['login'], item['container'], item['reason'], item['lock']))
        step = item['step']
        self.assertIn("CoCoLo login claude 'other' stays refused", step)
        self.assertIn(CONTAINER, step)
        self.assertIn(f'delete {self.lock}', step)
        self.assertIn('never clears it by guessing', step)
        self.assertIn(step, report['account_health']['attention'])
        self.assertNotEqual('ok', report['account_health']['state'])
        # Status is read only: no lock opened, cleared or created, no note changed; asked again it says the same.
        self.assertEqual(before, self.snapshot())
        self.assertEqual(report['login_reconciliation'], self.status()['login_reconciliation'])
        self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
        # A later recovery of another container never clears it either, and the step stays.
        self.store.recover_container('cocolo-run-' + 'b' * 12)
        self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
        [again] = self.steps(self.status())
        self.assertEqual(CONTAINER, again['container'])
        # The owner reconciles as the step says: the step goes, and the login can be selected again.
        self.lock.unlink()
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        self.assertEqual([], self.steps(self.status()))
        lease = self.store.reserve('claude', 'other').writer
        lease.finish(gone=True)

    @requirements('GL-ID-4')
    def test_unreadable_bound_marker_keeps_login_refused_and_shows_step(self):
        self.plant()  # safe file, bound to the dead container, but reading it fails during recovery
        real_pread = os.pread

        def failing(fd, length, offset):
            if os.fstat(fd).st_ino == os.stat(self.lock).st_ino:
                raise OSError(5, 'input/output error')
            return real_pread(fd, length, offset)

        with mock.patch.object(ls.os, 'pread', side_effect=failing):
            self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')
        [item] = self.steps(self.status())
        self.assertEqual(('unreadable', CONTAINER), (item['reason'], item['container']))
        self.assertIn(f'delete {self.lock}', item['step'])
        # Fixing the permissions or truncating in place is not proof: only a removed or replaced lock file ends it.
        os.chmod(self.lock, 0o600)
        self.assertEqual(1, len(self.steps(self.status())))
        self.lock.unlink()
        self.lock.write_text('active\n')  # a fresh writer's new file after the owner deleted the old one
        os.chmod(self.lock, 0o600)
        self.assertEqual(1, len(self.steps(self.status())))
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        self.assertEqual([], self.steps(self.status()))

    @requirements('GL-ID-4')
    def test_replaced_unsafe_lock_still_needs_reconciliation(self):
        self.plant(mode=0o644)
        self.store.recover_container(CONTAINER)
        # Replaced by a link or an unsafe file is not reconciled: the step stays.
        self.lock.unlink()
        self.lock.symlink_to(self.root / 'elsewhere')
        self.assertEqual(1, len(self.steps(self.status())))
        self.lock.unlink()
        self.lock.write_text('')
        os.chmod(self.lock, 0o666)
        self.assertEqual(1, len(self.steps(self.status())))

    @requirements('GL-ID-4')
    def test_recovered_marker_and_live_writer_need_no_step(self):
        self.plant()
        self.assertEqual((), self.store.recover_container(CONTAINER))  # bound, safe: recovered as before
        self.assertEqual('', self.lock.read_text())
        lease = self.store.reserve('claude', 'other').writer  # a live writer is never skipped or noted
        self.addCleanup(lease.finish, gone=True)
        self.assertEqual((), self.store.recover_container(CONTAINER))
        self.assertEqual([], self.steps(self.status()))
        self.assertFalse((self.state / ls.RECONCILE_FOLDER).exists() and any((self.state / ls.RECONCILE_FOLDER).iterdir()))

    @requirements('GL-ID-4')
    def test_unreadable_note_is_shown_never_hidden(self):
        self.plant(mode=0o644)
        self.store.recover_container(CONTAINER)
        [note] = list((self.state / ls.RECONCILE_FOLDER).iterdir())
        note.write_text('{not json')
        [item] = self.steps(self.status())
        self.assertEqual('note_unreadable', item['reason'])
        self.assertIn(str(self.state / 'login-locks'), item['step'])
        os.chmod(note, 0o644)  # an unsafe note is not trusted either, and is still shown
        [item] = self.steps(self.status())
        self.assertEqual('note_unreadable', item['reason'])

    @requirements('GL-ID-4', 'S26-OFF')
    def test_switched_off_and_fresh_state_write_nothing(self):
        fresh = self.state_root(self.root / 'fresh')
        with mock.patch.object(client_runtime, '_account_target', side_effect=OSError('no account here')), \
                mock.patch.object(client_runtime.CollectorClient, 'health',
                                  side_effect=client_runtime.CollectorError('x')):
            report = client_runtime.status_client(fresh, self.project)
        self.assertEqual([], report['login_reconciliation'])
        self.assertFalse((fresh / 'login-locks').exists())
        self.assertFalse((fresh / ls.RECONCILE_FOLDER).exists())
        # The container switch off (HM-1's runtime): no login lock is opened and no note is written.
        self.plant(mode=0o644)
        runtime = cr.ContainerRuntime(PROJECT_ID, runner=mock.Mock(), host_files=mock.Mock(),
                                      state_root=str(self.state), login_recovery=False)
        self.assertEqual((), runtime.recover_login(CONTAINER))
        self.assertFalse((self.state / ls.RECONCILE_FOLDER).exists())
        [unnoted] = self.steps(self.status())
        self.assertEqual(('unsafe', None, str(self.lock)),
                         (unnoted['reason'], unnoted['container'], unnoted['lock']))
        # With proof of death on (the switched-on runtime path), the skip is noted.
        runtime.login_recovery = True
        self.assertEqual(('claude-other.lock',), runtime.recover_login(CONTAINER))
        [item] = self.steps(self.status())
        self.assertEqual(CONTAINER, item['container'])

    @requirements('GL-ID-4')
    def test_notes_are_owner_only_and_bounded(self):
        self.plant(mode=0o644)
        self.store.recover_container(CONTAINER)
        folder = self.state / ls.RECONCILE_FOLDER
        self.assertEqual(0o700, stat.S_IMODE(os.lstat(folder).st_mode))
        [note] = list(folder.iterdir())
        self.assertEqual(0o600, stat.S_IMODE(os.lstat(note).st_mode))
        value = json.loads(note.read_text())
        self.assertEqual('claude-other.lock', value['lock'])
        self.assertLessEqual(note.stat().st_size, ls.MAX_RECONCILE_NOTE_BYTES)
        # Re-noting the same lock replaces its note (one per lock file), never adds another.
        self.store.recover_container(CONTAINER)
        self.assertEqual(1, len(list(folder.iterdir())))
        # Once the owner reconciled, the next recovery removes the stale note.
        self.lock.unlink()
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        self.store.recover_container(CONTAINER)
        self.assertEqual([], list(folder.iterdir()))


def _note_variants():
    """Valid JSON notes with one wrong-typed field each (M1)."""
    good = {'version': 1, 'lock': 'claude-other.lock', 'reason': 'unsafe', 'container': CONTAINER,
            'at_ms': 1, 'device': 1, 'inode': 2}
    bad = [('reason', []), ('reason', {}), ('reason', 1), ('reason', None), ('reason', 'deleted'),
           ('version', True), ('version', '1'), ('version', 1.0), ('lock', 5), ('lock', ['claude-other.lock']),
           ('container', 1), ('container', None), ('at_ms', 'x'), ('at_ms', True), ('at_ms', None),
           ('device', 'x'), ('device', True), ('inode', None), ('inode', [2])]
    yield from (({**good, key: value}, f'{key}={value!r}') for key, value in bad)
    yield [good], 'a list'
    yield {**good, 'extra': 1}, 'an extra field'
    yield {key: value for key, value in good.items() if key != 'inode'}, 'a missing field'
    yield 'claude-other.lock', 'a string'


class FixRound1Tests(MarkerCase):
    """U3 fix round 1 (review reviews/040-s26-u3-review-run-20261206-192421): M1, M2, L1, T1 (a), (c), (d)."""

    def note_path(self, login='other'):
        return self.state / ls.RECONCILE_FOLDER / f'claude-{login}.json'

    def write_note(self, value, login='other'):
        path = self.note_path(login)
        path.write_text(json.dumps(value))
        os.chmod(path, 0o600)

    def noted(self, mode=0o644, content=f'container:{CONTAINER}\n'):
        self.plant(content=content, mode=mode)
        self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        self.assertTrue(self.note_path().exists())

    # M1: a malformed note never crashes status or recovery; it is a filename-bound note_unreadable step.
    @requirements('GL-ID-4')
    def test_malformed_note_fields_are_shown_as_unreadable_never_raised(self):
        self.noted()
        for value, label in _note_variants():
            with self.subTest(label):
                self.write_note(value)
                direct = ls.reconciliation_steps(self.state)
                [item] = self.steps(self.status())
                self.assertEqual(direct, [item])
                self.assertEqual(('note_unreadable', 'claude', 'other', str(self.lock)),
                                 (item['reason'], item['provider'], item['login'], item['lock']))
                self.assertIn(str(self.note_path()), item['step'])
                self.assertIn(item['step'], self.status()['account_health']['attention'])

    @requirements('GL-ID-4')
    def test_recovery_with_a_malformed_note_completes_and_notes_the_new_skip(self):
        self.noted()
        self.store.login('claude', 'second')
        second = self.state / 'login-locks' / 'claude-second.lock'
        for value, label in _note_variants():
            with self.subTest(label):
                self.write_note(value)
                second.write_text('container:' + CONTAINER + '\n')
                os.chmod(second, 0o644)
                try:
                    self.note_path('second').unlink()
                except FileNotFoundError:
                    pass
                skipped = self.store.recover_container(CONTAINER)  # never raises
                self.assertEqual({'claude-other.lock', 'claude-second.lock'}, set(skipped))
                self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
                found = {item['login']: item for item in self.steps(self.status())}
                self.assertEqual({'other', 'second'}, set(found))
                self.assertEqual('unsafe', found['second']['reason'])
                # The malformed note was replaced by a readable one for the same, still skipped, lock file.
                self.assertEqual('unsafe', found['other']['reason'])

    # M2: every outstanding marker shows its step; the owner alerts are bounded and say how many more there are.
    @requirements('GL-ID-4')
    def test_every_outstanding_marker_is_shown_and_bounded_alerts_say_how_many_more(self):
        count = ls.MAX_RECONCILE_ALERTS + 54
        for number in range(count):
            self.store.login('claude', f'l{number:03d}')
            path = self.state / 'login-locks' / f'claude-l{number:03d}.lock'
            path.write_text(f'container:{CONTAINER}\n')
            os.chmod(path, 0o644)
        self.assertEqual(count, len(self.store.recover_container(CONTAINER)))
        report = self.status()
        items = self.steps(report)
        self.assertEqual([f'l{number:03d}' for number in range(count)], [item['login'] for item in items])
        attention = [line for line in report['account_health']['attention'] if 'CoCoLo login' in line]
        self.assertEqual([item['step'] for item in items[:ls.MAX_RECONCILE_ALERTS]],
                         attention[:ls.MAX_RECONCILE_ALERTS])
        [more] = attention[ls.MAX_RECONCILE_ALERTS:]
        self.assertIn(f'{count - ls.MAX_RECONCILE_ALERTS} more CoCoLo logins', more)
        self.assertIn('login_reconciliation', more)

    # L1: an unsafe ACTIVE (legacy, unbound) marker is skipped by the safety check and noted like any other.
    @requirements('GL-ID-4')
    def test_unsafe_active_marker_is_skipped_and_noted(self):
        self.noted(content='active\n')
        self.assertEqual('active\n', self.lock.read_text())
        [item] = self.steps(self.status())
        self.assertEqual(('unsafe', CONTAINER), (item['reason'], item['container']))
        # A safe, readable active marker is not skipped: it stays refused as an unsettled writer, without a note.
        self.lock.unlink()
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        self.store.recover_container(CONTAINER)
        self.plant(content='active\n')
        self.assertEqual((), self.store.recover_container(CONTAINER))
        self.assertEqual('active\n', self.lock.read_text())
        self.assertEqual([], self.steps(self.status()))

    # T1 (a): status never opens a lock file (a byte/mode snapshot cannot see an open).
    @requirements('GL-ID-4')
    def test_status_never_opens_a_lock_file(self):
        self.noted()
        self.store.login('claude', 'unnoted')
        unnoted = self.state / 'login-locks' / 'claude-unnoted.lock'
        unnoted.write_text('')
        os.chmod(unnoted, 0o644)
        lock_root = os.path.realpath(self.state / 'login-locks')
        opened, real_open, real_io_open = [], os.open, io.open

        def spy_open(path, *args, **kwargs):
            opened.append(os.fsdecode(path) if not isinstance(path, int) else path)
            return real_open(path, *args, **kwargs)

        def spy_io_open(file, *args, **kwargs):
            opened.append(os.fsdecode(file) if not isinstance(file, int) else file)
            return real_io_open(file, *args, **kwargs)

        with mock.patch('os.open', side_effect=spy_open), mock.patch('io.open', side_effect=spy_io_open), \
                mock.patch('builtins.open', side_effect=spy_io_open), \
                mock.patch('fcntl.flock', side_effect=AssertionError('status locked a file')):
            report = self.status()
        self.assertEqual({'other', 'unnoted'}, {item['login'] for item in self.steps(report)})
        self.assertTrue(any(str(path).endswith('claude-other.json') for path in opened), opened)  # the spy works
        touched = [path for path in opened if isinstance(path, str)
                   and (path.endswith('.lock') or os.path.realpath(path).startswith(lock_root + os.sep))]
        self.assertEqual([], touched)

    # T1 (c): a noted lock file is never cleared or reused, even once it becomes readable or safe again.
    @requirements('GL-ID-4')
    def test_noted_unreadable_lock_is_never_cleared_after_the_io_error_ends(self):
        self.plant()
        real_pread = os.pread

        def failing(fd, length, offset):
            if os.fstat(fd).st_ino == os.stat(self.lock).st_ino:
                raise OSError(5, 'input/output error')
            return real_pread(fd, length, offset)

        with mock.patch.object(ls.os, 'pread', side_effect=failing):
            self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        # The transient error has ended: recovery of the same dead container must still leave it alone.
        self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
        [item] = self.steps(self.status())
        self.assertEqual(('unreadable', CONTAINER), (item['reason'], item['container']))
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')

    @requirements('GL-ID-4')
    def test_noted_unsafe_lock_is_never_cleared_or_reused_after_its_permissions_recover(self):
        self.noted()
        os.chmod(self.lock, 0o600)  # permissions recovered in place: not the owner's reconciliation
        self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
        self.assertEqual(['unsafe'], [item['reason'] for item in self.steps(self.status())])
        # An empty noted lock (a reservation that was never claimed) made safe again is never reused either.
        self.lock.unlink()
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        self.store.recover_container(CONTAINER)
        self.noted(content='')
        os.chmod(self.lock, 0o600)
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')
        self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        self.assertEqual(1, len(self.steps(self.status())))
        # The owner's reconciliation (delete the lock file) ends it; the fresh reservation drops the stale note even
        # if the new file got the old inode number.
        self.lock.unlink()
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        lease = self.store.reserve('claude', 'other').writer
        self.addCleanup(lease.finish, gone=True)
        self.assertFalse(self.note_path().exists())
        self.assertEqual([], self.steps(self.status()))

    # T1 (d): a note that cannot be written still leaves the owner a step, or says plainly that none was written.
    @requirements('GL-ID-4')
    def test_note_write_failure_still_leaves_a_visible_step_or_says_so(self):
        self.plant(mode=0o644)
        with mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'no space left on device')):
            with self.assertRaises(ls.ReconcileNoteError) as raised:
                self.store.recover_container(CONTAINER)
        message = str(raised.exception)
        self.assertIsInstance(raised.exception, OSError)
        self.assertIn('claude-other.lock', message)
        self.assertIn('stays refused', message)
        self.assertIn('could not be written', message)
        self.assertFalse(self.note_path().exists())
        self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
        # Without any note, status still shows the unsafe lock file and its step (read only).
        [item] = self.steps(self.status())
        self.assertEqual(('claude', 'other', 'unsafe', None, str(self.lock)),
                         (item['provider'], item['login'], item['reason'], item['container'], item['lock']))
        self.assertIn(f'delete {self.lock}', item['step'])
        self.assertIn('no reconciliation note', item['step'])
        # F2: an initially safe unreadable lock persists its refusal in metadata, even without a note.
        self.lock.unlink()
        self.plant()
        with mock.patch.object(ls.os, 'pread', side_effect=OSError(5, 'input/output error')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'no space left on device')):
            with self.assertRaises(ls.ReconcileNoteError) as raised:
                self.store.recover_container(CONTAINER)
        self.assertIn('status still shows', str(raised.exception))
        self.assertEqual(1, len(self.steps(self.status())))


class DeathProofTests(MarkerCase):
    """T1 (b): integration over the real ContainerRuntime.stop and a fake engine: a failed or missing OS death proof
    never reaches login recovery, so no note is written and no lock file is cleared; a proven death does both."""

    def setUp(self):
        super().setUp()
        from tests.test_container_runtime import FakeClock, FakeHostFiles, FakePodman
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()
        self.seccomp = self.root / 'seccomp.json'
        self.seccomp.write_bytes((Path(cr.__file__).parent / 'child-seccomp.json').read_bytes())
        self.host, self.clock = FakeHostFiles(), FakeClock()
        self.podman = FakePodman(self.host)
        review = mock.patch.object(cr, 'reviewed_recipe', return_value={
            'output_image': 'python@sha256:' + 'a' * 64, 'environment': {'PATH': '/usr/bin:/bin'}})
        review.start()
        self.addCleanup(review.stop)
        # This fake launch/stop fixture exercises the Linux engine without a Mac machine.
        self.runtime = cr.ContainerRuntime(PROJECT_ID, runner=self.podman, host_files=self.host, platform='linux',
                                           workspace_base=str(self.root), state_root=str(self.state),
                                           monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        self.store.login('claude', 'unsafe')
        self.unsafe = self.state / 'login-locks' / 'claude-unsafe.lock'
        self.runs = 0

    def launch(self):
        """A fresh container, with a bound safe marker (recovery would clear it) and a bound unsafe one (recovery
        would note it)."""
        self.runs += 1
        spec = cr.ContainerSpec(run_id='run:' + format(self.runs, '064x'), image='python@sha256:' + 'a' * 64,
                                command=('python3', '-c', 'print(1)'), workspace=str(self.workspace),
                                seccomp_profile=str(self.seccomp))
        launched = self.runtime.launch(spec, lambda identity: None)
        self.assertTrue(launched.ok, launched)
        self.plant(content=f'container:{launched.identity.name}\n')
        self.unsafe.write_text(f'container:{launched.identity.name}\n')
        os.chmod(self.unsafe, 0o644)
        return launched

    def stop(self, launched, **options):
        # U11 requires custody provenance as well as container death. Match the production launcher's labelled
        # stop: these kind=run containers have no host-helper domain by construction (unlike kind=runner).
        return self.runtime.stop(launched.identity.name, cgroup_path=launched.cgroup_path,
                                 labels=launched.identity.labels, **options)

    @requirements('GL-ID-4', 'S26-GONE')
    def test_failed_or_missing_death_proof_writes_no_note(self):
        cases = {
            'still running after the kill': (self.podman, ('stop_does_nothing', 'rm_fails')),
            'cgroup still populated': (self.podman, ('cgroup_stays_populated',)),
            'cgroup unreadable': (self.host, ('unreadable',)),
            'engine unreachable': (self.podman, ('unreachable',)),
        }
        with mock.patch.object(ls, '_write_note', wraps=ls._write_note) as writing, \
                mock.patch.object(ls.LoginStore, '_note_skipped', autospec=True,
                               side_effect=ls.LoginStore._note_skipped) as noting:
            for label, (target, faults) in cases.items():
                with self.subTest(label):
                    launched = self.launch()
                    for fault in faults:
                        setattr(target, fault, True)
                    try:
                        result = self.stop(launched, gone_timeout=2)
                    finally:
                        for fault in faults:
                            setattr(target, fault, False)
                    bound = f'container:{launched.identity.name}\n'
                    self.assertFalse(result.gone, result)
                    self.assertEqual((bound, bound), (self.lock.read_text(), self.unsafe.read_text()))
                    self.assertFalse((self.state / ls.RECONCILE_FOLDER).exists())
            noting.assert_not_called()
            writing.assert_not_called()
            # Positive control: the OS proves the container gone, then (only then) recovery clears and notes.
            launched = self.launch()
            result = self.stop(launched)
            self.assertTrue(result.gone, result)
            skipped_calls = [c for c in noting.call_args_list if c.args[3]]
            self.assertEqual(1, len(skipped_calls))
            self.assertEqual({'claude-unsafe.lock': 'unsafe'}, skipped_calls[0].args[3])
            writing.assert_called_once()
            self.assertEqual('claude-unsafe.json', writing.call_args.args[1])
            self.assertEqual(launched.identity.name, writing.call_args.args[2]['container'])
        self.assertEqual('', self.lock.read_text())
        self.assertEqual(f'container:{launched.identity.name}\n', self.unsafe.read_text())
        [item] = self.steps(self.status())
        self.assertEqual(('unsafe', launched.identity.name), (item['login'], item['container']))

    @requirements('GL-ID-4')
    def test_note_write_failure_after_proven_death_says_so_in_the_stop_detail(self):
        launched = self.launch()
        with mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'no space left on device')):
            result = self.stop(launched)
        self.assertTrue(result.gone, result)  # the death proof stands
        self.assertIn('claude-unsafe.lock', result.detail)
        self.assertIn('could not be written', result.detail)


class FixRound2Tests(MarkerCase):
    """U3 fix round 2: safe note cleanup, reservation race, and folder guidance."""

    @requirements('GL-ID-4')
    def test_fresh_reservation_never_unlinks_through_a_symlinked_notes_folder(self):
        outside = self.root / 'outside'
        outside.mkdir()
        target = outside / 'claude-other.json'
        target.write_text('keep me')
        (self.state / ls.RECONCILE_FOLDER).symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ls.LoginBusy, 'reconcil|private|untrusted'):
            self.store.reserve('claude', 'other')
        self.assertEqual('keep me', target.read_text())

    @requirements('GL-ID-4')
    def test_lock_created_during_fresh_reservation_is_never_adopted(self):
        real_open = ls.os.open
        raced = False

        def race(path, flags, *args, **kwargs):
            nonlocal raced
            if str(path) == str(self.lock) and flags & os.O_EXCL and not raced:
                raced = True
                fd = real_open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
                raise FileExistsError(str(path))
            return real_open(path, flags, *args, **kwargs)

        with mock.patch.object(ls.os, 'open', side_effect=race):
            with self.assertRaisesRegex(ls.LoginBusy, 'writer|reservation'):
                self.store.reserve('claude', 'other')
        self.assertTrue(raced)
        self.assertEqual('', self.lock.read_text())

    @requirements('GL-ID-4')
    def test_untrusted_notes_folder_names_folder_and_owner_action(self):
        outside = self.root / 'outside'
        outside.mkdir()
        folder = self.state / ls.RECONCILE_FOLDER
        folder.symlink_to(outside, target_is_directory=True)
        [item] = self.steps(self.status())
        self.assertEqual('note_unreadable', item['reason'])
        self.assertIn(str(folder), item['step'])
        self.assertIn('remove the unsafe folder', item['step'])
        self.assertIn('create a private 0700 directory', item['step'])
        self.assertIn('owned by you', item['step'])

    @requirements('GL-ID-4')
    def test_stale_note_directory_refuses_reservation_with_repair_step(self):
        note = self.state / ls.RECONCILE_FOLDER / 'claude-other.json'
        note.parent.mkdir(mode=0o700)
        note.mkdir()
        with self.assertRaises(Exception) as caught:
            self.store.reserve('claude', 'other')
        self.assertIsInstance(caught.exception, ls.LoginBusy)
        self.assertRegex(str(caught.exception), 'claude-other.json.*repair')

    @requirements('GL-ID-4')
    def test_stale_note_denied_unlink_refuses_reservation_with_repair_step(self):
        note = self.state / ls.RECONCILE_FOLDER / 'claude-other.json'
        note.parent.mkdir(mode=0o700)
        note.write_text('stale')
        real_unlink = ls.os.unlink

        def deny(path, *args, **kwargs):
            if path == note.name and kwargs.get('dir_fd') is not None:
                raise PermissionError(13, 'permission denied', path)
            return real_unlink(path, *args, **kwargs)

        with mock.patch.object(ls.os, 'unlink', side_effect=deny):
            with self.assertRaises(Exception) as caught:
                self.store.reserve('claude', 'other')
        self.assertIsInstance(caught.exception, ls.LoginBusy)
        self.assertRegex(str(caught.exception), 'claude-other.json.*repair')
        self.assertEqual('stale', note.read_text())

    @requirements('GL-ID-4')
    def test_stale_note_folder_wrong_mode_or_owner_refuses_cleanup(self):
        folder = self.state / ls.RECONCILE_FOLDER
        folder.mkdir(mode=0o700)
        os.chmod(folder, 0o755)
        with self.assertRaisesRegex(ls.LoginBusy, 'untrusted'):
            ls._unlink_stale_note(folder, 'claude-other.json')
        os.chmod(folder, 0o700)
        real_fstat = ls.os.fstat

        def wrong_owner(fd):
            info = real_fstat(fd)
            values = list(info)
            values[4] = os.getuid() + 1
            return os.stat_result(values)

        with mock.patch.object(ls.os, 'fstat', side_effect=wrong_owner):
            with self.assertRaisesRegex(ls.LoginBusy, 'untrusted'):
                ls._unlink_stale_note(folder, 'claude-other.json')

    @requirements('GL-ID-4')
    def test_real_notes_folder_wrong_mode_keeps_notes_in_owner_step(self):
        folder = self.state / ls.RECONCILE_FOLDER
        folder.mkdir(mode=0o700)
        (folder / 'claude-other.json').write_text('keep')
        os.chmod(folder, 0o755)
        self.addCleanup(os.chmod, folder, 0o700)
        [item] = self.steps(self.status())
        self.assertIn(str(folder), item['step'])
        self.assertIn('fix its owner and permissions', item['step'])
        self.assertIn(f'sudo chown "$(id -un)" {folder} && chmod 700 {folder}', item['step'])
        self.assertIn('keep its existing notes', item['step'])
        self.assertNotIn('remove the unsafe folder', item['step'])

if __name__ == '__main__':
    unittest.main()


class ReusedInodeTests(MarkerCase):
    """GL-ID-4R: a replacement lock that the operating system gives the noted (device, inode) is still a replacement."""

    def setUp(self):
        super().setUp()
        # D1737: a creation time is replacement evidence only where userspace cannot set it (Linux statx btime). These
        # tests stand in for Linux: the stand-in gives the coherent Linux statx birth of the current lock generation on
        # every platform; the platform rule has its own tests.
        self.real_birth = ls._birth
        self.birth_ns = 1_700_000_000_000_000_000
        patcher = mock.patch.object(ls, '_birth', lambda info, target: self.birth_ns)
        patcher.start()
        self.addCleanup(patcher.stop)

    def reuse_identity_of(self, noted, lock_path):
        """Make every stat of `lock_path` report the noted (device, inode), as a reused inode on Linux would."""
        real_lstat, real_stat, real_fstat = os.lstat, os.stat, os.fstat
        real_inode = real_lstat(lock_path).st_ino
        device, inode = noted

        class Forced:
            def __init__(self, info):
                self._info = info

            def __getattr__(self, name):
                if name == 'st_dev':
                    return device
                if name == 'st_ino':
                    return inode
                return getattr(self._info, name)

        def lstat(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            return Forced(info) if str(path) == str(lock_path) else info

        def stat_(path, *args, **kwargs):
            info = real_stat(path, *args, **kwargs)
            same = str(path) == str(lock_path) or kwargs.get('dir_fd') is not None and info.st_ino == real_inode
            return Forced(info) if same else info

        def fstat(fd):
            info = real_fstat(fd)
            return Forced(info) if info.st_ino == real_inode and stat.S_ISREG(info.st_mode) else info

        return mock.patch.multiple(ls.os, lstat=lstat, stat=stat_, fstat=fstat)

    def skipped_unreadable(self):
        self.plant()
        real_pread = os.pread

        def failing(fd, length, offset):
            if os.fstat(fd).st_ino == os.stat(self.lock).st_ino:
                raise OSError(5, 'input/output error')
            return real_pread(fd, length, offset)

        with mock.patch.object(ls.os, 'pread', side_effect=failing):
            self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        info = os.lstat(self.lock)
        return info.st_dev, info.st_ino

    def replace(self):
        self.lock.unlink()
        time.sleep(0.05)  # creation times differ by more than any filesystem timestamp granularity
        self.lock.write_text('')
        os.chmod(self.lock, 0o600)
        self.birth_ns += 1_000_000_000  # the owner's new file is born later

    @requirements('GL-ID-4R')
    def test_status_recognises_a_replacement_that_reuses_the_noted_inode(self):
        noted = self.skipped_unreadable()
        self.assertEqual(1, len(self.steps(self.status())))
        self.replace()
        before = self.snapshot()
        with self.reuse_identity_of(noted, self.lock):
            self.assertEqual(1, len(self.steps(self.status())))
        self.assertEqual(before, self.snapshot())  # status wrote nothing
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        before = self.snapshot()
        with self.reuse_identity_of(noted, self.lock):
            self.assertEqual([], self.steps(self.status()))
        self.assertEqual(before, self.snapshot())  # post-removal status is read only too

    @requirements('GL-ID-4R')
    def test_reservation_recognises_a_replacement_that_reuses_the_noted_inode(self):
        noted = self.skipped_unreadable()
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')
        self.replace()
        with self.reuse_identity_of(noted, self.lock):
            with self.assertRaises(ls.LoginBusy):
                self.store.reserve('claude', 'other')
        self.lock.with_suffix('.refused').unlink()  # explicit owner reconciliation
        with self.reuse_identity_of(noted, self.lock):
            lease = self.store.reserve('claude', 'other').writer
        lease.finish(gone=True)

    @requirements('GL-ID-4R')
    def test_the_same_lock_keeps_its_step_and_refusal_after_chmod_and_truncation(self):
        noted = self.skipped_unreadable()
        os.chmod(self.lock, 0o600)
        time.sleep(0.05)
        os.truncate(self.lock, 0)  # in place: content and ctime change, the file is the same
        self.assertEqual(noted, (os.lstat(self.lock).st_dev, os.lstat(self.lock).st_ino))
        self.assertEqual(1, len(self.steps(self.status())))
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')

    @requirements('GL-ID-4R')
    def test_a_note_without_a_creation_time_fails_closed_on_a_reused_inode(self):
        noted = self.skipped_unreadable()
        [path] = list((self.state / ls.RECONCILE_FOLDER).iterdir())
        value = json.loads(path.read_text())
        value.pop('birth', None)  # a note written before this change
        path.write_text(json.dumps(value, sort_keys=True, separators=(',', ':')))
        self.replace()
        with self.reuse_identity_of(noted, self.lock):
            self.assertEqual(1, len(self.steps(self.status())))
            with self.assertRaises(ls.LoginBusy):
                self.store.reserve('claude', 'other')

    @requirements('GL-ID-4R')
    def test_linux_creation_time_is_read_through_statx_without_opening_the_lock(self):
        """The Linux reader decodes statx's btime (needs the STATX_BTIME bit) and refuses when it is absent."""
        def fake_statx(birth_ns, mask):
            def call(dirfd, path, flags, want, buffer):
                self.assertEqual((-100, 0x100, 0x900), (dirfd, flags, want))
                buffer[0:4] = mask.to_bytes(4, 'little')
                buffer[80:88] = (birth_ns // 1_000_000_000).to_bytes(8, 'little')
                buffer[88:92] = (birth_ns % 1_000_000_000).to_bytes(4, 'little')
                return 0
            return mock.Mock(statx=call)

        with mock.patch('ctypes.CDLL', return_value=fake_statx(1_700_000_000_123_456_789, 0x900)):
            self.assertEqual(1_700_000_000_123_456_789, ls._statx_birth(self.lock))
        with mock.patch('ctypes.CDLL', return_value=fake_statx(5, 0)):
            self.assertIsNone(ls._statx_birth(self.lock))
        with mock.patch('ctypes.CDLL', return_value=fake_statx(5, 0x800)):  # btime valid, inode not
            self.assertIsNone(ls._statx_birth(self.lock))
        with mock.patch('ctypes.CDLL', side_effect=OSError('no libc')):
            self.assertIsNone(ls._statx_birth(self.lock))

    @requirements('GL-ID-4R')
    def test_a_backdated_creation_time_is_not_proof_of_replacement(self):
        """D1732 MED-1: a creation time that goes back (utimes/setattrlist on the same file) keeps the step and refusal."""
        self.skipped_unreadable()
        real = ls._birth
        later = real(os.lstat(self.lock), self.lock)
        os.utime(self.lock, (1_000_000_000, 1_000_000_000))  # really backdates the same lock where the OS allows it
        self.assertEqual(1, len(self.steps(self.status())))
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')
        if later is not None:  # and with the creation time forced earlier or equal on any system
            for forced in (later - 5_000_000_000, later):
                with mock.patch.object(ls, '_birth', return_value=forced):
                    self.assertEqual(1, len(self.steps(self.status())))
                    with self.assertRaises(ls.LoginBusy):
                        self.store.reserve('claude', 'other')

    def statx_fake(self, ino, dev, record, mask=0x900):
        def call(dirfd, path, flags, want, buffer):
            record.append((dirfd, path, flags, want))
            buffer[0:4] = mask.to_bytes(4, 'little')
            buffer[32:40] = ino.to_bytes(8, 'little')
            buffer[80:88] = (7).to_bytes(8, 'little')
            buffer[136:140] = os.major(dev).to_bytes(4, 'little')
            buffer[140:144] = os.minor(dev).to_bytes(4, 'little')
            return 0
        return mock.Mock(statx=call)

    @requirements('GL-ID-4R')
    def test_statx_creation_time_of_another_object_than_the_checked_one_is_refused(self):
        """D1732 MED-2: the statx result must be for the (device, inode) that was checked, else fail closed."""
        self.plant()
        info = os.lstat(self.lock)
        calls = []
        with mock.patch('ctypes.CDLL', return_value=self.statx_fake(info.st_ino, info.st_dev, calls)):
            self.assertEqual(7_000_000_000, ls._statx_birth(self.lock, info))
        with mock.patch('ctypes.CDLL', return_value=self.statx_fake(info.st_ino + 1, info.st_dev, calls)):
            self.assertIsNone(ls._statx_birth(self.lock, info))
        with mock.patch('ctypes.CDLL', return_value=self.statx_fake(info.st_ino, info.st_dev + 1, calls)):
            self.assertIsNone(ls._statx_birth(self.lock, info))

    @requirements('GL-ID-4R')
    def test_statx_without_the_inode_validity_bit_is_refused(self):
        """D1737 MED-new: STATX_INO and STATX_BTIME must both be returned before inode or birth is trusted."""
        self.plant()
        info = os.lstat(self.lock)
        calls = []
        for mask in (0x800, 0x100, 0):
            with mock.patch('ctypes.CDLL', return_value=self.statx_fake(info.st_ino, info.st_dev, calls, mask)):
                self.assertIsNone(ls._statx_birth(self.lock, info))
        self.assertEqual(0x900, calls[0][3])  # both bits are requested

    @requirements('GL-ID-4R')
    def test_a_raised_creation_time_off_linux_keeps_the_step_and_refusal(self):
        """D1737 MED-1: macOS can raise a creation time in place (setattrlist), so off Linux it is never evidence."""
        if sys.platform.startswith('linux'):
            self.skipTest('on Linux the creation time comes from statx and cannot be raised in place')
        self.skipped_unreadable()
        real_lstat = os.lstat
        lock = self.lock

        class Raised:
            def __init__(self, info):
                self._info = info

            def __getattr__(self, name):
                if name == 'st_birthtime':
                    return self._info.st_birthtime + 100.0
                return getattr(self._info, name)

        def lstat(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            return Raised(info) if str(path) == str(lock) else info

        if not hasattr(os.lstat(self.lock), 'st_birthtime'):
            self.skipTest('no st_birthtime on this platform')
        with mock.patch.object(ls, '_birth', self.real_birth), mock.patch.object(ls.sys, 'platform', 'darwin'), \
                mock.patch.object(ls.os, 'lstat', lstat):
            self.assertEqual(1, len(self.steps(self.status())))
        with mock.patch.object(ls, '_birth', self.real_birth), mock.patch.object(ls.sys, 'platform', 'darwin'):
            with self.assertRaises(ls.LoginBusy):
                self.store.reserve('claude', 'other')

    @requirements('GL-ID-4R')
    def test_creation_time_comes_from_statx_only_on_linux(self):
        """D1737: Linux reads statx; any other platform gives no creation time at all."""
        self.plant()
        info = os.lstat(self.lock)
        with mock.patch.object(ls, '_statx_birth', return_value=42) as statx:
            with mock.patch.object(ls.sys, 'platform', 'linux'):
                self.assertEqual(42, self.real_birth(info, self.lock))
            self.assertEqual(1, statx.call_count)
            for other in ('darwin', 'freebsd14', 'win32'):
                with mock.patch.object(ls.sys, 'platform', other):
                    self.assertIsNone(self.real_birth(info, self.lock))
            self.assertEqual(1, statx.call_count)

    @requirements('GL-ID-4R')
    def test_statx_on_an_open_descriptor_uses_empty_path_and_checks_identity(self):
        self.plant()
        info = os.lstat(self.lock)
        calls = []
        with mock.patch('ctypes.CDLL', return_value=self.statx_fake(info.st_ino, info.st_dev, calls)):
            self.assertEqual(7_000_000_000, ls._statx_birth(5, info))
        self.assertEqual([(5, b'', 0x1000, 0x900)], calls)
        with mock.patch('ctypes.CDLL', return_value=self.statx_fake(info.st_ino + 1, info.st_dev, calls)):
            self.assertIsNone(ls._statx_birth(5, info))

    @requirements('GL-ID-4R')
    def test_a_python_without_ctypes_fails_closed_instead_of_crashing(self):
        """D1732 MED-3: no ctypes gives an unknown creation time, so status and recovery keep the step."""
        self.skipped_unreadable()
        with mock.patch.dict(sys.modules, {'ctypes': None}):
            self.assertIsNone(ls._statx_birth(self.lock))
            self.assertIsNone(ls._statx_birth(self.lock, os.lstat(self.lock)))
            with mock.patch.object(ls, '_birth', wraps=lambda info, target: ls._statx_birth(target, info)):
                self.assertEqual(1, len(self.steps(self.status())))
                with self.assertRaises(ls.LoginBusy):
                    self.store.reserve('claude', 'other')


class F2dTests(MarkerCase):
    def settle_fault(self, operation, *, content=f'container:{CONTAINER}\n'):
        self.plant(content)
        inode = self.lock.stat().st_ino
        original = getattr(ls.os, operation)

        def fail(target, *args, **kwargs):
            is_lock = (str(target) == str(self.lock) if operation == 'open'
                       else os.stat(self.lock).st_ino == real_fstat(target).st_ino)
            if is_lock:
                raise OSError(5, 'synthetic lock failure')
            return original(target, *args, **kwargs)

        real_fstat = os.fstat
        runtime = cr.ContainerRuntime(PROJECT_ID, runner=mock.Mock(), host_files=mock.Mock(),
                                      state_root=str(self.state))
        recovery = container_recovery.ContainerRecovery(
            SimpleNamespace(runtime=runtime, release_runner_binding=mock.Mock()), mock.Mock(),
            fence=mock.Mock(return_value={'receipt': {'state': 'denied'}}),
            settle=mock.Mock(), remove_workspace=mock.Mock(return_value=True))
        with mock.patch.object(ls.os, operation, side_effect=fail), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')), \
                mock.patch.object(ls.os, 'fchmod', side_effect=OSError(1, 'synthetic chmod failure')):
            self.assertEqual('fenced', recovery._settle_gone(
                {'token': 'gone-run', 'bridge_run_id': None, 'container_name': CONTAINER, 'workspace': None}))
        self.assertEqual(inode, self.lock.stat().st_ino)
        return runtime

    def check_fault(self, operation):
        runtime = self.settle_fault(operation)
        marker = self.lock.read_bytes()
        self.assertEqual(b'' if operation == 'fsync' else f'container:{CONTAINER}\n'.encode(), marker)
        [step] = self.steps(self.status())
        refusal = self.lock.with_suffix('.refused')
        self.assertTrue(refusal.exists())
        self.assertIn(str(refusal), step['step'])
        self.assertIsNone(step['container'])
        os.chmod(self.lock, 0o600)  # same inode; sticky may be ignored entirely by this OS
        runtime.recover_login(CONTAINER)
        self.assertEqual(marker, self.lock.read_bytes())
        os.truncate(self.lock, 0)
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')
        self.lock.unlink()
        self.assertEqual(1, len(self.steps(self.status())))
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')
        refusal.unlink()  # explicit owner reconciliation of the durable signal
        lease = self.store.reserve('claude', 'other').writer
        lease.finish(gone=True)

    @requirements('GL-ID-4')
    def test_f2d_pread_and_fchmod_and_note_failure(self):
        self.check_fault('pread')

    @requirements('GL-ID-4')
    def test_f2d_ftruncate_and_note_failure(self):
        self.check_fault('ftruncate')

    @requirements('GL-ID-4')
    def test_f2d_open_and_note_failure(self):
        self.check_fault('open')

    @requirements('GL-ID-4')
    def test_f2d_fstat_and_note_failure(self):
        self.check_fault('fstat')

    @requirements('GL-ID-4')
    def test_f2d_truncate_success_fsync_and_note_failure(self):
        self.check_fault('fsync')
        self.assertEqual(b'', self.lock.read_bytes())

    def interleave(self, *, reserve=False, unsafe=False, noted=False):
        self.plant('' if reserve else f'container:{CONTAINER}\n')
        original = ls.fcntl.flock
        fired = False

        def flock(fd, flags):
            nonlocal fired
            if not fired:
                fired = True
                if unsafe:
                    os.chmod(self.lock, 0o644)
                elif noted:
                    with mock.patch.object(ls.os, 'pread', side_effect=OSError(5, 'synthetic read failure')):
                        self.store.recover_container(CONTAINER)
                    os.chmod(self.lock, 0o600)
                    self.lock.with_suffix('.refused').unlink(missing_ok=True)  # legacy note alone
                else:
                    with mock.patch.object(ls.os, 'pread', side_effect=OSError(5, 'synthetic read failure')), \
                            mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')):
                        with self.assertRaises(ls.ReconcileNoteError):
                            self.store.recover_container(CONTAINER)
            return original(fd, flags)

        with mock.patch.object(ls.fcntl, 'flock', side_effect=flock):
            if reserve:
                with self.assertRaises(ValueError if unsafe else ls.LoginBusy):
                    selected = self.store.reserve('claude', 'other')
                    self.addCleanup(selected.writer.finish, gone=True)
            else:
                self.store.recover_container(CONTAINER)
                self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())
        self.assertTrue(fired)

    @requirements('GL-ID-4')
    def test_f2d_second_recovery_rechecks_refusal_after_flock(self):
        self.interleave()

    @requirements('GL-ID-4')
    def test_f2d_reservation_rechecks_refusal_after_flock(self):
        self.interleave(reserve=True)

    @requirements('GL-ID-4')
    def test_f2d_recovery_rechecks_mode_after_flock(self):
        self.interleave(unsafe=True)

    @requirements('GL-ID-4')
    def test_f2d_reservation_rechecks_mode_after_flock(self):
        self.interleave(reserve=True, unsafe=True)

    @requirements('GL-ID-4')
    def test_f2d_recovery_rechecks_note_after_flock(self):
        self.interleave(noted=True)

    @requirements('GL-ID-4')
    def test_f2d_reservation_rechecks_note_after_flock(self):
        self.interleave(reserve=True, noted=True)


    def interleave_flag(self, *, reserve=False):
        self.plant('' if reserve else f'container:{CONTAINER}\n')
        original_flock, original_fstat = ls.fcntl.flock, ls.os.fstat
        inode = self.lock.stat().st_ino
        acquired = False

        def flock(fd, flags):
            nonlocal acquired
            result = original_flock(fd, flags)
            acquired = True
            return result

        def fstat(fd):
            info = original_fstat(fd)
            if acquired and info.st_ino == inode:
                fields = list(info)
                fields[0] |= stat.S_ISVTX  # independent of whether the platform stores sticky
                return os.stat_result(fields)
            return info

        with mock.patch.object(ls.fcntl, 'flock', side_effect=flock), \
                mock.patch.object(ls.os, 'fstat', side_effect=fstat):
            if reserve:
                with self.assertRaises(ls.LoginBusy):
                    selected = self.store.reserve('claude', 'other')
                    self.addCleanup(selected.writer.finish, gone=True)
            else:
                self.store.recover_container(CONTAINER)
                self.assertEqual(f'container:{CONTAINER}\n', self.lock.read_text())

    @requirements('GL-ID-4')
    def test_f2d_recovery_rechecks_legacy_flag_after_flock(self):
        self.interleave_flag()

    @requirements('GL-ID-4')
    def test_f2d_reservation_rechecks_legacy_flag_after_flock(self):
        self.interleave_flag(reserve=True)

    @requirements('GL-ID-4')
    def test_f2d_later_recovery_never_invents_skipped_container(self):
        runtime = self.settle_fault('pread')
        runtime.recover_login('another-gone-container')
        [step] = self.steps(self.status())
        self.assertNotEqual('another-gone-container', step['container'])
        self.assertIn(str(self.lock.with_suffix('.refused')), step['step'])


class F2dFix2Tests(MarkerCase):
    @requirements('GL-ID-4')
    def test_combined_persistence_failures_survive_normalization_and_new_recovery(self):
        self.plant()
        inode = self.lock.stat().st_ino
        runtime = cr.ContainerRuntime(PROJECT_ID, runner=mock.Mock(), host_files=mock.Mock(),
                                      state_root=str(self.state))
        journal = mock.Mock()
        recovery = container_recovery.ContainerRecovery(
            SimpleNamespace(runtime=runtime, release_runner_binding=mock.Mock()), journal,
            fence=mock.Mock(return_value={'receipt': {'state': 'denied'}}),
            settle=mock.Mock(), remove_workspace=mock.Mock(return_value=True))
        entry = {'token': 'gone-run', 'bridge_run_id': None, 'container_name': CONTAINER, 'workspace': None}
        with mock.patch.object(ls.os, 'pread', side_effect=OSError(5, 'synthetic read failure')) as read, \
                mock.patch.object(ls, '_persist_refusal', side_effect=OSError(28, 'synthetic record failure')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')), \
                mock.patch.object(ls.os, 'fchmod', side_effect=OSError(5, 'synthetic mode failure')):
            self.assertIsNone(recovery._settle_gone(entry))
        read.assert_called_once()
        journal.settled.assert_not_called()
        self.lock.chmod(0o600)
        self.assertEqual(inode, self.lock.stat().st_ino)
        self.assertFalse(self.lock.with_suffix('.refused').exists())
        self.assertTrue(self.lock.with_suffix('.recovering').exists())
        before = self.snapshot()
        [step] = ls.reconciliation_steps(self.state)
        self.assertIn(str(self.lock.with_suffix('.recovering')), step['step'])
        self.assertEqual(before, self.snapshot())
        with self.assertRaises(ls.LoginBusy):
            selected = self.store.reserve('claude', 'other')
            self.addCleanup(selected.writer.finish, gone=True)
        with mock.patch.object(ls, '_persist_refusal', side_effect=OSError(28, 'still full')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'still unavailable')), \
                mock.patch.object(ls.os, 'pread') as reread, \
                mock.patch.object(ls.os, 'fchmod', side_effect=OSError(5, 'still unavailable')):
            self.assertIsNone(recovery._settle_gone(entry))
        reread.assert_not_called()
        journal.settled.assert_not_called()
        self.assertFalse((self.state / ls.RECONCILE_FOLDER / 'claude-other.json').exists())
        # New recovery and new LoginStore: no in-memory or sticky signal survives.
        retry = container_recovery.ContainerRecovery(
            SimpleNamespace(runtime=runtime, release_runner_binding=mock.Mock()), journal,
            fence=mock.Mock(return_value={'receipt': {'state': 'denied'}}),
            settle=mock.Mock(), remove_workspace=mock.Mock(return_value=True))
        self.assertEqual('fenced', retry._settle_gone(entry))
        self.assertEqual(f'container:{CONTAINER}\n'.encode(), self.lock.read_bytes())
        self.assertTrue(self.lock.with_suffix('.refused').exists())
        self.assertFalse(self.lock.with_suffix('.recovering').exists())
        self.assertEqual(1, len(ls.reconciliation_steps(self.state)))
        with self.assertRaises(ls.LoginBusy):
            selected = self.store.reserve('claude', 'other')
            self.addCleanup(selected.writer.finish, gone=True)

    @requirements('GL-ID-4')
    def test_record_without_marker_retries_failed_sync_before_settlement(self):
        self.lock.with_suffix('.refused').touch(mode=0o600)
        original = os.fsync
        for directory in (False, True):
            with self.subTest(directory=directory):
                def fsync(fd):
                    if stat.S_ISDIR(os.fstat(fd).st_mode) == directory:
                        raise OSError(5, 'synthetic refusal sync failure')
                    return original(fd)
                with mock.patch.object(ls.os, 'fsync', side_effect=fsync):
                    with self.assertRaises(ls.ReconcilePersistenceError):
                        self.store.recover_container(CONTAINER)
        with mock.patch.object(ls.os, 'fsync', wraps=original) as sync:
            self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        self.assertGreaterEqual(sync.call_count, 2)
        self.assertFalse(self.lock.exists())

    @requirements('GL-ID-4')
    def test_unsynchronized_intent_never_reads_marker(self):
        self.plant()
        original_sync = os.fsync
        intent = self.lock.with_suffix('.recovering')
        def fsync(fd):
            if intent.exists() and os.fstat(fd).st_ino == intent.stat().st_ino:
                raise OSError(5, 'synthetic intent sync failure')
            return original_sync(fd)
        with mock.patch.object(ls.os, 'fsync', side_effect=fsync), \
                mock.patch.object(ls, '_persist_refusal', side_effect=OSError(28, 'synthetic record failure')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')), \
                mock.patch.object(ls.os, 'fchmod', side_effect=OSError(5, 'synthetic mode failure')), \
                mock.patch.object(ls.os, 'pread') as read:
            with self.assertRaises(ls.ReconcilePersistenceError):
                self.store.recover_container(CONTAINER)
        read.assert_not_called()
        self.store.recover_container(CONTAINER)
        self.assertEqual(f'container:{CONTAINER}\n'.encode(), self.lock.read_bytes())

    @requirements('GL-ID-4')
    def test_operational_flock_error_refuses_one_lock_and_recovers_the_next(self):
        self.plant()
        other = self.lock.with_name('claude-spare.lock')
        other.write_text(f'container:{CONTAINER}\n')
        other.chmod(0o600)
        inode, original = self.lock.stat().st_ino, ls.fcntl.flock
        def flock(fd, flags):
            if os.fstat(fd).st_ino == inode:
                raise OSError(5, 'synthetic flock failure')
            return original(fd, flags)
        with mock.patch.object(ls.fcntl, 'flock', side_effect=flock):
            self.assertEqual(('claude-other.lock',), self.store.recover_container(CONTAINER))
        self.assertEqual(b'', other.read_bytes())
        self.assertEqual(f'container:{CONTAINER}\n'.encode(), self.lock.read_bytes())
        self.assertTrue(self.lock.with_suffix('.refused').exists())

    @requirements('GL-ID-4')
    def test_descriptor_budget_processes_all_markers_without_stalling(self):
        self.plant()
        locks = [self.lock]
        for i in range(12):
            path = self.lock.with_name(f'claude-spare{i}.lock')
            path.write_text(f'container:{CONTAINER}\n')
            path.chmod(0o600)
            locks.append(path)
        opened, peak = set(), 0
        original_open, original_close = os.open, os.close
        def open_limited(*args, **kwargs):
            nonlocal peak
            if len(opened) >= 4:
                raise OSError(24, 'synthetic descriptor limit')
            fd = original_open(*args, **kwargs)
            opened.add(fd)
            peak = max(peak, len(opened))
            return fd
        def close(fd):
            opened.discard(fd)
            return original_close(fd)
        with mock.patch.object(ls.os, 'open', side_effect=open_limited), \
                mock.patch.object(ls.os, 'close', side_effect=close):
            self.assertEqual((), self.store.recover_container(CONTAINER))
        self.assertFalse(opened)
        self.assertLessEqual(peak, 4)
        self.assertEqual([b''] * len(locks), [path.read_bytes() for path in locks])
        self.assertFalse(list(self.lock.parent.glob('*.recovering')))
        self.assertFalse(list(self.lock.parent.glob('*.refused')))


class F2dFix1Tests(MarkerCase):
    def record_failure(self, operation):
        self.plant()
        original = getattr(ls.os, operation)
        original_open = os.open
        real_fstat = os.fstat
        inode = self.lock.stat().st_ino
        other = self.lock.with_name('claude-spare.lock')
        other.write_text(f'container:{CONTAINER}\n')
        other.chmod(0o600)

        def fail(fd, *args):
            if real_fstat(fd).st_ino == inode:
                raise OSError(5, 'synthetic marker failure')
            return original(fd, *args)

        def record_open(path, flags, *args, **kwargs):
            if str(path) == str(self.lock.with_suffix('.refused')):
                raise OSError(28, 'synthetic full disk')
            return original_open(path, flags, *args, **kwargs)

        with mock.patch.object(ls.os, operation, side_effect=fail), \
                mock.patch.object(ls.os, 'open', side_effect=record_open):
            with self.assertRaisesRegex(ls.ReconcileNoteError, 'refus'):
                self.store.recover_container(CONTAINER)
        self.assertEqual(b'', other.read_bytes())  # independent locks still recover
        self.assertEqual(f'container:{CONTAINER}\n'.encode(), self.lock.read_bytes())
        [step] = ls.reconciliation_steps(self.state)
        self.assertEqual(str(self.lock), step['lock'])
        self.store.recover_container(CONTAINER)
        self.assertEqual(f'container:{CONTAINER}\n'.encode(), self.lock.read_bytes())
        with self.assertRaises(ls.LoginBusy):
            self.store.reserve('claude', 'other')

    @requirements('GL-ID-4')
    def test_record_enospc_after_pread_still_notes_and_recovers_other_locks(self):
        self.record_failure('pread')

    @requirements('GL-ID-4')
    def test_record_enospc_after_truncate_fsync_restores_marker(self):
        self.record_failure('fsync')

    @requirements('GL-ID-4')
    def test_existing_record_retries_file_and_directory_sync(self):
        self.plant(mode=0o644)
        original = os.fsync
        failed = False

        def fsync(fd):
            nonlocal failed
            if not failed and stat.S_ISREG(os.fstat(fd).st_mode):
                failed = True
                raise OSError(5, 'synthetic refusal sync failure')
            return original(fd)

        with mock.patch.object(ls.os, 'fsync', side_effect=fsync):
            with self.assertRaises(ls.ReconcileNoteError):
                self.store.recover_container(CONTAINER)
        with mock.patch.object(ls.os, 'fsync', wraps=original) as sync:
            ls._persist_refusal(self.lock)
        self.assertEqual(2, sync.call_count)

    @requirements('GL-ID-4')
    def test_unsynchronized_refusal_does_not_settle_login_custody(self):
        self.plant()
        runtime = cr.ContainerRuntime(PROJECT_ID, runner=mock.Mock(), host_files=mock.Mock(),
                                      state_root=str(self.state))
        journal = mock.Mock()
        recovery = container_recovery.ContainerRecovery(
            SimpleNamespace(runtime=runtime, release_runner_binding=mock.Mock()), journal,
            fence=mock.Mock(return_value={'receipt': {'state': 'denied'}}),
            settle=mock.Mock(), remove_workspace=mock.Mock(return_value=True))
        with mock.patch.object(ls.os, 'pread', side_effect=OSError(5, 'synthetic read failure')), \
                mock.patch.object(ls, '_persist_refusal', side_effect=OSError(28, 'synthetic full disk')), \
                mock.patch.object(ls, '_write_note', side_effect=OSError(28, 'synthetic note failure')) as note:
            self.assertIsNone(recovery._settle_gone(
                {'token': 'gone-run', 'bridge_run_id': None, 'container_name': CONTAINER, 'workspace': None}))
        note.assert_called_once()
        journal.settled.assert_not_called()
        self.assertEqual(f'container:{CONTAINER}\n'.encode(), self.lock.read_bytes())

    @requirements('GL-ID-4')
    def test_skips_publish_only_under_marker_flock(self):
        self.plant(mode=0o644)
        original = ls._persist_refusal
        checked = []

        def persist(path):
            fd = os.open(path, os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    ls.fcntl.flock(fd, ls.fcntl.LOCK_EX | ls.fcntl.LOCK_NB)
                checked.append(path)
            finally:
                os.close(fd)
            original(path)

        with mock.patch.object(ls, '_persist_refusal', side_effect=persist):
            self.store.recover_container(CONTAINER)
        self.assertEqual([self.lock], checked)

    def final_check(self, reserve):
        self.plant('' if reserve else f'container:{CONTAINER}\n')
        original = os.pread

        def pread(fd, *args):
            result = original(fd, *args)
            self.lock.with_suffix('.refused').touch(mode=0o600)
            return result

        with mock.patch.object(ls.os, 'pread', side_effect=pread):
            if reserve:
                with self.assertRaises(ls.LoginBusy):
                    selected = self.store.reserve('claude', 'other')
                    self.addCleanup(selected.writer.finish, gone=True)
            else:
                self.store.recover_container(CONTAINER)
                self.assertEqual(f'container:{CONTAINER}\n'.encode(), self.lock.read_bytes())

    @requirements('GL-ID-4')
    def test_truncate_rechecks_record_after_read(self):
        self.final_check(False)

    @requirements('GL-ID-4')
    def test_lease_rechecks_record_after_read(self):
        self.final_check(True)

    @requirements('GL-ID-4')
    def test_fresh_reservation_keeps_a_new_matching_note(self):
        self.plant(mode=0o644)
        self.store.recover_container(CONTAINER)
        self.lock.unlink()
        self.lock.with_suffix('.refused').unlink()
        original = ls._unlink_stale_note

        def unlink(folder, name, *args, **kwargs):
            info = os.lstat(self.lock)
            note = json.loads((folder / name).read_text())
            note.update(device=info.st_dev, inode=info.st_ino, birth=ls._birth(info, self.lock), at_ms=note['at_ms'] + 1)
            ls._write_note(folder, name, note)
            return original(folder, name, *args, **kwargs)

        with mock.patch.object(ls, '_unlink_stale_note', side_effect=unlink):
            with self.assertRaises(ls.LoginBusy):
                selected = self.store.reserve('claude', 'other')
                self.addCleanup(selected.writer.finish, gone=True)
        self.assertTrue((self.state / ls.RECONCILE_FOLDER / 'claude-other.json').exists())

    @requirements('GL-ID-4')
    def test_status_refuses_symlinked_lock_root(self):
        self.plant(mode=0o644)
        foreign = self.state / 'foreign-locks'
        self.lock.parent.rename(foreign)
        self.lock.parent.symlink_to(foreign, target_is_directory=True)
        [step] = ls.reconciliation_steps(self.state)
        self.assertIn('reconciliation state unavailable', step['step'])
        self.assertIsNone(step['login'])

    @requirements('GL-ID-4')
    def test_status_refuses_foreign_lock_directory(self):
        self.plant(mode=0o644)
        original = os.fstat
        inode = self.lock.parent.stat().st_ino

        def fstat(fd):
            info = original(fd)
            if info.st_ino == inode:
                fields = list(info)
                fields[4] = os.getuid() + 1
                return os.stat_result(fields)
            return info

        with mock.patch.object(ls.os, 'fstat', side_effect=fstat):
            [step] = ls.reconciliation_steps(self.state)
        self.assertIn('reconciliation state unavailable', step['step'])

    @requirements('GL-ID-4')
    def test_status_listing_failure_is_unavailable(self):
        self.plant()
        self.lock.with_suffix('.refused').touch(mode=0o600)
        with mock.patch.object(ls.os, 'listdir', side_effect=OSError(5, 'synthetic listing failure')):
            steps = ls.reconciliation_steps(self.state)
        self.assertTrue(any('reconciliation state unavailable' in step['step'] for step in steps))


    @requirements('GL-ID-4')
    def test_same_content_replacement_note_is_not_deleted_by_fresh_reservation(self):
        self.plant(mode=0o644)
        self.store.recover_container(CONTAINER)
        self.lock.unlink()
        self.lock.with_suffix('.refused').unlink()
        original = ls._unlink_stale_note

        def unlink(folder, name, *args, **kwargs):
            note = json.loads((folder / name).read_text())
            ls._write_note(folder, name, note)  # new note object, identical bytes
            return original(folder, name, *args, **kwargs)

        with mock.patch.object(ls, '_unlink_stale_note', side_effect=unlink):
            with self.assertRaises(ls.LoginBusy):
                selected = self.store.reserve('claude', 'other')
                self.addCleanup(selected.writer.finish, gone=True)

    @requirements('GL-ID-4')
    def test_directory_sync_failure_is_retried_on_existing_record(self):
        self.plant(mode=0o644)
        original = os.fsync
        failed = False

        def fsync(fd):
            nonlocal failed
            if not failed and stat.S_ISDIR(os.fstat(fd).st_mode):
                failed = True
                raise OSError(5, 'synthetic directory sync failure')
            return original(fd)

        with mock.patch.object(ls.os, 'fsync', side_effect=fsync):
            with self.assertRaises(ls.ReconcileNoteError):
                self.store.recover_container(CONTAINER)
        with mock.patch.object(ls.os, 'fsync', wraps=original) as sync:
            ls._persist_refusal(self.lock)
        self.assertEqual(2, sync.call_count)

    def open_failure_interleave(self, reserve, publisher_first):
        self.plant('' if reserve else f'container:{CONTAINER}\n')
        original_open, original_read = os.open, os.pread
        original_persist, original_flock = ls._persist_refusal, ls.fcntl.flock
        original_truncate, original_lease = os.ftruncate, ls.LoginLease
        waiting, release, attempted = threading.Event(), threading.Event(), threading.Event()
        errors = []
        authorization = []
        publisher = None
        contender = None

        def opened(path, flags, *args, **kwargs):
            if threading.current_thread() is publisher and str(path) == str(self.lock):
                raise OSError(5, 'synthetic marker open failure')
            return original_open(path, flags, *args, **kwargs)

        def flock(fd, flags):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                if threading.current_thread() is (contender if publisher_first else publisher):
                    attempted.set()
            return original_flock(fd, flags)

        def persist(path):
            if publisher_first and threading.current_thread() is publisher:
                waiting.set()
                if not release.wait(5):
                    raise AssertionError('contender did not reach guard')
            elif not publisher_first and threading.current_thread() is publisher:
                self.assertTrue(authorization)
            return original_persist(path)

        def read(fd, *args):
            if not publisher_first and threading.current_thread() is contender:
                waiting.set()
                if not release.wait(5):
                    raise AssertionError('publisher did not reach guard')
            return original_read(fd, *args)

        def truncate(fd, size):
            authorization.append(True)
            return original_truncate(fd, size)

        def lease(*args, **kwargs):
            authorization.append(True)
            return original_lease(*args, **kwargs)

        def publish():
            try:
                self.store.recover_container(CONTAINER)
            except BaseException as error:
                errors.append(error)

        def authorize():
            try:
                if reserve:
                    try:
                        selected = self.store.reserve('claude', 'other')
                    except ls.LoginBusy:
                        self.assertTrue(publisher_first)
                    else:
                        authorization.append(True)
                        selected.writer.finish(gone=True)
                else:
                    self.store.recover_container(CONTAINER)
                    authorization.append(True)
            except BaseException as error:
                errors.append(error)

        publisher = threading.Thread(target=publish)
        contender = threading.Thread(target=authorize)
        with mock.patch.object(ls.os, 'open', side_effect=opened), \
                mock.patch.object(ls.os, 'pread', side_effect=read), \
                mock.patch.object(ls.fcntl, 'flock', side_effect=flock), \
                mock.patch.object(ls, '_persist_refusal', side_effect=persist), \
                mock.patch.object(ls.os, 'ftruncate', side_effect=truncate), \
                mock.patch.object(ls, 'LoginLease', side_effect=lease):
            first, second = (publisher, contender) if publisher_first else (contender, publisher)
            first.start()
            try:
                self.assertTrue(waiting.wait(5))
                second.start()
                self.assertTrue(attempted.wait(5))
                self.assertFalse(self.lock.with_suffix('.refused').exists())
            finally:
                release.set()
                first.join(5)
                if second.ident is not None:
                    second.join(5)
            self.assertFalse(first.is_alive())
            self.assertFalse(second.is_alive())
        self.assertEqual([], errors)
        self.assertTrue(self.lock.with_suffix('.refused').exists())
        if not reserve:
            self.assertEqual(f'container:{CONTAINER}\n'.encode() if publisher_first else b'', self.lock.read_bytes())

    @requirements('GL-ID-4')
    def test_open_failure_publication_serializes_with_truncate_in_both_directions(self):
        for first in (True, False):
            with self.subTest(publisher_first=first):
                self.open_failure_interleave(False, first)
            self.lock.with_suffix('.refused').unlink()
            for note in (self.state / ls.RECONCILE_FOLDER).glob('*.json'):
                note.unlink()

    @requirements('GL-ID-4')
    def test_open_failure_publication_serializes_with_lease_in_both_directions(self):
        for first in (True, False):
            with self.subTest(publisher_first=first):
                self.open_failure_interleave(True, first)
            self.lock.with_suffix('.refused').unlink()
            for note in (self.state / ls.RECONCILE_FOLDER).glob('*.json'):
                note.unlink()

    @requirements('GL-ID-4')
    def test_status_keeps_lock_directory_pinned_during_traversal(self):
        self.plant(mode=0o644)
        original = os.listdir
        swapped = False

        def listdir(fd):
            nonlocal swapped
            result = original(fd)
            if not swapped and isinstance(fd, int):
                swapped = True
                self.lock.parent.rename(self.state / 'old-locks')
                self.lock.parent.mkdir(mode=0o700)
                self.lock.write_text('')
                self.lock.chmod(0o600)
            return result

        with mock.patch.object(ls.os, 'listdir', side_effect=listdir):
            [step] = ls.reconciliation_steps(self.state)
        self.assertEqual('unsafe', step['reason'])
        self.assertTrue(swapped)

    @requirements('GL-ID-4')
    def test_foreign_refusal_objects_remain_visible_without_following(self):
        self.plant('')
        refusal = self.lock.with_suffix('.refused')
        target = self.root / 'foreign-target'
        target.write_text('untouched')
        for kind in ('symlink', 'directory'):
            with self.subTest(kind=kind):
                if kind == 'symlink':
                    refusal.symlink_to(target)
                else:
                    refusal.mkdir()
                [step] = ls.reconciliation_steps(self.state)
                self.assertIn(str(refusal), step['step'])
                with self.assertRaises(ls.LoginBusy):
                    self.store.reserve('claude', 'other')
                with self.assertRaises(ls.ReconcileNoteError):
                    self.store.recover_container(CONTAINER)
                self.assertEqual('untouched', target.read_text())
                if kind == 'symlink':
                    refusal.unlink()
                else:
                    refusal.rmdir()

    @requirements('GL-ID-4')
    def test_unconfirmed_login_recovery_error_retains_journal_custody(self):
        journal = mock.Mock()
        runtime = SimpleNamespace(recover_login=mock.Mock(side_effect=OSError('synthetic unavailable storage')))
        recovery = container_recovery.ContainerRecovery(
            SimpleNamespace(runtime=runtime, release_runner_binding=mock.Mock()), journal,
            fence=mock.Mock(return_value={'receipt': {'state': 'denied'}}),
            settle=mock.Mock(), remove_workspace=mock.Mock(return_value=True))
        self.assertIsNone(recovery._settle_gone(
            {'token': 'gone-run', 'bridge_run_id': None, 'container_name': CONTAINER, 'workspace': None}))
        journal.settled.assert_not_called()
