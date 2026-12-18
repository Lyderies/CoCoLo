"""U17d C1-C4 acceptance corrections; real layouts and fake engine observations."""
import inspect
import itertools
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

from codex_agents import container_runtime as cr, login_store as ls
from tests.test_container_runtime import RuntimeCase, option_values, run_tmpfs_probe
from tests.test_golive_s20d import Layouts
from tests import test_golive_s20d_fix2 as fix2
from test_framework import requirements


class AcceptanceTests(RuntimeCase):
    __why_not_scenario__ = 'Filesystem regressions and real probe code with fake engine observations only.'

    @requirements('U17d-C1')
    def test_probe_decodes_mountinfo_escapes_once(self):
        paths = ('/space here', '/tab\there', '/newline\nhere', '/slash\\here', '/literal\\040')
        probe = cr.TMPFS_PROBE.replace("('/tmp', '/var/cocolo-home')", repr(paths))
        probe = probe.replace('readonly_paths = ()', 'readonly_paths = ' + repr(paths))
        observations = {path: ['tmpfs', 4096, True] for path in paths}
        self.assertEqual(observations, json.loads(run_tmpfs_probe(probe, observations)))

    @requirements('U17d-C1')
    def test_space_containing_worktrees_launch_with_escaped_mountinfo(self):
        metadata = Path(self.workspace) / 'my module/.git'
        Layouts.git_dir(metadata)
        Layouts.write(metadata / 'worktrees/w/gitdir', f'{self.root}/host/.git\n')
        result = self.launch()
        self.assertIsInstance(result, cr.Launched, result)
        args = self.podman.commands('create')[-1]
        self.assertIn('/workspace/my module/.git/worktrees:ro,size=4096,mode=0555',
                      option_values(args, '--tmpfs'))

    def case_alias(self):
        metadata = Path(self.workspace) / '.git'
        Layouts.git_dir(metadata)
        target = metadata / 'worktrees/w'
        Layouts.write(target / 'gitdir', f'{self.root}/host/.git\n')
        alias = metadata / 'WORKTREES/w'
        if not alias.exists() or not alias.samefile(target):
            self.skipTest('temporary filesystem is case-sensitive; WORKTREES is not a worktrees alias')
        return alias

    @requirements('U17d-C2')
    def test_case_alias_cannot_unhide_worktrees_before_create(self):
        self.case_alias()
        Layouts.write(Path(self.workspace) / 'sub/.git', 'gitdir: ../.git/WORKTREES/w\n')
        result = self.launch()
        self.assert_refused(result, 'invalid_spec')
        self.assertIn('hidden or masked', result.message)
        self.assertNotIn(self.root, result.message)
        self.assertFalse(self.podman.commands('create'))

    @requirements('U17d-C2')
    def test_case_alias_conflicts_in_both_discovery_orders(self):
        alias = self.case_alias()
        for kind in ('masks', 'hidden'):
            for mask_first in (False, True):
                with self.subTest(kind=kind, mask_first=mask_first):
                    plan = {'binds': [], 'masks': [], 'hidden': []}
                    actions = [lambda: ls._mask(plan, kind, ('workspace', '.git/worktrees')),
                               lambda: ls._readonly(plan, 'workspace', alias, Path(self.workspace))]
                    if not mask_first:
                        actions.reverse()
                    with self.assertRaisesRegex(ValueError, 'hidden or masked'):
                        for action in actions:
                            action()

    @requirements('U17d-C3')
    def test_default_count_tests_ignore_host_elapsed_time(self):
        names = ('test_default_entry_bound_stops_before_listing_the_rest',
                 'test_default_name_byte_bound_refuses_real_files',
                 'test_default_entry_budget_is_shared_with_outside_git_metadata')
        for name in names:
            with self.subTest(test=name):
                result = unittest.TestResult()
                slow_clock = SimpleNamespace(monotonic=lambda: next(ticks))
                ticks = itertools.count(step=6.0)
                with mock.patch.object(ls, 'time', slow_clock):
                    fix2.FixTests(name).run(result)
                self.assertEqual([], result.errors)
                self.assertEqual([], result.failures)
                self.assertEqual([], result.skipped)
                self.assertEqual(1, result.testsRun)

    @requirements('U17d-C4')
    def test_refusal_evidence_is_explicitly_before_create(self):
        source = inspect.getsource(fix2.FixTests.test_nested_worktree_bind_cannot_unhide_host_paths)
        self.assertNotIn('child_view(', source)
        self.assertIn("check='before create'", source)
        self.assertIn("self.assertFalse(self.podman.commands('create'))", source)
