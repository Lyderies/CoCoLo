"""S35 HM-S3 (decision 641 HIGH-3): merges come from the release branch's git history.

A disposable git repository and the product's hardened, read-only git reading; no network or provider command.
"""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import spiral_records, user_settings
from codex_agents.health_monitor import CheckContext
from codex_agents.health_spiral import SpiralCheck

NOW = 1_800_000_000_000
MINUTE = 60_000
PROJECT = 'prj_' + 'a' * 32


class ReleaseBranchHistoryTests(unittest.TestCase):
    __why_not_scenario__ = 'One disposable repository read through the hardened git reader; no service or lifecycle.'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.records = self.root / '.orch/records'

    def git(self, *args, when_ms=NOW):
        env = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', HOME=str(self.root), GIT_AUTHOR_DATE=f'@{when_ms // 1000} +0000',
                   GIT_COMMITTER_DATE=f'@{when_ms // 1000} +0000')
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=self.root,
                       env=env, check=True, capture_output=True)

    def project(self, **fields):
        record = dict(v=1, steps=[dict(id='S35', merged=False)], reviews=[], runs=[], last_merge_ms=None, usage=None)
        record.update(fields)
        spiral_records.write_project(self.records, record)

    def reasons(self):
        check = SpiralCheck(self.records, PROJECT, settings=user_settings.UserSettings)
        return [f.reason_code for f in check.run(CheckContext(time.monotonic() + 5, NOW, None))]

    @requirements('S35-R2-H3')
    def test_R2_H3_no_merge_reads_the_release_branch_history_not_the_published_time(self):
        self.git('init', '-q', '-b', 'release')
        self.git('commit', '-q', '--allow-empty', '-m', 'merge', when_ms=NOW - 100 * MINUTE)
        self.assertEqual(NOW - 100 * MINUTE, spiral_records.git_merge_ms(self.root, 'release'))
        self.assertIsNone(spiral_records.git_merge_ms(self.root, 'absent'))
        self.assertIsNone(spiral_records.git_merge_ms(self.root, '../release'))
        spiral_records.write_launch(self.records, launch_id='L1', step_id='S35', started_ms=NOW - 120 * MINUTE,
                                    usage_checked=True)
        self.project(release_branch='release', last_merge_ms=NOW - MINUTE)  # a claim git does not support
        self.assertIn('no_merge', self.reasons())
        self.git('commit', '-q', '--allow-empty', '-m', 'merge 2', when_ms=NOW - 10 * MINUTE)
        self.project(release_branch='release', last_merge_ms=None)  # the primary never publishes a merge
        self.assertNotIn('no_merge', self.reasons())


if __name__ == '__main__':
    unittest.main()
