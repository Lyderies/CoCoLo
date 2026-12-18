"""RS-B-B4m-2: replay lane tests that start real processes.

Moved unchanged from test_reply_shape_lanes.ReplayBoundaryTests (D1690): these tests start a process or open a socket, so they run in the
integration layer (the unit/component layer guard refuses both). The fixtures are inherited from the original class;
every other inherited test is masked here and keeps running in test_reply_shape_lanes.
"""
import unittest
from tests import test_reply_shape_lanes as base
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from tests import test_reply_shape_live as live


class ReplayBoundaryProcessTests(base.ReplayBoundaryTests):
    def test_timeout_and_coordinator_exit_reap_owned_children_and_grandchildren(self):
        for terminate in (False, True):
            with self.subTest(terminate=terminate), tempfile.TemporaryDirectory() as directory:
                marker = Path(directory) / 'started'
                tree = ('import os, pathlib, subprocess, sys, time\n'
                        'child = subprocess.Popen([sys.executable, "-I", "-c", "import time;time.sleep(30)"], '
                        'close_fds=False)\n'
                        'pathlib.Path(sys.argv[1]).write_text(str(os.getpid()) + " " + str(child.pid))\n'
                        'time.sleep(30)')
                cmd = [sys.executable, '-I', '-B', '-c', tree, str(marker)]
                if terminate:
                    program = ('import sys,time;sys.path.insert(0,sys.argv[1]);'
                               'from tests.reply_lanes import exchange;exchange(sys.argv[2:],time.monotonic()+20)')
                    parent = subprocess.Popen([sys.executable, '-I', '-B', '-c', program,
                                               str(live.REPOSITORY_ROOT), *cmd])
                    try:
                        for _ in range(100):
                            if marker.exists() and marker.stat().st_size:
                                break
                            time.sleep(0.04)
                    finally:
                        parent.kill()
                        parent.wait(timeout=3)
                    self.assertEqual(parent.returncode, -signal.SIGKILL)
                else:
                    with self.assertRaises(self.lanes.LaneError):
                        self.lanes.exchange(cmd, time.monotonic() + 1)
                pids = list(map(int, marker.read_text().split()))
                self.assertEqual(len(pids), 2)
                for pid in pids:
                    for _ in range(100):
                        try:
                            os.kill(pid, 0)
                        except ProcessLookupError:
                            break
                        time.sleep(0.04)
                    else:
                        self.fail('owned lane descendant survived cleanup')

    def test_nonzero_crash_truncation_and_oversized_output_fail_closed(self):
        for program in ('raise SystemExit(7)', 'print("partial")', 'print("x" * 2000000)'):
            with self.subTest(program=program), self.assertRaises(self.lanes.LaneError):
                self.lanes.exchange([sys.executable, '-I', '-B', '-c', program],
                                    time.monotonic() + 5, limit=4096)

    def test_one_real_module_discovers_and_completes_all_ordered_cases(self):
        modules = ('test_project_orchestration',)
        group, result, issues = self.lanes.run_one('outcomes/lanes', modules, time.monotonic() + 45)
        self.assertEqual('outcomes/lanes', group)
        self.assertEqual(issues, [])
        self.assertGreater(result['count'], 0)
        self.assertTrue(all(name.startswith('tests.test_project_orchestration.') for name in result['ids']))
        self.assertEqual(result['ids'], [name for name, _ in result['events']])

    def test_real_frame_is_separate_from_real_owner_responses(self):
        group, report, issues = self.lanes.run_one('account/history', ('test_account_api',), time.monotonic() + 60)
        self.assertEqual(issues, [])
        self.assertEqual(report['proof']['frames'], 1)
        self.assertEqual(report['proof']['unexplained'], 0)
        self.assertTrue(report['seen']['account.owner_public_key'])
        self.assertGreater(report['proof']['real'], 0)
        self.assertEqual(group, 'account/history')


for _name in unittest.TestLoader().getTestCaseNames(base.ReplayBoundaryTests):
    if _name not in vars(ReplayBoundaryProcessTests):
        setattr(ReplayBoundaryProcessTests, _name, None)
