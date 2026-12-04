"""TERM-1/39, SW-12: offline release and installer contract."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from test_framework import requirements  # noqa: E402


class TerminalReleaseTests(unittest.TestCase):
    __why_not_scenario__ = "Offline scenarios cover reviewed catalogue to verified installation/entry and fake core to stdlib stream; no real service or launcher is used."

    @requirements('TERM-39', 'SW-12')
    def test_installer_refuses_unknown_and_changed_digest_without_writing(self):
        from setup_wizard import terminal_release
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary, destination = root / 'binary', root / 'installed'
            binary.write_bytes(b'fake static executable')
            catalogue = {'schema': 1, 'source_commit': 'a' * 40, 'binaries': {}}
            with patch.object(terminal_release, 'read_catalogue', return_value=catalogue):
                with self.assertRaisesRegex(ValueError, 'catalogue'):
                    terminal_release.install(binary, destination, 'darwin-arm64')
                self.assertFalse(destination.exists())
                catalogue['binaries']['darwin-arm64'] = {'sha256': hashlib.sha256(binary.read_bytes()).hexdigest(), 'file': 'cocolo-terminal-darwin-arm64'}
                terminal_release.install(binary, destination, 'darwin-arm64')
                self.assertEqual(destination.read_bytes(), binary.read_bytes())
                self.assertEqual(destination.stat().st_mode & 0o777, 0o755)
                binary.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'digest'):
                    terminal_release.install(binary, destination, 'darwin-arm64')
                self.assertEqual(destination.read_bytes(), b'fake static executable')

    @requirements('TERM-1', 'SW-12')
    def test_plain_runs_without_go_or_binary_or_catalogue(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, '-I', '-B', '-S', str(ROOT / 'scripts/cocolo-terminal.py'), '--plain', '--project', directory],
                                    env={**os.environ, 'PATH': directory}, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('CoCoLo', result.stdout)
            self.assertIn('not installed', result.stdout)

    @requirements('TERM-39', 'SW-12')
    def test_release_catalogue_covers_all_four_static_targets(self):
        from setup_wizard import terminal_release
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for target in terminal_release.TARGETS:
                (root / ('cocolo-terminal-' + target)).write_bytes(target.encode())
            catalogue = terminal_release.catalogue(root, 'a' * 40)
            self.assertEqual(set(catalogue['binaries']), {'darwin-arm64', 'darwin-amd64', 'linux-arm64', 'linux-amd64'})
            for target in terminal_release.TARGETS:
                self.assertEqual(catalogue['binaries'][target]['sha256'], hashlib.sha256(target.encode()).hexdigest())
            self.assertEqual(json.dumps(catalogue, sort_keys=True), json.dumps(terminal_release.catalogue(root, 'a' * 40), sort_keys=True))

    @requirements('TERM-39', 'SW-12')
    def test_entry_refuses_unlisted_executable_before_running_it(self):
        import platform
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arch = {'aarch64': 'arm64', 'x86_64': 'amd64'}.get(platform.machine().lower(), platform.machine().lower())
            target = platform.system().lower() + '-' + arch
            marker = root / 'ran'
            binary = root / ('cocolo-terminal-' + target)
            binary.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\n')
            binary.chmod(0o755)
            (root / 'catalogue.json').write_text(json.dumps({'schema': 1, 'source_commit': 'a' * 40, 'binaries': {}}))
            result = subprocess.run([sys.executable, '-I', '-B', '-S', str(ROOT / 'scripts/cocolo-terminal.py'), '--release-dir', directory, '--install-binary', str(root / 'installed')],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertIn('catalogue', result.stderr)
            self.assertFalse(marker.exists())


    @requirements('TERM-39.MED-1')
    def test_release_directory_recomputed_catalogue_cannot_authorize_swap(self):
        from setup_wizard import terminal_release
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('terminal_entry', ROOT / 'scripts/cocolo-terminal.py')
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = 'darwin-arm64'
            binary = root / ('cocolo-terminal-' + target)
            binary.write_bytes(b'swapped executable')
            forged = {
                'schema': 1, 'source_commit': 'a' * 40,
                'binaries': {target: {'file': binary.name, 'sha256': hashlib.sha256(binary.read_bytes()).hexdigest()}}}
            (root / 'catalogue.json').write_text(json.dumps(forged))
            with patch.object(entry.platform, 'system', return_value='Darwin'), patch.object(entry.platform, 'machine', return_value='arm64'), patch.object(terminal_release.os, 'execv') as execute, patch.object(entry.sys.stdout, 'isatty', return_value=True), patch.object(entry.sys.stdin, 'isatty', return_value=True), patch.object(terminal_release.os, 'execve') as safe_execute:
                result = entry.main(['--release-dir', directory])
            self.assertEqual(result, 1)
            execute.assert_not_called()
            safe_execute.assert_not_called()

    @requirements('TERM-39.MED-1')
    def test_catalogue_is_fixed_in_reviewed_tree_and_checks_source_identity(self):
        from setup_wizard import terminal_release
        self.assertEqual(terminal_release.CATALOGUE_PATH, ROOT / 'packages/terminal/catalogue.json')
        release = terminal_release.read_catalogue()
        self.assertEqual(release['source_repository'], terminal_release.SOURCE_REPOSITORY)
        self.assertEqual(release['source_commit'], terminal_release.SOURCE_COMMIT)
        self.assertEqual(release['go_version'], '1.27.4')
        with self.assertRaises(TypeError):
            terminal_release.read_catalogue(Path('/untrusted/catalogue.json'))

    @requirements('TERM-39.MED-2')
    def test_exec_uses_private_verified_copy_despite_source_rename(self):
        from setup_wizard import terminal_release
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'cocolo-terminal-darwin-arm64'
            binary.write_bytes(b'checked bytes')
            release = {'schema': 1, 'source_commit': 'a' * 40, 'binaries': {'darwin-arm64': {'file': binary.name, 'sha256': hashlib.sha256(binary.read_bytes()).hexdigest()}}}
            # Decision 664: the verified private copy is started as a supervised child (never os.execve); the
            # property checked is what is started: the private copy, with the checked bytes and catalogue digest.
            def execute(argv, **kwargs):
                path = argv[0]
                binary.rename(root / 'old')
                binary.write_bytes(b'evil replacement')
                self.assertNotEqual(Path(path), binary)
                self.assertFalse(Path(path).is_symlink())
                self.assertEqual(Path(path).read_bytes(), b'checked bytes')
                self.assertEqual(hashlib.sha256(Path(path).read_bytes()).hexdigest(), release['binaries']['darwin-arm64']['sha256'])
                self.assertEqual(Path(path).parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(Path(path).parent.stat().st_uid, os.getuid())
                self.assertEqual(argv[-2:], ['--project', '/fake'])
                raise InterruptedError('fake exec stopped')
            with patch('subprocess.run', side_effect=execute) as started, patch.object(terminal_release.os, 'execve', side_effect=AssertionError('execve')):
                with self.assertRaises(InterruptedError):
                    terminal_release.execute(binary, release, 'darwin-arm64', ['--project', '/fake'])
            started.assert_called_once()

    @requirements('TERM-39.MED-2')
    def test_release_folder_owner_and_permissions_checked(self):
        from setup_wizard import terminal_release
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'cocolo-terminal-darwin-arm64'
            binary.write_bytes(b'x')
            release = {'schema': 1, 'source_commit': 'a' * 40, 'binaries': {'darwin-arm64': {'file': binary.name, 'sha256': hashlib.sha256(b'x').hexdigest()}}}
            root.chmod(0o777)
            with self.assertRaisesRegex(ValueError, 'folder'):
                terminal_release.verified_bytes(binary, release, 'darwin-arm64')
            root.chmod(0o700)
            with patch.object(terminal_release.os, 'getuid', return_value=os.getuid() + 1):
                with self.assertRaisesRegex(ValueError, 'owner|user'):
                    terminal_release.verified_bytes(binary, release, 'darwin-arm64')

    @requirements('SW-12.MED-3')
    def test_release_workflow_has_immutable_actions_and_reproducible_build(self):
        import re
        workflow = (ROOT / '.github/workflows/terminal-release.yml').read_text()
        pins = re.findall(r'uses: ([^\s]+)', workflow)
        self.assertTrue(pins)
        for pin in pins:
            self.assertRegex(pin, r'@[0-9a-f]{40}$')
        self.assertIn('cache: false', workflow)
        self.assertIn("go-version: '1.27.4'", workflow)
        self.assertIn('GOFLAGS: -mod=readonly', workflow)
        self.assertIn('go mod verify', workflow)
        self.assertNotIn('inputs.terminal_repository', workflow)
        self.assertIn('cmp ', workflow)

    @requirements('TERM-1.MED-4')
    def test_plain_stream_keeps_running_and_emits_each_change_once(self):
        from setup_wizard import terminal_plain
        import io
        output = io.StringIO()
        class FakeCore:
            def call(self, method, params):
                if method == 'initialize':
                    return {}
                return {'subscribed': True}
            def events(self):
                yield {'seq': 1, 'kind': 'unit.updated', 'data': {'summary': 'first\nchange'}}
                self_still_running = 'first change' in output.getvalue()
                if not self_still_running:
                    raise AssertionError('first event was not flushed before next change')
                yield {'seq': 1, 'kind': 'unit.updated', 'data': {'summary': 'duplicate'}}
                yield {'seq': 2, 'kind': 'unit.updated', 'data': {'summary': 'second change'}}
                raise KeyboardInterrupt
        self.assertEqual(terminal_plain.stream(FakeCore(), output), 0)
        self.assertEqual(output.getvalue().splitlines(), ['unit.updated: first change', 'unit.updated: second change'])

    @requirements('TERM-1.MED-4')
    def test_non_tty_selects_plain_without_release_or_go(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('terminal_entry', ROOT / 'scripts/cocolo-terminal.py')
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        with patch.object(entry.sys.stdout, 'isatty', return_value=False), patch.object(entry.terminal_plain, 'run', return_value=0) as plain, patch.object(entry.terminal_release, 'read_catalogue', side_effect=AssertionError('binary path touched')):
            self.assertEqual(entry.main(['--project', '/fake']), 0)
        plain.assert_called_once()

    @requirements('TERM-1.MED-4')
    def test_plain_reads_actual_core_notification_envelope(self):
        from setup_wizard import terminal_plain
        import io
        from unittest.mock import Mock
        core = terminal_plain.Core.__new__(terminal_plain.Core)
        core.connection = Mock()
        core.reader = io.BytesIO(b'{"jsonrpc":"2.0","method":"events.event","params":{"seq":3,"kind":"unit.updated","data":{"summary":"done"}}}\n')
        self.assertEqual(next(core.events())['seq'], 3)

    @requirements('TERM-39.MED-1')
    def test_reviewed_catalogue_rejects_changed_source_fields(self):
        from setup_wizard import terminal_release
        from unittest.mock import patch
        release = terminal_release.read_catalogue()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'reviewed-catalogue.json'
            for field, value in [('source_repository', 'attacker/repo'), ('source_commit', 'f' * 40), ('go_version', '1.27.5')]:
                with self.subTest(field=field):
                    path.write_text(json.dumps({**release, field: value}))
                    with patch.object(terminal_release, 'CATALOGUE_PATH', path):
                        with self.assertRaisesRegex(ValueError, 'reviewed package source'):
                            terminal_release.read_catalogue()

    @requirements('TERM-39.MED-2')
    def test_parent_directory_swap_cannot_redirect_open_descriptor(self):
        from setup_wizard import terminal_release
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'release'
            root.mkdir(mode=0o700)
            binary = root / 'cocolo-terminal-darwin-arm64'
            binary.write_bytes(b'original')
            release = {'schema': 1, 'source_commit': 'a' * 40, 'binaries': {'darwin-arm64': {'file': binary.name, 'sha256': hashlib.sha256(b'original').hexdigest()}}}
            original_open = os.open
            def swapping_open(path, flags, *args, **kwargs):
                if path == binary.name:
                    root.rename(root.with_name('old'))
                    root.mkdir(mode=0o700)
                    binary.write_bytes(b'evil')
                return original_open(path, flags, *args, **kwargs)
            with patch.object(terminal_release.os, 'open', side_effect=swapping_open):
                self.assertEqual(terminal_release.verified_bytes(binary, release, 'darwin-arm64'), b'original')

    @requirements('TERM-39.MED-2')
    def test_install_fsyncs_destination_folder_after_replace(self):
        from setup_wizard import terminal_release
        from unittest.mock import patch
        import stat
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'cocolo-terminal-darwin-arm64'
            binary.write_bytes(b'x')
            release = {'schema': 1, 'source_commit': 'a' * 40, 'binaries': {'darwin-arm64': {'file': binary.name, 'sha256': hashlib.sha256(b'x').hexdigest()}}}
            sequence = []
            replace = os.replace
            def record_replace(source, destination):
                sequence.append('replace')
                replace(source, destination)
            def record_sync(fd):
                sequence.append('folder' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
            with patch.object(terminal_release, 'read_catalogue', return_value=release), patch.object(terminal_release.os, 'replace', side_effect=record_replace), patch.object(terminal_release.os, 'fsync', side_effect=record_sync):
                terminal_release.install(binary, root / 'installed', 'darwin-arm64')
            self.assertEqual(sequence, ['file', 'replace', 'folder'])

    @requirements('TERM-39.MED-1')
    def test_installer_uses_reviewed_catalogue_after_release_catalogue_is_recomputed(self):
        from setup_wizard import terminal_release
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            release_dir = root / 'release'
            release_dir.mkdir(mode=0o700)
            binary = release_dir / 'cocolo-terminal-darwin-arm64'
            binary.write_bytes(b'reviewed')
            release = {**terminal_release.read_catalogue(), 'binaries': {'darwin-arm64': {'file': binary.name, 'sha256': hashlib.sha256(b'reviewed').hexdigest()}}}
            trusted = root / 'reviewed-tree-catalogue.json'
            trusted.write_text(json.dumps(release))
            destination = root / 'installed'
            with patch.object(terminal_release, 'CATALOGUE_PATH', trusted):
                terminal_release.install(binary, destination, 'darwin-arm64')
                binary.write_bytes(b'swapped')
                forged = {**release, 'binaries': {'darwin-arm64': {'file': binary.name, 'sha256': hashlib.sha256(b'swapped').hexdigest()}}}
                (release_dir / 'catalogue.json').write_text(json.dumps(forged))
                with self.assertRaisesRegex(ValueError, 'digest'):
                    terminal_release.install(binary, destination, 'darwin-arm64')
            self.assertEqual(destination.read_bytes(), b'reviewed')

    @requirements('TERM-1.MED-4')
    def test_isolated_plain_entry_streams_until_interrupted_without_go(self):
        import select
        import signal
        code = '''
import runpy, signal, sys, threading
# A run started from a background job inherits SIGINT ignored; the owner's terminal never does.
signal.signal(signal.SIGINT, signal.default_int_handler)
sys.path.insert(0, sys.argv[1])
from setup_wizard import terminal_plain
class FakeCore:
    def __init__(self, path): pass
    def call(self, method, params): return {}
    def close(self): pass
    def events(self):
        yield {'seq': 1, 'kind': 'unit.updated', 'data': {'summary': 'first'}}
        yield {'seq': 2, 'kind': 'unit.updated', 'data': {'summary': 'second'}}
        threading.Event().wait()
terminal_plain.Core = FakeCore
entry = sys.argv[2]
sys.argv = [entry, '--plain', '--socket', 'fake-only']
runpy.run_path(entry, run_name='__main__')
'''
        with tempfile.TemporaryDirectory() as directory:
            child = subprocess.Popen([sys.executable, '-I', '-B', '-S', '-c', code, str(ROOT / 'scripts'), str(ROOT / 'scripts/cocolo-terminal.py')],
                                     env={**os.environ, 'PATH': directory}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                lines = []
                for _ in range(2):
                    self.assertTrue(select.select([child.stdout], [], [], 3)[0], 'stream did not flush a change')
                    # Unbuffered single-byte reads avoid buffering the second line past select.
                    line = b''
                    while not line.endswith(b'\n'):
                        part = os.read(child.stdout.fileno(), 1)
                        self.assertTrue(part)
                        line += part
                    lines.append(line.decode().strip())
                self.assertEqual(lines, ['unit.updated: first', 'unit.updated: second'])
                self.assertIsNone(child.poll())
                child.send_signal(signal.SIGINT)
                _, error = child.communicate(timeout=3)
                self.assertEqual(child.returncode, 0, error.decode())
            finally:
                if child.poll() is None:
                    child.kill()
                child.communicate(timeout=3)
