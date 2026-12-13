"""S12T-STARTUP-1: direct tests of the refusals of the product `collector_startup` guard.

Nothing is patched: a real temporary state root, the real ledger (to own the writer), real flock descriptors and a real
endpoint file. test_s12_account_lanes patches this guard out (its fixture ledger already owns the writer), so these
are the tests that keep each refusal covered.
"""
from tests.support import ORCHESTRATION_ROOT, SHORT_TMP  # noqa: F401  (bootstraps the import path)
import fcntl
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements
from codex_agents.collector_contracts import CollectorError
from codex_agents.collector_runtime import collector_startup
from codex_agents.learning_store import LearningLedger, LearningState, authorize_collector_runtime


class CollectorStartupGuardTests(unittest.TestCase):
    __why_not_scenario__ = "A unit of one guard function over a real state root; no collector process is started."

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=SHORT_TMP, prefix='s12tg')
        self.addCleanup(temporary.cleanup)
        self.state = LearningState(Path(temporary.name).resolve() / 'state')
        authorize_collector_runtime(self.state, ORCHESTRATION_ROOT / 'cli.py')
        self.lock = self.state.root / 'collector-start.lock'

    def open_lock(self):
        descriptor = os.open(self.lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        self.addCleanup(self.close_quietly, descriptor)
        return descriptor

    @staticmethod
    def close_quietly(descriptor):
        try:
            os.close(descriptor)
        except OSError:
            pass

    @requirements('S12T-STARTUP-1')
    def test_a_free_state_yields_the_held_lock_descriptor_and_closes_it(self):
        with collector_startup(self.state) as descriptor:
            self.assertGreaterEqual(descriptor, 3)
            # Held: a second open description cannot take the lock while the context is open.
            other = self.open_lock()
            with self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaises(OSError):
            os.fstat(descriptor)  # closed on exit
        # And the lock is free again for the next start.
        with collector_startup(self.state):
            pass

    @requirements('S12T-STARTUP-1')
    def test_an_inherited_lock_that_is_still_held_is_accepted_and_closed(self):
        inherited = self.open_lock()
        fcntl.flock(inherited, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with collector_startup(self.state, inherited=inherited) as descriptor:
            self.assertEqual(descriptor, inherited)
        with self.assertRaises(OSError):
            os.fstat(inherited)

    @requirements('S12T-STARTUP-1')
    def test_an_open_ledger_makes_the_writer_busy(self):
        ledger = LearningLedger(self.state)
        try:
            with self.assertRaisesRegex(CollectorError, 'collector writer is busy'):
                with collector_startup(self.state):
                    self.fail('startup must be refused while a ledger owns the writer')
        finally:
            ledger.close()
        with collector_startup(self.state):  # the writer is free again
            pass

    @requirements('S12T-STARTUP-1')
    def test_a_lock_held_by_another_starter_is_in_progress(self):
        other = self.open_lock()
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaisesRegex(CollectorError, 'collector startup is in progress'):
            with collector_startup(self.state):
                self.fail('startup must be refused while another starter holds the lock')

    @requirements('S12T-STARTUP-1')
    def test_a_present_endpoint_is_refused(self):
        self.state.socket.touch()  # only the existence of the path matters to the guard
        with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
            with collector_startup(self.state):
                self.fail('startup must be refused while the endpoint is present')

    def bind_socket(self):
        import socket
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(self.state.socket))
        return server

    @requirements('S12T-STARTUP-1')
    def test_a_leftover_socket_with_no_listener_is_removed_and_startup_proceeds(self):
        # A hard kill leaves the bound socket path behind; the next start, holding both locks, clears it.
        LearningLedger(self.state).close()  # D1689: a crashed collector leaves its writer lock file behind
        self.bind_socket().close()
        self.assertTrue(self.state.socket.is_socket())
        with collector_startup(self.state) as descriptor:
            self.assertGreaterEqual(descriptor, 3)
            self.assertFalse(os.path.lexists(self.state.socket))

    @requirements('S12T-STARTUP-1')
    def test_a_socket_with_a_live_listener_is_refused_and_kept(self):
        server = self.bind_socket()
        server.listen(1)
        with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
            with collector_startup(self.state):
                self.fail('startup must be refused while something listens on the endpoint')
        self.assertTrue(self.state.socket.is_socket())

    def dead_socket_at(self, path):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        server.close()
        return path

    @requirements('S12T-STARTUP-1')
    def test_a_symlink_to_a_dead_socket_is_refused_and_left_in_place(self):
        target = self.dead_socket_at(self.state.root / 'elsewhere.sock')
        self.state.socket.symlink_to(target)
        with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
            with collector_startup(self.state):
                self.fail('startup must be refused for a symlink')
        self.assertTrue(self.state.socket.is_symlink())
        self.assertTrue(target.is_socket())

    @requirements('S12T-STARTUP-1')
    def test_a_symlink_to_a_live_socket_is_refused_and_left_in_place(self):
        target = self.state.root / 'live.sock'
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(target))
        server.listen(1)
        self.state.socket.symlink_to(target)
        with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
            with collector_startup(self.state):
                self.fail('startup must be refused for a symlink')
        self.assertTrue(self.state.socket.is_symlink())
        self.assertTrue(target.is_socket())

    @requirements('S12T-STARTUP-1')
    def test_a_socket_replaced_between_inspection_and_removal_is_refused_and_left(self):
        LearningLedger(self.state).close()  # the writer lock file a crashed collector leaves behind
        self.dead_socket_at(self.state.socket)
        replacement = []
        real_connect = socket.socket.connect

        def replaced_during_probe(probe, address):
            # A new socket takes the path after the guard inspected it (the old inode is kept, so inodes differ).
            os.rename(self.state.socket, self.state.root / 'moved.sock')
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(str(self.state.socket))
            replacement.append(self.state.socket.lstat().st_ino)
            self.addCleanup(server.close)
            return real_connect(probe, address)  # refused: the old inode is gone, the new one is not listening yet

        with mock.patch.object(socket.socket, 'connect', replaced_during_probe):
            with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
                with collector_startup(self.state):
                    self.fail('startup must be refused for a replaced endpoint')
        self.assertTrue(self.state.socket.is_socket())
        self.assertEqual(replacement[0], self.state.socket.lstat().st_ino, 'the replacement was removed')
        self.assertTrue((self.state.root / 'moved.sock').is_socket())

    @requirements('S12T-STARTUP-1')
    def test_a_connect_timeout_or_other_error_is_refused_and_the_socket_kept(self):
        LearningLedger(self.state).close()  # the writer lock file is present, so only the connect error refuses
        for error in (socket.timeout('timed out'), PermissionError(13, 'denied'), OSError(5, 'io')):
            with self.subTest(error=type(error).__name__):
                self.dead_socket_at(self.state.socket)
                with mock.patch.object(socket.socket, 'connect', side_effect=error):
                    with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
                        with collector_startup(self.state):
                            self.fail('startup must be refused when the endpoint cannot be shown dead')
                self.assertTrue(self.state.socket.is_socket())
                self.state.socket.unlink()

    @requirements('S12T-STARTUP-1')
    def test_the_writer_lock_is_held_while_the_dead_socket_is_removed(self):
        LearningLedger(self.state).close()  # creates the writer lock file; the writer is free again
        self.dead_socket_at(self.state.socket)
        seen = []
        real_unlink = Path.unlink

        def unlink_checking_the_writer(path, *arguments, **options):
            if path == self.state.socket:
                other = os.open(self.state.root / 'collector.lock', os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    try:
                        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        seen.append('free')
                    except BlockingIOError:
                        seen.append('held')
                finally:
                    os.close(other)
            return real_unlink(path, *arguments, **options)

        with mock.patch.object(Path, 'unlink', unlink_checking_the_writer):
            with collector_startup(self.state):
                pass
        self.assertEqual(['held'], seen)
        # Released again before the collector is launched: the writer lock is free once the context is entered.
        with collector_startup(self.state):
            other = os.open(self.state.root / 'collector.lock', os.O_RDONLY | os.O_NOFOLLOW)
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(other)

    @requirements('S12T-STARTUP-1')
    def test_a_writer_that_appears_after_the_probe_is_refused_busy_and_the_socket_kept(self):
        from codex_agents import collector_runtime
        self.dead_socket_at(self.state.socket)
        ledger = LearningLedger(self.state)  # owns the writer
        try:
            # The probe saw the writer free; it is taken before the cleanup holds it.
            with mock.patch.object(collector_runtime, '_writer_digest', return_value=None):
                with self.assertRaisesRegex(CollectorError, 'collector writer is busy'):
                    with collector_startup(self.state):
                        self.fail('startup must be refused while a writer owns the lock')
            self.assertTrue(self.state.socket.is_socket())
        finally:
            ledger.close()

    @requirements('S12T-STARTUP-1')
    def test_a_dead_socket_is_kept_and_refused_when_there_is_no_writer_lock_file_to_hold(self):
        self.dead_socket_at(self.state.socket)
        self.assertFalse((self.state.root / 'collector.lock').exists())
        with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
            with collector_startup(self.state):
                self.fail('the endpoint cannot be cleared without holding the writer lock')
        self.assertTrue(self.state.socket.is_socket())
        # No endpoint and no lock file (a first start) still proceeds.
        self.state.socket.unlink()
        with collector_startup(self.state):
            pass

    @requirements('S12T-STARTUP-1')
    def test_a_regular_file_at_the_endpoint_is_refused_and_kept(self):
        self.state.socket.write_text('not a socket')
        with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
            with collector_startup(self.state):
                self.fail('startup must be refused for a file that is not a socket')
        self.assertTrue(self.state.socket.is_file())

    @requirements('S12T-STARTUP-1')
    def test_an_inherited_lock_that_was_released_is_refused(self):
        inherited = self.open_lock()  # never locked: the inherited lock was lost
        with self.assertRaisesRegex(CollectorError, 'collector startup lock was released'):
            with collector_startup(self.state, inherited=inherited):
                self.fail('startup must be refused for a lost lock')

    @requirements('S12T-STARTUP-1')
    def test_an_inherited_descriptor_below_three_is_invalid(self):
        for descriptor in (0, 1, 2):
            with self.assertRaisesRegex(CollectorError, 'invalid collector startup lock'):
                with collector_startup(self.state, inherited=descriptor):
                    self.fail('startup must be refused for a standard descriptor')


if __name__ == '__main__':
    unittest.main()
