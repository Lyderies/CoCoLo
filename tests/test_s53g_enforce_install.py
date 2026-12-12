"""S53g ENFORCE (owner decision 1019): the guard installed by setup, readiness reported structurally, and lock-out safety.

Split from tests/test_s53g_enforce.py (same tests and assertions) so each module fits its layer budget. Requirements:
docs/requirements/s53g/REQUIREMENTS.md. Installs run the real umbrella installer in an isolated home.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import test_install as ti
import test_s53g_enforce as base
from test_framework import requirements
from setup_wizard import steps

installer = ti.installer
enforce = installer.enforce
guard = enforce.guard
ROOT = base.ROOT
GUARD_SOURCE = base.GUARD_SOURCE
payload = base.payload


@requirements('EN-3', why_not_scenario='The real umbrella installer runs in an isolated home; the owner installs the managed fragments with '
                                     'admin rights, which a test cannot do.')
class InstalledGuardTests(base._InstalledBase):
    def test_install_puts_the_guard_in_the_settings_and_managed_fragments_outside_the_project(self):
        summary = self.installed()
        state = enforce.state_dir()
        self.assertFalse(str(state).startswith(str(self.target)))
        self.assertNotIn('hooks', self.settings())  # the committed settings name no machine path
        hooks = self.local_settings()['hooks']
        self.assertEqual({'PreToolUse', 'SubagentStart', 'SessionStart'}, set(hooks))
        self.assertEqual('*', hooks['PreToolUse'][0]['matcher'])
        pre = hooks['PreToolUse'][0]['hooks'][0]
        self.assertEqual(guard.HOOK_TIMEOUT_SECONDS, pre['timeout'])
        self.assertTrue(pre['command'].endswith(' || exit 2'))
        install = enforce.read_install(state)
        guard_file = state / install['guard']
        self.assertIn(f"'{guard_file}'", pre['command'])
        self.assertEqual(guard_file.read_bytes(), GUARD_SOURCE.read_bytes())
        self.assertEqual(0o400, stat.S_IMODE(guard_file.stat().st_mode))
        self.assertEqual(0o700, stat.S_IMODE(state.stat().st_mode))
        managed = summary['enforcement']['files']['managed']
        claude = json.loads(Path(managed['claude-managed-settings.json']).read_text())
        self.assertIs(True, claude['allowManagedHooksOnly'])
        self.assertEqual(pre['command'], claude['hooks']['PreToolUse'][0]['hooks'][0]['command'])
        codex = tomllib.loads(Path(managed['codex-requirements.toml']).read_text())
        self.assertIs(True, codex['allow_managed_hooks_only'])
        codex_pre = codex['hooks']['PreToolUse'][0]
        self.assertEqual('*', codex_pre['matcher'])
        self.assertIn('--host codex --event pre-tool-use', codex_pre['hooks'][0]['command'])
        self.assertTrue(codex_pre['hooks'][0]['command'].endswith(' || exit 2'))
        for text in (json.dumps(claude), json.dumps(codex)):
            self.assertNotIn(str(self.target), text)  # nothing names the project: trust-independent
        verified = installer.operate('verify', self.target)
        # CI0886-2: ready on macOS; on Linux only the macOS-only operational-check sandbox may fail (setup's linux-limited).
        self.assertEqual('ready' if sys.platform == 'darwin' else 'linux-limited', steps.verify_class(verified), verified)
        self.assertIs(True, verified['enforcement']['ready'], verified)
        self.assertEqual('project', verified['enforcement']['hosts']['claude']['level'])
        codex_status = verified['enforcement']['hosts']['codex']
        self.assertEqual('not_enforced', codex_status['level'])
        self.assertIn('admin rights', codex_status['reason'])

    def test_a_managed_policy_holding_the_guard_is_reported_managed(self):
        summary = self.installed()
        managed = summary['enforcement']['files']['managed']
        folder = self.base / 'system'
        folder.mkdir()
        claude, codex = folder / 'managed-settings.json', folder / 'requirements.toml'
        shutil.copy(managed['claude-managed-settings.json'], claude)
        shutil.copy(managed['codex-requirements.toml'], codex)
        with mock.patch.object(enforce, 'CLAUDE_MANAGED', claude), mock.patch.object(enforce, 'CODEX_MANAGED', codex):
            hosts = installer.verify_enforcement(self.target)['hosts']
            # S53g fix round 1: Codex is 'managed-unprobed' until a recorded live probe exists.
            self.assertEqual(('managed', 'managed-unprobed'), (hosts['claude']['level'], hosts['codex']['level']))
            codex.write_text(codex.read_text().replace('allow_managed_hooks_only = true', ''))
            self.assertEqual('not_enforced', installer.verify_enforcement(self.target)['hosts']['codex']['level'])

    def test_project_settings_that_turn_hooks_off_are_reported_not_enforced(self):
        self.installed()
        (self.target / '.claude' / 'settings.json').write_text(json.dumps({**self.settings(), 'disableAllHooks': True}))
        report = installer.verify_enforcement(self.target)
        self.assertFalse(report['ready'])
        self.assertIn('disableAllHooks', report['hosts']['claude']['reason'])

    def test_untrusted_nested_and_linked_worktree_folders_decide_the_same(self):
        self.installed()
        pre = self.guard_commands()['PreToolUse'][0]
        untrusted = Path(os.path.realpath(tempfile.mkdtemp(prefix='untrusted')))
        self.addCleanup(shutil.rmtree, untrusted, ignore_errors=True)
        nested = self.target / 'a' / 'b'
        nested.mkdir(parents=True)
        worktree = self.base / 'linked'
        ti.git(self.target, 'worktree', 'add', '-q', str(worktree))
        environment = {'PATH': '/usr/bin:/bin', 'HOME': os.environ['HOME']}
        for cwd in (untrusted, nested, worktree):
            with self.subTest(cwd=cwd.name):
                for data, expected in ((payload('Bash', {'command': 'codex exec x'}, cwd=str(cwd)), 2),
                                       (payload('Bash', {'command': 'ls'}, cwd=str(cwd)), 0)):
                    result = subprocess.run(['/bin/sh', '-c', pre], input=json.dumps(data).encode(), cwd=cwd,
                                            capture_output=True, timeout=20, env=environment)
                    self.assertEqual(expected, result.returncode, result.stderr)


@requirements('EN-3', why_not_scenario='Managed policies are written to temporary files the status check is pointed at; the real '
                                     'system paths need admin rights.')
class ReadinessRound1Tests(base._InstalledBase):
    def managed(self):
        summary = self.installed()
        folder = self.base / 'system'
        folder.mkdir()
        files = summary['enforcement']['files']['managed']
        return folder, json.loads(Path(files['claude-managed-settings.json']).read_text()), \
            Path(files['codex-requirements.toml']).read_text()

    def levels(self, claude, codex):
        with mock.patch.object(enforce, 'CLAUDE_MANAGED', claude), mock.patch.object(enforce, 'CODEX_MANAGED', codex):
            hosts = installer.verify_enforcement(self.target)['hosts']
        return hosts['claude'], hosts['codex']

    def test_managed_policies_are_read_structurally(self):
        folder, claude, codex = self.managed()
        command = claude['hooks']['PreToolUse'][0]['hooks'][0]['command']
        cpath, xpath = folder / 'managed-settings.json', folder / 'requirements.toml'
        bad_claude = {
            'empty hooks, command in a note': {'allowManagedHooksOnly': True, 'hooks': {}, 'note': command},
            'async handler': json.loads(json.dumps(claude).replace('"timeout"', '"async": true, "timeout"')),
            'other matcher': json.loads(json.dumps(claude).replace('"matcher": "*"', '"matcher": "Bash"')),
            'hooks off': {**claude, 'disableAllHooks': True},
            'not managed-only': {**claude, 'allowManagedHooksOnly': False},
        }
        xpath.write_text('')
        for name, data in bad_claude.items():
            with self.subTest(case=name):
                cpath.write_text(json.dumps(data))
                self.assertNotEqual('managed', self.levels(cpath, xpath)[0]['level'])
        cpath.write_text(json.dumps(claude, separators=(',', ':')))  # compact JSON is still the policy
        self.assertEqual('managed', self.levels(cpath, xpath)[0]['level'])
        xpath.write_text('\n'.join('# ' + line for line in codex.splitlines()))
        self.assertEqual('not_enforced', self.levels(cpath, xpath)[1]['level'])
        xpath.write_text(codex)
        status = self.levels(cpath, xpath)[1]
        self.assertEqual('managed-unprobed', status['level'])
        self.assertNotIn('cannot turn it off', status['reason'])
        state = enforce.state_dir()
        install = enforce.read_install(state)
        # S53g fix round 2 (R2-H6): the probe is bound to the installed host, so the fixture names a codex on PATH
        # (its resolved path and the version it reports now) instead of an unchecked '0.0.0-test' record.
        codex_binary = self.base / 'bin' / 'codex'
        codex_binary.parent.mkdir(exist_ok=True)
        codex_binary.write_text('#!/bin/sh\necho "codex-cli 0.0.0-test"\n')
        os.chmod(codex_binary, 0o755)
        os.environ['PATH'] = f'{codex_binary.parent}:/usr/bin:/bin'
        probe = {'format': 1, 'guard_sha256': install['sha256'], 'managed_sha256': __import__('hashlib').sha256(
            xpath.read_bytes()).hexdigest(), 'codex_path': os.path.realpath(codex_binary),
            'codex_version': 'codex-cli 0.0.0-test', 'result': 'refused-before-run', 'probed_at_ms': 1}
        (state / enforce.PROBE_NAME).write_text(json.dumps(probe))
        self.assertEqual('managed', self.levels(cpath, xpath)[1]['level'])
        xpath.write_text(codex + '\n# changed after the probe\n')
        self.assertEqual('managed-unprobed', self.levels(cpath, xpath)[1]['level'])

    def test_project_hooks_must_be_the_synchronous_handler_for_every_tool(self):
        self.installed()
        path = self.target / '.claude' / 'settings.local.json'
        original = path.read_text()
        for name, text in (('async', original.replace('"timeout"', '"async": true, "timeout"')),
                           ('matcher', original.replace('"matcher": "*"', '"matcher": "Bash"'))):
            with self.subTest(case=name):
                path.write_text(text)
                self.assertFalse(installer.verify_enforcement(self.target)['ready'])
        path.write_text(original)
        user = Path(os.environ['HOME']) / '.claude'
        user.mkdir(exist_ok=True)
        (user / 'settings.json').write_text(json.dumps({'disableAllHooks': True}))
        report = installer.verify_enforcement(self.target)
        self.assertFalse(report['ready'])
        self.assertIn('disableAllHooks', report['hosts']['claude']['reason'])


@requirements('EN-6', why_not_scenario='The installer runs in an isolated home and repository; the rollback script runs through '
                                     '/bin/sh with a PATH that has no Python, as from a plain terminal.')
class LockoutSafetyTests(base._InstalledBase):
    def test_the_hooks_never_name_a_versioned_cellar_interpreter(self):
        root = Path(os.path.realpath(tempfile.mkdtemp(prefix='s53gbrew')))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        real = root / 'Cellar' / 'python@3.14' / '3.14.7' / 'bin' / 'python3.14'
        real.parent.mkdir(parents=True)
        real.write_text('')
        (root / 'opt').mkdir()
        (root / 'opt' / 'python@3.14').symlink_to(root / 'Cellar' / 'python@3.14' / '3.14.7')
        self.assertEqual(str(root / 'opt' / 'python@3.14' / 'bin' / 'python3.14'), enforce.stable_interpreter(str(real)))
        os.unlink(root / 'opt' / 'python@3.14')
        with self.assertRaises(enforce.EnforceError):
            enforce.stable_interpreter(str(real))
        self.assertEqual('/usr/bin/python3', enforce.stable_interpreter('/usr/bin/python3'))
        self.installed()
        for command in (c for commands in self.guard_commands().values() for c in commands):
            self.assertNotIn('/Cellar/', command)
        self.assertNotIn('/Cellar/', enforce.read_install(enforce.state_dir())['interpreter'])

    def test_the_owner_rollback_works_without_python(self):
        self.installed()
        settings = self.target / '.claude' / 'settings.local.json'
        before = settings.read_bytes()
        script = ROOT / 'scripts' / 'enforce-rollback.sh'
        self.assertNotIn('python', script.read_text())
        environment = {'PATH': '/usr/bin:/bin', 'HOME': os.environ['HOME'],
                       'COCOLO_CLAUDE_MANAGED': str(self.base / 'none.json'), 'COCOLO_CODEX_MANAGED': str(self.base / 'x')}
        result = subprocess.run(['/bin/sh', str(script), str(self.target)], capture_output=True, timeout=20,
                                env=environment)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(settings.exists())
        moved = list((self.target / '.claude').glob('settings.local.json.cocolo-off-*'))
        self.assertEqual([before], [path.read_bytes() for path in moved])
        again = subprocess.run(['/bin/sh', str(script), str(self.target)], capture_output=True, timeout=20,
                               env=environment)
        self.assertEqual((0, 1), (again.returncode, len(list((self.target / '.claude').glob('*.cocolo-off-*')))))
        self.assertIn('enforce-rollback.sh', (ROOT / 'docs' / 'troubleshooting.md').read_text())

    def test_local_settings_are_never_committed_by_a_plain_git_add(self):
        self.installed()  # runs `git add .` and commits
        self.assertEqual('', ti.git(self.target, 'ls-files', '.claude/settings.local.json').stdout.strip())
        installer.operate('install', self.target, apply=True)
        exclude = Path(ti.git(self.target, 'rev-parse', '--git-common-dir').stdout.strip())
        exclude = (exclude if exclude.is_absolute() else self.target / exclude) / 'info' / 'exclude'
        self.assertEqual(1, exclude.read_text().splitlines().count('/.claude/settings.local.json'))
        ti.git(self.target, 'add', '.')
        self.assertNotIn('settings.local.json', ti.git(self.target, 'diff', '--cached', '--name-only').stdout)

    def test_an_already_tracked_local_settings_file_is_warned_about(self):
        self.installed()
        ti.git(self.target, 'add', '-f', '.claude/settings.local.json')
        ti.git(self.target, 'commit', '-qm', 'tracked by mistake')
        summary = installer.operate('install', self.target, apply=True)
        self.assertTrue(any('settings.local.json' in w for w in summary['enforcement'].get('warnings', [])), summary)


if __name__ == '__main__':
    unittest.main()
