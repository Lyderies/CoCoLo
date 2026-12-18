"""GL-STORE-9 Y6/V5: real merge execution and truthful IOCall evidence."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests import golive_native_paths as paths
from tests.merge_library_support import Fixture, Trace, put
from codex_agents import child_launch, git_admission, git_plumbing, host_paths, login_store
from codex_agents import merge_library as ml
from test_framework import requirements


@requirements('GL-STORE-9', why_not_scenario='Real isolated merge subprocesses and admission records; no engine or provider.')
class PrivateMergeTests(unittest.TestCase):
    __why_not_scenario__ = 'Real isolated merge subprocesses and admission records; no engine or provider.'

    def setUp(self):
        paths.sessions_root(self)
        self.f = Fixture()
        self.addCleanup(self.f.close)
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(host_paths, 'default_state_root', return_value=self.state))
        git_admission.record_workspace(self.state, login_store.workspace_plan(
            self.f.project, workspace_base=self.f.project.parent, state_root=self.state))

    def test_Y6_V5_both_merge_sites_use_private_cwd_and_real_trace_during_and_after_session(self):
        base, owner, child = b'one\ntwo\nthree\n', b'one\ntwo\nTHREE\n', b'ONE\ntwo\nthree\n'
        expected = b'ONE\ntwo\nTHREE\n'
        batches = [self.f.batch({'a.txt': child}, child=name) for name in ('active', 'ended')]
        observed = []
        real = subprocess.Popen
        def spawn(argv, **kw):
            if 'merge-file' in argv:
                cwd = Path(kw['cwd']).resolve()
                self.assertFalse(cwd.is_relative_to(self.f.project), 'merge-file cwd is child-writable')
                self.assertEqual(0, cwd.stat().st_mode & 0o077)
                self.assertIn('GIT_CEILING_DIRECTORIES', kw['env'])
                observed.append((list(argv), str(cwd), tuple(Path(p).read_bytes() for p in argv[-3:])))
            return real(argv, **kw)
        child_launch.register_runner_session('private-merge', 'project')
        self.addCleanup(child_launch.end_runner_session, 'private-merge')
        for active, batch in zip((True, False), batches):
            if not active:
                child_launch.end_runner_session('private-merge')
            with self.subTest(active=active), mock.patch.object(subprocess, 'Popen', side_effect=spawn):
                put(self.f.project / 'a.txt', owner)
                trace = Trace()
                report = self.f.land(batch, hook=trace)
                self.assertEqual('landed', report.state)
                self.assertEqual(expected, (self.f.project / 'a.txt').read_bytes())
                self.assertEqual(expected, ml.three_way_merge(base, owner, child, hook=trace).data)
                calls = [c for c in trace.calls if c.operation == 'merge_file' and c.when == 'before']
                self.assertEqual(2, len(calls))
                for call, (argv, cwd, inputs) in zip(calls, observed[-2:]):
                    self.assertEqual(argv, list(call.detail['argv']))
                    self.assertEqual(cwd, call.detail['cwd'])
                    self.assertCountEqual((base, owner, child), inputs)
        self.assertEqual(4, len(observed))

    def test_Y6_workspace_staging_and_workspace_temp_root_refuse_before_spawn(self):
        stage = self.f.project / 'scratch'
        stage.mkdir(mode=0o700)
        files = [stage / name for name in ('owner', 'base', 'child')]
        for path in files:
            path.write_bytes(b'unchanged\n')
        for renamed in (False, True):
            if renamed:
                moved = self.f.project.with_name('renamed-workspace')
                self.f.project.rename(moved)
                self.addCleanup(moved.rename, self.f.project)
                stage = moved / 'scratch'
                files = [stage / p.name for p in files]
            with self.subTest(renamed=renamed), mock.patch.object(subprocess, 'Popen') as spawn:
                with self.assertRaisesRegex(ValueError, 'workspace'):
                    git_plumbing.run_git(git_plumbing.git_executable(), self.state, 'merge-file', '-p',
                                         *map(str, files), process_cwd=stage)
                spawn.assert_not_called()
        with mock.patch.object(tempfile, 'tempdir', str(stage)), mock.patch.object(subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(ValueError, 'workspace'):
                ml.three_way_merge(b'a\n', b'a\n', b'a\n')
            spawn.assert_not_called()
