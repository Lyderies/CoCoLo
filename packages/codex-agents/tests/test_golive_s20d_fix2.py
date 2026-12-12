"""U17d final corrections: real filesystem layouts, no real engine or activation."""
import ast
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from codex_agents import container_runtime as cr, login_store as ls
from tests.test_container_runtime import RuntimeCase, option_values
from tests.test_golive_s20d import Layouts, child_view
from test_framework import requirements


class FixTests(RuntimeCase):
    __why_not_scenario__ = 'Real temporary layouts with fake engine read-back; activation stays off.'

    @requirements('GL-CON-3c', 'U17d-R2-M1')
    def test_nested_worktree_bind_cannot_unhide_host_paths(self):
        workspace = Path(self.workspace)
        Layouts.git_dir(workspace / '.git')
        Layouts.write(workspace / '.git/worktrees/w/gitdir', f'{self.root}/host/.git\n')
        Layouts.write(workspace / 'sub/.git', 'gitdir: ../.git/worktrees/w\n')
        result = self.launch()
        with self.subTest(check='refusal'):
            self.assert_refused(result, 'invalid_spec')
            self.assertIn('hidden or masked', result.message)
            self.assertNotIn(self.root, result.message)
        with self.subTest(check='before create'):
            self.assertFalse(self.podman.commands('create'))

    @requirements('GL-CON-3c', 'U17d-R2-M1')
    def test_bind_mask_conflicts_refuse_in_either_discovery_order(self):
        # Exercise both mask types, exact/descendant places, and both discovery orders.
        for kind in ('masks', 'hidden'):
            for relative in ('metadata', 'metadata/nested'):
                for mask_first in (False, True):
                    with self.subTest(kind=kind, relative=relative, mask_first=mask_first):
                        plan = {'binds': [], 'masks': [], 'hidden': []}
                        actions = [lambda: ls._mask(plan, kind, ('workspace', 'metadata')),
                                   lambda: ls._readonly(plan, 'workspace', Path(self.workspace) / relative,
                                                        Path(self.workspace))]
                        if not mask_first:
                            actions.reverse()
                        with self.assertRaisesRegex(ValueError, 'hidden or masked'):
                            for action in actions:
                                action()

    @requirements('GL-CON-3c', 'U17d-R2-M2')
    def test_metadata_paths_with_spaces_are_single_read_only_arguments(self):
        workspace = Path(self.workspace)
        Layouts.git_dir(workspace / 'my module/.git')
        Layouts.git_dir(workspace / '.git/modules/my module')
        Layouts.write(workspace / 'sub/.git', 'gitdir: ../.git/modules/my module\n')
        result = self.launch()
        self.assertIsInstance(result, cr.Launched, result)
        args = self.podman.commands('create')[-1]
        for relative in ('my module/.git', '.git/modules/my module'):
            self.assertIn(f'{workspace}/{relative}:/workspace/{relative}:ro', option_values(args, '--volume'))
        self.assertIn('/workspace/my module/.git/HEAD', child_view(args))

    @requirements('GL-CON-3c', 'U17d-R2-M2')
    def test_volume_delimiters_in_metadata_paths_still_refuse(self):
        for character in (':', ',', '\\'):
            with self.subTest(character=character):
                folder = Path(self.workspace) / ('module' + character) / '.git'
                folder.mkdir(parents=True)
                try:
                    result = self.launch()
                    self.assert_refused(result, 'invalid_spec')
                    self.assertFalse(self.podman.commands('create'))
                finally:
                    folder.rmdir()
                    folder.parent.rmdir()

    def safe_workspace(self):
        # These three tests isolate the real default entry/name limits from host load.
        # The production deadline and its separate elapsed-time regression stay unchanged.
        with mock.patch.object(ls, 'time', SimpleNamespace(monotonic=lambda: 1000.0)):
            return ls.safe_workspace(Path(self.workspace), Path(self.root) / 'owner',
                                     workspace_base=Path(self.root), state_root=Path(self.root) / 'state')

    @staticmethod
    def files(folder, count, width=8):
        folder.mkdir(parents=True, exist_ok=True)
        for index in range(count):
            # Empty real files, no fabricated directory entries or injected limits.
            fd = os.open(folder / str(index).zfill(width), os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(fd)

    @requirements('GL-CON-3b', 'U17d-M5', 'U17d-R2-M3')
    def test_default_entry_bound_stops_before_listing_the_rest(self):
        self.files(Path(self.workspace), 200_010)
        original = os.scandir
        listed = []

        class Counting:
            def __init__(self, path):
                self.inner = original(path)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()

            def __iter__(self):
                for entry in self.inner:
                    listed.append(entry.name)
                    yield entry

            def close(self):
                self.inner.close()

        with mock.patch.object(ls.os, 'scandir', Counting):
            with self.assertRaisesRegex(ValueError, 'more than 200000 entries') as caught:
                self.safe_workspace()
        self.assertNotIn(self.root, str(caught.exception))
        self.assertEqual(200_001, len(listed))

    @requirements('GL-CON-3b', 'U17d-M5', 'U17d-R2-M3')
    def test_default_name_byte_bound_refuses_real_files(self):
        self.files(Path(self.workspace), 66_053, width=254)
        with self.assertRaisesRegex(ValueError, 'more than 16777216 bytes of names') as caught:
            self.safe_workspace()
        self.assertNotIn(self.root, str(caught.exception))

    @requirements('GL-CON-3b', 'U17d-M5', 'U17d-R2-M3')
    def test_default_entry_budget_is_shared_with_outside_git_metadata(self):
        main, _private = Layouts.linked_worktree(Path(self.workspace), self.root)
        self.files(Path(self.workspace) / 'files', 100_001)
        self.files(main / '.git/objects/files', 100_001)
        with self.assertRaisesRegex(ValueError, 'more than 200000 entries') as caught:
            self.safe_workspace()
        self.assertNotIn(self.root, str(caught.exception))

    @requirements('U17d-R2-L2')
    def test_red_ledger_classifies_all_sixteen_fix1_methods(self):
        repo = Path(__file__).resolve().parents[3]
        status = (repo / 'docs/requirements/s26/STATUS-u17d.md').read_text()
        tree = ast.parse(Path(__file__).with_name('test_golive_s20d_fix1.py').read_text())
        methods = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                   and node.name.startswith('test_')]
        self.assertEqual(16, len(methods))
        for name in methods:
            rows = [line for line in status.splitlines() if line.startswith('| `' + name + '` |')]
            self.assertEqual(1, len(rows), name)
            self.assertRegex(rows[0], r'\| (behavioural|reconstructed/mock) \|')
        self.assertIn('11 + 4 + 1 = 16 distinct methods', status)
        self.assertIn('The historical never-red test cannot be identified.', status)
