"""HG-3 (0.4.0: dry run only): the owner command that lists leftover preparation folders and which look unused.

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

    def clean(self, *, apply=False, state=None):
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
        self.assertEqual([], report['looks_unused'])
        self.assertEqual(sorted(p.name for p in folders), self.names(report['left']))
        self.assertTrue(all(p.is_dir() for p in folders))
        self.assertIn('service is running', report['left'][0]['reason'])

    @requirements('HG-3')
    def test_HG3_a_service_of_another_project_counts_too(self):
        self.lock(held=False)
        self.lock(project=OTHER_PROJECT, instance=OTHER_INSTANCE, held=True)
        folder = self.folder()
        self.assertEqual([], self.clean()['looks_unused'])
        self.assertTrue(folder.is_dir())

    @requirements('HG-3')
    def test_HG3_with_no_service_running_the_marked_folders_look_unused_and_nothing_is_removed(self):
        self.lock(held=False)
        folders = [self.folder() for _ in range(3)]
        report = self.clean(apply=False)
        self.assertEqual('none', report['services'])
        self.assertEqual(sorted(p.name for p in folders), sorted(report['looks_unused']))
        self.assertEqual([], report['left'])
        self.assertEqual('', report['refused'])
        self.assertTrue(all(p.is_dir() for p in folders))

    @requirements('HG-3')
    def test_HG3_a_folder_whose_own_instance_lock_is_missing_looks_unused_when_no_service_runs(self):
        self.lock(held=False)  # the marker names an instance that has no lock file at all (the leftover case)
        folder = self.folder()
        value = json.loads((folder / MARKER).read_text())
        value['instance'] = 'f' * 32
        (folder / MARKER).write_text(json.dumps(value))
        self.assertEqual([folder.name], self.clean()['looks_unused'])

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
        self.assertEqual([good.name], report['looks_unused'])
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
        self.assertEqual([], report['looks_unused'])
        self.assertTrue(mine.is_dir() and theirs.is_dir())

    @requirements('HG-3')
    def test_HG3_a_state_folder_that_cannot_be_read_proves_nothing(self):
        (self.state).mkdir(mode=0o700)
        (self.state / 'projects').write_text('not a folder')  # the liveness proof cannot be made
        folder = self.folder()
        report = self.clean()
        self.assertEqual('unknown', report['services'])
        self.assertEqual([], report['looks_unused'])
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
        report = workspaces().cleanup_leftover_folders(self.state, apply=False, container=self.container)
        self.assertEqual([], report['looks_unused'])
        self.assertTrue(victim.is_dir())

    @requirements('HG-3')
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


class DryRunOnlyTests(Layout):
    """HG-3 fix round 2 (scope freeze): 0.4.0 lists only; nothing is ever removed; unreadable means incomplete."""

    @requirements('HG-3')
    def test_HG3_apply_refuses_with_a_plain_message_and_removes_nothing(self):
        self.lock(held=False)
        folders = [self.folder() for _ in range(2)]
        report = self.clean(apply=True)
        self.assertIn('not available in this version', report['refused'])
        self.assertIn('by hand', report['refused'])
        self.assertEqual(sorted(p.name for p in folders), sorted(report['looks_unused']))  # still listed
        self.assertTrue(all(p.is_dir() for p in folders))
        self.assertNotIn('removed', report)

    @requirements('HG-3')
    def test_HG3_the_deletion_code_path_is_gone_from_the_command(self):
        hw = workspaces()
        for name in ('_take_owner_lock', '_open_scratch'):
            self.assertFalse(hasattr(hw, name), name)
        import inspect
        self.assertNotIn('_remove_tree', inspect.getsource(hw.LeftoverCleanup))

    @requirements('HG-3')
    def test_HG3_a_folder_whose_marker_cannot_be_read_is_never_listed_as_unused_and_the_report_is_incomplete(self):
        self.lock(held=False)
        good, hidden = self.folder(), self.folder()
        os.chmod(hidden / MARKER, 0)
        self.addCleanup(os.chmod, hidden / MARKER, 0o600)
        report = self.clean(apply=False)
        self.assertEqual([good.name], report['looks_unused'])
        self.assertIn(hidden.name, self.names(report['left']))
        self.assertTrue(report['incomplete'])
        self.assertEqual(1, report['unreadable'])
        self.assertIn('incomplete: 1 could not be read', report['summary'])

    @requirements('HG-3')
    def test_HG3_a_folder_that_cannot_be_opened_is_never_listed_as_unused_and_the_report_is_incomplete(self):
        self.lock(held=False)
        closed = self.folder()
        os.chmod(closed, 0)
        self.addCleanup(os.chmod, closed, 0o700)
        report = self.clean(apply=False)
        self.assertNotIn(closed.name, report['looks_unused'])
        self.assertTrue(report['incomplete'])
        self.assertGreaterEqual(report['unreadable'], 1)

    @requirements('HG-3')
    def test_HG3_a_clean_report_says_how_many_look_unused_and_is_complete(self):
        self.lock(held=False)
        self.folder()
        report = self.clean(apply=False)
        self.assertFalse(report['incomplete'])
        self.assertEqual(0, report['unreadable'])
        self.assertIn('1 look', report['summary'])

    @requirements('HG-3')
    def test_HG3_an_instance_lock_that_cannot_be_read_is_unknown_never_free(self):
        path = self.lock(held=False)
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o600)
        folder = self.folder()
        report = self.clean()
        self.assertEqual('unknown', report['services'])
        self.assertEqual([], report['looks_unused'])
        self.assertTrue(folder.is_dir())

    @requirements('HG-3')
    def test_HG3_an_instance_lock_that_is_not_a_regular_file_is_unknown(self):
        directory = self.lock(held=False).parent
        (directory / ('f' * 32 + '.lock')).mkdir()
        folder = self.folder()
        report = self.clean()
        self.assertEqual('unknown', report['services'])
        self.assertEqual([], report['looks_unused'])
        self.assertTrue(folder.is_dir())

    @requirements('HG-3')
    def test_HG3_truncated_discovery_says_incomplete_and_removes_nothing(self):
        from unittest import mock
        hw = workspaces()
        self.lock(held=False)
        folders = [self.folder() for _ in range(5)]
        with mock.patch.object(hw, 'MAX_FOLDERS_LISTED', 2):
            report = self.clean()
        self.assertTrue(report['more'])
        self.assertTrue(report['incomplete'])
        self.assertTrue(all(p.is_dir() for p in folders))

    @requirements('HG-3')
    def test_HG3_the_final_removal_leaves_a_folder_that_replaced_the_one_it_emptied(self):
        hw = workspaces()
        folder = self.folder()
        (folder / 'export' / 'file.txt').unlink()
        (folder / 'export').rmdir()
        parent = os.open(self.container, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, parent)
        inner = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, inner)
        moved = self.base / 'moved'
        folder.rename(moved)
        folder.mkdir(mode=0o700)
        (folder / 'keep.txt').write_text('keep')
        (folder / MARKER).write_text('{}')
        budget = hw._Budget(hw._Clock(60))
        self.assertFalse(hw._finish(parent, folder.name, inner, budget))
        self.assertEqual('keep', (folder / 'keep.txt').read_text())
        self.assertTrue(folder.is_dir())

    @requirements('HG-3')
    def test_HG3_the_owner_unknown_warning_names_the_dry_run_and_the_manual_step(self):
        text = workspaces()._unproven_finding(253, str(self.container)).text
        self.assertIn('cleanup-leftover-folders', text)
        self.assertIn('Dry run', text)
        self.assertIn('by hand', text)
        self.assertNotIn('--apply', text)
        self.assertLessEqual(len(text), 240)


if __name__ == '__main__':
    unittest.main()
