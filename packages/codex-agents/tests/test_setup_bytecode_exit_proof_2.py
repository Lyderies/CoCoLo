# ruff: noqa: E402 -- source-only bootstrap/import-path setup precedes application imports.
"""Part 2 of the 0.8.76 split of test_setup_bytecode_exit_proof.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_setup_bytecode_exit_proof.py."""
from __future__ import annotations

import os
from pathlib import Path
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
from tests.test_setup_bytecode_exit_proof import WizardExitProofTests as _HomeWizardExitProofTests  # noqa: E402
from tests.test_setup_bytecode_exit_proof import (  # noqa: E402
    REASON,
)


class ProofProcessTests(unittest.TestCase):
    """S13H-S9h: the real terminal's command runner bounds a command and never hands it ignored signals."""

    def setUp(self):
        import io
        from setup_wizard import terminal
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.term = terminal.Terminal(out=io.StringIO(), read=lambda count, timeout: b'', colours=terminal.NO_COLOURS,
                                      size=lambda: (80, 24))

    @requirements('S13H-S9h', why_not_scenario=REASON)
    def test_a_command_is_stopped_at_its_time_limit(self):
        import time
        started = time.monotonic()
        status = self.term.run_cmd('Hanging', [sys.executable, '-c', 'import time; time.sleep(60)'],
                                   logdir=self.tmp.name, timeout=1)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(124, status)
        self.assertIs(True, self.term.last_timed_out)
        self.assertIsNone(self.term.active)

    @requirements('S13H-S9h', why_not_scenario=REASON)
    def test_a_command_never_inherits_ignored_signals(self):
        import signal
        names = ('SIGINT', 'SIGTERM', 'SIGHUP')
        saved = {name: signal.signal(getattr(signal, name), signal.SIG_IGN) for name in names}
        try:
            status = self.term.run_cmd('Proving', [sys.executable, '-c', 'import signal\nfor n in %r: '
                                                   'print(n, "ignored" if signal.getsignal(getattr(signal, n)) is signal.SIG_IGN else "default")' % (names,)],
                                       logdir=self.tmp.name)
        finally:
            for name, handler in saved.items():
                signal.signal(getattr(signal, name), handler)
        self.assertEqual(0, status)
        shown = Path(self.term.last_out).read_text()
        for name in names:
            self.assertIn(name + ' default', shown)  # SIGINT: Python's own default handler, never ignored
        self.assertIs(False, self.term.last_timed_out)


class WizardExitProofTests(_HomeWizardExitProofTests):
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

    @requirements('S13H-S9e', why_not_scenario=REASON)
    def test_the_record_is_on_disk_before_the_first_persisting_command_starts(self):
        wizard, screen = self.wizard()
        project = str(self.root)
        screen.record = self.record(project)
        wizard.run_installer('Previewing', 'install', '--target', project)
        self.assertEqual([False], screen.records_seen, 'a command that persists nothing writes no record')
        wizard.run_installer('Installing', 'install', '--target', project, '--apply')
        self.assertEqual([False, True], screen.records_seen, 'the record exists when the persisting command starts')
        self.assertEqual(0o600, self.record(project).stat().st_mode & 0o777)
        wizard.reset_attempt()  # "Back to the main menu" never forgets it
        self.assertTrue(os.path.lexists(self.record(project)))

    @requirements('S13H-S9e', why_not_scenario=REASON)
    def test_a_record_left_by_an_earlier_run_is_proven_first(self):
        self.persisted_plant()
        self.records.mark_unproven(self.project, self.home)  # an earlier setup run was killed before its proof
        wizard, screen = self.wizard()
        seen = []
        result = self.drive(wizard, install=lambda: seen.append(len(screen.proofs())) or wizard.mark_step(4, 'skip', 'x'))
        self.assertIsNone(result)
        self.assertEqual([1], seen, 'the left-over record is proven before any other step for the project')
        self.assertEqual(1, len(screen.proofs()))
        self.assertFalse(self.installer.bytecode_runtime.folder(self.runtime).exists(), 'the plant is removed')
        self.assertTrue(os.path.lexists(self.record()), 'the failed start proof keeps the record')
        self.assertTrue(any('earlier setup run' in line for line in screen.lines), screen.lines)
        # A left-over record over bytecode that is proven is cleared by the start proof.
        self.tmp2 = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp2.cleanup)
        self.root = Path(os.path.realpath(self.tmp2.name))
        self.clean_install()
        self.records.mark_unproven(self.project, self.home)
        wizard, screen = self.wizard()
        self.drive(wizard, install=lambda: wizard.mark_step(4, 'skip', 'x'))
        self.assertEqual(1, len(screen.proofs()))
        self.assertFalse(os.path.lexists(self.record()))

    @requirements('S13H-S9h', why_not_scenario=REASON)
    def test_the_proof_has_a_time_limit_and_a_timeout_fails_closed(self):
        wizard, screen = self.wizard()
        project = str(self.root)
        wizard.run_installer('Installing', 'install', '--target', project, '--apply')

        def hung(label, argv, **kwargs):
            screen.timeouts.append(kwargs.get('timeout'))
            screen.last_out, screen.last_timed_out = None, True
            return 124
        with mock.patch.object(screen, 'run_cmd', side_effect=hung):
            failure = wizard.final_bytecode_proof()
        self.assertTrue(0 < flow.PROOF_SECONDS <= 300)
        self.assertEqual([None, flow.PROOF_SECONDS], screen.timeouts)
        self.assertIn('could not be checked', failure)
        self.assertIn('time limit', failure)
        self.assertTrue(os.path.lexists(self.record(project)), 'a timed-out proof keeps the record')


for _name in dir(_HomeWizardExitProofTests):  # every other test of WizardExitProofTests runs in test_setup_bytecode_exit_proof
    if _name.startswith("test") and _name not in vars(WizardExitProofTests):
        setattr(WizardExitProofTests, _name, None)
del _HomeWizardExitProofTests
