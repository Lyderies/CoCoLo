"""S50a: in-repository terminal source and reproducible offline release builds."""
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from test_framework import requirements  # noqa: E402


class TerminalSourceTests(unittest.TestCase):
    __requirements__ = ('SW-12', 'TERM-39')
    __why_not_scenario__ = 'Offline release scenarios use an executable fake Go toolchain; no installed service or network is used.'

    def fixture(self, directory):
        root = Path(directory) / 'repo'
        source = root / 'packages/terminal/src'
        source.mkdir(parents=True)
        for name in ('go.mod', 'go.sum'):
            (source / name).write_text('pinned modules\n')
        catalogue = root / 'packages/terminal/catalogue.json'
        catalogue.write_bytes((ROOT / 'packages/terminal/catalogue.json').read_bytes())
        pins = root / 'scripts/setup_wizard/terminal_release.py'
        pins.parent.mkdir(parents=True)
        pins.write_bytes((ROOT / 'scripts/setup_wizard/terminal_release.py').read_bytes())
        fake = Path(directory) / 'go'
        fake.write_text('#!' + sys.executable + '\n' + '''import json, os, pathlib, sys
args = sys.argv[1:]
if args == ['env', 'GOVERSION']:
    print(os.environ.get('FAKE_GO_VERSION', 'go1.27.4'))
elif args == ['mod', 'verify']:
    pass
elif args[0] == 'build':
    assert args[-1] == '.'
    assert '-trimpath' in args and '-buildvcs=false' in args
    assert '-ldflags=-s -w -buildid=' in args
    assert os.environ['CGO_ENABLED'] == '0'
    assert os.environ['GOFLAGS'] == '-mod=readonly'
    assert os.environ['GOTOOLCHAIN'] == 'local'
    assert os.environ['GOWORK'] == 'off' and os.environ['GOENV'] == 'off'
    assert os.environ['GOEXPERIMENT'] == ''
    payload = [os.environ[k] for k in ('GOOS', 'GOARCH', 'GOAMD64', 'GOARM64')]
    if os.environ.get('FAKE_NONDETERMINISTIC') and '-a' in args:
        payload.append('changed')
    pathlib.Path(args[args.index('-o') + 1]).write_text(json.dumps(payload))
else:
    raise SystemExit('unexpected fake go command')
''')
        fake.chmod(0o755)
        return root, fake, catalogue, pins

    def test_catalogue_parses_and_names_in_repository_source(self):
        from setup_wizard import terminal_release
        release = terminal_release.read_catalogue()
        self.assertEqual(release['source_repository'], 'Lyderies/CoCoLo//packages/terminal/src')
        self.assertRegex(release['source_commit'], r'^[0-9a-f]{40}$')
        self.assertTrue(release['status'].startswith('pending'))
        for row in release['binaries'].values():
            if row['sha256'] is not None:
                self.assertRegex(row['sha256'], r'^[0-9a-f]{64}$')
        source = ROOT / 'packages/terminal/src'
        self.assertIn('go 1.27.4', (source / 'go.mod').read_text())
        self.assertTrue((source / 'go.sum').is_file())
        self.assertTrue((source / 'main.go').is_file())
        self.assertIn('50180c9', (ROOT / 'packages/terminal/README.md').read_text())

    def test_two_builds_have_identical_digests_and_update_reviewed_source_pin(self):
        builder = importlib.import_module('build_terminal_release')
        with tempfile.TemporaryDirectory() as directory:
            root, fake, catalogue, pins = self.fixture(directory)
            with patch.object(builder, 'source_commit', return_value='b' * 40):
                for name in ('first', 'second'):
                    builder.build_release(root, Path(directory) / name, go=str(fake), repeat=True)
            first, second = Path(directory) / 'first', Path(directory) / 'second'
            self.assertEqual((first / 'SHA256SUMS').read_bytes(), (second / 'SHA256SUMS').read_bytes())
            self.assertEqual((first / 'catalogue.candidate.json').read_bytes(), catalogue.read_bytes())
            release = json.loads(catalogue.read_text())
            self.assertEqual(release['source_commit'], 'b' * 40)
            self.assertIn("SOURCE_COMMIT = '" + 'b' * 40 + "'", pins.read_text())
            self.assertEqual(set(release['binaries']), {'darwin-amd64', 'darwin-arm64', 'linux-amd64', 'linux-arm64'})
            for row in release['binaries'].values():
                self.assertEqual(row['sha256'], hashlib.sha256((first / row['file']).read_bytes()).hexdigest())
            self.assertEqual((root / 'packages/terminal/src/go.sum').read_text(), 'pinned modules\n')

    def test_isolated_cli_can_load_the_release_builder(self):
        result = subprocess.run([sys.executable, '-I', '-B', '-S', str(ROOT / 'scripts/build_terminal_release.py'), '--help'],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--candidate', result.stdout)

    def test_candidate_build_does_not_change_reviewed_catalogue_or_pin(self):
        builder = importlib.import_module('build_terminal_release')
        with tempfile.TemporaryDirectory() as directory:
            root, fake, catalogue, pins = self.fixture(directory)
            before = (catalogue.read_bytes(), pins.read_bytes())
            with patch.object(builder, 'source_commit', return_value='b' * 40):
                builder.build_release(root, Path(directory) / 'out', go=str(fake), candidate=True)
            self.assertEqual(before, (catalogue.read_bytes(), pins.read_bytes()))
            self.assertTrue((Path(directory) / 'out/SHA256SUMS').is_file())

    def test_wrong_toolchain_and_nondeterministic_build_leave_pins_untouched(self):
        builder = importlib.import_module('build_terminal_release')
        with tempfile.TemporaryDirectory() as directory:
            root, fake, catalogue, pins = self.fixture(directory)
            before = (catalogue.read_bytes(), pins.read_bytes())
            for variable, value, message in [('FAKE_GO_VERSION', 'go1.27.5', 'Go 1.27.4'),
                                              ('FAKE_NONDETERMINISTIC', '1', 'reproducible')]:
                with self.subTest(variable=variable), patch.dict(os.environ, {variable: value}), patch.object(builder, 'source_commit', return_value='b' * 40):
                    with self.assertRaisesRegex(ValueError, message):
                        builder.build_release(root, Path(directory) / variable, go=str(fake), repeat=True)
                    self.assertEqual(before, (catalogue.read_bytes(), pins.read_bytes()))

    @requirements('SW-12', 'TERM-39')
    def test_ci_build_is_optional_pinned_and_uses_same_script(self):
        from test_ci_stages import jobs
        section = jobs((ROOT / '.github/workflows/ci.yml').read_text())['terminal-build']
        self.assertIn('continue-on-error: true', section)
        self.assertIn("go-version: '1.27.4'", section)
        self.assertIn('cache: false', section)
        self.assertIn('scripts/build_terminal_release.py', section)
        self.assertIn('--candidate --repeat', section)
        self.assertIn('actions/upload-artifact@', section)
        for pin in re.findall(r'uses: ([^\s]+)', section):
            self.assertRegex(pin, r'@[0-9a-f]{40}$')

    def test_imported_source_matches_recorded_origin(self):
        origin = json.loads((ROOT / 'packages/terminal/source-origin.json').read_text())
        self.assertEqual(origin['local_source_commit'], '50180c91a93ea7ba27a9079aa28d426633a993a2')
        source = ROOT / 'packages/terminal/src'
        imported = {p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file()}
        self.assertEqual(imported, set(origin['files']))
        for name, digest in origin['files'].items():
            with self.subTest(file=name):
                expected = origin.get('identifier_redactions', {}).get(name, {}).get('imported_sha256', digest)
                self.assertEqual(hashlib.sha256((source / name).read_bytes()).hexdigest(), expected)
                if name.endswith('.go') or name in ('go.mod', 'go.sum'):
                    self.assertEqual(expected, digest)

    def test_published_source_excludes_working_notes(self):
        source = ROOT / 'packages/terminal/src'
        fixtures = {
            'docs/s33f/round2-core-contract.json',
            'docs/s36g/core-replies.json',
            *('docs/s33b/snapshots/' + name + '.txt'
              for name in ('home', 'runs', 'usage', 'install', 'settings')),
            *('docs/s36g/snapshots/' + name + '-' + mode + '.txt'
              for name in ('goal', 'step', 'decisions')
              for mode in ('truecolour', 'ansi', 'no-colour')),
        }
        self.assertEqual(fixtures, {p.relative_to(source).as_posix()
                                    for p in (source / 'docs').rglob('*') if p.is_file()})
        self.assertFalse((source / 'OWNER-DECISIONS-0.4.0.md').exists())
        origin = json.loads((ROOT / 'packages/terminal/source-origin.json').read_text())
        dropped = origin['dropped']
        self.assertTrue(dropped)
        self.assertEqual(len(dropped), len({row['path'] for row in dropped}))
        for row in dropped:
            self.assertEqual(row['reason'], 'working notes, not published')
            self.assertNotIn(row['path'], origin['files'])
            self.assertFalse((source / row['path']).exists())

    def test_download_layout_refuses_binary_absent_from_catalogue(self):
        from build_download_layout import lay_out
        from setup_wizard import terminal_release
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / 'cocolo-terminal-darwin-arm64').write_bytes(b'unlisted')
            release = {**terminal_release.read_catalogue(), 'binaries': {}}
            with patch.object(terminal_release, 'read_catalogue', return_value=release):
                with self.assertRaisesRegex(ValueError, 'not in the release catalogue'):
                    lay_out(ROOT, base, 'darwin-arm64', base / 'download')
            self.assertFalse((base / 'download').exists())

    def test_imported_tree_identifiers_scan_clean(self):
        import check_identifiers as guard
        source = ROOT / 'packages/terminal/src'
        self.assertTrue(source.is_dir())
        manifest = [os.fsencode(path.relative_to(ROOT)) for path in source.rglob('*') if path.is_file()]
        self.assertTrue(manifest)
        self.assertEqual([], guard.scan_tree(ROOT, guard.load_denylist(), manifest=manifest))
