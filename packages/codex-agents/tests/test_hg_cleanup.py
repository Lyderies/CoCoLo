"""HG-3: the owner command that removes leftover preparation folders it can PROVE unused.

Real scratch layout, real launch-journal instance locks (a held lock is a running service); nothing is mocked in the
deciding check."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from test_framework import requirements
import tests.support  # noqa: F401
from tests.support import SHORT_TMP

PROJECT = 'prj_' + 'a' * 32
OTHER_PROJECT = 'prj_' + 'b' * 32
INSTANCE = 'd' * 32
OTHER_INSTANCE = 'e' * 32
MARKER = 'cocolo-owner.json'


def workspaces():
    from codex_agents import health_workspaces
    return health_workspaces


class Layout(unittest.TestCase):
    __why_not_scenario__ = "One cleanup run over a real scratch folder and real instance locks is the scenario."

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(folder.cleanup)
        self.base = Path(os.path.realpath(folder.name))
        os.chmod(self.base, 0o700)
        self.container = self.base / 'codex-agents-scratch'
        self.container.mkdir(mode=0o700)
        self.state = self.base / 'state'
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)

    def lock(self, state=None, project=PROJECT, instance=INSTANCE, held=False) -> Path:
        directory = (state or self.state) / 'projects' / project / 'launches'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / (instance + '.lock')
        path.touch(mode=0o600)
        if held:  # a running service holds its instance lock for as long as it runs
            handle = open(path, 'r+b')
            self.stack.callback(handle.close)
            fcntl.flock(handle, fcntl.LOCK_EX)
        return path

    def folder(self, name=None, *, state=None, marker=True) -> Path:
        path = self.container / (name or 'prepare-' + os.urandom(4).hex())
        path.mkdir(mode=0o700)
        (path / 'export').mkdir(mode=0o700)
        (path / 'export' / 'file.txt').write_text('data')
        if marker:
            value = {'instance': INSTANCE, 'kind': 'cocolo_preparation', 'project_id': PROJECT,
                     'state_root': os.path.realpath(state or self.state), 'version': 1}
            (path / MARKER).write_text(json.dumps(value, sort_keys=True, separators=(',', ':')))
        return path

    def clean(self, *, apply=True, state=None):
        return workspaces().cleanup_leftover_folders(state or self.state, apply=apply, container=self.container)

    @staticmethod
    def names(rows):
        return sorted(row['folder'] for row in rows)


class CleanupTests(Layout):
    @requirements('HG-3')
    def test_HG3_a_running_service_means_nothing_is_removed_and_everything_is_listed(self):
        self.lock(held=True)
        folders = [self.folder() for _ in range(3)]
        report = self.clean()
        self.assertEqual('live', report['services'])
        self.assertEqual([], report['removed'])
        self.assertEqual(sorted(p.name for p in folders), self.names(report['left']))
        self.assertTrue(all(p.is_dir() for p in folders))
        self.assertIn('service is running', report['left'][0]['reason'])

    @requirements('HG-3')
    def test_HG3_a_service_of_another_project_counts_too(self):
        self.lock(held=False)
        self.lock(project=OTHER_PROJECT, instance=OTHER_INSTANCE, held=True)
        folder = self.folder()
        self.assertEqual([], self.clean()['removed'])
        self.assertTrue(folder.is_dir())

    @requirements('HG-3')
    def test_HG3_with_no_service_running_the_marked_folders_are_removed_and_a_dry_run_only_lists(self):
        self.lock(held=False)
        folders = [self.folder() for _ in range(3)]
        dry = self.clean(apply=False)
        self.assertEqual(sorted(p.name for p in folders), sorted(dry['would_remove']))
        self.assertTrue(all(p.is_dir() for p in folders))  # nothing was removed
        report = self.clean(apply=True)
        self.assertEqual('none', report['services'])
        self.assertEqual(sorted(p.name for p in folders), sorted(report['removed']))
        self.assertEqual([], report['left'])
        self.assertFalse(any(p.exists() for p in folders))

    @requirements('HG-3')
    def test_HG3_a_folder_whose_own_instance_lock_is_missing_is_removed_when_no_service_runs(self):
        self.lock(held=False)  # the marker names an instance that has no lock file at all (the leftover case)
        folder = self.folder()
        value = json.loads((folder / MARKER).read_text())
        value['instance'] = 'f' * 32
        (folder / MARKER).write_text(json.dumps(value))
        self.assertEqual([folder.name], self.clean()['removed'])

    @requirements('HG-3')
    def test_HG3_links_files_unmarked_and_foreign_folders_are_left_and_listed(self):
        self.lock(held=False)
        outside = self.base / 'elsewhere'
        outside.mkdir(mode=0o700)
        (outside / 'keep.txt').write_text('keep')
        link = self.container / 'prepare-link'
        link.symlink_to(outside)
        plain_file = self.container / 'prepare-file'
        plain_file.write_text('x')
        unmarked = self.folder(marker=False)
        bad = self.folder()
        (bad / MARKER).write_text('{"not": "a marker"}')
        good = self.folder()
        report = self.clean()
        self.assertEqual([good.name], report['removed'])
        self.assertEqual(sorted(['prepare-link', 'prepare-file', unmarked.name, bad.name]), self.names(report['left']))
        self.assertTrue(link.is_symlink() and (outside / 'keep.txt').read_text() == 'keep')  # never followed
        self.assertTrue(plain_file.is_file() and unmarked.is_dir() and bad.is_dir())

    @requirements('HG-3')
    def test_HG3_a_marker_of_another_state_root_with_a_running_service_there_blocks_the_removal(self):
        other = self.base / 'other-state'
        self.lock(held=False)
        self.lock(state=other, held=True)
        mine, theirs = self.folder(), self.folder(state=other)
        report = self.clean()
        self.assertEqual('live', report['services'])
        self.assertEqual([], report['removed'])
        self.assertTrue(mine.is_dir() and theirs.is_dir())

    @requirements('HG-3')
    def test_HG3_a_state_folder_that_cannot_be_read_proves_nothing(self):
        (self.state).mkdir(mode=0o700)
        (self.state / 'projects').write_text('not a folder')  # the liveness proof cannot be made
        folder = self.folder()
        report = self.clean()
        self.assertEqual('unknown', report['services'])
        self.assertEqual([], report['removed'])
        self.assertTrue(folder.is_dir())

    @requirements('HG-3')
    def test_HG3_a_scratch_folder_that_is_a_link_is_never_entered(self):
        real = self.base / 'real-scratch'
        real.mkdir(mode=0o700)
        victim = real / 'prepare-x'
        victim.mkdir(mode=0o700)
        shutil.rmtree(self.container)
        self.container.symlink_to(real)
        self.lock(held=False)
        report = workspaces().cleanup_leftover_folders(self.state, apply=True, container=self.container)
        self.assertEqual([], report['removed'])
        self.assertTrue(victim.is_dir())

    @requirements('HG-3')
    def test_HG3_the_owner_unknown_warning_names_the_command(self):
        text = workspaces()._unproven_finding(253, str(self.container)).text
        self.assertIn('cleanup-leftover-folders', text)
        self.assertLessEqual(len(text), 240)

    @requirements('HG-3')
    def test_HG3_a_state_folder_with_too_many_entries_proves_nothing(self):
        from unittest import mock
        hw = workspaces()
        for index in range(3):
            (self.state / 'projects' / ('prj_' + f'{index}' * 32)).mkdir(mode=0o700, parents=True)
        folder = self.folder()
        with mock.patch.object(hw, 'MAX_ENTRIES_SCANNED', 2):
            report = self.clean()
        self.assertEqual('unknown', report['services'])
        self.assertTrue(folder.is_dir())

    @requirements('HG-3')
    def test_HG3_a_run_past_the_folder_limit_removes_what_it_listed_and_says_more_are_left(self):
        from unittest import mock
        hw = workspaces()
        self.lock(held=False)
        folders = [self.folder() for _ in range(5)]
        with mock.patch.object(hw, 'MAX_CLEANUP_FOLDERS', 2), mock.patch.object(hw, 'MAX_FOLDERS_LISTED', 2):
            first = self.clean()
            self.assertTrue(first['more'])
            self.assertLess(len(first['removed']), 5)
            again = [self.clean() for _ in range(4)]
        self.assertFalse(any(p.exists() for p in folders))  # run again and again: every one goes
        self.assertEqual(5, len(first['removed']) + sum(len(r['removed']) for r in again))


if __name__ == '__main__':
    unittest.main()
