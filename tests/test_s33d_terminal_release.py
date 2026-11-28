"""TERM-1/39, SW-12: offline release and installer contract."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from test_framework import requirements  # noqa: E402


class TerminalReleaseTests(unittest.TestCase):
    __why_not_scenario__ = 'Offline release tooling and stdlib entry subprocesses; no installed service.'

    @requirements('TERM-39', 'SW-12')
    def test_installer_refuses_unknown_and_changed_digest_without_writing(self):
        from setup_wizard import terminal_release
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary, destination = root / 'binary', root / 'installed'
            binary.write_bytes(b'fake static executable')
            catalogue = {'schema': 1, 'source_commit': 'a' * 40, 'binaries': {}}
            with self.assertRaisesRegex(ValueError, 'catalogue'):
                terminal_release.install(binary, destination, catalogue, 'darwin-arm64')
            self.assertFalse(destination.exists())
            catalogue['binaries']['darwin-arm64'] = {'sha256': hashlib.sha256(binary.read_bytes()).hexdigest(), 'file': 'cocolo-terminal-darwin-arm64'}
            terminal_release.install(binary, destination, catalogue, 'darwin-arm64')
            self.assertEqual(destination.read_bytes(), binary.read_bytes())
            self.assertEqual(destination.stat().st_mode & 0o777, 0o755)
            binary.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'digest'):
                terminal_release.install(binary, destination, catalogue, 'darwin-arm64')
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
            result = subprocess.run([sys.executable, '-I', '-B', '-S', str(ROOT / 'scripts/cocolo-terminal.py'), '--release-dir', directory],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertIn('catalogue', result.stderr)
            self.assertFalse(marker.exists())
