"""H-N09-4: real preparation exports, no engine or listener is started."""
import json
import os
from pathlib import Path
import stat
from unittest import mock
import unittest

from tests import test_bridge as fixtures
from codex_agents import bridge, codex_preparation as preparation, container_runtime as cr
from codex_agents.child_launch import CHILD_CONTAINMENT_FILE
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST
from codex_agents.open_scope_contracts import OpenScopeContext
from codex_agents.orchestration_api import OrchestrationScope
from test_framework import requirements


class ContainedPreparationTests(unittest.TestCase):
    def setUp(self):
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
            state_root=str(self.fixture.state.root), login_recovery=False)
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
        self.assertIsNotNone(cr.engine_mount_refusal(cr.share_layout(root), mounts, guarded))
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
        for root in (None, str(link), str(self.fixture.state.root), str(self.fixture.dispatch_parent/'codex-agents-scratch')):
            with self.subTest(root=root):
                self.runtime.workspace_base = root
                with mock.patch.dict(os.environ, {}, clear=True):
                    artifact, reason, workspace, unknown = preparation._build(
                        self.payload, self.scope, self.marker, contained=True, runtime=self.runtime)
                self.assertIsNone(artifact)
                self.assertIsNone(workspace, (reason, unknown))
        self.runtime.workspace_base = str(self.share)
        self.share.chmod(0o755)
        self.addCleanup(self.share.chmod, 0o700)
        artifact, _, workspace, _ = preparation._build(self.payload, self.scope, contained=True, runtime=self.runtime)
        self.assertIsNone(artifact)
        self.assertIsNone(workspace)

    @requirements('N094-1', why_not_scenario='Preplanted workspace links and modes must refuse before export.')
    def test_workspace_component_link_or_public_mode_refuses(self):
        target = self.base/'other'
        target.mkdir(mode=0o700)
        component = self.share/'workspaces'
        component.symlink_to(target, target_is_directory=True)
        artifact, _, _, _ = preparation._build(self.payload, self.scope, contained=True, runtime=self.runtime)
        self.assertIsNone(artifact)
        self.assertEqual([], list(target.iterdir()))
        component.unlink()
        component.mkdir(mode=0o755)
        artifact, _, _, _ = preparation._build(self.payload, self.scope, contained=True, runtime=self.runtime)
        self.assertIsNone(artifact)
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
        original = preparation.remove_private_directory
        def refuse_shared(path):
            if Path(path).is_relative_to(self.share):
                raise OSError('injected removal failure')
            return original(path)
        with mock.patch.object(preparation, 'remove_private_directory', side_effect=refuse_shared):
            self.assertFalse(preparation._remove(artifact.workspace))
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
        with self.assertRaises(ValueError):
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
        with self.assertRaises(preparation.PreparationError):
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

    @requirements('N094-1', why_not_scenario='Change mode between the path check and descriptor open; the opened object must also be private.')
    def test_opened_folder_rechecks_ownership_and_mode(self):
        from codex_agents import container_launch
        original = container_launch._require_private_folder
        def changed(folder):
            original(folder)
            Path(folder).chmod(0o755)
        self.addCleanup(self.share.chmod, 0o700)
        with mock.patch.object(container_launch, '_require_private_folder', side_effect=changed):
            with self.assertRaises(ValueError):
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
        self.assertEqual((None, None, False), (artifact, workspace, unknown), reason)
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
        for source in (str(artifact.workspace), str(self.share), str(self.share.parent)):
            refused_spec = replace(spec, workspace=source)
            rows = [(source, '/workspace', False), ('/dev/null', CHILD_CONTAINMENT_FILE, False)]
            mounts = [dict(Type='bind', Source=s, Destination=t, RW=w) for s,t,w in rows]
            with mock.patch.object(self.runtime, '_inspect', return_value={'Mounts': mounts}):
                self.assertIsNotNone(self.runtime._effective_mount_refusal(refused_spec, identity), source)

    @requirements('N094-1', why_not_scenario='Linux falls back only to a known XDG runtime base, never the Mac cache or an arbitrary temporary directory.')
    def test_linux_xdg_fallback_allocates_under_the_known_runtime_base(self):
        self.runtime.workspace_base = None
        with mock.patch.dict(os.environ, {'XDG_RUNTIME_DIR': str(self.share)}, clear=True), \
                mock.patch('codex_agents.host_paths.host_scratch_base', return_value=str(self.share)):
            artifact, data = self.build(contained=True, runtime=self.runtime)
            self.assertEqual(self.share/'workspaces', Path(data['export']).parent.parent)
            self.assertTrue(preparation._remove(artifact.workspace))
