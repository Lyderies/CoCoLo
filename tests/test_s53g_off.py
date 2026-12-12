"""b0886r2 (decision D1067): S53g is switched off in 0.8.86, and every claim about it is honest.

Setup installs no guard, hooks or managed fragment; the owner tool refuses to install or make exceptions; an earlier
S53g test install is reported with its rollback command and left as it is; the documents say plainly that agents are
not blocked. Requirements: docs/requirements/b0886r2/REQUIREMENTS.md. The S53g code itself stays (dormant) and its own
modules keep exercising it directly.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import test_install as ti
from test_framework import requirements

installer = ti.installer
enforce = installer.enforce
ROOT = Path(__file__).resolve().parents[1]
PYTHON = os.path.realpath(sys.executable)
NOT_OFFERED = 'S53g enforcement is not offered in 0.8.86; see docs/security-model.md'
WHY = ('The real umbrella installer and owner tool run in an isolated home on a disposable project; no agent session '
       'is involved, because the point is that nothing is installed for one.')


def guard_handlers(path: Path) -> list[str]:
    if not path.exists():
        return []
    hooks = json.loads(path.read_text()).get('hooks') or {}
    return [handler.get('command', '') for groups in hooks.values() for group in groups
            for handler in group.get('hooks', []) if 'guard-' in handler.get('command', '')]


@requirements('B0886R2-OFF1', why_not_scenario=WHY)
class NotInstalledTests(ti.UmbrellaInstallTestsBase):
    def test_setup_installs_no_guard_hooks_or_managed_fragment_and_says_why(self):
        summary = self.install(apply=True)
        self.assertTrue(summary['ok'], summary)
        self.assertEqual([], guard_handlers(self.target / '.claude' / 'settings.local.json'))
        folder = enforce.state_dir()
        self.assertTrue(folder is None or not any(folder.glob('guard-*.py')), 'a guard file was installed')
        self.assertTrue(folder is None or not (folder / enforce.MANAGED_FOLDER).exists(), 'a managed fragment was made')
        self.assertEqual('not_offered', summary['enforcement']['action'])
        self.assertEqual(NOT_OFFERED, summary['enforcement']['note'])

    def test_verify_still_reports_read_only_and_readiness_does_not_need_the_guard(self):
        self.assertTrue(self.install(apply=True)['ok'])
        before = ti.inventory(self.target)
        verified = installer.operate('verify', self.target)
        self.assertEqual(before, ti.inventory(self.target))
        self.assertIs(False, verified['enforcement']['offered'])
        self.assertEqual({'claude', 'codex'}, set(verified['enforcement']['hosts']))
        others = (verified['codex'].get('ready') is True and verified['claude'].get('result') == 'verified'
                  and verified['claude_settings']['ready'])
        self.assertEqual(others, verified['ready'])

    def test_the_owner_tool_refuses_install_and_exceptions_in_one_plain_line(self):
        for argv in (['install'], ['exception-add', '--reason', 'r', '--end-condition', 'e']):
            with self.subTest(command=argv[0]):
                with mock.patch.object(enforce, 'owner_terminal', lambda *a, **k: None), \
                        mock.patch('sys.stderr') as err, mock.patch('sys.stdout') as out:
                    code = enforce.main(argv)
                self.assertEqual(2, code)
                written = ''.join(call.args[0] for call in err.write.call_args_list)
                self.assertEqual(NOT_OFFERED + '\n', written)
                self.assertEqual([], out.write.call_args_list)
        self.assertFalse(list((enforce.state_dir() or self.base / 'none').glob('policy*')))
        done = subprocess.run([PYTHON, '-I', '-B', '-S', str(ROOT / 'scripts' / 'enforce.py'), 'install'],
                              capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual((2, NOT_OFFERED + '\n', ''), (done.returncode, done.stderr, done.stdout))
        status = subprocess.run([PYTHON, '-I', '-B', '-S', str(ROOT / 'scripts' / 'enforce.py'), 'status'],
                                capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(0, status.returncode, status.stderr)
        self.assertIs(False, json.loads(status.stdout)['offered'])


@requirements('B0886R2-OFF2', why_not_scenario=WHY)
class EarlierTestInstallTests(ti.UmbrellaInstallTestsBase):
    def test_an_earlier_s53g_install_is_reported_with_its_rollback_and_left_as_it_is(self):
        with mock.patch.object(installer, 'ENFORCEMENT_OFFERED', True):  # an earlier 0.8.86 test build installed it
            self.assertTrue(self.install(apply=True)['ok'])
        ti.git(self.target, 'add', '.')
        ti.git(self.target, 'commit', '-qm', 'install packages')
        local = self.target / '.claude' / 'settings.local.json'
        self.assertTrue(guard_handlers(local))
        before = local.read_bytes()
        state = sorted(p.name for p in enforce.state_dir().iterdir())
        summary = self.install(apply=True)  # the 0.8.86 update
        self.assertTrue(summary['ok'], summary)
        self.assertEqual(before, local.read_bytes())  # never touched, never deleted
        self.assertEqual(state, sorted(p.name for p in enforce.state_dir().iterdir()))
        report = summary['enforcement']
        self.assertEqual('not_offered', report['action'])
        self.assertTrue(report['existing'])
        self.assertIn('enforce-rollback.sh', report['rollback'])
        self.assertIn(str(self.target), report['rollback'])
        self.assertTrue(report['rollback'].startswith('sh '))
        from setup_wizard import steps  # what setup shows the owner
        lines = steps.enforcement_lines(summary)
        self.assertTrue(any('not offered' in line for line in lines), lines)
        self.assertIn(report['rollback'], lines)


@requirements('B0886R2-OFF4', why_not_scenario='Reads the shipped documents and CI text.')
class HonestClaimTests(unittest.TestCase):
    BLOCKED = re.compile(r'(?i)agents? (?:working in this repository )?are (?:\w+ )?blocked|blocked from skipping|'
                         r'setup installs a blocking (?:orchestration )?guard')

    def test_no_document_claims_agents_are_blocked_and_each_says_s53g_is_off(self):
        changelog = (ROOT / 'CHANGELOG.md').read_text()
        current = changelog.split('- Package 0.8.85:')[0]
        for name, text in (('docs/security-model.md', (ROOT / 'docs/security-model.md').read_text()),
                           ('CONTRIBUTING.md', (ROOT / 'CONTRIBUTING.md').read_text()),
                           ('.github/workflows/ci.yml', (ROOT / '.github/workflows/ci.yml').read_text()),
                           ('CHANGELOG.md 0.8.86', current)):
            with self.subTest(document=name):
                self.assertIsNone(self.BLOCKED.search(text), name)
                self.assertIn('not active in 0.8.86', text)
        for name in ('docs/security-model.md', 'CONTRIBUTING.md', 'CHANGELOG.md'):
            text = (ROOT / name).read_text()
            with self.subTest(document=name):
                self.assertIn('accidental publication', text.lower())
                self.assertIn('temporary project guard', text)


if __name__ == '__main__':
    unittest.main()
