"""GL-CON-1 (plan) / GL-CON-10: no activation, engines or credentials; one native socket fixture."""
import contextlib
import json
import inspect
import socket
import stat
import pwd
from types import SimpleNamespace
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import TEMP_ROOT
from test_framework import requirements
from codex_agents import container_launch, runner_store
from codex_agents.launch_journal import LaunchJournal
from codex_agents.container_runtime import MachineState, podman_mount_tag
from codex_agents.learning_store import LearningLedger, LearningState


class MountPlanTests(unittest.TestCase):
    __why_not_scenario__ = ('U6c is an unused plan behind closed gates; filesystem fixtures and synthetic '
                            'bound descriptors exercise validation without starting any engine.')

    def setUp(self):
        self.assertTrue(callable(getattr(runner_store, 'build_plan', None)),
                             'U6c share/mount planner must exist before a layout can be validated')
        self.api = runner_store
        temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.shared = self.base / 'shared'
        self.workspace = self.shared / 'workspaces' / 'project'
        self.token = 'lnc_' + 'a' * 32
        self.scratch = self.shared / 'bridge-inputs' / self.token
        self.private = self.base / 'private-scratch'
        self.state = self.base / 'state'
        self.owner_home = self.base / 'owner-home'
        self.owner_home.mkdir()
        (self.owner_home / 'secret').write_text('HOME-CANARY')
        home_patch = mock.patch.object(pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=str(self.owner_home)))
        home_patch.start()
        self.addCleanup(home_patch.stop)
        for path in (self.workspace, self.scratch, self.private):
            path.mkdir(parents=True)
        (self.private / 'raw-answer').write_text('RAW-CANARY')
        (self.private / 'signed-claim').write_text('CLAIM-CANARY')
        (self.private / 'another-run').mkdir()
        ledger = LearningLedger(LearningState(self.state))
        ledger.register_project(self.workspace, now_ms=1)
        ledger.close()
        self.store = runner_store.open_store(self.workspace, self.state)
        self.store.write('state.json', '{"secret": "STATE-CANARY"}')
        journal = LaunchJournal(self.store.root.parent / 'launches')
        self.addCleanup(journal.release)
        journal.intent(self.token, project_id=self.store.project_id, container_name='cocolo-run-' + 'a' * 32,
            labels={'cocolo.project': self.store.project_id, 'cocolo.run': self.token, 'cocolo.kind': 'run'},
            run_handle='hrn_' + 'b' * 48, attempt=1, host_client='codex-host-v1',
            lease={'project_id': self.store.project_id}, identity_digest='c' * 64,
            claim_request_id='claim-one', storage_evidence=b'{}', workspace=self.private)
        journal.admitted(self.token, 'brg_' + 'd' * 32, 9999999999999)
        self.record_path = journal.directory / (self.token + '.json')

    def plan(self, **changes):
        options = dict(store=self.store, backend='vm', share_root=self.shared,
                       workspace=self.workspace, bridge_input=self.scratch, private_scratch=self.private,
                       run_token=self.token)
        options.update(changes)
        return self.api.build_plan(**options)

    @contextlib.contextmanager
    def effective(self, plan):
        with contextlib.ExitStack() as stack:
            handles = {}
            mounts = []
            for entry in plan.mounts:
                mounts.append({'Type': 'bind', 'Source': str(entry.source),
                               'Destination': entry.target, 'RW': not entry.read_only})
                descriptor = os.open(entry.source, os.O_RDONLY | os.O_DIRECTORY)
                stack.callback(os.close, descriptor)
                handles[entry.target] = descriptor
            yield {'Mounts': mounts}, handles

    def refused(self, callback):
        with self.assertRaises(self.api.PlanRefused) as caught:
            callback()
        self.assertNotIn(str(self.base), str(caught.exception))

    @requirements('GL-CON-10')
    def test_share_plan_covers_scratch_logins_egress_and_never_state_or_store(self):
        for backend in ('vm', 'native'):
            with self.subTest(backend=backend):
                plan = self.plan(backend=backend)
                self.assertEqual(plan.shares, (self.shared,) if backend == 'vm' else ())
                self.assertEqual([(m.role, m.source, m.target, m.read_only) for m in plan.mounts], [
                    ('workspace', self.workspace, '/workspace', True),
                    ('bridge_input', self.scratch, '/run/cocolo/input', True)])
                private = {entry.role: entry for entry in plan.private}
                self.assertEqual(set(private), {'owner_home', 'state', 'runner_store', 'bridge_scratch', 'egress_records',
                    'logins', 'writer_markers', 'proxy_admin', 'ca_private_key', 'upstream_trust', 'proxy_policy'})
                self.assertEqual(private['egress_records'].path, self.store.root.parent / 'egress')
                self.assertEqual(private['owner_home'].path, self.owner_home)
                self.assertEqual(private['state'].path, self.state)
                self.assertEqual(private['runner_store'].path, self.store.root)
                for role in ('logins', 'writer_markers', 'proxy_admin', 'ca_private_key', 'upstream_trust', 'proxy_policy'):
                    self.assertEqual(private[role].domain, 'guest' if backend == 'vm' else 'host')
                    self.assertFalse(private[role].path.is_relative_to(self.shared))
                self.assertEqual(plan.authentication, 'trusted-egress-injection')
                self.assertEqual(plan.home, '/var/cocolo-home')
                self.assertEqual(plan.tmpfs, ('/tmp', '/var/cocolo-home'))

    @requirements('GL-CON-1', 'GL-CON-10')
    def test_mount_plan_refuses_store_state_and_scratch_siblings(self):
        for path in (self.state, self.store.root, self.store.root.parent,
                     self.private, self.private / 'another-run', self.base):
            with self.subTest(path=path):
                self.refused(lambda: self.plan(workspace=path))
                self.refused(lambda: self.plan(bridge_input=path))
        self.refused(lambda: self.plan(share_root=self.base))
        self.refused(lambda: self.plan(share_root=self.state))

    @requirements('GL-CON-1', 'GL-CON-10')
    def test_secret_descendants_and_inode_aliases_in_any_share_refuse(self):
        for secret in (self.store.root / 'state.json', self.private / 'raw-answer'):
            alias = self.shared / 'alias'
            os.link(secret, alias)
            self.refused(self.plan)
            alias.unlink()
        for target in (self.state, self.private, self.workspace):
            alias = self.shared / 'link'
            alias.symlink_to(target)
            self.refused(self.plan)
            alias.unlink()
        self.assertIsNotNone(self.plan())

    @requirements('GL-CON-10')
    def test_layout_rejects_overlap_noncanonical_missing_and_unknown_backend(self):
        for changes in (dict(backend=None), dict(backend='darwin'), dict(workspace=self.shared),
                        dict(bridge_input=self.workspace), dict(bridge_input=self.workspace / 'nested'),
                        dict(workspace=Path('relative')), dict(bridge_input=self.shared / 'missing'),
                        dict(private_scratch=self.shared), dict(share_root=self.shared / '..' / 'shared')):
            with self.subTest(changes=changes):
                self.refused(lambda: self.plan(**changes))

    @requirements('GL-CON-10')
    def test_mac_share_inspection_requires_exactly_one_root(self):
        plan = self.plan()
        root = str(self.shared)
        machine = MachineState('cocolo', True, 8192, 4, 40, (root,),
                               ((podman_mount_tag(root), root, 'virtiofs'),))
        self.assertIsNone(self.api.validate_shares(plan, machine))
        for candidate in (None, replace(machine, running=False), replace(machine, shares=None),
                          replace(machine, mounts=None), replace(machine, shares=()),
                          replace(machine, shares=(root, root)),
                          replace(machine, shares=(root, str(self.state))),
                          replace(machine, mounts=machine.mounts * 2),
                          replace(machine, mounts=(('wrong-tag', root, 'virtiofs'),)),
                          replace(machine, mounts=((podman_mount_tag(root), root, 'nfs'),)),
                          replace(machine, mounts=machine.mounts + (('disk', root + '/nested', 'ext4'),))):
            with self.subTest(candidate=candidate):
                self.refused(lambda: self.api.validate_shares(plan, candidate))
        self.refused(lambda: self.api.validate_shares(self.plan(backend='native'), machine))

    @requirements('GL-CON-1', 'GL-CON-10')
    def test_effective_mounts_require_exact_sources_targets_modes_and_handles(self):
        plan = self.plan(backend='native')
        with self.effective(plan) as (inspection, handles):
            self.assertIsNone(self.api.validate_effective(plan, self.store, inspection, bound_sources=handles))
            for candidate in (None, {}, {'Mounts': []}, {'Mounts': inspection['Mounts'][:1]},
                              {'Mounts': inspection['Mounts'] + [dict(inspection['Mounts'][0], Destination='/extra')]},
                              {'Mounts': [dict(m, RW=True) for m in inspection['Mounts']]},
                              {'Mounts': [dict(m, Type='volume') for m in inspection['Mounts']]},
                              {'Mounts': [dict(m, Source=str(self.private)) for m in inspection['Mounts']]}):
                with self.subTest(candidate=candidate):
                    self.refused(lambda: self.api.validate_effective(plan, self.store, candidate, bound_sources=handles))
            for evidence in (None, {}, dict(handles, unexpected=1), {key: True for key in handles}):
                self.refused(lambda: self.api.validate_effective(plan, self.store, inspection, bound_sources=evidence))
            # No pathname-open fallback: real bound object is private even though Source looks safe.
            fd = os.open(self.private, os.O_RDONLY)
            try:
                self.refused(lambda: self.api.validate_effective(plan, self.store, inspection,
                    bound_sources=dict(handles, **{'/workspace': fd})))
            finally:
                os.close(fd)

    @requirements('GL-CON-1')
    def test_effective_private_alias_and_source_replacement_refuse(self):
        plan = self.plan(backend='native')
        with self.effective(plan) as (inspection, handles):
            alias = self.workspace / 'answer-alias'
            os.link(self.private / 'raw-answer', alias)
            self.refused(lambda: self.api.validate_effective(plan, self.store, inspection, bound_sources=handles))
            alias.unlink()
            self.workspace.rename(self.workspace.with_name('old'))
            self.workspace.mkdir()
            self.refused(lambda: self.api.validate_effective(plan, self.store, inspection, bound_sources=handles))

    @requirements('GL-CON-10')
    def test_vm_guest_resolution_is_not_inferred_from_share_strings(self):
        plan = self.plan()
        with self.effective(plan) as (inspection, handles):
            self.refused(lambda: self.api.validate_effective(plan, self.store, inspection, bound_sources=handles))

    @requirements('GL-CON-1', 'GL-CON-10')
    def test_forged_private_locations_login_mounts_and_writable_mounts_refuse(self):
        plan = self.plan(backend='native')
        for candidate in (replace(plan, private=()), replace(plan, shares=(self.shared,)),
                          replace(plan, authentication='mounted-login'),
                          replace(plan, home=str(self.private)),
                          replace(plan, mounts=plan.mounts + (replace(plan.mounts[0], role='logins'),)),
                          replace(plan, mounts=(replace(plan.mounts[0], read_only=False), plan.mounts[1]))):
            self.refused(lambda: self.api.validate_plan(candidate, self.store))

    @requirements('GL-CON-1')
    def test_bounded_or_unreadable_inventory_refuses_and_recovers(self):
        with mock.patch.object(runner_store, 'MAX_MOUNT_ENTRIES', 1):
            self.refused(self.plan)
        with mock.patch.object(runner_store, '_scan_bound', return_value=None):
            self.refused(self.plan)
        self.assertIsNotNone(self.plan())

    @requirements('GL-CON-1')
    def test_private_scratch_swap_after_preflight_refuses(self):
        plan = self.plan(backend='native')
        validate = self.api.validate_plan

        def swap(candidate, store):
            validate(candidate, store)
            self.private.rename(self.private.with_name('old-private'))
            self.private.mkdir()

        with self.effective(plan) as (inspection, handles), mock.patch.object(self.api, 'validate_plan', side_effect=swap):
            self.refused(lambda: self.api.validate_effective(plan, self.store, inspection, bound_sources=handles))

    @requirements('GL-CON-1')
    def test_replaced_workspace_during_plan_scan_refuses(self):
        check = self.api._check_sources

        def swap(*args):
            self.workspace.rename(self.workspace.with_name('old-workspace'))
            self.workspace.mkdir()
            return check(*args)

        with mock.patch.object(self.api, '_check_sources', side_effect=swap):
            self.refused(self.plan)

    @requirements('GL-CON-10')
    def test_planning_never_starts_engine_or_opens_gates(self):
        before = container_launch.ACTIVATION_BLOCKERS
        with (mock.patch('subprocess.run', side_effect=AssertionError('no host command')),
              mock.patch('subprocess.Popen', side_effect=AssertionError('no process'))):
            self.plan()
        self.assertIsNone(container_launch.SETTINGS)
        self.assertEqual(container_launch.ACTIVATION_BLOCKERS, before)
        self.assertIn('vm_share_layout', dict(before))
        self.assertIn('login_confidentiality', dict(before))


    @requirements('GL-CON-1', 'GL-CON-10', 'U6C-FIX-H1')
    def test_current_run_leaf_only(self):
        other = self.scratch.with_name('lnc_' + 'e' * 32)
        other.mkdir()
        self.assertEqual(self.plan().bridge_input, self.scratch)
        for path in (self.scratch.parent, other):
            with self.subTest(path=path):
                self.refused(lambda: self.plan(bridge_input=path))

    @requirements('GL-CON-1', 'GL-CON-10', 'U6C-FIX-M2')
    def test_workspace_matches_registered_project(self):
        other = self.workspace.with_name('other-project')
        other.mkdir()
        ledger = LearningLedger(LearningState(self.state))
        ledger.register_project(other, now_ms=2)
        ledger.close()
        for path in (other, self.workspace.parent):
            with self.subTest(path=path):
                self.refused(lambda: self.plan(workspace=path))
        self.assertEqual(self.plan().workspace, self.workspace)

    @requirements('GL-CON-1', 'U6C-FIX-L1')
    def test_scratch_is_recorded_control_parent(self):
        decoy = self.base / 'empty-scratch'
        decoy.mkdir()
        os.link(self.private / 'raw-answer', self.shared / 'leaked-answer')
        self.refused(lambda: self.plan(private_scratch=decoy))

    @requirements('GL-CON-1', 'U6C-FIX-M1')
    def test_owner_home_alias_is_private_outside_state_and_scratch(self):
        self.assertFalse(self.state.is_relative_to(self.owner_home))
        self.assertFalse(self.private.is_relative_to(self.owner_home))
        with mock.patch.dict(os.environ, {'HOME': str(self.base / 'untrusted-home')}):
            for target in (self.shared, self.workspace, self.scratch):
                alias = target / 'home-alias'
                os.link(self.owner_home / 'secret', alias)
                try:
                    with self.subTest(target=target):
                        self.refused(self.plan)
                finally:
                    alias.unlink()
            self.assertIsNotNone(self.plan())

    @requirements('GL-CON-1', 'U6C-FIX-M1')
    def test_owner_home_and_ancestor_roots_refuse_with_valid_sources(self):
        for home in (self.shared, self.workspace, self.scratch, self.workspace / 'home'):
            home.mkdir(exist_ok=True)
            with self.subTest(home=home), mock.patch.object(pwd, 'getpwuid',
                    return_value=SimpleNamespace(pw_dir=str(home))):
                self.refused(self.plan)

    @requirements('GL-CON-1', 'U6C-FIX-H1')
    def test_record_scope_and_revalidation(self):
        plan = self.plan()
        original = json.loads(self.record_path.read_text())
        for changes in ({'project_id': 'wrong-project'}, {'workspace': str(self.base)},
                        {'state': 'settled'}, {'bridge_run_id': None}):
            with self.subTest(changes=changes):
                self.record_path.write_text(json.dumps(dict(original, **changes)))
                self.refused(lambda: self.api.validate_plan(plan, self.store))
        self.record_path.write_text(json.dumps(original))
        self.assertIsNone(self.api.validate_plan(plan, self.store))

    @requirements('GL-CON-1', 'U6C-FIX-M3')
    def test_private_roots_overlap_share_with_valid_sources(self):
        # Keep both workload leaves valid. State/store/scratch lie below this share.
        self.assertTrue(self.workspace.is_relative_to(self.base))
        self.assertTrue(self.scratch.is_relative_to(self.base))
        self.refused(lambda: self.plan(share_root=self.base))
        # Isolate each private-root safeguard from U6a's independent state inventory.
        # The registry seam permits the containment fixture open_store itself forbids.
        with (mock.patch.object(self.api, '_registered_project_id', return_value=self.store.project_id),
              mock.patch('codex_agents.collector_paths.CollectorPaths', side_effect=lambda root: SimpleNamespace(root=root))):
            for role in ('state', 'store', 'scratch'):
                for contains in (False, True):
                    private = self.shared.parent if contains else self.shared / ('private-' + role)
                    private.mkdir(exist_ok=True)
                    root = private / 'projects' / self.store.project_id / 'runner' if role == 'state' else private
                    if role != 'scratch':
                        root.mkdir(parents=True, exist_ok=True)
                    if role == 'scratch':
                        original = json.loads(self.record_path.read_text())
                        self.record_path.write_text(json.dumps(dict(original, workspace=str(private))))
                    try:
                        with self.subTest(role=role, contains=contains), contextlib.ExitStack() as stack:
                            if role != 'scratch':
                                stack.enter_context(mock.patch.object(self.store, 'root', root))
                            # Stop after the lexical guard: these seams only remove independent
                            # inventory checks, so refusal must come from the planner's guard.
                            stack.enter_context(mock.patch.object(self.api, '_check_sources'))
                            stack.enter_context(mock.patch.object(self.api, '_run_layout',
                                return_value=(self.scratch, private if role == 'scratch' else self.private)))
                            self.refused(lambda: self.plan(private_scratch=private if role == 'scratch' else self.private))
                    finally:
                        if role == 'scratch':
                            self.record_path.write_text(json.dumps(original))

    @requirements('GL-CON-1', 'U6C-FIX-M3')
    def test_effective_public_sibling_handle_is_not_the_planned_source(self):
        plan = self.plan(backend='native')
        sibling = self.workspace.with_name('unrelated-public-folder')
        sibling.mkdir()
        with self.effective(plan) as (inspection, handles):
            descriptor = os.open(sibling, os.O_RDONLY | os.O_DIRECTORY)
            try:
                self.refused(lambda: self.api.validate_effective(plan, self.store, inspection,
                    bound_sources=dict(handles, **{'/workspace': descriptor})))
            finally:
                os.close(descriptor)


    @requirements('U6C-FIX2-F1', 'U6C-FIX2-F3')
    def test_journal_past_byte_limit_refuses_before_read_and_recovers(self):
        from codex_agents.launch_journal import MAX_ENTRY_BYTES, checked_entry
        original = self.record_path.read_bytes()
        record = json.loads(original)
        record['storage_evidence'] = 'x' * MAX_ENTRY_BYTES
        self.assertIsNotNone(checked_entry(record))
        self.record_path.write_text(json.dumps(record))
        self.assertGreater(self.record_path.stat().st_size, MAX_ENTRY_BYTES)
        with mock.patch.object(os, 'read', side_effect=AssertionError('oversized journal read before refusal')) as read:
            self.refused(lambda: self.api._run_layout(self.store, self.shared, self.token))
            read.assert_not_called()
        self.record_path.write_bytes(original)
        self.assertEqual(self.api._run_layout(self.store, self.shared, self.token), (self.scratch, self.private))

    @requirements('U6C-FIX2-F1')
    def test_malformed_journal_records_are_plain_refusals(self):
        original = json.loads(self.record_path.read_text())
        for key in ('token', 'project_id', 'bridge_run_id', 'deadline_at_ms', 'lease', 'state',
                    'workspace', 'version', 'stop_reason', 'outcome'):
            for value in ('missing', [], {}, 1, None):
                record = dict(original)
                if value == 'missing':
                    record.pop(key)
                else:
                    record[key] = value
                # None is the valid nonterminal outcome/stop reason.
                if (key in ('outcome', 'stop_reason') and value is None) or (key == 'deadline_at_ms' and value == 1):
                    continue
                with self.subTest(key=key, value=value):
                    self.record_path.write_text(json.dumps(record))
                    try:
                        self.refused(self.plan)
                    except (KeyError, TypeError, AttributeError) as error:
                        self.fail('malformed journal must be a plain refusal: ' + type(error).__name__)
        self.record_path.write_text(json.dumps(original))
        self.assertIsNotNone(self.plan())

    def _project_below_home(self):
        self.shared.rename(self.owner_home / 'project-share')
        self.shared = self.owner_home / 'project-share'
        self.workspace = self.shared / 'workspaces' / 'project'
        self.scratch = self.shared / 'bridge-inputs' / self.token
        ledger = LearningLedger(LearningState(self.state))
        ledger.register_project(self.workspace, now_ms=2)
        ledger.close()
        # Keep the existing admitted journal/lease bound to this real registration.
        self.store = runner_store.open_store(self.workspace, self.state)
        journal_dir = self.store.root.parent / 'launches'
        journal_dir.mkdir(mode=0o700, exist_ok=True)
        record = json.loads(self.record_path.read_text())
        record['project_id'] = self.store.project_id
        record['lease']['project_id'] = self.store.project_id
        record['labels']['cocolo.project'] = self.store.project_id
        self.record_path = journal_dir / (self.token + '.json')
        self.record_path.write_text(json.dumps(record))
        self.record_path.chmod(0o600)
        (self.owner_home / 'outside-link').symlink_to(self.private)
        inaccessible = self.owner_home / 'unreadable'
        inaccessible.mkdir(mode=0)
        self.addCleanup(inaccessible.chmod, 0o700)

    @requirements('U6C-FIX2-F2')
    def test_project_inside_home_plans_without_home_inventory(self):
        self._project_below_home()
        scandir = os.scandir
        def refuse_home_scan(fd):
            if isinstance(fd, int) and self.api._identity(os.fstat(fd)) == self.api._identity(self.owner_home.stat()):
                self.fail('planning must not inventory owner home')
            return scandir(fd)
        with mock.patch.object(os, 'scandir', side_effect=refuse_home_scan):
            try:
                plan = self.plan(backend='native')
            except self.api.PlanRefused:
                self.fail('registered project beneath home must plan successfully')
            with self.effective(plan) as (inspection, handles):
                self.assertIsNone(self.api.validate_effective(plan, self.store, inspection, bound_sources=handles))

    @requirements('U6C-FIX2-F2')
    def test_project_inside_home_with_real_socket_plans(self):
        self._project_below_home()
        with socket.socket(socket.AF_UNIX) as endpoint:
            endpoint.bind(str(self.owner_home / 'service.sock'))
            self.assertIsNotNone(self.plan())

    @requirements('U6C-FIX2-F2')
    def test_multilink_shared_file_refuses_without_private_inventory_match(self):
        public = self.base / 'unshared-file'
        public.write_text('not in any named private inventory')
        for target in (self.shared, self.workspace, self.scratch):
            alias = target / 'hard-link'
            os.link(public, alias)
            try:
                self.refused(self.plan)
            finally:
                alias.unlink()
        self.assertIsNotNone(self.plan())

    @requirements('U6C-FIX2-F2', 'U6C-FIX2-F3')
    def test_home_descendant_guard_is_independent_of_duplicate_identity(self):
        home = self.shared / 'unmounted-home'
        home.mkdir()
        # Isolate lexical containment from the independent inode inventory guard.
        with (mock.patch.object(pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=str(home))),
              mock.patch.object(self.api, '_check_sources')):
            self.refused(self.plan)

    @requirements('U6C-FIX2-F3')
    def test_home_swap_after_preflight_refuses_effective_mounts(self):
        plan = self.plan(backend='native')
        validate = self.api.validate_plan
        def swap(candidate, store):
            validate(candidate, store)
            self.owner_home.rename(self.owner_home.with_name('old-home'))
            self.owner_home.mkdir()
        with self.effective(plan) as (inspection, handles), mock.patch.object(self.api, 'validate_plan', side_effect=swap):
            self.refused(lambda: self.api.validate_effective(plan, self.store, inspection, bound_sources=handles))

    @requirements('U6C-FIX2-F3')
    def test_journal_descriptor_guards_refuse_before_read(self):
        fstat = os.fstat
        parent_identity = self.api._identity(self.record_path.parent.stat())
        file_identity = self.api._identity(self.record_path.stat())
        for location, field, value in (
                ('parent', 'st_uid', os.geteuid() + 1), ('parent', 'st_mode', stat.S_IFDIR | 0o755),
                ('file', 'st_mode', stat.S_IFIFO | 0o600), ('file', 'st_uid', os.geteuid() + 1),
                ('file', 'st_mode', stat.S_IFREG | 0o644), ('file', 'st_nlink', 2)):
            identity = parent_identity if location == 'parent' else file_identity
            def changed(fd):
                info = fstat(fd)
                if self.api._identity(info) != identity:
                    return info
                return SimpleNamespace(**{name: value if name == field else getattr(info, name)
                    for name in ('st_dev', 'st_ino', 'st_mode', 'st_uid', 'st_nlink', 'st_size')})
            with self.subTest(location=location, field=field), mock.patch.object(os, 'fstat', side_effect=changed), \
                    mock.patch.object(os, 'read', wraps=os.read) as read:
                self.refused(lambda: self.api._run_layout(self.store, self.shared, self.token))
                read.assert_not_called()
        self.assertEqual(self.api._run_layout(self.store, self.shared, self.token), (self.scratch, self.private))

    @requirements('U6C-FIX2-F3')
    def test_journal_authority_guards(self):
        original = json.loads(self.record_path.read_text())
        # The parser seam isolates layout checks from the journal's independent schema checks.
        for changes in ({'token': 'lnc_' + 'e' * 32}, {'lease': {'project_id': 'other'}}, {'version': 1}):
            with self.subTest(changes=changes), mock.patch('codex_agents.launch_journal.checked_entry',
                    return_value=dict(original, **changes)):
                self.refused(lambda: self.api._run_layout(self.store, self.shared, self.token))
        invalid = 'lnc_' + 'z' * 32
        path = self.record_path.with_name(invalid + '.json')
        path.write_text(json.dumps(dict(original, token=invalid)))
        path.chmod(0o600)
        with mock.patch('codex_agents.launch_journal.checked_entry', return_value=dict(original, token=invalid)):
            self.refused(lambda: self.api._run_layout(self.store, self.shared, invalid))

    @requirements('U6C-FIX2-F4')
    def test_run_token_is_required_and_no_layout_compatibility_branch(self):
        self.assertIs(inspect.signature(self.api.build_plan).parameters['run_token'].default, inspect.Parameter.empty)
        self.assertNotIn("hasattr(self.api, '_run_layout')", inspect.getsource(
            type(self).test_private_roots_overlap_share_with_valid_sources))

    @requirements('U6C-FIX2-F5')
    def test_status_regression_commands_include_mandatory_guards(self):
        status = Path(__file__).resolve().parents[3] / 'docs/requirements/s26/STATUS-u6c.md'
        commands = [line for line in status.read_text().splitlines() if line.startswith('$PY -B -m unittest ')]
        self.assertTrue(commands)
        for command in commands:
            with self.subTest(command=command):
                self.assertIn('tests.test_lifetime_cap_guard', command)
                self.assertIn('tests.test_golive_activation', command)

    @requirements('U6C-ACC-D1')
    def test_different_case_ancestor_of_home_refuses_with_valid_authority(self):
        home = self.shared / 'owner-home'
        home.mkdir()
        alternate_home = self.shared.with_name('SHARED') / home.name
        self.assertFalse(alternate_home.is_relative_to(self.shared))
        self.assertEqual(self.api._run_layout(self.store, self.shared, self.token), (self.scratch, self.private))
        directory = self.api._directory
        # Use real case-insensitive lookup where available. On case-sensitive
        # hosts emulate only that lookup; registry, journal and scans stay real.
        def case_lookup(path):
            return directory(home if path == alternate_home and not alternate_home.exists() else path)
        scandir = os.scandir
        def no_home_contents(fd):
            if isinstance(fd, int):
                self.assertNotEqual(self.api._identity(os.fstat(fd)), self.api._identity(home.stat()),
                                    'a refused ancestor must not scan home contents')
            return scandir(fd)
        with (mock.patch.object(self.api, '_owner_home', return_value=alternate_home),
              mock.patch.object(self.api, '_directory', side_effect=case_lookup),
              mock.patch.object(os, 'scandir', side_effect=no_home_contents)):
            self.refused(self.plan)

    @requirements('U6C-ACC-D1')
    def test_home_identity_protects_every_shared_and_effective_tree_without_home_scan(self):
        home_identity = self.api._identity(self.owner_home.stat())
        scan = self.api._scan_bound
        shared_scans = []
        def check(fd, budget, maximum, protected=frozenset(), **options):
            identity = self.api._identity(os.fstat(fd))
            self.assertNotEqual(identity, home_identity, 'home contents must never be inventoried')
            if options.get('reject_multilink'):
                self.assertIn(home_identity, protected)
                shared_scans.append(identity)
            return scan(fd, budget, maximum, protected, **options)
        with mock.patch.object(self.api, '_scan_bound', side_effect=check):
            plan = self.plan(backend='native')
            with self.effective(plan) as (inspection, handles):
                self.api.validate_effective(plan, self.store, inspection, bound_sources=handles)
        self.assertEqual(shared_scans, [plan.identities[0], plan.identities[0], *plan.identities[1:3]])

    @requirements('U6C-ACC-D2')
    def test_nonobject_journal_json_is_a_plain_refusal(self):
        original = self.record_path.read_bytes()
        for value in ([], 'not an object', None):
            with self.subTest(value=value):
                self.record_path.write_text(json.dumps(value))
                try:
                    self.refused(self.plan)
                except (AttributeError, TypeError, KeyError) as error:
                    self.fail('non-object journal must be a plain refusal: ' + type(error).__name__)
        self.record_path.write_bytes(original)
        self.assertIsNotNone(self.plan())

    @requirements('U6C-ACC-D3')
    def test_acceptance_docs_count_tests_and_disclose_internal_hardlink_limit(self):
        docs = Path(__file__).resolve().parents[3] / 'docs/requirements/s26'
        for filename in ('STATUS-u6c.md', 'assertions-u6c.md'):
            with self.subTest(filename=filename):
                text = (docs / filename).read_text()
                self.assertIn('The additions are eleven test methods plus one helper', text)
        status = (docs / 'STATUS-u6c.md').read_text()
        self.assertIn('hard links wholly inside the project', status)
        self.assertIn('git clone --local', status)
        self.assertIn('hard-linked package stores', status)
        self.assertIn('owner sees this at layout approval', status)

    @requirements('U6C-ACC-D2')
    def test_journal_parser_attribute_error_is_a_plain_refusal(self):
        # The shared parser already returns None for non-object JSON. Isolate
        # the planner's exception boundary without changing that parser.
        with mock.patch('codex_agents.launch_journal.checked_entry', side_effect=AttributeError('private parser detail')):
            try:
                self.refused(self.plan)
            except AttributeError:
                self.fail('journal parser AttributeError escaped the plain planning refusal')

    def create_fixture(self):
        from codex_agents import container_runtime as cr
        runtime = cr.ContainerRuntime(self.store.project_id, state_root=str(self.state),
            workspace_base=str(self.shared), runner=mock.Mock(side_effect=AssertionError('no engine')))
        spec = cr.ContainerSpec(run_id=self.token, image='python@sha256:' + 'a' * 64,
            command=('python3', '-c', 'print(1)'), workspace=str(self.workspace),
            seccomp_profile=str(Path(cr.__file__).parent / 'child-seccomp.json'))
        review = mock.patch.object(cr, 'reviewed_recipe', return_value={'output_image': spec.image,
            'environment': {'PATH': '/usr/bin:/bin'}})
        review.start()
        self.addCleanup(review.stop)
        return runtime, spec, runtime.identity(self.token)

    def create_planned(self, plan, runtime, spec, identity):
        builder = getattr(self.api, 'planned_create_arguments', None)
        self.assertTrue(callable(builder), 'GL-CON-1 needs effective create-argument construction')
        return builder(plan, self.store, runtime, spec, identity)

    @requirements('GL-CON-1', 'U17B-CREATE')
    def test_create_arguments_bind_exact_plan_and_exclude_private_canaries(self):
        from tests.test_golive_s20d import child_view
        runtime, spec, identity = self.create_fixture()
        (self.workspace / 'public').write_text('PUBLIC')
        (self.scratch / 'task').write_text('TASK')
        for backend in ('native', 'vm'):
            with self.subTest(backend=backend):
                plan = self.plan(backend=backend)
                args = self.create_planned(plan, runtime, spec, identity)
                self.assertEqual([a for a in args if a.startswith('--volume=')], [
                    f'--volume={self.workspace}:/workspace:ro',
                    '--volume=/dev/null:/.cocolo-contained:ro',          # U17g containment marker (D1258)
                    f'--volume={self.scratch}:/run/cocolo/input:ro'])
                self.assertIn('--image-volume=ignore', args)
                view = child_view(args)
                self.assertEqual(view, {'/workspace/public': b'PUBLIC', '/run/cocolo/input/task': b'TASK'})
                self.assertTrue(all(b'CANARY' not in value for value in view.values()))
        runtime.runner.assert_not_called()
        self.assertIsNone(container_launch.SETTINGS)
        self.assertIn('s20_low_b', dict(container_launch.ACTIVATION_BLOCKERS))

    @requirements('GL-CON-1', 'U17B-CREATE')
    def test_create_arguments_refuse_an_option_shaped_or_unreviewed_image(self):
        # U17b acceptance (D1239): the image sits where podman may still parse options; an option-shaped image (even one
        # the recipe "reviews") or an unreviewed image refuses before the builder runs.
        from dataclasses import replace as dc_replace
        from codex_agents import container_runtime as cr
        runtime, spec, identity = self.create_fixture()
        plan = self.plan(backend='native')
        digest = '@sha256:' + 'a' * 64
        for image, reviewed in ((f'--volume={self.state}:/leak:rw', None), (f'--volume={self.state}:/leak:rw' + digest, True),
                                ('-v' + digest, True), (' python' + digest, True), ('python@sha256:' + 'b' * 64, False)):
            with self.subTest(image=image), mock.patch.object(cr, 'reviewed_recipe', return_value={
                    'output_image': image if reviewed else spec.image, 'environment': {'PATH': '/usr/bin:/bin'}}), \
                    mock.patch.object(runtime, 'create_arguments', side_effect=AssertionError('builder reached')) as builder:
                self.refused(lambda: self.create_planned(plan, runtime, dc_replace(spec, image=image), identity))
                builder.assert_not_called()
        runtime.runner.assert_not_called()

    @requirements('GL-CON-1', 'U17B-CREATE')
    def test_create_arguments_refuse_each_private_class_and_unplanned_public_bind(self):
        runtime, spec, identity = self.create_fixture()
        plan = self.plan(backend='native')
        original = runtime.create_arguments
        secret = self.state / 'secrets'
        secret.mkdir()
        (secret / 'token').write_text('SECRET-CANARY')
        paths = (self.state, secret, secret / 'token', self.store.root, self.store.root / 'state.json',
                 self.store.root.parent, self.private, self.private.parent,
                 self.private / 'raw-answer', self.private / 'signed-claim', self.private / 'another-run',
                 self.scratch.parent, self.workspace.parent)
        for source in paths:
            for extra in (False, True):
                def tamper(candidate, who):
                    args = original(candidate, who)
                    index = next(i for i, arg in enumerate(args) if arg.startswith('--volume='))
                    bad = f'--volume={source}:/leak:ro' if extra else f'--volume={source}:/workspace:ro'
                    if extra:
                        args.insert(index, bad)
                    else:
                        args[index] = bad
                    return args
                with self.subTest(source=source.name, extra=extra), \
                        mock.patch.object(runtime, 'create_arguments', side_effect=tamper):
                    self.refused(lambda: self.create_planned(plan, runtime, spec, identity))
        runtime.runner.assert_not_called()

    @requirements('GL-CON-1', 'U17B-CREATE')
    def test_create_arguments_refuse_mode_target_missing_and_alternate_mount_forms(self):
        runtime, spec, identity = self.create_fixture()
        plan = self.plan(backend='native')
        original = runtime.create_arguments
        replacements = [None, f'--volume={self.workspace}:/workspace:rw',
            f'--volume={self.workspace}:/wrong:ro', f'--volume={self.workspace}:/workspace:ro,z',
            f'--volume={self.workspace}/../project:/workspace:ro']
        extras = [f'--mount=type=bind,src={self.private},dst=/leak,ro',
            '-v', '--volumes-from=other', f'--device={self.private}', '--privileged',
            f'--rootfs={self.private}', '--image-volume=bind', '--tmpfs=/workspace:rw',
            f'--volume={self.workspace}:/workspace:ro', '--', '--unknown-option=anything']
        for replacement, extra in [(value, None) for value in replacements] + [('keep', value) for value in extras]:
            def tamper(candidate, who):
                args = original(candidate, who)
                index = next(i for i, arg in enumerate(args) if arg.startswith('--volume='))
                if replacement is None:
                    args.pop(index)
                elif replacement != 'keep':
                    args[index] = replacement
                if extra is not None:
                    args.insert(index, extra)
                return args
            with self.subTest(replacement=replacement, extra=extra), \
                    mock.patch.object(runtime, 'create_arguments', side_effect=tamper):
                self.refused(lambda: self.create_planned(plan, runtime, spec, identity))

    @requirements('GL-CON-1', 'U17B-CREATE')
    def test_create_arguments_revalidate_aliases_and_replaced_sources_after_builder(self):
        runtime, spec, identity = self.create_fixture()
        plan = self.plan(backend='native')
        original = runtime.create_arguments
        for secret in (self.private / 'raw-answer', self.private / 'signed-claim',
                       self.store.root / 'state.json', self.owner_home / 'secret'):
            for kind in ('hardlink', 'symlink'):
                alias = self.workspace / 'leak'
                def tamper(candidate, who):
                    args = original(candidate, who)
                    if kind == 'hardlink':
                        os.link(secret, alias)
                    else:
                        alias.symlink_to(secret)
                    return args
                try:
                    with self.subTest(secret=secret.name, kind=kind), \
                            mock.patch.object(runtime, 'create_arguments', side_effect=tamper):
                        self.refused(lambda: self.create_planned(plan, runtime, spec, identity))
                finally:
                    alias.unlink(missing_ok=True)
        def swap(candidate, who):
            args = original(candidate, who)
            self.scratch.rename(self.scratch.with_name('replaced-input'))
            self.scratch.mkdir()
            return args
        with mock.patch.object(runtime, 'create_arguments', side_effect=swap):
            self.refused(lambda: self.create_planned(plan, runtime, spec, identity))

    @requirements('GL-CON-1', 'U17B-CREATE')
    def test_create_arguments_bind_spec_authority_and_do_not_parse_command_as_options(self):
        runtime, spec, identity = self.create_fixture()
        plan = self.plan(backend='native')
        for changed in (replace(spec, workspace=str(self.private)), replace(spec, workspace_writable=True),
                        replace(spec, login=object()), replace(spec, run_id='another-run')):
            with self.subTest(spec=changed), mock.patch.object(runtime, 'create_arguments') as builder:
                self.refused(lambda: self.create_planned(plan, runtime, changed, identity))
                builder.assert_not_called()
        self.refused(lambda: self.create_planned(plan, runtime, spec, replace(identity, project_id='other')))
        command = ('echo', '--volume=/private:/leak:rw', spec.image)
        args = self.create_planned(plan, runtime, replace(spec, command=command), identity)
        self.assertEqual(args[-4:], [spec.image, *command])
        self.assertEqual(len([a for a in args[:-4] if a.startswith('--volume=')]), 3)   # + U17g marker (D1258)
