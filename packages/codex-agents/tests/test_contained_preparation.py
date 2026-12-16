"""H-N09-4: real preparation exports, no engine or listener is started."""
import ast
import contextlib
import inspect
import json
import os
from pathlib import Path
import stat
from types import SimpleNamespace
from unittest import mock
import unittest

from tests import test_bridge as fixtures
from codex_agents import bridge, codex_preparation as preparation, container_runtime as cr, container_launch
from codex_agents.child_launch import CHILD_CONTAINMENT_FILE
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST
from codex_agents.open_scope_contracts import OpenScopeContext
from codex_agents.orchestration_api import OrchestrationScope
from test_framework import requirements
from codex_agents.host_paths import host_scratch_base as real_host_scratch_base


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

    def refuse_at_export(self, expected, **options):
        errors = []
        original = bridge.contained_export
        def observed(*args):
            try:
                return original(*args)
            except Exception as error:
                errors.append(str(error))
                raise
        with mock.patch.object(bridge, 'contained_export', side_effect=observed):
            artifact, reason, workspace, unknown = preparation._build(
                self.payload, self.scope, self.marker, contained=True, runtime=self.runtime, **options)
        self.assertIsNone(artifact)
        self.assertEqual('preparation_failed_at_workspace', reason)
        self.assertEqual(1, len(errors), errors)
        self.assertIn(expected, errors[0])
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
            record = artifact.workspace/bridge.CONTAINED_EXPORT_RECORD
            saved = record.read_bytes()
            if missing:
                record.unlink()
            else:
                record.write_text('{')
            with self.assertRaisesRegex(ValueError, 'custody record missing' if missing else 'Expecting property name'):
                bridge.contained_run(artifact.workspace)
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
            bridge.remove_contained_run(artifact.workspace)
        self.assertFalse(preparation._remove(artifact.workspace))
        self.assertTrue((artifact.workspace/'cocolo-owner.json').exists())
        self.assertTrue((artifact.workspace/bridge.CONTAINED_EXPORT_RECORD).exists())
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
                record = workspace/bridge.CONTAINED_EXPORT_RECORD
                try:
                    value = json.loads(record.read_bytes())
                except (FileNotFoundError, ValueError):
                    value = None
                records.append(value)
                if value is not None:
                    mode = (workspace/bridge.CONTAINED_MODE_RECORD).stat()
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
                bridge.contained_export(workspace, self.runtime)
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
        self.refuse_at_export('unavailable')
        self.assertEqual([], list(target.iterdir()))
        component.unlink()
        component.mkdir(mode=0o755)
        self.refuse_at_export('owner-only')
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
        with mock.patch.object(bridge, 'remove_contained_run', side_effect=OSError('injected removal failure')) as removal:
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
            bridge.check_contained_export(artifact.workspace, export)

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
            authorizer=lambda value: value is context, contained=True, runtime=self.runtime)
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
            authorizer=lambda value: value is context, contained=True, runtime=self.runtime)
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
        original = bridge._write_custody
        def crash(private, record):
            if record['phase'] == 'allocated':
                raise OSError('crash before inode custody persisted')
            return original(private, record)
        with mock.patch.object(bridge, '_write_custody', side_effect=crash):
            with self.assertRaisesRegex(OSError, 'crash before inode custody'):
                bridge.contained_export(workspace, self.runtime)
        self.assertEqual('reserved', json.loads((workspace/bridge.CONTAINED_EXPORT_RECORD).read_bytes())['phase'])
        (workspace/(bridge.CONTAINED_EXPORT_RECORD+'.new')).write_text('{')  # interrupted atomic update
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
                bridge._folder_identity(self.share)

    @requirements('N094-2', why_not_scenario='Failure before custody serialization still cleans an allocated run and private scratch when removal works.')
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
        self.assertEqual((None, 'preparation_failed_at_workspace', None, False), (artifact, reason, workspace, unknown))
        self.assertEqual([], list((self.share/'workspaces').iterdir()))
        self.assertEqual([], list((self.fixture.dispatch_parent/bridge.SCRATCH_CONTAINER).iterdir()))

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
        path = artifact.workspace/bridge.CONTAINED_EXPORT_RECORD
        record = json.loads(path.read_bytes())
        record.update(phase='reserved', run_identity=None, export_identity=None)
        path.write_text(json.dumps(record))
        original = bridge._recorded_run_name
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
        with mock.patch.object(bridge, '_recorded_run_name', side_effect=replace):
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
        bridge.remove_contained_run(artifact.workspace)
        self.assertEqual('removed', bridge._contained_record(artifact.workspace)['phase'])
        with mock.patch.object(bridge, '_contained_parent', side_effect=AssertionError('must not touch shared root')):
            self.assertTrue(preparation._remove(artifact.workspace))

    @requirements('N094-2', why_not_scenario='Excessive tree depth and work refuse cleanup while retaining private custody.')
    def test_cleanup_depth_and_entry_limits_retain_custody(self):
        for limit in ('CONTAINED_REMOVE_MAX_DEPTH', 'CONTAINED_REMOVE_MAX_ENTRIES'):
            with self.subTest(limit=limit):
                artifact, data = self.build(contained=True, runtime=self.runtime)
                export = Path(data['export'])
                (export/'nested').mkdir(mode=0o700)
                (export/'nested'/'leaf').write_text('owned')
                with mock.patch.object(bridge, limit, 1, create=True):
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
        record = bridge._contained_record(artifact.workspace)
        self.assertIsNotNone(record)
        self.assertIn(list(replacements[0]), record.get('rejections', []))
        for _ in range(2):
            self.assertFalse(preparation._remove(artifact.workspace))
            surviving = [p for p in (self.share/'workspaces').rglob('*') if p.is_dir()
                         and (p.stat().st_dev, p.stat().st_ino) == replacements[0]]
            self.assertEqual(1, len(surviving), 'replacement inode must survive every retry')
            self.assertEqual('replacement contents', (surviving[0]/'keep').read_text())
            self.assertTrue((artifact.workspace/bridge.CONTAINED_EXPORT_RECORD).exists())

    @requirements('N094B-R1', why_not_scenario='Closed real GL-ACT-3 gate refuses helper and actual preparation lane without any allocation.')
    def test_runner_off_creates_no_contained_custody(self):
        import time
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
                    bridge.contained_export(workspace, self.runtime)
                self.assertEqual(initial, set(workspace.rglob('*')))
                self.assertEqual([], list(self.share.iterdir()))
                before = set(self.fixture.dispatch_parent.rglob('*'))
                lane = preparation.CodexPreparationLane(self.scope, pool,
                    preparation.PreparationLimits(1, preparation.MAX_PREPARATION_BYTES, preparation.MAX_PREPARATION_EXPORT_BYTES),
                    authorizer=lambda value: value is context, contained=True, runtime=self.runtime)
                lane.set_owner(self.fixture.state.root, self.scope.project_id, 'f'*32)
                try:
                    allocation = mock.patch.object(bridge, 'private_workspace', wraps=bridge.private_workspace)
                    allocated = allocation.start()
                    self.addCleanup(allocation.stop)
                    handle = lane.submit(context)
                    deadline = time.monotonic()+10
                    while lane.snapshot(handle)['state'] not in {'ready', 'failed', 'unknown'}:
                        lane.drive()
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.002)
                    self.assertEqual('failed', lane.snapshot(handle)['state'])
                    allocated.assert_not_called()
                    allocation.stop()
                    self.assertEqual(before, set(self.fixture.dispatch_parent.rglob('*')))
                    self.assertEqual([], list(self.share.iterdir()))
                finally:
                    lane.request_close()
                    for slot in lane._slots:
                        slot.thread.join(5)
                        self.assertFalse(slot.thread.is_alive())

    @requirements('N094B-R2', why_not_scenario='Closed gate retains existing custody and never opens the share; host no-record cleanup remains unchanged.')
    def test_runner_off_cleanup_retains_custody_without_shared_access(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        record = (artifact.workspace/bridge.CONTAINED_EXPORT_RECORD).read_bytes()
        with mock.patch.object(container_launch, 'SETTINGS', None), \
                mock.patch.object(bridge, '_contained_parent', side_effect=AssertionError('shared access')), \
                mock.patch('sys.stderr') as stderr:
            self.assertFalse(bridge.remove_contained_run(artifact.workspace))
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual(record, (artifact.workspace/bridge.CONTAINED_EXPORT_RECORD).read_bytes())
        self.assertTrue(Path(data['export']).exists())
        lines = ''.join(c.args[0] for c in stderr.write.call_args_list).splitlines()
        self.assertEqual(['Contained cleanup retained custody because containers are switched off.']*2, lines)
        host, _ = self.build()
        with mock.patch.object(container_launch, 'SETTINGS', None), \
                mock.patch.object(bridge, '_contained_parent', side_effect=AssertionError('shared access')):
            self.assertIsNone(bridge.remove_contained_run(host.workspace))
            self.assertTrue(preparation._remove(host.workspace))
        self.assertFalse(host.workspace.exists())

    @requirements('N094B-R1', 'N094B-R2', why_not_scenario='Call custody and shared-path primitives directly with real descriptors under each closed runner gate.')
    def test_runner_off_refuses_each_custody_primitive_without_filesystem_effects(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        workspace, export = artifact.workspace, Path(data['export'])
        record = bridge._contained_record(workspace)
        callbacks = []
        def capture(*args, **kwargs):
            callbacks.append(kwargs['persist'])
            raise ValueError('capture persist without deletion')
        with mock.patch.object(bridge, '_remove_contained_tree', side_effect=capture):
            with self.assertRaisesRegex(ValueError, 'capture persist'):
                bridge.remove_contained_run(workspace)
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
                ('_mark_contained_workspace', lambda: bridge._mark_contained_workspace(workspace), False),
                ('_write_custody', lambda: bridge._write_custody(private, record), False),
                ('persist', callbacks[0], False),
                ('contained_export', lambda: bridge.contained_export(workspace, self.runtime), False),
                ('_contained_parent', lambda: bridge._contained_parent(workspace, record), True),
                ('_remove_contained_tree', lambda: bridge._remove_contained_tree(parent, export.parent.name,
                    record['run_identity'], record=record, persist=callbacks[0]), False),
                ('_detached_contained_child', lambda: bridge._detached_contained_child(parent, export.parent.name,
                    record['run_identity'], record=record, persist=callbacks[0]), True),
                ('_removal_target', lambda: bridge._removal_target(parent, record), True),
                ('contained_run', lambda: bridge.contained_run(workspace), False),
                ('pinned_contained_export', lambda: bridge.pinned_contained_export(workspace, export), True),
                ('check_contained_export', lambda: bridge.check_contained_export(workspace, export), False),
                ('_recorded_run_name', lambda: bridge._recorded_run_name(parent, record), False),
                ('_folder_identity', lambda: bridge._folder_identity(self.share), False),
                ('_private_child_at', lambda: bridge._private_child_at(parent, export.parent.name, create=True), True),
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
                            effects.enter_context(mock.patch.object(bridge, 'open_private_directories',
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
        source = inspect.getsource(bridge)
        tree = ast.parse(source)
        checked = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            # Exclude nested bodies: a guarded outer caller cannot stand in for a primitive's own check.
            body = ast.Module(body=[part for part in node.body if not isinstance(
                part, (ast.FunctionDef, ast.AsyncFunctionDef))], type_ignores=[])
            calls = [call for call in ast.walk(body) if isinstance(call, ast.Call)]
            writes_custody = any(isinstance(call.func, ast.Name) and call.func.id == '_write_custody'
                                 for call in calls)
            custody_open = any(isinstance(call.func, ast.Attribute) and call.func.attr == 'open'
                and any(isinstance(arg, ast.Name) and arg.id in {
                    'CONTAINED_EXPORT_RECORD', 'CONTAINED_MODE_RECORD'} for arg in call.args)
                and 'O_CREAT' in ast.get_source_segment(source, call) for call in calls)
            if ('contained' in node.name or node.name in {
                    '_write_custody', 'persist', '_folder_identity', '_private_child_at', '_recorded_run_name'}
                    or writes_custody or custody_open):
                checked.append(node.name)
                guards = [call for call in calls if isinstance(call.func, ast.Name)
                          and call.func.id == '_guard_custody']
                self.assertTrue(guards, node.name+' omits the shared guard')
                if node.name not in {'contained_custody_marker', '_contained_record', 'remove_contained_run'}:
                    self.assertTrue(any(not call.args and not call.keywords for call in guards),
                                    node.name+' must refuse, rather than only observe the gate')
        self.assertIn('persist', checked)
        self.assertIn('_write_custody', checked)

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
                bridge.contained_export(workspace, self.runtime)
        self.assertFalse((self.share/'workspaces').exists())
        self.assertFalse(preparation._remove(workspace))
        self.assertFalse(preparation.remove_recorded_workspace(str(workspace)))
        self.assertEqual(b'contained\n', marker.read_bytes())

    @requirements('N094B-R3', why_not_scenario='Failure to persist detach intent must precede every destructive shared rename.')
    def test_detach_intent_write_failure_leaves_owned_tree_retryable(self):
        artifact, data = self.build(contained=True, runtime=self.runtime)
        run = Path(data['export']).parent
        saved = (artifact.workspace/bridge.CONTAINED_EXPORT_RECORD).read_bytes()
        with mock.patch.object(bridge, '_write_custody', side_effect=OSError('intent not durable')):
            self.assertFalse(preparation._remove(artifact.workspace))
        self.assertEqual(saved, (artifact.workspace/bridge.CONTAINED_EXPORT_RECORD).read_bytes())
        self.assertEqual('marker\n', (run/'export'/'source.txt').read_text())
        self.assertEqual([run], list(run.parent.iterdir()))
        self.assertTrue(preparation._remove(artifact.workspace))
        self.assertFalse(run.exists())
