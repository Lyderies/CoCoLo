# ruff: noqa: E402 -- source-only bootstrap/import-path setup precedes application imports.
"""S13H-S9a: the setup wizard proves persisted bytecode freshly on EVERY exit, not only on a clean finish.

Each test persists a body-only plant (correct pyc header, foreign marshal body) through the real installer inside a
setup run folder, then drives the real Wizard.main()/run_steps along one exit path with a stand-in terminal whose
`verify-bytecode` command is the real installer process. The plant must end removed and the exit must fail plainly.
"""
from __future__ import annotations
import contextlib
import marshal
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from tests.support import REPOSITORY_ROOT

CLONE = REPOSITORY_ROOT.parents[1]
sys.path.insert(0, str(CLONE / 'scripts'))
from setup_wizard import flow  # noqa: E402
from setup_wizard.terminal import Stop  # noqa: E402
from test_framework import requirements  # noqa: E402

REASON = 'Wizard exit paths are driven in-process against a stand-in terminal; the proof itself is the real installer process.'


class Screen:
    """A stand-in terminal: records commands; `verify-bytecode` is run for real, everything else succeeds."""
    names = [f'step {n}' for n in range(1, 10)]

    def __init__(self):
        self.stat = {}
        self.step = 0
        self.step_log = []
        self.no_pauses = False
        self.calls = []
        self.lines = []
        self.last_out = None
        self.last_rc = 0

    def list_add(self, kind, text): self.lines.append(text)
    def list_sub(self, text): self.lines.append(text)
    def body(self, text): self.lines.append(text)
    def menu(self, *args): raise AssertionError('no menu in these tests')
    def __getattr__(self, name): return lambda *a, **k: None

    def run_cmd(self, label, argv, *, logdir, slow_seconds=10, quiet=False, reason=None, draw=None):
        self.calls.append((label, list(argv), 'COCOLO_SETUP_COMPILED' in os.environ))
        if 'verify-bytecode' not in argv:
            self.last_out, self.last_rc = None, 0
            return 0
        out = Path(logdir) / f'cmd{len(self.calls)}.out'
        with open(out, 'wb') as handle:
            done = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.PIPE, timeout=240)
        self.last_out, self.last_rc = str(out), done.returncode
        return done.returncode

    def proofs(self):
        return [call for call in self.calls if 'verify-bytecode' in call[1]]


class WizardExitProofTests(unittest.TestCase):
    def setUp(self):
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        self.installer = installer
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(os.path.realpath(self.tmp.name))
        trust_hook_python(self)
        self.fixture = InstallerTests()
        self.logdir = self.root / 'wizard-log'
        self.logdir.mkdir()
        self.project = None
        self.mocks = {}

    def persisted_plant(self):
        """Install through a setup run folder, plant every body (headers kept correct), update: the plant is persisted."""
        installer = self.installer
        target = self.fixture.target(str(self.root))
        inputs = self.fixture.project_inputs(str(self.root))
        run = self.root.parent / (self.root.name + '-wizard-run')
        run.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, run, ignore_errors=True)
        runtime_bc = installer.bytecode_runtime
        with (mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(run)}),
              mock.patch.object(runtime_bc, '_scratch_base', return_value=self.root.parent),
              mock.patch.object(runtime_bc, '_run_layout', lambda parts: True, create=True)):
            installer.install(target, apply=True, **inputs)
            runtime_bc.remove(target / '.codex/orchestration')
            for entry in run.iterdir():
                data = entry.read_bytes()
                entry.chmod(0o600)
                entry.write_bytes(data[:16] + marshal.dumps(compile('PLANTED = 1\n', 'x', 'exec')))
                entry.chmod(0o400)
            runtime_bc._COMPILED.clear()
            installer.install(target, apply=True, update=True, **inputs)
        self.assertTrue(installer.verify(target)['package_ready'], 'the plant passes every check inside the run')
        self.project = str(target)
        self.runtime = target / '.codex/orchestration'
        self.assertTrue(runtime_bc.folder(self.runtime).exists())
        return self.project

    def clean_install(self):
        target = self.fixture.target(str(self.root))
        self.installer.install(target, apply=True, **self.fixture.project_inputs(str(self.root)))
        self.project = str(target)
        self.runtime = target / '.codex/orchestration'
        return self.project

    def wizard(self, update=False):
        screen = Screen()
        wizard = flow.Wizard(screen, start='', python=sys.executable, owner_path='/', bash_version='5', update=update)
        wizard.logdir = self.logdir
        return wizard, screen

    def drive(self, wizard, *, install, after=None, projects=1):
        """Run the real run_steps with the interactive steps replaced; `install` and `after` do the persisting
        commands and then the exit under test."""
        asked = []

        def project(start):
            asked.append(start)
            if len(asked) > projects:
                raise Stop(0, 'Stopped.')  # the second visit to the main menu: Quit
            wizard.project = self.project
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(wizard, 'step_project', side_effect=project))
            stack.enter_context(mock.patch.object(wizard, 'step_install', side_effect=lambda: install() is not False))
            for name in ('step_checks', 'init_logdir', 'step_providers', 'step_collector', 'step_billing',
                         'step_profile', 'step_commands', 'step_done'):
                self.mocks[name] = stack.enter_context(
                    mock.patch.object(wizard, name, return_value=True if name == 'step_providers' else None))
            if after is not None:
                self.mocks['step_collector'].side_effect = after
            return wizard.main()

    def assert_refused_and_removed(self, caught, screen, code=1):
        self.assertEqual(code, caught.exception.code, caught.exception.message)
        self.assertIn('not proven', caught.exception.message)
        self.assertEqual(1, len(screen.proofs()), screen.calls)
        self.assertFalse(screen.proofs()[0][2], 'the proof runs without the setup run folder variable')
        self.assertFalse(self.installer.bytecode_runtime.folder(self.runtime).exists(),
                         'the persisted plant is removed')

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_clean_finish_is_proven_once_before_done(self):
        self.persisted_plant()
        wizard, screen = self.wizard()
        with self.assertRaises(Stop) as caught:
            self.drive(wizard, install=lambda: wizard.run_installer('Installing', 'install', '--target', self.project, '--apply'))
        self.assert_refused_and_removed(caught, screen)
        self.mocks['step_done'].assert_not_called()

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_skip_install_then_registering_the_collector_then_quit_is_proven(self):
        self.persisted_plant()
        wizard, screen = self.wizard()

        def register():
            wizard.run_owner_cli('Registering the collector', 'learning-register', '--project-root', self.project)
            raise Stop(0, 'Stopped.')  # Quit at step 5
        with self.assertRaises(Stop) as caught:
            self.drive(wizard, install=lambda: wizard.mark_step(4, 'skip', 'install skipped'), after=register)
        self.assert_refused_and_removed(caught, screen)

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_ctrl_c_is_proven(self):
        self.persisted_plant()
        wizard, screen = self.wizard()

        def interrupted():
            raise KeyboardInterrupt
        with self.assertRaises((Stop, KeyboardInterrupt)) as caught:
            self.drive(wizard, install=lambda: wizard.run_installer('Installing', 'install', '--target', self.project, '--apply'),
                       after=interrupted)
        self.assertIsInstance(caught.exception, Stop, 'an unproven Ctrl-C exit must become a plain failure')
        self.assert_refused_and_removed(caught, screen)

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_back_to_the_main_menu_then_quit_is_proven(self):
        self.persisted_plant()
        wizard, screen = self.wizard()

        def install():
            wizard.run_installer('Installing', 'install', '--target', self.project, '--apply')
            wizard.install_applied = True
            wizard.go_back = True  # "Back to the main menu": reset_attempt clears install_applied and the project
        with self.assertRaises(Stop) as caught:
            self.drive(wizard, install=install)
        self.assert_refused_and_removed(caught, screen)
        self.assertEqual('', wizard.project)

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_a_later_failed_step_of_an_update_is_proven(self):
        self.persisted_plant()
        wizard, screen = self.wizard(update=True)

        def failing_step():
            wizard.run_owner_cli('Registering the collector', 'learning-register', '--project-root', self.project)
            wizard.mark_step(5, 'fail', 'registration failed')  # an update stops at the first failed step
        with self.assertRaises(Stop) as caught:
            self.drive(wizard, install=lambda: wizard.run_installer('Installing', 'install', '--target', self.project, '--apply'),
                       after=failing_step)
        self.assert_refused_and_removed(caught, screen)
        self.assertIn('registration failed', caught.exception.message)

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_a_failed_install_after_prepare_bytecode_is_proven(self):
        self.persisted_plant()
        wizard, screen = self.wizard()

        def install():
            wizard.install_exists = True
            wizard.prepare_bytecode_update()
            raise Stop(0, 'Stopped.')  # the install then failed and the owner chose Quit
        with self.assertRaises(Stop) as caught:
            self.drive(wizard, install=install)
        self.assert_refused_and_removed(caught, screen)

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_a_passed_proof_keeps_the_exit_status_and_runs_once(self):
        self.clean_install()
        wizard, screen = self.wizard()

        def register():
            wizard.run_owner_cli('Registering the collector', 'learning-register', '--project-root', self.project)
            raise Stop(0, 'Stopped.')
        with self.assertRaises(Stop) as caught:
            self.drive(wizard, install=lambda: wizard.run_installer('Installing', 'install', '--target', self.project, '--apply'),
                       after=register)
        self.assertEqual(0, caught.exception.code)
        self.assertEqual(1, len(screen.proofs()))
        self.assertTrue(self.installer.bytecode_runtime.folder(self.runtime).exists(), 'a proven install is kept')
        self.assertEqual(set(), wizard.bytecode_unproven, 'a passed proof clears the record')

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_no_persisting_command_means_no_proof_process(self):
        wizard, screen = self.wizard()
        self.project = str(self.root)
        def preview():
            wizard.run_installer('Previewing the install', 'install', '--target', self.project)
            wizard.go_back = True
        with self.assertRaises(Stop) as caught:
            self.drive(wizard, install=preview)
        self.assertEqual(0, caught.exception.code)
        self.assertEqual([], screen.proofs())

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_the_record_is_set_by_persisting_commands_and_never_reset_by_the_main_menu(self):
        wizard, screen = self.wizard()
        project = str(self.root)
        wizard.run_installer('Previewing', 'install', '--target', project)
        wizard.run_installer('Checking', 'verify', '--target', project)
        self.assertEqual(set(), wizard.bytecode_unproven)
        wizard.run_installer('Installing', 'install', '--target', project, '--apply')
        self.assertEqual({project}, wizard.bytecode_unproven)
        wizard.reset_attempt()  # "Back to the main menu"
        self.assertEqual({project}, wizard.bytecode_unproven)
        other = str(self.root / 'other')
        wizard.run_owner_cli('Registering the collector', 'learning-register', '--project-root', other)
        self.assertEqual({project, other}, wizard.bytecode_unproven)
        third = str(self.root / 'third')
        wizard.project = third
        wizard.install_exists = True
        wizard.prepare_bytecode_update()
        self.assertIn(third, wizard.bytecode_unproven)

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_a_proof_that_cannot_run_is_reported_and_never_says_nothing_unproven_is_left(self):
        wizard, screen = self.wizard()
        wizard.bytecode_unproven.add(str(self.root))
        with mock.patch.object(screen, 'run_cmd', side_effect=OSError('no process')):
            failure = wizard.final_bytecode_proof()
        self.assertIn('could not be checked', failure)
        self.assertNotIn('Nothing unproven', failure)
        self.assertEqual({str(self.root)}, wizard.bytecode_unproven)


if __name__ == '__main__':
    unittest.main()
