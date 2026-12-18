"""H-N09-4: real preparation exports, no engine or listener is started."""
import ast
import contextlib
import json
import os
from pathlib import Path
import stat
from types import SimpleNamespace
from unittest import mock
import unittest

from tests import test_bridge as fixtures
from codex_agents import contained_custody as custody, bridge, codex_preparation as preparation, container_runtime as cr, container_launch
from codex_agents.child_launch import CHILD_CONTAINMENT_FILE
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST
from codex_agents.open_scope_contracts import OpenScopeContext
from codex_agents.orchestration_api import OrchestrationScope
from test_framework import requirements
from codex_agents.host_paths import host_scratch_base as real_host_scratch_base



def audit_custody_sources(sources):
    """Closed module boundary: every nested primitive is checked, regardless of its name."""
    if 'contained_custody.py' not in sources:
        raise AssertionError('missing contained_custody.py structural boundary')
    tree = ast.parse(sources['contained_custody.py'])
    # These two helpers only decide the gate / validate already sampled stat data.
    pure_helpers = {'_guard_custody', '_descriptor_identity'}
    observers = {'contained_custody_marker', '_contained_record', 'remove_contained_run'}
    constants = {'CONTAINED_EXPORT_RECORD', 'CONTAINED_MODE_RECORD'}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name in pure_helpers:
            allowed = {'runner_refused', 'ValueError', 'stat.S_ISDIR', 'stat.S_IMODE'}
            for child in ast.walk(node):
                if isinstance(child, (ast.Import, ast.ImportFrom)) and not (
                    node.name == '_guard_custody' and isinstance(child, ast.ImportFrom)
                    and child.level == 1 and child.module == 'runner'
                    and [(a.name, a.asname) for a in child.names] == [('runner_refused', None)]):
                    raise AssertionError(node.name+' pure helper imports an unapproved dependency')
                if isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name) and child.value.id == 'os':
                    raise AssertionError(node.name+' pure helper contains os access')
                if isinstance(child, ast.Call) and ast.unparse(child.func) not in allowed:
                    raise AssertionError(node.name+' pure helper contains unapproved call')
            continue
        body = node.body
        if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            body = body[1:]
        expected = '_guard_custody(private_only=True)' if node.name in observers else '_guard_custody()'
        if node.name == 'remove_contained_run':
            expected = 'refused = '+expected
        if not body or ast.dump(body[0]) != ast.dump(ast.parse(expected).body[0]):
            raise AssertionError(node.name+' must have unconditional guard as first statement')
    for filename, source in sources.items():
        if filename == 'contained_custody.py':
            continue
        outside = ast.parse(source)
        aliases = {'contained_custody', 'codex_agents.contained_custody'}
        for node in ast.walk(outside):
            if isinstance(node, ast.Import):
                aliases.update(a.asname or a.name for a in node.names if a.name.endswith('contained_custody'))
            if isinstance(node, ast.ImportFrom):
                aliases.update(a.asname or a.name for a in node.names if a.name == 'contained_custody')
        # Preserve module provenance through ordinary local alias assignments.
        for _ in range(len(list(ast.walk(outside)))):
            before = set(aliases)
            for node in ast.walk(outside):
                if isinstance(node, ast.Assign) and ast.unparse(node.value) in aliases:
                    aliases.update(t.id for t in node.targets if isinstance(t, ast.Name))
            if aliases == before:
                break
        for node in ast.walk(outside):
            forbidden = (
                isinstance(node, ast.Constant) and isinstance(node.value, str)
                and any(name in node.value for name in ('contained-export.json', 'contained-mode', *constants))
                or isinstance(node, ast.Name) and node.id in constants
                or isinstance(node, ast.Attribute) and (node.attr in constants or
                    ast.unparse(node.value) in aliases and node.attr.startswith('_'))
                or isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'getattr'
                and node.args and ast.unparse(node.args[0]) in aliases
                or isinstance(node, ast.ImportFrom) and any(a.name in constants or a.name.startswith('_') or a.name == '*' for a in node.names)
                and node.module is not None and node.module.endswith('contained_custody')
            )
            if forbidden:
                raise AssertionError(filename+' mentions custody files/private names outside custody')


class ContainedPreparationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(container_launch, 'SETTINGS', container_launch.ContainerLaunchConfig('image', 'profile')))
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        self.fixture = fixtures.BridgeTestCase(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.temporary.cleanup)  # No service is started by these preparation-only tests.
        self.base = Path(os.path.realpath(self.fixture.temporary.name))
        self.share = self.base/'share'
        self.share.mkdir(mode=0o700)
        self.enterContext(mock.patch('codex_agents.host_paths.host_scratch_base',
                                     return_value=str(self.fixture.dispatch_parent.resolve())))
        self.runtime = cr.ContainerRuntime(self.fixture.project_id, workspace_base=str(self.share),
            state_root=str(self.fixture.state.root), login_recovery=False, platform='linux')
        self.launch_owner = container_launch.ContainerLauncher(self.runtime, mock.Mock(),
            container_launch.ContainerLaunchConfig('image', 'profile'))
        self.launch_owner.bind_preparation_runtime(self.runtime)
        self.addCleanup(self.launch_owner.close)
        self.scope = OrchestrationScope(self.fixture.project_id, 'primary', COLLECTOR_RUNTIME_DIGEST, 'supervisor', 1)
        route = self.fixture.bridged_route('codex')
        prospective = OpenScopeContext(self.scope, 'orc_'+'a'*48, self.fixture.assignment_for(route),
                                       self.fixture.task(), route, fixtures.PARENT_GRANT)
        self.payload = preparation.preparation_payload(prospective, self.fixture.project,
                                                       self.fixture.bundle, fixtures.CLEAN)
        self.marker = preparation.preparation_owner_marker(self.fixture.state.root, self.scope.project_id, 'f'*32)

    def build(self, **options):
        artifact, reason, workspace, unknown = preparation._build(self.payload, self.scope, self.marker, **options)
        self.assertIsNotNone(artifact, (reason, workspace, unknown))
        self.addCleanup(preparation._remove, workspace)
        return artifact, json.loads(artifact.payload)

    def refuse_at_export(self, expected, *, retained=False, **options):
        errors = []
        original = custody.contained_export
        def observed(*args):
            try:
                return original(*args)
            except Exception as error:
                errors.append(str(error))
                raise
        with mock.patch.object(custody, 'contained_export', side_effect=observed):
            artifact, reason, workspace, unknown = preparation._build(
                self.payload, self.scope, self.marker, contained=True, runtime=self.runtime, **options)
        self.assertIsNone(artifact)
        self.assertEqual('preparation_failed_at_workspace', reason)
        self.assertEqual(1, len(errors), errors)
        self.assertIn(expected, errors[0])
        if retained:
            self.assertIsNotNone(workspace)
            self.assertTrue(unknown)
            self.assertTrue(workspace.is_dir())
            self.assertEqual(b'contained\n', custody.contained_custody_marker(workspace).read_bytes())
            self.assertFalse(preparation._remove(workspace))
        else:
            self.assertIsNone(workspace, unknown)

    @requirements('N094-1', 'N094-2', why_not_scenario='Replace a checked shared component at each writer boundary; no outside writes.')
    def test_replacement_before_snapshot_and_worker_write_refuses(self):
        for writer in ('export_committed_snapshot', 'place_worker_result'):
            for link in (False, True):
                with self.subTest(writer=writer, link=link):
                    outside = self.base/('outside-'+writer+str(link))
                    outside.mkdir(mode=0o700)
                    original = getattr(bridge, writer)
                    replacements = []
                    moved_runs = []
                    errors = []
                    def replaced(*args, **kwargs):
                        export = args[2] if writer == 'export_committed_snapshot' else args[0]
                        run = export.parent
                        replacements.append(outside if link else run)
                        moved = run.with_name('moved-'+run.name)
                        run.rename(moved)
                        moved_runs.append(moved)
                        if link:
                            run.symlink_to(outside, target_is_directory=True)
                        else:
                            run.mkdir(mode=0o700)
                        (outside if link else run).joinpath('export').mkdir(mode=0o700)
                        try:
                            return original(*args, **kwargs)
                        except ValueError as error:
                            errors.append(str(error))
                            raise
                    with mock.patch.object(bridge, writer, side_effect=replaced), \
                            mock.patch.object(preparation, '_worker_input', return_value=fixtures.result()):
                        artifact, reason, workspace, unknown = preparation._build(
                            self.payload, self.scope, self.marker, contained=True, runtime=self.runtime)
                    self.assertIsNone(artifact)
                    self.assertEqual('preparation_export_failed' if writer == 'export_committed_snapshot'
                                     else 'preparation_failed_at_worker_result', reason)
                    self.assertEqual([], list((replacements[0]/'export').iterdir()))
                    self.assertEqual(['contained workspace component unavailable' if link
                                      else 'contained custody folder changed identity'], errors)
                    self.assertIsNone(workspace, unknown)
                    self.assertFalse(unknown)
                    self.assertFalse(moved_runs[0].exists())
                    self.assertEqual([], list((self.fixture.dispatch_parent/bridge.SCRATCH_CONTAINER).iterdir()))

    @requirements('N094-2', why_not_scenario='Missing or unreadable custody must retain contained private ownership.')
    def test_missing_or_unreadable_custody_retains_workspace(self):
        for missing in (True, False):
            artifact, data = self.build(contained=True, runtime=self.runtime)
            record = artifact.workspace/custody.CONTAINED_EXPORT_RECORD
            saved = record.read_bytes()
            if missing:
                record.unlink()
            else:
                record.write_text('{')
            with self.assertRaisesRegex(ValueError, 'custody record missing' if missing else 'Expecting property name'):
                custody.contained_run(artifact.workspace)
            self.assertFalse(preparation._remove(artifact.workspace))
            self.assertTrue(artifact.workspace.exists())
            self.assertTrue(Path(data['export']).exists())
            record.write_bytes(saved)
            record.chmod(0o600)
            self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('N094-2', why_not_scenario='Cleanup must find a renamed run by its recorded inode and leave a replacement alone.')
    def test_renamed_run_cleanup_follows_identity(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        moved = run.with_name('renamed-run')
        run.rename(moved)
        run.mkdir(mode=0o700)
        sentinel = run/'unowned'
        sentinel.write_text('keep')
        self.assertTrue(preparation._remove(artifact.workspace))
        self.assertFalse(moved.exists())
        self.assertEqual('keep', sentinel.read_text())

    @requirements('N094-2', why_not_scenario='A run moved out of its recorded parent must retain custody rather than claim absence.')
    def test_unlocated_run_identity_keeps_custody(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        moved = self.share/'moved-out-of-workspaces'
        run.rename(moved)
        with self.assertRaisesRegex(ValueError, 'identity not located; retain custody'):
            custody.remove_contained_run(artifact.workspace)
        self.assertFalse(preparation._remove(artifact.workspace))
        self.assertTrue((artifact.workspace/'cocolo-owner.json').exists())
        self.assertTrue((artifact.workspace/custody.CONTAINED_EXPORT_RECORD).exists())
        moved.rename(run)
        self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('N094-2', why_not_scenario='A durable complete intent precedes shared allocation and recovers a crash before mkdir.')
    def test_crash_between_record_and_run_creation_recovers(self):
        workspace = bridge.private_workspace('prepare-', claude=False, project_root=self.fixture.project)
        self.addCleanup(preparation._remove, workspace)
        preparation._write_owner_marker(workspace, self.marker)
        original = os.mkdir
        records = []
        synced = []
        original_sync = os.fsync
        def synced_descriptor(descriptor):
            info = os.fstat(descriptor)
            synced.append((info.st_dev, info.st_ino))
            return original_sync(descriptor)
        def crash(path, *args, **kwargs):
            if Path(path).name.startswith('run-'):
                record = workspace/custody.CONTAINED_EXPORT_RECORD
                try:
                    value = json.loads(record.read_bytes())
                except (FileNotFoundError, ValueError):
                    value = None
                records.append(value)
                if value is not None:
                    mode = (workspace/custody.CONTAINED_MODE_RECORD).stat()
                    private = workspace.stat()
                    mode_index = synced.index((mode.st_dev, mode.st_ino))
                    self.assertIn((private.st_dev, private.st_ino), synced[mode_index+1:])
                    root = self.share.stat()
                    self.assertIn((root.st_dev, root.st_ino), synced[:mode_index])
                raise OSError('simulated crash before shared creation')
            return original(path, *args, **kwargs)
        with mock.patch.object(os, 'mkdir', side_effect=crash), \
                mock.patch.object(os, 'fsync', side_effect=synced_descriptor):
            with self.assertRaisesRegex(OSError, 'simulated crash'):
                custody.contained_export(workspace, self.runtime)
        self.assertTrue(records)
        self.assertIsNotNone(records[0], 'complete durable custody must precede mkdir')
        self.assertEqual('reserved', records[0]['phase'])
        self.assertTrue(preparation._remove(workspace))

    @requirements('N094-1', 'N094-4', why_not_scenario='The preparation and launch guard must resolve XDG and name-only machines identically.')
    def test_preparation_and_guard_share_root_resolution(self):
        machine = cr.MachineSpec(name='cocolo', memory_mib=4096, cpus=2, disk_gib=30,
                                workspace_root=str(self.share), workspace_base=str(self.base))
        for layout in ('linux-xdg', 'mac-spec', 'mac-name'):
            with self.subTest(layout=layout), \
                    mock.patch.dict(os.environ, {'XDG_RUNTIME_DIR': str(self.share)}), \
                    mock.patch('codex_agents.container_launch.machine_for', return_value=machine), \
                    mock.patch('codex_agents.host_paths.sys', SimpleNamespace(platform='linux')), \
                    mock.patch('codex_agents.host_paths.host_scratch_base',
                               side_effect=real_host_scratch_base if layout == 'linux-xdg'
                               else lambda: str(self.fixture.dispatch_parent)):
                self.runtime.platform = 'linux' if layout == 'linux-xdg' else 'darwin'
                self.runtime.workspace_base = None
                self.runtime.machine_spec = machine if layout == 'mac-spec' else None
                self.runtime.machine = 'cocolo' if layout == 'mac-name' else None
                artifact, data = self.build(contained=True, runtime=self.runtime)
                root, protected = self.runtime._child_mount_guard()
                self.assertEqual(str(self.share), root)
                intended = [(data['export'], '/workspace', False), ('/dev/null', CHILD_CONTAINMENT_FILE, False)]
                mounts = [dict(Type='bind', Source=s, Destination=t, RW=w) for s,t,w in intended]
                self.assertIsNone(cr.engine_mount_refusal(cr.share_layout(root), mounts, protected, intended=intended))
        self.runtime.machine = 'unknown'
        with mock.patch('codex_agents.container_launch.machine_for', return_value=machine):
            with self.assertRaisesRegex(ValueError, 'not known'):
                self.runtime._child_mount_guard()
            self.refuse_at_export('not known')

    @requirements('G4A0-AB11', why_not_scenario='Name-only Darwin runtime resolves its stored root before real preparation allocation.')
    def test_name_only_machine_checks_resolved_root_instead_of_workspace_base(self):
        alias = self.base/'unrelated-base-alias'
        alias.symlink_to(self.fixture.state.root, target_is_directory=True)
        self.runtime.platform = 'darwin'
        self.runtime.machine = 'cocolo'
        self.runtime.workspace_base = str(alias)
        machine = cr.MachineSpec('cocolo', str(self.share), 4096, 2, 30, str(self.base))
        with mock.patch.object(container_launch, 'machine_for', return_value=machine):
            artifact, data = self.build(contained=True, runtime=self.runtime)
        self.assertEqual(self.share/'workspaces', Path(data['export']).parent.parent)
        self.assertTrue(artifact.workspace.exists())

    @requirements('G4A0-AB11', why_not_scenario='Resolved name-only root aliases state; production export refuses before shared allocation.')
    def test_name_only_machine_resolved_protected_alias_refuses_before_allocation(self):
        alias = self.base/'state-alias'
        alias.symlink_to(self.fixture.state.root, target_is_directory=True)
        self.runtime.platform = 'darwin'
        self.runtime.machine = 'cocolo'
        self.runtime.workspace_base = None
        machine = cr.MachineSpec('cocolo', str(alias), 4096, 2, 30, str(self.base))
        before = set(self.fixture.state.root.rglob('*'))
        with mock.patch.object(container_launch, 'machine_for', return_value=machine):
            self.refuse_at_export('protected')
        self.assertEqual(before, set(self.fixture.state.root.rglob('*')))
        self.assertEqual([], list(self.share.iterdir()))

    @requirements('G4A0-AB11', why_not_scenario='An accessor-boundary alias to an unprotected root must refuse before entering allocation.')
    def test_name_only_machine_nonprotected_accessor_alias_never_enters_allocation(self):
        alias = self.base/'share-alias'
        alias.symlink_to(self.share, target_is_directory=True)
        self.runtime.platform = 'darwin'
        self.runtime.machine = 'cocolo'
        self.runtime.workspace_base = None
        # The production accessor canonicalizes machine roots. Exercise the
        # defensive alias check at its boundary so protected-root checks cannot
        # mask its removal (the target is the otherwise accepted shared folder).
        self.assertFalse(cr.overlaps_protected(str(self.share), cr.protected_roots(self.runtime.state_root)))
        with mock.patch.object(cr, 'contained_share_root', return_value=str(alias)), \
                mock.patch.object(custody, 'folder_identity', wraps=custody.folder_identity) as identity, \
                mock.patch.object(custody, '_mark_contained_workspace') as mark, \
                mock.patch.object(custody, '_private_child_at') as allocate:
            self.refuse_at_export('unknown or aliased')
            identity.assert_not_called()
            mark.assert_not_called()
            allocate.assert_not_called()

    @requirements('N094-1', 'N094-2', 'N094-4', why_not_scenario='Real bridge preparation and production mount guard, without starting an engine.')
    def test_contained_export_is_private_separate_and_accepted_by_launch_guard(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        export, control = Path(data['export']), Path(data['control'])
        self.assertEqual(self.share/'workspaces', export.parent.parent)
        self.assertEqual('export', export.name)
        self.assertNotEqual(artifact.workspace, export.parent)
        self.assertEqual(artifact.workspace, control.parent)
        self.assertFalse(cr.overlaps_protected(str(control.parent), (str(self.share),)))
        self.assertTrue((control.parent/'cocolo-owner.json').is_file())
        self.assertFalse((export.parent/'cocolo-owner.json').exists())
        self.assertEqual('marker\n', (export/'source.txt').read_text())
        for folder in (export.parent.parent, export.parent, export, control):
            info = folder.lstat()
            self.assertEqual((0o700, os.geteuid()), (stat.S_IMODE(info.st_mode), info.st_uid))
            self.assertEqual(str(folder), os.path.realpath(folder))
        root, guarded = self.runtime._child_mount_guard()
        intended = [(str(export), '/workspace', False), ('/dev/null', CHILD_CONTAINMENT_FILE, False)]
        mounts = [dict(Type='bind', Source=s, Destination=t, RW=w) for s,t,w in intended]
        self.assertIsNone(cr.engine_mount_refusal(cr.share_layout(root), mounts, guarded, intended=intended))
        mounts[0]['Source'] = str(control.parent)
        refused_rows = [(str(control.parent), '/workspace', False), ('/dev/null', CHILD_CONTAINMENT_FILE, False)]
        refusal = cr.engine_mount_refusal(cr.share_layout(root), mounts, guarded, intended=refused_rows)
        self.assertEqual('mount_outside_layout', refusal.reason)
        self.assertTrue(preparation._remove(artifact.workspace))
        self.assertFalse(export.parent.exists())
        self.assertFalse(control.parent.exists())

    @requirements('N094-1', why_not_scenario='Filesystem allocation against both runtime root selection branches.')
    def test_mac_uses_machine_share_and_runs_have_unique_tokens(self):
        self.runtime.machine_spec = cr.MachineSpec(name='cocolo', memory_mib=4096, cpus=2, disk_gib=30, workspace_root=str(self.share),
                                                  workspace_base=str(self.base))
        first, a = self.build(contained=True, runtime=self.runtime)
        second, b = self.build(contained=True, runtime=self.runtime)
        self.assertNotEqual(a['export'], b['export'])
        self.assertEqual(self.share/'workspaces', Path(a['export']).parent.parent)
        self.assertNotEqual(first.workspace, second.workspace)

    @requirements('N094-1', why_not_scenario='Refusal matrix uses real directories and links, no engine.')
    def test_unknown_aliased_unsafe_and_protected_roots_refuse(self):
        link = self.base/'alias'
        link.symlink_to(self.share, target_is_directory=True)
        for root, expected in ((None, 'unknown'), (str(link), 'aliased'),
                               (str(self.fixture.state.root), 'protected'),
                               (str(self.fixture.dispatch_parent/'codex-agents-scratch'), 'protected')):
            with self.subTest(root=root):
                self.runtime.workspace_base = root
                with mock.patch.dict(os.environ), \
                        mock.patch('codex_agents.host_paths.host_scratch_base',
                                   return_value=None if root is None else str(self.fixture.dispatch_parent)):
                    os.environ.pop('XDG_RUNTIME_DIR', None)
                    self.refuse_at_export('no workspace base' if root is None else expected)
        self.runtime.workspace_base = str(self.share)
        self.share.chmod(0o755)
        self.addCleanup(self.share.chmod, 0o700)
        self.refuse_at_export('mode 0700')

    @requirements('N094-1', why_not_scenario='Preplanted workspace links and modes must refuse before export.')
    def test_workspace_component_link_or_public_mode_refuses(self):
        target = self.base/'other'
        target.mkdir(mode=0o700)
        component = self.share/'workspaces'
        component.symlink_to(target, target_is_directory=True)
        self.refuse_at_export('unavailable', retained=True)
        self.assertEqual([], list(target.iterdir()))
        component.unlink()
        component.mkdir(mode=0o755)
        self.refuse_at_export('owner-only', retained=True)
        self.assertEqual([], list(component.iterdir()))

    @requirements('N094-2', why_not_scenario='Inject an export failure after allocation; both real locations must disappear.')
    def test_export_failure_cleans_private_and_shared_workspaces(self):
        with mock.patch.object(bridge, 'export_committed_snapshot', side_effect=ValueError('export refused')):
            artifact, reason, workspace, unknown = preparation._build(
                self.payload, self.scope, self.marker, contained=True, runtime=self.runtime)
        self.assertEqual((None, 'preparation_export_failed', None, False), (artifact, reason, workspace, unknown))
        self.assertEqual([], list((self.share/'workspaces').iterdir()))
        self.assertEqual([], list((self.fixture.dispatch_parent/bridge.SCRATCH_CONTAINER).iterdir()))

    @requirements('N094-2', why_not_scenario='Recorded cleanup retains private custody when shared removal fails, then retries.')
    def test_failed_shared_cleanup_retains_record_and_recovery_removes_both(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        with mock.patch.object(custody, 'remove_contained_run', side_effect=OSError('injected removal failure')) as removal:
            self.assertFalse(preparation._remove(artifact.workspace))
        removal.assert_called_once_with(artifact.workspace)
        self.assertTrue(artifact.workspace.exists())
        self.assertTrue(Path(data['export']).exists())
        self.assertTrue(preparation.remove_recorded_workspace(str(artifact.workspace)))
        self.assertFalse(Path(data['export']).parent.exists())
        self.assertFalse(artifact.workspace.exists())

    @requirements('N094-3', why_not_scenario='Same provider and real preparation, contained flag absent or false.')
    def test_host_default_and_explicit_false_keep_original_private_layout(self):
        for options in ({}, {'contained': False, 'runtime': self.runtime}):
            artifact, data = self.build(**options)
            self.assertEqual(str(artifact.workspace/'export'), data['export'])
            self.assertEqual(str(artifact.workspace/'control'), data['control'])
            self.assertEqual(['cocolo-owner.json', 'control', 'export', 'tmp'], sorted(p.name for p in artifact.workspace.iterdir()))
        self.assertEqual([], list(self.share.iterdir()))

    @requirements('N094-1', why_not_scenario='Replace the export object while keeping its path and mode; identity must be bound through preparation.')
    def test_replaced_export_object_is_refused(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        export = Path(data['export'])
        export.rename(export.with_name('old-export'))
        export.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError, 'identity'):
            custody.check_contained_export(artifact.workspace, export)

    @requirements('N094-2', why_not_scenario='Real worker-result copying and adapter preparation receive the shared export and private scratch separately.')
    def test_worker_result_and_adapter_checks_use_shared_export(self):
        from codex_agents.installed_catalogue import provider_adapter
        adapter = provider_adapter('codex')
        checked = []
        original = adapter.preparation_refusal
        def check(runtime, environ, export, executable, workspace):
            checked.append((export, workspace))
            return original(runtime, environ, export, executable, workspace)
        with mock.patch.object(preparation, '_worker_input', return_value=fixtures.result()), \
                mock.patch.object(type(adapter), 'preparation_refusal', side_effect=check):
            artifact, data = self.build(contained=True, runtime=self.runtime)
        export = Path(data['export'])
        self.assertEqual([(export, artifact.workspace)], checked)
        self.assertTrue((export/data['worker_result_path']).is_file())
        self.assertFalse((artifact.workspace/data['worker_result_path']).exists())

    @requirements('N094-1', 'N094-2', why_not_scenario='Real lane, export and pool handoff without starting a child or control listener.')
    def test_lane_retains_export_ownership_and_discards_both_locations(self):
        import time
        from codex_agents.codex_worker import CodexWorkerPool, CodexWorkerLimits, MAX_PACKET_BYTES
        from codex_agents.owned_execution import OwnedExecutionRegistry
        pool = CodexWorkerPool(OwnedExecutionRegistry(), CodexWorkerLimits(1, 2*MAX_PACKET_BYTES))
        context = preparation.PreparationContext(self.payload)
        lane = preparation.CodexPreparationLane(self.scope, pool,
            preparation.PreparationLimits(1, preparation.MAX_PREPARATION_BYTES, preparation.MAX_PREPARATION_EXPORT_BYTES),
            authorizer=lambda value: value is context, contained=True, runtime=self.runtime,
            launch_owner=self.launch_owner)
        def close():
            lane.request_close()
            for slot in lane._slots:
                slot.thread.join(5)
                self.assertFalse(slot.thread.is_alive())
            pool.close()
            for slot in pool._slots:
                slot.thread.join(5)
                self.assertFalse(slot.thread.is_alive())
        self.addCleanup(close)
        lane.set_owner(self.fixture.state.root, self.scope.project_id, 'f'*32)
        handle = lane.submit(context)
        deadline = time.monotonic()+10
        while lane.snapshot(handle)['state'] not in {'ready', 'failed', 'unknown'}:
            lane.drive()
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.002)
        self.assertEqual('ready', lane.snapshot(handle)['state'], lane.snapshot(handle))
        prepared = lane.prepared(handle)
        self.assertEqual(self.share/'workspaces', prepared.export.parent.parent)
        original_export = prepared.export
        object.__setattr__(prepared, 'export', prepared.workspace)
        with self.assertRaisesRegex(preparation.PreparationError, 'preparation_not_authorized'):
            lane.prepared(handle)
        object.__setattr__(prepared, 'export', original_export)
        lane.discard(handle)
        while lane.snapshot(handle)['state'] not in {'cleaned', 'unknown'}:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.002)
        self.assertEqual('cleaned', lane.snapshot(handle)['state'])
        self.assertFalse(original_export.parent.exists())
        self.assertFalse(prepared.workspace.exists())
        lane.retire(handle)

    @requirements('N094-1', 'N094-2', why_not_scenario='A ready lane must revalidate inode identity, even with unchanged Path objects.')
    def test_prepared_export_rechecks_filesystem_identity(self):
        import time
        from codex_agents.codex_worker import CodexWorkerPool, CodexWorkerLimits, MAX_PACKET_BYTES
        from codex_agents.owned_execution import OwnedExecutionRegistry
        pool = CodexWorkerPool(OwnedExecutionRegistry(), CodexWorkerLimits(1, 2*MAX_PACKET_BYTES))
        context = preparation.PreparationContext(self.payload)
        lane = preparation.CodexPreparationLane(self.scope, pool,
            preparation.PreparationLimits(1, preparation.MAX_PREPARATION_BYTES, preparation.MAX_PREPARATION_EXPORT_BYTES),
            authorizer=lambda value: value is context, contained=True, runtime=self.runtime,
            launch_owner=self.launch_owner)
        def close():
            lane.request_close()
            for slot in lane._slots:
                slot.thread.join(5)
                self.assertFalse(slot.thread.is_alive())
            pool.close()
            for slot in pool._slots:
                slot.thread.join(5)
                self.assertFalse(slot.thread.is_alive())
        self.addCleanup(close)
        lane.set_owner(self.fixture.state.root, self.scope.project_id, 'f'*32)
        handle = lane.submit(context)
        deadline = time.monotonic()+10
        while lane.snapshot(handle)['state'] not in {'ready', 'failed', 'unknown'}:
            lane.drive()
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.002)
        self.assertEqual('ready', lane.snapshot(handle)['state'], lane.snapshot(handle))
        prepared = lane.prepared(handle)
        cleanup = mock.Mock()
        preparation.verify_contained_mount(prepared, remove_created=cleanup)
        cleanup.assert_not_called()
        moved = prepared.export.with_name('saved-export')
        prepared.export.rename(moved)
        prepared.export.mkdir(mode=0o700)
        cleanup = mock.Mock()
        with self.assertRaisesRegex(preparation.PreparationError, 'preparation_not_authorized'):
            preparation.verify_contained_mount(prepared, remove_created=cleanup)
        cleanup.assert_called_once_with()
        with self.assertRaisesRegex(preparation.PreparationError, 'preparation_not_authorized'):
            lane.prepared(handle)
        prepared.export.rmdir()
        moved.rename(prepared.export)
        lane.discard(handle)

    @requirements('N094-1', 'N094-2', why_not_scenario='Replace the pinned run during blob read: actual writes cannot follow the new link.')
    def test_replacement_during_snapshot_write_is_pinned(self):
        outside = self.base/'outside-during-write'
        outside.mkdir(mode=0o700)
        original = bridge._export_git
        changed = []
        def replace_during_read(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[1:3] == ('cat-file', 'blob') and not changed:
                run = next((self.share/'workspaces').iterdir())
                moved = run.with_name('moved-'+run.name)
                run.rename(moved)
                run.symlink_to(outside, target_is_directory=True)
                (outside/'export').mkdir(mode=0o700)
                changed.append(moved)
            return result
        with mock.patch.object(bridge, '_export_git', side_effect=replace_during_read):
            artifact, reason, workspace, unknown = preparation._build(
                self.payload, self.scope, self.marker, contained=True, runtime=self.runtime)
        self.assertTrue(changed)
        self.assertEqual((None, 'preparation_export_failed', None, False), (artifact, reason, workspace, unknown))
        self.assertEqual([], list((outside/'export').iterdir()))
        self.assertFalse(changed[0].exists())

    @requirements('N094-2', why_not_scenario='Crash just after mkdir has only empty reserved custody and recovers automatically.')
    def test_crash_after_run_mkdir_recovers_reserved_custody(self):
        workspace = bridge.private_workspace('prepare-', claude=False, project_root=self.fixture.project)
        self.addCleanup(preparation._remove, workspace)
        preparation._write_owner_marker(workspace, self.marker)
        original = custody._write_custody
        def crash(private, record):
            if record['phase'] == 'allocated':
                raise OSError('crash before inode custody persisted')
            return original(private, record)
        with mock.patch.object(custody, '_write_custody', side_effect=crash):
            with self.assertRaisesRegex(OSError, 'crash before inode custody'):
                custody.contained_export(workspace, self.runtime)
        self.assertEqual('reserved', json.loads((workspace/custody.CONTAINED_EXPORT_RECORD).read_bytes())['phase'])
        (workspace/(custody.CONTAINED_EXPORT_RECORD+'.new')).write_text('{')  # interrupted atomic update
        self.assertTrue(preparation._remove(workspace))
        self.assertEqual([], list((self.share/'workspaces').iterdir()))

    @requirements('N094-1', 'N094-4', why_not_scenario='An invalid Mac setting rejected by the child root accessor is also rejected before allocation.')
    def test_invalid_mac_root_is_refused_at_preparation(self):
        self.runtime.machine_spec = cr.MachineSpec(name='cocolo', memory_mib=4096, cpus=2, disk_gib=30,
            workspace_root=str(self.share), workspace_base=str(self.share))
        with self.assertRaisesRegex(ValueError, 'not usable'):
            self.runtime._child_mount_guard()
        self.refuse_at_export('not usable')
        self.assertEqual([], list(self.share.iterdir()))

    @requirements('N094-1', why_not_scenario='Change mode between the path check and descriptor open; the opened object must also be private.')
    def test_opened_folder_rechecks_ownership_and_mode(self):
        from codex_agents import container_launch
        original = container_launch._require_private_folder
        def changed(folder):
            original(folder)
            Path(folder).chmod(0o755)
        self.addCleanup(self.share.chmod, 0o700)
        with mock.patch.object(container_launch, '_require_private_folder', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'owner-only'):
                custody.folder_identity(self.share)

    @requirements('N094-2', 'G4A1-LATER', why_not_scenario='Failure before custody serialization leaves marker-only evidence, which must retain private custody.')
    def test_custody_serialization_failure_cleans_both_locations(self):
        from codex_agents import learning_contracts
        original = learning_contracts.canonical_json
        def failing_record(value):
            if type(value) is dict and 'run_identity' in value:
                raise OSError('injected custody serialization failure')
            return original(value)
        with mock.patch.object(learning_contracts, 'canonical_json', side_effect=failing_record):
            artifact, reason, workspace, unknown = preparation._build(
                self.payload, self.scope, self.marker, contained=True, runtime=self.runtime)
        self.assertIsNone(artifact)
        self.assertEqual('preparation_failed_at_workspace', reason)
        self.assertIsNotNone(workspace)
        self.assertTrue(unknown)
        self.assertEqual([], list((self.share/'workspaces').iterdir()))
        self.assertTrue(workspace.is_dir())
        self.assertEqual(b'contained\n', custody.contained_custody_marker(workspace).read_bytes())
        self.assertFalse(preparation._remove(workspace))

    @requirements('N094-4', why_not_scenario='Actual pre-start mount verification on a real bridge export, with only effective inspect data supplied by a fake engine.')
    def test_production_effective_mount_check_accepts_export_and_refuses_root_ancestors(self):
        from dataclasses import replace
        artifact, data = self.build(contained=True, runtime=self.runtime)
        spec = cr.ContainerSpec(run_id='a'*32, image='example@sha256:'+'a'*64,
            command=('true',), workspace=data['export'], seccomp_profile=cr.BUNDLED_SECCOMP_PATH)
        identity = self.runtime.identity(spec.run_id)
        # The export is a real credential-free non-git tree; the production view
        # planner and exact intended rows are used, as in _launch_reviewed.
        binds, masks, _, _ = self.runtime._repository_view(spec)
        intended = self.runtime._planned_mounts(spec, binds, masks)
        mounts = [dict(Type='bind', Source=s, Destination=t, RW=w) for s,t,w in intended]
        with mock.patch.object(self.runtime, '_inspect', return_value={'Mounts': mounts}):
            self.assertIsNone(self.runtime._effective_mount_refusal(spec, identity))
        # Widen only the Linux fixture's configured workspace base so the real
        # repository planner admits private scratch. The real protected_roots
        # must then reject that source through the production effective check.
        refused_spec = replace(spec, workspace=str(artifact.workspace))
        with mock.patch.object(self.runtime, 'workspace_base', str(self.base)):
            binds, masks, _, _ = self.runtime._repository_view(refused_spec)
            rows = self.runtime._planned_mounts(refused_spec, binds, masks)
            mounts = [dict(Type='bind', Source=s, Destination=t, RW=w) for s,t,w in rows]
            with mock.patch.object(self.runtime, '_inspect', return_value={'Mounts': mounts}):
                refusal = self.runtime._effective_mount_refusal(refused_spec, identity)
        self.assertEqual('mount_outside_layout', refusal.reason)
        for source in (str(artifact.workspace), str(self.share), str(self.share.parent)):
            refused_spec = replace(spec, workspace=source)
            rows = self.runtime._planned_mounts(refused_spec, (), ())
            mounts = [dict(Type='bind', Source=s, Destination=t, RW=w) for s,t,w in rows]
            root, guarded = self.runtime._child_mount_guard()
            refusal = cr.engine_mount_refusal(cr.share_layout(root), mounts, guarded, intended=rows)
            self.assertEqual('mount_outside_layout', refusal.reason, source)

    @requirements('N094-1', why_not_scenario='Linux falls back only to a known XDG runtime base, never the Mac cache or an arbitrary temporary directory.')
    def test_linux_xdg_fallback_allocates_under_the_known_runtime_base(self):
        self.runtime.workspace_base = None
        with mock.patch.dict(os.environ, {'XDG_RUNTIME_DIR': str(self.share)}, clear=True), \
                mock.patch('codex_agents.host_paths.host_scratch_base', return_value=str(self.share)):
            artifact, data = self.build(contained=True, runtime=self.runtime)
            self.assertEqual(self.share/'workspaces', Path(data['export']).parent.parent)
            self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('N094-2', why_not_scenario='Replace a run immediately before its final removal; an unrelated directory must survive.')
    def test_replacement_at_final_removal_is_not_deleted(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        original = os.rmdir
        original_rename = os.rename
        moved = run.with_name('saved-before-removal')
        replaced = []
        def substitute(path):
            if path == run.name and not replaced:
                original_rename(run, moved)
                run.mkdir(mode=0o700)
                info = run.stat()
                replaced.append((info.st_dev, info.st_ino))
        def replace(path, *args, **kwargs):
            substitute(path)
            return original(path, *args, **kwargs)
        def rename(source, target, *args, **kwargs):
            substitute(source)
            return original_rename(source, target, *args, **kwargs)
        with mock.patch.object(os, 'rmdir', side_effect=replace), \
                mock.patch.object(os, 'rename', side_effect=rename):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertTrue(replaced)
        replacements = [p for p in run.parent.rglob('*') if p.is_dir()
                        and (p.stat().st_dev, p.stat().st_ino) == replaced[0]]
        self.assertEqual(1, len(replacements), 'replacement inode must survive removal')
        self.assertTrue(artifact.workspace.exists())
        replacements[0].rmdir()
        moved.rename(run)
        self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('N094-2', why_not_scenario='Reserved recovery carries the identity checked at emptiness across its next open.')
    def test_reserved_recovery_does_not_adopt_nonempty_replacement(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        # Model the durable state just after mkdir and before allocated custody.
        (run/'export'/'source.txt').unlink()
        import shutil
        shutil.rmtree(run/'export')
        path = artifact.workspace/custody.CONTAINED_EXPORT_RECORD
        record = json.loads(path.read_bytes())
        record.update(phase='reserved', run_identity=None, export_identity=None)
        path.write_text(json.dumps(record))
        original = custody._recorded_run_name
        moved = run.with_name('saved-reserved')
        changed = []
        def replace(parent, record):
            result = original(parent, record)
            if not changed:
                run.rename(moved)
                run.mkdir(mode=0o700)
                (run/'unowned').write_text('keep')
                changed.append(True)
            return result
        with mock.patch.object(custody, '_recorded_run_name', side_effect=replace):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual('keep', (run/'unowned').read_text())
        self.assertTrue(artifact.workspace.exists())
        (run/'unowned').unlink()
        run.rmdir()
        moved.rename(run)
        self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('N094-2', why_not_scenario='Removed custody is terminal, even if an unrelated object reuses the old identity.')
    def test_removed_phase_does_not_reopen_or_scan_shared_root(self):
        artifact, _ = self.build(contained=True, runtime=self.runtime)
        custody.remove_contained_run(artifact.workspace)
        self.assertEqual('removed', custody._contained_record(artifact.workspace)['phase'])
        with mock.patch.object(custody, '_contained_parent', side_effect=AssertionError('must not touch shared root')):
            self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('N094-2', why_not_scenario='Excessive tree depth and work refuse cleanup while retaining private custody.')
    def test_cleanup_depth_and_entry_limits_retain_custody(self):
        for limit in ('CONTAINED_REMOVE_MAX_DEPTH', 'CONTAINED_REMOVE_MAX_ENTRIES'):
            with self.subTest(limit=limit):
                artifact, data = self.build(contained=True, runtime=self.runtime)
                export = Path(data['export'])
                (export/'nested').mkdir(mode=0o700)
                (export/'nested'/'leaf').write_text('owned')
                with mock.patch.object(custody, limit, 1, create=True):
                    self.assertFalse(preparation._remove(artifact.workspace))
                self.assertTrue(artifact.workspace.exists())
                self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('N094-1', 'N094-4', why_not_scenario='Injected platform and launch config select the same root without launching a VM.')
    def test_platform_and_config_root_resolution(self):
        from codex_agents import container_launch
        configured = self.base/'configured-share'
        configured.mkdir(mode=0o700)
        config = SimpleNamespace(workspace_base=str(configured))
        self.runtime.launch_config = config
        for platform in ('darwin', 'linux'):
            with self.subTest(platform=platform), \
                    mock.patch.object(self.runtime, 'platform', platform):
                if platform == 'darwin':
                    with self.assertRaisesRegex(ValueError, 'machine'):
                        self.runtime._child_mount_guard()
                    self.refuse_at_export('machine')
                    self.assertEqual([], list(configured.iterdir()))
                else:
                    with mock.patch.object(container_launch, 'egress_share_root', wraps=container_launch.egress_share_root) as accessor:
                        artifact, data = self.build(contained=True, runtime=self.runtime)
                        self.assertEqual(str(configured), self.runtime._child_mount_guard()[0])
                    self.assertEqual(configured/'workspaces', Path(data['export']).parent.parent)
                    self.assertTrue(all(call.args == (self.runtime, config) for call in accessor.call_args_list))

    @requirements('N094-2', 'N094B-R3', why_not_scenario='Nested directory replacement at final removal must survive just like a replaced run root.')
    def test_nested_directory_replacement_before_removal_is_not_deleted(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        (Path(data['export'])/'nested-race').mkdir(mode=0o700)
        original_rmdir, original_rename = os.rmdir, os.rename
        replacements = []
        def substitute(name, parent):
            if name == 'nested-race' and not replacements:
                original_rename(name, 'saved-nested', src_dir_fd=parent, dst_dir_fd=parent)
                os.mkdir(name, 0o700, dir_fd=parent)
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=parent)
                try:
                    fd = os.open('keep', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=child)
                    os.write(fd, b'replacement contents')
                    os.close(fd)
                finally:
                    os.close(child)
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                replacements.append((info.st_dev, info.st_ino))
        def rmdir(name, *args, **kwargs):
            substitute(name, kwargs.get('dir_fd'))
            return original_rmdir(name, *args, **kwargs)
        def rename(name, target, *args, **kwargs):
            substitute(name, kwargs.get('src_dir_fd'))
            return original_rename(name, target, *args, **kwargs)
        with mock.patch.object(os, 'rmdir', side_effect=rmdir), mock.patch.object(os, 'rename', side_effect=rename):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertTrue(replacements)
        surviving = [p for p in (self.share/'workspaces').rglob('*') if p.is_dir()
                     and (p.stat().st_dev, p.stat().st_ino) == replacements[0]]
        self.assertEqual(1, len(surviving), 'nested replacement must not be deleted')
        self.assertTrue(artifact.workspace.exists())
        record = custody._contained_record(artifact.workspace)
        self.assertIsNotNone(record)
        self.assertIn(list(replacements[0]), record.get('rejections', []))
        for _ in range(2):
            self.assertFalse(preparation._remove(artifact.workspace))
            surviving = [p for p in (self.share/'workspaces').rglob('*') if p.is_dir()
                         and (p.stat().st_dev, p.stat().st_ino) == replacements[0]]
            self.assertEqual(1, len(surviving), 'replacement inode must survive every retry')
            self.assertEqual('replacement contents', (surviving[0]/'keep').read_text())
            self.assertTrue((artifact.workspace/custody.CONTAINED_EXPORT_RECORD).exists())

    @requirements('N094B-R1', why_not_scenario='Closed real GL-ACT-3 gate refuses helper and actual preparation lane without any allocation.')
    def test_runner_off_creates_no_contained_custody(self):
        from codex_agents.codex_worker import CodexWorkerPool, CodexWorkerLimits, MAX_PACKET_BYTES
        from codex_agents.owned_execution import OwnedExecutionRegistry
        workspace = bridge.private_workspace('prepare-', claude=False, project_root=self.fixture.project)
        self.addCleanup(preparation._remove, workspace)
        initial = set(workspace.rglob('*'))
        context = preparation.PreparationContext(self.payload)
        pool = CodexWorkerPool(OwnedExecutionRegistry(), CodexWorkerLimits(1, 2*MAX_PACKET_BYTES))
        self.addCleanup(pool.close)
        for settings, blockers in ((None, ()), (container_launch.SETTINGS, (('test', 'closed'),))):
            with self.subTest(settings=settings, blockers=blockers), \
                    mock.patch.object(container_launch, 'SETTINGS', settings), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', blockers):
                with self.assertRaisesRegex(ValueError, 'containers are switched off'):
                    custody.contained_export(workspace, self.runtime)
                self.assertEqual(initial, set(workspace.rglob('*')))
                self.assertEqual([], list(self.share.iterdir()))
                before = set(self.fixture.dispatch_parent.rglob('*'))
                with mock.patch.object(bridge, 'private_workspace', wraps=bridge.private_workspace) as allocated:
                    with self.assertRaisesRegex(preparation.PreparationError, 'preparation_not_authorized'):
                        preparation.CodexPreparationLane(self.scope, pool,
                            preparation.PreparationLimits(1, preparation.MAX_PREPARATION_BYTES,
                                                          preparation.MAX_PREPARATION_EXPORT_BYTES),
                            authorizer=lambda value: value is context, contained=True, runtime=self.runtime,
                            launch_owner=self.launch_owner)
                    allocated.assert_not_called()
                self.assertEqual(before, set(self.fixture.dispatch_parent.rglob('*')))
                self.assertEqual([], list(self.share.iterdir()))

    @requirements('N094B-R2', why_not_scenario='Closed gate retains existing custody and never opens the share; host no-record cleanup remains unchanged.')
    def test_runner_off_cleanup_retains_custody_without_shared_access(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        record = (artifact.workspace/custody.CONTAINED_EXPORT_RECORD).read_bytes()
        with mock.patch.object(container_launch, 'SETTINGS', None), \
                mock.patch.object(custody, '_contained_parent', side_effect=AssertionError('shared access')), \
                mock.patch('sys.stderr') as stderr:
            self.assertFalse(custody.remove_contained_run(artifact.workspace))
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual(record, (artifact.workspace/custody.CONTAINED_EXPORT_RECORD).read_bytes())
        self.assertTrue(Path(data['export']).exists())
        lines = ''.join(c.args[0] for c in stderr.write.call_args_list).splitlines()
        self.assertEqual(['Contained cleanup retained custody because containers are switched off.']*2, lines)
        host, _ = self.build()
        with mock.patch.object(container_launch, 'SETTINGS', None), \
                mock.patch.object(custody, '_contained_parent', side_effect=AssertionError('shared access')):
            self.assertIsNone(custody.remove_contained_run(host.workspace))
            self.assertTrue(preparation._remove(host.workspace))
        self.assertFalse(host.workspace.exists())

    @requirements('N094B-R1', 'N094B-R2', why_not_scenario='Call custody and shared-path primitives directly with real descriptors under each closed runner gate.')
    def test_runner_off_refuses_each_custody_primitive_without_filesystem_effects(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        workspace, export = artifact.workspace, Path(data['export'])
        record = custody._contained_record(workspace)
        callbacks = []
        def capture(*args, **kwargs):
            callbacks.append(kwargs['persist'])
            raise ValueError('capture persist without deletion')
        with mock.patch.object(custody, '_remove_contained_tree', side_effect=capture):
            with self.assertRaisesRegex(ValueError, 'capture persist'):
                custody.remove_contained_run(workspace)
        def snapshot(root):
            result = {}
            for path in (root, *sorted(root.rglob('*'))):
                info = path.lstat()
                result[str(path.relative_to(root))] = (
                    info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
                    path.read_bytes() if path.is_file() else None)
            return result
        with contextlib.ExitStack() as descriptors:
            private = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY)
            parent = os.open(export.parent.parent, os.O_RDONLY | os.O_DIRECTORY)
            descriptors.callback(os.close, private)
            descriptors.callback(os.close, parent)
            cases = [
                ('_mark_contained_workspace', lambda: custody._mark_contained_workspace(workspace), False),
                ('_write_custody', lambda: custody._write_custody(private, record), False),
                ('persist', callbacks[0], False),
                ('write_contained_file', lambda: custody.write_contained_file(parent, ['new'], b'blob'), False),
                ('write_contained_worker_result', lambda: custody.write_contained_worker_result(parent, 'input', 'worker', b'{}'), False),
                ('discard_contained_marker', lambda: custody.discard_contained_marker(workspace), False),
                ('contained_export', lambda: custody.contained_export(workspace, self.runtime), False),
                ('_contained_parent', lambda: custody._contained_parent(workspace, record), True),
                ('_remove_contained_tree', lambda: custody._remove_contained_tree(parent, export.parent.name,
                    record['run_identity'], record=record, persist=callbacks[0]), False),
                ('_detached_contained_child', lambda: custody._detached_contained_child(parent, export.parent.name,
                    record['run_identity'], record=record, persist=callbacks[0]), True),
                ('_removal_target', lambda: custody._removal_target(parent, record), True),
                ('contained_run', lambda: custody.contained_run(workspace), False),
                ('pinned_contained_export', lambda: custody.pinned_contained_export(workspace, export), True),
                ('check_contained_export', lambda: custody.check_contained_export(workspace, export), False),
                ('_recorded_run_name', lambda: custody._recorded_run_name(parent, record), False),
                ('_folder_identity', lambda: custody.folder_identity(self.share), False),
                ('_private_child_at', lambda: custody._private_child_at(parent, export.parent.name, create=True), True),
            ]
            before = snapshot(workspace.parent), snapshot(self.share)
            for settings, blockers in ((None, ()), (container_launch.SETTINGS, (('test', 'closed'),))):
                for name, call, managed in cases:
                    with self.subTest(helper=name, settings=settings, blockers=blockers), \
                            mock.patch.object(container_launch, 'SETTINGS', settings), \
                            mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', blockers):
                        with contextlib.ExitStack() as effects:
                            for operation in ('open', 'mkdir', 'rmdir', 'unlink', 'rename', 'scandir', 'listdir', 'stat', 'fsync'):
                                effects.enter_context(mock.patch.object(bridge.os, operation,
                                    side_effect=AssertionError('filesystem access before refusal: '+operation)))
                            effects.enter_context(mock.patch.object(custody, 'open_private_directories',
                                side_effect=AssertionError('private access before refusal')))
                            with self.assertRaisesRegex(ValueError, 'containers are switched off'):
                                if managed:
                                    with call():
                                        self.fail('closed gate yielded a shared descriptor')
                                else:
                                    call()
                        self.assertEqual(before, (snapshot(workspace.parent), snapshot(self.share)))

    @requirements('N094B-R1', 'N094B-R2', why_not_scenario='Source audit prevents new contained helpers or custody writers from omitting the common runner guard.')
    def test_contained_helpers_and_custody_writers_call_shared_guard(self):
        runtime = Path(bridge.__file__).parent
        sources = {p.relative_to(runtime).as_posix(): p.read_text() for p in runtime.rglob('*.py')}
        audit_custody_sources(sources)
        from codex_agents.runtime_files import RUNTIME_FILES
        from tests.golive_spawn_inventory import inventory
        module = 'codex_agents/contained_custody.py'
        self.assertIn(module, RUNTIME_FILES)
        self.assertEqual({module}, set(inventory({module: sources['contained_custody.py']})), 'custody has no spawn sites')
        self.assertIn(module, json.loads(Path(__file__).with_name('golive_spawn_inventory.json').read_text()))
        bad_functions = (
            "def save_record(private):\n    os.open('contained-export.json', os.O_WRONLY | os.O_CREAT, dir_fd=private)\n",
            "def erase(parent, name):\n    os.unlink(name, dir_fd=parent)\n",
            "def late(parent, name):\n    os.unlink(name, dir_fd=parent)\n    _guard_custody()\n",
            "def conditional(parent, name):\n    if False:\n        _guard_custody()\n    os.unlink(name, dir_fd=parent)\n",
            "def outer():\n    _guard_custody()\n    def nested(parent, name):\n        os.unlink(name, dir_fd=parent)\n",
        )
        for bad in bad_functions:
            with self.subTest(bad=bad), self.assertRaisesRegex(AssertionError, 'first statement'):
                audit_custody_sources({**sources, 'contained_custody.py': sources['contained_custody.py']+'\n'+bad})
        for bad in (
            "def save():\n    open('contained-export.json', 'w')\n",
            "from .contained_custody import CONTAINED_MODE_RECORD as name\n",
            "from .contained_custody import _write_custody as save\n",
            "from . import contained_custody as cc\ncc._write_custody(1, {})\n",
            "from . import contained_custody as cc\nalias = cc\nalias._write_custody(1, {})\n",
            "from . import contained_custody as cc\ngetattr(cc, '_write_custody')(1, {})\n",
            "from .contained_custody import *\n",
        ):
            with self.subTest(outside=bad), self.assertRaisesRegex(AssertionError, 'outside custody'):
                audit_custody_sources({**sources, 'future.py': bad})
        pure = sources['contained_custody.py']
        pure_tree = ast.parse(pure)
        helper = next(n for n in pure_tree.body if isinstance(n, ast.FunctionDef) and n.name == '_descriptor_identity')
        for effect in ("os.unlink('unowned')", "open('unowned', 'w')", "Path('unowned').write_text('x')"):
            lines = pure.splitlines(keepends=True)
            lines.insert(helper.body[0].lineno-1, '    '+effect+'\n')
            with self.subTest(pure_effect=effect), self.assertRaisesRegex(AssertionError, 'pure helper'):
                audit_custody_sources({**sources, 'contained_custody.py': ''.join(lines)})

    @requirements('N094B-R4', why_not_scenario='Private custody loss cannot prove disappearance of a surviving shared run.')
    def test_absent_private_workspace_does_not_prove_shared_cleanup(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        marker = artifact.workspace.with_name('.' + artifact.workspace.name + '.contained')
        self.assertEqual(b'contained\n', marker.read_bytes())
        import shutil
        shutil.rmtree(artifact.workspace)
        self.assertFalse(preparation.remove_recorded_workspace(str(artifact.workspace)))
        self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual('marker\n', (Path(data['export'])/'source.txt').read_text())
        self.assertEqual(b'contained\n', marker.read_bytes())

    @requirements('N094B-R4', why_not_scenario='Real host cleanup retains the original already-absent success behavior.')
    def test_absent_host_workspace_still_proves_cleanup(self):
        artifact, _ = self.build()
        self.assertTrue(preparation._remove(artifact.workspace))
        self.assertTrue(preparation._remove(artifact.workspace))
        self.assertTrue(preparation.remove_recorded_workspace(str(artifact.workspace)))
        contained, _ = self.build(contained=True, runtime=self.runtime)
        marker = contained.workspace.with_name('.' + contained.workspace.name + '.contained')
        self.assertTrue(marker.exists())
        self.assertTrue(preparation._remove(contained.workspace))
        self.assertFalse(marker.exists())
        self.assertTrue(preparation._remove(contained.workspace))
        self.assertTrue(preparation.remove_recorded_workspace(str(contained.workspace)))

    @requirements('N094B-R4', why_not_scenario='Crash at the first shared allocation leaves durable external contained evidence.')
    def test_contained_evidence_precedes_any_shared_allocation(self):
        workspace = bridge.private_workspace('prepare-', claude=False, project_root=self.fixture.project)
        marker = workspace.with_name('.' + workspace.name + '.contained')
        original_mkdir, original_sync = os.mkdir, os.fsync
        synced = []
        def sync(descriptor):
            info = os.fstat(descriptor)
            synced.append((info.st_dev, info.st_ino))
            return original_sync(descriptor)
        def crash(path, *args, **kwargs):
            if path == 'workspaces':
                self.assertEqual(b'contained\n', marker.read_bytes())
                self.assertEqual(0o600, stat.S_IMODE(marker.stat().st_mode))
                for entry in (marker, marker.parent):
                    info = entry.stat()
                    self.assertIn((info.st_dev, info.st_ino), synced)
                import shutil
                shutil.rmtree(workspace)
                raise OSError('crash before first shared allocation')
            return original_mkdir(path, *args, **kwargs)
        with mock.patch.object(os, 'mkdir', side_effect=crash), mock.patch.object(os, 'fsync', side_effect=sync):
            with self.assertRaisesRegex(OSError, 'crash before first shared allocation'):
                custody.contained_export(workspace, self.runtime)
        self.assertFalse((self.share/'workspaces').exists())
        self.assertFalse(preparation._remove(workspace))
        self.assertFalse(preparation.remove_recorded_workspace(str(workspace)))
        self.assertEqual(b'contained\n', marker.read_bytes())

    @requirements('N094B-R3', why_not_scenario='Failure to persist detach intent must precede every destructive shared rename.')
    def test_detach_intent_write_failure_leaves_owned_tree_retryable(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        saved = (artifact.workspace/custody.CONTAINED_EXPORT_RECORD).read_bytes()
        with mock.patch.object(custody, '_write_custody', side_effect=OSError('intent not durable')):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual(saved, (artifact.workspace/custody.CONTAINED_EXPORT_RECORD).read_bytes())
        self.assertEqual('marker\n', (run/'export'/'source.txt').read_text())
        self.assertEqual([run], list(run.parent.iterdir()))
        self.assertTrue(preparation._remove(artifact.workspace))
        self.assertFalse(run.exists())

    @requirements('G4A1-AB13', why_not_scenario='Swap a sampled nested source before reopen, then retry the production cleanup entry.')
    def test_source_reopen_rejection_survives_repeated_retries(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        export = Path(data['export'])
        (export/'sampled').mkdir(mode=0o700)
        sampled_identity = custody.folder_identity(Path(data['export'])/'sampled')
        original = os.open
        replacement = []
        def swap(name, flags, *args, **kwargs):
            if name == 'sampled' and not replacement:
                parent = kwargs['dir_fd']
                os.rename(name, 'saved-source', src_dir_fd=parent, dst_dir_fd=parent)
                os.mkdir(name, 0o700, dir_fd=parent)
                fd = original(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=parent)
                try:
                    info = os.fstat(fd)
                    replacement.append([info.st_dev, info.st_ino])
                    leaf = original('unowned', os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=fd)
                    os.write(leaf, b'preserve replacement')
                    os.close(leaf)
                finally:
                    os.close(fd)
            return original(name, flags, *args, **kwargs)
        with mock.patch.object(os, 'open', side_effect=swap):
            self.assertFalse(preparation._remove(artifact.workspace))
        record = custody._contained_record(artifact.workspace)
        self.assertIn(replacement[0], record['rejections'])
        stages = [p for p in self.share.rglob('.removing-*') if not list(p.iterdir())]
        self.assertEqual(1, len(stages))
        self.assertEqual(sampled_identity, record['detachments'][':'.join(map(str, custody.folder_identity(stages[0])))])
        for _ in range(3):
            self.assertFalse(preparation.remove_recorded_workspace(str(artifact.workspace)))
            matches = [p for p in self.share.rglob('*') if p.is_dir()
                       and [p.stat().st_dev, p.stat().st_ino] == replacement[0]]
            self.assertEqual(1, len(matches))
            self.assertEqual('preserve replacement', (matches[0]/'unowned').read_text())

    @requirements('G4A1-AB9', why_not_scenario='Replace a detached directory after its contents are traversed and before final rmdir.')
    def test_final_detached_identity_rechecked_before_rmdir(self):
        artifact, _ = self.build(contained=True, runtime=self.runtime)
        original_scan = os.scandir
        replacements = []
        class Entries:
            def __init__(inner, descriptor):
                inner.scan = original_scan(descriptor)
                inner.descriptor = descriptor
            def __enter__(inner):
                return inner.scan.__enter__()
            def __exit__(inner, *args):
                result = inner.scan.__exit__(*args)
                # The run's export becomes empty at the end of its traversal.
                if not replacements:
                    info = os.fstat(inner.descriptor)
                    for tree in self.share.rglob('tree'):
                        if tree.is_dir() and (tree.stat().st_dev, tree.stat().st_ino) == (info.st_dev, info.st_ino):
                            tree.rename(tree.with_name('saved-final'))
                            tree.mkdir(mode=0o700)
                            replacements.append(tree)
                            break
                return result
        with mock.patch.object(os, 'scandir', side_effect=lambda fd: Entries(fd) if type(fd) is int else original_scan(fd)):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertTrue(replacements)
        self.assertTrue(replacements[0].is_dir(), 'unowned empty replacement must survive final rmdir')

    @requirements('G4A1-AB12', why_not_scenario='A first detach error must not be replaced by a staging housekeeping error.')
    def test_detach_surfaces_first_error_when_housekeeping_also_fails(self):
        artifact, _ = self.build(contained=True, runtime=self.runtime)
        first = OSError('first detach failure')
        original = os.rename
        def rename(source, target, *args, **kwargs):
            if target == 'tree':
                raise first
            return original(source, target, *args, **kwargs)
        with mock.patch.object(os, 'rename', side_effect=rename), \
                mock.patch.object(os, 'listdir', side_effect=OSError('second housekeeping failure')):
            with self.assertRaises(OSError) as raised:
                custody.remove_contained_run(artifact.workspace)
        self.assertIs(first, raised.exception)
        self.assertTrue(custody._contained_record(artifact.workspace)['detachments'])

    @requirements('G4A1-AB12', why_not_scenario='Saturated rejection evidence forbids any later shared deletion and emits a bounded diagnostic.')
    def test_rejection_saturation_retains_custody_before_shared_access(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        path = artifact.workspace/custody.CONTAINED_EXPORT_RECORD
        record = custody._contained_record(artifact.workspace)
        record['rejections'] = [[0, n] for n in range(63)]
        path.write_text(json.dumps(record))
        private = os.open(artifact.workspace, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with mock.patch('sys.stderr') as saturation:
                with self.assertRaisesRegex(ValueError, 'rejection evidence saturated'):
                    custody._remember_rejection(record, [0, 63], lambda: custody._write_custody(private, record))
            self.assertTrue(saturation.write.called)
        finally:
            os.close(private)
        self.assertEqual(record, custody._contained_record(artifact.workspace), 'the 64th rejection must be durable')
        with mock.patch.object(custody, '_contained_parent', side_effect=AssertionError('shared access after saturation')), \
                mock.patch('sys.stderr') as diagnostic:
            with self.assertRaisesRegex(ValueError, 'rejection evidence saturated'):
                custody.remove_contained_run(artifact.workspace)
        self.assertTrue(diagnostic.write.called)
        self.assertEqual('marker\n', (Path(data['export'])/'source.txt').read_text())
        self.assertEqual(record, custody._contained_record(artifact.workspace))

    @requirements('G4A1-LATER', why_not_scenario='Marker lookup failures other than ENOENT never authorize no-record cleanup.')
    def test_marker_lookup_error_and_marker_only_crash_retain_private_custody(self):
        for lookup_error in (PermissionError('marker inaccessible'), None):
            with self.subTest(error=lookup_error):
                artifact, data = self.build(contained=True, runtime=self.runtime)
                for name in (custody.CONTAINED_EXPORT_RECORD, custody.CONTAINED_MODE_RECORD):
                    (artifact.workspace/name).unlink()
                marker = custody.contained_custody_marker(artifact.workspace)
                original = Path.lstat
                def lookup(path, *args, **kwargs):
                    if path == marker and lookup_error is not None:
                        raise lookup_error
                    return original(path, *args, **kwargs)
                with mock.patch.object(Path, 'lstat', lookup), \
                        mock.patch.object(preparation, 'remove_private_directory', wraps=preparation.remove_private_directory) as remove:
                    self.assertFalse(preparation._remove(artifact.workspace))
                    self.assertFalse(preparation.remove_recorded_workspace(str(artifact.workspace)))
                remove.assert_not_called()
                self.assertTrue(artifact.workspace.exists())
                self.assertTrue(marker.exists())
                self.assertEqual('marker\n', (Path(data['export'])/'source.txt').read_text())

    @requirements('G4A1-AB12', why_not_scenario='Crash after tree deletion leaves empty staging; absence alone cannot prove the detached run was removed.')
    def test_empty_interrupted_staging_retains_binding_and_reports_unknown(self):
        artifact, _ = self.build(contained=True, runtime=self.runtime)
        original = os.rmdir
        def crash(name, *args, **kwargs):
            if isinstance(name, str) and name.startswith('.removing-'):
                raise OSError('crash before staging removal')
            return original(name, *args, **kwargs)
        with mock.patch.object(os, 'rmdir', side_effect=crash):
            self.assertFalse(preparation._remove(artifact.workspace))
        record = custody._contained_record(artifact.workspace)
        self.assertTrue(record['detachments'])
        self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual(record, custody._contained_record(artifact.workspace))

    @requirements('G4A1-AB12', why_not_scenario='Mount refusal preserves the first validation error when created-child cleanup also errors.')
    def test_mount_refusal_surfaces_first_error_and_retains_cleanup_failure(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        prepared = SimpleNamespace(workspace=artifact.workspace, export=Path(data['export']))
        first = ValueError('first mount identity refusal')
        second = OSError('remove created failed')
        with mock.patch.object(custody, 'check_contained_export', side_effect=first), \
                mock.patch('sys.stderr') as diagnostic:
            with self.assertRaisesRegex(preparation.PreparationError, 'preparation_not_authorized') as raised:
                preparation.verify_contained_mount(prepared, remove_created=mock.Mock(side_effect=second))
        self.assertIs(second, raised.exception.__cause__)
        self.assertTrue(diagnostic.write.called)
        self.assertTrue(artifact.workspace.exists())

    @requirements('G4A1-AB9', why_not_scenario='Final deletion checks reject replaced files, symlinks and directories through the same pinned-parent primitive.')
    def test_checked_delete_preserves_replacements_and_pins_parent(self):
        parent = self.base/'delete-parent'
        parent.mkdir(mode=0o700)
        fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        for directory, link in ((False, False), (False, True), (True, False)):
            with self.subTest(directory=directory, link=link):
                child = parent/'child'
                if directory:
                    child.mkdir(mode=0o700)
                else:
                    child.write_text('owned')
                info = child.lstat()
                expected = [info.st_dev, info.st_ino]
                saved = parent/('saved-'+str(directory)+str(link))
                child.rename(saved)
                if directory:
                    child.mkdir(mode=0o700)
                elif link:
                    child.symlink_to(saved)
                else:
                    child.write_text('unowned')
                with self.assertRaisesRegex(ValueError, 'entry changed identity'):
                    custody._remove_entry_at(fd, 'child', expected, directory=directory)
                self.assertTrue(child.exists())
                if directory:
                    child.rmdir()
                else:
                    child.unlink()
        # Renaming the parent and replacing its old path cannot redirect dir_fd.
        (parent/'owned').write_text('owned')
        info = (parent/'owned').stat()
        parent.rename(self.base/'pinned-parent')
        parent.mkdir(mode=0o700)
        (parent/'owned').write_text('unowned')
        custody._remove_entry_at(fd, 'owned', [info.st_dev, info.st_ino])
        self.assertEqual('unowned', (parent/'owned').read_text())
        self.assertFalse((self.base/'pinned-parent'/'owned').exists())
        # The older private-owner-marker error unlink is unreachable from shared
        # cleanup: production _build invokes it before contained allocation.
        original_write, original_unlink = os.write, os.unlink
        private_marker_unlinks = []
        def short_write(descriptor, data):
            return 0 if data == self.marker else original_write(descriptor, data)
        def unlink(path, *args, **kwargs):
            if isinstance(path, Path) and path.name == 'cocolo-owner.json':
                self.assertFalse((self.share/'workspaces').exists())
                self.assertNotIn(self.share, path.parents)
                private_marker_unlinks.append(path)
            return original_unlink(path, *args, **kwargs)
        with mock.patch.object(os, 'write', side_effect=short_write), mock.patch.object(os, 'unlink', side_effect=unlink):
            artifact, _ = self.build(contained=True, runtime=self.runtime)
        self.assertEqual([artifact.workspace/'cocolo-owner.json'], private_marker_unlinks)
        self.assertFalse(private_marker_unlinks[0].exists())

    @requirements('G4A1-AB13', why_not_scenario='If rejection persistence fails, the earlier durable empty-stage binding forbids replacement adoption on retry.')
    def test_source_rejection_persist_failure_still_blocks_retry_deletion(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        (Path(data['export'])/'sampled').mkdir(mode=0o700)
        sampled_identity = custody.folder_identity(Path(data['export'])/'sampled')
        original_open, original_write = os.open, custody._write_custody
        replacement = []
        def swap(name, flags, *args, **kwargs):
            if name == 'sampled' and not replacement:
                parent = kwargs['dir_fd']
                os.rename(name, 'saved-source', src_dir_fd=parent, dst_dir_fd=parent)
                os.mkdir(name, 0o700, dir_fd=parent)
                fd = original_open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=parent)
                leaf = original_open('unowned', os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=fd)
                os.write(leaf, b'preserve replacement')
                os.close(leaf)
                os.close(fd)
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                replacement.append([info.st_dev, info.st_ino])
            return original_open(name, flags, *args, **kwargs)
        def write(private, record):
            if record.get('rejections'):
                raise OSError('rejection persistence failed')
            return original_write(private, record)
        with mock.patch.object(os, 'open', side_effect=swap), mock.patch.object(custody, '_write_custody', side_effect=write):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual([], custody._contained_record(artifact.workspace)['rejections'])
        record = custody._contained_record(artifact.workspace)
        stages = [p for p in self.share.rglob('.removing-*') if not list(p.iterdir())]
        self.assertEqual(1, len(stages))
        self.assertEqual(sampled_identity, record['detachments'][':'.join(map(str, custody.folder_identity(stages[0])))])
        for _ in range(3):
            with mock.patch('sys.stderr') as diagnostic:
                self.assertFalse(preparation._remove(artifact.workspace))
            self.assertTrue(diagnostic.write.called)
            matches = [p for p in self.share.rglob('*') if p.is_dir()
                       and [p.stat().st_dev, p.stat().st_ino] == replacement[0]]
            self.assertEqual(1, len(matches))
            self.assertEqual('preserve replacement', (matches[0]/'unowned').read_text())

    @requirements('G4A1-LATER', why_not_scenario='Private cleanup failure retains terminal removed custody without reopening a shared root on retries.')
    def test_terminal_removed_custody_survives_private_cleanup_failure(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        with mock.patch.object(preparation, 'remove_private_directory', side_effect=OSError('private removal failed')):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual('removed', custody._contained_record(artifact.workspace)['phase'])
        self.assertFalse(Path(data['export']).parent.exists())
        with mock.patch.object(custody, '_contained_parent', side_effect=AssertionError('terminal state touched share')):
            self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('G4A1-AB12', why_not_scenario='An unrelated detached replacement cannot leave staging behind after private custody is discarded.')
    def test_empty_root_staging_is_reclaimed_only_after_owned_run_removal(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        saved = run.with_name('saved-owned-run')
        original = os.rename
        changed = []
        def replace(source, target, *args, **kwargs):
            if source == run.name and not changed:
                original(run, saved)
                run.mkdir(mode=0o700)
                changed.append(True)
            return original(source, target, *args, **kwargs)
        with mock.patch.object(os, 'rename', side_effect=replace):
            self.assertFalse(preparation._remove(artifact.workspace))
        staging = next(run.parent.glob('.removing-*'))
        self.assertTrue(custody._contained_record(artifact.workspace)['detachments'])
        # Operator removes the unowned replacement and restores the owned run.
        (staging/'tree').rmdir()
        saved.rename(run)
        self.assertTrue(preparation._remove(artifact.workspace))
        self.assertEqual([], list(run.parent.iterdir()), 'no staging may outlive discarded private custody')

    @requirements('G4A1-AB9', 'G4A1-AB13', why_not_scenario='A replaced non-directory leaf refused by the final name check also survives later cleanup retries.')
    def test_final_leaf_rejection_is_durable_across_retries(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        original = os.stat
        replacement = []
        def substitute(name, *args, **kwargs):
            if name == 'source.txt' and 'dir_fd' in kwargs and not replacement:
                parent = kwargs['dir_fd']
                os.rename(name, 'saved-source.txt', src_dir_fd=parent, dst_dir_fd=parent)
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
                os.write(fd, b'unowned leaf')
                os.close(fd)
                info = original(name, *args, **kwargs)
                replacement.append([info.st_dev, info.st_ino])
            return original(name, *args, **kwargs)
        with mock.patch.object(os, 'stat', side_effect=substitute):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertIn(replacement[0], custody._contained_record(artifact.workspace)['rejections'])
        for _ in range(3):
            self.assertFalse(preparation._remove(artifact.workspace))
            matches = [p for p in self.share.rglob('*') if p.is_file()
                       and [p.stat().st_dev, p.stat().st_ino] == replacement[0]]
            self.assertEqual(1, len(matches))
            self.assertEqual('unowned leaf', matches[0].read_text())

    @requirements('G4A1-AB12', why_not_scenario='A failure after run deletion cannot authorize a reused run inode on retry.')
    def test_retry_after_run_deletion_refuses_reused_identity(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        original = custody._write_custody
        def write(private, record):
            if not run.exists() and not list(run.parent.glob('.removing-*/tree')):
                raise OSError('post-deletion persistence failure')
            return original(private, record)
        with mock.patch.object(custody, '_write_custody', side_effect=write):
            self.assertFalse(preparation._remove(artifact.workspace))
        record = custody._contained_record(artifact.workspace)
        self.assertFalse(run.exists())
        self.assertEqual([], list(run.parent.glob('.removing-*/tree')))
        replacement = run.parent/'other-lane'
        replacement.mkdir(mode=0o700)
        (replacement/'valuable').write_text('other lane content')
        # Every stat source reports the same reused identity, including the
        # descriptor opened after discovery. Preserve all other real metadata.
        replacement_identity = [replacement.stat().st_dev, replacement.stat().st_ino]
        original_scan, original_stat, original_fstat = os.scandir, os.stat, os.fstat
        def reuse_identity(info):
            if [info.st_dev, info.st_ino] == replacement_identity:
                values = list(info)
                values[1], values[2] = record['run_identity'][1], record['run_identity'][0]
                return os.stat_result(values)
            return info
        class Entry:
            def __init__(inner, entry):
                inner.entry = entry
                inner.name = entry.name
            def stat(inner, **kwargs):
                return reuse_identity(inner.entry.stat(**kwargs))
        @contextlib.contextmanager
        def scan(parent):
            with original_scan(parent) as entries:
                yield (Entry(entry) for entry in entries)
        with mock.patch.object(os, 'scandir', side_effect=scan), \
                mock.patch.object(os, 'stat', side_effect=lambda *a, **kw: reuse_identity(original_stat(*a, **kw))), \
                mock.patch.object(os, 'fstat', side_effect=lambda fd: reuse_identity(original_fstat(fd))), \
                mock.patch.object(custody, '_remove_contained_tree', wraps=custody._remove_contained_tree) as removal:
            # Validate the fault even though fixed cleanup refuses before shared access.
            with os.scandir(replacement.parent) as entries:
                info = next(entry.stat(follow_symlinks=False) for entry in entries if entry.name == replacement.name)
            self.assertEqual(record['run_identity'], [info.st_dev, info.st_ino])
            with custody._private_child_at(None, str(replacement), identity=record['run_identity']) as descriptor:
                info = os.fstat(descriptor)
                self.assertEqual(record['run_identity'], [info.st_dev, info.st_ino])
            removed = preparation._remove(artifact.workspace)
        self.assertTrue((replacement/'valuable').is_file(), 'retry deleted content belonging to a reused run identity')
        self.assertFalse(removed)
        removal.assert_not_called()
        self.assertEqual('other lane content', (replacement/'valuable').read_text())
        self.assertEqual('removal_begun', custody._contained_record(artifact.workspace)['phase'])

    @requirements('G4A1-AB13', 'G4A1-AB9', why_not_scenario='Failed leaf rejection persistence leaves a durable refusal, including at saturation.')
    def test_failed_leaf_rejection_persistence_refuses_retry(self):
        for count in (0, 63):
            with self.subTest(rejections=count):
                artifact, _ = self.build(contained=True, runtime=self.runtime)
                record = custody._contained_record(artifact.workspace)
                record['rejections'] = [[0, n] for n in range(count)]
                (artifact.workspace/custody.CONTAINED_EXPORT_RECORD).write_text(json.dumps(record))
                original_stat, original_write = os.stat, custody._write_custody
                replacement = []
                def substitute(name, *args, **kwargs):
                    if name == 'source.txt' and 'dir_fd' in kwargs and not replacement:
                        parent = kwargs['dir_fd']
                        os.rename(name, 'saved-source.txt', src_dir_fd=parent, dst_dir_fd=parent)
                        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
                        os.write(fd, b'valuable replacement')
                        os.close(fd)
                        info = original_stat(name, *args, **kwargs)
                        replacement.append([info.st_dev, info.st_ino])
                    return original_stat(name, *args, **kwargs)
                def write(private, current):
                    if len(current.get('rejections', [])) > count:
                        raise OSError('rejection write failed')
                    return original_write(private, current)
                with mock.patch.object(os, 'stat', side_effect=substitute), \
                        mock.patch.object(custody, '_write_custody', side_effect=write):
                    self.assertFalse(preparation._remove(artifact.workspace))
                for _ in range(2):
                    self.assertFalse(preparation._remove(artifact.workspace))
                    matches = [p for p in self.share.rglob('source.txt')
                               if [p.stat().st_dev, p.stat().st_ino] == replacement[0]]
                    self.assertEqual(1, len(matches))
                    self.assertEqual('valuable replacement', matches[0].read_text())

    @requirements('G4A1-AB13', why_not_scenario='Retry preflight must durably reject a sampled directory substituted before reopen.')
    def test_preflight_reopen_substitution_preserves_replacement(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        export = Path(data['export'])
        (export/'sampled').mkdir(mode=0o700)
        # Establish real root detachment through production, without editing custody.
        original_rename = os.rename
        def detach_then_fail(source, target, *args, **kwargs):
            result = original_rename(source, target, *args, **kwargs)
            if target == 'tree':
                raise OSError('interrupted after root detach')
            return result
        with mock.patch.object(os, 'rename', side_effect=detach_then_fail):
            self.assertFalse(preparation._remove(artifact.workspace))
        original_open = os.open
        replacement = []
        def swap(name, flags, *args, **kwargs):
            if name == 'sampled' and not replacement:
                parent = kwargs['dir_fd']
                os.rename(name, 'saved-sampled', src_dir_fd=parent, dst_dir_fd=parent)
                os.mkdir(name, 0o700, dir_fd=parent)
                fd = original_open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=parent)
                leaf = original_open('valuable', os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=fd)
                os.write(leaf, b'preflight replacement')
                os.close(leaf)
                info = os.fstat(fd)
                replacement.append([info.st_dev, info.st_ino])
                os.close(fd)
            return original_open(name, flags, *args, **kwargs)
        with mock.patch.object(os, 'open', side_effect=swap):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertIn(replacement[0], custody._contained_record(artifact.workspace)['rejections'])
        for _ in range(2):
            self.assertFalse(preparation._remove(artifact.workspace))
            self.assertEqual(['preflight replacement'], [p.read_text() for p in self.share.rglob('valuable')])

    @requirements('G4A1-AB12', why_not_scenario='An unbound staging replacement containing the owned run never grants parent deletion.')
    def test_unbound_staging_parent_containing_owned_run_is_preserved(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        original = os.rename
        def interrupted(source, target, *args, **kwargs):
            result = original(source, target, *args, **kwargs)
            if target == 'tree':
                raise OSError('interrupted root detach')
            return result
        with mock.patch.object(os, 'rename', side_effect=interrupted):
            self.assertFalse(preparation._remove(artifact.workspace))
        staging = next(run.parent.glob('.removing-*'))
        saved = staging.with_name('original-stage')
        staging.rename(saved)
        staging.mkdir(mode=0o700)
        (saved/'tree').rename(staging/'tree')
        identity = custody.folder_identity(staging)
        for _ in range(2):
            self.assertFalse(preparation._remove(artifact.workspace))
            self.assertEqual(identity, custody.folder_identity(staging))
            self.assertEqual('marker\n', (staging/'tree'/'export'/'source.txt').read_text())

    @requirements('G4A1-AB12', why_not_scenario='An outer handled exception cannot suppress a new temporary housekeeping error.')
    def test_outer_handled_error_does_not_suppress_temporary_cleanup_error(self):
        artifact, _ = self.build(contained=True, runtime=self.runtime)
        private = os.open(artifact.workspace, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, private)
        error = OSError('local temporary cleanup error')
        try:
            raise ValueError('unrelated outer error')
        except ValueError:
            with mock.patch.object(custody, '_remove_entry_at', side_effect=error):
                with self.assertRaises(OSError) as raised:
                    custody._write_custody(private, custody._contained_record(artifact.workspace))
        self.assertIs(error, raised.exception)
