"""GL-STORE-9 Z1: real owner plumbing against child-selected executable helpers."""
import importlib.util
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests import golive_native_paths as paths
from codex_agents import child_launch, git_plumbing as gp, hardened_git as hg, host_paths
from test_framework import requirements


@requirements('GL-STORE-9', why_not_scenario='Real isolated Git, recorded workspace and planted sentinels; no engine or provider.')
class PlantedHelperTests(unittest.TestCase):
    __why_not_scenario__ = 'Real isolated Git, recorded workspace and planted sentinels; no engine or provider.'

    def test_Z1_route_ignores_child_helpers_during_and_after_session(self):
        self.assertIsNotNone(importlib.util.find_spec('tests.golive_helper_fixture'),
                             'planted filter/textconv/merge/submodule lifecycle fixture is missing')
        from tests.golive_helper_fixture import HelperFixture
        paths.sessions_root(self)
        f = HelperFixture(self)
        self.enterContext(mock.patch.object(host_paths, 'default_state_root', return_value=f.state))
        child_launch.register_runner_session('helpers', 'project')
        self.addCleanup(child_launch.end_runner_session, 'helpers')
        covered = set()
        for active in (True, False):
            if not active:
                child_launch.end_runner_session('helpers')
            for args, expected, status in f.cases:
                for bounded in (False, True):
                    with self.subTest(active=active, args=args, bounded=bounded):
                        result = gp.run_git(f.executable, f.root, *args,
                                            **({'max_output_bytes': 65536} if bounded else {}))
                        self.assertEqual(status, result.returncode)
                        self.assertEqual(expected, result.stdout)
                        covered.add(args[0])
                        f.assert_no_helpers(self)
            covered.update(f.private_commands(self))
            for args in f.refused:
                with self.subTest(active=active, forbidden=args), mock.patch.object(gp.subprocess, 'Popen') as spawn:
                    with self.assertRaisesRegex(ValueError, 'not allowed|only|may not'):
                        gp.run_git(f.executable, f.root, *args)
                    spawn.assert_not_called()
            with self.assertRaisesRegex(ValueError, 'git admission'):
                gp.run_git(f.executable, f.root / 'sub', 'rev-parse', '--show-toplevel')
            f.assert_no_helpers(self)
        self.assertEqual(hg.READ_SUBCOMMANDS | hg.WRITE_SUBCOMMANDS, covered)
