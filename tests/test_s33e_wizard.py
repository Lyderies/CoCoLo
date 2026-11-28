"""F4 wizard boundary; all installers, prompts and subprocesses are fake."""
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from test_framework import requirements
from setup_wizard import terminal_actions


class TerminalActionsTests(unittest.TestCase):
    __why_not_scenario__ = "Pure dispatch and gate-boundary checks use injected wizard/installer functions; no product install is executed."
    @requirements('TERM-11', 'TERM-12')
    def test_update_and_setup_stay_in_wizard(self):
        wizard = Mock(return_value=7)
        self.assertEqual(7, terminal_actions.dispatch(['--update', '/control'], wizard=wizard))
        wizard.assert_called_once_with(['--update', '/control'])
        wizard.reset_mock()
        self.assertEqual(7, terminal_actions.dispatch([], wizard=wizard))
        wizard.assert_called_once_with([])

    @requirements('TERM-10', 'TERM-14')
    def test_reviewed_install_refuses_missing_trusted_integration(self):
        wizard = Mock(side_effect=AssertionError('must not fall back to setup'))
        with patch('sys.stderr', new_callable=io.StringIO) as out:
            self.assertEqual(2, terminal_actions.dispatch(['--reviewed-install', '/control'], wizard=wizard))
        self.assertIn('reviewed installer', out.getvalue())
        wizard.assert_not_called()

    @requirements('TERM-10', 'TERM-14', 'TERM-12')
    def test_reviewed_hook_rechecks_control_build_and_owner_allowance(self):
        for change in ({'control_project': '/other'}, {'reviewed_build': ''}, {'owner_allowed': False},
                       {'gates': {}}, {'gates': {'clean_clone': False}}):
            report = terminal_actions.ReviewedStatus('/control', 'build1', True, dict.fromkeys(terminal_actions.GATES, True))
            report = terminal_actions.ReviewedStatus(**(vars(report) | change))
            install = Mock(side_effect=AssertionError('closed gate reached installer'))
            with patch('sys.stderr', new_callable=io.StringIO):
                self.assertEqual(2, terminal_actions.reviewed_install('/control', inspect=lambda: report, install=install))
            install.assert_not_called()
        events = []
        def inspect():
            events.append('recheck')
            return terminal_actions.ReviewedStatus('/control', 'build1', True, dict.fromkeys(terminal_actions.GATES, True))
        def install(project, build):
            events.append((project, build))
            return 130
        self.assertEqual(130, terminal_actions.reviewed_install('/control', inspect=inspect, install=install))
        self.assertEqual(['recheck', ('/control', 'build1')], events)


class LaunchCleanupTests(unittest.TestCase):
    __why_not_scenario__ = "Resource-lifetime and descriptor-lock checks use inert fake binaries and a fake executor; no terminal or installer is executed."
    @requirements('S33E-CLEANUP')
    def test_verified_copy_supervisor_cleans_on_exit_and_failure(self):
        import hashlib
        import os
        import tempfile
        from setup_wizard import terminal_release
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'cocolo-terminal-darwin-arm64'
            binary.write_bytes(b'fake binary, never executed')
            release = {'schema': 1, 'source_commit': 'a' * 40, 'binaries': {
                'darwin-arm64': {'file': binary.name, 'sha256': hashlib.sha256(binary.read_bytes()).hexdigest()}}}
            for failure in (False, True):
                copies = []
                def run(argv, **kwargs):
                    copy = Path(argv[0])
                    copies.append(copy)
                    self.assertTrue(copy.exists())
                    self.assertEqual(binary.read_bytes(), copy.read_bytes())
                    self.assertEqual(0o700, copy.stat().st_mode & 0o777)
                    self.assertNotIn('stdin', kwargs)
                    self.assertNotIn('stdout', kwargs)
                    self.assertNotIn('stderr', kwargs)
                    if failure:
                        raise OSError('fake launch failure')
                    return Mock(returncode=130)
                with patch('subprocess.run', side_effect=run) as fake, patch.object(os, 'execve', side_effect=AssertionError('exec loses cleanup')), patch('tempfile.gettempdir', return_value=directory):
                    if failure:
                        with self.assertRaises(OSError):
                            terminal_release.execute(binary, release, 'darwin-arm64', [])
                    else:
                        self.assertEqual(130, terminal_release.execute(binary, release, 'darwin-arm64', []))
                fake.assert_called_once()
                self.assertFalse(copies[0].exists())
                self.assertFalse(copies[0].parent.exists())

    @requirements('S33E-CLEANUP')
    def test_next_start_removes_abandoned_but_keeps_active_unrelated_and_links(self):
        import fcntl
        import os
        import tempfile
        from setup_wizard import terminal_launch_cleanup as cleanup
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            stale, lease = cleanup.create(root)
            binary = stale / 'cocolo-terminal-darwin-arm64'
            binary.write_bytes(b'abandoned')
            os.close(lease)  # simulate supervisor crash
            active, held = cleanup.create(root)
            (active / 'cocolo-terminal-darwin-arm64').write_bytes(b'active')
            unrelated = root / 'cocolo-terminal-unrelated'
            unrelated.mkdir(mode=0o700)
            (unrelated / 'precious').write_text('keep')
            link = root / 'cocolo-terminal-link'
            link.symlink_to(stale, target_is_directory=True)
            try:
                cleanup.sweep(root)
                self.assertFalse(stale.exists())
                self.assertTrue(active.exists())
                self.assertEqual('keep', (unrelated / 'precious').read_text())
                self.assertTrue(link.is_symlink())
                # A separate open conflicts with the held active-launch lease.
                with (active / '.lease').open('rb') as check:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(check, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(held)

    @requirements('S33E-CLEANUP', 'TERM-11')
    def test_native_windows_can_share_lease_and_launcher_pins_wizard(self):
        import fcntl
        import os
        import tempfile
        from setup_wizard import terminal_launch_cleanup as cleanup
        import terminal_supervisor
        with tempfile.TemporaryDirectory() as root:
            directory, lease = cleanup.create(root)
            try:
                with (directory / '.lease').open('rb') as child:
                    fcntl.flock(child, fcntl.LOCK_SH | fcntl.LOCK_NB)
                with patch('subprocess.run', return_value=Mock(returncode=0)) as fake:
                    terminal_supervisor.run(Path(directory) / 'cocolo-terminal-darwin-arm64', ['--project', '/control'], lease)
                argv = fake.call_args.args[0]
                self.assertEqual('--setup-script', argv[1])
                self.assertEqual(str(Path(__file__).resolve().parents[1] / 'setup.sh'), argv[2])
                self.assertEqual(['--project', '/control'], argv[3:])
                self.assertEqual((lease,), fake.call_args.kwargs['pass_fds'])
            finally:
                os.close(lease)

    @requirements('S33E-CLEANUP')
    def test_new_launcher_modules_have_no_import_time_file_io(self):
        root = Path(__file__).resolve().parents[1] / 'scripts'
        for relative in ('setup_wizard/terminal_release.py', 'setup_wizard/terminal_launch_cleanup.py',
                         'setup_wizard/terminal_actions.py', 'terminal_supervisor.py'):
            path = root / relative
            code = compile(path.read_bytes(), str(path), 'exec')
            namespace = {'__name__': 'setup_wizard.import_probe', '__package__': 'setup_wizard', '__file__': str(path)}
            with patch('os.stat', side_effect=AssertionError('import-time stat')), patch('os.lstat', side_effect=AssertionError('import-time lstat')), patch('builtins.open', side_effect=AssertionError('import-time open')), patch('os.open', side_effect=AssertionError('import-time os.open')):
                exec(code, namespace)


class EntryBoundaryTests(unittest.TestCase):
    __why_not_scenario__ = 'The real entry parser is exercised in process with the entire Wizard/terminal/signal boundary replaced; no setup or installer step runs.'

    @requirements('TERM-11', 'TERM-12')
    def test_real_entry_reaches_existing_wizard_with_update_and_setup(self):
        import runpy
        namespace = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/setup-wizard.py'), run_name='s33e_entry_test')
        for args in (['--update', '/control'], []):
            with patch('os.isatty', return_value=True), patch('signal.signal'), patch.object(namespace['flow'], 'Wizard') as wizard, patch.object(namespace['terminal'], 'Terminal'), patch.object(namespace['terminal'], 'terminal_colours', return_value={}):
                self.assertEqual(0, namespace['main'](args))
                self.assertEqual(args != [], wizard.call_args.kwargs['update'])
                if args:
                    self.assertEqual('/control', wizard.call_args.kwargs['start'])
                wizard.return_value.main.assert_called_once_with()
                wizard.return_value.cleanup.assert_called_once_with()

    @requirements('TERM-10', 'TERM-14', 'TERM-12')
    def test_trusted_reviewed_adapter_runs_only_after_recheck_at_real_tty(self):
        events = []
        adapter = Mock()
        adapter.inspect.side_effect = lambda: terminal_actions.ReviewedStatus('/control', 'build1', True, dict.fromkeys(terminal_actions.GATES, True))
        adapter.install.side_effect = lambda project, build: events.append((project, build)) or 130
        wizard = Mock(side_effect=AssertionError('reviewed cannot run normal setup'))
        with patch('os.isatty', return_value=True):
            self.assertEqual(130, terminal_actions.dispatch(['--reviewed-install', '/control'], wizard=wizard, reviewed=adapter))
        adapter.inspect.assert_called_once_with()
        self.assertEqual([('/control', 'build1')], events)
        adapter.reset_mock()
        with patch('os.isatty', return_value=False), patch('sys.stderr', new_callable=io.StringIO):
            self.assertEqual(2, terminal_actions.dispatch(['--reviewed-install', '/control'], wizard=wizard, reviewed=adapter))
        adapter.inspect.assert_not_called()
        adapter.install.assert_not_called()
        wizard.assert_not_called()

    @requirements('TERM-14', 'TERM-12')
    def test_installer_failure_never_claims_nothing_was_installed(self):
        report = terminal_actions.ReviewedStatus('/control', 'build1', True, dict.fromkeys(terminal_actions.GATES, True))
        install = Mock(side_effect=OSError('secret command error'))
        with patch('sys.stderr', new_callable=io.StringIO) as out:
            self.assertEqual(2, terminal_actions.reviewed_install('/control', inspect=lambda: report, install=install))
        self.assertNotIn('Nothing was installed', out.getvalue())
        self.assertNotIn('secret', out.getvalue())
        self.assertIn('real terminal', out.getvalue())

    @requirements('S33E-CLEANUP', 'TERM-11')
    def test_package_entry_propagates_supervised_terminal_exit(self):
        import runpy
        from setup_wizard import terminal_release
        entry = Path(__file__).resolve().parents[1] / 'scripts/cocolo-terminal.py'
        namespace = runpy.run_path(str(entry), run_name='s33e_launcher_test')
        with patch('sys.stdin.isatty', return_value=True), patch('sys.stdout.isatty', return_value=True), patch.object(terminal_release, 'read_catalogue', return_value={}), patch.object(terminal_release, 'execute', return_value=130) as execute:
            self.assertEqual(130, namespace['main'](['--project', '/control']))
        execute.assert_called_once()
