"""S13H-U: prepare before takeover and keep each interpreter on its own bytes."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements


class BytecodeUpdateTests(unittest.TestCase):
    __why_not_scenario__ = 'Disposable installs and real interpreter imports; no running user services.'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        spec = importlib.util.spec_from_file_location('update_bc', ORCHESTRATION_ROOT / 'bytecode_runtime.py')
        self.bc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bc)
        (self.root / 'sample.py').write_text('VALUE = 1\n')

    def build(self, root=None):
        root = root or self.root
        digest = self.bc.build(root, include_stdlib=False)
        (root / 'install-manifest.json').write_text(json.dumps({'bytecode_digest': digest, 'version': (ORCHESTRATION_ROOT.parent.parent / 'VERSION').read_text().strip()}))
        return self.bc.folder(root)

    @requirements('S13H-U1', 'S13H-U4', 'S13H-U5', 'S13H-U6')
    def test_versions_are_immutable_and_verify_selects_installed_source(self):
        old = self.build()
        before = {p.name: p.read_bytes() for p in old.iterdir()}
        (self.root / 'sample.py').write_text('VALUE = 2\n')
        new = self.build()
        self.assertNotEqual(old, new)
        self.assertEqual(before, {p.name: p.read_bytes() for p in old.iterdir()})
        self.assertEqual(self.bc.runtime_digest(self.root), new.parent.name)
        self.assertEqual(self.bc.interpreter_key(), new.name)
        self.assertIsNone(self.bc.problem(self.root, check_location=False))
        # Damaging another version must not affect verification of the installed one.
        (old / 'foreign').write_text('old leftover')
        self.assertIsNone(self.bc.problem(self.root, check_location=False))
        self.bc.remove(self.root)
        self.assertFalse((self.root / self.bc.FOLDER).exists())

    @requirements('S13H-U1', 'S13H-U2')
    def test_published_same_digest_is_reused_or_refused_never_rewritten(self):
        folder = self.build()
        inode = folder.stat().st_ino
        self.build()
        self.assertEqual(inode, folder.stat().st_ino)
        cache = next(folder.glob('*.pyc'))
        cache.chmod(0o600)
        cache.write_bytes(b'TAMPERED')
        cache.chmod(0o400)
        with self.assertRaisesRegex(ValueError, 'bytecode'):
            self.build()
        self.assertEqual(b'TAMPERED', cache.read_bytes())

    def installed(self):
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        trust_hook_python(self)
        fixture = InstallerTests()
        target = fixture.target(self.tmp.name)
        inputs = fixture.project_inputs(self.tmp.name)
        installer.install(target, apply=True, **inputs)
        # A real changed bundle file is offered to the updater, without modifying the repository.
        files = installer._bundle_files()
        relative = '.codex/orchestration/cli.py'
        candidate = self.root / 'candidate.py'
        candidate.write_bytes(files[relative].read_bytes() + b'\n# new runtime\n')
        files[relative] = candidate
        return installer, target, inputs, files

    @staticmethod
    def snapshot(root):
        return {str(p.relative_to(root)): (p.stat().st_mode, p.read_bytes())
                for p in root.rglob('*') if p.is_file()}

    @requirements('S13H-U2', 'S13H-U6')
    def test_compile_failure_mid_update_changes_nothing(self):
        installer, target, inputs, files = self.installed()
        before = self.snapshot(target)
        real = installer.bytecode_runtime.artifacts
        def fail(sources):
            # Real work succeeds for one source before compilation fails.
            key = next(iter(sources))
            real({key: sources[key]})
            raise SyntaxError('invalid new module')
        with mock.patch.object(installer, '_bundle_files', return_value=files), \
             mock.patch.object(installer.bytecode_runtime, 'artifacts', side_effect=fail):
            with self.assertRaisesRegex(installer.InstallError, 'bytecode.*compil'):
                installer.install(target, apply=True, update=True, **inputs)
        self.assertEqual(before, self.snapshot(target))

    @requirements('S13H-U2', 'S13H-U6')
    def test_tampered_new_folder_stops_before_source_switch(self):
        installer, target, inputs, files = self.installed()
        before = self.snapshot(target)
        real = installer.bytecode_runtime.artifacts
        def tamper(sources):
            compiled = real(sources)
            key = next(name for name in compiled if name.endswith('.pyc'))
            compiled[key] = b'PLANTED'
            return compiled
        with mock.patch.object(installer, '_bundle_files', return_value=files), \
             mock.patch.object(installer.bytecode_runtime, 'artifacts', side_effect=tamper):
            with self.assertRaisesRegex(installer.InstallError, 'bytecode.*verif'):
                installer.install(target, apply=True, update=True, **inputs)
        self.assertEqual(before, self.snapshot(target))

    @requirements('S13H-U4', 'S13H-U6')
    def test_rollback_and_refusals_never_borrow_another_versions_folder(self):
        old = self.build()
        (self.root / 'sample.py').write_text('VALUE = 2\n')
        new = self.build()
        # Roll source back while retaining the newer install manifest and both folders.
        (self.root / 'sample.py').write_text('VALUE = 1\n')
        self.assertEqual(old, self.bc.folder(self.root))
        program = '''import importlib.util,pathlib,sys
root=pathlib.Path(sys.argv[1]); spec=importlib.util.spec_from_file_location('bc',sys.argv[2])
bc=importlib.util.module_from_spec(spec);spec.loader.exec_module(bc);bc._location_problem=lambda root:None
assert 'ignored' in bc.activate(root)
sys.path.insert(0,str(root));import sample;assert sample.VALUE==1
'''
        done = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', program, str(self.root),
                               str(ORCHESTRATION_ROOT / 'bytecode_runtime.py')], capture_output=True, text=True, timeout=15)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertTrue(new.exists())

    @requirements('S13H-U3', 'S13H-U6')
    def test_old_folder_retained_until_lifetime_pin_is_released_and_leftover_is_plain(self):
        from codex_agents import host_commands as hc
        container = self.root / hc.RUNTIME_CONTAINER / ('a' * 64)
        old, new = container / ('b' * 64), container / ('c' * 64)
        old.mkdir(parents=True, mode=0o700)
        new.mkdir(mode=0o700)
        container.chmod(0o700)
        container.parent.chmod(0o700)
        (old / '.cocolo-bytecode').mkdir()
        project = self.root / 'project'
        project.mkdir()
        with mock.patch.object(hc, 'project_cli', return_value=(project, project / 'cli.py')), \
             mock.patch.object(hc, 'codex_home', return_value=self.root), \
             mock.patch.object(hc, 'project_digest', return_value=container.name):
            with hc.running_runtime_copy(old / '.codex/orchestration'):
                report = hc.cleanup_runtime_copies(project, new, {})
                self.assertTrue(old.exists())
                self.assertTrue(any('still in use' in line for line in report), report)
            self.assertEqual([], hc.cleanup_runtime_copies(project, new, {}))
            self.assertFalse(old.exists())
            self.assertTrue(new.exists())

    @requirements('S13H-U2', 'S13H-U6')
    def test_wizard_prepares_bytecode_before_any_takeover(self):
        from setup_wizard.flow import Wizard
        fake = mock.Mock()
        fake.takeover_plan = {'takeover': 'planned'}
        fake.ledger_upgrade_approved = False
        fake.prepare_bytecode_update.return_value = False
        self.assertFalse(Wizard.prepare_update_takeover(fake))
        fake.run_owner_cli.assert_not_called()

    @requirements('S13H-U3', 'S13H-U5', 'S13H-U6')
    def test_install_old_folder_removal_requires_explicit_stop_proof(self):
        old = self.build()
        (self.root / 'sample.py').write_text('VALUE = 2\n')
        new = self.build()
        self.assertTrue(self.bc.prune(self.root, stopped=()))
        self.assertTrue(old.exists())
        self.assertEqual([], self.bc.prune(self.root, stopped=(old.parent.name,)))
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    @requirements('S13H-U2', 'S13H-U6')
    def test_failure_while_writing_new_folder_leaves_no_temporary_output(self):
        installer, target, inputs, files = self.installed()
        before = {str(p.relative_to(target)) for p in target.rglob('*')}
        with mock.patch.object(installer, '_bundle_files', return_value=files), \
             mock.patch.object(installer, '_verify_bytecode_fd', side_effect=ValueError('tampered staged folder')):
            with self.assertRaisesRegex(installer.InstallError, 'bytecode.*verif'):
                installer.install(target, apply=True, update=True, **inputs)
        self.assertEqual(before, {str(p.relative_to(target)) for p in target.rglob('*')})

    @requirements('S13H-U4', 'S13H-U6')
    def test_newer_store_and_floor_refusals_read_only_their_own_runtime_folder(self):
        import sqlite3
        from contextlib import closing
        from codex_agents.learning_store import LearningState, LearningLedger
        runtime = self.root / 'fixture/.codex/orchestration'
        shutil.copytree(ORCHESTRATION_ROOT, runtime,
                        ignore=shutil.ignore_patterns('__pycache__', self.bc.FOLDER, 'install-manifest.json'))
        old = self.build(runtime)
        # A newer folder sits beside the interpreter's own version. It must never be opened.
        newer = old.parent.parent / ('f' * 64)
        newer.mkdir(mode=0o700)
        (newer / 'manifest.json').write_bytes(b'PLANTED')
        program = '''import importlib.util,pathlib,sys
root=pathlib.Path(sys.argv[1]); expected=sys.argv[3]; interpreter=sys.argv[5]
def audit(event,args):
 if event=='open' and isinstance(args[0],str) and '.cocolo-bytecode/' in args[0]:
  name=args[0].split('.cocolo-bytecode/',1)[1].split('/',1)[0]
  assert name==expected, 'foreign version folder was read: '+name
  suffix=args[0].split('.cocolo-bytecode/',1)[1].split('/')
  if len(suffix)>1: assert suffix[1]==interpreter, 'foreign interpreter folder was read'
sys.addaudithook(audit)
spec=importlib.util.spec_from_file_location('bc',sys.argv[2]);bc=importlib.util.module_from_spec(spec);spec.loader.exec_module(bc)
bc._location_problem=lambda root:None
assert bc.activate(root) is None
sys.path.insert(0,str(root))
from codex_agents.learning_store import LearningState,LearningLedger,LedgerError
try: LearningLedger(LearningState(pathlib.Path(sys.argv[4]),create=False))
except LedgerError: print('refused')
else: raise AssertionError('store was not refused')
'''
        for kind in ('newer_schema', 'floor'):
            with self.subTest(kind=kind):
                state = LearningState(self.root / kind)
                LearningLedger(state).close()
                with closing(sqlite3.connect(state.database)) as db:
                    if kind == 'newer_schema':
                        db.execute('PRAGMA user_version=999')
                    else:
                        db.execute("UPDATE runtime_floor SET floor_version='999.0.0'")
                    db.commit()
                before = state.database.read_bytes()
                done = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                                       '-c', program, str(runtime), str(ORCHESTRATION_ROOT / 'bytecode_runtime.py'),
                                       old.parent.name, str(state.root), old.name], capture_output=True, text=True, timeout=15)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual('refused', done.stdout.strip())
                self.assertEqual(before, state.database.read_bytes())

    @requirements('S13H-U4', 'S13H-U6')
    def test_archived_release_ignores_all_version_folders_and_refuses_newer_store(self):
        import io
        import tarfile
        from codex_agents.learning_store import LearningState, LearningLedger
        artifact = Path(__file__).parents[3] / 'tests/fixtures/b4t/0.8.69-native-package.tar.gz'
        archive = self.root / 'archive'
        with tarfile.open(fileobj=io.BytesIO(artifact.read_bytes()), mode='r:gz') as packed:
            packed.extractall(archive, filter='data')
        runtime = archive / 'packages/codex-agents/native-package/.codex/orchestration'
        cache = runtime / self.bc.FOLDER / ('f' * 64)
        cache.mkdir(parents=True)
        (cache / 'manifest.json').write_text('PLANTED')
        state = LearningState(self.root / 'state')
        LearningLedger(state).close()
        before = state.database.read_bytes()
        program = '''import pathlib,sys
root=pathlib.Path(sys.argv[1])
def audit(event,args):
 if event=='open' and isinstance(args[0],str):
  assert '.cocolo-bytecode' not in args[0], 'archive borrowed a version folder'
sys.addaudithook(audit)
sys.path.insert(0,str(root))
from codex_agents.learning_store import LearningState,LearningLedger,LedgerError
try: LearningLedger(LearningState(pathlib.Path(sys.argv[2]),create=False))
except LedgerError: print('refused')
else: raise AssertionError('newer store was accepted')
'''
        done = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                               '-c', program, str(runtime), str(state.root)], capture_output=True, text=True, timeout=15)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual('refused', done.stdout.strip())
        self.assertEqual(before, state.database.read_bytes())

    @requirements('S13H-U5', 'S13H-U6')
    def test_uninstall_unlinks_cache_symlinks_and_all_versions_without_following(self):
        installer, target, _inputs, _files = self.installed()
        runtime = target / '.codex/orchestration'
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'keep').write_text('owner data')
        container = runtime / self.bc.FOLDER
        (container / ('a' * 64)).mkdir(mode=0o700)
        (container / ('a' * 64) / 'foreign').write_text('obsolete')
        (container / ('b' * 64)).symlink_to(outside, target_is_directory=True)
        installer.remove(target, apply=True)
        self.assertFalse(container.exists())
        self.assertEqual('owner data', (outside / 'keep').read_text())

    @requirements('S13H-U2', 'S13H-U6')
    def test_release_preparation_verification_failure_removes_its_new_parent(self):
        before = {p.relative_to(self.root) for p in self.root.rglob('*')}
        with mock.patch.object(self.bc, 'verify_artifacts', side_effect=ValueError('bytecode tampered')):
            with self.assertRaisesRegex(ValueError, 'bytecode'):
                self.bc.build(self.root, include_stdlib=False)
        self.assertEqual(before, {p.relative_to(self.root) for p in self.root.rglob('*')})

    @requirements('S13H-U2', 'S13H-U3', 'S13H-U6')
    def test_protected_successor_is_prepared_before_installed_source_switch(self):
        from codex_agents import host_commands as hc
        from codex_agents.collector_client import PACKAGE_VERSION
        from codex_agents.runtime_files import RUNTIME_FILES
        from tests.test_host_commands import install_package
        project = install_package(self.root / 'project')
        cli = project / '.codex/orchestration/cli.py'
        cli.write_bytes(cli.read_bytes() + b'\n# predecessor\n')
        old = self.snapshot(project)
        home = self.root / 'home'
        home.mkdir(mode=0o700)
        candidate = {name: (ORCHESTRATION_ROOT / name).read_bytes() for name in RUNTIME_FILES}
        with mock.patch.object(hc, 'account_home', return_value=home), \
             mock.patch.object(hc, 'temp_roots', return_value=set()):
            copy, outcome = hc.install_runtime_copy(project, {'HOME': str(home)},
                                                   candidate=(PACKAGE_VERSION, candidate))
            self.assertEqual('created', outcome)
            self.assertEqual(old, self.snapshot(project))
            self.assertIsNone(self.bc.problem(copy / '.codex/orchestration', check_location=False))
            self.assertEqual(candidate['cli.py'], (copy / '.codex/orchestration/cli.py').read_bytes())

    @requirements('S13H-U2')
    def test_preparation_command_requires_explicit_apply_before_opening_target(self):
        import contextlib
        import io
        from tests.test_installer import installer
        output = io.StringIO()
        with mock.patch.object(sys, 'argv', ['install.py', 'prepare-bytecode', '--target', str(self.root)]), \
             mock.patch.object(installer, '_target_root', side_effect=AssertionError('target was opened')) as opened, \
             contextlib.redirect_stdout(output):
            code = installer.main()
        self.assertEqual(2, code)
        self.assertIn('--apply', json.loads(output.getvalue())['error'])
        opened.assert_not_called()

    @requirements('S13H-U2')
    def test_declined_records_upgrade_creates_no_prepared_folders(self):
        from setup_wizard.flow import Wizard
        fake = mock.Mock()
        fake.takeover_plan = {'records_upgrade': True, 'takeover': 'planned'}
        fake.ledger_upgrade_approved = False
        fake.approve_ledger_upgrade.return_value = False
        self.assertFalse(Wizard.prepare_update_takeover(fake))
        fake.prepare_bytecode_update.assert_not_called()
        fake.run_owner_cli.assert_not_called()
