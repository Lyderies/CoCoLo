"""Real review step processes exercise refusal replies and process group timeouts.

For T110-1 the small limit comes through the real table:
`step_limits` returns OPEN_STEP_SECONDS for an open/record/close step, and that constant is set to a few seconds here.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import installed_helpers, refusal_steps, review_runner
from test_framework import requirements

LIMIT_SECONDS = 4
SLOW_CHILD = """import os, subprocess, sys, time
grandchild = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])
open(sys.argv[2] + '.tmp', 'w').write('%d %d' % (os.getpid(), grandchild.pid))
os.rename(sys.argv[2] + '.tmp', sys.argv[2])
time.sleep(300)
"""


def gone(pid: int, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def wait_for(path: Path, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists():
            return True
        time.sleep(0.1)
    return path.exists()


class ReviewStepRefusalTests(unittest.TestCase):
    __why_not_scenario__ = 'A disposable CLI exercises the real step process and review reply without a provider or account.'

    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stub = self.project / 'cli.py'
        self.enterContext(mock.patch.object(installed_helpers, 'protected_helper',
                                            return_value=contextlib.nullcontext(self.stub)))
        self.enterContext(mock.patch.object(review_runner, '_claude_primary_caller', return_value=False))
        self.refusal = {'ready': False, 'reason_code': 'result_capacity_busy',
                        'error': 'private child error', 'next_step': 'private child advice'}

    def write_reply(self, raw, *, exit_code=2, oversize=False):
        self.stub.write_text(
            'import sys\n'
            f'sys.stdout.buffer.write({raw!r})\n'
            + (f'sys.stdout.buffer.write(b" " * {review_runner.DISPATCH_REPLY_CAP})\n' if oversize else '')
            + f'sys.exit({exit_code})\n')

    @requirements('RU-1')
    def test_failed_process_surfaces_only_the_known_code_fixed_guidance_and_step(self):
        cases = (('dispatch', 'result_capacity_busy'), ('learning-open-host-run', 'cocolo_login_unavailable'),
                 ('learning-record-host-result', 'history_service_unavailable'),
                 ('learning-record-operational-qa', 'history_invalid_response'))
        for name, code in cases:
            with self.subTest(name=name):
                self.write_reply(json.dumps({**self.refusal, 'reason_code': code}).encode())
                self.assertEqual({'ready': False, 'reason_code': code, 'next_step': refusal_steps.next_step(code),
                                  'step': name}, review_runner.project_cli(self.project)(name))

    @requirements('RU-1')
    def test_invalid_failed_process_replies_are_unreadable(self):
        raw = json.dumps(self.refusal).encode()
        variants = {
            'malformed': raw[:-1],
            'two objects': raw + b'{}',
            'duplicate field': raw[:-1] + b', "ready": false}',
            'unknown code with known family': raw.replace(b'result_capacity_busy', b'result_unregistered'),
            'extra field': raw[:-1] + b', "extra": true}',
            'incorrect ready type': raw.replace(b'false', b'0'),
            'incorrect code type': raw.replace(b'"result_capacity_busy"', b'[]'),
            'incorrect error type': raw.replace(b'"private child error"', b'null'),
            'incorrect next step type': raw.replace(b'"private child advice"', b'null'),
            'oversized': raw,
        }
        for case, reply in variants.items():
            with self.subTest(case=case):
                self.write_reply(reply, oversize=case == 'oversized')
                self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable'},
                                 review_runner.project_cli(self.project)('dispatch'))

    @requirements('RU-1', 'RU-2')
    def test_review_command_and_saved_step_show_the_process_refusal(self):
        from tests.test_bridge import cli
        from tests.test_review_runner import FakeCli, ReviewRunnerTests

        fixture = ReviewRunnerTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.write_reply(json.dumps(self.refusal).encode(), exit_code=1)
        spec = fixture.work.parent / 'spec.json'
        spec.write_text(json.dumps(fixture.spec))
        caller = review_runner.project_cli(fixture.root)
        fake = FakeCli()

        def invoke(name, *args):
            return caller(name, *args) if name == 'dispatch' else fake(name, *args)

        argv = ['cli.py', 'learning-review', 'worker', '--project-root', str(fixture.root),
                '--spec', str(spec), '--work-dir', str(fixture.work), '--state-root', str(fixture.state)]
        stdout = io.StringIO()
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(review_runner, 'project_cli', return_value=invoke), \
                contextlib.redirect_stdout(stdout):
            self.assertEqual(2, cli.main())
        expected = {'ready': False, 'reason_code': 'result_capacity_busy', 'step': 'dispatch',
                    'next_step': refusal_steps.next_step('result_capacity_busy')}
        self.assertEqual({**expected, 'error': 'review stopped'}, json.loads(stdout.getvalue()))
        self.assertEqual(expected, json.loads((fixture.work / 'dispatch.json').read_text()))


class SlowReviewStepStopTests(unittest.TestCase):
    @requirements('T110-1', why_not_scenario='The e2e review limit tests cover whole reviews; this one isolates the real process runner stop and group kill with a small limit.')
    def test_a_step_over_its_limit_is_stopped_with_its_whole_group_and_reported_unreadable(self):
        for claude in (True, False):
            with self.subTest(claude=claude), tempfile.TemporaryDirectory() as raw:
                project = Path(raw)
                cli = project / '.codex' / 'orchestration' / 'cli.py'
                cli.parent.mkdir(parents=True)
                cli.write_text(SLOW_CHILD)
                marker = project / 'pids'
                # stop survivors while the marker still exists (an addCleanup would run after the folder is gone)
                try:
                    real_step_limits = review_runner.step_limits
                    self.assertEqual((LIMIT_SECONDS, review_runner.STEP_REPLY_CAP),
                                     self._limits(real_step_limits, project))
                    with mock.patch.object(review_runner, 'OPEN_STEP_SECONDS', LIMIT_SECONDS), \
                            mock.patch.object(installed_helpers, 'protected_helper',
                                              return_value=contextlib.nullcontext(cli)), \
                            mock.patch.object(review_runner, '_claude_primary_caller', return_value=claude):
                        started = time.monotonic()
                        reply = review_runner.project_cli(project)('learning-route', str(marker))
                        seconds = time.monotonic() - started
                    self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable'}, reply)
                    self.assertGreaterEqual(seconds, LIMIT_SECONDS - 0.5, 'the step was not given its limit')
                    self.assertLess(seconds, LIMIT_SECONDS + 15, 'the step ran past its limit')
                    self.assertTrue(wait_for(marker), 'the slow child never wrote its pid marker: it did not start before the stop')
                    leader, grandchild = (int(part) for part in marker.read_text().split())
                    self.assertTrue(gone(leader), 'the slow child is still alive')
                    self.assertTrue(gone(grandchild), 'the slow child left its grandchild running')
                finally:
                    self._stop_recorded(marker)

    def _stop_recorded(self, marker):
        # a regression must not leak the 300 s sleepers: stop only the pids the child itself recorded, if they survive
        if not marker.exists():
            return
        for pid in (int(part) for part in marker.read_text().split()):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)

    def _limits(self, real_step_limits, project):
        with mock.patch.object(review_runner, 'OPEN_STEP_SECONDS', LIMIT_SECONDS):
            return real_step_limits('learning-route', (), project)


if __name__ == '__main__':
    unittest.main()
