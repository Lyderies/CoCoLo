"""B4t-0/10: a process dying during Codex publication can resume through update."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest import mock

from test_framework import requirements
from test_install import git, installed_base, installer, make_target
from test_setup_wizard_refusals import make_wizard
from setup_wizard import effects, steps
from setup_wizard.terminal import Stop


PENDING = Path('.codex/orchestration/install-pending.json')
CRASH = """
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location('crash_installer', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
real = module._atomic_write_managed
remaining = int(sys.argv[3])
def write(*args, **kwargs):
    global remaining
    real(*args, **kwargs)
    remaining -= 1
    if remaining == 0:
        os._exit(73)
module._atomic_write_managed = write
command = sys.argv[4] if len(sys.argv) > 4 else 'update'
sys.argv = [sys.argv[1], command, '--target', sys.argv[2], '--apply']
sys.exit(module.main())
"""


@requirements('RS-B-B4t-0', 'RS-B-B4t-10', why_not_scenario=(
    'Real disposable installs and wizard step 2 exercise file publication and recovery; '
    'takeover service decisions are injected, with no live provider or account service.'))
class InstallJournalTests(unittest.TestCase):
    def setUp(self):
        self.base, _ = installed_base(self, 'codex-install-journal', self.build)
        self.target = self.base / 'target'
        self.native = effects.load_from_source('journal_installer', installer.CODEX_INSTALLER)
        self.saved = self.base / 'saved-target'
        shutil.copytree(self.target, self.saved)

    def build(self, base):
        target, options = make_target(base)
        report = installer.operate('install', target, apply=True, codex_options=options)
        self.assertTrue(report['ok'], report)
        # A predecessor owns different bytes; one successor path is new to it.
        manifest_path = target / installer.CODEX_MANIFEST
        manifest = json.loads(manifest_path.read_bytes())
        paths = sorted(name for name in manifest['files'] if name.startswith('.agents/') and '/references/' in name)
        self.assertGreaterEqual(len(paths), 2)
        for name in paths[:2]:
            content = (target / name).read_bytes() + b'\nPrevious release.\n'
            (target / name).write_bytes(content)
            manifest['files'][name] = hashlib.sha256(content).hexdigest()
        new_path = '.codex/orchestration/schemas/parent-grant.schema.json'
        del manifest['files'][new_path]
        (target / new_path).unlink()
        obsolete = '.agents/retired.txt'
        (target / obsolete).parent.mkdir(parents=True, exist_ok=True)
        (target / obsolete).write_bytes(b'retired\n')
        manifest['files'][obsolete] = hashlib.sha256(b'retired\n').hexdigest()
        manifest['version'] = '0.8.81'
        manifest_path.write_text(json.dumps(manifest))
        # The predecessor's valid local record owns different hooks. A crash after
        # writing new hooks must resume even before their local record is replaced.
        from codex_agents import hook_config
        local_path = target / hook_config.LOCAL_MANIFEST_RELATIVE
        interpreter, _ = hook_config.parse_local_manifest(local_path.read_bytes())
        hooks = (target / hook_config.HOOKS_RELATIVE).read_bytes() + b'\n'
        (target / hook_config.HOOKS_RELATIVE).write_bytes(hooks)
        local_path.write_bytes(hook_config.render_local_manifest(interpreter, hooks))
        git(target, 'add', '.')
        git(target, 'commit', '-qm', 'previous install')

    def wizard(self):
        wizard = make_wizard()
        wizard.py = installer._python()
        wizard.g = lambda project, *args: git(Path(project), *args, check=False)

        def preview(_label, operation, *args, **kwargs):
            wizard.last_reply = installer.operate(operation, self.target)
            return 0 if wizard.last_reply['ok'] else 2

        with mock.patch.object(wizard, 'owner_key_notice'), \
                mock.patch.object(wizard, 'update_refusal', return_value=None), \
                mock.patch.object(wizard, 'prepare_project_inputs'), \
                mock.patch.object(wizard, 'run_installer', side_effect=preview):
            wizard.step_project(str(self.target))
        self.assertEqual(str(self.target), wizard.project)

    def test_killed_nth_write_resumes_via_wizard_step_two_and_real_install(self):
        files = self.native._bundle_files()
        compiled_count = 1 + sum(name.startswith('.codex/orchestration/') and name.endswith('.py')
                                 for name in files)
        # Marker, unpublished bytecode, mixed sources, hooks before local record,
        # and the published manifest before marker removal.
        for nth in (1, 3, 1 + compiled_count + 3,
                    1 + compiled_count + len(files) + 1,
                    1 + compiled_count + len(files) + 3):
            with self.subTest(nth=nth):
                shutil.rmtree(self.target)
                shutil.copytree(self.saved, self.target)
                shutil.rmtree(self.target / '.codex/orchestration/.cocolo-bytecode')
                crashed = subprocess.run(
                    [installer._python(), '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                     '-c', CRASH, str(installer.CODEX_INSTALLER), str(self.target), str(nth)],
                    capture_output=True, timeout=60, check=False)
                self.assertEqual(73, crashed.returncode, crashed.stderr + crashed.stdout[-1200:])
                marker = self.target / PENDING
                self.assertTrue(marker.is_file(), 'a killed apply must leave durable recovery intent')
                intent = json.loads(marker.read_bytes())
                self.assertEqual((self.native.BUNDLE_ROOT / 'VERSION').read_text().strip(), intent['version'])
                for name, source in files.items():
                    self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), intent['files'][name])
                self.wizard()
                done = installer.operate('install', self.target, apply=True)
                self.assertTrue(done['ok'], done)
                manifest = json.loads((self.target / installer.CODEX_MANIFEST).read_bytes())
                self.assertEqual(intent['version'], manifest['version'])
                for name, digest in manifest['files'].items():
                    self.assertEqual(digest, hashlib.sha256((self.target / name).read_bytes()).hexdigest(), name)
                for name, digest in intent['files'].items():
                    path = self.target / name
                    if digest is None:
                        self.assertFalse(path.exists(), name)
                    else:
                        self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest(), name)
                self.assertFalse(marker.exists())
                self.assertFalse((self.target / '.agents/retired.txt').exists())
                self.assertEqual([], list(self.target.rglob('.building-*')))
                target = self.native._target_root(self.target)
                try:
                    self.assertIsNone(self.native._bytecode_problem(target, manifest))
                finally:
                    target.close()

    def test_new_or_foreign_bytes_without_pending_are_still_refused(self):
        name = '.agents/skills/orchestrate-agents/references/contracts.md'
        for content in (self.native._bundle_files()[name].read_bytes(), b'foreign edit\n'):
            with self.subTest(content=content[:20]):
                (self.target / name).write_bytes(content)
                self.assertFalse((self.target / PENDING).exists())
                with self.assertRaises(Stop) as stopped:
                    self.wizard()
                self.assertIn('managed_files_uncommitted', stopped.exception.message)
                with self.assertRaisesRegex(self.native.InstallError, 'modified installed file'):
                    self.native.install(self.target, apply=False, update=True)
                # Committing a modification does not make it installer-owned.
                git(self.target, 'add', name)
                git(self.target, 'commit', '-qm', 'project edit')
                report = installer.operate('install', self.target, apply=True)
                self.assertFalse(report['ok'], report)
                self.assertIn('modified installed file', report['codex']['error'])

    def test_uncommitted_hint_does_not_offer_committing_modified_package_bytes(self):
        text, known = steps.installer_refusal('managed paths have uncommitted changes', 'manual')
        self.assertTrue(known)
        self.assertNotIn('Commit or discard', text)
        self.assertIn('restore', text.lower())

    def leave_pending(self):
        with mock.patch.object(self.native, '_write_bytecode', side_effect=RuntimeError('power loss')), \
                mock.patch.object(self.native.os, 'fsync', wraps=os.fsync) as sync, \
                self.assertRaisesRegex(RuntimeError, 'power loss'):
            self.native.install(self.target, apply=True, update=True)
        self.assertGreaterEqual(sync.call_count, 2, 'intent file and containing directory must be fsynced')
        return json.loads((self.target / PENDING).read_bytes())

    def test_pending_skips_only_listed_paths_at_the_new_digest(self):
        self.leave_pending()
        name = '.agents/skills/orchestrate-agents/references/contracts.md'
        (self.target / name).write_bytes(self.native._bundle_files()[name].read_bytes())
        self.assertIn(name, self.native.pending_install_paths(self.target))
        self.wizard()
        (self.target / name).write_bytes(b'foreign edit after crash\n')
        self.assertNotIn(name, self.native.pending_install_paths(self.target))
        with self.assertRaises(Stop) as stopped:
            self.wizard()
        self.assertIn('managed_files_uncommitted', stopped.exception.message)
        with self.assertRaisesRegex(self.native.InstallError, 'modified installed file'):
            self.native.install(self.target, apply=False, update=True)
        (self.target / name).write_bytes(self.native._bundle_files()[name].read_bytes())
        (self.target / '.claude/project-notes.md').write_text('project work\n')
        with self.assertRaises(Stop):
            self.wizard()

    def test_corrupt_or_different_bundle_marker_fails_closed_without_writes(self):
        pending = self.leave_pending()
        different_version = {**pending, 'version': '0.0.0'}
        different_digest = {**pending, 'files': {**pending['files']}}
        different_digest['files'][next(iter(self.native._bundle_files()))] = '0' * 64
        for content in (b'{', json.dumps(different_version).encode(), json.dumps(different_digest).encode()):
            with self.subTest(marker=content[:50]):
                (self.target / PENDING).write_bytes(content)
                with self.assertRaisesRegex(self.native.InstallError, 'invalid pending install'), \
                        mock.patch.object(self.native, '_atomic_write_managed') as write:
                    self.native.install(self.target, apply=True, update=True)
                write.assert_not_called()
                with self.assertRaises(Stop):
                    self.wizard()

    def test_resume_after_replacing_a_legacy_static_hook(self):
        from codex_agents import hook_config
        path = self.target / installer.CODEX_MANIFEST
        manifest = json.loads(path.read_bytes())
        manifest['files'][hook_config.HOOKS_RELATIVE] = hashlib.sha256(
            (self.target / hook_config.HOOKS_RELATIVE).read_bytes()).hexdigest()
        path.write_text(json.dumps(manifest))
        (self.target / hook_config.LOCAL_MANIFEST_RELATIVE).unlink()
        git(self.target, 'add', '.')
        git(self.target, 'commit', '-qm', 'legacy static hooks')
        real = self.native._atomic_write_managed

        def crash_after_hook(target, relative, *args, **kwargs):
            real(target, relative, *args, **kwargs)
            if relative == hook_config.HOOKS_RELATIVE:
                raise SystemExit('power loss after hook')

        with mock.patch.object(self.native, '_atomic_write_managed', side_effect=crash_after_hook), \
                self.assertRaisesRegex(SystemExit, 'power loss'):
            self.native.install(self.target, apply=True, update=True)
        self.assertTrue((self.target / PENDING).exists())
        self.wizard()
        done = installer.operate('install', self.target, apply=True)
        self.assertTrue(done['ok'], done)
        self.assertFalse((self.target / PENDING).exists())

    def test_stale_bytecode_preparation_resumes_before_package_publication(self):
        shutil.rmtree(self.target / '.codex/orchestration/.cocolo-bytecode')
        crashed = subprocess.run(
            [installer._python(), '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
             '-c', CRASH, str(installer.CODEX_INSTALLER), str(self.target), '1', 'prepare-bytecode'],
            capture_output=True, timeout=60, check=False)
        self.assertEqual(73, crashed.returncode, crashed.stderr + crashed.stdout[-1200:])
        self.assertTrue(list(self.target.rglob('.building-*')))
        self.assertFalse((self.target / PENDING).exists())
        self.wizard()
        done = installer.operate('install', self.target, apply=True)
        self.assertTrue(done['ok'], done)
        self.assertEqual([], list(self.target.rglob('.building-*')))
        manifest = json.loads((self.target / installer.CODEX_MANIFEST).read_bytes())
        for name, digest in manifest['files'].items():
            self.assertEqual(digest, hashlib.sha256((self.target / name).read_bytes()).hexdigest(), name)
