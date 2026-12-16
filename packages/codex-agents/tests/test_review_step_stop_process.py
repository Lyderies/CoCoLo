"""T110-1: a review step over its table limit is stopped with its whole process group (a real slow child, no mocked runner_proc).

These tests start real processes, so they run in the integration layer. The small limit comes through the real table:
`step_limits` returns OPEN_STEP_SECONDS for an open/record/close step, and that constant is set to a few seconds here.
"""
import contextlib
import os
from pathlib import Path
import signal
import tempfile
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import installed_helpers, review_runner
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
