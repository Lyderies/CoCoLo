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

    def _process(self, run):
        """A new module instance is a new process: its own memo, the same run folder variable."""
        spec = importlib.util.spec_from_file_location('s13h_bytecode_p', ORCHESTRATION_ROOT / 'bytecode_runtime.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module._scratch_base = lambda: self.root.parent  # S13H-S9 LOW-1: the run folder must lie in the private base
        module._location_problem = lambda root: None
        module._run_layout = lambda parts: True  # S13H-S9d: these tests use their own folder names
        return module

    @requirements('S13H-S9', why_not_scenario=REASON)
    def test_body_only_plant_in_run_folder_is_caught_by_the_final_fresh_pass(self):
        import marshal
        run = self.root.parent / (self.root.name + '-run3')
        run.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, run, ignore_errors=True)
        data = (self.root / 'sample.py').read_bytes()
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(run)}):
            good = self._process(run)._compiled_bytes(self.root / 'sample.py', data)
            (entry,) = list(run.iterdir())
            evil = good[:16] + marshal.dumps(compile('VALUE = 666\n', str(self.root / 'sample.py'), 'exec'))
            entry.chmod(0o600)
            entry.write_bytes(evil)  # correct 16-byte header, its own body
            entry.chmod(0o400)
            setup_process = self._process(run)
            digest = setup_process.build(self.root, include_stdlib=False)
            (self.root / 'install-manifest.json').write_text(json.dumps({'bytecode_digest': digest}))
            # Inside the setup run the plant is accepted: it is checked against itself (the reviewed hole).
            self.assertIsNone(setup_process.problem(self.root))
            self.assertIn(evil, [p.read_bytes() for p in self.root.rglob('*.pyc')])
            # The final pass compiles fresh, never reads the run folder, and refuses the plant.
            reason = setup_process.fresh_problem(lambda: setup_process.problem(self.root))
            self.assertIn('differs from fresh compilation', reason or '')
            self.assertEqual(str(run), os.environ['COCOLO_SETUP_COMPILED'])  # the variable is restored afterwards
        # Control: with no plant the same final pass is clean.
        shutil.rmtree(self.root / '.cocolo-bytecode')
        clean = self._process(run)
        digest = clean.build(self.root, include_stdlib=False)
        (self.root / 'install-manifest.json').write_text(json.dumps({'bytecode_digest': digest}))
        self.assertIsNone(clean.fresh_problem(lambda: clean.problem(self.root)))

    @requirements('S13H-S9', why_not_scenario=REASON)
    def test_run_folder_symlink_swap_or_outside_private_base_is_refused(self):
        outside = Path(tempfile.mkdtemp(dir=self.root.parent))
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        outside.chmod(0o700)
        inside = self.root.parent / (self.root.name + '-run4')
        inside.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, inside, ignore_errors=True)
        (inside / 'compiled-real').mkdir(mode=0o700)
        (inside / 'compiled').symlink_to(inside / 'compiled-real')  # swapped for a symlink
        module = self._process(inside)
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(inside / 'compiled')}):
            self.assertIsNone(module._run_folder())
        module = self._process(inside)
        module._scratch_base = lambda: inside  # a 0700 folder that is not under the private base
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(outside)}):
            self.assertIsNone(module._run_folder())
        module._scratch_base = lambda: None  # no private base at all (an installed runtime)
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(inside / 'compiled-real')}):
            self.assertIsNone(module._run_folder())
        module = self._process(inside)
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(inside / 'compiled-real')}):
            self.assertIsNotNone(module._run_folder())

    @requirements('S13H-S9', why_not_scenario=REASON)
    def test_run_folder_key_binds_the_interpreter_identity(self):
        run = self.root.parent / (self.root.name + '-run5')
        run.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, run, ignore_errors=True)
        data = (self.root / 'sample.py').read_bytes()
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(run)}):
            module = self._process(run)
            module._compiled_bytes(self.root / 'sample.py', data)
            changed = dict(module._identity(), version='3.99.0 other patch level')
            with mock.patch.object(module, '_identity', return_value=changed):
                module._compiled_bytes(self.root / 'sample.py', data)
            self.assertEqual(2, len(list(run.iterdir())))

    @requirements('S13H-S9', why_not_scenario=REASON)
    def test_one_setup_run_compiles_each_source_once_across_processes(self):
        run = self.root.parent / (self.root.name + '-run')
        run.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, run, ignore_errors=True)
        data = (self.root / 'sample.py').read_bytes()
        counts = []
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(run)}):
            first = None
            for _ in range(4):
                module = self._process(run)
                real = compile
                calls = []
                def counting(*a, **k):
                    calls.append(1)
                    return real(*a, **k)
                module.compile = counting  # module-level name shadows the builtin
                result = module._compiled_bytes(self.root / 'sample.py', data)
                counts.append(len(calls))
                first = first or result
                self.assertEqual(first, result)
        self.assertEqual([1, 0, 0, 0], counts)

    @requirements('S13H-S9', why_not_scenario=REASON)
    def test_untrusted_run_folder_entries_are_ignored_and_recompiled(self):
        run = self.root.parent / (self.root.name + '-run2')
        run.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, run, ignore_errors=True)
        data = (self.root / 'sample.py').read_bytes()
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(run)}):
            good = self._process(run)._compiled_bytes(self.root / 'sample.py', data)
            (entry,) = list(run.iterdir())
            entry.chmod(0o600)
            entry.write_bytes(b'\x00' * 16 + good[16:])  # header does not match the verified source
            entry.chmod(0o400)
            self.assertEqual(good, self._process(run)._compiled_bytes(self.root / 'sample.py', data))
            entry.chmod(0o444)  # wrong mode
            self.assertEqual(good, self._process(run)._compiled_bytes(self.root / 'sample.py', data))
        run.chmod(0o755)  # untrusted folder mode: never read
        with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(run)}):
            module = self._process(run)
            self.assertEqual(good, module._compiled_bytes(self.root / 'sample.py', data))
        run.chmod(0o700)

    @requirements('S13H-S1', 'S13H-3', why_not_scenario=REASON)
    def test_self_consistent_foreign_payload_is_not_a_fresh_compile(self):
        import marshal
        self.build()
        cache = self.bc.folder(self.root)
        key = 'r:sample.py'
        pyc = cache / (hashlib.sha256(key.encode()).hexdigest() + '.pyc')
        planted = pyc.read_bytes()[:16] + marshal.dumps(compile("raise RuntimeError('PLANTED')", str(self.root / 'sample.py'), 'exec'))
        pyc.chmod(0o600)
        pyc.write_bytes(planted)
        pyc.chmod(0o400)
        manifest = cache / self.bc.MANIFEST
        record = json.loads(manifest.read_bytes())
        record['entries'][key]['bytecode'] = hashlib.sha256(planted).hexdigest()
        raw = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
        manifest.chmod(0o600)
        manifest.write_bytes(raw)
        manifest.chmod(0o400)
        bound = hashlib.sha256(raw).hexdigest()
        (self.root / 'install-manifest.json').write_text(json.dumps({'bytecode_digest': bound}))
        sources = {key: (self.root / 'sample.py', (self.root / 'sample.py').read_bytes())}
        with self.assertRaisesRegex(ValueError, 'fresh compil'):
            self.bc.verify_artifacts(cache, sources, self.bc.runtime_digest(self.root), bound)
        self.assertIn('fresh compil', self.bc.problem(self.root))
        from tests.test_installer import installer
        descriptor = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            with self.assertRaisesRegex(ValueError, 'fresh compil'):
                installer._verify_bytecode_fd(descriptor, sources, self.bc.runtime_digest(self.root), bound)
        finally:
            os.close(descriptor)

    @requirements('S13H-S1', why_not_scenario=REASON)
    def test_fresh_compile_bytes_are_independent_of_other_compilations(self):
        program = """import importlib.util, pathlib, sys, json, hashlib
spec=importlib.util.spec_from_file_location('bc',sys.argv[1]);bc=importlib.util.module_from_spec(spec);spec.loader.exec_module(bc)
root=pathlib.Path(sys.argv[1]).parent
sources={name:(root/name,data) for name,data in bc.runtime_contents(root).items() if name.endswith('.py')}
# Keep the first code objects alive to vary CPython's shared-constant caches.
held=[compile(data,str(path),'exec',dont_inherit=True) for path,data in list(sources.values())[::int(sys.argv[2])]]
print(json.dumps({key:hashlib.sha256(bc._compiled_bytes(*value)).hexdigest() for key,value in sources.items()},sort_keys=True))
"""
        results = []
        for order in ('1', '-1'):
            done = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', program,
                                   str(ORCHESTRATION_ROOT / 'bytecode_runtime.py'), order],
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(0, done.returncode, done.stderr)
            results.append(done.stdout)
        self.assertEqual(results[0], results[1])

    @requirements('S13H-S2', why_not_scenario=REASON)
    def test_pinned_verification_never_round_trips_through_tmp(self):
        from tests.test_installer import installer
        self.build()
        cache = self.bc.folder(self.root)
        bound = hashlib.sha256((cache / self.bc.MANIFEST).read_bytes()).hexdigest()
        descriptor = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.addCleanup(os.close, descriptor)
        sources = {'r:sample.py': (self.root / 'sample.py', (self.root / 'sample.py').read_bytes())}
        with mock.patch.object(tempfile, 'TemporaryDirectory', side_effect=AssertionError('tmp reread')):
            installer._verify_bytecode_fd(descriptor, sources, self.bc.runtime_digest(self.root), bound)

    @requirements('S13H-S2', why_not_scenario=REASON)
    def test_protected_copy_read_refuses_a_runtime_file_over_the_byte_limit_and_accepts_it_restored(self):
        from codex_agents import host_commands
        from codex_agents.runtime_files import RUNTIME_FILES
        from tests.support import BUNDLE_ROOT
        with mock.patch.object(host_commands, 'MAX_RUNTIME_FILE_BYTES', 64):
            with self.assertRaisesRegex(host_commands.HostCommandError, 'too large'):
                host_commands._runtime_contents(BUNDLE_ROOT)
        self.assertEqual(set(RUNTIME_FILES), set(host_commands._runtime_contents(BUNDLE_ROOT)))

    @requirements('S13H-S2', 'S13H-3', why_not_scenario=REASON)
    def test_pinned_installer_verify_checks_every_cache_ancestor_mode(self):
        from tests.test_installer import installer
        runtime = self.root / '.codex/orchestration'
        runtime.mkdir(parents=True)
        source = runtime / 'sample.py'
        source.write_text('VALUE = 42\n')
        installer._write_manifest(self.root, {'.codex/orchestration/sample.py': source})
        record = json.loads((runtime / 'install-manifest.json').read_bytes())
        (self.root / '.git').mkdir()
        target = installer._target_root(self.root)
        self.addCleanup(target.close)
        self.assertIsNone(installer._bytecode_problem(target, record))
        for parent in (runtime / self.bc.FOLDER, self.bc.folder(runtime).parent):
            with self.subTest(parent=parent.name):
                parent.chmod(0o777)
                self.assertIn('bytecode', installer._bytecode_problem(target, record) or '')
                parent.chmod(0o700)

    @requirements('S13H-S3', why_not_scenario=REASON)
    def test_hidden_home_projects_are_never_bytecode_roots(self):
        import pwd
        home = self.root / 'home'
        for name in ('.dotfiles', '.config/project', '.codex/agent-orchestration/project/digest'):
            project = home / name
            runtime = project / '.codex/orchestration'
            runtime.mkdir(parents=True)
            (project / '.git').write_text('gitdir: /unused/worktree')
            with self.subTest(project=name), \
                 mock.patch.object(pwd, 'getpwuid', return_value=type('Account', (), {'pw_dir': str(home)})()), \
                 mock.patch.object(self.bc.os.path, 'realpath', side_effect=lambda p: str(p)):
                self.assertIn('project', self.bc._production_location_problem(runtime))

    @requirements('S13H-S3', why_not_scenario=REASON)
    def test_registered_project_cannot_acquire_clone_location_trust(self):
        import pwd
        home = self.root / 'home'
        clone = home / '.local/clone'
        runtime = clone / 'packages/codex-agents/native-package/.codex/orchestration'
        runtime.mkdir(parents=True)
        (clone / '.git').mkdir()
        pins = home / '.codex/agent-orchestration' / ('a' * 64) / '.pins'
        pins.mkdir(parents=True)
        (pins / ('b' * 64 + '.install.json')).write_text(json.dumps({'project_root': str(clone)}))
        with mock.patch.object(pwd, 'getpwuid', return_value=type('Account', (), {'pw_dir': str(home)})()):
            self.assertIn('project', self.bc._production_location_problem(runtime))

    @requirements('S13H-S3', why_not_scenario=REASON)
    def test_hidden_project_with_clone_shaped_subfolders_is_not_a_trusted_clone(self):
        import pwd
        home = self.root / 'home'
        project = home / '.dotfiles'
        runtime = project / 'packages/codex-agents/native-package/.codex/orchestration'
        runtime.mkdir(parents=True)
        (project / '.git').mkdir()
        with mock.patch.object(pwd, 'getpwuid', return_value=type('Account', (), {'pw_dir': str(home)})()):
            self.assertIn('project', self.bc._production_location_problem(runtime))

    @requirements('S13H-S5', why_not_scenario=REASON)
    def test_start_location_check_never_probes_tmp(self):
        import pwd
        home = self.root / 'home'
        runtime = home / '.codex/agent-orchestration' / ('a' * 64) / ('b' * 64) / '.codex/orchestration'
        runtime.mkdir(parents=True)
        with mock.patch.object(pwd, 'getpwuid', return_value=type('Account', (), {'pw_dir': str(home)})()), \
             mock.patch.object(self.bc.os.path, 'realpath', side_effect=lambda p: str(p)), \
             mock.patch.object(tempfile, 'gettempdir', side_effect=AssertionError('tmp probe')):
            self.bc._production_location_problem(runtime)
            from codex_agents import host_paths
            host_paths.temp_roots()

    @requirements('S13H-S3', 'S13H-S5', why_not_scenario=REASON)
    def test_real_protected_container_shape_is_accepted_without_tmp_probe(self):
        import pwd
        from types import SimpleNamespace
        home = Path('/Users') / 'example-owner'
        runtime = home / '.codex/agent-orchestration' / ('a' * 12) / ('b' * 64) / '.codex/orchestration'
        safe = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=os.geteuid(), st_gid=80)
        with mock.patch.object(pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=str(home))), \
             mock.patch.object(os, 'lstat', return_value=safe), \
             mock.patch.object(os.path, 'lexists', return_value=False), \
             mock.patch.object(Path, 'glob', return_value=iter(())), \
             mock.patch.object(tempfile, 'gettempdir', side_effect=AssertionError('tmp probe')):
            self.assertIsNone(self.bc._production_location_problem(runtime))

    @requirements('S13H-S7', why_not_scenario=REASON)
    def test_unrelated_corrupt_records_leave_own_verified_bytecode_active_at_constant_cost(self):
        import pwd
        from types import SimpleNamespace
        home = self.root / 'home'
        project = home / 'project'
        project.mkdir(parents=True)
        container = home / '.codex/agent-orchestration'
        project_key = hashlib.sha256(str(project).encode()).hexdigest()[:12]
        runtime = container / project_key / ('b' * 64) / '.codex/orchestration'
        runtime.mkdir(parents=True)
        (runtime / 'sample.py').write_text('VALUE = 42\n')
        digest = self.bc.runtime_digest(runtime)
        final = runtime.parents[2] / digest / '.codex/orchestration'
        runtime.parents[1].rename(final.parents[1])
        runtime = final
        binding = {'format': 2, 'project_root': str(project), 'runtime_digest': digest,
                   'version': '0.0.0', 'clone_root': str(home / '.local/clone')}
        (runtime / 'runtime-binding.json').write_text(json.dumps(binding))
        bound = self.bc.build(runtime, include_stdlib=False)
        (runtime / 'install-manifest.json').write_text(json.dumps({'bytecode_digest': bound}))
        pin = self.bc.install_record_path(runtime)
        pin.parent.mkdir(mode=0o700)
        pin.write_text(json.dumps(dict(binding, bytecode_digest=bound)))
        safe = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=os.geteuid(), st_gid=80)
        identity = self.bc._identity()
        real_lstat = os.lstat
        counts = []
        glob_counts = []
        with mock.patch.object(self.bc, '_identity', return_value=identity), \
             mock.patch.object(pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=str(home))), \
             mock.patch.object(os, 'lstat', side_effect=lambda path, *a, **kw: safe if Path(path) in home.parents else real_lstat(path, *a, **kw)), \
             mock.patch.object(self.bc.os.path, 'realpath', side_effect=lambda p: '/unrelated-temp' if str(p) in ('/tmp', '/var/tmp') else str(p)), \
             mock.patch.object(os.environ, 'get', return_value=''), \
             mock.patch.object(sys, 'platform', 'linux'):
            for count in (0, 1, 128):
                for index in range(count):
                    other = container / (f'{index:012x}') / '.pins'
                    other.mkdir(parents=True, exist_ok=True)
                    (other / ('c' * 64 + '.install.json')).write_text('{invalid')
                    binding_path = other.parent / ('d' * 64) / '.codex/orchestration/runtime-binding.json'
                    binding_path.parent.mkdir(parents=True, exist_ok=True)
                    binding_path.write_text('{invalid')
                with self.subTest(projects=count), \
                     mock.patch.object(self.bc, '_source_bytes', wraps=self.bc._source_bytes) as reads:
                    with mock.patch.object(Path, 'glob', autospec=True, side_effect=Path.glob) as globs:
                        self.assertIsNone(self.bc._production_location_problem(runtime))
                        glob_counts.append(globs.call_count)
                    verified = self.bc._load(runtime, check_location=False)
                    self.assertIn(str(runtime / 'sample.py'), verified)
                    counts.append(reads.call_count)
                    self.assertTrue(all(Path(call.args[0]).is_relative_to(runtime) for call in reads.call_args_list))
        self.assertEqual([0, 0, 0], glob_counts)
        self.assertEqual([counts[0]] * 3, counts)

    @requirements('S13H-S7', 'S13H-S3', why_not_scenario=REASON)
    def test_clone_reads_only_the_explicit_projects_own_interpreter_pin(self):
        import pwd
        from types import SimpleNamespace
        home = self.root / 'home'
        clone = home / '.local/clone'
        runtime = clone / 'packages/codex-agents/native-package/.codex/orchestration'
        runtime.mkdir(parents=True)
        (clone / '.git').mkdir()
        (runtime / 'sample.py').write_text('VALUE = 42\n')
        project = home / 'project'
        project.mkdir()
        digest = self.bc.runtime_digest(runtime)
        project_key = hashlib.sha256(str(project).encode()).hexdigest()[:12]
        container = home / '.codex/agent-orchestration'
        pin = container / project_key / '.pins' / (digest + '.' + self.bc.interpreter_key() + '.install.json')
        pin.parent.mkdir(parents=True, mode=0o700)
        pin.write_text(json.dumps({'project_root': str(project), 'runtime_digest': digest, 'clone_root': str(clone)}))
        other = container / ('f' * 12) / '.pins'
        other.mkdir(parents=True)
        (other / 'corrupt.install.json').write_text('{invalid')
        safe = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=os.geteuid(), st_gid=80)
        real_lstat = os.lstat
        realpath = os.path.realpath
        with mock.patch.object(pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=str(home))), \
             mock.patch.object(os, 'lstat', side_effect=lambda path, *a, **kw: safe if Path(path) in home.parents else real_lstat(path, *a, **kw)), \
             mock.patch.object(os.path, 'realpath', side_effect=lambda p: '/unrelated-temp' if str(p) in ('/tmp', '/var/tmp') else realpath(p)), \
             mock.patch.dict(os.environ, {'TMPDIR': ''}), \
             mock.patch.object(sys, 'platform', 'linux'):
            for args in (['cli.py', '--project-root', str(project)], ['cli.py', '--project-root=' + str(project)]):
                with self.subTest(args=args), mock.patch.object(sys, 'argv', args), \
                     mock.patch.object(self.bc, '_read', wraps=self.bc._read) as reads:
                    self.assertIsNone(self.bc._production_location_problem(runtime))
                    self.assertEqual([pin.parent, pin], [call.args[0] for call in reads.call_args_list])
            with mock.patch.object(sys, 'argv', ['cli.py']):
                self.assertIn('unrecorded', self.bc._production_location_problem(runtime))
            pin.write_text(json.dumps({'project_root': str(clone), 'runtime_digest': digest, 'clone_root': str(clone)}))
            with mock.patch.object(sys, 'argv', ['cli.py', '--project-root', str(project)]):
                self.assertIsNotNone(self.bc._production_location_problem(runtime))

    @requirements('S13H-S8', why_not_scenario=REASON)
    def test_protected_shape_outside_real_codex_root_never_confers_trust(self):
        import pwd
        from types import SimpleNamespace
        home = Path('/Users') / 'example-owner'
        safe = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=os.geteuid(), st_gid=80)
        for parent in (home / '.local', Path('/usr/local')):
            runtime = parent / 'agent-orchestration' / ('a' * 12) / ('b' * 64) / '.codex/orchestration'
            with self.subTest(parent=parent), \
                 mock.patch.object(pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=str(home))), \
                 mock.patch.object(os, 'lstat', return_value=safe), \
                 mock.patch.object(os.path, 'lexists', return_value=False), \
                 mock.patch.object(Path, 'glob', return_value=iter(())):
                self.assertIsNotNone(self.bc._production_location_problem(runtime))

    @requirements('S13H-S5', why_not_scenario=REASON)
    def test_darwin_temp_root_uses_confstr_without_getconf_or_probe(self):
        from codex_agents import host_paths
        with mock.patch.object(sys, 'platform', 'darwin'), \
             mock.patch.object(os, 'confstr', return_value='/private/var/folders/s13h-user-temp') as confstr, \
             mock.patch.object(tempfile, 'gettempdir', side_effect=AssertionError('tmp probe')):
            self.assertIn(Path('/private/var/folders/s13h-user-temp'), host_paths.temp_roots())
            confstr.assert_called_once_with(65537)

    @requirements('S13H-S5', why_not_scenario=REASON)
    def test_start_helpers_never_probe_tmp_even_without_tmpdir(self):
        from codex_agents import git_plumbing, session_guard
        from tests.test_session_guard import SessionFiles, THREAD
        path = SessionFiles(self.root).write(self.root)
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, descriptor)
        environment = dict(os.environ)
        environment.pop('TMPDIR', None)
        with mock.patch.dict(os.environ, environment, clear=True), \
             mock.patch.object(tempfile, 'gettempdir', side_effect=AssertionError('tmp probe')):
            with self.subTest(helper='git'), \
                 mock.patch.object(git_plumbing, '_trusted_git_candidates', return_value=((), ())), \
                 mock.patch.object(git_plumbing, '_pin_is_current', return_value=True):
                self.assertIsNone(git_plumbing.git_executable())
            with self.subTest(helper='session'):
                record = session_guard._read_session(descriptor, path.name, THREAD, '2026-11-01')
                self.assertEqual(THREAD, record.thread_id)

    @requirements('S13H-S5', 'S13d-2', why_not_scenario=REASON)
    def test_git_pin_follows_a_tmpdir_change_without_a_tmp_probe(self):
        # The pin's key holds what temp_roots() depends on (process, TMPDIR), not temp_roots() itself:
        # a moved TMPDIR still re-resolves with the new root excluded, and a stable one costs one lookup.
        from codex_agents import git_plumbing
        git_plumbing._trusted_git_candidates.cache_clear()
        self.addCleanup(git_plumbing._trusted_git_candidates.cache_clear)
        first, second = self.root / 'tmp-a', self.root / 'tmp-b'
        first.mkdir()
        second.mkdir()
        tool = str(second / 'git')

        def problem(path, roots):  # only the TMPDIR-derived root decides here (/tmp holds both folders)
            return 'temporary' if Path(os.environ['TMPDIR']) in {Path(root) for root in roots} \
                and git_plumbing.within(path, Path(os.environ['TMPDIR'])) else None

        with mock.patch.object(git_plumbing, 'git_candidates', return_value=(tool,)), \
             mock.patch.object(git_plumbing, '_observe', side_effect=lambda candidate: (candidate, ('id',))), \
             mock.patch.object(git_plumbing.os, 'stat', return_value=os.stat(sys.executable)), \
             mock.patch.object(git_plumbing.os, 'access', return_value=True), \
             mock.patch.object(git_plumbing.sys, 'platform', 'linux'), \
             mock.patch.object(git_plumbing, 'executable_location_problem', side_effect=problem), \
             mock.patch.object(tempfile, 'gettempdir', side_effect=AssertionError('tmp probe')):
            with mock.patch.dict(os.environ, {'TMPDIR': str(first)}):
                self.assertEqual([tool, tool], [git_plumbing.git_executable() for _ in range(2)])
            with mock.patch.dict(os.environ, {'TMPDIR': str(second)}):
                self.assertIsNone(git_plumbing.git_executable())

    @requirements('S13H-S4', 'S13H-U1', why_not_scenario=REASON)
    def test_interpreter_upgrade_gets_a_new_immutable_folder_automatically(self):
        self.build()
        old = self.bc.folder(self.root)
        before = {p.name: p.read_bytes() for p in old.iterdir()}
        identity = dict(self.bc._identity(), version='upgraded Python', magic='12345678')
        with mock.patch.object(self.bc, '_identity', return_value=identity), \
             mock.patch.object(self.bc.importlib.util, 'MAGIC_NUMBER', bytes.fromhex(identity['magic'])):
            self.build()
            new = self.bc.folder(self.root)
            self.assertNotEqual(old, new)
            self.assertIsNone(self.bc.problem(self.root))
            self.assertEqual(old.parent, new.parent)
        self.assertEqual(before, {p.name: p.read_bytes() for p in old.iterdir()})
        self.build()  # Setup automatically rebinds the original interpreter on downgrade.
        self.assertIsNone(self.bc.problem(self.root))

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

    @requirements('S13H-S9', why_not_scenario=REASON)
    def test_setup_final_proof_fails_on_a_body_only_plant_and_removes_the_unproven_folder(self):
        import marshal
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        trust_hook_python(self)
        fixture = InstallerTests()
        target = fixture.target(self.tmp.name)
        inputs = fixture.project_inputs(self.tmp.name)
        run = self.root.parent / (self.root.name + '-run6')
        run.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, run, ignore_errors=True)
        runtime = target / '.codex/orchestration'
        runtime_bc = installer.bytecode_runtime
        with (mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(run)}),
              mock.patch.object(runtime_bc, '_scratch_base', return_value=self.root.parent),
              mock.patch.object(runtime_bc, '_run_layout', lambda parts: True)):  # S13H-S9d: own folder name
            installer.install(target, apply=True, **inputs)
            self.assertTrue(list(run.iterdir()), 'the setup run stored its fresh compiles')
            self.bc.remove(runtime)
            for entry in run.iterdir():  # a same-user process plants every body, headers kept correct
                data = entry.read_bytes()
                entry.chmod(0o600)
                entry.write_bytes(data[:16] + marshal.dumps(compile('PLANTED = 1\n', 'x', 'exec')))
                entry.chmod(0o400)
            runtime_bc._COMPILED.clear()
            installer.install(target, apply=True, update=True, **inputs)
            # Today's checks all pass inside the run: the planted bodies are checked against themselves.
            self.assertTrue(installer.verify(target)['package_ready'])
            with self.assertRaisesRegex(installer.InstallError, 'not proven'):
                installer.verify_bytecode(target)
            self.assertFalse(self.bc.folder(runtime).exists())
        self.assertFalse(runtime_bc._COMPILED, 'the proof leaves no memo behind')

    @requirements('S13H-S9b', why_not_scenario=REASON)
    def test_final_proof_fails_closed_on_an_unexpected_error(self):
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        trust_hook_python(self)
        fixture = InstallerTests()
        target = fixture.target(self.tmp.name)
        installer.install(target, apply=True, **fixture.project_inputs(self.tmp.name))
        runtime = target / '.codex/orchestration'
        self.assertTrue(self.bc.folder(runtime).exists())
        with mock.patch.object(installer, '_bytecode_problem', side_effect=RuntimeError('disk exploded')):
            with self.assertRaises(installer.InstallError) as caught:
                installer.verify_bytecode(target)
        message = str(caught.exception)
        self.assertIn('check failed', message)
        self.assertNotIn('Nothing unproven', message)
        self.assertFalse(self.bc.folder(runtime).exists(), 'what could not be proven is removed')

    @requirements('S13H-S9a', why_not_scenario=REASON)
    def test_final_proof_still_proves_the_release_folder_when_nothing_was_installed(self):
        import marshal
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        trust_hook_python(self)
        fixture = InstallerTests()
        target = fixture.target(self.tmp.name)  # a failed first install left no manifest in the project
        self.build()
        entry = next(self.bc.folder(self.root).glob('*.pyc'))
        good = entry.read_bytes()
        entry.chmod(0o600)
        entry.write_bytes(good[:16] + marshal.dumps(compile('VALUE = 666\n', str(self.root / 'sample.py'), 'exec')))
        entry.chmod(0o400)
        with (mock.patch.object(installer, 'ORCHESTRATION_ROOT', self.root),
              mock.patch.object(installer.bytecode_runtime, '_location_problem', return_value=None)):
            with self.assertRaisesRegex(installer.InstallError, 'release'):
                installer.verify_bytecode(target)
        self.assertFalse(self.bc.folder(self.root).exists(), 'the unproven release folder is removed')

    @requirements('S13H-S9c', why_not_scenario=REASON)
    def test_scratch_base_executes_attest_only_from_the_clone_layout(self):
        marker = self.root / 'attest-ran'
        stub = ('import pathlib\npathlib.Path(%r).write_text("ran")\ndef scratch_base():\n    return %r\n'
                % (str(marker), str(self.root / 'base')))

        def module_at(top, parts):
            folder = top.joinpath(*parts)
            folder.mkdir(parents=True)
            (top / 'scripts').mkdir()
            (top / 'scripts/attest.py').write_text(stub)
            shutil.copy(ORCHESTRATION_ROOT / 'bytecode_runtime.py', folder / 'bytecode_runtime.py')
            spec = importlib.util.spec_from_file_location('s13h_layout', folder / 'bytecode_runtime.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        # An installed runtime or protected copy: five levels up is just some folder.
        installed = module_at(self.root / 'a', ['b', 'c', 'p', '.codex', 'orchestration'])
        self.assertIsNone(installed._scratch_base())
        self.assertFalse(marker.exists(), 'attest.py outside a clone layout must never be executed')
        clone = module_at(self.root / 'clone', ['packages', 'codex-agents', 'native-package', '.codex', 'orchestration'])
        self.assertEqual(self.root / 'base', clone._scratch_base())
        self.assertTrue(marker.exists())

    @requirements('S13H-S9d', why_not_scenario=REASON)
    def test_run_folder_must_have_exactly_the_setup_layout(self):
        spec = importlib.util.spec_from_file_location('s13h_layout_run', ORCHESTRATION_ROOT / 'bytecode_runtime.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        base = self.root / 'private'
        base.mkdir(mode=0o700)
        module._scratch_base = lambda: base

        def folder(*parts):
            path = base.joinpath(*parts)
            path.mkdir(parents=True, mode=0o700, exist_ok=True)
            for ancestor in [path, *path.parents]:
                if ancestor == base:
                    break
                ancestor.chmod(0o700)
            return path

        def opened(path):
            module._RUN.clear()
            with mock.patch.dict(os.environ, {'COCOLO_SETUP_COMPILED': str(path)}):
                return module._run_folder()
        self.assertIsNotNone(opened(folder('agent-orchestration-owner', 'setup-0123456789ab', 'compiled')))
        for wrong in (('other', 'setup-0123456789ab', 'compiled'),
                      ('agent-orchestration-owner', 'work-0123456789ab', 'compiled'),
                      ('agent-orchestration-owner', 'setup-xyz', 'compiled'),
                      ('agent-orchestration-owner', 'setup-0123456789ab', 'compiled-real'),
                      ('agent-orchestration-owner', 'setup-0123456789ab', 'compiled', 'deeper'),
                      ('compiled',)):
            self.assertIsNone(opened(folder(*wrong)), wrong)
        loose = folder('agent-orchestration-owner', 'setup-aaaaaaaaaaaa', 'compiled')
        loose.parent.chmod(0o770)  # an intermediate folder others can write
        self.assertIsNone(opened(loose))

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

    # S13H-S9 round 8 -------------------------------------------------------------------------------------------------

    ACTIVATE_COUNTING = '''
import importlib.util, json, os, pathlib, sys, types
root, module_file, home, argv = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
spec = importlib.util.spec_from_file_location('bc', module_file); bc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bc)
bc._location_problem = lambda root: None
bc._account_home = lambda: pathlib.Path(home)
sys.argv = ['entry.py', *argv]
real, loads = bc.marshal, []
bc.marshal = types.SimpleNamespace(loads=lambda data: (loads.append(1), real.loads(data))[1], dumps=real.dumps)
reason = bc.activate(root)
sys.path.insert(0, str(root)); import sample
assert sample.VALUE == 42
print(json.dumps({'reason': reason, 'pyc_loaded': len(loads)}))
'''

    def _activation(self, root, argv=(), home=None):
        done = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null', '-c',
                               self.ACTIVATE_COUNTING, str(root), str(ORCHESTRATION_ROOT / 'bytecode_runtime.py'),
                               str(home or self.root / 'home'), json.dumps(list(argv))],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def _protected_copy(self):
        """A protected-launch-copy-shaped runtime (container/<12 hex>/<64 hex>/.codex/orchestration) with a verified
        cache and its external install record, so activation loads its pyc unless something forbids it."""
        project = self.root / 'acct/agent-orchestration' / ('a' * 12)
        root = project / ('b' * 64) / '.codex/orchestration'
        root.mkdir(parents=True)
        (root / 'sample.py').write_text('VALUE = 42\n')
        bound = self.bc.build(root, include_stdlib=False)
        pins = project / '.pins'
        pins.mkdir(mode=0o700)
        record = self.bc.install_record_path(root)
        record.write_text(json.dumps({'runtime_digest': self.bc.runtime_digest(root), 'bytecode_digest': bound}))
        record.chmod(0o600)
        return root, pins

    @requirements('S13H-S9e', why_not_scenario=REASON)
    def test_unproven_record_makes_a_protected_copy_and_the_clone_run_from_source(self):
        root, pins = self._protected_copy()
        self.assertEqual({'reason': None, 'pyc_loaded': 1}, self._activation(root), 'control: the verified pyc loads')
        (pins / 'bytecode-unproven.json').write_text('{}')
        (pins / 'bytecode-unproven.json').chmod(0o600)
        found = self._activation(root)
        self.assertEqual(0, found['pyc_loaded'], 'an unproven record: no persisted bytecode is loaded')
        self.assertIn('setup.sh --update', found['reason'] or '')
        # This clone's CLI run for a project (--project-root) obeys that project's record in the account home.
        clone = self.root / 'clone/packages/codex-agents/native-package/.codex/orchestration'
        clone.mkdir(parents=True)
        (clone / 'sample.py').write_text('VALUE = 42\n')
        digest = self.bc.build(clone, include_stdlib=False)
        (clone / 'install-manifest.json').write_text(json.dumps({'bytecode_digest': digest}))
        project = self.root / 'project'
        project.mkdir()
        home = self.root / 'home'
        home.mkdir()
        argv = ('learning-status', '--project-root', str(project))
        self.assertEqual({'reason': None, 'pyc_loaded': 1}, self._activation(clone, argv, home))
        with mock.patch.object(self.bc, '_account_home', return_value=home):
            self.bc.mark_unproven(project, home)
        found = self._activation(clone, argv, home)
        self.assertEqual(0, found['pyc_loaded'])
        self.assertIn('setup.sh --update', found['reason'] or '')
        other = self.root / 'other'
        other.mkdir()
        self.assertEqual(1, self._activation(clone, ('learning-status', '--project-root', str(other)), home)['pyc_loaded'],
                         'another project without a record is unaffected')

    @requirements('S13H-S9e', why_not_scenario=REASON)
    def test_unproven_record_is_private_atomic_and_needs_the_account_home(self):
        home = self.root / 'home'
        home.mkdir()
        project = self.root / 'project'
        project.mkdir()
        expected = (home / '.codex/agent-orchestration'
                    / hashlib.sha256(str(project).encode()).hexdigest()[:12] / '.pins/bytecode-unproven.json')
        with mock.patch.object(self.bc, '_account_home', return_value=home):
            with mock.patch.dict(os.environ, {'HOME': str(self.root / 'elsewhere')}):
                self.assertIsNone(self.bc.record_home(), 'a HOME that is not the account home writes no record')
            with mock.patch.dict(os.environ, {'HOME': str(home)}):
                self.assertEqual(home, self.bc.record_home())
            self.assertEqual(expected, self.bc.unproven_marker(project))
            self.assertEqual(expected, self.bc.mark_unproven(project, home))
            self.assertEqual(0o600, stat.S_IMODE(expected.stat().st_mode))
            for folder in (expected.parent, expected.parent.parent, home / '.codex/agent-orchestration', home / '.codex'):
                self.assertEqual(0o700, stat.S_IMODE(folder.stat().st_mode), folder)
            self.assertEqual(str(project), json.loads(expected.read_text())['project_root'])
            self.assertEqual([expected.name], os.listdir(expected.parent), 'no temporary file is left')
            self.assertTrue(self.bc.unproven_recorded(project, home))
            self.bc.clear_unproven(project, home)
            self.assertFalse(os.path.lexists(expected))
            self.bc.clear_unproven(project, home)  # already gone: nothing to do
            # A symlink on the way is never followed.
            shutil.rmtree(expected.parent)
            (self.root / 'aside').mkdir(mode=0o700)
            expected.parent.symlink_to(self.root / 'aside')
            with self.assertRaises(OSError):
                self.bc.mark_unproven(project, home)
            self.assertEqual([], os.listdir(self.root / 'aside'))

    @requirements('S13H-S9e', why_not_scenario=REASON)
    def test_status_names_the_fix_while_the_record_exists(self):
        import bytecode_runtime
        from codex_agents.client_runtime import status_client
        home = self.root / 'home'
        home.mkdir()
        project = self.root / 'project'
        project.mkdir()
        with mock.patch.object(bytecode_runtime, '_account_home', return_value=home):
            self.assertIsNone(status_client(self.root / 'state', project)['bytecode'])
            bytecode_runtime.mark_unproven(project, home)
            line = status_client(self.root / 'state', project)['bytecode']
        self.assertEqual("Setup did not finish proving this project's installed bytecode, so CoCoLo runs it from "
                         f"source. Run ./setup.sh --update {project}.", line)

    @requirements('S13H-S9f', why_not_scenario=REASON)
    def test_final_proof_fails_closed_when_the_target_or_manifest_cannot_be_loaded(self):
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        trust_hook_python(self)
        fixture = InstallerTests()
        target = fixture.target(self.tmp.name)
        installer.install(target, apply=True, **fixture.project_inputs(self.tmp.name))
        runtime = target / '.codex/orchestration'
        self.assertTrue(self.bc.folder(runtime).exists())
        manifest = runtime / 'install-manifest.json'
        manifest.chmod(0o600)
        manifest.write_text('{not json')
        with self.assertRaises(installer.InstallError) as caught:
            installer.verify_bytecode(target)
        self.assertIn('check failed', str(caught.exception))
        self.assertFalse(os.path.lexists(runtime / self.bc.FOLDER), 'a manifest that cannot load: the folder goes')
        # The target root itself cannot be resolved: the release folder is still removed.
        self.build()
        with (mock.patch.object(installer, 'ORCHESTRATION_ROOT', self.root),
              mock.patch.object(installer.bytecode_runtime, '_location_problem', return_value=None),
              mock.patch.object(installer, '_target_root', side_effect=installer.InstallError('target is not stable'))):
            with self.assertRaises(installer.InstallError) as caught:
                installer.verify_bytecode(target)
        self.assertIn('check failed', str(caught.exception))
        self.assertFalse(os.path.lexists(self.root / self.bc.FOLDER), 'the release folder is removed')

    @requirements('S13H-S9f', why_not_scenario=REASON)
    def test_final_proof_removes_an_installed_folder_no_manifest_binds(self):
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        trust_hook_python(self)
        fixture = InstallerTests()
        target = fixture.target(self.tmp.name)
        installer.install(target, apply=True, **fixture.project_inputs(self.tmp.name))
        runtime = target / '.codex/orchestration'
        (runtime / 'install-manifest.json').unlink()  # a failed first install whose rollback was incomplete
        self.assertTrue(self.bc.folder(runtime).exists())
        with self.assertRaisesRegex(installer.InstallError, 'installed'):
            installer.verify_bytecode(target)
        self.assertFalse(os.path.lexists(runtime / self.bc.FOLDER), 'no manifest binds it: it is removed')
