"""S53g ENFORCE (owner decision 1019): install, update, interrupted update and remove of the guard hooks (EN-6).

Split from tests/test_s53g_enforce.py (same tests and assertions) so each module fits its layer budget. Requirements:
docs/requirements/s53g/REQUIREMENTS.md. Installs run the real umbrella installer in an isolated home.
"""
from __future__ import annotations

import json
import subprocess
import unittest
from unittest import mock

import test_install as ti
import test_s53g_enforce as base
from test_framework import requirements

installer = ti.installer
enforce = installer.enforce
guard = enforce.guard
ROOT = base.ROOT
GUARD_SOURCE = base.GUARD_SOURCE
payload = base.payload


@requirements('EN-6', why_not_scenario='The real installer installs, updates, rolls back and removes in an isolated home; the strict '
                                     'lifecycle e2e runs the whole setup.')
class LifecycleTests(base._InstalledBase):
    def test_a_second_install_changes_nothing(self):
        self.installed()
        before = (self.target / '.claude' / 'settings.local.json').read_bytes()
        again = installer.operate('install', self.target, apply=True)
        self.assertTrue(again['ok'], again)
        self.assertEqual('unchanged', again['enforcement']['action'])
        self.assertEqual(before, (self.target / '.claude' / 'settings.local.json').read_bytes())
        self.assertEqual([], installer.project_changes(self.target, list(installer.MANAGED_PATHS)))  # never committed

    def test_an_update_from_0885_adds_the_guard_and_keeps_rules_user_hooks_and_exceptions(self):
        self.installed()
        # Back to what 0.8.85 left: deny rules and their record, no guard hooks and no guard record.
        installer.apply_enforcement(self.target, installer.plan_enforcement(self.target, 'remove'))
        self.assertFalse((self.target / '.claude' / 'settings.local.json').exists())
        data = self.settings()
        user_hook = {'matcher': 'Write', 'hooks': [{'type': 'command', 'command': '/usr/local/bin/my-lint'}]}
        data['hooks'] = {'PreToolUse': [user_hook]}
        (self.target / '.claude' / 'settings.json').write_text(json.dumps(data))
        local_hook = {'hooks': [{'type': 'command', 'command': '/usr/local/bin/notify'}]}
        (self.target / '.claude' / 'settings.local.json').write_text(json.dumps(
            {'model': 'opus', 'hooks': {'Stop': [local_hook]}}))
        ti.git(self.target, 'add', '.claude/settings.json')
        ti.git(self.target, 'commit', '-qm', 'as 0.8.85 left it, plus the user hooks')
        kept = enforce.exception_add(reason='r', end_condition='e', require_terminal=False)
        before = (self.target / '.claude' / 'settings.json').read_bytes()
        updated = installer.operate('install', self.target, apply=True)
        self.assertTrue(updated['ok'], updated)
        self.assertEqual(before, (self.target / '.claude' / 'settings.json').read_bytes())
        self.assertEqual(installer.deny_rules(), self.settings()['permissions']['deny'])
        local = self.local_settings()
        self.assertEqual(('opus', [local_hook]), (local['model'], local['hooks']['Stop']))
        self.assertEqual({'Stop', 'PreToolUse', 'SubagentStart', 'SessionStart'}, set(local['hooks']))
        self.assertEqual([kept['id']], [item['id'] for item in enforce.status()['exceptions']])
        self.assertTrue(installer.operate('verify', self.target)['enforcement']['ready'])
        self.assertIn('defines hooks', installer.verify_settings(self.target)['warnings'][0])  # the user's hook

    def test_an_interrupted_update_keeps_the_previous_guard_on(self):
        self.installed()
        old_command = self.guard_commands()['PreToolUse'][0]
        old_file = enforce.state_dir() / enforce.read_install(enforce.state_dir())['guard']
        newer = GUARD_SOURCE.read_bytes() + b'\n# a later release\n'
        with mock.patch.object(enforce, 'guard_bytes', return_value=newer):
            with mock.patch.object(installer._Project, 'publish', side_effect=OSError('simulated failure')):
                failed = installer.operate('install', self.target, apply=True)
            self.assertFalse(failed['ok'])
            self.assertEqual(old_command, self.guard_commands()['PreToolUse'][0])
            self.assertTrue(old_file.is_file())
            self.assertEqual(2, subprocess.run(['/bin/sh', '-c', old_command], input=json.dumps(
                payload('Agent', {'prompt': 'x'})).encode(), capture_output=True, timeout=20).returncode)
            done = installer.operate('install', self.target, apply=True)
            self.assertTrue(done['ok'], done)
            new_command = self.guard_commands()['PreToolUse'][0]
            self.assertNotEqual(old_command, new_command)
            self.assertEqual(1, len(self.guard_commands()['PreToolUse']))
            self.assertTrue(old_file.is_file())  # kept: a session started earlier may still name it

    def test_remove_takes_out_only_its_hooks_and_keeps_the_policy_and_log(self):
        self.installed()
        data = self.local_settings()
        user = {'hooks': [{'type': 'command', 'command': '/usr/local/bin/notify'}]}
        data['hooks'].setdefault('Stop', []).append(user)
        (self.target / '.claude' / 'settings.local.json').write_text(json.dumps(data))
        guard.append_log(str(enforce.state_dir()), {'v': 1, 'at_ms': 1, 'host': 'claude', 'event': 'pre-tool-use',
                                                    'code': 'launch_refused', 'session': 'x'})
        removed = installer.operate('remove', self.target, apply=True)
        self.assertTrue(removed['ok'], removed)
        self.assertEqual({'hooks': {'Stop': [user]}}, self.local_settings())
        self.assertTrue((enforce.state_dir() / guard.POLICY_NAME).is_file())
        self.assertTrue((enforce.state_dir() / guard.LOG_NAME).is_file())

    def test_remove_from_a_project_without_settings_leaves_none(self):
        self.installed()
        removed = installer.operate('remove', self.target, apply=True)
        self.assertTrue(removed['ok'], removed)
        self.assertFalse((self.target / '.claude' / 'settings.json').exists())
        self.assertFalse((self.target / '.claude' / 'settings.local.json').exists())

    def test_a_failed_guard_step_rolls_the_install_back(self):
        with mock.patch.object(enforce, 'install_guard', side_effect=enforce.EnforceError('simulated')):
            summary = self.install(apply=True)
        self.assertFalse(summary['ok'])
        self.assertIn('simulated', summary['enforcement']['error'])
        self.assertFalse((self.target / '.claude' / 'settings.json').exists())
        self.assertFalse((self.target / '.claude' / 'settings.local.json').exists())


if __name__ == '__main__':
    unittest.main()
