"""O0c M1, M3, M4, M7 (ANALYSIS-0.4.0-lifetime-caps.md Part 2): every way a run ends gives back every
host slot it took (the B0-6 invariant for the project host's in-memory slots).

Integration stage: the in-process collector, account and project services (DriverHarness). The project
host has three slots of each kind (project_service.MAX_ACTIVE_ATTEMPTS): preparations, workers, result
entries and monitor attempts. Each scenario reaches its failure exit through one injected fault, then
only the product's own steps run. A service that stops is started again only by the production path
(the next command's `ensure_project_host`), here in-process so the trusted fake clients still apply.
"""
import contextlib
import json
import sqlite3
import subprocess
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements

from tests.test_bridge import cli, null_filled, result
from tests.test_project_driver import DriverHarness

from codex_agents import (client_runtime, codex_preparation, owned_execution, project_driver,
                          project_service, result_persistence)
from codex_agents.history_contracts import HistoryError
from codex_agents.project_host_client import project_host_serving

# Fixture (D1679, 109-D): the installed-engine pins (tests/helper_pins.py, S26 0.8.94) replace `subprocess.Popen` with a
# wrapper function while a harness test runs, so a test cannot subclass it there. The real class, taken at import.
REAL_POPEN = subprocess.Popen


class HostSlotHarness(DriverHarness):
    def setUp(self):
        self.hosts, self.replacements = [], []
        original = project_service.ProjectServiceHost
        hosts = self.hosts
        listed = self.listed_threads = []

        class Recorded(original):
            def __init__(host, *arguments, **options):
                super().__init__(*arguments, **options)
                hosts.append(host)
                listed.append(threading.current_thread())

        patcher = mock.patch.object(project_service, 'ProjectServiceHost', Recorded)
        patcher.start()
        self.addCleanup(patcher.stop)

        def ensure(state_root, orchestration_root, project_root, **options):
            # The production path: a command finds no service and starts one.
            if not project_host_serving(state_root, project_root):
                self.replacements.append(time.monotonic())
                self.start_project_host(self.project)
            return True

        patcher = mock.patch.object(cli, 'ensure_project_host', ensure)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def start_project_host(self, project, stop=None):
        """fix/m11-race: the host publishes its runtime hint inside its own constructor (service_host.py), so the
        harness's wait for the hint can end before `Recorded.__init__` has listed the host; wait for that too."""
        super().start_project_host(project, stop)
        started = self.threads[-1]  # fix/m11b: this host's own serve thread, not a replacement appended meanwhile
        self.wait_for(lambda: started in self.listed_threads)

    def held(self, host=None):
        """What the current host holds: its runs and each kind of slot."""
        host = host or self.hosts[-1]
        driver, runtime = host._driver, host._runtime
        return {'runs': len(driver._runs), 'preparations': len(driver._preparation._jobs),
                'workers': len(runtime.pool._jobs), 'results': len(runtime.persistence._jobs),
                'executions': len(runtime.pool._registry._pending), 'monitor': len(runtime.monitor._attempts)}

    def account_slots(self):
        return self.collector_ledger._connection.execute(
            'SELECT COUNT(*) FROM active_run_capacity WHERE released_at_ms IS NULL').fetchone()[0]

    def succeed(self):
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))

    def record(self, context, route_path, run_handle, dispatched):
        observation = {'run_handle': run_handle, 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]}
        terminal = dispatched['bridge_report'].get('terminal_state')
        if terminal is not None:
            observation['terminal_state'] = terminal
        # CI 0.8.79 run 5: history_invalid_response once, with no detail. On failure, say where it was raised (every raise
        # site of that reason in this process, innermost frames) and what was recorded.
        raised, original = [], HistoryError.__init__

        def noting(error, reason_code, **keywords):
            original(error, reason_code, **keywords)
            if reason_code == 'history_invalid_response':
                import traceback
                raised.append(' <- '.join(f'{Path(frame.filename).name}:{frame.lineno}' for frame in
                                          reversed(traceback.extract_stack(limit=6)[:-1])))

        try:
            with mock.patch.object(HistoryError, '__init__', noting):
                self.cli('learning-record-host-result', *context, '--route', route_path,
                         '--result', self.write('result.json', dispatched['result']),
                         '--observation', self.write('observation.json', observation))
        except AssertionError as error:
            raise AssertionError(f"{error} | history_invalid_response raised at: {raised} | terminal={terminal} "
                                 f"result_bytes={len(json.dumps(dispatched['result']))}") from None

    def dispatch(self, run):
        context, route_path, _, run_handle = run
        return self.attempt('dispatch', *context, '--route', route_path, '--run-handle', run_handle)

    def released(self, count):
        """`count` runs have reached `released` (their slots retired) on the current host."""
        return len([s for s in self.stopped_runs if s == ('driver', 'retiring', 'released')]) >= count

    def wait_released(self, count):
        """Wait for `count` runs to reach `released`; on timeout, say where the runs stopped."""
        try:
            self.wait_for(lambda: self.released(count), seconds=30)
        except AssertionError:
            self.fail(f'{count} runs were not all released; the runs stopped at: '
                      f'{[s for s in self.stopped_runs if s[0] == "driver"][-8:]}; held: {self.held()}')

    def admitted_then_failed(self, run):
        """The claim is admitted, then the run fails before launch (the store's claim bind is refused)."""
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'bind_claim',
                               side_effect=HistoryError('history_service_unavailable')):
            code, report = self.dispatch(run)
        self.assertEqual((2, 'run_failed'), (code, report.get('reason_code')), report)


class HostSlotLifecycleTests(HostSlotHarness):
    def test_M1_M3_M4_four_runs_end_on_their_failure_exits_then_a_fifth_dispatches_without_a_restart(self):
        """B0-6 invariant, host slots: with 3 slots, four runs end on these paths (cancel before spawn,
        spawn failure, admitted then failed, orphan preparation), then a fifth dispatches with no restart.
        On 0.8.38 the first three hold all three slots for the host's lifetime and the fourth is refused
        `preparation_full`."""
        self.succeed()
        baseline = self.held()
        self.assertEqual({'runs': 0, 'preparations': 0, 'workers': 0, 'results': 0, 'executions': 0,
                          'monitor': 0}, baseline)

        # 1. Cancelled after its claim, before its child is spawned.
        run = self.open_run()
        original_enter = owned_execution.OwnedExecutionRegistry.enter

        def cancelled_first(registry, ticket):
            with registry._lock:
                registry._request_stop(registry._entry(ticket), 'cancel_requested')
            return original_enter(registry, ticket)

        with mock.patch.object(owned_execution.OwnedExecutionRegistry, 'enter', cancelled_first):
            code, dispatched = self.dispatch(run)
        self.assertEqual(0, code, dispatched)
        self.assertEqual('cancelled', dispatched['bridge_report']['outcome'], dispatched)
        self.record(run[0], run[1], run[3], dispatched)
        self.wait_released(1)

        # 2. The process factory refuses: no child exists.
        class Refused(REAL_POPEN):
            def __init__(self, *arguments, **options):
                raise FileNotFoundError(2, 'No such file or directory')

        run = self.open_run()
        with mock.patch.object(owned_execution, '_POPEN', Refused):
            code, dispatched = self.dispatch(run)
        self.assertEqual(0, code, dispatched)
        self.assertEqual('launch_failed', dispatched['bridge_report']['outcome'], dispatched)
        self.record(run[0], run[1], run[3], dispatched)
        self.wait_released(2)

        # 3. Admitted, then failed before launch: settled at the host's replacement, holding meanwhile.
        self.admitted_then_failed(self.open_run())

        # 4. The run's own preparation cleanup fails once at retirement (the orphan path).
        run = self.open_run()
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        original_remove, failures = codex_preparation._remove, [1]

        def remove_fails_once(path):
            if failures:
                failures.pop()
                return False
            return original_remove(path)

        with mock.patch.object(codex_preparation, '_remove', remove_fails_once):
            self.record(run[0], run[1], run[3], dispatched)
            self.wait_for(lambda: self.released(3) and not failures, seconds=30)
        # Its preparation is given back and removed by the retried cleanup.
        self.wait_for(lambda: self.held()['preparations'] == 1, seconds=30)

        # 5. A fifth run dispatches and completes, with no restart of the service.
        run = self.open_run()
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        self.record(run[0], run[1], run[3], dispatched)
        self.wait_released(4)
        self.assertEqual([], self.replacements)
        # Only the admitted-then-failed run holds anything: its preparation, worker and result entry.
        self.wait_for(lambda: self.held() == {'runs': 1, 'preparations': 1, 'workers': 1, 'results': 1,
                                              'executions': 0, 'monitor': 0}, seconds=30)


class PreparationCleanupLifecycleTests(HostSlotHarness):
    @requirements('PREPCLEAN-1', 'PREPCLEAN-2', 'PREPCLEAN-3',
                  why_not_scenario='Canonical CLI/service-loop lifecycle: real folder, durable memory holds, status and automatic idle replacement boundary.')
    def test_PREPCLEAN_pending_cleanup_defers_idle_replacement_then_removes_and_replaces(self):
        self.succeed()
        run = self.open_run()
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        host = self.hosts[-1]
        thread = [t for t in self.threads if t.name.startswith('test-project-host-')][-1]
        failed_twelve, allow_thirteen, idle_checked = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(allow_thirteen.set)
        attempts, folders = [], []
        original_remove = codex_preparation.remove_private_directory
        original_retry = project_driver.RunDriver._retry_cleanup

        def remove(path):
            attempts.append(len(attempts) + 1)
            folders.append(path)
            if len(attempts) <= 12:
                if len(attempts) == 12:
                    failed_twelve.set()
                return  # Physical no-op: directory remains, despite no exception.
            return original_remove(path)

        def retry(driver, handle):
            if driver is host._driver and failed_twelve.is_set() and not allow_thirteen.is_set():
                return  # Parent-coordinated fault gate, not a production retry pause.
            return original_retry(driver, handle)

        original_idle, original_clock = host.idle_ns, host._clock_ns
        def idle():
            result = original_idle()
            if failed_twelve.is_set():
                idle_checked.set()
            return result

        with mock.patch.object(codex_preparation, 'remove_private_directory', side_effect=remove), \
             mock.patch.object(project_driver.RunDriver, '_retry_cleanup', retry), \
             mock.patch.object(project_driver, 'CLEANUP_RETRY_SECONDS', .001), \
             mock.patch.object(project_driver, 'CLEANUP_RETRY_MAX_SECONDS', .002), \
             mock.patch.object(host, 'idle_ns', side_effect=idle):
            self.record(run[0], run[1], run[3], dispatched)
            self.assertTrue(failed_twelve.wait(10), 'cleanup did not reach twelve physical failures')
            self.wait_for(lambda: bool(host._driver._giving_back), seconds=5)
            folder = folders[0]
            self.assertTrue(all(path == folder for path in folders))
            # Move the host's idle clock past the production 15 minute deadline; no sleeping through it.
            idle_checked.clear()
            host._clock_ns = lambda: original_clock() + 2_000_000_000_000
            self.assertTrue(idle_checked.wait(5), 'production loop did not check the idle boundary')
            self.assertTrue(thread.is_alive(), 'pending folder cleanup lost its live custodian at idle replacement')
            self.assertEqual(12, len(attempts))
            self.assertTrue(folder.is_dir())
            self.assertEqual(1, self.held(host)['preparations'])
            pending = self.cli('learning-status')
            warning = ('A preparation folder could not be removed. The project service keeps retrying in the '
                       'background and holds its slot until removal is confirmed.')
            self.assertEqual([warning], pending['project_service']['warnings'])
            self.assertFalse(pending['project_service']['replaced_when_idle'])
            for kind in ('driver_entry', 'preparation'):
                self.assertEqual(1, pending['project_holds'][kind]['held'])
            history_path = self.state.root / 'projects' / self.project_id / 'history.sqlite3'
            with contextlib.closing(sqlite3.connect('file:' + str(history_path) + '?mode=ro', uri=True)) as db:
                evidence = db.execute("SELECT evidence FROM project_holds WHERE kind='preparation' AND state='held'").fetchone()[0]
                self.assertEqual('cleanup_unknown', json.loads(evidence)['reason'])
            host._clock_ns = original_clock
            allow_thirteen.set()
            self.wait_for(lambda: not folder.exists() and self.held(host)['preparations'] == 0, seconds=5)
            self.assertEqual(13, len(attempts))
            def cleared():
                report = self.cli('learning-status')
                return (report['project_service']['warnings'] == [] and
                        all(report['project_holds'][kind]['held'] == 0 for kind in ('preparation', 'driver_entry')))
            self.wait_for(cleared, seconds=5)
            # Removal proved and holds retired: ordinary idle replacement is now safe.
            host._clock_ns = lambda: original_clock() + 2_000_000_000_000
            thread.join(5)
            self.assertFalse(thread.is_alive(), 'clean host did not stop at its idle boundary')
        run = self.open_run()
        self.assertIsNot(host, self.hosts[-1])
        self.assertFalse(folder.exists())
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)


    @requirements('PREPCLEAN-4', why_not_scenario='Canonical CLI/service-loop lifecycle: a permanently refused removal, an update that withdraws the host, and the successor service.')
    def test_PREPCLEAN_4_replacement_proceeds_and_the_successor_resumes_the_removal(self):
        self.succeed()
        run = self.open_run()
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        first = [t for t in self.threads if t.name.startswith('test-project-host-')][-1]
        allow, attempts = threading.Event(), []
        self.addCleanup(allow.set)
        original_remove = codex_preparation.remove_private_directory

        def remove(path):
            attempts.append(path)
            if allow.is_set():
                original_remove(path)

        history_path = self.state.root / 'projects' / self.project_id / 'history.sqlite3'

        def evidence():
            with contextlib.closing(sqlite3.connect('file:' + str(history_path) + '?mode=ro', uri=True)) as db:
                row = db.execute("SELECT state,evidence FROM project_holds WHERE kind='preparation' "
                                 "ORDER BY taken_at_ms DESC").fetchone()
            return None if row is None else (row[0], json.loads(row[1] or '{}'))

        warning = ('A preparation folder could not be removed. The project service keeps retrying in the '
                   'background and holds its slot until removal is confirmed.')
        with mock.patch.object(codex_preparation, 'remove_private_directory', side_effect=remove), \
             mock.patch.object(project_driver, 'CLEANUP_RETRY_SECONDS', .001), \
             mock.patch.object(project_driver, 'CLEANUP_RETRY_MAX_SECONDS', .002):
            self.record(run[0], run[1], run[3], dispatched)
            self.wait_for(lambda: len(attempts) >= 3 and (evidence() or ('', {}))[1].get('removal') == 'pending',
                          seconds=10)
            folder = attempts[0]
            self.assertTrue(folder.is_dir())
            # An update withdraws the service's hint. A pending removal must not keep it alive.
            client_runtime.runtime_hint_path(self.paths, self.project).unlink()
            first.join(15)
            self.assertFalse(first.is_alive(), 'a pending folder removal kept a withdrawn service alive')
            self.assertTrue(folder.is_dir())
            state, facts = evidence()
            self.assertEqual(('released', 'pending', str(folder)), (state, facts['removal'], facts['workspace']))
            # The successor loads the durable record, warns, and keeps retrying with the same backoff.
            self.start_project_host(self.project)
            self.assertIsNot(first, self.threads[-1])
            self.wait_for(lambda: self.cli('learning-status')['project_service']['warnings'] == [warning],
                          seconds=15)
            seen = len(attempts)
            self.wait_for(lambda: len(attempts) >= seen + 3, seconds=10)
            self.assertTrue(folder.is_dir())
            self.assertEqual([warning], self.cli('learning-status')['project_service']['warnings'])
            allow.set()
            self.wait_for(lambda: not folder.exists(), seconds=10)
            self.wait_for(lambda: self.cli('learning-status')['project_service']['warnings'] == [], seconds=10)
            self.wait_for(lambda: (evidence() or ('', {}))[1].get('removal') == 'removed', seconds=10)
            self.assertNotIn('workspace', evidence()[1])


    @requirements('PREPCLEAN-4', why_not_scenario='Canonical service-loop lifecycle: an update withdraws a host whose folder removal is permanently refused.')
    def test_PREPCLEAN_4_a_refused_removal_never_keeps_a_withdrawn_host_alive(self):
        self.succeed()
        run = self.open_run()
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        host = self.hosts[-1]
        thread = [t for t in self.threads if t.name.startswith('test-project-host-')][-1]
        attempts = []
        with mock.patch.object(codex_preparation, 'remove_private_directory', side_effect=attempts.append), \
             mock.patch.object(project_driver, 'CLEANUP_RETRY_SECONDS', .001), \
             mock.patch.object(project_driver, 'CLEANUP_RETRY_MAX_SECONDS', .002):
            self.record(run[0], run[1], run[3], dispatched)
            self.wait_for(lambda: len(attempts) >= 3 and bool(host._driver._giving_back), seconds=10)
            self.assertTrue(attempts[0].is_dir())
            client_runtime.runtime_hint_path(self.paths, self.project).unlink()
            thread.join(15)
            self.assertFalse(thread.is_alive(), 'a pending folder removal kept a withdrawn service alive')
            self.assertTrue(attempts[0].is_dir())  # the folder is still there: its removal stays pending


class DispatchSlotRegistryTests(unittest.TestCase):
    @requirements('M11-4', why_not_scenario='Checks the evidence binding consumed by the lifetime-cap guard.')
    def test_M11_registration_limit_is_bound_to_the_busy_drain_replacement_scenario(self):
        entry = json.loads(Path(__file__).with_name('lifetime_caps.json').read_text())['sites'][
            'project_driver.py::_register']
        self.assertEqual('test_M11_busy_exhaustion_refuses_then_drains_replaces_and_dispatches_the_retried_run',
                         entry.get('test'))
        for word in ('refus', 'busy', 'drain', 'replac'):
            self.assertIn(word, entry['ends'].lower())

