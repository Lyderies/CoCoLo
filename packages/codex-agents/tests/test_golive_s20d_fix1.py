"""U17d FIX-R1: behavioural regressions, synthetic files and fake engines only."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from codex_agents import container_runtime as cr, login_store as ls
from tests.test_container_runtime import RuntimeCase, option_values
from tests.test_golive_s20d import Layouts, child_view
from test_framework import requirements


class FixTests(RuntimeCase):
    __why_not_scenario__ = 'Synthetic hostile layouts and fake engine read-back; no live containers.'

    def plan(self):
        return ls.workspace_plan(Path(self.workspace), Path(self.root) / 'owner',
                                 workspace_base=Path(self.root), state_root=Path(self.root) / 'state')

    def assert_refuses_plan(self):
        with self.assertRaises(ValueError) as caught:
            self.plan()
        self.assertNotIn(self.root, str(caught.exception))

    @requirements('GL-CON-3c', 'U17d-H1')
    def test_planted_gitdirs_require_repository_backlink_identity(self):
        workspace = Path(self.workspace)
        sibling = Path(self.root) / 'sibling'
        sibling.mkdir()
        Layouts.git_dir(Path(self.root) / 'other/.git')
        main, private = Layouts.linked_worktree(workspace, self.root)
        # Same text in a different .git inode is not the workspace's back-link.
        Layouts.write(Path(self.root) / 'forged/.git', (workspace / '.git').read_text())
        for label, target, backlink in (
            ('sibling', sibling, None),
            ('another project', Path(self.root) / 'other/.git', None),
            ('outside base', Path(self.root).parent, None),
            ('forged backlink', private, Path(self.root) / 'forged/.git'),
        ):
            with self.subTest(label=label):
                Layouts.write(workspace / '.git', f'gitdir: {target}\n')
                if backlink:
                    Layouts.write(private / 'gitdir', f'{backlink}\n')
                self.assert_refuses_plan()
        Layouts.write(private / 'gitdir', f'{workspace}/.git\n')
        self.assertTrue(self.plan().binds)

    @requirements('GL-CON-3c', 'U17d-M1')
    def test_writable_workspace_keeps_all_git_directories_read_only(self):
        workspace = Path(self.workspace)
        Layouts.submodules(workspace, self.root)
        # A separate, relative gitdir must also be overmounted read-only.
        Layouts.git_dir(workspace / 'metadata')
        Layouts.write(workspace / 'nested/.git', 'gitdir: ../metadata\n')
        result = self.launch(self.spec(workspace_writable=True))
        self.assertIsInstance(result, cr.Launched, result)
        volumes = option_values(self.podman.commands('create')[-1], '--volume')
        self.assertIn(f'{workspace}:{cr.WORKSPACE_TARGET}:rw', volumes)
        for relative in ('.git', 'metadata'):
            self.assertIn(f'{workspace}/{relative}:{cr.WORKSPACE_TARGET}/{relative}:ro', volumes)

    @requirements('GL-CON-3c', 'U17d-M2')
    def test_nested_module_worktree_backlinks_are_hidden(self):
        workspace = Path(self.workspace)
        _main, _private = Layouts.linked_worktree(workspace, self.root)
        Layouts.write(_main / '.git/modules/lib/worktrees/other/gitdir', f'{self.root}/elsewhere/.git\n')
        Layouts.write(workspace / 'nested/.git/modules/lib/worktrees/other/gitdir', f'{self.root}/other/.git\n')
        result = self.launch()
        self.assertIsInstance(result, cr.Launched, result)
        leaks = [path for path, raw in child_view(self.podman.commands('create')[-1]).items()
                 if self.root.encode() in raw]
        self.assertEqual([], leaks)

    @requirements('GL-CON-3c', 'U17d-M2')
    def test_symlink_targets_cannot_reveal_host_paths(self):
        workspace = Path(self.workspace)
        for target in (str(workspace / 'file'), '../other/file'):
            with self.subTest(target=target):
                (workspace / 'link').symlink_to(target)
                try:
                    self.assert_refuses_plan()
                finally:
                    (workspace / 'link').unlink()
        Layouts.write(workspace / 'file', 'ok')
        (workspace / 'link').symlink_to('file')
        self.assertEqual(workspace, self.plan().path)

    @requirements('GL-CON-3c', 'U17d-M2')
    def test_symlinked_worktree_registrations_refuse(self):
        workspace = Path(self.workspace)
        Layouts.git_dir(workspace / '.git')
        Layouts.write(workspace / '.git/registrations/other/gitdir', f'{self.root}/other/.git\n')
        (workspace / '.git/worktrees').symlink_to('registrations')
        self.assert_refuses_plan()

    @requirements('GL-CON-3c', 'U17d-H1')
    def test_backlink_rejects_replaced_workspace_git_file_inode(self):
        workspace = Path(self.workspace)
        Layouts.linked_worktree(workspace, self.root)
        original = ls._read_link
        replaced = False

        def replace_link(path, *args, **kwargs):
            nonlocal replaced
            value = original(path, *args, **kwargs)
            if Path(path).name == '.git' and not replaced:
                replaced = True
                temp = workspace / 'replacement'
                temp.write_bytes((workspace / '.git').read_bytes())
                os.replace(temp, workspace / '.git')
            return value

        with mock.patch.object(ls, '_read_link', replace_link):
            self.assert_refuses_plan()
        self.assertTrue(replaced)

    def limits(self, **changes):
        values = dict(depth=64, entries=200_000, name_bytes=16 * 1024 * 1024,
                      operations=200_000, link_bytes=16 * 1024 * 1024, seconds=5.0)
        values.update(changes)
        # This tests behaviour on the reviewed code, without depending on new constructor fields.
        return mock.patch.object(ls, 'WALK_LIMITS', SimpleNamespace(**values))

    @requirements('GL-CON-3b', 'U17d-M3', 'U17d-R2-L1')
    def test_link_reads_and_realpaths_share_an_operation_budget(self):
        workspace = Path(self.workspace)
        (workspace / 'metadata').mkdir()
        for index in range(8):
            Layouts.write(workspace / f'm{index}/.git', 'gitdir: ../metadata\n')
        # Directory opens + initial resolves + either link charge alone fit in 28; both exceed it.
        with self.limits(operations=28), mock.patch.object(ls, '_read_link', wraps=ls._read_link) as reads:
            with self.assertRaisesRegex(ValueError, 'path operation budget') as caught:
                self.plan()
            self.assertNotIn(self.root, str(caught.exception))
        self.assertGreater(reads.call_count, 0, 'the budget must reach the link-reading work')

    @requirements('GL-CON-3b', 'U17d-M3')
    def test_link_file_bytes_have_an_aggregate_budget(self):
        Layouts.linked_worktree(Path(self.workspace), self.root)
        with self.limits(link_bytes=10):
            self.assert_refuses_plan()

    @requirements('GL-CON-3b', 'U17d-M3')
    def test_elapsed_walk_deadline_refuses_plainly(self):
        Layouts.write(Path(self.workspace) / 'file', 'x')
        elapsed = [0.0]
        original = os.scandir

        def slow_scan(path):
            elapsed[0] = 6.0
            return original(path)

        with self.limits(seconds=5), mock.patch('time.monotonic', side_effect=lambda: elapsed[0]), \
                mock.patch.object(ls.os, 'scandir', slow_scan):
            self.assert_refuses_plan()

    @requirements('GL-CON-3b', 'U17d-M3')
    def test_mask_cap_stops_during_traversal(self):
        workspace = Path(self.workspace)
        for index in range(10):
            Layouts.write(workspace / f'm{index}/.git', f'gitdir: {self.root}/outside\n')
        with mock.patch.object(ls, 'MAX_REPOSITORY_MASKS', 2), mock.patch.object(
                ls, '_read_link', wraps=ls._read_link) as reads:
            self.assert_refuses_plan()
        self.assertLessEqual(reads.call_count, 3, 'must stop at the first excess mask')

    @requirements('GL-CON-3b', 'U17d-M3')
    def test_read_only_mount_cap_stops_during_walk(self):
        for index in range(5):
            (Path(self.workspace) / f'repo{index}/.git').mkdir(parents=True)
        with mock.patch.object(ls, 'MAX_REPOSITORY_MASKS', 2):
            self.assert_refuses_plan()
        with mock.patch.object(ls, 'MAX_REPOSITORY_MASKS', 10):
            self.assertEqual(Path(self.workspace), self.plan().path)

    @requirements('GL-CON-3c', 'U17d-M4')
    def test_docker_and_gitconfig_remain_credential_exclusions(self):
        workspace = Path(self.workspace)
        for name in ('.docker', '.gitconfig'):
            with self.subTest(name=name):
                Layouts.write(workspace / name, 'credential material')
                try:
                    self.assert_refuses_plan()
                finally:
                    (workspace / name).unlink()

    @requirements('GL-CON-3b', 'U17d-M5', 'U17d-R2-M3')
    def test_default_deep_walk_refuses_without_new_budget_api(self):
        folder = Path(self.workspace)
        for _ in range(66):
            folder /= 'd'
            folder.mkdir()
        with self.assertRaisesRegex(ValueError, 'too large to check'):
            ls.safe_workspace(Path(self.workspace), Path(self.root) / 'owner',
                              workspace_base=Path(self.root), state_root=Path(self.root) / 'state')

    @requirements('GL-CON-3c', 'U17d-L1')
    def test_tmpfs_masks_read_back_read_only_before_gate(self):
        Layouts.main_with_other_worktrees(Path(self.workspace), self.root)
        original = self.podman.__class__.__call__

        def writable_mask(engine, args, *positional, **kwargs):
            result = original(engine, args, *positional, **kwargs)
            if args[0] == 'exec' and '/proc/self/mountinfo' in args[-1]:
                data = json.loads(result.stdout)
                for target, value in data.items():
                    if target not in ('/tmp', cr.CONTAINER_HOME):
                        # Older probes omit the flag; both absent and explicitly false must refuse.
                        if len(value) > 2:
                            value[2] = False
                return cr.PodmanResult(0, json.dumps(data), '')
            return result

        with mock.patch.object(self.podman.__class__, '__call__', writable_mask):
            result = self.launch()
        self.assert_refused(result, 'start_check_failed')
        self.assertFalse([call for call in self.podman.commands('exec') if cr.GATE_FILE in call])

    @requirements('GL-CON-3b', 'U17d-L1')
    def test_directory_walk_uses_descriptors_instead_of_reopening_paths(self):
        (Path(self.workspace) / 'folder').mkdir()
        Layouts.write(Path(self.workspace) / 'folder/file', 'x')
        original = os.scandir
        seen = []

        def scan(path):
            seen.append(path)
            return original(path)

        with mock.patch.object(ls.os, 'scandir', scan):
            self.plan()
        self.assertTrue(seen)
        self.assertTrue(all(isinstance(path, int) for path in seen), 'every scanned directory must be pinned by fd')

    @requirements('GL-CON-3b', 'U17d-L1')
    def test_walk_refuses_a_directory_replaced_at_open(self):
        workspace = Path(self.workspace)
        (workspace / 'folder').mkdir()
        replacement = Path(self.root) / 'replacement'
        replacement.mkdir()
        original = os.open

        def swap(path, *args, **kwargs):
            if path == 'folder' and kwargs.get('dir_fd') is not None:
                (workspace / 'folder').rename(workspace / 'parked')
                replacement.rename(workspace / 'folder')
            return original(path, *args, **kwargs)

        with mock.patch.object(ls.os, 'open', swap):
            self.assert_refuses_plan()
