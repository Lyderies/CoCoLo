"""S13H-U: prepare before takeover and keep each interpreter on its own bytes."""
import importlib.util
import json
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

    @requirements('S13H-U3', 'S13H-S1')
    def test_stop_proof_for_a_digest_without_a_folder_leaves_no_unknown_entry(self):
        # A takeover whose predecessor never had an install-local folder must not leave a
        # stop-proof file behind: the exact inventory (and attest) would call it foreign.
        self.build()
        container = self.root / self.bc.FOLDER
        self.assertEqual([], self.bc.prune(self.root, stopped=('7' * 64,)))
        self.assertEqual([self.bc.runtime_digest(self.root)], sorted(p.name for p in container.iterdir()))
        (container / ('.stopped-' + '8' * 64)).write_bytes(b'stopped\n')
        self.assertEqual([], self.bc.prune(self.root, stopped=()))
        self.assertEqual([self.bc.runtime_digest(self.root)], sorted(p.name for p in container.iterdir()))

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

    @requirements('S13H-U2', 'S13H-U6')
    def test_preparation_preserves_a_detached_protected_install_record(self):
        import contextlib
        import io
        import os
        from codex_agents import host_commands as hc
        from tests.test_installer import installer
        from tests.test_host_commands import install_package

        project = install_package(self.root / 'project')
        (project / '.git').mkdir()
        home = self.root / 'home'
        home.mkdir(mode=0o700)
        output = io.StringIO()
        with mock.patch.object(hc, 'account_home', return_value=home), \
             mock.patch.object(hc, 'temp_roots', return_value=set()), \
             mock.patch.dict(os.environ, {'HOME': str(home), 'CODEX_HOME': str(home / '.codex')}), \
             mock.patch.object(sys, 'argv', ['install.py', 'prepare-bytecode', '--target', str(project), '--apply']), \
             contextlib.redirect_stdout(output):
            copy = hc.runtime_copy_root(project)
            record = self.bc.install_record_path(copy / '.codex/orchestration')
            for folder in reversed(record.parents):
                if home in folder.parents:
                    folder.mkdir(mode=0o700)
            record.write_bytes(b'earlier incomplete setup\\n')
            record.chmod(0o600)
            prior = self.snapshot(home), self.snapshot(project), record.stat().st_ino
            self.assertFalse(copy.exists())
            code = installer.main()
        reply = json.loads(output.getvalue())
        with self.subTest(check='explicit refusal'):
            self.assertNotEqual(0, code)
            self.assertFalse(reply['ready'])
            self.assertIn('installation record', reply['error'])
        with self.subTest(check='original record'):
            self.assertEqual(prior[2], record.stat().st_ino)
            self.assertEqual(prior[0], self.snapshot(home))
        with self.subTest(check='no publication'):
            self.assertFalse(copy.exists())
            self.assertEqual(prior[1], self.snapshot(project))
            self.assertEqual([], reply['writes'])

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

    @requirements('S13H-U5', 'S13H-S1', 'S13H-3')
    def test_installed_inventory_accepts_only_the_verified_manifest_files(self):
        from tests.test_host_commands import install_package
        from codex_agents import host_commands as hc
        import attest
        project = install_package(self.root / 'project')
        runtime = project / '.codex/orchestration'
        bound = self.bc.build(runtime, include_stdlib=False)
        manifest = runtime / 'install-manifest.json'
        record = json.loads(manifest.read_bytes())
        record['bytecode_digest'] = bound
        manifest.write_text(json.dumps(record))
        self.assertEqual([], hc.project_extra_files(project))
        attest.check_project_runtime(project)
        cache = self.bc.folder(runtime)
        for extra in (cache / 'foreign.pyc', cache.parent / 'foreign', runtime / self.bc.FOLDER / 'foreign'):
            with self.subTest(extra=extra.relative_to(runtime).as_posix()):
                extra.write_bytes(b'foreign')
                self.assertTrue(hc.project_extra_files(project))
                with self.assertRaises(attest.AttestError):
                    attest.check_project_runtime(project)
                extra.unlink()
        victim = next(cache.glob('*.pyc'))
        victim.chmod(0o600)
        victim.write_bytes(b'changed')
        victim.chmod(0o400)
        self.assertTrue(hc.project_extra_files(project))
        with self.assertRaises(attest.AttestError):
            attest.check_project_runtime(project)

    @requirements('S13H-U5', 'S13H-1')
    def test_verified_ignored_bytecode_is_not_a_commit_candidate(self):
        from tests.test_installer import installer
        from setup_wizard import effects
        project = self.root / 'project'
        project.mkdir()
        subprocess.run(['git', 'init', '-q', str(project)], check=True)
        from tests.test_host_commands import install_package
        install_package(project)
        runtime = project / '.codex/orchestration'
        bound = self.bc.build(runtime, include_stdlib=False)
        manifest = runtime / 'install-manifest.json'
        record = json.loads(manifest.read_bytes())
        record['bytecode_digest'] = bound
        manifest.write_text(json.dumps(record))
        (project / '.gitignore').write_text('*.pyc\n')
        paths = installer._bytecode_paths(project)
        self.assertTrue(paths)
        self.assertEqual([], effects.git_ignored(project, paths))
        self.assertFalse(set(paths) & set(effects.commit_candidates(project, {}, paths)))

    @requirements('S13H-U2', 'S13H-U6')
    def test_temporary_project_preparation_keeps_the_existing_copy_location_rules(self):
        import contextlib
        import io
        from tests.test_installer import installer
        from tests.test_host_commands import install_package
        project = install_package(self.root / 'project')
        (project / '.git').mkdir()
        before = self.snapshot(project)
        output = io.StringIO()
        with mock.patch.object(sys, 'argv', ['install.py', 'prepare-bytecode', '--target', str(project), '--apply']), \
             contextlib.redirect_stdout(output):
            code = installer.main()
        self.assertEqual(0, code, output.getvalue())
        report = json.loads(output.getvalue())
        self.assertTrue(report['ready'])
        cache = self.bc.folder(project / '.codex/orchestration')
        self.assertEqual(report['bytecode_digest'], self.bc._digest((cache / self.bc.MANIFEST).read_bytes()))
        self.assertEqual(before, {name: data for name, data in self.snapshot(project).items()
                                 if self.bc.FOLDER not in Path(name).parts})
        from codex_agents.host_commands import HostCommandError, project_cli
        with self.assertRaisesRegex(HostCommandError, 'temporary directory'):
            project_cli(project)

    @requirements('S13H-U2', 'S13H-U6')
    def test_concurrent_preparation_cannot_take_an_active_writers_staging(self):
        import contextlib
        import io
        from tests.test_installer import installer
        from tests.test_host_commands import install_package
        project = install_package(self.root / 'project')
        (project / '.git').mkdir()
        args = [str(Path(installer.__file__).resolve()), 'prepare-bytecode', '--target', str(project), '--apply']
        observations = []
        write = installer._atomic_write_managed

        def prepare():
            return subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null', *args],
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

        def during_first_write(target, relative, *rest, **kwargs):
            result = write(target, relative, *rest, **kwargs)
            if not observations and '/.building-' in relative:
                staging = project / relative
                before = self.snapshot(project)
                identity = staging.stat().st_ino
                other = prepare()
                observations.append((other, before == self.snapshot(project),
                                     staging.exists() and identity == staging.stat().st_ino))
            return result

        output = io.StringIO()
        with mock.patch.object(installer, '_atomic_write_managed', side_effect=during_first_write), \
             mock.patch.object(sys, 'argv', args), contextlib.redirect_stdout(output):
            code = installer.main()
        self.assertEqual(1, len(observations))
        other, unchanged, same_file = observations[0]
        with self.subTest(writer="second"):
            self.assertNotEqual(0, other.returncode)
            rejected = json.loads(other.stdout)
            self.assertIs(rejected["ready"], False)
            self.assertIn("in progress", rejected["error"])
            self.assertEqual([], rejected["writes"])
        with self.subTest(writer="first"):
            self.assertTrue(unchanged and same_file)
            self.assertEqual(0, code, json.loads(output.getvalue()).get("error"))
            self.assertTrue(json.loads(output.getvalue())["ready"])
        retry = prepare()
        self.assertEqual(0, retry.returncode, retry.stderr)
        self.assertEqual([], json.loads(retry.stdout)["writes"])
        self.assertFalse(list(project.rglob('.building-*')))

    @requirements('S13H-U2', 'S13H-U6')
    def test_active_writer_excludes_package_apply_and_destructive_proof_until_release(self):
        import fcntl
        import os
        installer, target, inputs, _ = self.installed()
        before = self.snapshot(target)
        descriptor = os.open(target, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for name, action in (
                ("update", lambda: installer.install(target, apply=True, update=True, **inputs)),
                ("install", lambda: installer.install(target, apply=True, **inputs)),
                ("verify-bytecode", lambda: installer.verify_bytecode(target)),
                ("uninstall", lambda: installer.remove(target, apply=True)),
            ):
                with self.subTest(action=name):
                    with self.assertRaisesRegex(installer.InstallError, "in progress"):
                        action()
                    self.assertEqual(before, self.snapshot(target))
        finally:
            os.close(descriptor)
        self.assertEqual(before, self.snapshot(target))
        self.assertTrue(installer.verify_bytecode(target)["ready"])

    @requirements('S13H-U2', 'S13H-U5', 'S13H-S1')
    def test_prepared_successor_inventory_survives_the_source_switch(self):
        from tests.test_installer import installer, InstallerTests
        fixture = InstallerTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        project = fixture.target(str(self.root))
        inputs = fixture.project_inputs(str(self.root))
        installer.install(project, apply=True, **inputs)
        runtime = project / '.codex/orchestration'
        old = self.bc.folder(runtime)
        candidate = installer._bundle_files()
        cli = self.root / 'successor-cli.py'
        cli.write_bytes(candidate['.codex/orchestration/cli.py'].read_bytes() + b'\n# successor\n')
        candidate['.codex/orchestration/cli.py'] = cli
        with mock.patch.object(installer, '_bundle_files', return_value=candidate):
            installer._write_bytecode(project, candidate)
            report = installer.install(project, apply=True, update=True, **inputs)
            self.assertTrue(report['package_ready'], report)
            self.assertTrue(installer.verify(project)['package_ready'])
        self.assertFalse(old.exists())
        self.assertIsNone(self.bc.problem(runtime, check_location=False))

    def discard_fixture(self):
        from tests.test_installer import installer, InstallerTests
        fixture = InstallerTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        project = fixture.target(str(self.root))
        return installer, fixture, project

    def changed_candidate(self, installer):
        files = installer._bundle_files()
        cli = self.root / 'candidate-cli.py'
        cli.write_bytes(files['.codex/orchestration/cli.py'].read_bytes() + b'\n# candidate\n')
        files['.codex/orchestration/cli.py'] = cli
        return files

    @requirements('S13H-U2', 'S13H-U6')
    def test_discarding_a_failed_updates_candidate_bytecode_removes_only_the_unbound_candidate(self):
        # Failed-update rollback: the restored manifest binds the OLD runtime; the candidate prepared for the update goes.
        installer, fixture, project = self.discard_fixture()
        installer.install(project, apply=True, **fixture.project_inputs(str(self.root)))
        runtime = project / '.codex/orchestration'
        installed = self.bc.folder(runtime)
        candidate = self.changed_candidate(installer)
        with mock.patch.object(installer, '_bundle_files', return_value=candidate):
            installer._write_bytecode(project, candidate)
            container = installed.parent.parent
            folders_before = sorted(p.name for p in container.iterdir())
            self.assertEqual(2, len(folders_before), folders_before)
            self.assertEqual({'ready': True, 'discarded': True}, installer.discard_candidate_bytecode(project))
        self.assertEqual([installed.parent.name], sorted(p.name for p in container.iterdir()))
        self.assertIsNone(self.bc.problem(runtime, check_location=False), 'the bound bytecode was touched')
        # Nothing left to discard: the same call is a no-op.
        with mock.patch.object(installer, '_bundle_files', return_value=candidate):
            self.assertEqual({'ready': True, 'discarded': False}, installer.discard_candidate_bytecode(project))

    @requirements('S13H-U2', 'S13H-U6')
    def test_discarding_keeps_the_candidate_bytecode_the_restored_manifest_binds(self):
        installer, fixture, project = self.discard_fixture()
        installer.install(project, apply=True, **fixture.project_inputs(str(self.root)))
        runtime = project / '.codex/orchestration'
        installed = self.bc.folder(runtime)
        before = self.snapshot(installed)
        # The candidate IS the installed version (the shipped bundle): the manifest binds it, so it is kept.
        self.assertEqual({'ready': True, 'discarded': False}, installer.discard_candidate_bytecode(project))
        self.assertTrue(installed.is_dir())
        self.assertEqual(before, self.snapshot(installed))
        self.assertIsNone(self.bc.problem(runtime, check_location=False))

    @requirements('S13H-U2', 'S13H-U6')
    def test_discarding_with_no_install_manifest_removes_the_candidate_folder_if_present(self):
        installer, fixture, project = self.discard_fixture()
        from codex_agents.runtime_files import RUNTIME_FILES, runtime_digest
        files = installer._bundle_files()
        prefix = '.codex/orchestration/'
        digest = runtime_digest({name: files[prefix + name].read_bytes() for name in RUNTIME_FILES})
        self.assertFalse((project / '.codex/orchestration/install-manifest.json').exists())
        self.assertEqual({'ready': True, 'discarded': False}, installer.discard_candidate_bytecode(project))
        folder = project / '.codex/orchestration' / self.bc.FOLDER / digest
        folder.mkdir(parents=True, mode=0o700)
        (folder / 'sample.pyc').write_bytes(b'candidate')
        self.assertEqual({'ready': True, 'discarded': True}, installer.discard_candidate_bytecode(project))
        self.assertFalse(folder.exists())


class WizardPublicationMessageTests(unittest.TestCase):
    """Batch 0.8.108 fix round 2 (D): the installer says an earlier update was "interrupted during publication" only
    when its `.promoting` marker check actually finds an unconfirmed publication; any other failure to read the
    handover records keeps a hedged "could not be checked" message."""
    __why_not_scenario__ = 'Disposable account home with hand-written handover records; no install and no service.'

    def setUp(self):
        import hashlib
        from tests.test_installer import installer
        self.installer = installer
        self.hashlib = hashlib
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve()
        self.project = self.home / 'project'
        self.project.mkdir()
        self.digest = hashlib.sha256(str(self.project).encode()).hexdigest()
        self.store = self.home / '.codex' / 'cocolo-setup' / self.digest
        self.store.mkdir(parents=True, mode=0o700)
        self.home.chmod(0o700)
        (self.home / '.codex').chmod(0o700)
        self.store.parent.chmod(0o700)
        self.run_id = 'a' * 32

    def write(self, name, data):
        path = self.store / name
        path.write_bytes(data)
        path.chmod(0o600)

    def records(self, published=None, promoting=None):
        sha = lambda data: self.hashlib.sha256(data).hexdigest()  # noqa: E731
        record = json.dumps({'format': 1, 'project': self.digest, 'run': self.run_id, 'phase': 'prepared'}).encode()
        self.write(self.run_id + '.json', record)
        self.write('active', f'{self.run_id}:{sha(record)}'.encode())
        start = f'{self.digest}:{self.run_id}:{sha(record)}'.encode() if promoting is None else promoting
        self.write(self.run_id + '.promoting', start)
        if published is not False:
            self.write(self.run_id + '.published', sha(start).encode() if published is None else published)

    def check(self):
        installer = self.installer
        with mock.patch.object(installer.bytecode_runtime, '_account_home', return_value=self.home):
            with self.assertRaises(installer._WriterUnavailable) as caught:
                installer._check_wizard_publication(self.project)
        return str(caught.exception)

    def assert_definitive(self, text):
        self.assertIn('interrupted during publication', text)
        self.assertNotIn('could not be checked', text)

    def assert_hedged(self, text):
        self.assertIn('could not be checked', text)
        self.assertNotIn('interrupted during publication', text)

    @requirements('S13H-U6')
    def test_a_confirmed_publication_is_accepted(self):
        self.records()
        with mock.patch.object(self.installer.bytecode_runtime, '_account_home', return_value=self.home):
            self.installer._check_wizard_publication(self.project)

    @requirements('S13H-U6')
    def test_a_promoting_marker_without_its_published_marker_is_the_definitive_message(self):
        self.records(published=False)
        self.assert_definitive(self.check())

    @requirements('S13H-U6')
    def test_a_published_marker_that_does_not_match_its_promoting_marker_is_the_definitive_message(self):
        self.records(published=b'0' * 64)
        self.assert_definitive(self.check())

    @requirements('S13H-U6')
    def test_a_promoting_marker_that_does_not_match_its_decision_is_the_definitive_message(self):
        self.records(promoting=b'unrelated')
        self.assert_definitive(self.check())

    @requirements('S13H-U6')
    def test_an_unsafe_wizard_folder_gets_the_hedged_message(self):
        self.records()
        self.store.chmod(0o755)
        self.assert_hedged(self.check())

    @requirements('S13H-U6')
    def test_an_unreadable_handover_pointer_gets_the_hedged_message(self):
        self.records()
        (self.store / 'active').unlink()
        self.assert_hedged(self.check())

    @requirements('S13H-U6')
    def test_an_invalid_run_name_gets_the_hedged_message(self):
        self.records()
        self.write('not-a-run-id.promoting', b'x')
        self.assert_hedged(self.check())

    @requirements('S13H-U6')
    def test_a_wizard_folder_that_cannot_be_opened_gets_the_hedged_message(self):
        self.records()
        with mock.patch.object(self.installer.bytecode_runtime, '_account_home', side_effect=OSError('denied')):
            with self.assertRaises(self.installer._WriterUnavailable) as caught:
                self.installer._check_wizard_publication(self.project)
        self.assert_hedged(str(caught.exception))
