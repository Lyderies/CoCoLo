"""S26 go-live U6a (GL-STORE-1): the protected runner store.

The store is `<owner state>/projects/<project id>/runner/`, resolved from the host project registry (never from a
pointer the project writes), created owner-only outside the project, written only under ONE shared lock and only from
its fixed anchor. A container mount plan that reaches the store, a sibling (the launch journal, the network authority
records, ...) or an ancestor, by path or by inode, is refused, and so is an incomplete engine or VM inspection.

Nothing here switches anything on: the `runner_store` gate stays in ACTIVATION_BLOCKERS and no engine is used (the
inspections below are what podman would answer, built by hand).
"""
import ast
import contextlib
import fnmatch
import inspect
import json
import os
import fcntl
import resource
import subprocess
from pathlib import Path
import sys
import tempfile
import time
import types
import threading
import unittest
from unittest import mock

import tests.support  # noqa: F401  (puts the installed orchestration package on the path)
from tests.support import TEMP_ROOT
from test_framework import requirements

from codex_agents import container_launch, runner_policy, runner_records, runner_store
from codex_agents.container_runtime import MachineState, Refusal, podman_mount_tag
from codex_agents.learning_store import LearningLedger, LearningState

PACKAGE = Path(runner_store.__file__).parent
# The modules that read or write the round-1 runner records under <project>/.orch.
RECORD_MODULES = sorted([*(path for path in PACKAGE.glob('runner*.py') if path.name != 'runner_store.py'),
                         PACKAGE / 'spiral_records.py', PACKAGE / 'orch_goal.py'])   # the store itself is not round 1
# String constants in those modules that look like file names but are not runner records, each with its reason.
NOT_RECORDS = {
    '*.*.*.tmp': 'the exclusive temp name of an atomic write (%s.%d.%s.tmp), never a record',
    '.gen-*.tmp': "spiral_records' exclusive temp name of a generation publish, never a record",
    '.orch': 'the legacy records folder itself (its contents are inventoried)',
    'runner-policy.json': 'U6b owner-only policy; no legacy project file exists to migrate',
    '*.jsonl': "orch_goal's key + '.jsonl' name builder (the names, orch_goal.JSONL, are checked below)",
    '.tmp': 'temp-name suffix',
    '.lock': 'a suffix test in spiral_records (names ending in .lock are refused as project paths)',
    '.json': 'a suffix in a name builder (the full names are inventoried)',
    '.jsonl': 'a suffix in a name builder (the full names are inventoried)',
    '.md': 'a suffix in a name builder (the full names are inventoried)',
    'index.lock': "git's own index lock in the project repository, read as a safe-point hint",
    '.git': "the Git metadata entry, inspected only for safe-point markers, never a runner record",
    'README': 'the migration tombstone left in the legacy project folder, never a runner record',
    'cli.py': 'the installed CLI the runner runs, not a record',
}
# Scanned fragments of a name built from a folder name, mapped to the one name the code builds: runner_archive.upgrade
# runs on .orch only (`.orch-before-s32.json` beside it) and orch_goal backs up its `goal` folder.
BUILT_NAMES = {
    '-before-s32.json': '.orch-before-s32.json',
    '*-before-s32.json': '.orch-before-s32.json',
    '-before-s36b.json': 'goal-before-s36b.json',
}


def scanned_record_names():
    """{name pattern: [module, ...]} of every record-like file name the record modules build: string constants with a
    record extension, the right side of a `/` path join, and marker names given to _marker/_unmark/_touch; a
    %-format or a joined name becomes a glob (`h-%04d.json` -> `h-*.json`, `'GOAL-' + gid + '.md'` -> `GOAL-*.md`)."""
    import re
    shaped = re.compile(r'^[A-Za-z0-9_.*%-]+\.(json|jsonl|lock|pid|md|tmp)$')

    def pattern(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return re.sub(r'%[-0-9.]*[sdif]', '*', node.value)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return (pattern(node.left) or '*') + '/' + (pattern(node.right) or '*')
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            if isinstance(node.op, ast.Mod):
                return pattern(node.left)
            left, right = pattern(node.left), pattern(node.right)
            return (left if left is not None else '*') + (right if right is not None else '*')
        if isinstance(node, ast.JoinedStr):
            return ''.join(part.value if isinstance(part, ast.Constant) else '*' for part in node.values)
        return None

    found = {}
    for path in RECORD_MODULES:
        tree = ast.parse(path.read_text(encoding='utf-8'))
        directory_joins = set()
        if path.name == 'runner_check_authority.py':
            directory_calls = {
                # The binding reader takes the orchestration directory of the verified runtime copy.
                "host_commands.runtime_binding(runtime / '.codex/orchestration')",
                # The descriptor walker opens the account's existing .codex directory.
                "_open_verified_directory(account_home() / '.codex')",
            }
            directory_joins = {node.args[0] for node in ast.walk(tree)
                               if isinstance(node, ast.Call) and ast.unparse(node) in directory_calls}
        # Keep the protected migration archive namespace intact. Its generic
        # components must never make unrelated project paths look inventoried.
        archive_nodes = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
                    and pattern(node) == '*/archives/migration-*/files'):
                found.setdefault('archives/migration-*/files', set()).add(path.name)
                archive_nodes.update(child for child in ast.walk(node)
                                     if isinstance(child, ast.BinOp) and isinstance(child.op, ast.Div))
        for node in ast.walk(tree):
            if node in archive_nodes or node in directory_joins:
                continue
            names = []
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and shaped.match(node.value):
                names.append(re.sub(r'%[-0-9.]*[sdif]', '*', node.value))
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                name = pattern(node.right)
                if name is not None and name.strip('*'):
                    names.append(name)
            elif isinstance(node, ast.Call):
                callee = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', None)
                if callee in ('_marker', '_unmark') and node.args:
                    names.append(pattern(node.args[0]))
                elif callee == '_touch' and len(node.args) > 1:
                    names.append(pattern(node.args[1]))
            for name in names:
                if name is None:
                    continue
                for part in name.split('/'):
                    if part and part.strip('*'):
                        found.setdefault(part, set()).add(path.name)
    return {name: sorted(modules) for name, modules in found.items()}


# Independently built from the producer modules' path construction. Full legacy -> store mappings are the contract;
# the filename scanner below is only an extra alarm for new source strings, never the inventory authority.
def expected_record_paths():
    by_owner = {
        'runner.py / runner_proc.py / runner_lifetime.py': (
            'state.json custody.json custody.unreadable-*.json events.jsonl inbox.jsonl lifetime.json '
            'runner.lock runner.pid STOP PAUSE HANDOFF_NOW PHASE_DONE handoffs/handoff-*.md'),
        'runner_records.py / runner_core_records.py / runner_intake.py': (
            'records/state.json records/handoff.json records/handoffs/h-*.json records/commands.jsonl '
            'records/decisions.jsonl records/command_acks.jsonl records/activity.jsonl records/messages.jsonl '
            'records/history.jsonl records/changes.json records/diffs.jsonl'),
        'spiral_records.py': ('records/project.json records/priority.json records/usage.json '
                              'records/reviews.jsonl records/launches.jsonl'),
    }
    paths = {'.orch/' + name: name for names in by_owner.values() for name in names.split()}
    # orch_goal.GoalStore at both runner_archive upgrade locations; explicit filenames, not _GOAL_FILES.
    for folder in ('goal', 'records/goal'):
        for name in ('goal.json steps.json failures.json meta.json transaction.json proposals.jsonl units.jsonl '
                     'evidence.jsonl questions.jsonl decisions.jsonl log.jsonl ended.jsonl ledger-outbox.jsonl').split():
            full = folder + '/' + name
            paths['.orch/' + full] = full
        parent = folder.removesuffix('goal')
        for name in ('GOAL-*.md', 'goal-before-s36b.json'):
            paths['.orch/' + parent + name] = parent + name
    paths['.orch-before-s32.json'] = 'archives/orch-before-s32.json'
    paths['.orch/records/.records.lock'] = 'store.lock'
    paths['.orch/records/.spiral.lock'] = 'store.lock'
    return paths


def inventory_basenames():
    names = [entry.store.rsplit('/', 1)[-1] for entry in runner_store.RECORD_INVENTORY]
    names += [entry.legacy.rsplit('/', 1)[-1] for entry in runner_store.RECORD_INVENTORY if entry.legacy]
    names += [path.rsplit('/', 1)[-1] for path in runner_store.STAYS_IN_PROJECT]
    names += [entry.store.split('/', 1)[0] for entry in runner_store.RECORD_INVENTORY
              if not entry.store.startswith('archives/')]
    names += list(runner_store.MIGRATION_RECORDS)
    return names


def podman_mounts(*sources, kind='bind'):
    return {'Mounts': [{'Type': kind, 'Source': str(source), 'Destination': '/m%d' % index, 'RW': False}
                       for index, source in enumerate(sources)]}


def checked_mount(store, inspection, *, backend=None, bound_sources=None, **options):
    """Synthetic engine adapter: handles model the objects actually bound, opened before any source swap."""
    with contextlib.ExitStack() as stack:
        if bound_sources is None:
            bound_sources = {}
            for mount in (inspection or {}).get('Mounts', []) if isinstance(inspection, dict) else []:
                if not isinstance(mount, dict) or mount.get('Type') not in ('bind', 'volume'):
                    continue
                try:
                    fd = os.open(mount['Source'], os.O_RDONLY | os.O_NONBLOCK)
                except (OSError, KeyError, TypeError, ValueError):
                    continue
                stack.callback(os.close, fd)
                bound_sources[mount.get('Destination')] = fd
        backend = backend or ('vm' if options else 'native')
        return runner_store.mount_refusal(store, inspection, backend=backend, bound_sources=bound_sources, **options)


class StoreCase(unittest.TestCase):
    __why_not_scenario__ = ('The runner stays behind the runner_store gate; resolver, lock, anchors and owner policy '
                            'are driven on a real registry and disposable folders.')
    """A state root with two registered projects (P and Q) and a third folder that is not registered."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(self.temporary.cleanup)
        base = Path(os.path.realpath(self.temporary.name))
        self.base = base
        self.state_root = base / 'state'
        self.project = base / 'work' / 'project-p'
        self.other = base / 'work' / 'project-q'
        self.unregistered = base / 'work' / 'project-u'
        self.attacker = base / 'attacker'
        for folder in (self.project, self.other, self.unregistered, self.attacker):
            folder.mkdir(parents=True)
        state = LearningState(self.state_root)
        ledger = LearningLedger(state)
        self.project_id = ledger.register_project(self.project, now_ms=1)
        self.other_id = ledger.register_project(self.other, now_ms=2)
        ledger.close()
        self.expected_root = state.root / 'projects' / self.project_id / runner_store.STORE_FOLDER

    def open(self, project=None, **options):
        return runner_store.open_store(self.project if project is None else project, self.state_root, **options)

    def plant_pointers(self, project):
        """Every pointer a child in the project could write to steer the store somewhere else."""
        orch = project / '.orch'
        orch.mkdir(exist_ok=True)
        (orch / 'store').write_text(str(self.attacker))
        (orch / 'store.json').write_text(json.dumps({'store': str(self.attacker), 'project_id': self.other_id}))
        (orch / 'project_id').write_text(self.other_id)
        (orch / 'runner-store.json').write_text(json.dumps({'root': str(self.attacker)}))
        os.symlink(self.attacker, orch / 'runner')
        settings = project / '.codex' / 'orchestration'
        settings.mkdir(parents=True, exist_ok=True)
        (settings / 'project.json').write_text(json.dumps({'project_id': self.other_id, 'store': str(self.attacker)}))

    @contextlib.contextmanager
    def opened_paths(self):
        """Every path opened by name while the block runs (os.open, open/io.open)."""
        seen = []
        real_open, real_builtin = os.open, open

        def traced_os_open(path, *args, **kwargs):
            if kwargs.get('dir_fd') is None:
                seen.append(os.fspath(path))
            return real_open(path, *args, **kwargs)

        def traced_open(file, *args, **kwargs):
            if isinstance(file, (str, bytes, os.PathLike)):
                seen.append(os.fspath(file))
            return real_builtin(file, *args, **kwargs)

        with mock.patch('os.open', traced_os_open), mock.patch('builtins.open', traced_open):
            yield seen


class StoreResolutionTests(StoreCase):
    @requirements('GL-STORE-1')
    def test_forged_project_pointer_is_ignored(self):
        self.plant_pointers(self.project)
        with mock.patch.dict(os.environ, {'COCOLO_RUNNER_STORE': str(self.attacker),
                                          'COCOLO_PROJECT_ID': self.other_id}), self.opened_paths() as seen:
            store = self.open()
        self.assertEqual(store.project_id, self.project_id)
        self.assertEqual(store.root, self.expected_root)
        self.assertTrue(store.root.is_dir())
        self.assertEqual(os.listdir(self.attacker), [])
        project_text = str(self.project)
        self.assertEqual([path for path in seen if str(path).startswith(project_text)], [],
                         'the store was resolved by reading a file inside the project')
        # Resolution never moves to the project the pointers name.
        self.assertFalse((self.state_root / 'projects' / self.other_id / runner_store.STORE_FOLDER).exists())
        # An unregistered project with the same pointers is refused plainly; nothing is created anywhere.
        self.plant_pointers(self.unregistered)
        before = sorted(p.name for p in (self.state_root / 'projects').iterdir())
        with self.assertRaises(runner_store.StoreRefused) as refused:
            self.open(self.unregistered)
        self.assertEqual(refused.exception.code, 'project_not_registered')
        self.assertIn('not registered', str(refused.exception))
        self.assertNotIn(str(self.unregistered), str(refused.exception))
        self.assertEqual(sorted(p.name for p in (self.state_root / 'projects').iterdir()), before)
        self.assertEqual(os.listdir(self.attacker), [])

    @requirements('GL-STORE-1')
    def test_project_root_link_never_resolves_to_another_project(self):
        link = self.base / 'work' / 'looks-like-p'
        os.symlink(self.other, link)
        with self.assertRaises(runner_store.StoreRefused) as refused:
            self.open(link)
        self.assertEqual(refused.exception.code, 'project_root_invalid')
        self.assertFalse((self.state_root / 'projects' / self.other_id / runner_store.STORE_FOLDER).exists())
        with self.assertRaises(runner_store.StoreRefused) as relative:
            runner_store.open_store(Path('work/project-p'), self.state_root)
        self.assertEqual(relative.exception.code, 'project_root_invalid')

    @requirements('GL-STORE-1')
    def test_store_is_private_owned_and_outside_the_project(self):
        store = self.open()
        info = store.root.lstat()
        self.assertEqual(info.st_mode & 0o777, 0o700)
        self.assertEqual(info.st_uid, os.geteuid())
        # Opening again finds the same store; create=False never creates one.
        self.assertEqual(self.open().root, store.root)
        with self.assertRaises(runner_store.StoreRefused) as missing:
            self.open(self.other, create=False)
        self.assertEqual(missing.exception.code, 'store_missing')
        self.assertFalse((self.state_root / 'projects' / self.other_id / runner_store.STORE_FOLDER).exists())
        # A store folder another user could read or write is refused, never repaired silently.
        os.chmod(store.root, 0o755)
        with self.assertRaises(runner_store.StoreRefused) as loose:
            self.open()
        self.assertEqual(loose.exception.code, 'store_not_private')
        os.chmod(store.root, 0o700)
        # A store reached through a link (the project folder or the store itself swapped) is refused.
        project_dir = self.state_root / 'projects' / self.other_id
        project_dir.mkdir(mode=0o700, exist_ok=True)
        os.symlink(self.attacker, project_dir / runner_store.STORE_FOLDER)
        with self.assertRaises(runner_store.StoreRefused) as linked:
            self.open(self.other)
        self.assertEqual(linked.exception.code, 'store_unsafe')
        self.assertEqual(os.listdir(self.attacker), [])

    @requirements('GL-STORE-1')
    def test_state_root_inside_the_project_is_refused(self):
        inner_project = self.base / 'outer'
        inner_project.mkdir()
        state = LearningState(inner_project / 'state')
        ledger = LearningLedger(state)
        ledger.register_project(inner_project, now_ms=1)
        ledger.close()
        with self.assertRaises(runner_store.StoreRefused) as refused:
            runner_store.open_store(inner_project, inner_project / 'state')
        self.assertEqual(refused.exception.code, 'store_inside_project')
        self.assertFalse(list((inner_project / 'state' / 'projects').glob('*/runner')))
        # The reverse: a project folder inside the owner state is refused before the registry is read.
        nested = self.state_root / 'nested-project'
        nested.mkdir()
        with self.assertRaises(runner_store.StoreRefused) as inside:
            self.open(nested)
        self.assertEqual(inside.exception.code, 'project_inside_state')
        self.assertFalse(list((self.state_root / 'projects').glob('*/runner')))


class MountPlanTests(StoreCase):
    __why_not_scenario__ = ('No engine runs while the gates are closed: the mount tables are what podman would '
                            'answer, built by hand; the live proof is probe: runner-records-unreachable.')
    def setUp(self):
        super().setUp()
        self.store = self.open()
        self.store.write('state.json', '{}')
        self.parent = self.store.root.parent
        for sibling in ('launches', 'egress'):
            (self.parent / sibling).mkdir(mode=0o700, exist_ok=True)
        (self.parent / 'egress' / 'policy.lock').write_text('')
        self.workspace = self.project

    def refused(self, inspection, **options):
        answer = checked_mount(self.store, inspection, **options)
        self.assertIsInstance(answer, Refusal, inspection)
        return answer

    @requirements('GL-STORE-1')
    def test_store_sibling_ancestor_or_alias_mount_is_refused(self):
        self.assertIsNone(checked_mount(self.store, podman_mounts(self.workspace)))
        self.assertIsNone(checked_mount(
            self.store, {'Mounts': [{'Type': 'tmpfs', 'Source': '', 'Destination': '/tmp'}]}))
        link = self.base / 'innocent-link'
        os.symlink(self.store.root, link)
        hard = self.attacker / 'notes.json'
        os.link(self.store.root / 'state.json', hard)        # one inode: a store record under another name
        reaching = {
            'the store': self.store.root,
            'a record in the store': self.store.root / 'state.json',
            'the launch journal (sibling)': self.parent / 'launches',
            'a network authority record (inside a sibling)': self.parent / 'egress' / 'policy.lock',
            'the project folder of the owner state (parent)': self.parent,
            'the owner state root (ancestor)': self.state_root,
            'the base above the state (ancestor)': self.base,
            'the file system root (ancestor)': Path('/'),
            'a link to the store (alias by path)': link,
            'a hard link to a store record (alias by inode)': hard,
        }
        if sys.platform == 'darwin' and Path('/System/Volumes/Data').is_dir():
            # macOS firmlink: the same folder under the data volume's own path (alias by inode, not by link).
            reaching['the store under the data volume path'] = Path('/System/Volumes/Data' + str(self.store.root))
        for what, source in reaching.items():
            with self.subTest(what):
                answer = self.refused(podman_mounts(self.workspace, source))
                self.assertEqual(answer.reason, 'mount_reaches_runner_store')
                self.assertNotIn(str(self.base), answer.message)
        # Volumes are checked by their source too.
        self.assertEqual(self.refused(podman_mounts(self.parent / 'launches', kind='volume')).reason,
                         'mount_reaches_runner_store')
        # VM (Mac): a share is proven by its tag against the host folder it names; a share of the store's ancestor
        # refuses, and a container source under a share is the host folder below it.
        target = str(self.workspace)
        machine = MachineState('cocolo', True, 4096, 2, 64, (target,),
                               ((podman_mount_tag(str(self.workspace)), target, 'virtiofs'),))
        self.assertEqual(self.refused(podman_mounts(self.workspace), machine=machine,
                                      machine_shares=(self.workspace,)).reason, 'mount_inspection_incomplete')
        wide = MachineState('cocolo', True, 4096, 2, 64, ('/share',),
                            ((podman_mount_tag(str(self.base)), '/share', 'virtiofs'),))
        self.assertEqual(self.refused(podman_mounts(self.workspace), machine=wide,
                                      machine_shares=(self.base,)).reason, 'mount_reaches_runner_store')
        guest = '/share' + str(self.store.root)[len(str(self.base)):]
        narrow = MachineState('cocolo', True, 4096, 2, 64, ('/share',),
                              ((podman_mount_tag(str(self.base)), '/share', 'virtiofs'),))
        answer = checked_mount(self.store, podman_mounts(guest), machine=narrow,
                                            machine_shares=(self.base,))
        self.assertIsInstance(answer, Refusal)
        self.assertEqual(answer.reason, 'mount_reaches_runner_store')

    @requirements('GL-STORE-1')
    def test_incomplete_engine_inspection_refuses(self):
        incomplete = {
            'no inspection': None,
            'not a mapping': ['Mounts'],
            'no mount table': {},
            'mount table not a list': {'Mounts': {'Source': str(self.workspace)}},
            'a mount that is not a mapping': {'Mounts': ['x']},
            'a bind with no source': {'Mounts': [{'Type': 'bind', 'Destination': '/w'}]},
            'a bind with an empty source': {'Mounts': [{'Type': 'bind', 'Source': '', 'Destination': '/w'}]},
            'a relative source': {'Mounts': [{'Type': 'bind', 'Source': 'work', 'Destination': '/w'}]},
            'no mount type': {'Mounts': [{'Source': str(self.workspace), 'Destination': '/w'}]},
            'an unknown mount type': {'Mounts': [{'Type': 'image', 'Source': str(self.workspace), 'Destination': '/w'}]},
            'a source that cannot be inspected': podman_mounts(self.base / 'gone'),
            'too many mounts': podman_mounts(*[self.workspace] * (runner_store.MAX_MOUNTS + 1)),
        }
        for what, inspection in incomplete.items():
            with self.subTest(what):
                self.assertEqual(self.refused(inspection).reason, 'mount_inspection_incomplete')
        # A store sibling listing that cannot be read leaves the protected set unknown: refused.
        with mock.patch.object(runner_store.os, 'scandir', side_effect=PermissionError('denied')):
            self.assertEqual(self.refused(podman_mounts(self.workspace)).reason, 'mount_inspection_incomplete')
        # A machine with no named host folders, or named folders with no machine, cannot be proven either.
        self.assertEqual(self.refused(podman_mounts(self.workspace), machine_shares=(self.workspace,)).reason,
                         'mount_inspection_incomplete')
        # VM inspection: stopped, shares unread, a share whose host folder is not one of those named.
        target = str(self.workspace)
        good = ((podman_mount_tag(target), target, 'virtiofs'),)
        vm_incomplete = {
            'machine stopped (shares unread)': MachineState('cocolo', False, 4096, 2, 64, None, None),
            'shares unread': MachineState('cocolo', True, 4096, 2, 64, None, None),
            'an unknown share': MachineState('cocolo', True, 4096, 2, 64, (target, '/other'),
                                             good + (('0' * 36, '/other', 'virtiofs'),)),
            'not a machine state': {'mounts': good},
        }
        for what, machine in vm_incomplete.items():
            with self.subTest(what):
                self.assertEqual(self.refused(podman_mounts(self.workspace), machine=machine,
                                              machine_shares=(self.workspace,)).reason, 'mount_inspection_incomplete')


    @requirements('GL-STORE-1', 'GL-STORE-FIX-L2', 'GL-STORE-FIX-N1')
    def test_protected_listing_past_its_bound_refuses_and_recovers(self):
        # The identities under <state>/projects/<id>/ are listed per call (nothing accumulates in the check). At the
        # bound the plan is checked; one entry past it the protected set is not known completely: refused as
        # incomplete (fail closed); once an entry goes, the same plan passes again (no lifetime cap).
        # The entire owner state, including the coordination lock created by inventory reads.
        with self.store.locked():
            pass
        listed = sum(len(dirs) + len(files) for _, dirs, files in os.walk(self.state_root))
        plan = podman_mounts(self.workspace)
        with mock.patch.object(runner_store, 'MAX_PROTECTED_ENTRIES', listed):
            self.assertIsNone(checked_mount(self.store, plan))
            (self.parent / 'egress' / 'one-more.json').write_text('{}')
            self.assertEqual(self.refused(plan).reason, 'mount_inspection_incomplete')
            (self.parent / 'egress' / 'one-more.json').unlink()
            self.assertIsNone(checked_mount(self.store, plan))


class MountFixTests(MountPlanTests):
    @requirements('GL-STORE-FIX-H1', 'GL-STORE-FIX-M4')
    def test_enclosing_directory_and_nested_mount_reach_protected_inode(self):
        self.store.append('events.jsonl', b'first\n')
        nested = self.attacker / 'nested'
        nested.mkdir()
        os.link(self.store.root / 'events.jsonl', nested / 'notes')
        with (self.store.root / 'events.jsonl').open('ab') as stream:
            stream.write(b'second\n')
        nested_plan = podman_mounts(self.workspace, nested)
        nested_plan['Mounts'][1]['Destination'] = '/m0/nested'
        for plan in (podman_mounts(self.attacker), nested_plan):
            with self.subTest(plan=plan):
                self.assertEqual(self.refused(plan).reason, 'mount_reaches_runner_store')

    @requirements('GL-STORE-FIX-N1', 'GL-STORE-FIX-M4')
    def test_entire_state_is_protected_by_identity_and_case_alias(self):
        other = self.open(self.other)
        other.write('state.json', '{}')
        protected = [self.state_root / 'learning.sqlite3', other.root / 'state.json']
        protected += list(self.state_root.glob('*.key'))
        for index, path in enumerate(protected):
            alias = self.attacker / ('hard-%d' % index)
            os.link(path, alias)
            aliases = [alias]
            case = Path(str(path).replace('/state/', '/STATE/'))
            if case.exists():
                aliases.append(case)
            if sys.platform == 'darwin' and Path('/System/Volumes/Data').is_dir():
                aliases.append(Path('/System/Volumes/Data' + str(path)))
            for name in aliases:
                with self.subTest(alias=name):
                    self.assertEqual(self.refused(podman_mounts(name)).reason, 'mount_reaches_runner_store')

    @requirements('GL-STORE-FIX-H2', 'GL-STORE-FIX-M4', 'GL-STORE-R2-L3')
    def test_bound_source_swap_cannot_approve_a_different_object(self):
        source = self.attacker / 'bound'
        os.link(self.store.root / 'state.json', source)
        fd = os.open(source, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        plan = podman_mounts(source)
        source.unlink()
        source.write_text('innocent replacement')
        answer = checked_mount(self.store, plan, bound_sources={'/m0': fd})
        self.assertIsInstance(answer, Refusal)
        self.assertEqual(answer.reason, 'mount_reaches_runner_store')
        self.assertEqual(os.fstat(fd).st_ino, (self.store.root / 'state.json').stat().st_ino)
        self.assertNotEqual(os.fstat(fd).st_ino, source.stat().st_ino)
        self.assertEqual(os.read(fd, 100), b'{}')

    @requirements('GL-STORE-R2-L3')
    def test_source_swap_test_catches_discarded_bound_handle(self):
        # Model a faulty adapter discarding the checked handle after the pathname swap.
        # The replacement path is harmless: an exact reach result must still come from the held original.
        with mock.patch(__name__ + '.checked_mount', return_value=Refusal('mount_inspection_incomplete', 'unproven')):
            with self.assertRaises(AssertionError):
                self.test_bound_source_swap_cannot_approve_a_different_object()

    @requirements('GL-STORE-FIX-H2')
    def test_vm_guest_paths_without_resolved_bind_handles_refuse(self):
        target = str(self.workspace)
        machine = MachineState('cocolo', True, 4096, 2, 64, (target,),
                               ((podman_mount_tag(target), target, 'virtiofs'),))
        self.assertEqual(self.refused(podman_mounts('/guest-only-alias'), backend='vm', machine=machine,
                                     machine_shares=(self.workspace,)).reason, 'mount_inspection_incomplete')

    @requirements('GL-STORE-FIX-M1')
    def test_backend_and_actual_bind_evidence_are_required(self):
        for options in ({}, {'machine_shares': ()}):
            with self.subTest(options=options):
                answer = runner_store.mount_refusal(self.store, podman_mounts(self.workspace), **options)
                self.assertIsInstance(answer, Refusal)
                self.assertEqual(answer.reason, 'mount_inspection_incomplete')
        for backend in ('native', 'vm', 'unknown'):
            with self.subTest(backend=backend):
                self.assertEqual(self.refused(podman_mounts(self.workspace), backend=backend,
                                             bound_sources={}).reason, 'mount_inspection_incomplete')

    @requirements('GL-STORE-FIX-H1')
    def test_mounted_walk_bound_and_uninspectable_descendants_fail_closed(self):
        limit = 'MAX_MOUNT_ENTRIES'
        for i in range(3):
            (self.attacker / str(i)).write_text('x')
        with mock.patch.object(runner_store, limit, 2):
            self.assertEqual(self.refused(podman_mounts(self.attacker)).reason, 'mount_inspection_incomplete')
        with mock.patch.object(runner_store, limit, 3):
            self.assertIsNone(checked_mount(self.store, podman_mounts(self.attacker)))
        os.symlink(self.store.root, self.attacker / 'link')
        self.assertIsInstance(checked_mount(self.store, podman_mounts(self.attacker)), Refusal)


class MountRoundTwoTests(MountPlanTests):
    @requirements('GL-STORE-ACC-C1', 'GL-STORE-ACC-C2')
    def test_second_walk_move_into_finished_sibling_refuses(self):
        siblings = [self.attacker / name / 'nested' for name in ('first', 'second')]
        for path in siblings:
            path.mkdir(parents=True)
        by_inode = {path.stat().st_ino: path for path in siblings}
        staged = self.base / 'staged'
        os.link(self.store.root / 'state.json', staged)
        visited = []
        original = os.scandir

        def racing_scan(fd):
            path = by_inode.get(os.fstat(fd).st_ino)
            if path is not None:
                visited.append(path)
                if len(visited) == 4:
                    # The first nested sibling has finished its SECOND walk.
                    staged.rename(visited[2] / 'late')
            return original(fd)

        with mock.patch.object(runner_store.os, 'scandir', side_effect=racing_scan):
            answer = checked_mount(self.store, podman_mounts(self.attacker))
        self.assertEqual(len(visited), 4)
        self.assertNotEqual(visited[2], visited[3])
        self.assertEqual((visited[2] / 'late').stat().st_ino,
                         (self.store.root / 'state.json').stat().st_ino)
        self.assertIsInstance(answer, Refusal)
        self.assertEqual(answer.reason, 'mount_inspection_changed')
        self.assertNotIn(str(self.base), answer.message)

    @requirements('GL-STORE-ACC-C2')
    def test_benign_file_writes_during_inspection_are_admitted(self):
        mounted_file = self.attacker / 'safe'
        mounted_file.write_text('before')
        for target, mount in ((mounted_file, self.attacker), (mounted_file, mounted_file),
                              (self.store.root / 'state.json', self.attacker)):
            with self.subTest(target=target.name, mount=mount.name):
                before = target.stat()
                original = runner_store._stamp
                written = []

                def writing_stamp(info):
                    stamp = original(info)
                    if (info.st_dev, info.st_ino) == (before.st_dev, before.st_ino) and not written:
                        target.write_text('benign content update')
                        os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
                        written.append(True)
                    return stamp

                with mock.patch.object(runner_store, '_stamp', side_effect=writing_stamp):
                    answer = checked_mount(self.store, podman_mounts(mount))
                self.assertEqual(written, [True])
                self.assertNotEqual(target.stat().st_mtime_ns, before.st_mtime_ns)
                self.assertIsNone(answer)

    @requirements('GL-STORE-ACC-C2')
    def test_file_identity_mode_and_new_protected_hardlinks_still_refuse(self):
        target = self.attacker / 'safe'
        for change in ('identity', 'mode', 'hardlink'):
            with self.subTest(change=change):
                target.unlink(missing_ok=True)
                target.write_text('safe')
                target.chmod(0o600)
                before = target.stat()
                original = runner_store._stamp
                changed = []

                def changing_stamp(info):
                    stamp = original(info)
                    if (info.st_dev, info.st_ino) == (before.st_dev, before.st_ino) and not changed:
                        if change == 'identity':
                            replacement = self.base / 'replacement'
                            replacement.write_text('replacement')
                            replacement.replace(target)
                        elif change == 'mode':
                            target.chmod(0o400)
                        else:
                            os.link(self.store.root / 'state.json', self.attacker / 'late')
                        changed.append(True)
                    return stamp

                with mock.patch.object(runner_store, '_stamp', side_effect=changing_stamp):
                    answer = checked_mount(self.store, podman_mounts(self.attacker))
                self.assertEqual(changed, [True])
                self.assertIsInstance(answer, Refusal)
                self.assertEqual(answer.reason, 'mount_inspection_changed')

    @requirements('GL-STORE-R2-M1')
    def test_move_into_already_listed_directory_refuses(self):
        child = self.attacker / 'child'
        child.mkdir()
        staged = self.base / 'staged'
        os.link(self.store.root / 'state.json', staged)
        child_identity = child.stat().st_ino
        original = os.scandir
        moved = []

        def racing_scan(fd):
            if os.fstat(fd).st_ino == child_identity and not moved:
                staged.rename(self.attacker / 'late')
                moved.append(True)
            return original(fd)

        with mock.patch.object(runner_store.os, 'scandir', side_effect=racing_scan):
            answer = checked_mount(self.store, podman_mounts(self.attacker))
        self.assertEqual(moved, [True])
        self.assertIsInstance(answer, Refusal)
        self.assertEqual(answer.reason, 'mount_inspection_changed')
        self.assertNotIn(str(self.base), answer.message)

    @requirements('GL-STORE-R2-M1')
    def test_move_into_finished_sibling_requires_second_walk(self):
        siblings = [self.attacker / name for name in ('first', 'second')]
        for path in siblings:
            path.mkdir()
        by_inode = {path.stat().st_ino: path for path in siblings}
        staged = self.base / 'staged'
        os.link(self.store.root / 'state.json', staged)
        visited = []
        original = os.scandir

        def racing_scan(fd):
            path = by_inode.get(os.fstat(fd).st_ino)
            if path is not None and path not in visited:
                if visited:
                    staged.rename(visited[0] / 'late')
                visited.append(path)
            return original(fd)

        with mock.patch.object(runner_store.os, 'scandir', side_effect=racing_scan):
            answer = checked_mount(self.store, podman_mounts(self.attacker))
        self.assertEqual(len(visited), 2)
        self.assertIsInstance(answer, Refusal)
        self.assertEqual(answer.reason, 'mount_inspection_changed')

    @requirements('GL-STORE-R2-L3')
    def test_source_name_swap_after_check_keeps_bound_object(self):
        source = self.attacker / 'source'
        source.mkdir()
        (source / 'safe').write_text('safe')
        fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        original = runner_store._scan_bound
        swapped = []

        def after_check(handle, *args, **kwargs):
            result = original(handle, *args, **kwargs)
            if handle == fd and not swapped:
                source.rename(self.attacker / 'retained')
                source.symlink_to(self.store.root, target_is_directory=True)
                swapped.append(True)
            return result

        with mock.patch.object(runner_store, '_scan_bound', side_effect=after_check):
            self.assertIsNone(checked_mount(self.store, podman_mounts(source), bound_sources={'/m0': fd}))
        self.assertEqual(swapped, [True])
        self.assertEqual(os.listdir(fd), ['safe'])
        self.assertNotEqual(os.fstat(fd).st_ino, source.stat().st_ino)
        self.assertIsNone(checked_mount(self.store, podman_mounts(source), bound_sources={'/m0': fd}))
        self.assertEqual(self.refused(podman_mounts(source)).reason, 'mount_reaches_runner_store')

    @requirements('GL-STORE-R2-M2')
    def test_wide_folders_complete_under_64_descriptors(self):
        # Exercise both file and directory breadth, and both protected and mounted trees.
        for root in (self.attacker, self.state_root / 'wide'):
            root.mkdir(exist_ok=True)
            for index in range(600):
                if index % 2:
                    (root / str(index)).mkdir()
                else:
                    (root / str(index)).write_text('x')
        original = resource.getrlimit(resource.RLIMIT_NOFILE)
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, original[1]))
            answer = checked_mount(self.store, podman_mounts(self.attacker))
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, original)
        self.assertIsNone(answer)

    @requirements('GL-STORE-R2-M3')
    def test_protection_scan_preserves_fcntl_file_lock(self):
        # A separate process must still be denied the lock after scanning, including a borrowed file handle.
        path = self.state_root / 'held.sqlite3'
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        probe = """import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR)
try:
    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(0)
sys.exit(1)
"""
        def blocked():
            return subprocess.run([sys.executable, '-B', '-c', probe, str(path)],
                                  capture_output=True, timeout=5).returncode
        self.assertEqual(blocked(), 0, 'fixture lock must exclude another process')
        self.assertIsNone(checked_mount(self.store, podman_mounts(self.workspace)))
        self.assertEqual(blocked(), 0, 'protection scan dropped the held fcntl lock')
        self.assertEqual(runner_store._scan_bound(fd, [0], 1), {(os.fstat(fd).st_dev, os.fstat(fd).st_ino)})
        self.assertEqual(blocked(), 0, 'scanning a borrowed regular-file handle dropped its lock')

    @requirements('GL-STORE-R2-L1')
    def test_mount_errors_are_plain_refusals(self):
        for seam in ('locked', '_protected', '_scan_bound'):
            for error in (runner_store.StoreBusy(), runner_store.StoreRefused('store_unsafe'),
                          OSError('private path must not leak')):
                with self.subTest(seam=seam, error=type(error).__name__):
                    owner = self.store if seam == 'locked' else runner_store
                    with mock.patch.object(owner, seam, side_effect=error):
                        try:
                            answer = checked_mount(self.store, podman_mounts(self.workspace))
                        except (runner_store.StoreRefused, OSError) as raised:
                            self.fail('mount_refusal raised ' + type(raised).__name__)
                    self.assertIsInstance(answer, Refusal)
                    self.assertEqual(answer.reason, 'mount_inspection_incomplete')
                    self.assertNotIn('private path', answer.message)

    @requirements('GL-STORE-R2-L2')
    def test_red_evidence_distinguishes_historical_claims(self):
        status = (PACKAGE.parents[5] / 'docs/requirements/s26/STATUS-u6a.md').read_text()
        self.assertTrue('Historical red evidence is not reproducible from the reviewed snapshot.' in status,
                        'STATUS must qualify historical red evidence')
        self.assertNotIn('Canonical pre-code red:', status)


class StoreLockTests(StoreCase):
    # Readers and writers all contend. Only construction, lock context and pure anchor validation are exempt.
    NON_CONSUMERS = {'locked', 'records', 'check_anchor'}

    def consumers(self, store):
        records = store.records()
        records.write_handoff('first', {})
        def snapshot_git():
            fake = types.SimpleNamespace(returncode=0, stdout=b'main\n')
            with mock.patch.object(runner_records.orch_proc, 'git', return_value=fake):
                records.snapshot_git(self.project)
        return {
            'read': lambda: store.read('state.json'),
            'exists': lambda: store.exists('state.json'),
            'state': records.state,
            'handoffs': records.handoffs,
            'get': records.get,
            'resume_packet': records.resume_packet,
            'snapshot_git': snapshot_git,
            'write': lambda: store.write('state.json', '{"v": 2}'),
            'append': lambda: store.append('events.jsonl', b'{"e": 1}\n'),
            'remove': lambda: store.remove('STOP'),
            'update': lambda: store.update('state.json', lambda value: {**(value or {}), 'u': 1}),
            'write_project': lambda: store.write_project(dict(v=1, steps=[], reviews=[], runs=[],
                                                               last_merge_ms=None, usage={}),
                                                         state_root=self.state_root, now_ms=1),
            'release_custody': store.release_custody,
            'make_lifetime': lambda: store.make_lifetime(object()),
            'set_step': lambda: records.set_step('s'),
            'set_activity': lambda: records.set_activity('a'),
            'set_units': lambda: records.set_units({'u': 'x'}),
            'set_children': lambda: records.set_children('c'),
            'set_git': lambda: records.set_git('b', 'h'),
            'add_question': lambda: records.add_question('q', 'text'),
            'resolve_question': lambda: records.resolve_question('q'),
            'note_decision': lambda: records.note_decision('d'),
            'write_handoff': lambda: records.write_handoff('text', {}),
            'defer_handoff': lambda: records.defer_handoff(1, 'why'),
        }

    def snapshot(self, root):
        out = {}
        for folder, _, files in os.walk(root):
            for name in files:
                path = Path(folder) / name
                if name != runner_store.LOCK_NAME:
                    out[str(path.relative_to(root))] = path.read_bytes()
        return out

    @requirements('GL-STORE-1')
    def test_every_consumer_takes_the_shared_lock(self):
        store = self.open()
        store.write('state.json', '{"v": 1}')
        store.write('STOP', '')
        consumers = self.consumers(store)
        public = set()
        for kind in (type(store), type(store.records())):
            public |= {name for name, _ in inspect.getmembers(kind, callable) if not name.startswith('_')}
        self.assertEqual(public - self.NON_CONSUMERS, set(consumers),
                         'every record reader and writer is a lock-taking consumer')
        # Another holder of the shared lock (a second open of the lock file: another process or owner command).
        holder = runner_records.open_lock(store.root / runner_store.LOCK_NAME, store.root)
        import fcntl
        fcntl.flock(holder, fcntl.LOCK_EX)
        try:
            before = self.snapshot(store.root)
            with mock.patch.object(runner_store, 'LOCK_WAIT_SECONDS', 0.2):
                for name, call in consumers.items():
                    with self.subTest(name):
                        started = time.monotonic()
                        with self.assertRaises(runner_store.StoreBusy) as busy:
                            call()
                        self.assertLess(time.monotonic() - started, 5.0)
                        self.assertEqual(busy.exception.code, 'store_busy')
            self.assertEqual(self.snapshot(store.root), before, 'a consumer changed the store without the lock')
        finally:
            os.close(holder)
        # A second store object for the same project uses the same lock file.
        other = self.open()
        with other.locked():
            with mock.patch.object(runner_store, 'LOCK_WAIT_SECONDS', 0.2):
                with self.assertRaises(runner_store.StoreBusy):
                    store.write('state.json', '{}')
        # Free again: every consumer runs.
        for name, call in self.consumers(store).items():
            with self.subTest('free: ' + name):
                call()
        self.assertTrue((store.root / 'records' / 'state.json').is_file())
        self.assertNotIn('.records.lock', os.listdir(store.root / 'records'),
                         'store records use the store lock, not a lock of their own')

    @requirements('GL-STORE-1')
    def test_lock_is_reentrant_within_one_consumer(self):
        store = self.open()
        with store.locked():
            store.write('state.json', '{"a": 1}')
            store.update('state.json', lambda value: {**value, 'b': 2})
        self.assertEqual(json.loads(store.read('state.json')), {'a': 1, 'b': 2})


class StoreAnchorTests(StoreCase):
    @requirements('GL-STORE-1')
    def test_out_of_anchor_directory_is_refused(self):
        store = self.open()
        outside = ('../escape.json', '../../escape.json', str(self.attacker / 'abs.json'), '/escape.json',
                   'records/../../escape.json', '', '.', 'records/', 'a//b', 'nul\0.json')
        for name in outside:
            for call in (lambda n: store.write(n, '{}'), lambda n: store.append(n, b'x'),
                         lambda n: store.remove(n), lambda n: store.read(n),
                         lambda n: store.update(n, lambda value: {})):
                with self.subTest(name=name):
                    with self.assertRaises(runner_store.StoreRefused) as refused:
                        call(name)
                    self.assertEqual(refused.exception.code, 'name_outside_store')
        self.assertEqual(os.listdir(self.attacker), [])
        self.assertFalse((store.root.parent / 'escape.json').exists())
        self.assertFalse((self.state_root / 'projects' / 'escape.json').exists())
        # A folder inside the store swapped for a link out of it never becomes its own anchor: refused, not followed.
        os.symlink(self.attacker, store.root / 'records')
        for call in (lambda: store.write('records/state.json', '{}'), lambda: store.append('records/x.jsonl', b'x'),
                     lambda: store.records().set_step('s'), lambda: store.read('records/state.json')):
            with self.assertRaises(runner_store.StoreRefused) as linked:
                call()
            self.assertEqual(linked.exception.code, 'store_unsafe')
        self.assertEqual(os.listdir(self.attacker), [])
        # The anchor is fixed: the store has no caller-supplied root or anchor, and every write it makes passes the
        # store root as the anchor (never None, which would make the folder its own anchor).
        for kind in (runner_store.RunnerStore, runner_store.StoreRecords):
            parameters = set(inspect.signature(kind).parameters)
            self.assertFalse(parameters & {'root', 'anchor', 'directory'}, kind)
        os.unlink(store.root / 'records')
        anchors = []
        real = runner_records.dir_fd

        def traced(directory, anchor=None, create=True):
            anchors.append(anchor)
            return real(directory, anchor, create)

        with mock.patch.object(runner_records, 'dir_fd', traced):
            store.write('state.json', '{}')
            store.append('events.jsonl', b'x\n')
            store.remove('STOP')
            store.update('state.json', lambda value: value)
            records = store.records()
            records.set_step('s')
            records.write_handoff('h', {})
        self.assertTrue(anchors)
        self.assertEqual(set(anchors), {store.root})

    @requirements('GL-STORE-1')
    def test_records_dir_fd_never_makes_an_unanchored_store_folder_its_own_anchor(self):
        store = self.open()
        with self.assertRaises(runner_store.StoreRefused) as refused:
            store.check_anchor(None)
        self.assertEqual(refused.exception.code, 'name_outside_store')
        with self.assertRaises(runner_records.UnsafeRecord):
            runner_records.dir_fd(self.attacker / 'x', store.root)
        self.assertFalse((self.attacker / 'x').exists())


class ReaderFixTests(StoreCase):
    @requirements('GL-STORE-FIX-M2', 'GL-STORE-FIX-M4', 'GL-STORE-R2-L1')
    def test_readers_and_protection_inventory_contend_on_shared_lock(self):
        store = self.open()
        records = store.records()
        records.write_handoff('first', {})
        calls = dict(read=lambda: store.read('state.json'), exists=lambda: store.exists('state.json'),
                     state=records.state, handoffs=records.handoffs, get=records.get,
                     resume_packet=records.resume_packet,
                     protection=lambda: checked_mount(store, podman_mounts(self.project)))
        import fcntl
        holder = runner_records.open_lock(store.root / runner_store.LOCK_NAME, store.root)
        self.addCleanup(os.close, holder)
        fcntl.flock(holder, fcntl.LOCK_EX)
        with mock.patch.object(runner_store, 'LOCK_WAIT_SECONDS', 0.01):
            for name, call in calls.items():
                with self.subTest(name=name):
                    if name == 'protection':
                        try:
                            answer = call()
                        except runner_store.StoreBusy:
                            self.fail('mount_refusal raised StoreBusy instead of returning Refusal')
                        self.assertIsInstance(answer, Refusal)
                        self.assertEqual(answer.reason, 'mount_inspection_incomplete')
                    else:
                        with self.assertRaises(runner_store.StoreBusy):
                            call()

    @requirements('GL-STORE-FIX-H2')
    def test_checked_records_descriptor_is_used_after_folder_swap(self):
        store = self.open()
        records = store.records()
        records.set_step('trusted')
        records.write_handoff('trusted handoff', {})
        (self.attacker / 'state.json').write_text('{"step":"outside"}')
        (self.attacker / 'h-0001.json').write_text('{"version":999,"kind":"full"}')
        original = runner_records.dir_fd
        for relative, read in (('records', lambda: records.state()['step']),
                               ('records/handoffs', lambda: records.handoffs()[0]['version'])):
            folder = store.root / relative
            saved = folder.with_name(folder.name + '-saved')
            swapped = False
            def swap(directory, anchor=None, create=True):
                nonlocal swapped
                fd = original(directory, anchor, create)
                if Path(directory) == folder and not create and not swapped:
                    swapped = True
                    folder.rename(saved)
                    folder.symlink_to(self.attacker, target_is_directory=True)
                return fd
            try:
                with self.subTest(relative=relative), mock.patch.object(runner_records, 'dir_fd', swap):
                    self.assertEqual(read(), 'trusted' if relative == 'records' else 1)
                    self.assertTrue(swapped)
            finally:
                if swapped:
                    folder.unlink()
                    saved.rename(folder)

    @requirements('GL-STORE-FIX-M2')
    def test_aggregate_read_waits_for_complete_handoff(self):
        store = self.open()
        writer = store.records()
        reader = self.open().records()
        entered, release, done = threading.Event(), threading.Event(), threading.Event()
        original = runner_records.atomic_write
        outcome, errors = [], []
        def pause(path, *args, **kwargs):
            original(path, *args, **kwargs)
            if Path(path).name == 'h-0001.json':
                entered.set()
                if not release.wait(2):
                    raise AssertionError('reader test did not release writer')
        def writing():
            try:
                writer.write_handoff('whole', {})
            except BaseException as error:
                errors.append(error)
        def reading():
            try:
                outcome.append(reader.get())
            except BaseException as error:
                errors.append(error)
            finally:
                done.set()
        with mock.patch.object(runner_records, 'atomic_write', pause):
            thread = threading.Thread(target=writing)
            thread.start()
            self.assertTrue(entered.wait(2))
            other = threading.Thread(target=reading)
            other.start()
            try:
                self.assertFalse(done.wait(0.1), 'reader observed a partially published handoff')
            finally:
                release.set()
                thread.join(3)
                other.join(3)
        self.assertEqual(errors, [])
        self.assertEqual(outcome[0]['text'], 'whole')

    @requirements('GL-STORE-FIX-L1')
    def test_reserved_lock_case_aliases_are_rejected(self):
        store = self.open()
        for name in ('STORE.LOCK', 'Store.Lock', 'store.lock'):
            with self.subTest(name=name):
                with self.assertRaises(runner_store.StoreRefused) as refused:
                    store.write(name, 'replacement')
                self.assertEqual(refused.exception.code, 'name_reserved')

    @requirements('GL-STORE-FIX-M2')
    def test_get_and_resume_are_read_only_snapshot_git_is_a_locked_writer(self):
        store = self.open()
        records = store.records()
        records.write_handoff('first', {})
        before = StoreLockTests.snapshot(self, store.root)
        records.get()
        records.resume_packet()
        self.assertEqual(StoreLockTests.snapshot(self, store.root), before)
        fake = types.SimpleNamespace(returncode=0, stdout=b'main\n')
        with mock.patch.object(runner_records.orch_proc, 'git', return_value=fake):
            records.snapshot_git(self.project)
        self.assertNotEqual(StoreLockTests.snapshot(self, store.root), before)
        self.assertEqual(records.state()['branch'], 'main')
        with self.open().locked(), mock.patch.object(runner_store, 'LOCK_WAIT_SECONDS', 0.01), \
                mock.patch.object(runner_records.orch_proc, 'git', return_value=fake):
            with self.assertRaises(runner_store.StoreBusy):
                records.snapshot_git(self.project)


class RecordInventoryTests(unittest.TestCase):
    __why_not_scenario__ = 'The inventory is a static contract checked against the record modules\' source.'

    @requirements('GL-STORE-1')
    def test_record_inventory_includes_sibling_journal_and_network_records(self):
        siblings = dict(runner_store.SIBLING_RECORDS)
        self.assertIn('launches', siblings)
        self.assertIn('egress', siblings)
        # They are the folders the code really uses beside the store: the S26 launch journal and the egress records.
        state = Path('/owner-state')
        journal = types.SimpleNamespace(directory=state / 'projects' / 'prj_x' / 'launches')
        self.assertEqual(container_launch.journal_state_root(journal), state)
        source = Path(container_launch.__file__).read_text(encoding='utf-8')
        tree = ast.parse(source)
        function = next(node for node in tree.body
                        if isinstance(node, ast.FunctionDef) and node.name == 'networks_for_runtime')
        self.assertIn("'projects' / runtime.project_id / 'egress'", ast.get_source_segment(source, function))
        # The round-1 inventory is complete: every record name the record modules build is inventoried (or stays in
        # the project as coordination, or is listed here as not a record with its reason).
        self.assertEqual(('migration.json', 'archives/migration-*/files'), runner_store.MIGRATION_RECORDS)
        expected = expected_record_paths()
        actual = {entry.legacy: entry.store for entry in runner_store.RECORD_INVENTORY}
        self.assertEqual(len(actual), len(runner_store.RECORD_INVENTORY), 'duplicate legacy record paths')
        self.assertEqual(actual, expected, 'full record paths must match their independently inventoried locations')
        self.assertEqual(('runner-refused-*',), runner_store.ACCOUNT_RECORDS)
        covered = (*inventory_basenames(), *runner_store.ACCOUNT_RECORDS)
        missing = {name: modules for name, modules in scanned_record_names().items()
                   if name not in NOT_RECORDS
                   and not any(fnmatch.fnmatchcase(BUILT_NAMES.get(name, name), pattern) for pattern in covered)}
        self.assertEqual(missing, {}, 'record names the inventory does not cover')
        # The goal store's row files (the `*.jsonl` builder above) and the built backup names are each inventoried, in
        # both goal-store locations runner_archive upgrades (.orch/goal and .orch/records/goal).
        from codex_agents import orch_goal
        self.assertEqual(runner_store.GOAL_ROW_FILES, orch_goal.JSONL)
        for folder in ('.orch/goal/', '.orch/records/goal/'):
            for name in [key + '.jsonl' for key in orch_goal.JSONL] + ['goal.json', 'proposals.jsonl']:
                with self.subTest(folder + name):
                    self.assertTrue(runner_store.inventoried(folder + name), folder + name)
        for path in ('.orch-before-s32.json', '.orch/goal-before-s36b.json', '.orch/records/goal-before-s36b.json',
                     '.orch/records/.records.lock', '.orch/records/.spiral.lock'):
            with self.subTest(path):
                self.assertTrue(runner_store.inventoried(path), path)
        # A project file that merely looks like a record is never inventoried (migration must not take it).
        for path in ('state.json', 'notes/STOP', '.orch/../state.json', 'other-before-s32.json', '.orch/MERGE_LOCK',
                     '.orch/custody.unreadable-x/../../../escape.json', '/abs/.orch/state.json', '.orch//state.json'):
            with self.subTest('not ' + path):
                self.assertFalse(runner_store.inventoried(path), path)
        for expected in ('state.json', 'inbox.jsonl', 'STOP', 'PAUSE', 'HANDOFF_NOW', 'PHASE_DONE', 'custody.json',
                         'events.jsonl', 'lifetime.json', 'records/commands.jsonl', 'records/decisions.jsonl',
                         'records/command_acks.jsonl', 'records/handoffs/h-0001.json', 'handoffs/handoff-001.md',
                         'records/goal/goal.json', 'runner.lock', 'runner.pid'):
            with self.subTest(expected):
                self.assertTrue(runner_store.inventoried('.orch/' + expected), expected)
        # Coordination locks stay in the project (CH-5): exactly the policy's lock files, and never inventoried.
        self.assertEqual(sorted(runner_store.STAYS_IN_PROJECT), sorted(runner_policy.DEFAULT_POLICY['lock_files']))
        for path in runner_store.STAYS_IN_PROJECT:
            self.assertFalse(runner_store.inventoried(path), path)
        # Each entry names where it lives in the store (inside it, a plain relative path) and what it is.
        for entry in runner_store.RECORD_INVENTORY:
            with self.subTest(entry.store):
                self.assertTrue(entry.what)
                self.assertFalse(entry.store.startswith(('/', '.')) or '..' in entry.store.split('/'), entry)

    @requirements('GL-STORE-FIX-M4')
    def test_inventory_census_rejects_a_record_in_the_wrong_folder(self):
        from dataclasses import replace
        wrong = tuple(replace(row, store='reviews.jsonl', legacy='.orch/reviews.jsonl')
                      if row.store == 'records/reviews.jsonl' else row for row in runner_store.RECORD_INVENTORY)
        with mock.patch.object(runner_store, 'RECORD_INVENTORY', wrong):
            with self.assertRaises(AssertionError):
                self.test_record_inventory_includes_sibling_journal_and_network_records()

    @requirements('GL-STORE-1')
    def test_inventory_scanner_only_skips_the_two_authority_directory_joins(self):
        directory_calls = ("host_commands.runtime_binding(runtime / '.codex/orchestration')\n"
                           "_open_verified_directory(account_home() / '.codex')\n")
        with tempfile.TemporaryDirectory(dir=TEMP_ROOT) as directory:
            authority = Path(directory) / 'runner_check_authority.py'
            other = Path(directory) / 'runner_other.py'
            record_join = "project / 'runner-inventory-probe.json'\n"
            authority.write_text(directory_calls + record_join, encoding='utf-8')
            other.write_text(directory_calls, encoding='utf-8')
            with mock.patch(__name__ + '.RECORD_MODULES', [authority, other]):
                self.assertEqual(scanned_record_names(), {
                    '.codex': [other.name],
                    'orchestration': [other.name],
                    'runner-inventory-probe.json': [authority.name],
                })
                authority.write_text(directory_calls + record_join + "project / '.codex/orchestration'\n",
                                     encoding='utf-8')
                self.assertEqual(scanned_record_names(), {
                    '.codex': [authority.name, other.name],
                    'orchestration': [authority.name, other.name],
                    'runner-inventory-probe.json': [authority.name],
                })

    @requirements('GL-STORE-1')
    def test_the_store_switches_nothing_on(self):
        # U6a builds the store behind the closed gate: the runner_store gate stays, the container switch stays off.
        self.assertIn('runner_store', dict(container_launch.ACTIVATION_BLOCKERS))
        self.assertIsNone(container_launch.SETTINGS)
        # U6b moves the owner policy command/loader and U7 the owner CLI onto the store; the runner stays gated and
        # U8 adds only the fenced migration consumer; no activation gate opens.
        def imports_store(path):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.ImportFrom) and (
                        (node.module or '').endswith('runner_store')
                        or any(alias.name == 'runner_store' for alias in node.names)):
                    return True
                if isinstance(node, ast.Import) and any(alias.name.endswith('runner_store') for alias in node.names):
                    return True
            return False

        users = sorted(path.name for path in PACKAGE.rglob('*.py') if path.name != 'runner_store.py'
                       and imports_store(path))
        self.assertEqual(users, ['runner.py', 'runner_migration.py', 'runner_policy.py'])

class PolicyTests(StoreCase):
    __why_not_scenario__ = 'Real registry, protected files and CLI; no runner, socket or engine starts.'
    # Fixed product maxima, independently pinned (not read from the implementation).
    CAPS = {'session_budget_usd': (10000, False), 'daily_budget_usd': (100000, False),
            'max_handoffs_per_hour': (100, True), 'max_handoffs_per_day': (1000, True),
            'max_crash_restarts': (100, True), 'max_failed_starts': (100, True),
            'hard_tokens': (2000000, True), 'stop_after_handoffs': (1000, True)}

    @requirements('GL-STORE-2')
    def test_acc_C1_read_preserves_anchor_refusal(self):
        self.save({'hard_tokens': 123})
        store = self.open()
        path = store.root / runner_policy.POLICY_NAME
        before = path.read_bytes()
        # Inject after the lock has checked its anchor: the policy read must check again.
        with store.locked(), mock.patch.object(runner_store, 'open_store', return_value=store), \
                mock.patch.object(store, 'check_anchor', side_effect=runner_store.StoreRefused('store_unsafe')) as check:
            with self.assertRaises(runner_store.StoreRefused) as refused:
                self.load()
            self.assertEqual('store_unsafe', refused.exception.code)
            self.assertNotIn(str(path), str(refused.exception))
            check.assert_called_once_with(store.root)
        self.assertEqual(before, path.read_bytes())

    @requirements('GL-STORE-2')
    def test_acc_C2_folder_errors_refuse_plainly_through_run(self):
        import errno
        import io
        from codex_agents import runner, runner_lifetime
        self.save({'hard_tokens': 123})
        store = self.open()
        path = store.root / runner_policy.POLICY_NAME
        before = path.read_bytes()
        folder, real_open = runner_policy._policy_folder, os.open
        for component in (self.state_root, 'projects', self.project_id, 'runner'):
            for number in (errno.ELOOP, errno.ENOTDIR, errno.EACCES):
                def broken_open(name, *args, **kwargs):
                    if name == component:
                        raise OSError(number, 'private host details', str(path))
                    return real_open(name, *args, **kwargs)

                def broken_folder(selected):
                    with mock.patch.object(os, 'open', side_effect=broken_open):
                        return folder(selected)

                with self.subTest(component=component, errno=number):
                    try:
                        broken_folder(store)
                    except runner_store.StoreRefused as error:
                        self.assertEqual('store_unsafe', error.code)
                        self.assertIn('try again', str(error))
                    except OSError as error:
                        self.fail('folder leaked raw OSError: ' + type(error).__name__)
                    else:
                        self.fail('unsafe folder accepted')
                    out = io.StringIO()
                    with mock.patch.object(runner_policy, '_policy_folder', side_effect=broken_folder), \
                            mock.patch.object(runner, 'runner_refused', return_value=False), \
                            mock.patch.object(runner, 'Runner') as start, \
                            mock.patch.object(runner_lifetime, 'ProductEndpoint') as endpoint, \
                            contextlib.redirect_stderr(out):
                        try:
                            rc = runner.main(['run', '--project', str(self.project), '--state-root', str(self.state_root),
                                              '--host-client', 'host', '--message', 'test'])
                        except Exception as error:
                            self.fail('run leaked exception: ' + type(error).__name__)
                    self.assertEqual(2, rc)
                    self.assertIn('try again', out.getvalue())
                    self.assertNotIn('Traceback', out.getvalue())
                    self.assertNotIn('private host details', out.getvalue())
                    self.assertNotIn(str(path), out.getvalue())
                    start.assert_not_called()
                    endpoint.assert_not_called()
        self.assertEqual(before, path.read_bytes())
        self.assertIsNone(container_launch.SETTINGS)

    @requirements('GL-STORE-2')
    def test_acc_C3_main_uses_explicit_resolved_root(self):
        from codex_agents import collector_paths, runner, runner_lifetime
        self.save({'hard_tokens': 123})
        # A different registered default root would load a different, valid policy.
        self.attacker.chmod(0o700)
        ledger = LearningLedger(LearningState(self.attacker))
        ledger.register_project(self.project, now_ms=1)
        ledger.close()
        runner_policy.update_owner_policy(self.project, {'hard_tokens': 999}, state_root=self.attacker)
        spelled = self.state_root / '..' / 'state'
        with mock.patch.object(collector_paths, 'default_state_root', return_value=self.attacker), \
                mock.patch.object(runner, 'runner_refused', return_value=False), \
                mock.patch.object(runner, 'load_policy', wraps=runner.load_policy) as load, \
                mock.patch.object(runner_lifetime, 'ProductEndpoint') as endpoint, \
                mock.patch.object(runner_lifetime, 'Lifetime') as lifetime, \
                mock.patch.object(runner, 'Runner') as start:
            start.return_value.run.return_value = 0
            self.assertEqual(0, runner.main(['run', '--project', str(self.project), '--state-root', str(spelled),
                                             '--host-client', 'host', '--message', 'test']))
        root = self.state_root.resolve()
        load.assert_called_once_with(project=str(self.project), state_root=root)
        self.assertEqual(root, endpoint.call_args.args[0])
        self.assertEqual(123, start.call_args.args[1]['hard_tokens'])
        self.assertEqual(root, start.call_args.kwargs['settings_root'])
        self.assertIs(lifetime.return_value, start.call_args.kwargs['lifetime'])
        start.return_value.run.assert_called_once()
        self.assertIsNone(container_launch.SETTINGS)

    @requirements('GL-STORE-2')
    def test_acc_C4_all_four_folders_refuse_public_and_group_modes(self):
        self.save({'hard_tokens': 123})
        store = self.open()
        path = store.root / runner_policy.POLICY_NAME
        before = path.read_bytes()
        for parent in (store.root, store.root.parent, store.root.parent.parent, self.state_root):
            for mode in (0o777, 0o770):
                original = parent.stat().st_mode & 0o777
                # Hold the lock first so the reader itself must reject the unsafe folder.
                with store.locked():
                    parent.chmod(mode)
                    try:
                        with self.subTest(parent=parent, mode=oct(mode)), self.assertRaises(runner_store.StoreRefused):
                            runner_policy._read(store)
                    finally:
                        parent.chmod(original)
                parent.chmod(mode)
                try:
                    for call in (self.load, lambda: self.save({'hard_tokens': 42})):
                        with self.subTest(parent=parent, mode=oct(mode), call=call), \
                                self.assertRaises(runner_store.StoreRefused):
                            call()
                finally:
                    parent.chmod(original)
                self.assertEqual(before, path.read_bytes())

    @requirements('GL-STORE-2')
    def test_acc_C5_any_validator_exception_refuses_and_preserves_bytes(self):
        from codex_agents import runner
        self.save({'hard_tokens': 123})
        path = self.open().root / runner_policy.POLICY_NAME
        before = path.read_bytes()
        for kind in (TypeError, UnicodeError, ValueError, RuntimeError, KeyError, OverflowError, RecursionError):
            for args in ((), ('{"hard_tokens": 42}',)):
                with self.subTest(kind=kind.__name__, args=args), \
                        mock.patch.object(runner, 'validate_policy', side_effect=kind('private validator details')):
                    try:
                        rc, text = self.cli(*args)
                    except Exception as error:
                        self.fail('validator exception escaped: ' + type(error).__name__)
                    self.assertEqual(2, rc)
                    self.assertIn('invalid value', text)
                    self.assertNotIn('private validator details', text)
                    self.assertEqual(before, path.read_bytes())

    @requirements('GL-STORE-2')
    def test_acc_C6_store_write_accepts_exact_bytes_and_status_matches_registry(self):
        store = self.open()
        raw = b'{"template": "\\u00e9", "hard_tokens": 123}\n'
        store.write(runner_policy.POLICY_NAME, raw)
        self.assertEqual(raw, (store.root / runner_policy.POLICY_NAME).read_bytes())
        self.assertEqual(123, self.load()['hard_tokens'])
        root = PACKAGE.parents[5]
        status = (root / 'docs/requirements/s26/STATUS-u6b.md').read_text()
        layer = json.loads((root / 'scripts/test-layers.json').read_text())['codex:tests.test_golive_store']
        self.assertIn('The module already has layer `' + layer + '`', status)
        self.assertIn('Registered timing baseline 6.88 s; local build wrapper measured 7.8 s.', status)

    @requirements('GL-STORE-2')
    def test_fix1_M1_final_bytes_boundary_remains_readable_and_updatable(self):
        overhead = len((json.dumps({'template': ''}, sort_keys=True) + '\n').encode())
        largest = 'x' * (65536 - overhead)
        self.save({'template': largest})
        path = self.open().root / runner_policy.POLICY_NAME
        self.assertEqual(65536, len(path.read_bytes()))
        self.assertEqual(largest, self.load()['template'])
        self.save({'template': largest[:-1] + 'y'})
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, '64 KiB'):
            self.save({'template': largest + 'x'})
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(largest[:-1] + 'y', self.load()['template'])

    @requirements('GL-STORE-2')
    def test_fix1_M2_registry_ignores_local_policies_and_missing_folder_defaults(self):
        folders = (self.project, self.base / 'scratch', self.base / 'container-mount',
                   self.project / 'nested' / 'config')
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / runner_policy.POLICY_NAME).write_text('{"hard_tokens": 1999999}')
        self.assertFalse(self.expected_root.exists())
        self.assertEqual(250000, self.load()['hard_tokens'])
        self.save({'hard_tokens': 123})
        self.assertEqual(123, self.load()['hard_tokens'])
        self.assertIsNone(container_launch.SETTINGS)

    @requirements('GL-STORE-2')
    def test_fix1_M2_replacement_before_open_and_writable_parent_refuse(self):
        self.save({'hard_tokens': 123})
        path = self.open().root / runner_policy.POLICY_NAME
        real_open = runner_records.open_regular
        for operation in ('read', 'update'):
            replacement = path.with_name('replacement')
            replacement.write_text('{"hard_tokens": 999}')
            replacement.chmod(0o600)
            swapped = []

            def swap(name, *args, **kwargs):
                if name == runner_policy.POLICY_NAME and not swapped:
                    os.replace(replacement, path)
                    swapped.append(True)
                return real_open(name, *args, **kwargs)

            with self.subTest(operation=operation), mock.patch.object(runner_records, 'open_regular', swap):
                with self.assertRaises(runner_store.StoreRefused):
                    self.load() if operation == 'read' else self.save({'hard_tokens': 42})
            self.assertTrue(swapped)
        for parent in (path.parent.parent, path.parent.parent.parent):
            original = parent.stat().st_mode & 0o777
            parent.chmod(0o777)
            try:
                for call in (self.load, lambda: self.save({'hard_tokens': 42})):
                    with self.subTest(parent=parent, call=call), self.assertRaises(runner_store.StoreRefused):
                        call()
            finally:
                parent.chmod(original)

    @requirements('GL-STORE-2')
    def test_fix1_L1_child_process_refuses_and_security_boundary_is_documented(self):
        self.save({'hard_tokens': 123})
        path = self.open().root / runner_policy.POLICY_NAME
        before = path.read_bytes()
        code = ('from codex_agents.runner_policy import update_owner_policy\n'
                'import sys\n'
                'try: update_owner_policy(sys.argv[1], {"hard_tokens": 999}, state_root=sys.argv[2])\n'
                'except ValueError as error: print(error); sys.exit(2)\n')
        child = subprocess.run([sys.executable, '-B', '-c', code, str(self.project), str(self.state_root)],
                               env={**os.environ, 'COCOLO_CHILD_SESSION': '1', 'PYTHONPATH': str(PACKAGE.parent)},
                               capture_output=True, text=True, timeout=10)
        self.assertEqual(2, child.returncode, child.stderr)
        self.assertIn('owner-only', child.stdout)
        self.assertEqual(before, path.read_bytes())
        security = (PACKAGE.parents[5] / 'docs/security-model.md').read_text()
        self.assertIn('COCOLO_CHILD_SESSION is not an isolation boundary', security)
        self.assertIn('U6a', security)
        self.assertIn('U9', security)

    @requirements('GL-STORE-2')
    def test_fix1_L2_run_context_uses_one_resolved_owner_root(self):
        from codex_agents import collector_paths, runner, runner_lifetime
        prepare = getattr(runner, '_owner_run_context', None)
        self.assertTrue(callable(prepare), 'run policy and Lifetime/settings need one resolved owner context')
        self.save({'hard_tokens': 123})
        with mock.patch.object(collector_paths, 'default_state_root', return_value=self.attacker), \
                mock.patch.object(runner_lifetime, 'ProductEndpoint') as endpoint, \
                mock.patch.object(runner_lifetime, 'Lifetime') as lifetime:
            policy, life, root = prepare(self.project, self.state_root, 'host', self.project / '.orch')
        self.assertEqual(123, policy['hard_tokens'])
        self.assertEqual(self.state_root.resolve(), root)
        self.assertEqual(root, endpoint.call_args.args[0])
        self.assertIs(lifetime.return_value, life)
        self.assertIsNone(container_launch.SETTINGS)

    @requirements('GL-STORE-2')
    def test_fix1_L3_validator_type_error_is_plain_refusal_and_integer_wording(self):
        from codex_agents import runner
        self.save({'hard_tokens': 123})
        path = self.open().root / runner_policy.POLICY_NAME
        before = path.read_bytes()
        with mock.patch.object(runner, 'validate_policy', side_effect=TypeError('hostile field details')):
            try:
                rc, text = self.cli('{"hard_tokens": []}')
            except TypeError as error:
                self.fail('TypeError escaped policy handler: ' + str(error))
        self.assertEqual(2, rc)
        self.assertIn('invalid', text)
        self.assertNotIn('hostile field details', text)
        self.assertEqual(before, path.read_bytes())
        rc, text = self.cli('{"hard_tokens": []}')
        self.assertEqual(2, rc)
        self.assertIn('must be an integer', text)

    def api(self, name):
        call = getattr(runner_policy, name, None)
        self.assertTrue(callable(call), 'GL-STORE-2 requires ' + name)
        return call

    def save(self, values):
        return self.api('update_owner_policy')(self.project, values, state_root=self.state_root)

    def load(self):
        from codex_agents import runner
        return runner.load_policy(project=self.project, state_root=self.state_root)

    def cli(self, *args):
        import io
        from codex_agents import runner, collector_paths, runner_lifetime
        import subprocess
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(collector_paths, 'default_state_root', return_value=self.state_root), \
                mock.patch.object(runner, 'Runner', side_effect=AssertionError('runner started')), \
                mock.patch.object(container_launch, 'launcher_for', side_effect=AssertionError('engine touched')), \
                mock.patch.object(runner.orch_proc, 'ProcGroup', side_effect=AssertionError('child started')), \
                mock.patch.object(runner_lifetime, 'Lifetime', side_effect=AssertionError('lifetime started')), \
                mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('process started')), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = runner.main(['policy', '--project', str(self.project), *args])
            except SystemExit as error:
                rc = error.code
        return rc, out.getvalue() + err.getvalue()

    @requirements('GL-STORE-2')
    def test_policy_from_child_writable_location_is_refused(self):
        from codex_agents import runner
        store = self.open()
        for folder in (self.project, self.attacker, self.base / 'scratch', store.root):
            folder.mkdir(exist_ok=True)
            path = folder / 'untrusted-policy.json'
            path.write_text('{"session_budget_usd": 9999}')
            with self.subTest(folder=folder), mock.patch.object(Path, 'read_text', side_effect=AssertionError('read untrusted policy')):
                with self.assertRaisesRegex(ValueError, 'owner state.*orch policy'):
                    runner.load_policy(path)

    @requirements('GL-STORE-2')
    def test_non_numeric_or_out_of_range_caps_are_rejected(self):
        from copy import deepcopy
        from codex_agents import runner
        for key, (maximum, integer) in self.CAPS.items():
            invalid = [True, False, '5', [], {}, float('nan'), float('inf'), -float('inf'), -1, maximum + 1, 10**1000]
            if key != 'stop_after_handoffs':
                invalid.append(None)
            if integer:
                invalid += [1.0, 1.5]
            for value in invalid:
                with self.subTest(key=key, value=repr(value)[:30]):
                    policy = deepcopy(runner_policy.DEFAULT_POLICY)
                    policy[key] = value
                    errors = runner.validate_policy(policy)
                    self.assertTrue(any(key in error for error in errors), (key, errors))
            for value in (0, maximum):
                policy = deepcopy(runner_policy.DEFAULT_POLICY)
                policy[key] = value
                self.assertEqual([], runner.validate_policy(policy), key)
        policy = deepcopy(runner_policy.DEFAULT_POLICY)
        policy['session_budget_usd'] = 0.25
        self.assertEqual([], runner.validate_policy(policy))

    @requirements('GL-STORE-2')
    def test_owner_policy_command_roundtrip_preserves_other_caps_and_starts_nothing(self):
        rc, text = self.cli('{"session_budget_usd": 12.5}')
        self.assertEqual(0, rc, text)
        self.assertEqual(12.5, json.loads(text)['session_budget_usd'])
        rc, text = self.cli('{"max_crash_restarts": 0}')
        self.assertEqual(0, rc, text)
        self.assertEqual(12.5, self.load()['session_budget_usd'])
        self.assertEqual(0, self.load()['max_crash_restarts'])
        rc, text = self.cli()
        self.assertEqual(0, rc, text)
        self.assertEqual(12.5, json.loads(text)['session_budget_usd'])
        self.assertFalse((self.project / '.orch').exists())
        self.assertIsNone(container_launch.SETTINGS)
        self.assertIn('runner_store', dict(container_launch.ACTIVATION_BLOCKERS))

    @requirements('GL-STORE-2')
    def test_invalid_policy_update_leaves_bytes_unchanged_and_corruption_refuses(self):
        self.save({'session_budget_usd': 10})
        store = self.open()
        before = StoreLockTests.snapshot(self, store.root)
        for bad in ({'daily_budget_usd': True}, {'hard_tokens': 1.5}, {'max_crash_restarts': 101},
                    {'unknown_cap': 999}, [], None, {'command': ['sh']}, {'children_check': ['sh']},
                    {'permission_mode': 'bypassPermissions'}, {'codex_sandbox': 'danger-full-access'}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.save(bad)
                self.assertEqual(before, StoreLockTests.snapshot(self, store.root))
        for raw in ('[]', '{', '{"session_budget_usd": NaN}', '{"hard_tokens": true}',
                    '{"hard_tokens": 1, "hard_tokens": 2}'):
            store.write(runner_policy.POLICY_NAME, raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.load()

    @requirements('GL-STORE-2')
    def test_policy_uses_registry_and_shared_lock_and_rejects_links(self):
        self.save({'session_budget_usd': 10})
        self.plant_pointers(self.project)
        self.assertEqual(10, self.load()['session_budget_usd'])
        store = self.open()
        with store.locked(), mock.patch.object(runner_store, 'LOCK_WAIT_SECONDS', 0.01):
            for call in (self.load, lambda: self.save({'hard_tokens': 10})):
                with self.assertRaises(runner_store.StoreBusy):
                    call()
        path = store.root / runner_policy.POLICY_NAME
        path.unlink()
        target = self.attacker / 'caps.json'
        target.write_text('{"session_budget_usd": 9999}')
        for link in (lambda: path.symlink_to(target), lambda: os.link(target, path)):
            link()
            try:
                with self.assertRaises(runner_store.StoreRefused):
                    self.load()
                with self.assertRaises(runner_store.StoreRefused):
                    self.save({'hard_tokens': 10})
            finally:
                path.unlink()
        self.assertEqual('{"session_budget_usd": 9999}', target.read_text())

    @requirements('GL-STORE-2')
    def test_child_policy_command_refuses_before_any_state_access(self):
        self.api('update_owner_policy')
        with mock.patch.dict(os.environ, {'COCOLO_CHILD_SESSION': '1'}), \
                mock.patch.object(runner_store, 'open_store', side_effect=AssertionError('child accessed state')):
            rc, text = self.cli('{"session_budget_usd": 10}')
            self.assertEqual(2, rc)
            self.assertIn('owner', text)
            with self.assertRaisesRegex(ValueError, 'owner'):
                self.save({'session_budget_usd': 10})

    @requirements('GL-STORE-2')
    def test_policy_cli_rejects_path_and_state_redirects(self):
        self.api('update_owner_policy')
        for args in (('--policy', str(self.attacker / 'policy.json')),
                     ('--state-root', str(self.attacker))):
            with self.subTest(args=args), mock.patch.object(runner_store, 'open_store', side_effect=AssertionError('redirect accessed')):
                rc, text = self.cli(*args)
                self.assertEqual(2, rc)
                self.assertIn('refused', text)

    @requirements('GL-STORE-2')
    def test_policy_size_bound_refuses_and_recovers(self):
        store = self.open()
        # Exactly 64 KiB is accepted, one byte past is refused, and a smaller replacement is usable.
        store.write(runner_policy.POLICY_NAME, '{}' + ' ' * (65536 - 2))
        self.assertEqual(250000, self.load()['hard_tokens'])
        store.write(runner_policy.POLICY_NAME, '{}' + ' ' * (65536 - 1))
        with self.assertRaisesRegex(ValueError, '64 KiB'):
            self.load()
        store.write(runner_policy.POLICY_NAME, '{}')
        self.save({'hard_tokens': 123})
        before = store.read(runner_policy.POLICY_NAME)
        with self.assertRaisesRegex(ValueError, '64 KiB'):
            self.save({'template': 'x' * 65536})
        self.assertEqual(before, store.read(runner_policy.POLICY_NAME))
        self.assertEqual(123, self.load()['hard_tokens'])

    @requirements('GL-STORE-2')
    def test_missing_owner_policy_uses_defaults_but_unregistered_project_refuses(self):
        self.api('read_owner_policy')
        self.assertEqual(runner_policy.DEFAULT_POLICY['hard_tokens'], self.load()['hard_tokens'])
        from codex_agents import runner
        with self.assertRaises(runner_store.StoreRefused):
            runner.load_policy(project=self.unregistered, state_root=self.state_root)


if __name__ == '__main__':
    unittest.main()


@requirements('GL-STORE-4', 'GL-STORE-4-F5', 'GL-STORE-4-R2-F6', why_not_scenario='Static inventory scanner regression; no runtime or engine access.')
class MigrationInventoryFixTests(unittest.TestCase):
    def test_f5_archive_inventory_does_not_cover_generic_names(self):
        covered = inventory_basenames()
        for name in ('archives', 'files', 'migration-*'):
            self.assertFalse(any(fnmatch.fnmatchcase(name, pattern) for pattern in covered), name)
        self.assertIn('migration.json', covered)
        self.assertIn('archives/migration-*/files', covered)

    def test_f5_scanner_keeps_unrelated_files_visible(self):
        with tempfile.TemporaryDirectory(dir=TEMP_ROOT) as directory:
            module = Path(directory) / 'records.py'
            module.write_text("archive = store.root / 'archives' / ('migration-' + token) / 'files'\n"
                              "unrelated = project / 'files'\n"
                              "other = project / 'archives'\n")
            with mock.patch(__name__ + '.RECORD_MODULES', [module]):
                scanned = scanned_record_names()
        self.assertEqual({'archives/migration-*/files', 'files', 'archives'}, set(scanned))
        covered = inventory_basenames()
        missing = {name for name in scanned
                   if not any(fnmatch.fnmatchcase(name, pattern) for pattern in covered)}
        self.assertEqual({'files', 'archives'}, missing)
