"""S7 (S1-U9): a newly started collector answers its first request within one second of its sockets being up.

The real collector host is started the way the product starts it (`learning-serve`, detached, fixed environment).
The clock starts when the collector's socket and the account service's endpoint both exist, and stops when the
first answer arrives (the plain health, the project's health, and the account endpoint's own `account.project`); the process start and the ledger open are not in it (the collector's own phase timings,
`collector_startup_ms`, report those). ANALYSIS-0.4.0-e0b-v2 measured 9 to 12 ms for the plain answer on a
large ledger with a warm file cache; the 1 s bound is the requirement (S1-U9), which leaves two orders of
magnitude for a loaded machine. The wait for each socket is a wait for the file, bounded, never a fixed sleep.
"""
from tests.support import ORCHESTRATION_ROOT, SHORT_TMP, owner_state_environment  # noqa: F401  (bootstraps the import path)
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_framework import requirements
from tests.learning_support import generate_test_owner_key
from codex_agents.account_api import (
    ACCOUNT_PROTOCOL_VERSION, AccountRequest, decode_account_response, encode_account_request)
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST, CollectorClient
from codex_agents.collector_contracts import CollectorError
from codex_agents.collector_paths import CollectorPaths
from codex_agents.host_paths import PYTHON_ISOLATION_FLAGS
from codex_agents.hosts import OWNER_CLIENT
from codex_agents.learning_store import LearningLedger, LearningState, authorize_collector_runtime
from codex_agents.service_enrollment import (
    EnrollmentError, account_endpoint_path, enrollment_preamble, proof_directory, read_capability)

FIRST_RESPONSE_SECONDS = 1.0  # S1-U9
SOCKETS_UP_SECONDS = 30  # a bound on the wait for the sockets (process start included), not part of the budget


@unittest.skipUnless((sys.platform.startswith('linux') or (sys.platform == 'darwin' and Path('/usr/bin/sandbox-exec').is_file())),
                     'account signature workers need the reviewed macOS sandbox')
class CollectorFirstResponseTests(unittest.TestCase):
    __why_not_scenario__ = "The real collector host process and its sockets; no model launch is involved."

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=SHORT_TMP, prefix='s7fr')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.state = LearningState(self.base / 'state')
        authorize_collector_runtime(self.state, ORCHESTRATION_ROOT / 'cli.py')
        _, public = generate_test_owner_key(self.base)
        self.state.install_owner_public_key(public)
        self.root = self.base / 'project'
        (self.root / '.git').mkdir(parents=True)
        ledger = LearningLedger(self.state)
        try:
            self.project_id = ledger.register_project(self.root)
        finally:
            ledger.close()  # The collector process owns the ledger from here.
        self.paths = CollectorPaths(self.state.root)
        self.account = account_endpoint_path(self.paths)

    @requirements('RS-B-B4t-1', 'RS-B-B4t-10')
    def test_current_collector_confirms_writer_identity_and_releases_startup_lock(self):
        import fcntl
        import hashlib

        process = self.start_collector()
        self.wait_for_sockets(process)
        health = self.first_answer(CollectorClient(self.paths.socket))
        stamp = self.state.lock.read_bytes()
        self.assertEqual(64, len(stamp))
        self.assertEqual(hashlib.sha256(stamp).hexdigest(), health.get('writer_digest'))
        with (self.state.root / 'collector-start.lock').open('rb') as startup:
            fcntl.flock(startup, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.state.lock.open('rb') as writer, self.assertRaises(BlockingIOError):
            fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)

    @requirements('RS-B-B4t-1', 'RS-B-B4t-10')
    def test_protected_launch_survives_interrupted_acknowledgement_without_replacement(self):
        """Real current build, private account, seeded authorized record. No old service."""
        from types import SimpleNamespace
        from unittest import mock
        from codex_agents.collector_client import PACKAGE_VERSION
        from codex_agents.learning_contracts import keyed_digest
        from codex_agents.takeover_journal import TakeoverJournal
        from codex_agents.takeover_owner import OwnerOperations, run_owner_takeover
        from codex_agents.update_takeover import TakeoverError
        from tests.helper_pins import pin_helpers
        from tests.test_b4t_takeover import Cut

        from tests.test_host_commands import install_package
        from codex_agents import host_paths, installed_helpers
        from codex_agents.collector_paths import default_state_root

        # SHORT_TMP is outside the driver's lazy fixture root. Use the
        # explicit disposable installation instead of trusting an empty project.
        home = self.base / 'home'
        home.mkdir()
        install_package(self.root)
        with mock.patch.object(host_paths, 'account_home', lambda: home):
            LearningState(default_state_root())
        pin_helpers(self, authority={'home': home, 'project': self.root})
        with installed_helpers.protected_helper('cli.py', self.root) as entry_path:
            self.assertTrue(Path(entry_path).is_file())
        journal = TakeoverJournal(self.state.root)
        intent = dict(project_id=self.project_id, root_digest=keyed_digest(self.state.digest_key(), str(self.root)),
                      successor=dict(version=PACKAGE_VERSION, digest=COLLECTOR_RUNTIME_DIGEST),
                      predecessor_collector=None, predecessor_service=None,
                      prior_authorization=self.state.collector_authorization.read_bytes())
        original = journal.phase(journal.create(intent, []), 'authorized')
        processes = []
        diagnostic = self.enterContext(tempfile.TemporaryFile(dir=self.base))
        spawn = subprocess.Popen

        def observe(command, **kwargs):
            if 'learning-serve' not in command:
                return spawn(command, **kwargs)
            self.assertEqual(1, len(kwargs['pass_fds']))
            self.assertEqual(str(kwargs['pass_fds'][0]), command[command.index('--startup-lock-fd') + 1])
            self.assertNotEqual(ORCHESTRATION_ROOT / 'cli.py', Path(command[6]))
            self.assertEqual(str(self.state.root), command[command.index('--state-root') + 1])
            kwargs["stderr"] = diagnostic
            # D1761: the collector re-executes itself, which the native-spawn guard refuses while the account has no owner
            # state (a CI runner); it reads this test's prepared account. The guard is untouched.
            kwargs["env"] = {**kwargs["env"], **owner_state_environment(self)}
            process = spawn(command, **kwargs)
            processes.append(process)
            self.addCleanup(self.stop_owned_collector, process)
            # Preserve our ability to reap the exact child after the production
            # launcher gives up its detached handle.
            return SimpleNamespace(poll=process.poll)

        def installed():
            owner = OwnerOperations(self.state, ORCHESTRATION_ROOT / 'cli.py', self.root, journal.read)
            return run_owner_takeover(owner, action='installed')

        with mock.patch.object(subprocess, 'Popen', observe):
            with mock.patch.object(TakeoverJournal, 'phase', side_effect=Cut), self.assertRaises(Cut):
                try:
                    installed()
                except TakeoverError as failure:
                    diagnostic.seek(0)
                    self.fail((len(processes), type(failure.__context__).__name__, str(failure.__context__),
                               diagnostic.read(1024)))
            self.assertEqual(original, journal.read())
            self.assertEqual(1, len(processes))
            self.assertIsNone(processes[0].poll())
            health = CollectorClient(self.paths.socket).health()
            self.assertEqual('running', health['account_services'])
            self.assertEqual('installed', installed()['phase'])
            committed = journal.path.read_bytes()
            entry = self.root / '.codex/orchestration/cli.py'
            content = entry.read_bytes()
            try:
                entry.write_bytes(content + b'\n')
                with self.assertRaises(TakeoverError):
                    installed()
                self.assertEqual(committed, journal.path.read_bytes())
            finally:
                entry.write_bytes(content)
            self.assertEqual('installed', installed()['phase'])
            self.assertEqual(1, len(processes))
            self.assertIsNone(processes[0].poll())
            self.assertEqual(health['writer_digest'], CollectorClient(self.paths.socket).health()['writer_digest'])

    @staticmethod
    def stop_owned_collector(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(10)

    def start_collector(self):
        """The product's own start: `learning-serve` through the checked CLI, detached, with a fixed environment."""
        process = subprocess.Popen(
            [sys.executable, *PYTHON_ISOLATION_FLAGS, str(ORCHESTRATION_ROOT / 'cli.py'), 'learning-serve',
             '--state-root', str(self.paths.root)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd='/', close_fds=True,
            # D1761: plus this test's prepared account (the collector's self re-exec needs an owner state, a CI runner has none).
            env={'PATH': os.defpath, 'xcrun_nocache': '1', **owner_state_environment(self)}, start_new_session=True)

        def stop():
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(30)
                except subprocess.TimeoutExpired:
                    process.kill()  # this exact process, started here; never a pattern
                    process.wait(10)
        self.addCleanup(stop)
        return process

    def wait_for_sockets(self, process):
        """Return the monotonic time at which the collector's socket and the account endpoint both exist."""
        end = time.monotonic() + SOCKETS_UP_SECONDS
        while not (self.paths.socket.exists() and self.account.exists()):
            self.assertIsNone(process.poll(), 'the collector ended before its sockets were up')
            self.assertLess(time.monotonic(), end, 'the collector sockets did not appear')
            time.sleep(0.001)  # waiting for a file another process makes; nothing here proves timing
        return time.monotonic()

    def first_answer(self, client, *, project=None):
        """Ask until one answer arrives (a refused connection before the listener is up is retried); the answer."""
        end = time.monotonic() + 10
        while True:
            try:
                return client.health(project)
            except CollectorError as error:
                if error.code == 'ledger_busy' or time.monotonic() >= end:
                    raise
                time.sleep(0.001)

    def first_account_answer(self):
        """The first answer of the account endpoint (`account.project`, the owner terminal's read, as the CLI sends it).

        The enrolment key is published and the listener accepts only once the account services are fully up, so a
        request that finds either missing is made again, whole, with a fresh single-use proof; the answer, decoded."""
        end = time.monotonic() + 10
        while True:
            request = AccountRequest(ACCOUNT_PROTOCOL_VERSION, 'account.project', 'first-response', self.project_id,
                                     COLLECTOR_RUNTIME_DIGEST, {})
            frame = encode_account_request(request)
            try:
                key = read_capability(self.paths, None, 'account')
                line = enrollment_preamble(key, 'account', OWNER_CLIENT, 1, frame, proof_directory(self.account),
                                           subject=str(self.root))
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(5)
                    client.connect(str(self.account))
                    client.sendall(line + b'\n' + frame + b'\n')
                    received = bytearray()
                    while b'\n' not in received:
                        chunk = client.recv(65_536)
                        if not chunk:
                            break
                        received.extend(chunk)
                if received:
                    return decode_account_response(bytes(received).split(b'\n', 1)[0], request)
            except (EnrollmentError, OSError):
                pass
            self.assertLess(time.monotonic(), end, 'the account endpoint never answered')
            time.sleep(0.001)

    @requirements('S1-U9')
    def test_S1_U9_first_account_answer_comes_within_one_second_of_the_sockets_being_up(self):
        process = self.start_collector()
        up = self.wait_for_sockets(process)
        answer = self.first_account_answer()
        elapsed = time.monotonic() - up
        self.assertEqual(self.project_id, answer['project_id'])
        self.assertLess(elapsed, FIRST_RESPONSE_SECONDS, f'first account answer took {elapsed:.3f} s')

    @requirements('S1-U9')
    def test_S1_U9_first_answer_comes_within_one_second_of_the_sockets_being_up(self):
        process = self.start_collector()
        up = self.wait_for_sockets(process)
        health = self.first_answer(CollectorClient(self.paths.socket, timeout=5))
        elapsed = time.monotonic() - up
        self.assertTrue(health['ok'], health)
        self.assertLess(elapsed, FIRST_RESPONSE_SECONDS, f'first health took {elapsed:.3f} s')

    @requirements('S1-U9')
    def test_S1_U9_first_project_answer_comes_within_one_second_of_the_sockets_being_up(self):
        process = self.start_collector()
        up = self.wait_for_sockets(process)
        health = self.first_answer(CollectorClient(self.paths.socket, timeout=5), project=self.root)
        elapsed = time.monotonic() - up
        self.assertTrue(health['ok'], health)
        self.assertNotIn('ledger_busy', health)
        self.assertEqual('active', health['ingestion']['registered_project_state'])
        self.assertLess(elapsed, FIRST_RESPONSE_SECONDS, f'first project health took {elapsed:.3f} s')


if __name__ == '__main__':
    unittest.main()
