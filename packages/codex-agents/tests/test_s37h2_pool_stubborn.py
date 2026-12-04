"""S37-POOL-1c: stubborn children and cleanup notes. Split from test_s37h2_pool_proof to fit its time budget; tests moved verbatim."""
import json
import signal
import unittest
import os
import time
from types import SimpleNamespace
from unittest import mock

from codex_agents import bridge, client_runtime, owned_execution, project_driver
from tests.learning_support import FAKE_CHILD
from test_framework import requirements

from tests.test_s37h2_pool_proof import WHY, PoolHelpers, gone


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


# Decision 711's case for S37-POOL-1c (escaped member): the member leaves by a double fork, so it is reparented away
# before any tree poll can adopt it as a descendant. With a plain start_new_session child the run's watchdog can adopt
# and end it first (it starts before the task text is delivered on stdin, owner 927), which is not the case this
# test is about. Decision 940.
ESCAPED_STUBBORN = '''\
import os, signal, subprocess, sys
signal.signal(signal.SIGTERM, signal.SIG_IGN)
signal.signal(signal.SIGHUP, signal.SIG_IGN)
if "exec" in sys.argv and "--help" not in sys.argv and "--version" not in sys.argv:
    code = ("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); signal.signal(signal.SIGHUP, signal.SIG_IGN);"
            " time.sleep(600)")
    stay = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid
    # The escaped member leaves by a double fork: it is reparented away before any tree poll can see it as a descendant.
    read, write = os.pipe()
    middle = os.fork()
    if middle == 0:
        os.setsid()
        escaped = os.fork()
        if escaped == 0:
            os.execv(sys.executable, [sys.executable, "-c", code])
        os.write(write, str(escaped).encode())
        os._exit(0)
    os.waitpid(middle, 0)
    os.close(write)
    pids = [stay, int(os.read(read, 64))]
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
        (self.tools / 'fake_child.py').write_text(ESCAPED_STUBBORN + FAKE_CHILD)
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
