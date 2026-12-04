"""Shared body of the collector-exit process tests (CI 0.8.78 N5: split by test into test_collector_exit and test_collector_exit_b; each module runs only its own tests)."""
from tests.support import ORCHESTRATION_ROOT, TEMP_ROOT  # noqa: F401  (bootstraps the import path)
import contextlib
import json
import os
import signal
import subprocess
import sys
import time

import tests.test_account_host as host_tests

from codex_agents import collector_exit
from codex_agents.collector_client import CollectorClient


WHERE = r"(?:[A-Za-z0-9_.-]{1,64}\.py|<other>):[0-9]{1,6} [A-Za-z_<>][A-Za-z0-9_<>]{0,63}"



FALSE_WRAPPER = '''
import sys
sys.path.insert(0, sys.argv[1])
from codex_agents import account_host
class Falsy(SystemExit):
    def __bool__(self):
        raise RuntimeError("truth value of a secret")
calls = []
real = account_host.AccountServiceHost.serve_once
def failing(self):
    calls.append(1)
    if len(calls) == 50:
        raise Falsy(0)
    return real(self)
account_host.AccountServiceHost.serve_once = failing
sys.argv = [sys.argv[1] + "/collector_host.py", "--state-root", sys.argv[2]]
import runpy
runpy.run_path(sys.argv[0], run_name="__main__")
'''

THREAD_WRAPPER = '''
import sys
sys.path.insert(0, sys.argv[1])
from codex_agents import learning_store
def failing(self, connection):
    raise RuntimeError("a secret value from the collector thread")
learning_store.CollectorServer._handle = failing
sys.argv = [sys.argv[1] + "/collector_host.py", "--state-root", sys.argv[2]]
import runpy
runpy.run_path(sys.argv[0], run_name="__main__")
'''

RESTART_WRAPPER = '''
import sys
sys.path.insert(0, sys.argv[1])
from codex_agents import account_restart
account_restart.CHECK_EVERY_SECONDS = 0.05
account_restart.decide = lambda *args, **kwargs: {'action': 'restart', 'lane': 'ingress',
                                                  'cause': 'ingress_cleanup_failed', 'held': {}}
sys.argv = [sys.argv[1] + "/collector_host.py", "--state-root", sys.argv[2]]
import runpy
runpy.run_path(sys.argv[0], run_name="__main__")
'''

IDLE_WRAPPER = '''
import sys
sys.path.insert(0, sys.argv[1])
from codex_agents import account_restart
account_restart.CHECK_EVERY_SECONDS = 3600  # the check never runs during this test
sys.argv = [sys.argv[1] + "/collector_host.py", "--state-root", sys.argv[2]]
import runpy
runpy.run_path(sys.argv[0], run_name="__main__")
'''

WRAPPER = '''
import sys
sys.path.insert(0, sys.argv[1])
from codex_agents import account_host
calls = []
real = account_host.AccountServiceHost.serve_once
def failing(self):
    calls.append(1)
    if len(calls) == 50:
        raise RuntimeError("a secret value from the loop")
    return real(self)
account_host.AccountServiceHost.serve_once = failing
sys.argv = [sys.argv[1] + "/collector_host.py", "--state-root", sys.argv[2]]
import runpy
runpy.run_path(sys.argv[0], run_name="__main__")
'''


# O10 SD3 (ANALYSIS-0.4.0-SD3-shutdown.md): a SIGTERM whose SystemExit is swallowed was lost; the
# collector served on and never wrote an exit record. Each wrapper sends the collector its own
# SIGTERM at a set point once it is serving, and keeps the interpreter running Python code there
# so the handler runs exactly at that point.
_SELF_SIGTERM = '''
import os, signal, sys, threading, time
sys.path.insert(0, sys.argv[1])
STATE = sys.argv[2]
def sigterm_here():
    open(os.path.join(STATE, 'sd3-sigterm-sent'), 'w').close()  # the test checks it was sent
    os.kill(os.getpid(), signal.SIGTERM)
    end = time.monotonic() + 2
    while time.monotonic() < end:  # the handler runs (and raises) in here
        pass
'''

# SD3-1: the signal lands while a health note is being published (as in all six reproductions).
PUBLISH_SIGTERM_WRAPPER = _SELF_SIGTERM + '''
from codex_agents import lane_health
real, calls = lane_health.replace, []
def replace(*args, **changes):
    if threading.current_thread() is threading.main_thread():
        calls.append(1)
        if len(calls) == 300:
            sigterm_here()
    return real(*args, **changes)
lane_health.replace = replace
sys.argv = [sys.argv[1] + "/collector_host.py", "--state-root", sys.argv[2]]
import runpy
runpy.run_path(sys.argv[0], run_name="__main__")
'''

# SD3-2: any code on the main thread that swallows the handler's exception.
SWALLOW_WRAPPER = _SELF_SIGTERM + '''
from codex_agents import account_host
real, calls = account_host.AccountServiceHost.serve_once, []
def serve_once(self):
    calls.append(1)
    if len(calls) == 300:
        try:
            sigterm_here()
        except BaseException:
            pass
    return real(self)
account_host.AccountServiceHost.serve_once = serve_once
sys.argv = [sys.argv[1] + "/collector_host.py", "--state-root", sys.argv[2]]
import runpy
runpy.run_path(sys.argv[0], run_name="__main__")
'''

# SD3-3: the exception is swallowed and the owner step then never returns, so the loop never sees
# the stop: only the watchdog armed by the signal can end it (bounds shortened to 1 s and 5 s).
STUCK_WRAPPER = _SELF_SIGTERM + '''
from codex_agents import account_host, shutdown_watchdog
shutdown_watchdog.ShutdownWatchdog.__init__.__kwdefaults__.update(bound_seconds=1, hard_stop_seconds=5)
real, calls = account_host.AccountServiceHost.serve_once, []
def serve_once(self):
    calls.append(1)
    if len(calls) == 300:
        try:
            sigterm_here()
        except BaseException:
            pass
        time.sleep(3600)
    return real(self)
account_host.AccountServiceHost.serve_once = serve_once
sys.argv = [sys.argv[1] + "/collector_host.py", "--state-root", sys.argv[2]]
import runpy
runpy.run_path(sys.argv[0], run_name="__main__")
'''


class CollectorExitProcessBase(host_tests.AccountHostTests):
    """The real collector process: each way it stops is recorded, and the next one reports it."""

    def wait_gone(self):
        end = time.monotonic() + 20
        while self.processes('collector_host.py'):
            self.assertLess(time.monotonic(), end,
                            f'collector did not stop: {self.late_stop()}' if time.monotonic() >= end else '')
            time.sleep(.05)

    def ready_status(self):
        """Start a collector through `learning-status` and wait until it is ready. Under load its
        account service can still be starting when the first status answers (C13g)."""
        end = time.monotonic() + 20
        while True:
            code, status = self.cli('learning-status', expected=None)
            # O10 ST1: a starting account now says so; both are retried.
            if (code, status.get('ready')) != (1, False) or status.get('reason_code') not in {
                    'status_account_unavailable', 'status_account_starting'}:
                self.assertEqual((0, True), (code, status.get('ready')), json.dumps(status))
                return status
            self.assertLess(time.monotonic(), end, json.dumps(status))  # Retries stop after 20 s.
            time.sleep(.2)

    def previous_exit(self):
        status = self.ready_status()  # Starts a new collector.
        return status.get('collector_previous_exit'), json.dumps(status)

    def test_S1_U9a_status_reports_how_long_each_start_up_phase_took(self):
        status = self.ready_status()
        phases = status.get('collector_startup_ms')
        self.assertEqual({'ledger_open', 'collector', 'account'}, set(phases), json.dumps(status))
        for name, value in phases.items():
            self.assertIs(int, type(value), name)
            self.assertGreaterEqual(value, 0, name)
        self.assertLess(sum(phases.values()), 60_000)  # milliseconds, not some other unit

    def test_C10_a_signal_is_recorded(self):
        self.ready_status()
        for pid in self.processes('collector_host.py'):
            os.kill(pid, signal.SIGTERM)
        self.wait_gone()
        record, _ = self.previous_exit()
        self.assertEqual('signal', record['cause'])

    def test_C10_a_shutdown_request_is_recorded(self):
        self.ready_status()
        CollectorClient(self.paths.socket, timeout=2).shutdown()
        self.wait_gone()
        record, _ = self.previous_exit()
        self.assertEqual('requested', record['cause'])
        # SD1: the host times its own shutdown steps, and status shows them with the previous exit.
        self.assertEqual({'account_close', 'account_drain', 'server_stop'}, set(record['stop_ms']))
        self.assertTrue(all(type(value) is int and value >= 0 for value in record['stop_ms'].values()))

    def test_C10_an_error_in_the_account_loop_is_recorded_without_its_message(self):
        process = subprocess.Popen([sys.executable, '-I', '-B', '-S', '-c', WRAPPER, str(ORCHESTRATION_ROOT),
                                    str(self.state.root)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        process.wait(timeout=30)
        self.wait_gone()
        record, text = self.previous_exit()
        self.assertEqual(('error', 'RuntimeError'), (record['cause'], record['error']))
        self.assertTrue(record['where'])
        self.assertTrue(all(__import__('re').fullmatch(WHERE, item) for item in record['where']), record['where'])
        self.assertNotIn('secret', text)

    def run_wrapper(self, source):
        process = subprocess.Popen([sys.executable, '-I', '-B', '-S', '-c', source, str(ORCHESTRATION_ROOT),
                                    str(self.state.root)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        return process

    def test_H1c_3_a_stuck_account_with_nothing_running_stops_itself_and_records_why(self):
        process = self.run_wrapper(RESTART_WRAPPER)
        process.wait(timeout=60)
        self.wait_gone()
        # C5 (review 040-s1-h1c): the exit record keeps a cause older readers know; the restart's lane
        # and cause are in account-restart.json.
        record, _ = self.previous_exit()
        self.assertEqual('requested', record['cause'])
        from codex_agents import account_restart
        last = account_restart.last_restart(self.state.root)
        self.assertEqual(('ingress', 'ingress_cleanup_failed'), (last['lane'], last['cause']))

    def test_E1_the_last_self_restart_is_shown_from_start_up(self):
        from codex_agents import account_restart
        self.state.root.mkdir(parents=True, exist_ok=True)
        self.assertTrue(account_restart.record_restart(self.state.root, lane='ingress', cause='ingress_cleanup_failed',
                                                       now_ms=1_700_000_000_000, mono_ns=1))
        process = self.run_wrapper(IDLE_WRAPPER)
        end = time.monotonic() + 30
        while True:
            code, status = self.cli('learning-status', expected=None)
            text = ' '.join((status.get('account_health') or {}).get('attention') or [])
            if 'restarted itself at' in text:
                break
            self.assertLess(time.monotonic(), end, json.dumps(status))
            time.sleep(.2)
        self.assertIn('ingress_cleanup_failed', text)
        process.terminate()

    def test_C10a_an_error_in_the_collector_thread_is_recorded(self):
        process = self.run_wrapper(THREAD_WRAPPER)
        end = time.monotonic() + 20
        while not self.paths.socket.exists():
            self.assertLess(time.monotonic(), end)
            time.sleep(.05)
        with contextlib.suppress(Exception):
            CollectorClient(self.paths.socket, timeout=2).health()  # The thread fails on this request.
        process.wait(timeout=30)
        record, text = self.previous_exit()
        self.assertEqual(('error', 'RuntimeError'), (record['cause'], record['error']))
        self.assertNotIn('secret', text)

    def test_C10c_an_exception_that_is_false_is_still_recorded_and_the_ledger_released(self):
        process = self.run_wrapper(FALSE_WRAPPER)
        process.wait(timeout=30)
        self.assertEqual(0, process.returncode)  # 0.8.27 swallows an owner-loop SystemExit the same way.
        record, _ = self.previous_exit()
        self.assertEqual(('error', 'Exception'), (record['cause'], record['error']))

    def test_C10a_a_removed_socket_is_recorded(self):
        self.ready_status()
        self.paths.socket.unlink()
        self.wait_gone()
        record, _ = self.previous_exit()
        self.assertEqual('state_removed', record['cause'])

    def stopped_by_itself(self, process, seconds=20):
        try:
            return process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            sent = (self.state.root / 'sd3-sigterm-sent').exists()
            self.fail(f'the collector still runs {seconds} s after its own SIGTERM: the stop was lost'
                      if sent else f'the wrapper never sent its SIGTERM in {seconds} s (test setup)')

    def test_SD3_1_a_signal_while_a_health_note_is_published_still_stops_the_collector(self):
        process = self.run_wrapper(PUBLISH_SIGTERM_WRAPPER)
        self.assertEqual(0, self.stopped_by_itself(process))
        self.assertEqual('signal', collector_exit.read_exit(self.state.root)['cause'])

    def test_SD3_2_a_signal_whose_exception_is_swallowed_still_stops_the_collector(self):
        process = self.run_wrapper(SWALLOW_WRAPPER)
        self.assertEqual(0, self.stopped_by_itself(process))
        self.assertEqual('signal', collector_exit.read_exit(self.state.root)['cause'])

    def test_SD3_3_a_lost_signal_in_a_step_that_never_returns_is_ended_within_the_bound(self):
        process = self.run_wrapper(STUCK_WRAPPER)
        self.assertEqual(3, self.stopped_by_itself(process))  # FORCED_EXIT_CODE, by the timer
        record = collector_exit.read_exit(self.state.root)
        self.assertEqual(('stop_forced', 'signal_received'), (record['cause'], record.get('stalled_in')))

    # The inherited AccountHostTests tests run once in their own module.
    for name in [n for n in dir(host_tests.AccountHostTests) if n.startswith('test_')]:
        locals()[name] = None
    del name



