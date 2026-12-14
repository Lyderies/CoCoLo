"""S12T-STARTUP-1: refusals of the collector_startup guard that need a real endpoint socket.

Moved unchanged from test_collector_startup_guard.CollectorStartupGuardTests (D1690): these tests start a process or open a socket, so they run in the
integration layer (the unit/component layer guard refuses both). The fixtures are inherited from the original class;
every other inherited test is masked here and keeps running in test_collector_startup_guard.
"""
import unittest
from tests import test_collector_startup_guard as base
import socket
from pathlib import Path
from unittest import mock

from test_framework import requirements
import fcntl
import os
from codex_agents.collector_contracts import CollectorError
from codex_agents.collector_runtime import collector_startup
from codex_agents.learning_store import LearningLedger


class CollectorStartupGuardSocketTests(base.CollectorStartupGuardTests):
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
    def test_a_leftover_socket_with_no_listener_is_removed_and_startup_proceeds(self):
        # A hard kill leaves the bound socket path behind; the next start, holding both locks, clears it.
        LearningLedger(self.state).close()  # D1689: a crashed collector leaves its writer lock file behind
        self.bind_socket().close()
        self.assertTrue(self.state.socket.is_socket())
        with collector_startup(self.state) as descriptor:
            self.assertGreaterEqual(descriptor, 3)
            self.assertFalse(os.path.lexists(self.state.socket))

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
    def test_a_socket_with_a_live_listener_is_refused_and_kept(self):
        LearningLedger(self.state).close()  # D1692: the writer lock file a crashed collector leaves behind, so the endpoint branch under test decides
        server = self.bind_socket()
        server.listen(1)
        with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
            with collector_startup(self.state):
                self.fail('startup must be refused while something listens on the endpoint')
        self.assertTrue(self.state.socket.is_socket())

    @requirements('S12T-STARTUP-1')
    def test_a_symlink_to_a_dead_socket_is_refused_and_left_in_place(self):
        LearningLedger(self.state).close()  # D1692: the writer lock file a crashed collector leaves behind, so the endpoint branch under test decides
        target = self.dead_socket_at(self.state.root / 'elsewhere.sock')
        self.state.socket.symlink_to(target)
        with self.assertRaisesRegex(CollectorError, 'collector endpoint is still present'):
            with collector_startup(self.state):
                self.fail('startup must be refused for a symlink')
        self.assertTrue(self.state.socket.is_symlink())
        self.assertTrue(target.is_socket())

    @requirements('S12T-STARTUP-1')
    def test_a_symlink_to_a_live_socket_is_refused_and_left_in_place(self):
        LearningLedger(self.state).close()  # D1692: the writer lock file a crashed collector leaves behind, so the endpoint branch under test decides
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


for _name in unittest.TestLoader().getTestCaseNames(base.CollectorStartupGuardTests):
    if _name not in vars(CollectorStartupGuardSocketTests):
        setattr(CollectorStartupGuardSocketTests, _name, None)
