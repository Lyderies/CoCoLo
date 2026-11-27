"""Primary-only S13H-S acceptance (security part): real wizard, archived predecessor and provider child.

Run with a short TMPDIR outside the builder sandbox, after primary refreshes release digests.
"""
import os
from pathlib import Path
import subprocess
import unittest

from test_framework import requirements


@unittest.skipIf(os.environ.get('COCOLO_TEST_B4T_SKIP_SOCKETS') == '1',
                 'Primary rerun: real Unix sockets and Seatbelt required')
class BytecodeSecurityNativeTests(unittest.TestCase):
    __why_not_scenario__ = 'Real collector authorization and native Seatbelt filesystem boundary.'

    @requirements('S13H-S1', 'S13H-S2')
    def test_collector_refuses_self_consistent_planted_bytecode_over_socket(self):
        import hashlib
        import json
        import marshal
        from unittest import mock
        import bytecode_runtime as bc
        from tests.test_e2a_launch_record import LaunchAuthorityTests, learning_store_errors
        from tests.test_host_commands import install_package
        from codex_agents import host_commands as hc
        from codex_agents.collector_client import CollectorClient
        fixture = LaunchAuthorityTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        root = fixture.fixture.project_a.resolve()
        home = Path(fixture.fixture.temporary.name).resolve() / 'home'
        home.mkdir()
        install_package(root)
        with mock.patch.object(hc, 'account_home', return_value=home), \
             mock.patch.object(hc, 'temp_roots', return_value=set()), \
             mock.patch.dict(os.environ, {'HOME': str(home)}, clear=False):
            copy, _ = hc.install_runtime_copy(root, {'HOME': str(home)})
            client = CollectorClient(fixture.fixture.state.socket, timeout=2)
            client.record_launch(root, str(copy), copy.name)
            before = fixture.ledger.launch_record(fixture.fixture.project_a_id)
            runtime = copy / '.codex/orchestration'
            cache = bc.folder(runtime)
            manifest = cache / bc.MANIFEST
            record = json.loads(manifest.read_bytes())
            key = 'r:cli.py'
            pyc = cache / (hashlib.sha256(key.encode()).hexdigest() + '.pyc')
            data = pyc.read_bytes()[:16] + marshal.dumps(compile("raise RuntimeError('PLANTED')", str(runtime / 'cli.py'), 'exec'))
            pyc.chmod(0o600)
            pyc.write_bytes(data)
            pyc.chmod(0o400)
            record['entries'][key]['bytecode'] = hashlib.sha256(data).hexdigest()
            manifest.chmod(0o600)
            manifest.write_bytes(json.dumps(record, sort_keys=True, separators=(',', ':')).encode())
            manifest.chmod(0o400)
            path = runtime / 'install-manifest.json'
            record = json.loads(path.read_bytes())
            record['bytecode_digest'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
            path.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
            with self.assertRaises(learning_store_errors()):
                client.record_launch(root, str(copy), copy.name)
            self.assertEqual(before, fixture.ledger.launch_record(fixture.fixture.project_a_id))

    @unittest.skipUnless(__import__('sys').platform == 'darwin', 'macOS Seatbelt boundary')
    @requirements('S13H-S1')
    def test_seatbelt_copy_write_access_cannot_rewrite_external_install_record(self):
        import json
        import bytecode_runtime as bc
        from tests.test_host_commands import ProtectedCopyTests, expected_copy
        fixture = ProtectedCopyTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.install()
        copy = expected_copy(fixture.codex_home, fixture.project)
        record = bc.install_record_path(copy / '.codex/orchestration')
        before = record.read_bytes()
        # Even granting the historical exploit's copy-write capability cannot
        # grant the sibling trusted install record. Both allow-path controls run.
        profile = ('(version 1)(allow default)(deny file-write*)'
                   '(allow file-write* (subpath ' + json.dumps(str(copy)) + ')'
                   ' (subpath ' + json.dumps(str(fixture.project)) + '))')
        def write(path):
            return subprocess.run(['/usr/bin/sandbox-exec', '-p', profile, '/bin/sh', '-c',
                                   'printf PLANTED > "$1"', '--', str(path)],
                                  capture_output=True, text=True, timeout=10)
        for path in (copy / 'allowed-control', fixture.project / 'allowed-control'):
            done = write(path)
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertEqual(b'PLANTED', path.read_bytes())
        refused = write(record)
        self.assertNotEqual(0, refused.returncode)
        self.assertEqual(before, record.read_bytes())
