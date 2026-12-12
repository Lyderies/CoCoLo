"""S23 extraction from real S21 workspaces; no sockets or child Git execution."""
from __future__ import annotations

import base64
import contextlib
import dataclasses
import hashlib
import json
import os
import stat
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements
from tests.support import TEMP_ROOT
from tests.test_hardened_git import REAL_GIT, fixture_git, folder_map


def patch_out():
    from codex_agents import patch_out as module
    return module


class PatchOutTests(unittest.TestCase):
    __why_not_scenario__ = ('Real filesystem and Git extraction boundary; boxed checks, custody and landing '
                            'are later S24/S25/S28 and no write child is enabled.')

    def setUp(self):
        from codex_agents import workspace
        temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temp.cleanup)
        self.root = Path(os.path.realpath(temp.name))
        self.project = self.root / 'owner'
        self.project.mkdir()
        fixture_git(self.project, 'init', '-q')
        (self.project / 'note.txt').write_bytes(b'base\n')
        fixture_git(self.project, 'add', '.')
        fixture_git(self.project, 'commit', '-qm', 'base')
        self.base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.state = self.root / 'state'
        self.ws = workspace.prepare_workspace(project_root=self.project, base_commit=self.base,
                                              child_id='patch-child', state_root=self.state,
                                              project_id='prj_' + 'a' * 32, instance='b' * 32,
                                              executable=REAL_GIT)
        self.assertTrue(self.ws.ok, repr(self.ws))
        self.repo = self.ws.repo

    def extract(self, **options):
        return patch_out().extract_patch(self.ws, **(dict(project_root=self.project,
                    base_commit=self.base, stopped=True, executable=REAL_GIT) | options))

    def good(self, result):
        self.assertTrue(result.ok, repr(result))
        return result

    def refused(self, result, reason):
        self.assertFalse(result.ok, repr(result))
        self.assertEqual(reason, result.reason)
        self.assertFalse(hasattr(result, 'patch'))

    @requirements('S23-1', 'S23-8')
    def test_host_git_never_uses_child_metadata(self):
        from codex_agents import hardened_git as hg, git_plumbing
        module = patch_out()
        trap = self.root / 'trap'
        script = self.root / 'tripwire'
        script.write_text('#!/bin/sh\necho fired >> "' + str(trap) + '"\nexit 1\n')
        script.chmod(0o755)
        child_git = self.repo / '.git'
        (child_git / 'config').write_text('[include]\npath = ' + str(script) + '\n[core]\n'
                    'fsmonitor = ' + str(script) + '\nhooksPath = ' + str(script) + '\n')
        (child_git / 'objects' / 'info').mkdir(exist_ok=True)
        (child_git / 'objects' / 'info' / 'alternates').write_text(str(self.project / '.git' / 'objects') + '\n')
        (child_git / 'hooks').mkdir()
        (child_git / 'hooks' / 'post-checkout').write_bytes(script.read_bytes())
        (child_git / 'hooks' / 'post-checkout').chmod(0o755)
        (self.repo / 'note.txt').write_bytes(b'changed\n')
        owner_before, child_before = folder_map(self.project / '.git'), folder_map(child_git)
        calls = []
        original = git_plumbing._bounded_git_output

        def observed(argv, **kwargs):
            env = kwargs['env']
            cwd = Path(kwargs['cwd'])
            calls.append((cwd, argv[1]))
            if argv[-1] == 'version':
                self.assertFalse(any(arg.startswith(('--git-dir=', '--work-tree=')) for arg in argv))
                self.assertNotIn('GIT_DIR', env)
                self.assertNotIn('GIT_WORK_TREE', env)
            else:
                self.assertTrue(argv[1].startswith('--git-dir=/'))
                selected = Path(argv[1].split('=', 1)[1])
                self.assertFalse(selected == child_git or child_git in selected.parents)
            self.assertFalse(cwd == self.repo or self.repo in cwd.parents)
            if env.get('GIT_DIR'):
                self.assertFalse(Path(env['GIT_DIR']) == child_git or child_git in Path(env['GIT_DIR']).parents)
            self.assertNotIn('GIT_CONFIG_COUNT', env)
            self.assertNotIn('GIT_OBJECT_DIRECTORY', env)
            for key in ('GIT_CONFIG_SYSTEM', 'GIT_CONFIG_GLOBAL'):
                self.assertIn(env.get(key), (None, '/dev/null'))
            if env.get('GIT_ALTERNATE_OBJECT_DIRECTORIES'):
                self.assertEqual('"' + str(self.project / '.git' / 'objects') + '"',
                                 env['GIT_ALTERNATE_OBJECT_DIRECTORIES'])
            self.assertFalse(any(command in argv for command in
                                 ('hash-object', 'write-tree', 'apply', 'fetch', 'checkout', 'diff')))
            return original(argv, **kwargs)

        with mock.patch.object(git_plumbing, '_bounded_git_output', side_effect=observed), \
                mock.patch.dict(os.environ, {'GIT_DIR': str(child_git), 'GIT_WORK_TREE': str(self.repo),
                    'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.fsmonitor',
                    'GIT_CONFIG_VALUE_0': str(script), 'GIT_OBJECT_DIRECTORY': str(child_git / 'objects')}):
            result = self.good(self.extract())
        self.assertTrue(calls)
        self.assertFalse(trap.exists())
        self.assertEqual(owner_before, folder_map(self.project / '.git'))
        self.assertEqual(child_before, folder_map(child_git))
        self.assertIn(b'GIT binary patch', result.patch)
        with self.assertRaises(hg.GitCallRefused):
            hg.run_hardened_git(REAL_GIT, self.project, 'diff')
        self.assertIsInstance(module.OWNER_EXECUTABLE_ALLOWLIST, frozenset)

    @requirements('S23-2')
    def test_metadata_and_verifier_inputs_are_excluded(self):
        for path in ('nested/.GiT/config', 'checks/input.txt', '.cocolo/staging/other/trap'):
            target = self.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'password=neverimportthis')
        (self.repo / 'gitfile').mkdir()
        (self.repo / 'gitfile' / '.git').write_text('gitdir: /forbidden\n')
        (self.repo / 'note.txt').write_text('safe change\n')
        result = self.good(self.extract(verifier_inputs=('checks',)))
        self.assertEqual(['note.txt'], [entry.path for entry in result.manifest])
        self.assertNotIn(b'trap', result.patch)
        self.assertNotIn(b'checks', result.patch)
        self.assertNotIn(b'.git', result.patch.lower())

    @requirements('S23-3')
    def test_unsafe_file_types_refused(self):
        module = patch_out()
        target = self.repo / 'unsafe'
        target.symlink_to(self.project / 'note.txt')
        self.refused(self.extract(), 'patch_unsafe')
        target.unlink()
        os.link(self.repo / 'note.txt', target)
        self.refused(self.extract(), 'patch_unsafe')
        target.unlink()
        os.mkfifo(target)
        self.refused(self.extract(), 'patch_unsafe')
        target.unlink()
        # The sandbox forbids sockets/devices; inject their real stat type at the pinned boundary.
        original = module.os.stat
        for mode in (stat.S_IFSOCK, stat.S_IFCHR, stat.S_IFBLK):
            target.write_bytes(b'plain')

            def special(path, *args, **kwargs):
                info = original(path, *args, **kwargs)
                if path == 'unsafe':
                    values = list(info)
                    values[0] = mode | 0o600
                    return os.stat_result(values)
                return info

            with mock.patch.object(module.os, 'stat', side_effect=special):
                self.refused(self.extract(), 'patch_unsafe')
            target.unlink()
        self.good(self.extract())

    @requirements('S23-3')
    def test_file_and_directory_races_refused(self):
        module = patch_out()
        original = module.os.open
        fired = False

        def replaced(path, flags, *args, **kwargs):
            nonlocal fired
            if path == 'note.txt' and not fired:
                fired = True
                (self.repo / 'note.txt').unlink()
                (self.repo / 'note.txt').write_bytes(b'evil\n')
            return original(path, flags, *args, **kwargs)

        with mock.patch.object(module.os, 'open', side_effect=replaced):
            self.refused(self.extract(), 'patch_unsafe')
        self.assertTrue(fired)
        (self.repo / 'folder').mkdir()
        (self.repo / 'folder' / 'child.txt').write_bytes(b'child')
        fired = False

        def directory_swap(path, flags, *args, **kwargs):
            nonlocal fired
            if path == 'folder' and not fired:
                fired = True
                (self.repo / 'folder').rename(self.repo / 'moved')
                (self.repo / 'folder').mkdir()
            return original(path, flags, *args, **kwargs)

        with mock.patch.object(module.os, 'open', side_effect=directory_swap):
            self.refused(self.extract(), 'patch_unsafe')
        self.assertTrue(fired)

    @requirements('S23-3')
    def test_mutation_during_read_and_path_collisions_refused(self):
        module = patch_out()
        original = module.os.read
        changed = False

        def mutate(fd, amount):
            nonlocal changed
            data = original(fd, amount)
            if (data == b'base\n' and not changed
                    and os.fstat(fd).st_ino == (self.repo / 'note.txt').stat().st_ino):
                changed = True
                (self.repo / 'note.txt').write_bytes(b'evil\n')
            return data

        with mock.patch.object(module.os, 'read', side_effect=mutate):
            self.refused(self.extract(), 'patch_unsafe')
        self.assertTrue(changed)
        (self.repo / 'bad:name').write_bytes(b'bad')
        self.refused(self.extract(), 'patch_unsafe')

    @requirements('S23-4')
    def test_size_edges_and_capacity_recovery(self):
        (self.repo / 'note.txt').write_bytes(b'12345')
        self.good(self.extract(max_files=1, max_file_bytes=5, max_total_bytes=5))
        for options in (dict(max_files=0), dict(max_file_bytes=4), dict(max_total_bytes=4)):
            self.refused(self.extract(**options), 'patch_too_large')
            self.good(self.extract(max_files=1, max_file_bytes=5, max_total_bytes=5))
        (self.repo / 'extra.txt').write_bytes(b'x')
        self.refused(self.extract(max_files=1), 'patch_too_large')
        self.good(self.extract(max_files=2, max_total_bytes=6))
        self.refused(self.extract(max_files=2, max_total_bytes=5), 'patch_too_large')
        for key, value in (('max_files', 2001), ('max_file_bytes', 4 * 1048576 + 1),
                           ('max_total_bytes', 16 * 1048576 + 1)):
            self.refused(self.extract(**{key: value}), 'patch_too_large')

    @requirements('S23-4')
    def test_patch_and_envelope_edges(self):
        (self.repo / 'note.txt').write_bytes(bytes(range(256)))
        result = self.good(self.extract())
        self.good(self.extract(max_patch_bytes=len(result.patch), max_envelope_bytes=len(result.envelope)))
        self.refused(self.extract(max_patch_bytes=len(result.patch) - 1), 'patch_too_large')
        self.refused(self.extract(max_envelope_bytes=len(result.envelope) - 1), 'patch_too_large')
        self.good(self.extract())

    @requirements('S23-4')
    def test_walk_and_deadline_bounds(self):
        module = patch_out()
        for i in range(3):
            (self.repo / str(i)).mkdir()
        with mock.patch.object(module, 'MAX_ENTRIES', 4):
            self.good(self.extract())
        with mock.patch.object(module, 'MAX_ENTRIES', 3):
            self.refused(self.extract(), 'patch_too_large')
        self.refused(self.extract(deadline=time.monotonic() - 1), 'patch_deadline')
        self.good(self.extract())

    @requirements('S23-5')
    def test_planted_secrets_refused_without_echo(self):
        secrets = (b'sk-' + b'A' * 32, b'password=syntheticvalue',
                   b'-----BEGIN OPENSSH PRIVATE KEY-----\nsynthetic\n',
                   b'\0ghp_' + b'B' * 32)
        for secret in secrets:
            (self.repo / 'note.txt').write_bytes(secret)
            result = self.extract()
            self.refused(result, 'patch_secret')
            self.assertNotIn(secret.decode('latin1'), repr(result))
        with mock.patch.dict(os.environ, {'S23_SECRET': 'planted-host-value'}):
            (self.repo / 'note.txt').write_bytes(b'planted-host-value')
            self.refused(self.extract(), 'patch_secret')
        (self.repo / 'note.txt').write_bytes(b'safe\n')
        self.good(self.extract())

    @requirements('S23-6', 'S23-7')
    def test_agent_settings_always_denied_and_cocolo_editable(self):
        module = patch_out()
        for path in ('.claude/settings.json', '.codex/config.toml', '.mcp.json', 'CLAUDE.md',
                     'nested/AGENTS.override.md', 'nested/ClAuDe.local.md'):
            target = self.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'plain')
            with mock.patch.object(module, 'OWNER_EXECUTABLE_ALLOWLIST', frozenset({path})):
                self.refused(self.extract(), 'patch_agent_config')
            target.unlink()
        target = self.repo / '.cocolo' / 'project.json'
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(b'{"setting":true}\n')
        result = self.good(self.extract())
        self.assertIn('.cocolo/project.json', [entry.path for entry in result.manifest])

    @requirements('S23-7')
    def test_runs_code_later_requires_owner_list(self):
        module = patch_out()
        self.assertEqual(frozenset(), module.OWNER_EXECUTABLE_ALLOWLIST)
        for path, data, mode in (('run', b'plain', 0o755), ('script', b'#!/bin/sh\nexit 0\n', 0o644),
                                 ('Makefile', b'all:\n', 0o644), ('package.json', b'{}', 0o644),
                                 ('.github/workflows/check.yml', b'name: check', 0o644),
                                 ('x.pth', b'plain', 0o644), ('conftest.py', b'plain', 0o644)):
            target = self.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(mode)
            denied = self.extract()
            self.refused(denied, 'patch_owner_list')
            self.assertIn('owner executable allow-list', denied.message)
            with mock.patch.object(module, 'OWNER_EXECUTABLE_ALLOWLIST', frozenset({path})):
                self.good(self.extract())
            target.unlink()

    @requirements('S23-8')
    def test_envelope_binds_base_manifest_and_patch(self):
        module = patch_out()
        (self.repo / 'note.txt').unlink()
        (self.repo / 'binary.dat').write_bytes(bytes(range(256)) + b'\r\n')
        (self.repo / 'space name.txt').write_bytes(b'hello\n')
        owner = folder_map(self.project / '.git')
        result = self.good(self.extract())
        self.assertEqual(self.base, result.base_commit)
        self.assertEqual(hashlib.sha256(result.patch).hexdigest(), result.patch_digest)
        manifest = [dataclasses.asdict(entry) for entry in result.manifest]
        canonical = json.dumps(manifest, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
        self.assertEqual(hashlib.sha256(canonical).hexdigest(), result.manifest_digest)
        raw = json.loads(result.envelope)
        self.assertEqual(result.patch, base64.b64decode(raw['patch']))
        self.assertEqual(result.manifest_digest, raw['manifest_digest'])
        self.assertEqual(result.envelope, self.good(self.extract()).envelope)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.patch = b'tamper'
        # Independent ordinary Git oracle, solely in a throwaway repository.
        oracle = self.root / 'oracle'
        fixture_git(self.root, 'clone', '-q', '--no-hardlinks', str(self.project), str(oracle))
        patch_file = self.root / 'out.patch'
        patch_file.write_bytes(result.patch)
        fixture_git(oracle, 'apply', '--binary', str(patch_file))
        self.assertFalse((oracle / 'note.txt').exists())
        for entry in result.manifest:
            self.assertEqual((self.repo / entry.path).read_bytes(), (oracle / entry.path).read_bytes())
        self.assertEqual(owner, folder_map(self.project / '.git'))
        bad = dataclasses.replace(self.ws, manifest=())
        self.refused(module.extract_patch(bad, project_root=self.project, base_commit=self.base,
                                         stopped=True, executable=REAL_GIT), 'patch_base_mismatch')

    @requirements('S23-8')
    def test_unstopped_or_forged_workspace_refused(self):
        module = patch_out()
        self.refused(self.extract(stopped=False), 'patch_workspace_unproven')
        bad = dataclasses.replace(self.ws, _issuer=(object(), os.getpid()))
        self.refused(module.extract_patch(bad, project_root=self.project, base_commit=self.base,
                                         stopped=True, executable=REAL_GIT), 'patch_workspace_unproven')
        self.refused(self.extract(base_commit='HEAD'), 'patch_base_mismatch')
        self.refused(self.extract(project_root=self.repo), 'patch_workspace_unproven')
        self.refused(self.extract(verifier_inputs=('../escape',)), 'patch_unsafe')

    @requirements('S23-1')
    def test_owner_config_cannot_include_child_metadata(self):
        # A local config include is read even by hardened read-only Git. Extraction
        # must use its own config, rather than opening either project's config.
        (self.repo / '.git' / 'config').write_bytes(b'not a git config\n')
        with (self.project / '.git' / 'config').open('a') as handle:
            handle.write('[include]\npath = ' + str(self.repo / '.git' / 'config') + '\n')
        (self.repo / 'note.txt').write_bytes(b'candidate\n')
        self.good(self.extract())

    @requirements('S23-2', 'S23-6', 'S23-7', 'S23-8')
    def test_base_exclusions_and_protected_deletions(self):
        from codex_agents import workspace
        for path in ('checks/input.txt', 'AGENTS.md', 'Makefile'):
            target = self.project / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'plain\n')
        fixture_git(self.project, 'add', 'checks', 'AGENTS.md', 'Makefile')
        fixture_git(self.project, 'commit', '-qm', 'protected fixture')
        self.base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.ws = workspace.prepare_workspace(project_root=self.project, base_commit=self.base,
                                              child_id='with-protected', state_root=self.state,
                                              project_id='prj_' + 'a' * 32, instance='b' * 32,
                                              executable=REAL_GIT)
        self.assertTrue(self.ws.ok, repr(self.ws))
        self.repo = self.ws.repo
        (self.repo / 'checks' / 'input.txt').write_bytes(b'password=childsecret')
        allowed = self.good(self.extract(verifier_inputs=('checks',)))
        self.assertEqual(b'', allowed.patch)
        self.assertNotIn('checks/input.txt', [entry.path for entry in allowed.manifest])
        (self.repo / 'AGENTS.md').unlink()
        self.refused(self.extract(verifier_inputs=('checks',)), 'patch_agent_config')
        (self.repo / 'AGENTS.md').write_bytes(b'plain\n')
        (self.repo / 'Makefile').unlink()
        self.refused(self.extract(verifier_inputs=('checks',)), 'patch_owner_list')

    @requirements('S23-3', 'S23-4')
    def test_path_depth_edges_and_normalization_collisions(self):
        module = patch_out()
        target = self.repo / 'd' / 'file'
        target.parent.mkdir()
        target.write_bytes(b'plain')
        with mock.patch.object(module, 'MAX_DEPTH', 2), mock.patch.object(module, 'MAX_PATH_BYTES', 8):
            self.good(self.extract())  # note.txt = 8 bytes, d/file has two components
        with mock.patch.object(module, 'MAX_DEPTH', 1):
            self.refused(self.extract(), 'patch_unsafe')
        with mock.patch.object(module, 'MAX_PATH_BYTES', 7):
            self.refused(self.extract(), 'patch_unsafe')
        self.good(self.extract())
        original = module.os.scandir

        @contextlib.contextmanager
        def collision(fd):
            if isinstance(fd, int) and os.fstat(fd).st_ino == self.repo.stat().st_ino:
                yield [types.SimpleNamespace(name=name) for name in ('note.txt', 'NOTE.txt')]
            else:
                with original(fd) as listing:
                    yield listing

        with mock.patch.object(module.os, 'scandir', side_effect=collision):
            self.refused(self.extract(), 'patch_unsafe')

    @requirements('S23-1', 'S23-3')
    def test_owner_gitfile_and_alternates_refused_before_git_reads(self):
        module = patch_out()
        info = self.project / '.git' / 'objects' / 'info'
        (info / 'alternates').write_text(str(self.repo / '.git' / 'objects') + '\n')
        self.refused(self.extract(), 'patch_unsafe')
        (info / 'alternates').unlink()
        (self.project / '.git').rename(self.project / 'saved-metadata')
        (self.project / '.git').write_text('gitdir: ' + str(self.repo / '.git') + '\n')
        with mock.patch.object(module.hg, 'run_hardened_git',
                               side_effect=AssertionError('no metadata discovery via Git')):
            self.refused(self.extract(), 'patch_unsafe')

    @requirements('S23-7', 'S23-8')
    def test_binary_modification_empty_files_and_modes_apply_exactly(self):
        module = patch_out()
        (self.repo / 'note.txt').write_bytes(b'\x00\xff\r\n' * 100)
        (self.repo / 'note.txt').chmod(0o755)
        (self.repo / 'empty').write_bytes(b'')
        (self.repo / 'unicode-\u00e9.txt').write_bytes(b'raw\r\n')
        self.refused(self.extract(), 'patch_owner_list')
        with mock.patch.object(module, 'OWNER_EXECUTABLE_ALLOWLIST', frozenset({'note.txt'})):
            result = self.good(self.extract())
        oracle = self.root / 'binary-oracle'
        fixture_git(self.root, 'clone', '-q', '--no-hardlinks', str(self.project), str(oracle))
        patch_file = self.root / 'binary.patch'
        patch_file.write_bytes(result.patch)
        fixture_git(oracle, 'apply', '--binary', str(patch_file))
        for entry in result.manifest:
            self.assertEqual((self.repo / entry.path).read_bytes(), (oracle / entry.path).read_bytes())
            self.assertEqual(entry.mode == '100755', bool((oracle / entry.path).stat().st_mode & 0o111))
        # Mode-only record is also a complete valid Git patch.
        (self.repo / 'note.txt').write_bytes(b'base\n')
        with mock.patch.object(module, 'OWNER_EXECUTABLE_ALLOWLIST', frozenset({'note.txt'})):
            result = self.good(self.extract())
        fixture_git(oracle, 'reset', '--hard', self.base)
        fixture_git(oracle, 'clean', '-fd')
        patch_file.write_bytes(result.patch)
        fixture_git(oracle, 'apply', '--binary', str(patch_file))
        self.assertTrue((oracle / 'note.txt').stat().st_mode & 0o111)


    @requirements('S23-4a')
    def test_builder_patch_ceiling_and_forward_only_literals(self):
        m = patch_out()
        self.assertEqual(m.hg.MAX_PATCH_BYTES, m.MAX_PATCH_BYTES)
        self.assertEqual(4 * ((m.MAX_PATCH_BYTES + 2) // 3) + m.MAX_MANIFEST_BYTES, m.MAX_ENVELOPE_BYTES)
        (self.repo / 'note.txt').write_bytes(b'changed')
        result = self.good(self.extract())
        self.assertEqual(1, result.patch.count(b'literal '))
        built = m.hg.build_candidate_tree(project_root=self.project, store=self.root / 'store',
                                         base_commit=self.base, patch=result.patch, executable=REAL_GIT)
        self.assertTrue(built.ok, repr(built))
        self.refused(self.extract(max_patch_bytes=m.hg.MAX_PATCH_BYTES + 1), 'patch_too_large')

    @requirements('S23-7a')
    def test_review_code_running_paths_share_policy_table(self):
        m = patch_out()
        paths = ('.yarn/releases/yarn-4.cjs', '.yarn/plugins/plugin.cjs', '.pnp.cjs', '.pnp.loader.mjs',
                 '.forgejo/workflows/check.yml', '.gitea/workflows/check.yml', '.woodpecker.yml',
                 '.woodpecker/check.yaml', 'appveyor.yml', '.appveyor.yml', '.cirrus.yml',
                 'mise.toml', '.mise.toml', 'flake.nix', 'shell.nix', 'custom.nix', 'devbox.json',
                 'docker-compose.yml', 'docker-compose.yaml', 'compose.yaml', 'compose.yml',
                 'compose.override.yaml', 'docker-compose.prod.yml', 'Vagrantfile', 'Procfile',
                 '.lefthook/pre-commit/run', 'hatch_build.py', 'build/options.cmake',
                 '.zed/tasks.json', '.nvim.lua', 'node_modules/.bin/tool')
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue(m.gate_policy._conditional(tuple(path.split('/'))))
                target = self.repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b'plain')
                try:
                    self.refused(self.extract(), 'patch_owner_list')
                    with mock.patch.object(m, 'OWNER_EXECUTABLE_ALLOWLIST', frozenset({path})):
                        self.good(self.extract())
                finally:
                    target.unlink()

    @requirements('S23-6a')
    def test_agents_and_other_client_paths_cannot_be_allowlisted(self):
        m = patch_out()
        for path in ('.agents/skills/custom/SKILL.md', 'nested/.AGENTS/skills/x', 'GEMINI.md',
                     '.gemini/settings.json', '.cursor/mcp.json'):
            with self.subTest(path=path):
                target = self.repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b'plain')
                try:
                    with mock.patch.object(m, 'OWNER_EXECUTABLE_ALLOWLIST', frozenset({path})):
                        self.refused(self.extract(), 'patch_agent_config')
                finally:
                    target.unlink()

    @requirements('S23-5a')
    def test_only_new_secret_match_counts_refuse(self):
        m = patch_out()
        secret = b'sk-' + b'A' * 32
        for old, new in ((secret, b''), (secret + b'\nold', secret + b'\nnew'),
                         (secret + b'\n' + secret, secret)):
            m._scan_secret('note.txt', old, new)
        with self.assertRaises(m._Stop) as caught:
            m._scan_secret('note.txt', secret, secret + b'\n' + secret)
        self.assertEqual('patch_secret', caught.exception.refusal.reason)
        from codex_agents import workspace
        (self.project / 'note.txt').write_bytes(secret)
        fixture_git(self.project, 'commit', '-qam', 'fixture secret')
        self.base = fixture_git(self.project, 'rev-parse', 'HEAD').stdout.decode().strip()
        self.ws = self.good(workspace.prepare_workspace(project_root=self.project, base_commit=self.base,
                           child_id='secret-removal', state_root=self.state, project_id='prj_' + 'a' * 32,
                           instance='b' * 32, executable=REAL_GIT))
        self.repo = self.ws.repo
        (self.repo / 'note.txt').unlink()
        self.good(self.extract())

    @requirements('S23-5b')
    def test_ordinary_code_and_prose_are_not_credentials(self):
        for text in (b'token = tokenize(text)', b'password=os.environ[name]',
                     b'The secret: bananas are yellow', b'token = "ordinary words in a sentence"'):
            with self.subTest(text=text):
                (self.repo / 'note.txt').write_bytes(text)
                self.good(self.extract())
        for text in (b'password="syntheticvalue"', b'password=syntheticvalue'):
            (self.repo / 'note.txt').write_bytes(text)
            self.refused(self.extract(), 'patch_secret')

    @requirements('S23-5c')
    def test_long_base64_and_hex_literal_secrets_refuse(self):
        m = patch_out()
        secret = b'sk-' + b'Z' * 32
        for literal in (base64.b64encode(secret), secret.hex().encode()):
            with self.subTest(encoding=literal):
                text = b'data = "' + literal + b'"'
                (self.repo / 'note.txt').write_bytes(text)
                self.refused(self.extract(), 'patch_secret')
                m._scan_secret('note.txt', text, text + b'\n# changed')
        (self.repo / 'note.txt').write_bytes(b'data = "' + base64.b64encode(b'ordinary text' * 4) + b'"')
        self.good(self.extract())

    @requirements('S23-8b')
    def test_verifier_inputs_digest_distinguishes_fullwidth_slash(self):
        (self.repo / 'note.txt').write_bytes(b'changed')
        one = json.loads(self.good(self.extract(verifier_inputs=('a\uff0fb',))).envelope)
        two = json.loads(self.good(self.extract(verifier_inputs=('a/b',))).envelope)
        self.assertNotEqual(one['verifier_inputs_digest'], two['verifier_inputs_digest'])

    @requirements('S23-8a')
    def test_envelope_binds_child_workspace_verifier_and_policy(self):
        m = patch_out()
        (self.repo / 'note.txt').write_bytes(b'changed')
        raw = json.loads(self.good(self.extract(verifier_inputs=('Checks', 'checks', 'other'))).envelope)
        self.assertEqual('patch-child', raw['child_id'])
        self.assertEqual(list(self.ws.identity), raw['workspace_identity'])
        self.assertEqual(hashlib.sha256(m._json([['checks'], ['other']])).hexdigest(), raw['verifier_inputs_digest'])
        self.assertEqual(hashlib.sha256(m._json([])).hexdigest(), raw['allowlist_digest'])
        with mock.patch.object(m, 'OWNER_EXECUTABLE_ALLOWLIST', frozenset({'z', 'a'})):
            changed = json.loads(self.good(self.extract(verifier_inputs=('other', 'CHECKS'))).envelope)
        self.assertEqual(raw['verifier_inputs_digest'], changed['verifier_inputs_digest'])
        self.assertEqual(hashlib.sha256(m._json(['a', 'z'])).hexdigest(), changed['allowlist_digest'])
        self.assertNotEqual(raw['allowlist_digest'], changed['allowlist_digest'])
        self.assertNotEqual(raw['verifier_inputs_digest'],
                            json.loads(self.good(self.extract()).envelope)['verifier_inputs_digest'])

    @requirements('S23-3a')
    def test_swapped_fifo_opens_nonblocking_and_fstats_before_read(self):
        m = patch_out()
        original_open, original_read = os.open, os.read
        swapped = []
        def swap(name, flags, *args, **kwargs):
            if name == 'note.txt' and not swapped:
                self.assertTrue(flags & os.O_NONBLOCK)
                self.assertTrue(flags & os.O_NOFOLLOW)
                (self.repo / name).unlink()
                os.mkfifo(self.repo / name)
                fd = original_open(name, flags, *args, **kwargs)
                swapped.append(fd)
                return fd
            return original_open(name, flags, *args, **kwargs)
        def read(fd, size):
            self.assertNotIn(fd, swapped, 'read must follow type/identity validation')
            return original_read(fd, size)
        with mock.patch.object(m.os, 'open', side_effect=swap), \
                mock.patch.object(m.os, 'read', side_effect=read):
            self.refused(self.extract(), 'patch_unsafe')
        self.assertEqual(1, len(swapped))

    @requirements('S23-4c')
    def test_excluded_names_have_separate_bounded_count(self):
        m = patch_out()
        (self.repo / 'skip-a').write_bytes(b'ignored')
        (self.repo / 'skip-b').write_bytes(b'ignored')
        with mock.patch.object(m, 'MAX_ENTRIES', 3):
            self.good(self.extract(verifier_inputs=('skip-a', 'skip-b')))
        with mock.patch.object(m, 'MAX_ENTRIES', 2):
            self.refused(self.extract(verifier_inputs=('skip-a', 'skip-b')), 'patch_too_large')
        self.good(self.extract(verifier_inputs=('skip-a', 'skip-b')))

    @requirements('S23-6b')
    def test_env_gitmodules_and_merge_temp_specific_refusals(self):
        for path, message in (('.env.production', '.env'), ('.gitmodules', '.gitmodules'),
                              ('nested/.cocolo-merge-temp', '.cocolo-merge-')):
            with self.subTest(path=path):
                target = self.repo / path
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(b'plain')
                try:
                    result = self.extract()
                    self.refused(result, 'patch_unsafe')
                    self.assertIn(message, result.message)
                finally:
                    target.unlink()

if __name__ == '__main__':
    unittest.main()


class AuditA1PatchOutTests(unittest.TestCase):
    """Audit A1 (docs/requirements/audit-a1/REQUIREMENTS.md, AUDA1-M3)."""

    __why_not_scenario__ = ('One boundary check of the private temporary repository against the real project '
                            'folder; the extraction scenario is PatchOutTests.')

    setUp = PatchOutTests.setUp

    @requirements('AUDA1-M3')
    def test_AUDA1_M3_case_variant_temporary_folder_inside_project_refused(self):
        module = patch_out()
        variant = Path(str(self.project.parent) + '/' + self.project.name.upper())
        if not variant.exists():
            self.skipTest('this disk is case-sensitive: no case-variant spelling of the project exists')
        inside = variant / 'tmp-inside'
        inside.mkdir()
        project_fd = os.open(self.project, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with mock.patch.object(tempfile, 'tempdir', str(inside)):
                with self.assertRaises(module._Stop) as stopped:
                    with module._base_repository(self.project, project_fd, self.base):
                        pass
        finally:
            os.close(project_fd)
        self.assertEqual('patch_unsafe', stopped.exception.refusal.reason)
        self.assertEqual([], list((self.project / 'tmp-inside').iterdir()))
