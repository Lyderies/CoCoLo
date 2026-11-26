# ruff: noqa: E402 -- source-only bootstrap/import-path setup precedes application imports.
"""S13h: install-time artifacts, negative controls and immutable executable reads."""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from tests.support import ORCHESTRATION_ROOT
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements

REASON = 'Executable cache acceptance needs a fresh interpreter; all artifact mutations run in-process.'


class VerifiedBytecodeTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('s13h_bytecode', ORCHESTRATION_ROOT / 'bytecode_runtime.py')
        self.bc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bc)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(os.path.realpath(self.tmp.name))
        (self.root / 'sample.py').write_text('VALUE = 42\n')
        self.trusted = mock.patch.object(self.bc, '_location_problem', return_value=None)
        self.trusted.start()
        self.addCleanup(self.trusted.stop)

    def build(self):
        digest = self.bc.build(self.root, include_stdlib=False)
        (self.root / 'install-manifest.json').write_text(json.dumps({'bytecode_digest': digest}))
        return digest

    @requirements('S13H-1', 'S13H-4', why_not_scenario=REASON)
    def test_build_modes_bound_digest_update_and_remove(self):
        first = self.build()
        self.assertIsNone(self.bc.problem(self.root))
        for path in (self.root / self.bc.FOLDER).rglob('*'):
            self.assertEqual(os.geteuid(), path.stat().st_uid)
            self.assertIn(stat.S_IMODE(path.stat().st_mode), (0o700,) if path.is_dir() else (0o400, 0o444))
        self.assertEqual(0o700, stat.S_IMODE((self.root / self.bc.FOLDER).stat().st_mode))
        (self.root / 'sample.py').write_text('VALUE = 43\n')
        self.assertIn('source', self.bc.problem(self.root))
        self.assertNotEqual(first, self.build())
        self.assertIsNone(self.bc.problem(self.root))
        self.bc.remove(self.root)
        self.assertFalse((self.root / self.bc.FOLDER).exists())
        self.assertIn('missing', self.bc.problem(self.root))

    @requirements('S13H-1', 'S13H-3', 'S13H-4', why_not_scenario=REASON)
    def test_rejects_every_untrusted_artifact(self):
        mutations = ('tamper', 'missing', 'foreign', 'directory_mode', 'file_mode', 'owner', 'file_owner',
                     'directory_symlink', 'file_symlink', 'manifest', 'interpreter', 'source', 'unbound')
        for kind in mutations:
            with self.subTest(kind=kind):
                self.build()
                folder = self.bc.folder(self.root)
                cache = next(folder.glob('*.pyc'))
                if kind == 'tamper':
                    cache.chmod(0o600)
                    cache.write_bytes(b'planted executable') 
                    cache.chmod(0o400)
                elif kind == 'missing':
                    cache.unlink()
                elif kind == 'foreign':
                    (folder / 'foreign.pyc').write_bytes(b'foreign')
                elif kind == 'directory_mode':
                    folder.chmod(0o777)
                elif kind == 'file_mode':
                    cache.chmod(0o666)
                elif kind == 'directory_symlink':
                    folder.rename(self.root / 'elsewhere')
                    folder.symlink_to(self.root / 'elsewhere', target_is_directory=True)
                elif kind == 'file_symlink':
                    cache.rename(self.root / 'elsewhere.pyc')
                    cache.symlink_to(self.root / 'elsewhere.pyc')
                elif kind == 'manifest':
                    manifest = folder / 'manifest.json'
                    manifest.chmod(0o600)
                    manifest.write_text('{}')
                    manifest.chmod(0o400)
                elif kind == 'interpreter':
                    with mock.patch.object(self.bc, '_identity', return_value={'foreign': True}):
                        self.assertIsNotNone(self.bc.problem(self.root))
                    continue
                elif kind == 'source':
                    (self.root / 'sample.py').write_text('VALUE = 99\n')
                elif kind == 'unbound':
                    (self.root / 'install-manifest.json').write_text('{}')
                if kind in ('owner', 'file_owner'):
                    inode = cache.stat().st_ino if kind == 'file_owner' else folder.stat().st_ino
                    with mock.patch.object(self.bc, '_owner', side_effect=lambda info: os.geteuid()+1 if info.st_ino == inode else info.st_uid):
                        self.assertIn('owner', self.bc.problem(self.root))
                else:
                    self.assertIsNotNone(self.bc.problem(self.root))
                self.bc.remove(self.root)
                for extra in ('elsewhere', 'elsewhere.pyc'):
                    path = self.root / extra
                    if path.is_dir():
                        shutil.rmtree(path)
                    elif path.exists():
                        path.unlink()

    @requirements('S13H-3', why_not_scenario=REASON)
    def test_project_writable_and_symlinked_ancestors_never_activate(self):
        self.build()
        with mock.patch.object(self.bc, '_location_problem', wraps=self.bc._production_location_problem):
            self.assertIn('location', self.bc.problem(self.root))

    @requirements('S13H-2', 'S13H-3', why_not_scenario=REASON)
    def test_real_interpreter_uses_verified_bytes_and_never_compiles_or_writes(self):
        self.build()
        program = '''
import importlib.util, sys, pathlib
root = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location('bc', sys.argv[2])
bc = importlib.util.module_from_spec(spec); spec.loader.exec_module(bc)
bc._location_problem = lambda root: None
assert bc.activate(root) is None
sys.path.insert(0, str(root))
def guard(event, args):
    if event == 'compile' and args[1] == str(root / 'sample.py'):
        raise AssertionError('per-start recompilation')
sys.addaudithook(guard)
import sample
assert sample.VALUE == 42
assert sys.dont_write_bytecode
'''
        before = {str(p): (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob('*') if p.is_file()}
        done = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                               '-c', program, str(self.root), str(ORCHESTRATION_ROOT / 'bytecode_runtime.py')],
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(before, {str(p): (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob('*') if p.is_file()})

    @requirements('S13H-2', 'S13H-3', why_not_scenario=REASON)
    def test_planted_matching_name_cache_is_ignored_and_deferred_source_is_rechecked(self):
        self.build()
        program = '''
import importlib.util, sys, pathlib, py_compile
root = pathlib.Path(sys.argv[1]); marker = root / 'ran'
source = root / 'sample.py'; original = source.read_bytes(); info = source.stat()
source.write_text("raise RuntimeError('PLANTED')\\n")
py_compile.compile(str(source), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
source.write_bytes(original)
spec = importlib.util.spec_from_file_location('bc', sys.argv[2]); bc = importlib.util.module_from_spec(spec); spec.loader.exec_module(bc)
bc._location_problem = lambda root: None
assert bc.activate(root) is None
# Replacing cache bytes after validation cannot replace bytes held by the loader.
cache = next(bc.folder(root).glob('*.pyc')); cache.chmod(0o600); cache.write_bytes(b'PLANTED')
# A source change after validation must be compiled from current source, not stale cached code.
source.write_text('VALUE = 77\\n')
sys.path.insert(0, str(root)); import sample; assert sample.VALUE == 77
'''
        done = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', program, str(self.root),
                               str(ORCHESTRATION_ROOT / 'bytecode_runtime.py')], capture_output=True, text=True, timeout=15)
        self.assertEqual(0, done.returncode, done.stderr)

    @requirements('S13H-1', 'S13H-4', why_not_scenario=REASON)
    def test_installer_binds_bytecode_manifest(self):
        from tests.test_installer import installer
        orchestration = self.root / '.codex/orchestration'
        orchestration.mkdir(parents=True)
        (orchestration / 'sample.py').write_text('VALUE = 1\n')
        installer._write_manifest(self.root, {".codex/orchestration/sample.py": orchestration / "sample.py"})
        record = json.loads((orchestration / 'install-manifest.json').read_text())
        raw = (self.bc.folder(orchestration) / 'manifest.json').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), record['bytecode_digest'])

    @requirements('S13H-2', 'S13H-4', why_not_scenario=REASON)
    def test_all_interpreter_entries_bootstrap_before_nonbootstrap_imports(self):
        for name in ('cli.py', 'project_host.py', 'collector_host.py', 'learning_hook.py',
                     'codex_agents/process_tree.py'):
            with self.subTest(entry=name):
                text = (ORCHESTRATION_ROOT / name).read_text()
                self.assertIn("_bc_namespace['activate']", text)
                self.assertLess(text.index("_bc_namespace['activate']"), text.index('import argparse')
                                if 'import argparse' in text else text.index('import contextlib')
                                if 'import contextlib' in text else text.index('import json'))

    @requirements('S13H-1', 'S13H-4', why_not_scenario=REASON)
    def test_both_manifest_readers_accept_only_a_valid_optional_bytecode_digest(self):
        from codex_agents import host_commands, learning_engine
        from codex_agents.contracts import ContractError
        record = {'format': 1, 'version': '1.0.0', 'files': {'.codex/orchestration/cli.py': '0' * 64},
                  'bytecode_digest': 'a' * 64}
        (self.root / '.codex/orchestration').mkdir(parents=True)
        path = self.root / '.codex/orchestration/install-manifest.json'
        for value in ('a' * 64, '', 'z' * 64, None, 42):
            record['bytecode_digest'] = value
            raw = json.dumps(record).encode()
            path.write_bytes(raw)
            if value == 'a' * 64:
                self.assertEqual(record['files'], host_commands._manifest_files(raw))
                with mock.patch.object(learning_engine, '_read_package_bytes', return_value=b''), \
                     mock.patch.object(learning_engine.hashlib, 'sha256') as digest:
                    digest.return_value.hexdigest.return_value = '0' * 64
                    self.assertEqual(['.codex/orchestration/cli.py'], learning_engine._installed_managed_files(self.root)[0])
            else:
                with self.assertRaises(host_commands.HostCommandError):
                    host_commands._manifest_files(raw)
                with self.assertRaises(ContractError):
                    learning_engine._installed_managed_files(self.root)

    @requirements('S13H-2', why_not_scenario=REASON)
    def test_auxiliary_interpreters_use_source_only_bootstrap_flags(self):
        from codex_agents import container_runtime, signature_execution
        expected = ('-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null')
        self.assertEqual(expected, container_runtime.GUARD_FLAGS)
        self.assertEqual(expected, signature_execution.PYTHON_ISOLATION_FLAGS)

    @requirements('S13H-1', 'S13H-3', 'S13H-4', why_not_scenario=REASON)
    def test_product_install_verify_update_and_uninstall_cache(self):
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        trust_hook_python(self)
        fixture = InstallerTests()
        target = fixture.target(self.tmp.name)
        inputs = fixture.project_inputs(self.tmp.name)
        installed = installer.install(target, apply=True, **inputs)
        self.assertTrue(installed['package_ready'], installed['package_errors'])
        runtime = target / '.codex/orchestration'
        record = json.loads((runtime / 'install-manifest.json').read_bytes())
        cache = self.bc.folder(runtime)
        self.assertTrue(cache.is_dir())
        planted = next(cache.glob('*.pyc'))
        planted.chmod(0o600)
        planted.write_bytes(b'PLANTED')
        planted.chmod(0o400)
        report = installer.verify(target)
        self.assertFalse(report['package_ready'])
        self.assertTrue(any('bytecode' in reason for reason in report['package_errors']), report)
        # S13H-U1: immutable published artifacts cannot be silently repaired in place.
        with self.assertRaisesRegex(installer.InstallError, 'bytecode'):
            installer.install(target, apply=True, update=True, **inputs)
        self.assertEqual(b'PLANTED', planted.read_bytes())
        self.bc.remove(runtime)  # Explicit removal permits fresh preparation at the same digest.
        updated = installer.install(target, apply=True, update=True, **inputs)
        self.assertTrue(updated['package_ready'], updated['package_errors'])
        self.assertIsNone(self.bc.problem(runtime))
        self.assertEqual(record['bytecode_digest'], json.loads((runtime / 'install-manifest.json').read_bytes())['bytecode_digest'])
        installer.remove(target, apply=True)
        self.assertFalse(cache.exists())

    @requirements('S13H-2', 'S13H-3', why_not_scenario=REASON)
    def test_executable_install_cache_tamper_is_ignored_before_import(self):
        self.build()
        program = '''
import importlib.util, pathlib, sys, marshal
root=pathlib.Path(sys.argv[1]); source=root/'sample.py'
spec=importlib.util.spec_from_file_location('bc',sys.argv[2]); bc=importlib.util.module_from_spec(spec); spec.loader.exec_module(bc)
cache=next(bc.folder(root).glob('*.pyc'))
original=cache.read_bytes()
# Matching source hash/header but executable foreign payload, not a malformed pyc.
cache.chmod(0o600)
cache.write_bytes(original[:16]+marshal.dumps(compile("raise RuntimeError('PLANTED')",str(source),'exec')))
cache.chmod(0o400)
bc._location_problem=lambda root:None
assert 'ignored' in bc.activate(root)
sys.path.insert(0,str(root)); import sample; assert sample.VALUE==42
'''
        done = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                               '-c', program, str(self.root), str(ORCHESTRATION_ROOT / 'bytecode_runtime.py')],
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(0, done.returncode, done.stderr)

    @requirements('S13H-3', 'S13H-4', why_not_scenario=REASON)
    def test_launch_verifies_source_and_leaves_invalid_bytecode_to_source_fallback(self):
        from codex_agents import host_commands
        copy = self.root / 'copy'
        with mock.patch.object(host_commands, 'project_cli', return_value=(self.root, self.root / 'cli.py')), \
             mock.patch.object(host_commands, '_copy_root', return_value=copy), \
             mock.patch.object(host_commands, 'runtime_copy_problem', return_value=None) as verify:
            self.assertIsNone(host_commands.launch_target_problem(copy, self.root))
            verify.assert_called_once_with(copy, self.root, check_bytecode=False)

    @requirements('S13H-1', 'S13H-2', why_not_scenario=REASON)
    def test_actual_host_collector_cli_startups_never_recompile_runtime_imports(self):
        root = self.root / 'fixture/.codex/orchestration'
        shutil.copytree(ORCHESTRATION_ROOT, root, ignore=shutil.ignore_patterns('__pycache__', self.bc.FOLDER, 'install-manifest.json'))
        digest = self.bc.build(root, include_stdlib=False)
        (root / 'install-manifest.json').write_text(json.dumps({'version': '0.0.0', 'bytecode_digest': digest}))
        program = '''
import contextlib, io, pathlib, runpy, sys
root=pathlib.Path(sys.argv[1]); entry=sys.argv[2]; use_cache=sys.argv[3]=='after'
if use_cache:
    path=root/'bytecode_runtime.py'; ns={'__name__':'bc'}
    exec(compile(path.read_bytes(),str(path),'exec'),ns)
    ns['_location_problem']=lambda root:None
    assert ns['activate'](root) is None
sys.path.append(str(root)); sys.argv=[str(root/entry),'--help']
def guard(event,args):
    if (event=='compile' and isinstance(args[1],str) and args[1].startswith(str(root/'codex_agents'))):
        raise AssertionError('per-start runtime import compilation: '+args[1])
sys.addaudithook(guard)
with contextlib.redirect_stdout(io.StringIO()):
    ns=runpy.run_path(str(root/entry),run_name='s13h_start')
    try: ns['main']()
    except SystemExit as error: assert error.code==0
'''
        for entry in ('project_host.py', 'collector_host.py', 'cli.py'):
            for mode in ('before', 'after'):
                with self.subTest(entry=entry, mode=mode):
                    done = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                                           '-c', program, str(root), entry, mode], capture_output=True, text=True, timeout=15)
                    if mode == 'before':
                        self.assertNotEqual(0, done.returncode)
                        self.assertIn('per-start runtime import compilation:', done.stderr)
                    else:
                        self.assertEqual(0, done.returncode, done.stderr)

    @requirements('S13H-1', why_not_scenario=REASON)
    def test_install_cache_is_local_even_without_gitignore(self):
        path = Path(__file__).resolve().parents[3] / 'scripts/install.py'
        spec = importlib.util.spec_from_file_location('s13h_umbrella', path)
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        self.assertTrue(installer._local_only('.codex/orchestration/.cocolo-bytecode/manifest.json'))
        self.assertTrue(installer._local_only('.codex/orchestration/.cocolo-bytecode/a.pyc'))
        self.assertFalse(installer._local_only('.codex/orchestration/bytecode_runtime.py'))
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        cache = self.root / '.codex/orchestration/.cocolo-bytecode'
        cache.mkdir(parents=True)
        (cache / 'manifest.json').write_text('{}')
        (self.root / '.codex/orchestration/source.py').write_text('pass\n')
        self.assertEqual(['.codex/orchestration/source.py'], installer.project_changes(self.root, ['.codex']))

    @requirements('S13H-3', why_not_scenario=REASON)
    def test_project_cannot_supply_its_own_bytecode_trust_policy(self):
        self.build()
        policy = self.root / 'codex_agents/host_paths.py'
        policy.parent.mkdir()
        marker = self.root / 'policy-executed'
        policy.write_text('from pathlib import Path\nPath(' + repr(str(marker)) + ').write_text("ran")\n'
                          'def temp_roots(): return []\n'
                          'def trusted_location_problem(*args): return None\n'
                          'def install_location_problem(*args): return None\n')
        with mock.patch.object(self.bc, '_location_problem', wraps=self.bc._production_location_problem):
            self.assertIn('location', self.bc.problem(self.root) or '')
        self.assertFalse(marker.exists(), 'a project-controlled trust policy executed before location validation')
