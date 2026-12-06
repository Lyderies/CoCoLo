"""UNFREEZE (owner decision 1065, docs/requirements/unfreeze): a proof-gated restart of a frozen project service.

Integration stage: the in-process collector, account and project services (the D-CAP-1 harness), the real CLI, the
real launch journal proof and the service's own authenticated stop. One fact is faked: the in-process service's
socket peer is this test process, so the process table (`Kernel.identity`) answers with the launch line a real
project service has. The frozen state is the 0.8.85 one: a run's dispatch ended without a result and the service
never settles it (`_dispatch_stopped` answers None, as in code without D-CAP-1), so its account slot and result
reservation stay held until the service restarts.
"""
import contextlib
import json
import os
import sys
from pathlib import Path
from unittest import mock

from test_framework import requirements

from tests.test_dcap1_dispatch import DcapHarness

from codex_agents import project_driver
from codex_agents.collector_paths import _canonical_project_root
from codex_agents.project_host_client import project_host_serving

WHY = 'Real services, journal and stop; only the service process launch line is faked (its peer is this process).'
COMMAND = 'learning-restart-service'
# FIX-R2 P4: the per-run custody marker too, so no in-process test depends on the test runner's own environment.
MARKERS = ('CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'COCOLO_CHILD_SESSION',
           'COCOLO_RUN_TAG')
FLAGS = ['-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null']
PRIMARY = {'CODEX_THREAD_ID': 'unfreeze-primary'}


@contextlib.contextmanager
def no_signal_sent():
    """Only the kernel's existence probe (signal 0, the journal proof's) passes; any real signal fails the test."""
    kill, killpg, sent = os.kill, os.killpg, []

    def probe(original, name):
        def call(target, number):
            if number != 0:
                sent.append((name, target, number))
                raise AssertionError(f'{name}({target}, {number}): the restart never signals')
            return original(target, number)
        return call
    with mock.patch('os.kill', probe(kill, 'kill')), mock.patch('os.killpg', probe(killpg, 'killpg')):
        yield
    assert not sent, sent


class UnfreezeHarness(DcapHarness):
    def service_line(self, *, project=None, state=None):
        """The launch line of a real project service for this state and project (or the ones given)."""
        project = Path(project) if project is not None else _canonical_project_root(Path(self.project))
        entry = project / '.codex' / 'orchestration' / 'project_host.py'
        return [sys.executable, *FLAGS, str(entry), '--state-root', str(state or self.state.root),
                '--project-root', str(project)]

    @contextlib.contextmanager
    def service_process(self, line=None, error=None):
        line = self.service_line() if line is None else line

        def identity(kernel, pid):
            if error is not None:
                raise error
            return dict(uid=os.getuid(), argv=list(line), birth='1700000000.000001')
        with mock.patch('codex_agents.takeover_process.Kernel.identity', identity):
            yield

    def owner(self, *arguments, env=None, line=None, error=None):
        """The command from the primary session (a Codex primary's markers, the host class the brief names: "the
        primary clears this without the owner"), or with exactly the markers `env` gives. Round 1 of the fix (M3):
        an environment with no markers is the owner's terminal only when the existing owner-terminal check says so,
        so the default is no longer the unmarked environment."""
        with mock.patch.dict(os.environ), self.service_process(line, error):
            for name in MARKERS:
                os.environ.pop(name, None)
            os.environ.update(PRIMARY if env is None else env)
            return self.attempt(COMMAND, *arguments)

    def restart_status(self):
        return self.cli('learning-status').get('service_restarts')

    def journal(self):
        directory = self.state.root / 'projects' / self.project_id / 'launches'
        states = {}
        for path in sorted(directory.glob('brg_*.json')):
            try:
                states[path.name[:-5]] = json.loads(path.read_text())['state']
            except (OSError, ValueError, KeyError):
                pass
        return states

    def frozen(self):
        """The 0.8.85 freeze: a dispatch that ended without a result is never settled by its service."""
        patcher = mock.patch.object(project_driver.RunDriver, '_dispatch_stopped', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stuck_review(self):
        run, _ = self.refused_review()
        host = self.hosts[-1]
        stuck = [r for r in host._driver._runs.values() if r.key[0] == run[3]][0]
        self.assertEqual('ready', stuck.state)
        return run


class FrozenServiceRestartTests(UnfreezeHarness):
    @requirements('UNF-1', 'UNF-3', 'UNF-5', why_not_scenario=WHY)
    def test_UNF_3_a_frozen_service_is_restarted_and_a_new_review_is_admitted(self):
        self.frozen()
        self.finished_unclosed_review()
        first = self.stuck_review()
        second = self.stuck_review()
        # Frozen: two runs hold their slots with no child, nothing settles them, their orchestrations cannot close,
        # and a new review is refused.
        self.assertEqual(2, self.account_slots())
        self.assertEqual('history_orchestration_pending', self.close(first[2], expected=2)['reason_code'])
        self.succeed()
        blocked = self.open_run()
        code, refused = self.dispatch(blocked)
        self.assertEqual(2, code, refused)
        # FIX-R1 M4: refused for the held capacity itself, not for any other reason.
        self.assertEqual('result_capacity_busy', refused.get('reason_code'), refused)
        self.assertEqual([], self.replacements)
        old = self.hosts[-1]

        # UNF-1: the owner's command stops this project's service through its own stop, after the proof.
        with no_signal_sent():
            code, reply = self.owner()
        self.assertEqual((0, True, 'stopped'), (code, reply.get('ready'), reply.get('outcome')), reply)
        self.assertEqual(2, reply['held_slots'], reply)
        self.assertIn('stopped', reply['message'])
        self.assertTrue(old._closed)
        self.assertFalse(project_host_serving(self.state.root, self.project))

        # UNF-3: what the old service held is released by the existing rules (its own exit settlement on the journal's
        # proof, or the next service's), and the next request starts a fresh service.
        self.assertIn(reply['released_at_stop'], (0, 1, 2), reply)
        self.cli('learning-status')
        self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        self.close(first[2])
        self.assertEqual(1, len(self.replacements))
        self.close(second[2])
        self.close(blocked[2])
        self.wait_for(lambda: self.in_flight() <= 1, seconds=60)
        self.succeed()
        run = self.open_run()
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        self.assertEqual(2, len(self.hosts))

        # UNF-5: the use is recorded and shown in learning-status.
        status = self.restart_status()
        self.assertEqual(1, status['uses'], status)
        last = status['last']
        self.assertEqual(('stopped', None, 2), (last['outcome'], last['reason_code'], last['held_slots']), last)
        self.assertIn('stopped', status['summary'])

    @requirements('UNF-1', 'UNF-5', why_not_scenario=WHY)
    def test_UNF_1_with_no_service_running_nothing_is_stopped(self):
        self.stop_host_now()
        code, reply = self.owner()
        self.assertEqual((0, True, 'not_running'), (code, reply.get('ready'), reply.get('outcome')), reply)
        self.assertIn('not running', reply['message'])

    def stop_host_now(self):
        code, reply = self.owner()
        self.assertEqual((0, 'stopped'), (code, reply.get('outcome')), reply)
        self.assertEqual(0, reply['held_slots'], reply)
