"""M3 slice 2 crash sweeps, moved unchanged from test_write_merge (T-FAST, coordinator decision 2026-12-03).

M3-27 crash recovery: a merge or undo killed at every hook point, and a SIGKILL at every file-system call of
a merge and of an undo (the slice-2 adversarial review, C01), recovers to all or nothing. These four tests are
~90 s of test_write_merge's ~145 s; they run in CI (scripts/test-ci-only.json) and locally by --module. The
requirements and the oracle are described in test_write_merge.py's docstring.
"""

from __future__ import annotations

import os
import shutil
import signal
import unittest
from pathlib import Path

from codex_agents import atomic_rename
from codex_agents import hardened_git as hg
from codex_agents import write_merge as wm
from tests import test_write_merge as base
from tests.test_write_merge import (DEFAULT_CHANGES, DEFAULT_FOLDERS, contents, kill_self, leftovers, needs_real_git,
                                    run_forked, snapshot, state_names)


class CrashRecoverySweepTests(base.CrashRecoveryWorkspace):
    def test_a_merge_killed_at_any_point_recovers_to_all_or_nothing(self) -> None:  # MG14-MG19
        points = self.points("merge")
        names = [point for point, _ in points]
        for expected in ("prepared", "fenced", "directory_created", "temp_written", "exchanged",
                         "file_done", "all_done", "applied", "finished"):
            self.assertIn(expected, names)
        last_exchange = max(index for index, (point, path) in enumerate(points)
                            if point == "exchanged")
        for index, kill in enumerate(points):
            with self.subTest(kill=kill):
                self.reset()
                base = self.make_repository()
                candidate = self.candidate(base)
                before = snapshot(self.project)
                killed = self.run_child({"kind": "merge", "candidate": self.candidate_spec(candidate),
                                         "task": "t", "kill": kill})
                self.assertEqual(-signal.SIGKILL, killed.returncode, killed.stderr)
                outcomes = wm.recover(self.project, self.state)
                self.assertEqual(1, len(outcomes))
                self.assertFalse((self.project / ".git" / "index.lock").exists())
                if index >= last_exchange:
                    self.assertEqual("completed", outcomes[0].outcome)
                    self.assert_merged(before, DEFAULT_CHANGES, DEFAULT_FOLDERS)
                    self.assertEqual("merged", wm.kept_merges(self.state)[0].state)
                else:
                    self.assertEqual("rolled_back", outcomes[0].outcome)
                    self.assert_unchanged(before)
                    self.assertEqual((), wm.kept_merges(self.state))
                # Recovery is idempotent.
                self.assertEqual((), wm.recover(self.project, self.state))

    def test_an_undo_killed_at_any_point_recovers_to_all_or_nothing(self) -> None:  # U07
        points = self.points("undo")
        last_exchange = max(index for index, (point, _) in enumerate(points) if point == "exchanged")
        for index, kill in enumerate(points):
            with self.subTest(kill=kill):
                self.reset()
                base = self.make_repository()
                before_contents = contents(self.project)
                merged = self.merge(self.candidate(base))
                self.assertTrue(merged.ok)
                after_merge = snapshot(self.project)
                killed = self.run_child({"kind": "undo", "merge_id": merged.merge_id, "kill": kill})
                self.assertEqual(-signal.SIGKILL, killed.returncode, killed.stderr)
                outcomes = wm.recover(self.project, self.state)
                self.assertEqual(1, len(outcomes))
                self.assertFalse((self.project / ".git" / "index.lock").exists())
                self.assertEqual([], leftovers(self.project))
                if index >= last_exchange:
                    self.assertEqual("completed", outcomes[0].outcome)
                    self.assertEqual(before_contents, contents(self.project))
                else:
                    self.assertEqual("rolled_back", outcomes[0].outcome)
                    self.assert_unchanged(after_merge)
                    self.assertTrue(self.undo(merged.merge_id).ok)
                    self.assertEqual(before_contents, contents(self.project))


# --------------------------------------------------------------------------------------------
# M3-27: a SIGKILL at every file-system call (not only the hook points), then recovery
# --------------------------------------------------------------------------------------------

KILL_WRAPPED = {
    os: ("open", "write", "fchmod", "mkdir", "rmdir", "unlink", "fsync", "link", "rename", "replace"),
}


def arm_kill_at_call(limit: int, entry: str) -> None:
    """In the child: SIGKILL at the `limit`-th file-system call made from `entry` on."""

    import fcntl

    count = [0]

    def wrap(module, name: str) -> None:
        real = getattr(module, name)

        def call(*arguments, **options):
            count[0] += 1
            if count[0] == limit:
                kill_self()
            return real(*arguments, **options)

        setattr(module, name, call)

    real_entry = getattr(wm, entry)

    def armed(*arguments, **options):
        for name in KILL_WRAPPED[os]:
            wrap(os, name)
        wrap(fcntl, "fcntl")
        wrap(atomic_rename, "_rename")
        return real_entry(*arguments, **options)

    setattr(wm, entry, armed)


class KillEveryCall(base.ReviewWorkspace):
    def template(self) -> tuple[Path, hg.CandidateTree]:
        base = self.make_repository()
        candidate = self.candidate(base)
        template = self.base_folder / "template"
        template.mkdir()
        shutil.copytree(self.project, template / "project", symlinks=True)
        shutil.copytree(self.stores / "store", template / "store", symlinks=True)
        return template, candidate

    def restore(self, template: Path) -> None:
        self.reset()
        shutil.copytree(template / "project", self.project, symlinks=True)
        shutil.copytree(template / "store", self.stores / "store", symlinks=True)

    def check_state_folder(self, records) -> None:
        """Only the lock, journals, and the undo sets of merges still kept for undo."""

        kept = {record.merge_id for record in records if record.state in ("merged", "needs_owner")}
        for name in state_names(self.state):
            self.assertTrue(name == "merge.lock" or name.endswith(".journal") or name.endswith(".undo"), name)
            if name.endswith(".undo"):
                self.assertIn(name[len("merge-"):-len(".undo")], kept, name)

    def kill_every_call(self, kind: str) -> int:
        template, candidate = self.template()
        limit = 0
        while True:
            limit += 1
            self.assertLess(limit, 2000, "the run never finished")
            with self.subTest(kill_at_call=limit):
                self.restore(template)
                if kind == "undo":
                    merged = self.merge(candidate)
                    self.assertTrue(merged.ok)
                    work = lambda merged=merged: self.undo(merged.merge_id)  # noqa: E731
                    entry = "_undo_locked"
                else:
                    work = lambda: self.merge(candidate)  # noqa: E731
                    entry = "_merge_prepared"
                before = snapshot(self.project)
                ended = run_forked(work, lambda limit=limit, entry=entry: arm_kill_at_call(limit, entry))
                self.assertIn(ended, (0, -signal.SIGKILL))
                outcomes = wm.recover(self.project, self.state)
                outcome = outcomes[0].outcome if outcomes else "none"
                self.assertIn(outcome, ("none", "rolled_back", "completed"), outcomes)
                self.assertEqual([], leftovers(self.project))
                self.assertEqual(before["git"], snapshot(self.project)["git"])  # no lock, no fence file
                self.assertEqual((), wm.recover(self.project, self.state))
                records = wm.kept_merges(self.state, include_finished=True)
                states = [record.state for record in records]
                self.assertNotIn("unfinished", states)
                self.check_state_folder(records)
                finished = ("merged" if kind == "merge" else "undone") in states
                if outcome == "completed" or ended == 0:
                    self.assertTrue(finished, states)
                if kind == "merge":
                    if finished:
                        self.assert_merged(before, DEFAULT_CHANGES, DEFAULT_FOLDERS)
                    else:
                        self.assert_unchanged(before)
                elif finished:
                    self.assertEqual(contents(template / "project"), contents(self.project))
                else:
                    self.assert_unchanged(before)
                    self.assertTrue(self.undo(merged.merge_id).ok)
            if ended == 0:
                return limit


@needs_real_git
class KillEveryCallMergeTests(KillEveryCall):
    def test_c01_a_merge_killed_at_every_file_system_call_recovers_to_all_or_nothing(self) -> None:
        self.assertGreater(self.kill_every_call("merge"), 60)


@needs_real_git
class KillEveryCallUndoTests(KillEveryCall):
    def test_c01_an_undo_killed_at_every_file_system_call_recovers_to_all_or_nothing(self) -> None:
        self.assertGreater(self.kill_every_call("undo"), 60)


if __name__ == "__main__":
    unittest.main()
