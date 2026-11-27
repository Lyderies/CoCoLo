"""S21 workspace preparation; real disposable Git repositories, no write-child launches."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements
from tests.support import TEMP_ROOT
from tests.test_hardened_git import REAL_GIT, fixture_git, folder_map as tree_map


PROJECT = 'prj_' + 'a' * 32
INSTANCE = 'b' * 32


def workspace():
    from codex_agents import workspace as module
    return module


class WorkspaceTests(unittest.TestCase):
    __why_not_scenario__ = ('Preparation is exercised through real disposable Git repositories and filesystem '
                            'effects; the full boxed write-run chain belongs to S28 and is not enabled here.')

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temp.cleanup)
        self.root = Path(os.path.realpath(temp.name))
        self.project = self.root / 'project'
        self.project.mkdir()
        fixture_git(self.project, 'init', '-q')
        (self.project / '.gitignore').write_text('ignored.txt\n')
        (self.project / 'ignored.txt').write_bytes(b'raw\r\n\x00data\n')
        (self.project / 'run.sh').write_bytes(b'#!/bin/sh\nexit 0\n')
        (self.project / 'run.sh').chmod(0o755)
        fixture_git(self.project, 'add', '-f', '.gitignore', 'ignored.txt', 'run.sh')
        # Preserve a raw CRLF blob, then add attributes that would convert it if export used Git add.
        (self.project / '.gitattributes').write_text('*.txt filter=trap text eol=crlf\n')
        fixture_git(self.project, 'add', '.gitattributes')
        fixture_git(self.project, 'commit', '-qm', 'PRIVATE OWNER HISTORY')
        self.base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.state = self.root / 'state'
        locks = self.state / 'projects' / PROJECT / 'launches'
        locks.mkdir(parents=True, mode=0o700)
        (locks / (INSTANCE + '.lock')).touch(mode=0o600)
        # Designated staging exists before owner metadata is sampled.
        (self.project / '.cocolo' / 'staging').mkdir(parents=True, mode=0o700)
        self.options = dict(project_root=self.project, base_commit=self.base, child_id='child-1',
                            state_root=self.state, project_id=PROJECT, instance=INSTANCE,
                            executable=REAL_GIT)

    def prepare(self, **options):
        return workspace().prepare_workspace(**(self.options | options))

    def good(self, result):
        self.assertTrue(result.ok, getattr(result, 'message', repr(result)))
        return result

    def owner_map(self):
        return {key: value for key, value in tree_map(self.project).items()
                if key != '.cocolo/staging' and not key.startswith('.cocolo/staging/')}

    @requirements('S21-1')
    def test_S21_1_committed_bytes_modes_and_manifest(self):
        expected = {name: (self.project / name).read_bytes()
                    for name in ('.gitignore', '.gitattributes', 'ignored.txt', 'run.sh')}
        (self.project / 'run.sh').write_text('owner dirty\n')
        (self.project / 'untracked').write_text('not exported')
        fixture_git(self.project, 'add', 'run.sh')
        result = self.good(self.prepare())
        self.assertEqual(set(expected), {entry.path for entry in result.manifest})
        for entry in result.manifest:
            raw = expected[entry.path]
            self.assertEqual(raw, (result.repo / entry.path).read_bytes())
            self.assertEqual((len(raw), hashlib.sha256(raw).hexdigest()), (entry.size, entry.sha256))
            mode = '100755' if entry.path == 'run.sh' else '100644'
            self.assertEqual(mode, entry.mode)
            self.assertEqual(0o755 if entry.path == 'run.sh' else 0o644,
                             stat.S_IMODE((result.repo / entry.path).stat().st_mode))
            self.assertEqual(raw, fixture_git(result.repo, 'show', 'HEAD:' + entry.path).stdout)
        self.assertEqual(b'', fixture_git(result.repo, 'status', '--porcelain').stdout)

    @requirements('S21-1')
    def test_S21_1_nested_git_and_metadata_sentinels_never_cross(self):
        # A forged ls-tree response represents names Git itself refuses to create.
        from codex_agents import hardened_git as hg
        real = hg.run_hardened_git
        blob = fixture_git(self.project, 'rev-parse', 'HEAD:run.sh').stdout.strip()
        evil = [b'.git/config', b'nested/.GiT/hooks/post-checkout', b'.GIT',
                b'.cocolo/staging/other/secret', b'a/.COCOLO/Staging/x']

        def read(executable, cwd, *args, **kwargs):
            result = real(executable, cwd, *args, **kwargs)
            if args[0] == 'ls-tree':
                result.stdout += b''.join(b'100644 blob ' + blob + b'\t' + name + b'\0' for name in evil)
            return result

        sentinel = b'OWNER METADATA SENTINEL'
        (self.project / '.git' / 'private-sentinel').write_bytes(sentinel)
        with mock.patch.object(hg, 'run_hardened_git', side_effect=read):
            result = self.good(self.prepare())
        self.assertFalse(any(part.casefold() == '.git' for e in result.manifest for part in Path(e.path).parts))
        self.assertEqual(4, len(result.manifest))
        self.assertFalse(any(sentinel in p.read_bytes() for p in result.path.rglob('*') if p.is_file()))

    @requirements('S21-1')
    def test_S21_1_unsafe_tree_entries_refused(self):
        from codex_agents import hardened_git as hg
        real = hg.run_hardened_git
        blob = fixture_git(self.project, 'rev-parse', 'HEAD:run.sh').stdout.strip()
        for number, (mode, name) in enumerate([(b'120000', b'link'), (b'160000', b'sub'),
                                               (b'100644', b'../escape'), (b'100644', b'RUN.sh')]):
            def read(executable, cwd, *args, **kwargs):
                result = real(executable, cwd, *args, **kwargs)
                if args[0] == 'ls-tree':
                    result.stdout += mode + b' blob ' + blob + b'\t' + name + b'\0'
                return result
            with self.subTest(name=name), mock.patch.object(hg, 'run_hardened_git', side_effect=read):
                result = self.prepare(child_id='unsafe-' + str(number))
                self.assertFalse(result.ok)
                self.assertEqual('workspace_tree_unsafe', result.reason)
                self.assertFalse((self.project / '.cocolo/staging' / ('unsafe-' + str(number))).exists())

    @requirements('S21-2')
    def test_S21_2_owner_unchanged_and_hardened_reads(self):
        from codex_agents import hardened_git as hg
        trap = self.root / 'trap'
        helper = self.root / 'helper'
        helper.write_text('#!/bin/sh\ntouch ' + str(trap) + '\nexit 1\n')
        helper.chmod(0o755)
        for key in ('core.fsmonitor', 'core.hooksPath', 'filter.trap.clean', 'filter.trap.smudge', 'diff.external'):
            fixture_git(self.project, 'config', key, str(helper))
        before = self.owner_map()
        with mock.patch.dict(os.environ, {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.fsmonitor',
                                         'GIT_CONFIG_VALUE_0': str(helper), 'GIT_DIR': '/no-such-repo'}), \
                mock.patch.object(hg, 'run_hardened_git', wraps=hg.run_hardened_git) as calls:
            result = self.good(self.prepare())
        for call in calls.call_args_list:
            self.assertNotIn(result.path, Path(call.args[1]).parents)
            self.assertIn(call.args[2], hg.READ_SUBCOMMANDS)
        (result.repo / 'run.sh').write_text('child edits')
        self.assertFalse(self.prepare(child_id='too-big', max_bytes=1).ok)
        self.assertTrue(workspace().remove_workspace(result, stopped=True).ok)
        self.assertEqual(before, self.owner_map())
        self.assertFalse(trap.exists())

    @requirements('S21-3')
    def test_S21_3_one_parentless_commit_without_owner_metadata(self):
        result = self.good(self.prepare())
        self.assertEqual(b'1\n', fixture_git(result.repo, 'rev-list', '--count', 'HEAD').stdout)
        commit = fixture_git(result.repo, 'cat-file', '-p', 'HEAD').stdout
        self.assertNotIn(b'parent ', commit)
        self.assertNotIn(b'PRIVATE OWNER HISTORY', commit)
        self.assertNotIn(self.base.encode(), commit)
        self.assertEqual(b'', fixture_git(result.repo, 'remote', '-v').stdout)
        self.assertFalse((result.repo / '.git/objects/info/alternates').exists())
        self.assertFalse((result.repo / '.git/hooks').exists())
        self.assertNotEqual(0, fixture_git(result.repo, 'cat-file', '-e', self.base, check=False).returncode)

    @requirements('S21-4')
    def test_S21_4_real_local_git_operations(self):
        repo = self.good(self.prepare()).repo
        path = repo / 'run.sh'
        original = path.read_bytes()
        path.write_text('first edit\n')
        self.assertIn(b' M run.sh', fixture_git(repo, 'status', '--porcelain').stdout)
        self.assertIn(b'+first edit', fixture_git(repo, 'diff', '--', 'run.sh').stdout)
        fixture_git(repo, 'restore', 'run.sh')
        self.assertEqual(original, path.read_bytes())
        path.write_text('stashed\n')
        fixture_git(repo, 'stash', 'push', '-qm', 'saved')
        self.assertEqual(original, path.read_bytes())
        self.assertIn(b'saved', fixture_git(repo, 'stash', 'list').stdout)
        fixture_git(repo, 'stash', 'pop', '-q')
        self.assertEqual('stashed\n', path.read_text())
        fixture_git(repo, 'branch', 'local-work')
        self.assertIn(b'local-work', fixture_git(repo, 'branch', '--list').stdout)
        fixture_git(repo, 'add', 'run.sh')
        self.assertIn(b'M  run.sh', fixture_git(repo, 'status', '--porcelain').stdout)
        fixture_git(repo, 'commit', '-qm', 'child change')
        self.assertEqual(b'child change\n', fixture_git(repo, 'log', '-1', '--format=%s').stdout)
        self.assertEqual(b'2\n', fixture_git(repo, 'rev-list', '--count', 'HEAD').stdout)
        self.assertEqual(b'', fixture_git(repo, 'status', '--porcelain').stdout)

    @requirements('S21-5')
    def test_S21_5_byte_file_listing_and_deadline_edges(self):
        total = sum((self.project / name).stat().st_size for name in
                    ('.gitignore', '.gitattributes', 'ignored.txt', 'run.sh'))
        self.good(self.prepare(max_bytes=total, max_files=4, child_id='edge'))
        for child, options, reason in [('bytes', {'max_bytes': total - 1}, 'workspace_too_large'),
                                       ('files', {'max_files': 3}, 'workspace_too_large'),
                                       ('listing', {'max_listing_bytes': 10}, 'workspace_too_large'),
                                       ('time', {'deadline': time.monotonic() - 1}, 'workspace_deadline')]:
            with self.subTest(child=child):
                result = self.prepare(child_id=child, **options)
                self.assertFalse(result.ok)
                self.assertEqual(reason, result.reason)
                self.assertTrue(result.message.endswith('.'))
                self.assertFalse((self.project / '.cocolo/staging' / child).exists())
        # Exercise the actual memory-fit admission site, not the argument validator.
        (self.project / 'large.bin').write_bytes(b'x' * 400_000)
        fixture_git(self.project, 'add', 'large.bin')
        fixture_git(self.project, 'commit', '-qm', 'larger snapshot')
        base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        result = self.prepare(base_commit=base, child_id='memory', memory_bytes=1_048_576)
        self.assertEqual('workspace_too_large', result.reason)
        self.assertIn('memory folder', result.message)
        self.assertFalse((self.project / '.cocolo/staging/memory').exists())

    @requirements('S21-5')
    def test_S21_5_staging_and_memory_spec(self):
        result = self.good(self.prepare(memory_bytes=8 * 1024 * 1024))
        self.assertEqual(self.project / '.cocolo/staging/child-1', result.path)
        self.assertEqual(result.path / 'repo', result.repo)
        self.assertEqual('/workspace:rw,size=8388608,mode=0700', result.memory_tmpfs)
        self.assertEqual('cocolo_write_workspace', json.loads((result.path / 'cocolo-owner.json').read_bytes())['kind'])
        self.assertEqual(0o700, stat.S_IMODE(result.path.stat().st_mode))
        self.assertEqual({'.gitignore', '.gitattributes', 'ignored.txt', 'run.sh'},
                         {e.path for e in result.manifest})

    @requirements('S21-5')
    def test_S21_5_unsafe_staging_refused(self):
        self.assertFalse(self.prepare(child_id='../escape').ok)
        result = self.good(self.prepare())
        before = tree_map(result.path)
        self.assertFalse(self.prepare().ok)
        self.assertEqual(before, tree_map(result.path))
        staging = self.project / '.cocolo/staging'
        staging.rename(self.project / '.cocolo/old-staging')
        staging.symlink_to(self.root, target_is_directory=True)
        self.assertFalse(self.prepare(child_id='symlink').ok)
        self.assertFalse((self.root / 'symlink').exists())

    @requirements('S21-6')
    def test_S21_6_checked_removal_and_retry(self):
        from codex_agents import health_workspaces as hw
        result = self.good(self.prepare())
        self.assertFalse(workspace().remove_workspace(result, stopped=False).ok)
        with mock.patch.object(hw, '_remove_tree', return_value=True):
            failed = workspace().remove_workspace(result, stopped=True)
        self.assertFalse(failed.ok)
        self.assertEqual('workspace_removal_failed', failed.reason)
        self.assertTrue((result.path / 'cocolo-owner.json').is_file())
        self.assertTrue(workspace().remove_workspace(result, stopped=True).ok)
        self.assertFalse(os.path.lexists(result.path))

    @requirements('S21-6')
    def test_S21_6_crash_retains_owner_proof(self):
        module = workspace()
        with mock.patch.object(module, '_materialize', side_effect=RuntimeError('simulated crash')):
            with self.assertRaises(RuntimeError):
                self.prepare()
        path = self.project / '.cocolo/staging/child-1'
        self.assertEqual('cocolo_write_workspace', json.loads((path / 'cocolo-owner.json').read_bytes())['kind'])

    @requirements('S21-7')
    def test_S21_7_history_requires_approval_and_record(self):
        module = workspace()
        result = self.good(self.prepare())
        self.assertFalse((result.path / 'history.txt').exists())
        rows = [{'subject': 'Selected change', 'body': 'Useful detail'}]
        for options, reason in [({}, 'history_approval_required'),
                                 ({'approved': True}, 'history_record_required'),
                                 ({'approved': True, 'record': lambda _: False}, 'history_record_required')]:
            reply = module.history_context(rows, **options)
            self.assertFalse(reply.ok)
            self.assertEqual(reason, reply.reason)
        records = []
        context = self.good(module.history_context(rows, approved=True, record=lambda r: records.append(r) or True))
        self.assertEqual([{'sha256': hashlib.sha256(context.text).hexdigest(), 'bytes': len(context.text)}], records)
        prepared = self.good(self.prepare(child_id='with-history', history=context))
        self.assertEqual(context.text, (prepared.path / 'history.txt').read_bytes())
        self.assertFalse((prepared.repo / 'history.txt').exists())

    @requirements('S21-8')
    def test_S21_8_history_sanitized_and_byte_edges(self):
        module = workspace()
        rows = [{'subject': 'Selected change', 'body': 'Author: Secret <x@y.test>\nUseful café\ncommit ' + 'c' * 40,
                 'author': 'SECRET', 'email': 'x@y.test', 'oid': self.base, 'remote': '/owner/private'}]
        context = self.good(module.history_context(rows, approved=True, record=lambda _: True))
        for private in (b'Secret', b'x@y.test', b'cccccccc', b'/owner/private', self.base.encode()):
            self.assertNotIn(private, context.text)
        self.assertIn('Useful café'.encode(), context.text)
        exact = len(context.text)
        raw_size = len(json.dumps(rows, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())
        self.good(module.history_context(rows, approved=True, record=lambda _: True, max_bytes=exact,
                                         max_input_bytes=raw_size))
        for options in ({'max_bytes': exact - 1}, {'max_input_bytes': raw_size - 1}):
            reply = module.history_context(rows, approved=True, record=lambda _: self.fail('recorded oversize'), **options)
            self.assertEqual('history_too_large', reply.reason)
        reply = module.history_context([{'subject': 'bad\x00text'}], approved=True, record=lambda _: True)
        self.assertEqual('history_unsafe', reply.reason)
