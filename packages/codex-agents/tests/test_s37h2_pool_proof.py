"""S37-POOL-1a..1c: closing the proof gaps of the per-project pool test (reviews/040-s37a/RESULT-pool1-review.md).

Real dispatch processes and fake provider children, as in test_s37h_project_pool. Each child is its own process group; the
group a run owns is read from the project's launch journal (the child pid the service recorded for that run), never guessed.
"""
import json
import signal
import unittest
import os
import time
from types import SimpleNamespace
from unittest import mock

from codex_agents import bridge, client_runtime, owned_execution, project_driver
from tests.learning_support import FAKE_CHILD
from tests.test_project_driver import DriverHarness
from test_framework import requirements
from tests.test_bridge import null_filled, result

PER_PROJECT = 3
WHY = 'Real dispatch processes and fake provider children check the project service boundary; no client scenario is involved.'


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


class PoolHelpers(DriverHarness):
    def prepare(self, count, frames):
        runs = [self.open_run() for _ in range(count)]
        self.frames('codex', frames)
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        return runs

    def children(self):
        return [i for i in self.invocations('codex') if 'exec' in i['argv']]

    def alive(self, pgid):
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        return True

    def cancel(self, run):
        return self.cli('learning-cancel-run', '--orchestration-handle', run[2], '--run-handle', run[3])

    def recorded_groups(self):
        """{run_handle: child pid} from the project's launch journal: the group the service itself recorded for each run."""
        found = {}
        for path in (self.state.root / 'projects').glob('*/launches/*.json'):
            try:
                entry = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            child = entry.get('child') if isinstance(entry, dict) else None
            if isinstance(child, dict) and isinstance(child.get('pid'), int):
                found[entry.get('run_handle')] = child['pid']
        return found

    def settle(self, runs, processes, count):
        """Wait until PER_PROJECT children run and every other dispatch ended; returns (running, refused)."""
        self.wait_for(lambda: len(self.children()) == PER_PROJECT
                      and sum(p.poll() is not None for p in processes) == count - PER_PROJECT, seconds=90)
        running = [(run, p) for run, p in zip(runs, processes) if p.poll() is None]
        refused = [(run, p) for run, p in zip(runs, processes) if p.poll() is not None]
        self.assertEqual(PER_PROJECT, len(running))
        for _run, process in refused:
            output, errors = process.communicate(timeout=30)
            self.assertEqual(2, process.returncode, (output + errors).decode(errors='replace'))
            reply = json.loads(output)
            self.assertEqual('preparation_full', reply.get('reason_code'), (reply, errors.decode(errors='replace')[-1500:]))
            self.assertNotIn('dispatch_invalid_response', output.decode(errors='replace'))
        return running, refused


class PoolProofTests(PoolHelpers):
    @requirements('S37-POOL-1a', why_not_scenario=WHY)
    def test_S37_POOL_1a_a_cancel_ends_that_runs_group_and_no_other(self):
        runs = self.prepare(4, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs]
        running, _refused = self.settle(runs, processes, 4)
        self.wait_for(lambda: len(self.recorded_groups()) == PER_PROJECT, seconds=30)
        groups = self.recorded_groups()
        launched = {child['pgid'] for child in self.children()}
        self.assertEqual(launched, set(groups.values()), 'the journal records the groups the children really run in')
        for run, _process in running:
            self.assertIn(run[3], groups)
        victim_run, victim_process = running[0]
        victim = groups[victim_run[3]]
        others = [groups[run[3]] for run, _p in running[1:]]
        self.cancel(victim_run)
        output, errors = victim_process.communicate(timeout=60)
        self.assertEqual(0, victim_process.returncode, (output + errors).decode(errors='replace'))
        self.wait_for(lambda: not self.alive(victim), seconds=30)
        # Right after the cancel: the group that ended is the victim's recorded one, and every other provider group lives.
        self.assertEqual([True, True], [self.alive(group) for group in others])
        for _run, process in running[1:]:
            self.assertIsNone(process.poll())
        for run, process in running[1:]:
            self.cancel(run)
            process.communicate(timeout=60)
        self.wait_for(lambda: not any(self.alive(group) for group in groups.values()), seconds=30)

    def complete(self, count):
        gate = self.tools / 'release-children'
        runs = self.prepare(count, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'wait_for': str(gate)},
                                    {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs]
        running, _refused = self.settle(runs, processes, count)
        gate.write_text('go')
        for _run, process in running:
            output, errors = process.communicate(timeout=90)
            text = (output + errors).decode(errors='replace')
            self.assertEqual(0, process.returncode, text)
            self.assertEqual('result', json.loads(output)['bridge_report']['outcome'], text)
            self.assertNotIn('dispatch_invalid_response', text)
        self.assertEqual(PER_PROJECT, len(self.children()))

    @requirements('S37-POOL-1b', why_not_scenario=WHY)
    def test_S37_POOL_1b_four_submissions_three_complete(self):
        self.complete(4)

    @requirements('S37-POOL-1b', why_not_scenario=WHY)
    def test_S37_POOL_1b_five_submissions_three_complete(self):
        self.complete(5)

    @requirements('S37-POOL-1b', why_not_scenario=WHY)
    def test_S37_POOL_1b_six_submissions_three_complete(self):
        self.complete(6)


class BusyLaneTests(PoolHelpers):
    """S37-POOL-1d: the writer lane's queue is bounded (EARLIER_SLOTS). When it is full at the step that takes a run's
    preparation, the run is asked again, never answered as a final refusal. Under load the 5th/6th submission used to
    read `history_writer_busy`, which the client reports as `dispatch_unavailable` (FLAKES.md F6)."""

    @requirements('S37-POOL-1d', why_not_scenario=WHY)
    def test_S37_POOL_1d_a_busy_writer_lane_never_turns_a_full_pool_into_dispatch_unavailable(self):
        from codex_agents.history_contracts import HistoryError
        from codex_agents.result_persistence import ResultPersistenceLane
        original, asked = ResultPersistenceLane.memory_hold, {}

        def busy(lane, operation, *arguments):
            if operation == 'take_preparation':
                # The fixed step: the lane is full the first two times each run's take is asked (once while the client's
                # own prepare is answered, once from the driver's next step).
                asked[arguments[:2]] = asked.get(arguments[:2], 0) + 1
                if asked[arguments[:2]] <= 2:
                    raise HistoryError('history_writer_busy')
            return original(lane, operation, *arguments)

        runs = self.prepare(4, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        with mock.patch.object(ResultPersistenceLane, 'memory_hold', busy):
            processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs]
            running, refused = self.settle(runs, processes, 4)
        self.assertEqual(1, len(refused))
        # At least three asks each: the two injected busy answers, then one that got through. Real lane maintenance may add
        # more legitimate busy retries, so the count is a floor, never exact.
        self.assertEqual(4, len(asked))
        self.assertTrue(all(count >= 3 for count in asked.values()), asked)
        for run, process in running:
            self.cancel(run)
            process.communicate(timeout=60)

    @requirements('S37-POOL-1d', why_not_scenario=WHY)
    def test_S37_POOL_1d_a_lane_that_stays_busy_ends_the_run_plainly_and_releases_it(self):
        from codex_agents import project_driver
        from codex_agents.history_contracts import HistoryError
        from codex_agents.result_persistence import ResultPersistenceLane
        original, drivers, advance = ResultPersistenceLane.memory_hold, [], project_driver.RunDriver._advance

        def busy(lane, operation, *arguments):
            if operation == 'take_preparation':
                raise HistoryError('history_writer_busy')
            return original(lane, operation, *arguments)

        def seen(driver, run):
            if driver not in drivers:
                drivers.append(driver)
            return advance(driver, run)

        runs = self.prepare(1, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        # The run's own registered-idle bound is the deadline for asking again (no new clock).
        with mock.patch.object(project_driver, 'REGISTERED_IDLE_SECONDS', 1.0), \
                mock.patch.object(project_driver.RunDriver, '_advance', seen), \
                mock.patch.object(ResultPersistenceLane, 'memory_hold', busy):
            process = self.separate_dispatch(runs[0][0], runs[0][1], runs[0][3])
            output, errors = process.communicate(timeout=60)
            reply = json.loads(output)
            self.assertEqual(2, process.returncode, (output + errors).decode(errors='replace'))
            self.assertEqual('run_unavailable', reply.get('reason_code'), reply)
            self.wait_for(lambda: drivers and not any(run.key[0] == runs[0][3] for d in drivers for run in d._runs.values()),
                          seconds=30)
        self.assertEqual([], self.children())

    @requirements('S37-POOL-1d', why_not_scenario=WHY)
    def test_S37_POOL_1d_the_busy_retry_ends_before_the_client_stops_waiting(self):
        from codex_agents import client_runtime, preparation_reasons, project_driver
        self.assertIs(client_runtime.PREPARE_WAIT_SECONDS, preparation_reasons.PREPARE_WAIT_SECONDS)
        self.assertLessEqual(project_driver.busy_retry_seconds(),
                             preparation_reasons.PREPARE_WAIT_SECONDS - preparation_reasons.BUSY_RETRY_MARGIN_SECONDS)
        self.assertGreater(preparation_reasons.BUSY_RETRY_MARGIN_SECONDS, 0)

    @requirements('S37-POOL-1d', why_not_scenario=WHY)
    def test_S37_POOL_1d_a_lane_busy_for_the_whole_wait_delivers_run_unavailable_to_the_client(self):
        from codex_agents import project_driver
        from codex_agents.history_contracts import HistoryError
        from codex_agents.result_persistence import ResultPersistenceLane
        original, advance, aged = ResultPersistenceLane.memory_hold, project_driver.RunDriver._advance, set()

        def busy(lane, operation, *arguments):
            if operation == 'take_preparation':
                raise HistoryError('history_writer_busy')
            return original(lane, operation, *arguments)

        def later(driver, run):
            # Simulated clock: the run was opened as long ago as the production deadline says (no sleeping).
            if run.key not in aged:
                aged.add(run.key)
                run.opened_at -= project_driver.busy_retry_seconds()
            return advance(driver, run)

        runs = self.prepare(1, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        with mock.patch.object(project_driver.RunDriver, '_advance', later), \
                mock.patch.object(ResultPersistenceLane, 'memory_hold', busy):
            process = self.separate_dispatch(runs[0][0], runs[0][1], runs[0][3])
            output, errors = process.communicate(timeout=60)
        reply = json.loads(output)
        self.assertEqual('run_unavailable', reply.get('reason_code'), reply)
        self.assertEqual([], self.children())


# A fake client whose process ignores SIGTERM and SIGHUP, and which starts two members that ignore them too: one in its
# own group, one that left it (its own session). Their pids are written beside the tools for the test.
STUBBORN = '''\
import os, signal, subprocess, sys
signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGHUP, signal.SIG_IGN)
if "exec" in sys.argv and "--help" not in sys.argv and "--version" not in sys.argv:
    code = ("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); signal.signal(signal.SIGHUP, signal.SIG_IGN);"
            " time.sleep(600)")
    pids = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid,
            subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True).pid]
    with open(os.path.join(sys.argv[1], "members.json"), "w") as handle:
        handle.write(repr(pids))
    with open(os.path.join(sys.argv[1], "all-members.txt"), "a") as handle:
        handle.write(" ".join(map(str, pids)) + "\\n")
'''


class StubbornChildTests(PoolHelpers):
    def setUp(self):
        super().setUp()
        (self.tools / 'fake_child.py').write_text(STUBBORN + FAKE_CHILD)

    @requirements('S37-POOL-1c', why_not_scenario=WHY)
    def test_S37_POOL_1c_an_acknowledged_cancel_ends_a_child_that_ignores_term(self):
        runs = self.prepare(1, [{'type': 'thread.started', 'thread_id': 'stubborn'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        process = self.separate_dispatch(runs[0][0], runs[0][1], runs[0][3])
        try:
            self.wait_for(lambda: len(self.children()) == 1 and (self.tools / 'members.json').exists(), seconds=40)
        except AssertionError:
            raise AssertionError((self.children(), sorted(p.name for p in self.tools.iterdir()), process.poll(),
                                  process.stdout.read1(2000) if process.poll() is not None else None))
        child = self.children()[0]
        members = json.loads((self.tools / 'members.json').read_text().replace('(', '[').replace(')', ']'))
        self.assertTrue(all(not gone(pid) for pid in [child['pid'], *members]))
        time.sleep(2)  # The service's tree tracking polls every quarter second; it has seen both members by now.
        reply = self.cancel(runs[0])
        self.assertTrue(reply, 'the cancel is acknowledged')
        output, errors = process.communicate(timeout=60)
        report = json.loads(output)['bridge_report']
        self.assertEqual('cancelled', report['terminal_state'], (output + errors).decode(errors='replace'))
        pids = {'child': child['pid'], 'same_group_member': members[0], 'left_group_member': members[1]}
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not (all(gone(pid) for pid in pids.values()) and not self.alive(child['pgid'])):
            time.sleep(0.1)
        survivors = {name: pid for name, pid in pids.items() if not gone(pid)}
        self.assertEqual({}, survivors, 'an acknowledged cancel left these processes running')
        self.assertFalse(self.alive(child['pgid']), 'the child process group is left')

    @requirements('S37-POOL-1c', why_not_scenario=WHY)
    def test_S37_POOL_1c_a_failed_owned_stop_signal_is_followed_by_the_executors_own_kill(self):
        """owned_execution catches a failed signal (OSError); the run's own cleanup then still ends the group."""
        failed = []

        def refuse(group, number):
            failed.append((group, number))
            raise PermissionError('the stop signal failed')

        wrapper = SimpleNamespace(**{name: getattr(os, name) for name in dir(os) if not name.startswith('__')})
        wrapper.killpg = refuse
        runs = self.prepare(1, [{'type': 'thread.started', 'thread_id': 'stubborn'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        process = self.separate_dispatch(runs[0][0], runs[0][1], runs[0][3])
        self.wait_for(lambda: len(self.children()) == 1 and (self.tools / 'members.json').exists(), seconds=60)
        child = self.children()[0]
        time.sleep(2)
        with mock.patch.object(owned_execution, 'os', wrapper):
            self.cancel(runs[0])
            output, errors = process.communicate(timeout=60)
        self.assertTrue(failed, 'the owned stop signal was attempted and refused')
        self.assertEqual('cancelled', json.loads(output)['bridge_report']['terminal_state'], (output + errors).decode(errors='replace'))
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and (self.alive(child['pgid']) or not gone(child['pid'])):
            time.sleep(0.1)
        self.assertFalse(self.alive(child['pgid']), 'the child process group is left after a failed owned signal')

    @requirements('S37-POOL-1c', why_not_scenario=WHY)
    def test_S37_POOL_1c_an_escaped_member_keeps_the_slot_and_the_owner_is_told(self):
        """Decision 711: an immediate cancel (tracking slowed, so it has not adopted a new-session member) kills the run's
        process group but is not guaranteed to stop the escaped member. The safe outcome is asserted: the run's slot is
        never released and no reply says it is stopped; the status carries the plain note."""
        runs = self.prepare(1, [{'type': 'thread.started', 'thread_id': 'stubborn'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        # No publication hold: only the unconfirmed cleanup can keep the cancelled run's slot (decision 716).
        hold = mock.patch.object(project_driver, 'PUBLISHED_VIEW_SECONDS', 0)
        hold.start()
        self.addCleanup(hold.stop)
        with mock.patch.object(bridge, 'TRACK_INTERVAL_SECONDS', 30.0):
            process = self.separate_dispatch(runs[0][0], runs[0][1], runs[0][3])
            self.wait_for(lambda: len(self.children()) == 1 and (self.tools / 'members.json').exists(), seconds=60)
            child = self.children()[0]
            members = json.loads((self.tools / 'members.json').read_text().replace('(', '[').replace(')', ']'))
            for pid in members:  # The escaped member is ended by its recorded pid when the test ends.
                self.addCleanup(lambda pid=pid: gone(pid) or os.kill(pid, signal.SIGKILL))
            cancelled = self.cancel(runs[0])
            output, errors = process.communicate(timeout=60)
        self.assertEqual('cancelled', json.loads(output)['bridge_report']['terminal_state'], (output + errors).decode(errors='replace'))
        # The run's own group is ended; the member that left it may still run, and nothing claims otherwise.
        self.wait_for(lambda: not self.alive(child['pgid']), seconds=30)
        self.assertNotEqual('cleanup_confirmed', cancelled.get('cancellation_state'), cancelled)
        self.assertEqual(client_runtime.CLEANUP_NOT_PROVEN_NOTE, cancelled.get('cleanup_note'), cancelled)
        self.assertFalse(gone(members[1]), 'the escaped member must still be running for this check')
        # The REAL capacity count admission uses: the cancelled run's slot is still counted, so of three new submissions
        # only two launch and one is refused preparation_full. A released slot would let all three launch.
        self.addCleanup(self.end_all_members)
        later = [self.open_run() for _ in range(3)]
        processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in later]
        try:
            self.wait_for(lambda: len(self.children()) == 3 and sum(p.poll() is not None for p in processes) == 1, seconds=40)
        except AssertionError:
            self.fail((len(self.children()), [(p.poll(), p.stdout.read1(300) if p.poll() is not None else None) for p in processes]))
        time.sleep(3)  # A third launch, if the slot were free, would show by now.
        self.assertEqual(3, len(self.children()), 'a slot was released while a process of the run may still be running')
        refused = [p for p in processes if p.poll() is not None]
        reply = json.loads(refused[0].communicate(timeout=30)[0])
        self.assertEqual('preparation_full', reply.get('reason_code'), reply)
        for run, running in zip(later, processes):
            if running.poll() is None:
                self.cancel(run)
                running.communicate(timeout=60)

    def end_all_members(self):
        path = self.tools / 'all-members.txt'
        for pid in (int(word) for word in path.read_text().split()) if path.exists() else ():
            if not gone(pid):
                os.kill(pid, signal.SIGKILL)


class CleanupNoteTests(unittest.TestCase):
    """A stop that is not yet proven complete is reported plainly, never as stopped."""

    def reply(self, state):
        result = {'cancellation_state': state}
        view = SimpleNamespace(observed_at_ns=1, result=result)
        client = SimpleNamespace(status=lambda target: view, cancel=lambda target: view)
        with mock.patch.object(client_runtime, '_usage_recovery', return_value=None), \
                mock.patch.object(client_runtime, 'CollectorPaths'), \
                mock.patch.object(client_runtime, 'read_runtime_hint', return_value=(None, 'endpoint', None)), \
                mock.patch.object(client_runtime, 'enroll_clients'), \
                mock.patch.object(client_runtime, 'ControlClient', return_value=client), \
                mock.patch.object(client_runtime, 'ServiceTarget'):
            return client_runtime.run_control_client('s', 'p', 'project.cancel', 'orch', 'run', 1, host_client='x')

    @requirements('S37-POOL-1c', why_not_scenario='A fixed message on the control reply; the real process path is tested above.')
    def test_S37_POOL_1c_a_requested_stop_says_a_process_may_still_run(self):
        self.assertEqual('a process started by this run may still be running; CoCoLo keeps its slot until it is gone',
                         self.reply('stop_requested')['cleanup_note'])

    @requirements('S37-POOL-1c', why_not_scenario='A fixed message on the control reply; the real process path is tested above.')
    def test_S37_POOL_1c_a_confirmed_cleanup_has_no_note(self):
        self.assertNotIn('cleanup_note', self.reply('cleanup_confirmed'))
