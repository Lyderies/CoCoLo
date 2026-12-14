"""C3: one stop action for every reason, and "gone" asked of the OS (PLAN-0.4.0-supervisor-slices.md, C3).

Requirements (RS-2 and RS-6 for the child process, RS-C-5, RS-C-7, RS-C-12, gaps C1, C8, C10), container
mode only (behind C2's switch; the process mode is unchanged):
- C3-1 One stop action: every reason a run is stopped for (the liveness clock's startup and work silence,
  absolute deadline, cancel and monitor unavailable; the bridge's own deadline and end; the service closing;
  the detached watchdog) stops the run's container through `container_runtime.stop` (SIGTERM, the grace,
  SIGKILL to every process in it, removal), and the journal records which reason stopped it first.
  Stops of one container never overlap: a stop already under way is joined, a container proven gone is
  never stopped again.
- C3-2 Gone, never claimed falsely: `gone` only when the OS says so; anything else (still running, a
  populated cgroup, podman unreachable) is `stop_failed`: the run is not confirmed clean, so its slot stays
  held and nothing is released.
- C3-3 A failed stop is tried again with back-off (STOP_RETRY_SECONDS doubling to STOP_RETRY_MAX_SECONDS)
  while the service runs; once the OS says gone the run is confirmed clean and its normal release goes on.
- C3-4 Status: the project's run containers counted by state, each `stop_failed` with its reason, detail
  and attempts, a plain summary, and an owner alert (the status's attention list) naming the container
  and how to end it by hand.
- C3-5 A live service settles its own ended runs: a failed run with an admitted claim whose container is
  gone is settled with the account (`settle_lost_run`), its entry `settled` and its preparation given
  back, without waiting for the service to stop; never a run on its normal path, never one whose
  container is not gone. At the service's own stop, its containers not yet gone are stopped once more
  (`service_close`) and those gone settled; another instance's entries are left to recovery (C4).
- C3-6 The detached watchdog, retargeted: in container mode it stops the container through
  `container_runtime.stop` when the service that launched it has died, and leaves it to the live
  service otherwise. Decision 49 (ANALYSIS-0.4.0-container-stop.md): the watchdog is a thin dead man's switch
  (ONE call of the stop tool inside a 17 s total, a written result, the run label checked first, distinct exit
  codes, nothing retried, no helper process or thread) and the stop tool owns every cleanup (CS-1..CS-6, tested in
  test_container_runtime.py and, for a watchdog killed mid-stop, here).

The real-podman tests run only with podman, its machine and python:3.12-slim present (never pulled);
they create containers named `cocolo-test-*` with a per-test project label and remove exactly those.
"""
from __future__ import annotations

from concurrent.futures import Future
from types import SimpleNamespace
from test_framework import requirements
from tests.login_identity_support import PLACEHOLDER, fixture_bind_identity, install_after_observer
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock
from tests.helper_pins import pin_engine, engine_bootstrap

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT, REPOSITORY_ROOT, SHORT_TMP
from tests import real_probe
from tests.test_container_launch_journal import (BRIDGE, CONTAINER_PROJECT, HANDLE, OTHER_BRIDGE, PROJECT,
                                                 TimeoutPodman, claiming_run, deadline_ms, driver, private_folder,
                                                 reviewed_fixture, write_intent)
from tests.test_container_runtime import FakeClock, FakeHostFiles, REAL_IMAGE, REAL_PODMAN, REAL_SKIP_REASON

from codex_agents import bridge, container_launch, launch_journal, process_tree
from codex_agents.host_paths import PYTHON_ISOLATION_FLAGS
from codex_agents import container_runtime as cr
from codex_agents.codex_worker import CodexWorkerLimits, CodexWorkerPool
from codex_agents.launch_journal import JournalError, LaunchJournal
from codex_agents.liveness_clock import LIVENESS_STOP_REASONS
from codex_agents.owned_execution import ExecutionCustodyError, OwnedExecutionKey, OwnedExecutionRegistry

# The bridge's abort for each stop the liveness clock (or the cancel) asks for.
ABORTS = {'cancel_requested': 'cancelled', 'absolute_deadline': 'timed_out', 'startup_silence': 'startup_silence',
          'work_silence': 'work_silence', 'monitor_unavailable': 'monitor_unavailable'}
# Stands in for the attached container output: runs while the fake container runs.
WAIT_WHILE_RUNNING = 'import os, sys, time\nwhile os.path.exists(sys.argv[1]):\n    time.sleep(0.02)\n'


class RunningPodman(TimeoutPodman):
    """The fake podman; each running container is a flag file its attach stand-in waits on."""

    def __init__(self, host, folder):
        super().__init__(host)
        self.folder = folder

    def flag(self, name):
        return os.path.join(self.folder, name + '.running')

    def _run(self, container):
        super()._run(container)
        Path(self.flag(container.name)).touch()

    def _end(self, container, code):
        super()._end(container, code)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.flag(container.name))


def stop_launcher(test, *, grace_seconds=1):
    """A launcher over the running fake podman; its back-off clock is the test's fake clock."""
    from tests.helper_pins import pin_helpers
    pin_helpers(test)
    root = private_folder(test)
    test.workspace = os.path.join(root, 'workspace')
    os.mkdir(test.workspace)
    test.seccomp = os.path.join(root, 'seccomp.json')
    Path(test.seccomp).write_bytes((Path(cr.__file__).parent / 'child-seccomp.json').read_bytes())
    test.host = FakeHostFiles()
    test.podman = RunningPodman(test.host, root)
    test.clock = FakeClock()
    runtime = cr.ContainerRuntime(CONTAINER_PROJECT, runner=test.podman, host_files=test.host,
                                  monotonic=test.clock.monotonic, sleep=test.clock.sleep,
                                  **reviewed_fixture(test, root))
    test.journal = LaunchJournal(Path(root) / 'launches')
    test.addCleanup(test.journal.release)
    config = container_launch.ContainerLaunchConfig(image='python@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', seccomp_profile=test.seccomp,
                                                    grace_seconds=grace_seconds)

    def attach(started):
        return [sys.executable, '-I', '-B', '-c', WAIT_WHILE_RUNNING, test.podman.flag(started.name)]

    launcher = container_launch.ContainerLauncher(runtime, test.journal, config, attach=attach,
                                                  clock=test.clock.monotonic)
    test.addCleanup(launcher.close)
    return launcher


def wait_until(predicate, seconds=15.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class BridgeRun:
    """One bridge run of the registry's ticket on its own worker thread; the test thread supervises it."""

    def __init__(self, test, registry, ticket, *, command=('python3', '-c', 'pass'), deadline=30.0):
        self.test, self.registry, self.ticket = test, registry, ticket
        self.command, self.deadline, self.outcome = list(command), deadline, {}
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.supervisor = registry.handoff(ticket, self.thread)

    def _run(self):
        self.outcome.update(bridge.run_child(self.command, environment={'PATH': os.defpath},
                                             cwd=Path(self.test.workspace), deadline_seconds=self.deadline,
                                             on_frame=lambda frame: None, _execution=self.ticket))

    def start(self):
        self.thread.start()
        self.test.assertTrue(wait_until(lambda: self.supervisor.snapshot()['state'] == 'active'),
                             'the run did not start: %r' % (self.outcome,))
        return self

    def join(self, seconds=30.0):
        self.thread.join(seconds)
        self.test.assertFalse(self.thread.is_alive(), 'the bridge run did not end')
        return self.outcome


class ContainerStopCase(unittest.TestCase):
    """A registry whose runs are launched in containers over the running fake podman."""

    def setUp(self):
        self.launcher = stop_launcher(self)
        self.token = write_intent(self.launcher)
        self.journal.admitted(self.token, BRIDGE, deadline_ms())
        self.registry = OwnedExecutionRegistry()
        self.registry.launch_journal = self.journal
        self.registry.container_launch = self.launcher
        self.ticket = self.registry.issue(OwnedExecutionKey(PROJECT, 'b' * 64, 'run:' + 'c' * 64, BRIDGE),
                                          deadline_ns=time.monotonic_ns() + 60_000_000_000, run_handle=HANDLE)

    def entry(self):
        return self.journal.entry(self.token)

    def name(self):
        return self.entry()['container_name']

    def stops_of(self, name):
        return [call for call in self.podman.commands('stop') if call[-1] == name]

    def bridge_run(self, **options):
        return BridgeRun(self, self.registry, self.ticket, **options)

    def confirmed(self, run):
        return run.supervisor.snapshot()['cleanup_confirmed']


# --------------------------------------------------------------------------------------------
# C3-1 One stop action, for every reason
# --------------------------------------------------------------------------------------------

class EveryReasonTests(ContainerStopCase):
    def test_every_liveness_reason_stops_the_container_through_the_one_stop_action(self):
        self.assertEqual(set(ABORTS), set(LIVENESS_STOP_REASONS))
        self.assertTrue(set(LIVENESS_STOP_REASONS) <= launch_journal.CONTAINER_STOP_REASONS)
        for reason in sorted(LIVENESS_STOP_REASONS):
            with self.subTest(reason=reason):
                self.setUp()
                run = self.bridge_run().start()
                name = self.name()
                self.assertEqual('started', self.entry()['state'])
                self.assertEqual([], self.stops_of(name))
                run.supervisor.request_stop(reason)
                outcome = run.join()
                self.assertEqual(ABORTS[reason], outcome['abort'])
                # SIGTERM, the grace (the launcher's), then the kill and removal: podman's stop, then rm.
                self.assertEqual([('stop', '--time=1', name)], self.stops_of(name))
                self.assertIn(('rm', '--force', '--time=0', name), self.podman.commands('rm'))
                self.assertNotIn(name, self.podman.containers)
                entry = self.entry()
                self.assertEqual(('gone', reason, 1), (entry['state'], entry['stop_reason'], entry['stop_attempts']))
                # Proven gone, so the run is confirmed clean and may be released.
                self.assertTrue(self.confirmed(run))
                self.assertEqual(BRIDGE, self.registry.key(self.ticket, cleaned=True).bridge_run_id)

    def test_a_repeated_request_never_stops_the_container_twice(self):
        run = self.bridge_run().start()
        name = self.name()
        for _ in range(5):  # the liveness loop asks again on every synchronization
            run.supervisor.request_stop('work_silence')
        run.join()
        self.assertEqual(1, len(self.stops_of(name)))
        self.assertEqual(('gone', 'work_silence', 1),
                         (self.entry()['state'], self.entry()['stop_reason'], self.entry()['stop_attempts']))

    def test_the_bridges_own_deadline_is_the_absolute_deadline(self):
        run = self.bridge_run(deadline=0.5).start()
        name = self.name()
        self.assertEqual('timed_out', run.join()['abort'])
        self.assertEqual(1, len(self.stops_of(name)))
        self.assertEqual(('gone', 'absolute_deadline'), (self.entry()['state'], self.entry()['stop_reason']))
        self.assertTrue(self.confirmed(run))

    def test_a_run_that_ends_by_itself_is_stopped_the_same_way(self):
        run = self.bridge_run().start()
        name = self.name()
        os.unlink(self.podman.flag(name))  # its output ends (the fake container itself still "runs")
        self.assertIsNone(run.join()['abort'])
        self.assertEqual([('stop', '--time=1', name)], self.stops_of(name))
        self.assertEqual(('gone', 'run_ended'), (self.entry()['state'], self.entry()['stop_reason']))
        self.assertTrue(self.confirmed(run))

    def test_the_service_closing_stops_its_runs_as_service_close(self):
        run = self.bridge_run().start()
        self.registry.closing()
        run.supervisor.request_stop()  # what the worker pool's close asks of every run
        self.assertEqual('cancelled', run.join()['abort'])
        self.assertEqual(('gone', 'service_close'), (self.entry()['state'], self.entry()['stop_reason']))
        self.assertTrue(self.confirmed(run))

    def test_closing_the_worker_pool_marks_its_registry_closing(self):
        registry = OwnedExecutionRegistry()
        pool = CodexWorkerPool(registry, CodexWorkerLimits(1, 16 * 1_048_576))
        self.assertFalse(registry.is_closing)
        pool.close()
        self.assertTrue(registry.is_closing)

    def test_a_stop_asked_while_the_container_is_starting_stops_it_once_it_exists(self):
        original = self.launcher.start
        created, asked = threading.Event(), threading.Event()

        def start(*args, **kwargs):
            started = original(*args, **kwargs)
            created.set()
            asked.wait(10)  # the stop arrives before the registry has the container
            return started

        with mock.patch.object(self.launcher, 'start', side_effect=start):
            run = BridgeRun(self, self.registry, self.ticket)
            run.thread.start()
            self.assertTrue(created.wait(10))
            run.supervisor.request_stop('cancel_requested')
            asked.set()
            outcome = run.join()
        self.assertEqual('cancelled', outcome['abort'])
        self.assertEqual(('gone', 'cancel_requested'), (self.entry()['state'], self.entry()['stop_reason']))
        self.assertNotIn(self.name(), self.podman.containers)
        # Its local output reader was stopped before it was ever tracked, so (as in the process mode)
        # the execution is not confirmed clean here; the gone container lets the driver settle it.
        self.assertFalse(self.confirmed(run))

    def test_a_stop_under_way_is_joined_not_repeated(self):
        started = container_launch.StartedContainer(self.token, self.journal.entry(self.token)['container_name'],
                                                    '', '')
        gate, entered = threading.Event(), threading.Event()

        def slow_stop(*args, **kwargs):
            entered.set()
            gate.wait(10)
            return cr.StopResult('gone', 'the container no longer exists')

        with mock.patch.object(self.launcher.runtime, 'stop', side_effect=slow_stop) as stop:
            future = self.launcher.request_stop(started, 'startup_silence')
            self.assertTrue(entered.wait(10))
            joined = []
            joiner = threading.Thread(target=lambda: joined.append(self.launcher.stop(started, 'run_ended')))
            joiner.start()
            time.sleep(0.1)
            self.assertEqual([], joined)  # waits for the stop under way
            gate.set()
            joiner.join(10)
            self.assertTrue(future.result(10))
        self.assertEqual([True], joined)
        self.assertEqual(1, stop.call_count)
        self.assertEqual(('gone', 'startup_silence', 1),
                         (self.entry()['state'], self.entry()['stop_reason'], self.entry()['stop_attempts']))
        # Proven gone: never stopped again.
        self.assertTrue(self.launcher.stop(started, 'service_close', now=True))
        self.assertEqual([], self.podman.commands('stop'))

    def test_a_refused_launch_records_its_stop_reason(self):
        self.podman.reported_timeout = 0
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.launcher.start(BRIDGE, ('python3', '-c', 'pass'), workspace=self.workspace, run_tag='0' * 32,
                                deadline_ns=time.monotonic_ns() + 30_000_000_000)
        self.assertEqual(('gone', 'launch_refused'), (self.entry()['state'], self.entry()['stop_reason']))

    def test_the_journal_takes_only_known_reasons_and_keeps_the_first(self):
        self.journal.started(self.token, 'a' * 64, '/machine.slice/libpod-x.scope')
        with self.assertRaises(JournalError):
            self.journal.stopping(self.token, 'because')
        self.journal.stopping(self.token, 'work_silence')
        self.journal.stopped(self.token, False, 'not gone')
        self.journal.stopping(self.token, 'service_close')
        entry = self.entry()
        self.assertEqual(('stopping', 'work_silence', 2), (entry['state'], entry['stop_reason'], entry['stop_attempts']))
        # A stop interrupted part way (its service died) may be tried again.
        self.journal.stopping(self.token, 'service_close')
        self.assertEqual(3, self.entry()['stop_attempts'])


# --------------------------------------------------------------------------------------------
# C3-2 stop_failed holds the slot; C3-3 retried with back-off; C3-4 status and the owner alert
# --------------------------------------------------------------------------------------------

class StopFailedTests(ContainerStopCase):
    def failed_run(self, reason='work_silence'):
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        run = self.bridge_run().start()
        run.supervisor.request_stop(reason)
        self.assertEqual(ABORTS[reason], run.join()['abort'])
        return run

    def test_a_container_still_running_after_the_kill_is_stop_failed_and_keeps_its_slot(self):
        run = self.failed_run()
        entry = self.entry()
        self.assertEqual(('stop_failed', 'work_silence', 1), (entry['state'], entry['stop_reason'],
                                                              entry['stop_attempts']))
        self.assertIn('hold its slot', entry['stop_detail'])
        self.assertIn(entry['container_name'], self.podman.containers)
        # Not confirmed clean: no release can start for it.
        self.assertFalse(self.confirmed(run))
        with self.assertRaises(ExecutionCustodyError):
            self.registry.key(self.ticket, cleaned=True)
        with self.assertRaises(ExecutionCustodyError):
            self.registry.acknowledge_release(self.ticket)

    def test_podman_unreachable_is_stop_failed_never_gone(self):
        run = self.bridge_run().start()
        self.podman.unreachable = True
        run.supervisor.request_stop('monitor_unavailable')
        run.join()
        entry = self.entry()
        self.assertEqual('stop_failed', entry['state'])
        self.assertIn('not reachable', entry['stop_detail'])
        self.assertFalse(self.confirmed(run))

    def test_a_failed_stop_is_retried_with_back_off_until_the_os_says_gone(self):
        run = self.failed_run()
        name = self.name()
        stops = lambda: len(self.stops_of(name))  # noqa: E731
        self.assertEqual(1, stops())
        self.assertEqual(0, self.launcher.retry_stops())  # not due yet
        self.assertEqual(1, stops())
        delays = []
        for attempt in range(2, 6):
            delay = container_launch.stop_retry_delay(attempt - 1)
            delays.append(delay)
            self.clock.now += delay - 0.5
            self.assertEqual(0, self.launcher.retry_stops())
            self.clock.now += 0.5
            self.assertEqual(1, self.launcher.retry_stops())
            self.assertEqual(attempt, stops())
            self.assertEqual(('stop_failed', attempt), (self.entry()['state'], self.entry()['stop_attempts']))
            self.assertFalse(self.confirmed(run))
        self.assertEqual([container_launch.STOP_RETRY_SECONDS * 2 ** n for n in range(4)], delays)
        self.assertEqual(container_launch.STOP_RETRY_MAX_SECONDS, container_launch.stop_retry_delay(40))
        # The container goes: the next retry proves it, and the run is confirmed clean by itself.
        self.podman.stop_does_nothing = self.podman.rm_fails = False
        self.clock.now += container_launch.stop_retry_delay(5)
        self.assertEqual(1, self.launcher.retry_stops())
        self.assertEqual(('gone', 'work_silence', 6), (self.entry()['state'], self.entry()['stop_reason'],
                                                      self.entry()['stop_attempts']))
        self.assertNotIn(name, self.podman.containers)
        self.assertTrue(self.confirmed(run))
        self.assertEqual(BRIDGE, self.registry.key(self.ticket, cleaned=True).bridge_run_id)
        # Nothing is left to retry.
        self.clock.now += container_launch.STOP_RETRY_MAX_SECONDS
        self.assertEqual(0, self.launcher.retry_stops())

    def test_status_counts_the_containers_by_state_and_names_each_stop_failed(self):
        self.failed_run('startup_silence')
        name = self.name()
        other = write_intent(self.launcher)  # a second run, not yet started
        holds = launch_journal.container_holds(self.journal.directory)
        self.assertEqual({'intent': 1, 'started': 0, 'stopping': 0, 'gone': 0, 'stop_failed': 1}, holds['counts'])
        [failed] = holds['stop_failed']
        self.assertEqual((name, 'startup_silence', 1), (failed['container'], failed['reason'], failed['attempts']))
        self.assertIn('hold its slot', failed['detail'])
        self.assertGreaterEqual(failed['age_ms'], 0)
        self.assertIn('1 could not be stopped', holds['summary'])
        [line] = holds['attention']
        self.assertIn(name, line)
        self.assertIn('could not be stopped', line)
        self.assertIn('slot stays held', line)
        self.assertIn('podman rm --force ' + name, line)
        self.assertNotIn('Traceback', line)
        # A settled entry is no longer counted.
        self.journal.remove(other)
        self.assertEqual(0, launch_journal.container_holds(self.journal.directory)['counts']['intent'])

    def test_status_is_empty_without_a_journal(self):
        holds = launch_journal.container_holds(Path(self.journal.directory) / 'missing')
        self.assertEqual({'intent': 0, 'started': 0, 'stopping': 0, 'gone': 0, 'stop_failed': 0}, holds['counts'])
        self.assertEqual(([], []), (holds['stop_failed'], holds['attention']))

    def test_learning_status_shows_the_holds_and_alerts_the_owner(self):
        from codex_agents import client_runtime
        from codex_agents.learning_store import LearningState, authorize_collector_runtime
        self.failed_run('absolute_deadline')
        name = self.name()
        base = Path(private_folder(self))
        state = LearningState(base / 'state')
        authorize_collector_runtime(state, ORCHESTRATION_ROOT / 'cli.py')
        project = base / 'project'
        (project / '.git').mkdir(parents=True)
        project_id = 'prj_' + 'a' * 32
        launches = Path(state.root) / 'projects' / project_id / 'launches'
        launches.parent.mkdir(parents=True, mode=0o700)
        os.mkdir(launches, 0o700)
        for path in Path(self.journal.directory).glob('lnc_*.json'):
            target = launches / path.name
            target.write_bytes(path.read_bytes())
            os.chmod(target, 0o600)
        owner = mock.Mock()
        owner.owner_key.return_value = {'state': 'present', 'fingerprint': 'f', 'replacements': 0,
                                        'last_replaced_at_ms': None}
        with mock.patch.object(client_runtime, '_account_target', return_value=(project_id, 'e')), \
                mock.patch.object(client_runtime, 'enroll_clients'), \
                mock.patch.object(client_runtime, 'AccountClient', return_value=owner), \
                mock.patch.object(client_runtime.CollectorClient, 'health',
                                  side_effect=client_runtime.CollectorError('x')):
            report = client_runtime.status_client(state.root, project)
        self.assertEqual(1, report['container_holds']['counts']['stop_failed'])
        self.assertEqual('absolute_deadline', report['container_holds']['stop_failed'][0]['reason'])
        alert = [line for line in report['account_health']['attention'] if name in line]
        self.assertEqual(1, len(alert), report['account_health'])
        self.assertIn('could not be stopped', alert[0])


# --------------------------------------------------------------------------------------------
# C3-5 A live service settles its own ended runs
# --------------------------------------------------------------------------------------------

class Immediately:
    """Stands in for the driver's helper thread: runs each call at once."""

    def __init__(self):
        self.calls = []

    def submit(self, function, *args):
        self.calls.append((function, args))
        future = Future()
        try:
            future.set_result(function(*args))
        except Exception as error:  # noqa: BLE001 - the future carries it, as a real executor's does
            future.set_exception(error)
        return future

    def shutdown(self, **_):
        pass


@requirements('U18-I2', why_not_scenario='Real own-ended driver and identity decisions with injected account transport.')
class OwnEndedRunTests(unittest.TestCase):
    def setUp(self):
        self.driver = driver(self)
        self.driver._sweeper = Immediately()
        self.driver._settle_entry = mock.Mock(return_value={'state': 'settled'})
        self.driver._runs = {}
        self.observations = install_after_observer(self, self.driver, self.driver._containers, self.journal)
        from codex_agents.login_store import LoginStore
        store = LoginStore(self.driver._containers.runtime.state_root)
        fixture_bind_identity(store, 'codex', 'reader', PLACEHOLDER)

    def admitted_run(self, *, state='failed', container='gone', bridge_run_id=BRIDGE, reason='startup_silence'):
        """A run of this service whose claim the account admitted, with its container entry in that state."""
        run = claiming_run()
        self.driver._advance(run)  # its intent, then the claim
        run.key = (HANDLE[:-1] + str(len(self.driver._runs)), 1)
        token = run.launch_token
        self.journal.admitted(token, bridge_run_id, deadline_ms())
        self.journal.bind_identity_observation(token, 'codex', 'reader', PLACEHOLDER)
        run.prospective = SimpleNamespace(route={'provider': 'codex'})
        if container != 'intent':
            self.journal.started(token, 'a' * 64, '/machine.slice/libpod-x.scope')
            if container in ('gone', 'stop_failed'):
                self.journal.stopping(token, reason)
                self.journal.stopped(token, container == 'gone', 'the container no longer exists'
                                     if container == 'gone' else 'not gone 10 s after the kill; hold its slot')
        if container == 'gone':
            self.driver._containers.restore_observation(token)
        run.receipt = {'state': 'claimed', 'bridge_run_id': bridge_run_id, 'deadline_at_ms': deadline_ms()}
        run.state, run.reason, run.prepared = state, reason, 'preparation-' + bridge_run_id
        self.driver._runs[run.key] = run
        return run

    def test_a_failed_runs_gone_container_is_settled_without_a_restart(self):
        run = self.admitted_run()
        self.driver._settle_own_ended()
        self.driver._settle_own_ended()
        self.driver._settle_entry.assert_called_once()
        self.assertEqual(1, len(self.observations))
        self.assertEqual('admitted', self.journal.entry(run.launch_token)['identity_outcome'])
        [settled] = self.driver._settle_entry.call_args.args
        self.assertEqual((run.launch_token, BRIDGE), (settled['token'], settled['bridge_run_id']))
        entry = self.journal.entry(run.launch_token)
        self.assertEqual(('settled', 'settled'), (entry['state'], entry['outcome']))
        # Its preparation is given back: the account no longer holds the run.
        self.driver._preparation.discard.assert_called_once_with('preparation-' + BRIDGE)
        self.assertIsNone(run.prepared)
        self.assertIn('preparation-' + BRIDGE, self.driver._giving_back)
        # Settled once.
        for _ in range(3):
            self.driver._settle_own_ended()
        self.driver._settle_entry.assert_called_once()

    def test_a_run_whose_container_is_not_gone_is_never_settled(self):
        for container in ('stop_failed', 'started', 'intent'):
            with self.subTest(container=container):
                self.setUp()
                run = self.admitted_run(container=container)
                for _ in range(3):
                    self.driver._settle_own_ended()
                self.driver._settle_entry.assert_not_called()
                self.assertEqual(container, self.journal.entry(run.launch_token)['state'])
                self.driver._preparation.discard.assert_not_called()
                self.assertIsNotNone(run.prepared)

    def test_a_run_on_its_normal_path_is_never_settled_as_lost(self):
        for state in ('acknowledging', 'cleanup', 'releasing', 'terminal'):
            with self.subTest(state=state):
                self.setUp()
                run = self.admitted_run(state=state)
                self.driver._settle_own_ended()
                self.driver._settle_entry.assert_not_called()
                self.assertEqual('gone', self.journal.entry(run.launch_token)['state'])

    def test_a_process_mode_run_is_left_as_today(self):
        run = self.admitted_run()
        run.launch_token = None
        self.driver._settle_own_ended()
        self.driver._settle_entry.assert_not_called()

    def test_a_refused_settlement_is_asked_again_later(self):
        run = self.admitted_run()
        self.driver._settle_entry.side_effect = RuntimeError('account unreachable')
        self.driver._settle_own_ended()  # asked
        self.driver._settle_own_ended()  # refused: asked again later
        self.assertEqual(1, self.driver._settle_entry.call_count)
        self.assertEqual('gone', self.journal.entry(run.launch_token)['state'])
        self.driver._settle_entry.side_effect = None
        clock = [100.0]
        self.driver._clock = lambda: clock[0]
        self.driver._settle_own_ended()
        self.assertEqual(1, self.driver._settle_entry.call_count)  # not yet
        clock[0] += container_launch.STOP_RETRY_MAX_SECONDS
        self.driver._settle_own_ended()
        self.driver._settle_own_ended()
        self.assertEqual(2, self.driver._settle_entry.call_count)
        self.assertEqual('settled', self.journal.entry(run.launch_token)['state'])

    def test_the_live_sweep_retries_failed_stops(self):
        self.driver._containers = mock.Mock()
        self.driver._journal = mock.Mock()
        self.driver._journal.entries.return_value = []
        self.driver._journal.instances.return_value = []
        self.driver._settle_lost(False)
        self.driver._containers.retry_stops.assert_called_once_with()


class StopAtServiceExitTests(unittest.TestCase):
    def setUp(self):
        self.driver = driver(self)
        self.launcher = stop_launcher(self)
        self.driver._journal, self.driver._containers = self.journal, self.launcher
        self.driver._settle_entry = mock.Mock(return_value={'state': 'settled'})
        self.driver._remove_workspace = mock.Mock()

    def started(self, bridge_run_id):
        token = write_intent(self.launcher)
        self.journal.admitted(token, bridge_run_id, deadline_ms())
        self.launcher.start(bridge_run_id, ('python3', '-c', 'pass'), workspace=self.workspace, run_tag='0' * 32,
                            deadline_ns=time.monotonic_ns() + 30_000_000_000)
        return token

    def test_at_its_own_stop_the_service_stops_what_is_left_and_settles_what_is_gone(self):
        gone = self.started(BRIDGE)
        self.journal.stopping(gone, 'run_ended')
        self.journal.stopped(gone, True, 'the container no longer exists')
        held = self.started(OTHER_BRIDGE)
        held_name = self.journal.entry(held)['container_name']
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        self.assertFalse(self.launcher.stop(container_launch.StartedContainer(
            held, held_name, self.journal.entry(held)['container_id'], self.journal.entry(held)['cgroup_path']),
            'work_silence'))
        self.assertEqual('stop_failed', self.journal.entry(held)['state'])
        self.podman.stop_does_nothing = self.podman.rm_fails = False
        lost = self.driver._settle_lost(True)
        # The one not gone is stopped once more, at once, keeping its first reason, then settled.
        self.assertNotIn(held_name, self.podman.containers)
        for token in (gone, held):
            self.assertEqual('settled', self.journal.entry(token)['state'])
        self.assertEqual('work_silence', self.journal.entry(held)['stop_reason'])
        self.assertEqual(2, self.driver._settle_entry.call_count)
        self.assertEqual('released', lost[HANDLE][1])

    def test_a_container_that_will_not_go_at_the_services_stop_stays_held(self):
        held = self.started(BRIDGE)
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        lost = self.driver._settle_lost(True)
        entry = self.journal.entry(held)
        self.assertEqual(('stop_failed', 'service_close'), (entry['state'], entry['stop_reason']))
        self.driver._settle_entry.assert_not_called()
        self.assertEqual({HANDLE: ('codex-host-v1', 'held')}, lost)

    def test_another_instances_containers_are_left_to_recovery(self):
        token = self.started(BRIDGE)
        later = LaunchJournal(self.journal.directory)
        self.addCleanup(later.release)
        self.journal.release()
        self.driver._journal = later
        self.driver._settle_lost(True)
        self.assertEqual('started', later.entry(token)['state'])
        self.assertEqual([], self.podman.commands('stop'))
        self.driver._settle_entry.assert_not_called()


# --------------------------------------------------------------------------------------------
# C3-6 The detached watchdog, retargeted to the container
# --------------------------------------------------------------------------------------------

class FakeContainerWatch:
    """The container as the watchdog sees it (`process_tree._ContainerWatch`, decision 49): `stop(deadline)`
    is the watchdog's ONE call of the stop tool and answers from `result` (an exception instance is
    raised); `record` is where the watchdog writes its result."""

    def __init__(self, record=None):
        self.parent = True
        self.stops = 0
        self.grace = 0
        self.name = 'cocolo-run-' + '2' * 32
        self.record = record
        self.result = cr.StopResult('gone', 'the container no longer exists')
        self.deadlines = []
        self.threads = []

    def parent_alive(self):
        return self.parent

    def stop(self, deadline):
        self.stops += 1
        self.deadlines.append(deadline)
        self.threads.append(threading.current_thread())
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def watchdog_armed(name, service_pid):
    """True once the watchdog guarding container `name` has identified its tree and announced: a
    process_tree.py --container process whose parent is the service (so orphan detection will trigger) whose
    stdout is /dev/null, which process_tree._announce does after it has written the acknowledgement. That is
    evidence of identification and the announce transition, NOT of the service having received the
    acknowledgement (r2 L1). Every external call has a timeout and a failing probe is an error, never
    'not yet': ps must exit 0, lsof 0 (found) or 1 (nothing to list)."""
    env = {'PATH': os.defpath, 'LC_ALL': 'C'}
    listing = subprocess.run(['/bin/ps', '-axww', '-o', 'pid=,ppid=,command='], capture_output=True, text=True,
                             env=env, timeout=10, check=True).stdout
    for line in listing.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and int(fields[1]) == service_pid and 'process_tree.py' in fields[2] \
                and '--container' in fields[2] and name in fields[2]:
            described = subprocess.run(['/usr/sbin/lsof', '-a', '-p', fields[0], '-d', '1', '-Fn'],
                                       capture_output=True, text=True, env=env, timeout=10)
            if described.returncode not in (0, 1):
                raise RuntimeError(f'lsof failed (exit {described.returncode}): {described.stderr[:200]}')
            return 'n/dev/null' in described.stdout.splitlines()
    return False


class WatchdogTests(unittest.TestCase):
    def child(self, seconds='30'):
        process = subprocess.Popen(['/bin/sleep', seconds], start_new_session=True)
        self.addCleanup(process.wait)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        tree = process_tree.ProcessTree(process.pid, None)
        self.assertTrue(wait_until(lambda: tree.identify(process_tree.process_table()), 5))
        return process, tree.root_birth

    def watch(self, process, birth, container, deadline=60.0):
        thread = threading.Thread(target=process_tree.watch, daemon=True, kwargs=dict(
            root=process.pid, birth=birth, deadline=time.monotonic() + deadline, announce=lambda: None,
            container=container))
        thread.start()
        return thread

    def test_with_its_service_gone_the_watchdog_stops_the_container(self):
        process, birth = self.child()
        container = FakeContainerWatch()
        thread = self.watch(process, birth, container)
        time.sleep(0.6)
        self.assertEqual(0, container.stops)  # the service lives: it stops its own runs
        container.parent = False  # the service died
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(1, container.stops)
        self.assertIsNotNone(process.wait(5))  # the local attach is killed too

    def test_with_its_service_alive_the_watchdog_leaves_the_container_to_it(self):
        process, birth = self.child('0.3')
        container = FakeContainerWatch()
        thread = self.watch(process, birth, container)
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(0, container.stops)
        process, birth = self.child()
        thread = self.watch(process, birth, container, deadline=0.5)  # its deadline, service alive
        thread.join(10)
        self.assertEqual(0, container.stops)
        self.assertIsNotNone(process.wait(5))

    def orphan_watch(self, container, process, **patches):
        """watch() in this thread, the service gone: the watchdog's whole failure path. Records whether the
        child was still alive when the stop was called."""
        container.parent = False
        container.alive_at_stop = []
        original = container.stop

        def stop(deadline):
            container.alive_at_stop.append(process.poll() is None)
            return original(deadline)

        container.stop = stop
        tree = process_tree.ProcessTree(process.pid, None)
        self.assertTrue(tree.identify(process_tree.process_table()))
        with contextlib.ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(process_tree, name, value))
            container.began = time.monotonic()
            container.returned = process_tree.watch(process.pid, tree.root_birth, time.monotonic() + 60,
                                                    lambda: None, container=container)
            container.seconds = time.monotonic() - container.began
        return container

    def test_dec49_the_stop_is_one_call_never_retried_and_the_tree_is_ended_after_it(self):
        # Was (decision 46): up to 4 tries with back-offs, each its own process, then a last try. Now (decision
        # 49): ONE call of the stop tool, in this thread; whatever it answers, no second call.
        refused = cr.StopResult('refused', 'podman is unusable')
        failed = cr.StopResult('stop_failed', 'still there')
        late = cr.StopResult('deadline', 'the time ran out')
        for answer, status in ((refused, process_tree.WATCHDOG_EXIT_NOT_GONE),
                               (failed, process_tree.WATCHDOG_EXIT_NOT_GONE),
                               (RuntimeError('podman exploded'), process_tree.WATCHDOG_EXIT_NOT_GONE),
                               (late, process_tree.WATCHDOG_EXIT_DEADLINE)):
            with self.subTest(answer=answer if isinstance(answer, Exception) else answer.outcome):
                process, _ = self.child()
                container = FakeContainerWatch()
                container.result = answer
                threads = threading.active_count()
                self.orphan_watch(container, process)
                self.assertEqual(1, container.stops)
                self.assertEqual([True], container.alive_at_stop)  # the tree is ended only after the stop
                self.assertEqual([threading.main_thread()], container.threads)  # no helper thread
                self.assertEqual(threads, threading.active_count())
                self.assertEqual(status, container.returned)
                self.assertIsNotNone(process.wait(5))  # and it is ended, whatever the stop answered

    def test_dec49_the_exit_codes_are_distinct_and_zero_only_for_gone_and_the_tree_ended(self):
        codes = [process_tree.WATCHDOG_EXIT_GONE, process_tree.WATCHDOG_EXIT_NOT_GONE,
                 process_tree.WATCHDOG_EXIT_TREE_UNCONFIRMED, process_tree.WATCHDOG_EXIT_DEADLINE]
        self.assertEqual(4, len(set(codes)))
        self.assertEqual(0, process_tree.WATCHDOG_EXIT_GONE)
        self.assertNotIn(1, codes)  # 1 stays "could not take the container on" (an exception before the watch)
        process, _ = self.child()
        container = self.orphan_watch(FakeContainerWatch(), process)
        self.assertEqual(process_tree.WATCHDOG_EXIT_GONE, container.returned)
        self.assertIsNotNone(process.wait(5))

    def test_dec49_the_stop_gets_one_absolute_deadline_and_the_tree_keeps_a_reserve(self):
        self.assertEqual(17.0, process_tree.WATCHDOG_STOP_TOTAL_SECONDS)
        self.assertGreater(process_tree.WATCHDOG_TERMINATE_RESERVE_SECONDS, 0)
        process, _ = self.child()
        container = self.orphan_watch(FakeContainerWatch(), process)
        (deadline,) = container.deadlines
        self.assertAlmostEqual(container.began + process_tree.WATCHDOG_STOP_TOTAL_SECONDS
                               - process_tree.WATCHDOG_TERMINATE_RESERVE_SECONDS, deadline, delta=1.0)

    def test_cs3_a_stop_that_spends_all_its_time_still_ends_the_tree_inside_the_total(self):
        process, _ = self.child()
        container = FakeContainerWatch()
        late = cr.StopResult('deadline', 'the time ran out')

        def spend(deadline):
            container.deadlines.append(deadline)
            time.sleep(max(deadline - time.monotonic(), 0))
            return late

        container.stop = spend
        self.orphan_watch(container, process, WATCHDOG_STOP_TOTAL_SECONDS=2.5, WATCHDOG_TERMINATE_RESERVE_SECONDS=1.0)
        self.assertEqual(process_tree.WATCHDOG_EXIT_DEADLINE, container.returned)
        self.assertLess(container.seconds, 2.5 + 0.8)
        self.assertIsNotNone(process.wait(5))

    def test_cs6_a_failed_process_listing_is_retried_then_reported_never_as_a_tree_ended(self):
        process, _ = self.child()
        real = process_tree.process_table
        calls = []

        def flaky(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs) if len(calls) == 1 else None  # only the first listing (identify) works

        container = self.orphan_watch(FakeContainerWatch(), process, process_table=flaky)
        self.assertEqual(process_tree.WATCHDOG_EXIT_TREE_UNCONFIRMED, container.returned)
        self.assertGreaterEqual(len(calls), 4)  # identify, the poll, and the end of the tree asked again
        self.assertLess(container.seconds, process_tree.WATCHDOG_STOP_TOTAL_SECONDS)
        self.assertIsNotNone(process.wait(5))  # what it had tracked is still killed

    def test_r4_d2_the_deadline_is_checked_before_success_and_for_every_outcome(self):
        class Tree:
            def __init__(self, ended, past):
                self.ended, self.past = ended, past

            def terminate(self, deadline):
                time.sleep(max(deadline + 0.1 - time.monotonic(), 0) if self.past else 0)
                return self.ended

        gone = cr.StopResult('gone', 'gone')
        for label, answer, tree, status in (
                ('gone and ended, but past the deadline', gone, Tree(True, True), process_tree.WATCHDOG_EXIT_DEADLINE),
                ('refused, the tree ran out the deadline', cr.StopResult('refused', 'no'), Tree(False, True),
                 process_tree.WATCHDOG_EXIT_DEADLINE),
                ('gone and ended in time', gone, Tree(True, False), process_tree.WATCHDOG_EXIT_GONE),
                ('refused, in time', cr.StopResult('refused', 'no'), Tree(False, False),
                 process_tree.WATCHDOG_EXIT_NOT_GONE)):
            with self.subTest(label):
                container = FakeContainerWatch()
                container.result = answer
                with mock.patch.object(process_tree, 'WATCHDOG_STOP_TOTAL_SECONDS', 1.0), \
                        mock.patch.object(process_tree, 'WATCHDOG_TERMINATE_RESERVE_SECONDS', 0.5):
                    self.assertEqual(status, process_tree._stop_and_end(container, tree))

    def test_r4_d1_a_round_pause_never_runs_past_the_deadline(self):
        tree = process_tree.ProcessTree(os.getpid(), None)
        tree.identified, tree.tracked = True, {999_999: 'birth'}
        record = (999_999, 999_999, 'birth', False)
        with mock.patch.object(process_tree, 'KILL_ROUND_PAUSE_SECONDS', 3.0), \
                mock.patch.object(tree, '_listing', lambda deadline: {}), mock.patch.object(tree, 'update'), \
                mock.patch.object(tree, '_record', lambda pid: record), \
                mock.patch.object(process_tree.os, 'kill'), mock.patch.object(process_tree.os, 'killpg'):
            started = time.monotonic()
            self.assertFalse(tree.terminate(started + 0.3))
        self.assertLess(time.monotonic() - started, 1.0)

    def test_r4_s2_a_container_that_cannot_be_identified_exits_one_not_zero(self):
        process, _ = self.child()
        announced = []
        for container, status in ((FakeContainerWatch(), 1), (None, process_tree.WATCHDOG_EXIT_GONE)):
            with self.subTest(container=container is not None), \
                    mock.patch.object(process_tree, 'WATCHDOG_IDENTIFY_SECONDS', 0.3):
                self.assertEqual(status, process_tree.watch(process.pid, 'not-its-birth', time.monotonic() + 60,
                                                            lambda: announced.append(1), container=container))
        self.assertEqual([], announced)

    def record_of(self, path):
        self.assertEqual(0o600, os.stat(path).st_mode & 0o777)
        return json.loads(Path(path).read_text())

    def test_dec49_the_result_is_written_durably_whatever_it_was(self):
        folder = tempfile.mkdtemp(prefix='cocolo-test-', dir=SHORT_TMP)
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        for answer, outcome, status in ((cr.StopResult('gone', 'gone for good'), 'gone', 0),
                                        (cr.StopResult('stop_failed', 'still there'), 'stop_failed',
                                         process_tree.WATCHDOG_EXIT_NOT_GONE),
                                        (cr.StopResult('deadline', 'the time ran out'), 'deadline',
                                         process_tree.WATCHDOG_EXIT_DEADLINE),
                                        (RuntimeError('podman exploded'), 'error',
                                         process_tree.WATCHDOG_EXIT_NOT_GONE)):
            with self.subTest(outcome=outcome):
                process, _ = self.child()
                container = FakeContainerWatch(record=os.path.join(folder, outcome + '.json'))
                container.result = answer
                synced = []
                real = os.fsync
                with mock.patch.object(os, 'fsync', lambda fd: synced.append(fd) or real(fd)):
                    self.orphan_watch(container, process)
                self.assertGreaterEqual(len(synced), 2)  # the file, then its folder
                record = self.record_of(container.record)
                self.assertEqual(container.name, record['name'])
                self.assertEqual(outcome, record['outcome'])
                self.assertEqual(status, record['exit'])
                self.assertIn(str(answer) if isinstance(answer, Exception) else answer.detail, record['detail'])
        self.assertFalse([name for name in os.listdir(folder) if name.startswith('.')])

    def test_dec49_nothing_is_written_while_the_service_lives(self):
        folder = tempfile.mkdtemp(prefix='cocolo-test-', dir=SHORT_TMP)
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        process, birth = self.child('0.3')
        container = FakeContainerWatch(record=os.path.join(folder, 'record.json'))
        self.watch(process, birth, container).join(10)
        self.assertEqual([], os.listdir(folder))

    def watcher(self, **changes):
        config = {'project': CONTAINER_PROJECT, 'prefix': cr.DEFAULT_NAME_PREFIX, 'podman': '/opt/example/podman',
                  'global': [], 'name': 'cocolo-run-' + '2' * 32, 'grace': 2, 'cgroup': None,
                  'parent': os.getppid(),  # in the watchdog, the service is its parent
                  'run': 'lnc_' + '1' * 32, 'record': None, **changes}
        return config, process_tree.container_watcher(json.dumps(config))

    def test_the_launcher_gives_the_watchdog_the_container_and_podman_environment(self):
        launcher = stop_launcher(self, grace_seconds=3)
        engine = pin_engine(self)
        # D1673 R2: the watchdog gets the podman client's own environment, captured when the client was built
        # (as every other podman command of the runtime, D1659), not whatever this process holds when it launches.
        with mock.patch.dict(os.environ, {'HOME': '/var/empty/cocolo-home', 'XDG_RUNTIME_DIR': '/run/user/501'}):
            runner = cr.SubprocessPodman(engine, global_args=('--url', 'unix:///run/x.sock'))
        real = container_launch.ContainerLauncher(cr.ContainerRuntime(CONTAINER_PROJECT, runner=runner),
                                                  launcher.journal, launcher.config)
        started = container_launch.StartedContainer('lnc_' + '1' * 32, 'cocolo-run-' + '2' * 32, '3' * 64,
                                                    '/machine.slice/libpod-3.scope')
        with mock.patch.dict(os.environ, {'HOME': '/var/empty/changed-later', 'XDG_RUNTIME_DIR': '/run/user/999'}):
            config = real.watchdog_config(started)
        argument = json.loads(config['argument'])
        self.assertEqual({'project': CONTAINER_PROJECT, 'prefix': cr.DEFAULT_NAME_PREFIX,
                          'podman': engine, 'global': ['--url', 'unix:///run/x.sock'],
                          'name': started.name, 'grace': 3, 'cgroup': started.cgroup_path, 'parent': os.getpid(),
                          'run': started.token,  # decision 49: the run label the stop checks before it stops
                          'record': str(launcher.journal.watchdog_result_path(started.token))}, argument)
        self.assertEqual('/var/empty/cocolo-home', config['environment']['HOME'])
        self.assertEqual('/run/user/501', config['environment']['XDG_RUNTIME_DIR'])
        # Over the fake podman there is no client to hand over: the watchdog guards only the attach.
        self.assertIsNone(launcher.watchdog_config(started))

    def test_dec49_the_result_record_goes_with_its_entry(self):
        launcher = stop_launcher(self)
        token = write_intent(launcher)
        path = launcher.journal.watchdog_result_path(token)
        self.assertEqual(os.path.dirname(path), str(launcher.journal.directory))
        self.assertFalse(path.name.endswith('.json'))  # never mistaken for an entry file
        self.assertEqual(sorted(launcher.journal.tokens() or []), [token])
        path.write_text('{}')
        launcher.journal.remove(token)
        self.assertFalse(path.exists())
        token = write_intent(launcher)
        launcher.journal.admitted(token, BRIDGE, deadline_ms())
        launcher.journal.watchdog_result_path(token).write_text('{}')
        launcher.journal.settled(token, 'settled')
        self.assertFalse(launcher.journal.watchdog_result_path(token).exists())

    def test_the_watchdog_stops_through_container_runtime_stop_and_checks_the_run_label_first(self):
        config, watcher = self.watcher()
        self.assertTrue(watcher.parent_alive())
        self.assertEqual('container_runtime.py', os.path.basename(sys.modules[type(watcher.runtime).__module__]
                                                                  .__file__))
        host = FakeHostFiles()
        podman = TimeoutPodman(host)
        watcher.runtime.runner, watcher.runtime.host_files = podman, host
        # Another run's container under this name (the project label right, the run label not): left alone.
        podman.add_container(config['name'], {cr.PROJECT_LABEL: CONTAINER_PROJECT, cr.RUN_LABEL: 'lnc_' + '9' * 32})
        result = watcher.stop(time.monotonic() + 30)
        self.assertEqual('stop_failed', result.outcome)
        self.assertEqual([], podman.commands('stop'))
        podman.containers.clear()
        podman.add_container(config['name'], {cr.PROJECT_LABEL: CONTAINER_PROJECT, cr.RUN_LABEL: config['run']})
        result = watcher.stop(time.monotonic() + 30)
        self.assertEqual('gone', result.outcome)
        self.assertEqual([('stop', '--time=2', config['name'])], podman.commands('stop'))
        for bad in ({**config, 'name': '../x'}, {**config, 'podman': 'podman'}, {**config, 'grace': -1},
                    {**config, 'run': 'x y'}, {**config, 'record': 'relative.json'}, {**config, 'record': 5},
                    {k: v for k, v in config.items() if k != 'parent'},
                    {k: v for k, v in config.items() if k != 'run'},
                    {k: v for k, v in config.items() if k != 'record'}):
            with self.assertRaises(ValueError):
                process_tree.container_watcher(json.dumps(bad))

    def test_cs4_the_watchdogs_stop_passes_its_deadline_so_the_grace_is_capped_by_the_time_left(self):
        config, watcher = self.watcher(grace=60)
        host = FakeHostFiles()
        podman = TimeoutPodman(host)
        watcher.runtime.runner, watcher.runtime.host_files = podman, host
        podman.add_container(config['name'], {cr.PROJECT_LABEL: CONTAINER_PROJECT, cr.RUN_LABEL: config['run']})
        self.assertEqual('gone', watcher.stop(time.monotonic() + 10.5).outcome)
        (command,) = podman.commands('stop')
        self.assertEqual(('stop', '--time=6'), command[:2])  # 10.5 s less the 4 s margin, whole seconds


class WatchdogArmedProbeTests(unittest.TestCase):
    def probe(self, lsof_code, lsof_out=''):
        listing = '4242 777 /usr/bin/python3 process_tree.py 4000 b 1.0 --container {"name": "cocolo-run-abc"}\n'

        def run(command, **kwargs):
            if command[0] == '/bin/ps':
                return subprocess.CompletedProcess(command, 0, listing, '')
            return subprocess.CompletedProcess(command, lsof_code, lsof_out, 'lsof: no')

        with mock.patch.object(subprocess, 'run', run):
            return watchdog_armed('cocolo-run-abc', 777)

    def test_lsof_answers_zero_and_one_are_armed_and_not_armed(self):
        self.assertIs(True, self.probe(0, 'p4242\nn/dev/null\n'))
        self.assertIs(False, self.probe(1, ''))

    def test_any_other_lsof_exit_status_is_a_failing_probe_not_not_yet(self):
        # r2 M3: the exit status was never read, so a permission or tool failure looked like "not armed yet".
        for code in (2, 126, 127, -9):
            with self.subTest(code=code), self.assertRaises(Exception):
                self.probe(code, '')


# The container stand-in for the production path: a podman client that is a real script (the watchdog runs
# it through container_runtime.SubprocessPodman). Modes: ok (gone after one stop), hang (the stop never
# answers and leaves a child of its own behind), refuse (podman unreachable). The labels are the container's.
FAKE_PODMAN = r"""#!@PYTHON@
import json, os, sys, time
folder, mode, labels = @FOLDER@, @MODE@, @LABELS@
args = sys.argv[1:]
log, gone = os.path.join(folder, 'log'), os.path.join(folder, 'gone')

def note(text):
    fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    os.write(fd, (text + chr(10)).encode())
    os.close(fd)

if args[:2] == ['container', 'inspect']:
    note('inspect %d' % os.getpid())
    if mode == 'refuse':
        sys.stderr.write('Error: cannot connect to Podman')
        sys.exit(125)
    if os.path.exists(gone):
        sys.stderr.write('Error: no such container')
        sys.exit(1)
    print(json.dumps([{'State': {'Status': 'running'}, 'Config': {'Labels': labels}}]))
elif args[:1] == ['stop']:
    note('start %d %d %s' % (os.getpid(), os.getppid(), args[1]))
    if mode == 'hang':
        child = os.fork()
        if child == 0:  # podman's own child, with its pipes closed: it must not outlive the stop either
            null = os.open(os.devnull, os.O_RDWR)
            for number in (0, 1, 2):
                os.dup2(null, number)
            time.sleep(600)
            os._exit(0)
        note('child %d' % child)
        time.sleep(600)
    open(gone, 'w').close()
"""


class WatchdogEngineFingerprintTests(unittest.TestCase):
    """D1721 R-REAL-5: the watchdog is a FRESH interpreter, so a fingerprint pinned in the test process or its service child
    never reaches it. Run 4 (real Podman): watchdog record exit 2 "installed helper has no recorded digest" after 0.1 s.
    Here a fake podman stands in for the engine; the launch command is the product's (isolation flags, bare environment)."""

    RUN = 'lnc_' + '1' * 32
    LABELS = {cr.PROJECT_LABEL: 'cocolo-test-x', cr.RUN_LABEL: RUN}

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='cocolo-test-', dir=SHORT_TMP)
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.record = os.path.join(self.folder, 'record.json')
        self.podman = os.path.join(self.folder, 'podman')
        Path(self.podman).write_text(FAKE_PODMAN.replace('@PYTHON@', sys.executable)
                                     .replace('@FOLDER@', repr(self.folder)).replace('@MODE@', repr('ok'))
                                     .replace('@LABELS@', repr(self.LABELS)))
        os.chmod(self.podman, 0o700)

    def watch(self, rewrite):
        child = subprocess.Popen(['/bin/sleep', '600'], start_new_session=True)
        self.addCleanup(child.wait)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        tree = process_tree.ProcessTree(child.pid, None)
        self.assertTrue(wait_until(lambda: tree.identify(process_tree.process_table()), 5))
        config = {'project': 'cocolo-test-x', 'prefix': cr.DEFAULT_NAME_PREFIX, 'podman': self.podman, 'global': [],
                  'name': 'cocolo-run-' + '2' * 32, 'grace': 1, 'cgroup': None, 'parent': 99_999_999,
                  'run': self.RUN, 'record': self.record}
        helper = str(ORCHESTRATION_ROOT / 'codex_agents' / 'process_tree.py')
        command = [sys.executable, *PYTHON_ISOLATION_FLAGS, helper, str(child.pid), tree.root_birth,
                   repr(time.monotonic() + 600), '--container', json.dumps(config)]
        if rewrite:
            digest = hashlib.sha256(Path(self.podman).read_bytes()).hexdigest()
            command = real_probe.watchdog_command(command, self.podman, digest)
        else:  # a fresh interpreter that only has the fixed path, as the real engine path is in PODMAN_PATHS
            index = command.index(helper)
            command = [*command[:index], '-c',
                       f'import sys; sys.path.insert(0, {str(ORCHESTRATION_ROOT)!r}); '
                       'from codex_agents import container_runtime as cr; '
                       f'cr.PODMAN_PATHS = ({self.podman!r},); '
                       "import runpy; sys.argv = ['process_tree.py', *sys.argv[1:]]; "
                       "runpy.run_module('codex_agents.process_tree', run_name='__main__')", *command[index + 1:]]
        watchdog = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, start_new_session=True, env={'PATH': os.defpath})
        self.addCleanup(lambda: watchdog.poll() is None and watchdog.kill())
        status = watchdog.wait(40)
        return status, json.loads(Path(self.record).read_text()), child

    def test_R_REAL_5_a_watchdog_without_the_fingerprint_fails_as_in_run_4(self):
        status, record, _ = self.watch(rewrite=False)
        self.assertEqual(('error', 2), (record['outcome'], record['exit']))
        self.assertEqual(2, status)
        self.assertIn('no recorded digest', record['detail'])
        self.assertFalse(os.path.exists(os.path.join(self.folder, 'gone')))  # it never stopped the container

    def test_R_REAL_5_a_watchdog_given_the_fingerprint_stops_the_container(self):
        status, record, child = self.watch(rewrite=True)
        self.assertEqual(process_tree.WATCHDOG_EXIT_GONE, status)
        self.assertEqual(('gone', 0), (record['outcome'], record['exit']))
        self.assertTrue(os.path.exists(os.path.join(self.folder, 'gone')))
        self.assertIsNotNone(child.wait(5))


class WatchdogProductionPathTests(unittest.TestCase):
    """Decision 49: the real watchdog process (process_tree.py as a script, as the bridge starts it), the
    service dead, over a real podman-shaped client: the exit status, the written result, the processes, the time."""

    RUN = 'lnc_' + '1' * 32
    LABELS = {cr.PROJECT_LABEL: 'cocolo-test-x', cr.RUN_LABEL: RUN}

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='cocolo-test-', dir=SHORT_TMP)
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.addCleanup(self.kill_logged)
        self.record = os.path.join(self.folder, 'record.json')

    def rows(self, kind):
        path = os.path.join(self.folder, 'log')
        rows = [line.split() for line in Path(path).read_text().splitlines()] if os.path.exists(path) else []
        return [row for row in rows if row[0] == kind]

    def kill_logged(self):
        for row in self.rows('start') + self.rows('child'):
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(row[1]), signal.SIGKILL)

    def start_watchdog(self, mode, grace=1, labels=None):
        podman = os.path.join(self.folder, 'podman')
        Path(podman).write_text(FAKE_PODMAN.replace('@PYTHON@', sys.executable)
                                .replace('@FOLDER@', repr(self.folder)).replace('@MODE@', repr(mode))
                                .replace('@LABELS@', repr(labels or self.LABELS)))
        os.chmod(podman, 0o700)
        child = subprocess.Popen(['/bin/sleep', '600'], start_new_session=True)
        self.addCleanup(child.wait)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        tree = process_tree.ProcessTree(child.pid, None)
        self.assertTrue(wait_until(lambda: tree.identify(process_tree.process_table()), 5))
        config = {'project': 'cocolo-test-x', 'prefix': cr.DEFAULT_NAME_PREFIX, 'podman': podman, 'global': [],
                  'name': 'cocolo-run-' + '2' * 32, 'grace': grace, 'cgroup': None,
                  'parent': 99_999_999,  # not this test: the service is dead
                  'run': self.RUN, 'record': self.record}
        self.started = time.monotonic()
        watchdog = subprocess.Popen(
            [sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null', '-c',
             engine_bootstrap(podman) + "import runpy; sys.argv = ['process_tree.py', *sys.argv[1:]]; runpy.run_module('codex_agents.process_tree', run_name='__main__')",
             str(child.pid), tree.root_birth, repr(time.monotonic() + 600), '--container', json.dumps(config)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, env={'PATH': os.defpath})
        self.addCleanup(lambda: watchdog.poll() is None and watchdog.kill())
        return child, watchdog

    def run_watchdog(self, mode, limit=40, **options):
        child, watchdog = self.start_watchdog(mode, **options)
        status = watchdog.wait(limit)
        return status, time.monotonic() - self.started, child, watchdog

    def written(self):
        self.assertEqual(0o600, os.stat(self.record).st_mode & 0o777)
        return json.loads(Path(self.record).read_text())

    def assert_dead(self, rows):
        for row in rows:
            self.assertTrue(wait_until(lambda: not alive(int(row[1])), 3), f'process {row[1]} outlived the watchdog')

    def test_a_stop_that_succeeds_exits_zero_with_one_stop_and_a_written_result(self):
        status, seconds, child, watchdog = self.run_watchdog('ok')
        self.assertEqual(process_tree.WATCHDOG_EXIT_GONE, status)
        self.assertLess(seconds, 10.0)
        (start,) = self.rows('start')
        self.assertEqual('--time=1', start[3])
        self.assertIsNotNone(child.wait(5))  # the tree is ended
        record = self.written()
        self.assertEqual(('gone', 0), (record['outcome'], record['exit']))
        self.assertEqual('cocolo-run-' + '2' * 32, record['name'])

    def test_the_stop_is_told_a_grace_that_fits_the_time_left(self):
        status, _, child, _ = self.run_watchdog('ok', grace=3600)
        self.assertEqual(process_tree.WATCHDOG_EXIT_GONE, status)
        (start,) = self.rows('start')
        cap = process_tree.WATCHDOG_STOP_TOTAL_SECONDS - process_tree.WATCHDOG_TERMINATE_RESERVE_SECONDS \
            - cr.STOP_GRACE_MARGIN_SECONDS
        self.assertLessEqual(int(start[3].split('=')[1]), cap)
        self.assertGreaterEqual(int(start[3].split('=')[1]), cap - 2)
        self.assertIsNotNone(child.wait(5))

    def test_a_stop_that_never_answers_ends_by_the_total_with_a_deadline_status_and_nothing_left(self):
        status, seconds, child, _ = self.run_watchdog('hang')
        self.assertEqual(process_tree.WATCHDOG_EXIT_DEADLINE, status)
        total = process_tree.WATCHDOG_STOP_TOTAL_SECONDS
        self.assertLess(seconds, total + 2.0)  # the whole failure path, reap included, inside its total
        self.assertGreater(seconds, total - process_tree.WATCHDOG_TERMINATE_RESERVE_SECONDS - 3.0)  # it used its time
        starts = self.rows('start')
        self.assertEqual(1, len(starts), 'the stop was tried again')
        self.assert_dead(starts + self.rows('child'))  # the stop's podman and the child it left behind
        self.assertIsNotNone(child.wait(5))  # the tree is ended
        record = self.written()  # "not gone" is kept for whatever asks the OS next
        self.assertEqual(('deadline', process_tree.WATCHDOG_EXIT_DEADLINE), (record['outcome'], record['exit']))
        print(f'\n[decision 49] hung stop: watchdog exit {status} after {seconds:.2f} s (total {total} s)',
              file=sys.stderr)

    def test_cs1_a_watchdog_killed_in_the_middle_of_a_stop_leaves_no_process_of_that_stop(self):
        child, watchdog = self.start_watchdog('hang')
        self.assertTrue(wait_until(lambda: self.rows('child'), 15), 'the stop never started')
        starts, children = self.rows('start'), self.rows('child')
        watchdog.kill()  # SIGKILL: nothing in its own code runs again
        watchdog.wait(10)
        self.assert_dead(starts + children)

    def test_an_unreachable_podman_is_one_call_and_exits_not_gone_with_the_result_written(self):
        status, seconds, child, _ = self.run_watchdog('refuse')
        self.assertEqual(process_tree.WATCHDOG_EXIT_NOT_GONE, status)
        self.assertLess(seconds, 10.0)
        self.assertEqual(1, len(self.rows('inspect')), 'podman was asked again')
        self.assertEqual([], self.rows('start'))
        self.assertEqual('refused', self.written()['outcome'])
        self.assertIsNotNone(child.wait(5))  # the tree is still ended

    def test_a_container_that_is_not_this_runs_is_left_alone(self):
        status, _, child, _ = self.run_watchdog('ok', labels={cr.PROJECT_LABEL: 'cocolo-test-x',
                                                              cr.RUN_LABEL: 'lnc_' + '9' * 32})
        self.assertEqual(process_tree.WATCHDOG_EXIT_NOT_GONE, status)
        self.assertEqual([], self.rows('start'))  # the run label is checked before anything is stopped
        self.assertEqual('stop_failed', self.written()['outcome'])
        self.assertIsNotNone(child.wait(5))


# --------------------------------------------------------------------------------------------
# Real podman
# --------------------------------------------------------------------------------------------

# A main that ignores TERM and a setsid grandchild that ignores TERM, HUP and INT; nothing on stdout.
IGNORER = r"""
import os, signal, time
if os.fork() == 0:
    os.setsid()
    if os.fork() == 0:
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(number, signal.SIG_IGN)
        time.sleep(3600)
    os._exit(0)
signal.signal(signal.SIGTERM, signal.SIG_IGN)
time.sleep(3600)
"""

WATCHED_SERVICE = textwrap.dedent('''
    import json, os, sys, time
    sys.path.insert(0, sys.argv[1])
    from pathlib import Path
    from codex_agents import bridge, container_launch, container_runtime as cr
    from codex_agents.launch_journal import LaunchJournal
    from codex_agents.owned_execution import OwnedExecutionKey, OwnedExecutionRegistry
    journal = LaunchJournal(Path(sys.argv[2]))
    sys.path.insert(0, sys.argv[9])  # S20: the test-only reviewed recipe, as the test class has it (tests.real_probe)
    from tests import real_probe
    review = json.loads(sys.argv[10])
    real_probe.patch_in_child(review)
    import unittest
    from tests.helper_pins import pin_helpers  # D1677: the watchdog needs the pinned protected runtime copy (after real_probe: it
    pin_helpers(unittest.TestCase())  # captures the account's Podman environment at import, before HOME is replaced)
    runtime = cr.ContainerRuntime(sys.argv[3], name_prefix="cocolo-test-", runner=real_probe.runner(sys.argv[4]),
                                  **real_probe.options(review))
    config = container_launch.ContainerLaunchConfig(image=sys.argv[5], seccomp_profile=sys.argv[6],
                                                    name_prefix="cocolo-test-", grace_seconds=1)
    launcher = container_launch.ContainerLauncher(runtime, journal, config)
    token = launcher.intent(run_handle="hrn_" + "b" * 48, attempt=1, host_client="codex-host-v1", lease={},
                            identity_digest="e" * 64, claim_request_id="claim-" + "f" * 32,
                            storage_evidence=b"{}", workspace=None)
    journal.admitted(token, "brg_" + "c" * 32, int(time.time() * 1000) + 600000)
    registry = OwnedExecutionRegistry()
    registry.launch_journal, registry.container_launch = journal, launcher
    ticket = registry.issue(OwnedExecutionKey("prj_" + "a" * 32, "b" * 64, "run:" + "c" * 64, "brg_" + "c" * 32),
                            deadline_ns=time.monotonic_ns() + 600 * 10**9)
    print(json.dumps(journal.entry(token)["container_name"]), flush=True)
    if len(sys.argv) > 8 and float(sys.argv[8]) > 0:  # delay the watchdog's spawn, as a loaded host does
        original_start = bridge._WatchdogOwner.start
        def late_start(self, *args, **kwargs):
            time.sleep(float(sys.argv[8]))
            return original_start(self, *args, **kwargs)
        bridge._WatchdogOwner.start = late_start
    bridge.run_child(["sleep", "600"], environment={"PATH": os.defpath}, cwd=Path(sys.argv[7]), deadline_seconds=600,
                     on_frame=lambda frame: None, _execution=ticket)
''')


class ServiceSpawnEnvironmentTests(unittest.TestCase):
    """D1669: the real-test service child is spawned with the account Podman environment (behaviour proven in
    test_container_launch_journal.ServiceChildPodmanEnvironmentTests); this pins that this spawn site passes it."""

    def test_service_spawn_passes_the_account_podman_environment(self):
        import inspect
        source = inspect.getsource(RealContainerStopTests.kill_service_once_armed)
        self.assertIn('env=real_probe.child_environment()', source)


class RealRunProtectedCopyPinTests(unittest.TestCase):
    """D1677 (R4a, R4b, R4d): a real run launches the watchdog through `protected_helper`, which needs the pinned protected
    runtime copy (`pin_helpers`). Real tests are skipped in CI, so this non-real guard fails if an in-process real
    class or a real service child script lacks the pin, or pins before the Podman environment is captured."""

    def test_R4a_the_in_process_real_classes_pin_the_protected_copy_in_set_up(self):
        import inspect
        from tests.test_container_launch_journal import RealContainerLaunchTests
        for case in (RealContainerStopTests, RealContainerLaunchTests):
            self.assertIn('pin_helpers(self)', inspect.getsource(case.setUp), case.__name__)

    def test_R4b_the_real_service_child_scripts_pin_the_protected_copy_after_importing_real_probe(self):
        from tests.test_container_launch_journal import DEADLINE_SERVICE
        for name, script in (('WATCHED_SERVICE', WATCHED_SERVICE), ('DEADLINE_SERVICE', DEADLINE_SERVICE)):
            self.assertIn('pin_helpers(', script, name)
            # real_probe captures the account's Podman environment at import: that import must come first.
            self.assertLess(script.index('from tests import real_probe'), script.index('pin_helpers('), name)
            self.assertLess(script.index('pin_helpers('), script.index('ContainerRuntime('), name)


@unittest.skipIf(REAL_PODMAN is None, REAL_SKIP_REASON)
class RealContainerStopTests(unittest.TestCase):
    """Real containers in the existing podman machine; names and the project label start cocolo-test-."""

    GRACE = 2

    @classmethod
    def setUpClass(cls):
        real_probe.pin_test_engine(cls, REAL_PODMAN)
        from linux_limits_check import pinned_local_image
        global REAL_IMAGE
        REAL_IMAGE = pinned_local_image(cr.SubprocessPodman(REAL_PODMAN), REAL_IMAGE)
        cls.review = real_probe.review(cls, cr.SubprocessPodman(REAL_PODMAN), REAL_IMAGE)  # S20: test-only reviewed recipe
        cls.folder = os.path.realpath(tempfile.mkdtemp(prefix='cocolo-test-', dir=SHORT_TMP))
        cls.seccomp = os.path.join(cls.folder, 'seccomp.json')
        Path(cls.seccomp).write_bytes((Path(cr.__file__).parent / 'child-seccomp.json').read_bytes())

    @classmethod
    def tearDownClass(cls):
        with contextlib.suppress(OSError):
            os.unlink(cls.seccomp)
            os.rmdir(cls.folder)

    def setUp(self):
        from tests.helper_pins import pin_helpers
        pin_helpers(self)  # D1677: the in-process real runs start the production watchdog, which needs the pinned protected copy
        self.project = 'cocolo-test-' + secrets.token_hex(4)
        self.addCleanup(self.remove_test_containers)
        self.workspace = private_folder(self)
        self.directory = Path(private_folder(self)) / 'launches'

    def podman(self, *args, timeout=60):
        return real_probe.podman(REAL_PODMAN, *args, timeout=timeout)  # D1717: the import-time Podman environment

    def remove_test_containers(self):
        """Remove exactly this test's containers: those carrying its own cocolo-test- project label."""
        real_probe.remove_labelled_containers(self.podman, cr.PROJECT_LABEL, self.project)  # D1717: fails loudly

    def exists(self, name):
        code = self.podman('container', 'exists', name).returncode
        self.assertIn(code, (0, 1), f'podman container exists failed (exit {code}): not the same as absent')
        return code == 0

    def supervised_run(self, command):
        runtime = cr.ContainerRuntime(self.project, name_prefix='cocolo-test-', runner=real_probe.runner(REAL_PODMAN),
                                      **real_probe.options(self.review))
        self.journal = LaunchJournal(self.directory)
        self.addCleanup(self.journal.release)
        config = container_launch.ContainerLaunchConfig(image=REAL_IMAGE, seccomp_profile=self.seccomp,
                                                        grace_seconds=self.GRACE, name_prefix='cocolo-test-')
        launcher = container_launch.ContainerLauncher(runtime, self.journal, config)
        self.addCleanup(launcher.close)
        self.token = write_intent(launcher)
        self.journal.admitted(self.token, BRIDGE, deadline_ms())
        registry = OwnedExecutionRegistry()
        registry.launch_journal, registry.container_launch = self.journal, launcher
        ticket = registry.issue(OwnedExecutionKey(PROJECT, 'b' * 64, 'run:' + 'c' * 64, BRIDGE),
                                deadline_ns=time.monotonic_ns() + 120_000_000_000, run_handle=HANDLE)
        return BridgeRun(self, registry, ticket, command=command, deadline=120).start()

    def stop_ignoring_term(self, reason):
        run = self.supervised_run(('python3', '-c', IGNORER))
        name = self.journal.entry(self.token)['container_name']
        time.sleep(1.0)  # main ignores TERM; its setsid grandchild ignores TERM, HUP and INT
        self.assertEqual('running', self.podman('inspect', name, '--format', '{{.State.Status}}').stdout.strip())
        asked = time.monotonic()
        run.supervisor.request_stop(reason)
        self.assertTrue(wait_until(lambda: self.journal.entry(self.token)['state'] == 'gone',
                                   self.GRACE + 15), self.journal.entry(self.token))
        seconds = time.monotonic() - asked
        outcome = run.join()
        entry = self.journal.entry(self.token)
        self.assertEqual(('gone', reason), (entry['state'], entry['stop_reason']))
        self.assertFalse(self.exists(name))
        self.assertTrue(run.supervisor.snapshot()['cleanup_confirmed'])
        self.assertGreaterEqual(seconds, self.GRACE - 0.5)  # TERM was ignored: the grace ran out first
        self.assertLess(seconds, self.GRACE + 2)
        return outcome, seconds

    def test_real_deadline_stop_of_a_term_ignoring_main_with_a_setsid_grandchild(self):
        outcome, seconds = self.stop_ignoring_term('absolute_deadline')
        self.assertEqual('timed_out', outcome['abort'])
        print(f'\n[C3 real] deadline stop gone {seconds:.2f} s after the request (grace {self.GRACE} s)',
              file=sys.stderr)

    def test_real_cancel_of_a_term_ignoring_main_with_a_setsid_grandchild(self):
        outcome, seconds = self.stop_ignoring_term('cancel_requested')
        self.assertEqual('cancelled', outcome['abort'])
        print(f'\n[C3 real] cancel gone {seconds:.2f} s after the request (grace {self.GRACE} s)', file=sys.stderr)

    def test_real_watchdog_stops_the_container_once_its_service_is_killed(self):
        self.kill_service_once_armed('0')

    def test_real_watchdog_spawned_late_still_stops_the_container(self):
        """CS-1 in the suite: the watchdog is spawned 4 s after the container runs (the load race, made
        deterministic). The old 'running + sleep(1)' premise is false here; waiting for the armed watchdog holds."""
        self.kill_service_once_armed('4', expect_unarmed_at_running=True)

    def kill_service_once_armed(self, delay, expect_unarmed_at_running=False):
        service = subprocess.Popen(
            [sys.executable, '-B', '-c', WATCHED_SERVICE, str(ORCHESTRATION_ROOT), str(self.directory), self.project,
             REAL_PODMAN, REAL_IMAGE, self.seccomp, self.workspace, delay, str(REPOSITORY_ROOT), json.dumps(self.review)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
            env=real_probe.child_environment())  # D1669: the account's Podman environment, not the fixture HOME
        try:
            line = service.stdout.readline().decode()
            self.assertTrue(line, service.stderr.read(4096).decode() if not line else '')
            name = json.loads(line)
            self.assertTrue(wait_until(lambda: self.podman('inspect', name, '--format', '{{.State.Status}}')
                                       .stdout.strip() == 'running', 60))
            if expect_unarmed_at_running:
                self.assertFalse(watchdog_armed(name, service.pid), 'the delayed spawn did not delay the watchdog')
            # The watchdog is spawned after the container runs (bridge.start): wait until it is armed.
            self.assertTrue(wait_until(lambda: watchdog_armed(name, service.pid), 60),
                            'the watchdog was never armed')
        finally:
            real_probe.end_service_group(service)  # D1720: only the service (the attach and watchdog have their own); never masks a failure
            service.wait(10)
            service.stdout.close()
            service.stderr.close()
        killed = time.monotonic()
        stopped = wait_until(lambda: not self.exists(name), 20)
        self.assertTrue(stopped, '' if stopped else real_probe.stop_evidence(  # D1720 R-REAL-4: the evidence, same wait
            self.podman, name, self.directory, killed, 20))
        seconds = time.monotonic() - killed
        print(f'\n[C3 real] watchdog removed the container {seconds:.2f} s after its service was killed',
              file=sys.stderr)


class FailurePathBudgetTests(unittest.TestCase):
    """r5 R1/R2 (decision 56 A): the listing retries respect the deadline, and the whole failure path fits the total."""

    def fake_time(self):
        clock = FakeClock()
        slept = []

        def sleep(seconds):
            slept.append((clock.now, seconds))
            clock.sleep(seconds)

        return clock, slept, mock.Mock(monotonic=clock.monotonic, sleep=sleep)

    def slow_failing_listing(self, clock):
        calls = []

        def table(timeout=None):
            calls.append((clock.now, timeout))
            clock.now += timeout  # a listing that fails slowly: it eats all the time it was given
            return None

        return table, calls

    def test_r1_listing_retries_never_start_or_sleep_past_the_deadline(self):
        clock, slept, fake = self.fake_time()
        table, calls = self.slow_failing_listing(clock)
        tree = process_tree.ProcessTree(2 ** 30, None)
        deadline = clock.now + 7.0  # the first attempt eats 5 s (SNAPSHOT_TIMEOUT_SECONDS), 2 s are left
        with mock.patch.object(process_tree, 'time', fake), mock.patch.object(process_tree, 'process_table', table):
            self.assertIsNone(tree._listing(deadline))
        self.assertLessEqual(clock.now, deadline + 1e-9, 'a retry ran past the deadline')
        for started, seconds in slept:
            self.assertLessEqual(started + seconds, deadline + 1e-9)
        for started, timeout in calls:
            self.assertLessEqual(started + timeout, deadline + 1e-9)
        self.assertGreater(len(calls), 1)  # it did retry

    def test_r2_the_whole_failure_path_fits_the_total_for_any_grace(self):
        total = process_tree.WATCHDOG_STOP_TOTAL_SECONDS
        reserve = process_tree.WATCHDOG_TERMINATE_RESERVE_SECONDS
        # The stop tool's last command is given room = left - REAP_SECONDS and its process group may then take
        # REAP_SECONDS to end: it ends by the deadline it was handed, whatever the grace (the grace is cut to
        # the time left less STOP_GRACE_MARGIN_SECONDS, and is itself a command inside that same budget).
        stop_worst = (total - reserve - cr.REAP_SECONDS) + cr.REAP_SECONDS
        # The tree phase: a pause or one listing at a time, each given at most the time left to `end`.
        tree_worst = reserve
        worst = stop_worst + tree_worst
        print(f'\n[r5 R2] worst case of the failure path: {worst:g} s of {total:g} s', file=sys.stderr)
        self.assertLessEqual(worst, 17.0)
        self.assertLessEqual(worst, total)
        # The same, run on a fake clock: a stop that uses every second it is offered, a tree whose listings
        # all fail slowly.
        for grace in (0, 3, 3600):
            clock, _, fake = self.fake_time()
            table, _ = self.slow_failing_listing(clock)
            tree = process_tree.ProcessTree(2 ** 30, None)
            tree.identified = True
            tree.tracked = {2 ** 30: 'birth'}

            class Stop:
                name, record, grace_given = 'x', None, grace

                def stop(self, deadline, clock=clock):
                    clock.now = deadline  # takes all it is given
                    return mock.Mock(outcome='deadline', detail='cut', gone=False)

            begun = clock.now
            with mock.patch.object(process_tree, 'time', fake), \
                    mock.patch.object(process_tree, 'process_table', table), \
                    mock.patch.object(process_tree, 'write_json_record', lambda *a, **k: True):
                process_tree._stop_and_end(Stop(), tree)
            self.assertLessEqual(clock.now - begun, worst + 1e-9, f'grace {grace}')


if __name__ == '__main__':
    unittest.main()
