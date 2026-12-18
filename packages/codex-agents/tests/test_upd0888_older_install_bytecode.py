"""UPD-0888: updating an install made by an earlier release passes setup's bytecode proof.

The owner's real update (2026-12-06, control project on 0.8.85, setup from 0.8.87) stopped at step 4: the installer's
`verify-bytecode` proof judged the INSTALLED 0.8.85 bytecode by the NEW release's runtime file list (0.8.87 adds
codex_agents/child_launch.py, enforce_guard.py and health_enforce.py), looked for a digest folder the old install never
used, failed with ENOENT and removed the installed folder; every later run failed the same way.

Real 0.8.85 code (`git archive 7ef0adf5`, its own installer, in its own process) makes the baseline. Each case uses
a private copy at the original absolute path and runs this build's installer entry points as setup runs them:
`prepare-bytecode` (installer main), the `verify-bytecode` proof (a real installer process) and the update.
Requirements: docs/requirements/upd0888/BRIEF.md.
"""
from __future__ import annotations

import contextlib
import io
import json
import marshal
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements
from tests.support import REPOSITORY_ROOT, TEMP_ROOT

FROM_REF = '7ef0adf5'  # 0.8.85 (cleaned history): the release the owner's control project runs
FROM_VERSION = '0.8.85'
NEW_RUNTIME_FILES = ('codex_agents/child_launch.py', 'codex_agents/enforce_guard.py', 'codex_agents/health_enforce.py')
REPO = Path(__file__).resolve().parents[3]
INSTALLER = REPOSITORY_ROOT / 'scripts' / 'install.py'
RUNTIME = '.codex/orchestration'
FOLDER = '.cocolo-bytecode'
WHY = ('Real 0.8.85 installer code makes the installed tree in its own process; this build\'s installer entry points '
       '(prepare-bytecode, the verify-bytecode proof process, update) then run against it. No service runs.')

# Run by 0.8.85's own installer, in a separate process, exactly as its install --apply writes a project.
OLD_INSTALL = r'''
import importlib.util, json, os, sys
from pathlib import Path
script, target, routing, checks, python = sys.argv[1:6]
spec = importlib.util.spec_from_file_location('installer_0885', script)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
# The same trust seam this build's installer tests use (tests.test_installer.trust_hook_python).
installer.hook_interpreter = lambda target: Path(python)
if os.path.realpath(sys.executable) == python:
    from codex_agents import validation
    original = validation.interpreter_problem
    validation.interpreter_problem = lambda interpreter, root: (
        None if str(interpreter) == python else original(interpreter, root))
report = installer.install(Path(target), apply=True, project_agent_routing=Path(routing),
                           operational_checks=Path(checks))
print(json.dumps({'version': report.get('version'), 'action': report.get('action')}))
'''


def archive(destination: Path) -> Path:
    git = '/usr/bin/git' if os.path.exists('/usr/bin/git') else 'git'
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    packed = subprocess.run([git, '-C', str(REPO), 'archive', FROM_REF, 'packages/codex-agents'],
                            capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=120)
    if packed.returncode != 0:
        raise unittest.SkipTest('0.8.85 (%s) is not in this clone (a shallow checkout)' % FROM_REF)
    destination.mkdir()
    subprocess.run(['/usr/bin/tar', '-x', '-C', str(destination)], input=packed.stdout, check=True, timeout=120)
    return destination


class OlderInstallBytecodeTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        cls.addClassCleanup(temp.cleanup)
        base = Path(os.path.realpath(temp.name))
        cls.old = archive(base / 'rel-0885')
        cls.old_installer = cls.old / 'packages/codex-agents/scripts/install.py'
        cls.root = base / 'project'
        cls.baseline = base / 'installed-0885'

    def setUp(self):
        from tests.test_installer import InstallerTests, installer, trust_hook_python
        self.installer = installer
        self.bc = installer.bytecode_runtime
        self.python = trust_hook_python(self)
        cls = type(self)
        self.addCleanup(self.discard_project)
        setup_compiled = os.environ.pop(self.bc.RUN_VARIABLE, None)
        if setup_compiled is not None:
            self.addCleanup(os.environ.__setitem__, self.bc.RUN_VARIABLE, setup_compiled)
        if not cls.baseline.is_dir():
            self.root.mkdir(mode=0o700)
            fixture = InstallerTests()
            self.target = fixture.target(str(self.root))
            self.inputs = fixture.project_inputs(str(self.root))
            self.install_0885()
            cls.baseline_inputs = self.inputs
            self.root.rename(cls.baseline)
        # Bytecode embeds the absolute source filename. Restore the entire project
        # and its inputs to the path at which the historical installer compiled it.
        shutil.copytree(cls.baseline, self.root, symlinks=True)
        self.target = self.root / 'target'
        self.inputs = cls.baseline_inputs.copy()
        self.runtime = self.target / RUNTIME

    def discard_project(self):
        # A later case uses the same filenames with a fresh in-memory compile memo
        # for those files. Entries for other projects still belong to their callers.
        prefix = str(self.root) + os.sep
        for key in list(self.bc._COMPILED):
            if key[0].startswith(prefix):
                del self.bc._COMPILED[key]
        if self.root.exists():
            shutil.rmtree(self.root)

    # Helpers ---------------------------------------------------------------------------------------------------------

    def install_0885(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith(('GIT_', 'PYTHON'))}
        env['COCOLO_SKIP_REAL_PODMAN'] = '1'
        done = subprocess.run([sys.executable, '-I', '-B', '-X', 'pycache_prefix=/dev/null', '-c', OLD_INSTALL,
                               str(self.old_installer), str(self.target), str(self.inputs['project_agent_routing']),
                               str(self.inputs['operational_checks']), str(self.python)],
                              capture_output=True, text=True, env=env, cwd=str(self.root), timeout=240)
        self.assertEqual(0, done.returncode, '0.8.85 did not install: ' + done.stderr[-3000:])
        self.assertEqual(FROM_VERSION, json.loads(done.stdout.strip().splitlines()[-1])['version'])

    def old_names(self):
        import ast
        tree = ast.parse((self.runtime / 'codex_agents/runtime_files.py').read_bytes())
        return next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                    and any(getattr(t, 'id', None) == 'RUNTIME_FILES' for t in node.targets))

    def old_folder(self) -> Path:
        """Where 0.8.85 itself put its installed bytecode: the digest of ITS runtime file list."""
        names = self.old_names()
        digest = self.bc.contents_digest({name: (self.runtime / name).read_bytes() for name in names})
        return self.runtime / FOLDER / digest / self.bc.interpreter_key()

    def prepare(self):
        """Setup's step 4 (S13H-U2): installer prepare-bytecode --apply, through the installer's own main()."""
        output = io.StringIO()
        with mock.patch.object(sys, 'argv', ['install.py', 'prepare-bytecode', '--target', str(self.target), '--apply']), \
             contextlib.redirect_stdout(output):
            code = self.installer.main()
        self.assertEqual(0, code, output.getvalue())
        return json.loads(output.getvalue())

    def proof(self):
        """Setup's S13H-S9 proof: the real installer process `verify-bytecode` (no run folder, runs from source)."""
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(('GIT_', 'PYTHON')) and key != 'COCOLO_SETUP_COMPILED'}
        done = subprocess.run([sys.executable, '-I', '-B', '-X', 'pycache_prefix=/dev/null', str(INSTALLER),
                               'verify-bytecode', '--target', str(self.target)],
                              capture_output=True, text=True, env=env, timeout=240)
        try:
            reply = json.loads(done.stdout)
        except ValueError:
            reply = {'error': done.stdout[-2000:] + done.stderr[-2000:]}
        return done.returncode, reply

    def update(self):
        return self.installer.install(self.target, apply=True, update=True, **self.inputs)

    def assertUpdated(self):
        report = self.update()
        self.assertTrue(report['package_ready'], report.get('package_errors'))
        self.assertEqual((self.installer.BUNDLE_ROOT / 'VERSION').read_text().strip(), report['version'])
        code, reply = self.proof()
        self.assertEqual((0, {'ready': True, 'verified': 'fresh compilation'}), (code, reply))
        self.assertIsNone(self.bc.problem(self.runtime, check_location=False))

    # UPD-0888-2: the owner's update, real-shaped --------------------------------------------------------------------

    @requirements('GL-STORE-12', 'UPD-0888-2')
    def test_prepared_collector_requires_the_matching_project_install(self):
        from codex_agents import host_commands, installed_helpers
        from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST

        home = self.root / 'home'
        home.mkdir(mode=0o700)
        manifest = self.runtime / 'install-manifest.json'
        with mock.patch.object(host_commands, 'account_home', lambda: home), \
                mock.patch.object(host_commands, 'temp_roots', lambda: set()), \
                mock.patch.dict(os.environ, {'HOME': str(home)}):
            os.environ.pop('CODEX_HOME', None)
            self.assertTrue(self.prepare()['ready'])
            copy = host_commands._copy_root(self.target, COLLECTOR_RUNTIME_DIGEST, None)
            entry = copy / RUNTIME / 'collector_host.py'
            self.assertTrue(entry.is_file())
            self.assertEqual(FROM_VERSION, json.loads(manifest.read_bytes())['version'])
            with self.assertRaisesRegex(ValueError, 'installed version differs'):
                with installed_helpers.protected_helper('collector_host.py', self.target):
                    self.fail('preparing the copy alone allowed collector launch')
            self.assertUpdated()
            with installed_helpers.protected_helper('collector_host.py', self.target) as selected:
                self.assertEqual(entry, Path(selected))
                self.assertEqual((self.runtime / 'collector_host.py').read_bytes(), entry.read_bytes())
            # Same version and protected copy, but the project changed after installation.
            installed = self.runtime / 'collector_host.py'
            original = installed.read_bytes()
            try:
                installed.write_bytes(original + b'\n')
                self.assertEqual(original, entry.read_bytes())
                with self.assertRaisesRegex(ValueError, "differs from the project's installed files"):
                    with installed_helpers.protected_helper('collector_host.py', self.target):
                        self.fail('matching version alone allowed collector launch')
            finally:
                installed.write_bytes(original)
            with installed_helpers.protected_helper('collector_host.py', self.target) as restored:
                self.assertEqual(entry, Path(restored))

    @requirements('UPD-0888-2')
    def test_the_installed_tree_is_0885_shaped(self):
        names = self.old_names()
        self.assertFalse(set(NEW_RUNTIME_FILES) & set(names), 'the 0.8.85 runtime list has none of the three files')
        from codex_agents.runtime_files import RUNTIME_FILES
        self.assertTrue(set(NEW_RUNTIME_FILES) <= set(RUNTIME_FILES), 'this build adds them')
        self.assertTrue(self.old_folder().is_dir(), '0.8.85 wrote its bytecode under its own runtime digest')
        self.assertIsNone(self.bc.problem(self.runtime, check_location=False), '0.8.85 bytecode verifies as itself')

    @requirements('UPD-0888-1', 'UPD-0888-2')
    def test_prepare_then_proof_then_update_passes_and_keeps_the_proven_old_folder(self):
        old = self.old_folder()
        report = self.prepare()
        self.assertTrue(report['ready'])
        code, reply = self.proof()
        self.assertEqual((0, {'ready': True, 'verified': 'fresh compilation'}), (code, reply),
                         'the 0.8.85 installed bytecode is judged by its own digest, not this build\'s list')
        self.assertTrue(old.is_dir(), 'a proven folder is never removed')
        self.assertUpdated()
        self.assertFalse(old.exists(), 'the update removes the obsolete old-version folder')

    @requirements('UPD-0888-1', 'UPD-0888-2')
    def test_the_proof_of_an_untouched_0885_install_passes(self):
        # S13H-S9e: a record left by an earlier run is proven before any other step, i.e. before prepare-bytecode.
        old = self.old_folder()
        self.assertEqual((0, {'ready': True, 'verified': 'fresh compilation'}), self.proof())
        self.assertTrue(old.is_dir())
        self.assertUpdated()

    # UPD-0888-1: no weaker check ------------------------------------------------------------------------------------

    def assertRefusedAndRemoved(self, code, reply):
        self.assertNotEqual(0, code)
        self.assertIn('installed: bytecode verification failed', reply.get('error', ''))
        self.assertIn('unproven bytecode removed', reply['error'])
        self.assertFalse((self.runtime / FOLDER).exists(), 'what could not be proven is removed')

    @requirements('UPD-0888-1')
    def test_a_planted_body_in_the_0885_folder_is_refused_and_removed(self):
        old = self.old_folder()
        cache = next(old.glob('*.pyc'))
        original = cache.read_bytes()
        cache.chmod(0o600)
        cache.write_bytes(original[:16] + marshal.dumps(compile('PLANTED = 1\n', 'x', 'exec')))
        cache.chmod(0o400)
        self.assertRefusedAndRemoved(*self.proof())
        self.assertUpdated()  # the update rebuilds; launch used source meanwhile

    @requirements('UPD-0888-1')
    def test_a_foreign_file_in_the_0885_folder_is_refused_and_removed(self):
        old = self.old_folder()
        (old / ('f' * 64 + '.pyc')).write_bytes(b'foreign')
        (old / ('f' * 64 + '.pyc')).chmod(0o400)
        self.assertRefusedAndRemoved(*self.proof())

    @requirements('UPD-0888-1')
    def test_an_unbound_0885_folder_is_refused_and_removed(self):
        manifest = self.runtime / 'install-manifest.json'
        record = json.loads(manifest.read_bytes())
        record['bytecode_digest'] = 'e' * 64  # the install manifest no longer binds that bytecode manifest
        manifest.chmod(0o600)
        manifest.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
        code, reply = self.proof()
        self.assertRefusedAndRemoved(code, reply)
        self.assertIn('bytecode manifest digest is missing or changed', reply['error'])

    @requirements('UPD-0888-1')
    def test_an_edited_installed_runtime_list_cannot_choose_another_folder(self):
        # The installed list only names the folder; every source is still compared with its bound, freshly compiled
        # bytecode, so a project that edits the list (here: drops a module) is refused, never trusted.
        path = self.runtime / 'codex_agents/runtime_files.py'
        data = path.read_bytes()
        edited = data.replace(b'    "codex_agents/workspace.py",\n', b'', 1)
        self.assertNotEqual(data, edited)
        mode = path.stat().st_mode
        path.chmod(0o600)
        path.write_bytes(edited)
        path.chmod(mode & 0o777)
        self.assertRefusedAndRemoved(*self.proof())

    @requirements('UPD-0888-1')
    def test_an_unreadable_installed_runtime_list_fails_closed(self):
        path = self.runtime / 'codex_agents/runtime_files.py'
        mode = path.stat().st_mode
        path.chmod(0o600)
        path.write_bytes(b'RUNTIME_FILES = (\n')  # not Python
        path.chmod(mode & 0o777)
        self.assertRefusedAndRemoved(*self.proof())

    # UPD-0888-3: an already removed installed folder ----------------------------------------------------------------

    @requirements('UPD-0888-3')
    def test_an_absent_installed_folder_is_nothing_to_prove_and_the_update_proceeds(self):
        shutil.rmtree(self.runtime / FOLDER)  # a previous attempt's proof removed it (launch uses source)
        self.assertEqual((0, {'ready': True, 'verified': 'fresh compilation'}), self.proof())
        self.prepare()
        self.assertEqual((0, {'ready': True, 'verified': 'fresh compilation'}), self.proof())
        self.assertUpdated()

    @requirements('UPD-0888-2', 'UPD-0888-3')
    def test_an_absent_old_digest_folder_beside_a_prepared_one_is_nothing_to_prove(self):
        # The owner's second run: the first proof removed the folder, prepare-bytecode then made this build's one.
        shutil.rmtree(self.runtime / FOLDER)
        self.prepare()
        self.assertEqual((0, {'ready': True, 'verified': 'fresh compilation'}), self.proof())
        self.assertUpdated()

    @requirements('UPD-0888-1', 'UPD-0888-3')
    def test_an_absent_bound_folder_beside_another_versions_folder_is_refused_and_removed(self):
        # Absence proves nothing when other bytecode is left: only this release's prepared candidate may stay.
        old = self.old_folder()
        shutil.move(str(old.parent), str(self.runtime / FOLDER / ('d' * 64)))
        self.assertRefusedAndRemoved(*self.proof())

    @requirements('UPD-0888-1', 'UPD-0888-3')
    def test_an_absent_bound_folder_beside_a_tampered_candidate_is_refused_and_removed(self):
        shutil.rmtree(self.runtime / FOLDER)
        self.prepare()
        cache = next((self.runtime / FOLDER).glob('*/*/*.pyc'))
        original = cache.read_bytes()
        cache.chmod(0o600)
        cache.write_bytes(original[:16] + marshal.dumps(compile('PLANTED = 1\n', 'x', 'exec')))
        cache.chmod(0o400)
        self.assertRefusedAndRemoved(*self.proof())
        self.assertUpdated()

    @requirements('UPD-0888-1', 'UPD-0888-3')
    def test_a_symlinked_installed_folder_is_still_refused(self):
        moved = self.root / 'elsewhere'
        shutil.move(str(self.runtime / FOLDER), str(moved))
        os.symlink(moved, self.runtime / FOLDER)
        code, reply = self.proof()
        self.assertNotEqual(0, code)
        self.assertIn('installed: bytecode verification failed', reply.get('error', ''))
        self.assertFalse(os.path.lexists(self.runtime / FOLDER), 'the symlink itself is removed')
        self.assertTrue(moved.is_dir(), 'never its target')

    # UPD-0888-5 (fix round 1, M1): only a missing bytecode folder or a missing bound digest folder is absent --------

    def plant_other_interpreter(self, digest_folder: Path) -> Path:
        """A copy of the real 0.8.85 bytecode with a planted body, under another interpreter's key in `digest_folder`."""
        other = digest_folder / ('0' * 64)
        shutil.copytree(self.old_folder(), other)
        cache = next(other.glob('*.pyc'))
        original = cache.read_bytes()
        cache.chmod(0o600)
        cache.write_bytes(original[:16] + marshal.dumps(compile('PLANTED = 1\n', 'x', 'exec')))
        cache.chmod(0o400)
        other.chmod(0o700)
        return other

    @requirements('UPD-0888-5')
    def test_a_missing_current_interpreter_folder_beside_a_planted_one_is_refused_and_removed(self):
        # The bound digest folder exists; only its current-interpreter child is gone. That is not absence: the
        # planted other-interpreter bytecode beneath it cannot be proven, so the proof refuses and removes it.
        old = self.old_folder()
        self.plant_other_interpreter(old.parent)
        shutil.rmtree(old)
        self.assertRefusedAndRemoved(*self.proof())
        self.assertUpdated()

    @requirements('UPD-0888-5')
    def test_a_planted_interpreter_folder_beside_the_proven_one_is_refused_and_removed(self):
        self.plant_other_interpreter(self.old_folder().parent)
        self.assertRefusedAndRemoved(*self.proof())

    @requirements('UPD-0888-5')
    def test_an_empty_bound_digest_folder_is_not_absence(self):
        shutil.rmtree(self.old_folder())
        self.assertRefusedAndRemoved(*self.proof())

    @requirements('UPD-0888-5')
    def test_a_dangling_symlink_as_the_current_interpreter_folder_is_refused_and_removed(self):
        old = self.old_folder()
        shutil.rmtree(old)
        os.symlink(self.root / 'nowhere', old)
        self.assertRefusedAndRemoved(*self.proof())

    # UPD-0888-6 (fix round 1, M2): siblings are inspected even when the bound folder verifies ------------------------

    def candidate_beside(self, old: Path) -> Path:
        self.prepare()
        candidate = [path for path in (self.runtime / FOLDER).glob('*/*') if path != old]
        self.assertEqual(1, len(candidate), 'prepare-bytecode made this build\'s candidate beside the 0.8.85 folder')
        self.assertTrue(old.is_dir())
        return candidate[0]

    @requirements('UPD-0888-6')
    def test_an_unproven_sibling_digest_beside_a_proven_folder_is_refused_and_removed(self):
        old = self.old_folder()
        sibling = self.runtime / FOLDER / ('d' * 64)
        sibling.mkdir(mode=0o700)
        self.plant_other_interpreter(sibling)
        self.assertTrue(old.is_dir())
        self.assertRefusedAndRemoved(*self.proof())
        self.assertUpdated()

    @requirements('UPD-0888-6')
    def test_a_tampered_prepared_candidate_beside_a_proven_folder_is_refused_and_removed(self):
        candidate = self.candidate_beside(self.old_folder())
        cache = next(candidate.glob('*.pyc'))
        original = cache.read_bytes()
        cache.chmod(0o600)
        cache.write_bytes(original[:16] + marshal.dumps(compile('PLANTED = 1\n', 'x', 'exec')))
        cache.chmod(0o400)
        self.assertRefusedAndRemoved(*self.proof())
        self.assertUpdated()

    @requirements('UPD-0888-6')
    def test_an_unsafe_mode_prepared_candidate_beside_a_proven_folder_is_refused_and_removed(self):
        self.candidate_beside(self.old_folder()).parent.chmod(0o755)
        self.assertRefusedAndRemoved(*self.proof())

    @requirements('UPD-0888-6')
    def test_a_foreign_file_in_a_prepared_candidate_beside_a_proven_folder_is_refused_and_removed(self):
        candidate = self.candidate_beside(self.old_folder())
        (candidate / ('f' * 64 + '.pyc')).write_bytes(b'foreign')
        (candidate / ('f' * 64 + '.pyc')).chmod(0o400)
        self.assertRefusedAndRemoved(*self.proof())


if __name__ == '__main__':
    unittest.main()


PUBLISHED_0887 = '2f004c8ac6aa31f8e664f6fadcd55753974596311183a5163089920f94294b1a'


@requirements('UPD-0888-4', why_not_scenario='Reads the release records this build ships; no install or process runs.')
class VersionBumpTests(unittest.TestCase):
    """0.8.87 is published: this runtime change ships as a new version and never refreshes 0.8.87's record in place."""

    def test_this_build_is_a_new_version_and_the_published_0887_record_is_unchanged(self):
        from codex_agents.learning_store import COLLECTOR_RUNTIME_DIGEST
        version = (REPOSITORY_ROOT / 'native-package/VERSION').read_text().strip()
        releases = json.loads((REPOSITORY_ROOT / 'runtime-releases.json').read_text())
        self.assertEqual('0.8.114', version)
        self.assertEqual(['0.8.93', '0.8.94', '0.8.95', '0.8.96', '0.8.97', '0.8.98', '0.8.99', '0.8.100', '0.8.101', '0.8.102', '0.8.103', '0.8.104', '0.8.105', '0.8.106', '0.8.107', '0.8.108', '0.8.109', '0.8.110', '0.8.111', '0.8.112', '0.8.113', '0.8.114'], list(releases)[-22:])
        self.assertEqual('e33cd1c5e17eefc09ed9521267e84854a370ace2a541cfc93a58fa558dc55f7d', releases['0.8.108'])
        self.assertNotEqual(releases['0.8.108'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('7a07ebe2e4bd0d08ba4813fba0a97796da84c34fdc6af63ba19a44ed0607afe7', releases['0.8.110'])
        self.assertNotEqual(releases['0.8.110'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('ab90397956c4d8598b407f29d674e8dd8e476d980a6b22aaafb64bcb75ccd2db', releases['0.8.111'])
        self.assertNotEqual(releases['0.8.111'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('741b71a994034dc59e82696f356619ef09d54567c606da7e2d047def99b15066', releases['0.8.112'])
        self.assertNotEqual(releases['0.8.112'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('2f5d52fd6eb95e5121bb0398e5f9be93fa9dc019172c00fbc0c92eba6a40da4b', releases['0.8.113'])
        self.assertNotEqual(releases['0.8.113'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('2f282d177645b90484ac56275d13a9f1d1bf4aa6f28f0c131ec718e5bb617d92', releases['0.8.109'])
        self.assertNotEqual(releases['0.8.109'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('9d92bce00985bdaccee77bb3fed3d918850c9587b5d938cd25ebed1e48be8658', releases['0.8.107'])
        self.assertNotEqual(releases['0.8.107'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('c27d78f8eb37a2b02ab0ad9adbdfc44e86dd00586945e90ce7d64c07d0421ba6', releases['0.8.106'])
        self.assertNotEqual(releases['0.8.106'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('456061cf30011ce8c0bc375daacef9bbc42e25863faf38f854bb1b81f296ed8e', releases['0.8.105'])
        self.assertNotEqual(releases['0.8.105'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('ea6968e378bae5e5bf62e66e120588ab914ef8e732ef64a7034bde61360d72b5', releases['0.8.104'])
        self.assertNotEqual(releases['0.8.104'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('b457e602684bef43980384cf99f73cb8501e226d6e9568fd1d267fefd4d2c64f', releases['0.8.103'])
        self.assertNotEqual(releases['0.8.103'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('8a30377d643dfc7cabf4647a13465ed88968dbc06badbfc2acffe532a96067d4', releases['0.8.102'])
        self.assertNotEqual(releases['0.8.102'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('50c812324c0a54715d4c416aafc7ffe08397ee1a6bbb71723dcf7006bf4060f2', releases['0.8.101'])
        self.assertNotEqual(releases['0.8.101'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('28b1478c2622cf69d1386dc4dd7614f22538a749969c981b62a79a849b3b936b', releases['0.8.100'])
        self.assertNotEqual(releases['0.8.100'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('1a742e1103d2c6bdc8cc6c255b590eb1b4b26e28d195767a7bafc24b01e54191', releases['0.8.99'])
        self.assertNotEqual(releases['0.8.99'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            'c0d15547fe20e3cf96aca84b27aaf8f7bf1b1536f4f3da6a1e1c4775456ecefc', releases['0.8.98'],
        )
        self.assertNotEqual(releases['0.8.98'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            '512759a9d0c4bdb971c9ab5ac37098d7fd6920ec82f086fc901ee7a8d2169057', releases['0.8.97'],
        )
        self.assertNotEqual(releases['0.8.97'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            'c5f1d74fe3118bb9bb8a42c2014ea316afc72d19071ed0ada07c24f637c506be', releases['0.8.96'],
        )
        self.assertNotEqual(releases['0.8.96'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            '72dda5985fadbf4a86c98e6b0fbd0fc073bedc2b502f31e4d346d8d51b8e24fc', releases['0.8.95'],
        )
        self.assertNotEqual(releases['0.8.95'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            '4a8599d647a0e2c27910a2e023bfff1dd9dfe2b416133dc7f4ac039a0789dcb7', releases['0.8.94'],
        )
        self.assertNotEqual(releases['0.8.94'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('4726d9cfbbe1a0f219e84406a86714ca864e864fc48909aa37b009e12aa53de8',
                         releases['0.8.92'])
        self.assertEqual('2992f9789ef51d782c0cec79927c94d2639c1fc74bd605586ae6b5dcbf9178fe',
                         releases['0.8.93'])
        self.assertEqual(PUBLISHED_0887, releases['0.8.87'])
        self.assertEqual(COLLECTOR_RUNTIME_DIGEST, releases[version])
        self.assertNotEqual(PUBLISHED_0887, COLLECTOR_RUNTIME_DIGEST)
        self.assertNotEqual(releases['0.8.92'], COLLECTOR_RUNTIME_DIGEST)
        self.assertNotEqual(releases['0.8.93'], COLLECTOR_RUNTIME_DIGEST)
