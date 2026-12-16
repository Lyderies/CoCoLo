"""GL-CON-1 (plan) / GL-CON-10: no activation, engines or credentials; one native socket fixture."""
import contextlib
import json
import inspect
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
from tests.test_container_runtime import RuntimeCase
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


class SharedRootLayoutTests(unittest.TestCase):
    """H-N09: the production egress records, the VM guest adapter and the runner-write mount plan (no engine)."""
    __why_not_scenario__ = ('H-N09 runs behind the closed activation gates; temporary folders and machine/engine '
                            'tables stand in for the VM guest and podman, so no engine or machine is started.')

    plan = MountPlanTests.plan

    def setUp(self):
        MountPlanTests.setUp(self)
        # The runner-store fixture places a password-database home inside the temporary base; the machine checks
        # (home and every folder above it are never shared) use the real login home here, so the base can be shared.
        from codex_agents import container_runtime as cr
        chain, home = [], os.path.realpath(os.path.expanduser('~'))
        while True:
            chain.append(home)
            if os.path.dirname(home) == home:
                break
            home = os.path.dirname(home)
        self.enterContext(mock.patch.object(cr, '_home_and_above', return_value=chain))
    create_fixture = MountPlanTests.create_fixture

    def machine(self, root=None, **changes):
        from codex_agents.container_runtime import MachineSpec
        values = dict(name='cocolo', workspace_root=str(root or self.shared), memory_mib=4096, cpus=2, disk_gib=30,
                      workspace_base=str(self.base))
        values.update(changes)
        return MachineSpec(**values)

    def guest(self, root=None, extra=()):
        root = str(root or self.shared)
        mounts = tuple(sorted(((podman_mount_tag(root), root, 'virtiofs'),) + tuple(extra)))
        return MachineState('cocolo', True, 4096, 2, 30, tuple(sorted(m[1] for m in mounts)), mounts)

    def runtime(self, **options):
        from codex_agents import container_runtime as cr
        def no_engine(args, timeout):
            raise AssertionError('no engine')
        values = dict(state_root=str(self.state), workspace_base=str(self.shared), runner=no_engine)
        values.update(options)
        return cr.ContainerRuntime(self.store.project_id, **values)

    def config(self):
        return container_launch.ContainerLaunchConfig('python@sha256:' + 'a' * 64, 'profile')

    def scratch_base(self, base):
        from codex_agents import host_paths
        return mock.patch.object(host_paths, 'host_scratch_base', return_value=str(base))

    # -- (2) the proxy-facing egress records leave the state root; the protected authority stays
    @requirements('GL-CON-10', 'GL-STORE-1')
    def test_production_egress_records_are_outside_the_state_root(self):
        runtime = self.runtime()
        manager = container_launch.networks_for_runtime(runtime, self.config())
        records = Path(manager.records_dir)
        self.assertFalse(records.is_relative_to(self.state), 'the egress records must not be under the state root')
        authority = Path(manager.authority_dir)
        self.assertEqual(self.shared / 'egress' / self.store.project_id, records)
        self.assertEqual(self.store.root.parent / 'egress', authority)
        for folder in (records, records.parent, authority):
            self.assertEqual(0o700, stat.S_IMODE(folder.lstat().st_mode))
        with container_launch.network_policy(manager, wait=1):
            self.assertTrue((authority / 'policy.lock').is_file())
        self.assertFalse((records / 'policy.lock').exists(), "the policy lock is never in the proxy's records")
        # HM-1's sweep makes its runtime without a base: the configured base names the same records folder.
        sweep = self.runtime(workspace_base=None)
        self.assertEqual((authority, records), container_launch.egress_paths(
            sweep, replace(self.config(), workspace_base=str(self.shared))))

    @requirements('GL-CON-10')
    def test_machine_egress_records_live_in_the_one_shared_root(self):
        spec = self.machine()
        for runtime in (self.runtime(machine_spec=spec), self.runtime(machine='cocolo')):
            with self.subTest(bound=runtime.machine_spec is not None), \
                    mock.patch.object(container_launch, 'machine_for', return_value=spec):
                authority, records = container_launch.egress_paths(runtime)
                self.assertEqual(self.shared / 'egress' / self.store.project_id, records)
                self.assertEqual(self.store.root.parent / 'egress', authority)
        with mock.patch.object(container_launch, 'machine_for', return_value=self.machine(name='cocolo-b')):
            with self.assertRaises(ValueError):
                container_launch.egress_paths(self.runtime(machine='cocolo'))

    @requirements('GL-CON-10', 'GL-STORE-1')
    def test_egress_records_inside_state_or_private_scratch_are_refused(self):
        for base in (self.state, self.store.root.parent, self.state / 'projects'):
            with self.subTest(base=base.name), self.assertRaises(ValueError):
                container_launch.egress_paths(self.runtime(workspace_base=str(base)))
        with self.scratch_base(self.base), self.assertRaises(ValueError):
            container_launch.egress_paths(self.runtime(workspace_base=str(self.base / 'codex-agents-scratch')))
        self.assertFalse((self.state / 'egress').exists())

    # -- (3) the production VM guest adapter
    @requirements('GL-CON-1', 'GL-CON-10', 'GL-STORE-1')
    def test_vm_guest_adapter_refuses_extra_aliased_and_protected_shares(self):
        from codex_agents import container_runtime as cr
        protected = cr.protected_roots(self.state)
        self.assertIsNone(cr.guest_layout_refusal(self.machine(), self.guest(), protected))
        root = str(self.shared)
        for label, extra in (('extra share', ((podman_mount_tag(str(self.base)), str(self.base), 'virtiofs'),)),
                             ('alias of the share elsewhere', ((podman_mount_tag(root), '/srv/alias', 'virtiofs'),)),
                             ('nested mount', (('/dev/vdb', root + '/workspaces', 'ext4'),)),
                             ('foreign type', (('server:/x', '/mnt/x', 'nfs'),))):
            with self.subTest(label):
                refusal = cr.guest_layout_refusal(self.machine(), self.guest(extra=extra), protected)
                self.assertEqual('machine_mounts', getattr(refusal, 'reason', None))
        # The shared root reaching protected folders: inside the state, the state inside it, or an alias of either.
        alias = self.base / 'state-alias'
        alias.symlink_to(self.state)
        self.addCleanup(alias.unlink)
        inside = self.state / 'shared-root'
        inside.mkdir()
        for label, candidate in (('root inside state', inside), ('symlinked state', alias)):
            with self.subTest(label):
                spec = self.machine(candidate, workspace_base=str(self.base))
                refusal = cr.guest_layout_refusal(spec, self.guest(cr.machine_workspace_root(spec)), protected)
                self.assertEqual('machine_share_protected', getattr(refusal, 'reason', None))
        holder = self.base / 'holder'
        holder.mkdir()
        spec = self.machine(holder)
        self.assertEqual('machine_share_protected', cr.guest_layout_refusal(
            spec, self.guest(holder), (str(holder / 'state'),)).reason)
        # control.parent: the host's private bridge scratch container inside the shared root refuses; beside it not.
        with self.scratch_base(self.shared):
            self.assertEqual('machine_share_protected', cr.guest_layout_refusal(
                self.machine(), self.guest(), cr.protected_roots(self.state)).reason)
        with self.scratch_base(self.base):
            self.assertIsNone(cr.guest_layout_refusal(self.machine(), self.guest(), cr.protected_roots(self.state)))

    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_guest_adapter_refuses_incomplete_or_unreadable_guest_inspection(self):
        from codex_agents import container_runtime as cr
        protected = cr.protected_roots(self.state)
        good = self.guest()
        unreadable = cr.Refusal('machine_unreadable', 'x')
        for label, state, given in (('no inspection', None, protected), ('unreadable guest', unreadable, protected),
                                    ('running without a mount table', replace(good, mounts=None), protected),
                                    ('running without shares', replace(good, shares=None), protected),
                                    ('no protected list', good, None), ('empty protected list', good, ()),
                                    ('protected given as one string', good, str(self.state))):
            with self.subTest(label):
                refusal = cr.guest_layout_refusal(self.machine(), state, given)
                self.assertIsInstance(refusal, cr.Refusal)
                if state is unreadable:
                    self.assertIs(unreadable, refusal)
                else:
                    self.assertEqual('guest_mounts_incomplete', refusal.reason)
        with self.assertRaises(ValueError):
            cr.protected_roots(None)

    @requirements('GL-CON-1', 'GL-CON-10')
    def test_production_machine_check_and_health_check_use_the_guest_adapter(self):
        from codex_agents import container_runtime as cr, health_vm
        inside = self.state / 'shared-root'
        inside.mkdir()
        spec = self.machine(inside, workspace_base=str(self.base))
        runtime = self.runtime(machine_spec=spec)
        with mock.patch.object(cr, 'inspect_machine', return_value=self.guest(cr.machine_workspace_root(spec))):
            self.assertEqual('machine_share_protected', runtime._machine_refusal().reason)
            check = health_vm.VmCheck(self.state, spec=lambda: spec, runner=mock.Mock(), runs_live=lambda: False)
            with mock.patch.object(health_vm, 'inspect_machine', return_value=self.guest(cr.machine_workspace_root(spec))):
                [finding] = check._check(spec)
        self.assertEqual('vm_share_protected', finding.reason_code)
        good = self.runtime(machine_spec=self.machine())
        with mock.patch.object(cr, 'inspect_machine', return_value=self.guest()):
            self.assertIsNone(good._machine_refusal())

    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_engine_mount_table_refuses_extra_aliased_writable_and_unreadable_mounts(self):
        from codex_agents import container_runtime as cr
        from codex_agents.child_launch import CHILD_CONTAINMENT_FILE
        layout = cr.share_layout(str(self.shared))
        self.assertEqual((str(self.shared / 'workspaces'), str(self.shared / 'bridge-inputs'),
                          str(self.shared / 'egress'), str(self.shared / 'login-staging')),
                         (layout.workspace, layout.bridge_scratch, layout.egress, layout.login_staging))
        protected = cr.protected_roots(self.state)
        good = [{'Type': 'bind', 'Source': str(self.workspace), 'Destination': '/workspace', 'RW': False},
                {'Type': 'bind', 'Source': str(self.scratch), 'Destination': '/run/cocolo/input', 'RW': False},
                {'Type': 'bind', 'Source': '/dev/null', 'Destination': CHILD_CONTAINMENT_FILE, 'RW': False},
                {'Type': 'tmpfs', 'Source': '', 'Destination': '/tmp', 'RW': True}]
        self.assertIsNone(cr.engine_mount_refusal(layout, good, protected, writable=('/tmp',)))
        egress = self.shared / 'egress'
        egress.mkdir()
        alias = self.shared / 'workspaces' / 'state-alias'
        alias.symlink_to(self.state)
        self.addCleanup(alias.unlink)

        def extra(**row):
            return good + [dict({'Type': 'bind', 'Destination': '/extra', 'RW': False}, **row)]
        for label, table in (('egress records', extra(Source=str(egress))),
                             ('the shared root', extra(Source=str(self.shared))),
                             ('the state root', extra(Source=str(self.state))),
                             ('the runner store', extra(Source=str(self.store.root))),
                             ('an alias of the state', extra(Source=str(alias))),
                             ('control.parent', extra(Source=str(self.private))),
                             ('an ancestor', extra(Source=str(self.base))),
                             ('writable workspace', [dict(good[0], RW=True)] + good[1:]),
                             ('writable marker', good[:2] + [dict(good[2], RW=True)])):
            with self.subTest(label):
                self.assertEqual('mount_outside_layout',
                                 getattr(cr.engine_mount_refusal(layout, table, protected, writable=('/tmp',)),
                                         'reason', None))
        for label, table in (('not a list', None), ('a row', good + ['x']), ('a volume', extra(Type='volume',
                             Source=str(self.workspace))), ('no mode', [dict(good[0], RW=None)] + good[1:]),
                             ('duplicate target', good + [good[0]]), ('relative target', extra(
                             Source=str(self.workspace), Destination='workspace')),
                             ('too many', good + [dict(good[3], Destination=f'/t{i}') for i in range(64)])):
            with self.subTest(label):
                self.assertEqual('guest_mounts_incomplete',
                                 getattr(cr.engine_mount_refusal(layout, table, protected, writable=('/tmp',)),
                                         'reason', None))
        self.assertEqual('guest_mounts_incomplete', cr.engine_mount_refusal(layout, good, ()).reason)

    # -- (4) the separate runner-write mount plan
    @requirements('GL-LAUNCH-1', 'GL-CON-1')
    def test_runner_write_mount_plan_differs_from_read_only_only_in_workspace_mode(self):
        runtime, spec, _identity = self.create_fixture()
        plan = container_launch.runner_write_mount_plan(runtime, spec)
        changed = [(old, new) for old, new in zip(plan.read_only, plan.mounts) if old != new]
        self.assertEqual([((str(self.workspace), '/workspace', False), (str(self.workspace), '/workspace', True))],
                         changed)
        self.assertEqual(len(plan.read_only), len(plan.mounts))
        self.assertTrue(all(not writable for _, target, writable in plan.mounts if target != '/workspace'))
        writable = replace(spec, workspace_writable=True)
        self.assertIs(plan, container_launch.validate_runner_write_plan(plan, runtime, writable))
        widened = replace(plan, mounts=plan.mounts + ((str(self.scratch), '/run/cocolo/input', False),))
        for label, candidate, given in (
                ('built from a writable spec', None, writable),
                ('widened', widened, writable),
                ('another mount writable', replace(plan, mounts=tuple((s, t, True) for s, t, _ in plan.mounts)),
                 writable),
                ('a read-only launch', plan, spec),
                ('another workspace', replace(plan, workspace=str(self.scratch)), writable),
                ('not a plan', tuple(plan.mounts), writable)):
            with self.subTest(label), self.assertRaises(ValueError):
                if candidate is None:
                    container_launch.runner_write_mount_plan(runtime, given)
                else:
                    container_launch.validate_runner_write_plan(candidate, runtime, given)
        # The read-only dispatch guard is unchanged.
        with self.assertRaises(ValueError):
            container_launch.read_only_config(replace(self.config(), workspace_writable=True))

    @requirements('GL-LAUNCH-1', 'GL-CON-1', 'GL-STORE-1')
    def test_runner_write_plan_refuses_store_state_scratch_sibling_or_ancestor(self):
        runtime, spec, _identity = self.create_fixture()
        writable = replace(spec, workspace_writable=True)
        plan = container_launch.runner_write_mount_plan(runtime, spec)
        # control.parent and its siblings: the host's private bridge scratch reached by the workspace or above it.
        inner = self.shared / 'workspaces' / 'codex-agents-scratch' / 'run'
        inner.mkdir(parents=True)
        inside = replace(spec, workspace=str(inner))
        inside_plan = container_launch.runner_write_mount_plan(runtime, inside)
        for label, base, candidate, given in (
                ('workspace inside the private scratch', self.shared / 'workspaces', inside_plan,
                 replace(inside, workspace_writable=True)),
                ('workspace above the private scratch', self.workspace, plan, writable)):
            with self.subTest(label), self.scratch_base(base), self.assertRaises(ValueError):
                container_launch.validate_runner_write_plan(candidate, runtime, given)
        # State, store and their ancestors as the workspace (the read-only plan already refuses them; the write plan
        # cannot be built around that refusal).
        for path in (self.state, self.store.root, self.store.root.parent, self.base):
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                container_launch.runner_write_mount_plan(runtime, replace(spec, workspace=str(path)))
        # On a machine every bind must sit in a workspace or bridge input folder of the one shared root.
        vm = self.runtime(machine_spec=self.machine())
        vm_plan = container_launch.runner_write_mount_plan(vm, spec)
        self.assertIs(vm_plan, container_launch.validate_runner_write_plan(vm_plan, vm, writable))
        outside = self.base / 'outside-root'
        outside.mkdir()
        elsewhere = self.runtime(machine_spec=self.machine(outside))
        with self.assertRaises(ValueError):
            container_launch.validate_runner_write_plan(container_launch.runner_write_mount_plan(elsewhere, spec),
                                                        elsewhere, writable)

    # -- fix round 1 (H-N09 review A1-A4)
    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_engine_mount_table_refuses_empty_and_extra_otherwise_permitted_binds(self):
        from codex_agents import container_runtime as cr
        layout = cr.share_layout(str(self.shared))
        protected = cr.protected_roots(self.state)
        other = self.shared / 'workspaces' / 'other-project'
        other.mkdir()
        good = [{'Type': 'bind', 'Source': str(self.workspace), 'Destination': '/workspace', 'RW': False},
                {'Type': 'bind', 'Source': str(self.scratch), 'Destination': '/run/cocolo/input', 'RW': False}]
        self.assertIsNone(cr.engine_mount_refusal(layout, good, protected))
        # An empty table is never a complete answer (podman always reports the workspace).
        self.assertEqual('guest_mounts_incomplete', cr.engine_mount_refusal(layout, [], protected).reason)
        # Another workspace or a second bridge input leaf is inside the allowed roles but is not this run's.
        second_input = self.shared / 'bridge-inputs' / ('lnc_' + 'e' * 32)
        second_input.mkdir()
        for label, row in (('another workspace', {'Source': str(other), 'Destination': '/other'}),
                           ('another run input', {'Source': str(second_input), 'Destination': '/run/other'})):
            with self.subTest(label):
                table = good + [dict({'Type': 'bind', 'RW': False}, **row)]
                self.assertEqual('mount_outside_layout', cr.engine_mount_refusal(layout, table, protected).reason)
        # Given the exact approved launch, anything else (added, missing or changed) refuses.
        intended = [(row['Source'], row['Destination'], row['RW']) for row in good]
        self.assertIsNone(cr.engine_mount_refusal(layout, good, protected, intended=intended))
        for label, table in (('extra', good + [{'Type': 'bind', 'Source': str(self.workspace / 'sub'),
                                                 'Destination': '/sub', 'RW': False}]),
                             ('missing', good[:1]), ('moved', [dict(good[0], Destination='/elsewhere'), good[1]])):
            with self.subTest(label):
                (self.workspace / 'sub').mkdir(exist_ok=True)
                self.assertEqual('mount_outside_layout', cr.engine_mount_refusal(
                    layout, table, protected, intended=intended).reason)

    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_unknown_private_scratch_fails_closed(self):
        from codex_agents import container_runtime as cr
        runtime, spec, _identity = self.create_fixture()
        plan = container_launch.runner_write_mount_plan(runtime, spec)
        with self.scratch_base(self.base):
            self.assertIn(str(self.base / 'codex-agents-scratch'), cr.protected_roots(self.state))
        with mock.patch('codex_agents.host_paths.host_scratch_base', return_value=None):
            with self.assertRaises(ValueError):
                cr.protected_roots(self.state)
            good = self.runtime(machine_spec=self.machine())
            with mock.patch.object(cr, 'inspect_machine', return_value=self.guest()):
                self.assertEqual('guest_mounts_incomplete', good._machine_refusal().reason)
            with self.assertRaises(ValueError):
                container_launch.validate_runner_write_plan(plan, runtime, replace(spec, workspace_writable=True))
            with self.assertRaises(ValueError):
                container_launch.egress_paths(self.runtime())

    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_identity_alias_is_refused_when_canonical_paths_differ(self):
        from codex_agents import container_runtime as cr
        # A bind-style alias (macOS firmlink, bind mount) has another canonical path than its target: model it with
        # a link whose canonical path is NOT resolved (only the path check is blinded), so only identity can tell.
        elsewhere = Path(tempfile.mkdtemp(dir=TEMP_ROOT)).resolve()
        self.addCleanup(os.rmdir, elsewhere)
        state_alias = elsewhere / 'state-alias'
        state_alias.symlink_to(self.state)
        self.addCleanup(state_alias.unlink)
        base_alias = elsewhere / 'base-alias'
        base_alias.symlink_to(self.base)
        self.addCleanup(base_alias.unlink)
        with mock.patch.object(cr, '_canonical', side_effect=os.path.normpath):
            # The path is an alias of the protected folder (its identity is in the protected folder's chain).
            self.assertTrue(cr.overlaps_protected(str(state_alias), (str(self.state),)))
            # The path is an alias of a folder above the protected one.
            self.assertTrue(cr.overlaps_protected(str(base_alias), (str(self.state),)))
            # The protected folder is named by an alias that is the path itself.
            self.assertTrue(cr.overlaps_protected(str(self.state), (str(state_alias),)))
            # The protected folder is named by an alias of a folder above the path (the path lies inside it).
            self.assertTrue(cr.overlaps_protected(str(self.workspace), (str(base_alias),)))
            self.assertFalse(cr.overlaps_protected(str(self.workspace), (str(state_alias),)))

    @requirements('GL-CON-10', 'GL-STORE-1')
    def test_run_networks_keep_every_authority_record_out_of_the_proxy_records_folder(self):
        from codex_agents import container_runtime as cr, run_network
        self.create_fixture()  # the reviewed image recipe stands in for a built image
        runtime = self.runtime()
        config = replace(self.config(), image='python@sha256:' + 'a' * 64)
        manager = container_launch.networks_for_runtime(runtime, config)
        records, authority = Path(manager.records_dir), Path(manager.authority_dir)
        # Every record the manager writes: the policy lock (authority), the proxy ownership record, its lock and its
        # owner alert (<state>/egress-proxies), the private seccomp copy (<state>/container-profiles).
        with container_launch.network_policy(manager, wait=1):
            pass
        with manager._proxy_lock():
            manager._write_record('a' * 64, 'b' * 64)
            manager._replacement_alert()
            with cr.private_seccomp(manager.seccomp_profile, manager.state_root) as profile:
                self.assertTrue(Path(profile).is_relative_to(self.state))
                arguments, _digest = manager._proxy_arguments(profile)
        written = {Path(manager.proxy_record), Path(manager.proxy_record).with_suffix('.lock'),
                   Path(manager.proxy_record).with_suffix('.alert'), authority / 'policy.lock'}
        for path in written:
            self.assertTrue(path.is_file(), path)
            self.assertTrue(path.is_relative_to(self.state), path)
            self.assertFalse(path.is_relative_to(self.shared), path)
        self.assertEqual(self.state / run_network.PROXY_RECORD_FOLDER, Path(manager.proxy_record).parent)
        self.assertEqual([], sorted(os.listdir(records)), 'no authority record is ever in the proxy records folder')
        self.assertEqual([self.store.project_id], os.listdir(records.parent))
        # The proxy mounts exactly the records folder; the policy lives in its own tmpfs, sent by exec.
        self.assertEqual([f'--volume={records}:/records:rw'], [a for a in arguments if a.startswith('--volume=')])
        self.assertTrue(run_network.egress_proxy.POLICY_PATH.startswith('/tmp/'))

    @requirements('GL-CON-10', 'GL-STORE-1')
    def test_unsafe_existing_egress_records_folders_are_refused(self):
        config = replace(self.config(), image='python@sha256:' + 'a' * 64)
        egress = self.shared / 'egress'
        records = egress / self.store.project_id
        authority = self.store.root.parent / 'egress'
        elsewhere = self.base / 'elsewhere'
        elsewhere.mkdir()

        def made(folder, mode):
            folder.mkdir()
            os.chmod(folder, mode)  # exactly this mode, whatever the umask

        cases = (('shared egress folder open to others', lambda: made(egress, 0o755)),
                 ('records folder open to others', lambda: (made(egress, 0o700), made(records, 0o750))),
                 ('records folder is a link', lambda: (made(egress, 0o700), records.symlink_to(elsewhere))),
                 ('authority folder open to others', lambda: made(authority, 0o755)))
        for label, make in cases:
            with self.subTest(label):
                try:
                    make()
                    with self.assertRaises(ValueError):
                        container_launch.networks_for_runtime(self.runtime(), config)
                finally:
                    for folder in (records, egress, authority):
                        if folder.is_symlink():
                            folder.unlink()
                        elif folder.exists():
                            os.rmdir(folder)
        # Another owner: the folder is refused even with the right mode.
        uid = os.getuid()
        manager = container_launch.networks_for_runtime(self.runtime(), config)
        self.assertEqual(str(records), manager.records_dir)
        with mock.patch('os.getuid', return_value=uid + 1), self.assertRaises(ValueError):
            container_launch.networks_for_runtime(self.runtime(), config)


class EffectiveMountReadbackTests(RuntimeCase):
    """H-N09 fix round 1 (A1): after create and BEFORE start, the container's effective mounts are read back from
    podman and compared with the exact approved launch and the layout's protected roles."""
    __why_not_scenario__ = ('The real runtime over the injected fake podman; containers stay off, no engine runs.')

    def setUp(self):
        super().setUp()
        self.scratch = os.path.join(self.root, 'host-scratch')
        os.mkdir(self.scratch, 0o700)
        from codex_agents import host_paths
        self.enterContext(mock.patch.object(host_paths, 'host_scratch_base', return_value=self.scratch))
        self.original_inspect = self.podman.inspect_json
        self.changes = None

        def inspect_json(container):
            found = self.original_inspect(container)
            if container.status == 'created' and self.changes is not None:
                found['Mounts'] = self.changes(found['Mounts'])
            return found
        self.podman.inspect_json = inspect_json

    def assert_refused_before_start(self, spec):
        before = set(self.podman.containers)
        self.podman.calls.clear()
        result = self.launch(spec)
        self.assert_refused(result, 'start_check_failed')
        self.assertIn('before it started', result.message)
        self.assertEqual([], self.podman.commands('start'))
        self.assertEqual(before, set(self.podman.containers), 'the refused container was removed')
        self.assertTrue(self.podman.commands('rm'))

    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_effective_mounts_are_read_back_against_the_exact_plan_before_start(self):
        result = self.launch()
        self.assertTrue(result.ok, result)
        verbs = [call[:2] for call in self.podman.calls]
        create = next(i for i, v in enumerate(verbs) if v[0] == 'create')
        start = next(i for i, v in enumerate(verbs) if v[0] == 'start')
        self.assertIn(('container', 'inspect'), verbs[create:start], 'the mounts are read back between create and start')
        other = os.path.join(self.root, 'other-workspace')
        os.mkdir(other)
        state = os.path.join(self.root, 'state')
        bind = {'Type': 'bind', 'RW': False}
        for label, change in (
                ('another workspace added', lambda m: m + [dict(bind, Source=other, Destination='/other')]),
                ('the state root added', lambda m: m + [dict(bind, Source=state, Destination='/state')]),
                ('the workspace writable', lambda m: [dict(row, RW=True) if row['Destination'] == '/workspace'
                                                      else row for row in m]),
                ('the workspace replaced', lambda m: [dict(row, Source=other) if row['Destination'] == '/workspace'
                                                      else row for row in m]),
                ('the marker dropped', lambda m: [row for row in m if row['Source'] != '/dev/null']),
                ('an empty table', lambda m: []), ('no table', lambda m: None)):
            with self.subTest(label):
                self.changes = change
                self.assert_refused_before_start(self.spec(run_id='run:' + label.replace(' ', '-')))

    @requirements('GL-CON-1', 'GL-CON-10', 'GL-STORE-1')
    def test_a_planned_workspace_reaching_the_layout_roles_or_private_scratch_is_refused_before_start(self):
        # Linux (no machine): the layout's roles live in the workspace base, exactly where egress_paths puts them.
        for label, folder in (('egress records', os.path.join(self.root, 'egress', self.project)),
                              ('login staging', os.path.join(self.root, 'login-staging', 'x')),
                              ('bridge private scratch', os.path.join(self.scratch, 'codex-agents-scratch', 'run'))):
            with self.subTest(label):
                os.makedirs(folder, mode=0o700)
                self.assert_refused_before_start(self.spec(run_id='run:' + label.replace(' ', '-'), workspace=folder))
        # Unknown private scratch: refused (fail closed), never launched with a smaller protected set.
        from codex_agents import host_paths
        with mock.patch.object(host_paths, 'host_scratch_base', return_value=None):
            self.assert_refused_before_start(self.spec(run_id='run:no-scratch'))

    @requirements('GL-CON-1')
    def test_the_machine_layout_names_the_shared_root_roles(self):
        from codex_agents import container_runtime as cr
        machine = cr.MachineSpec(name='cocolo', workspace_root=os.path.join(self.root, 'share'), memory_mib=4096,
                                 cpus=2, disk_gib=30, workspace_base=self.root)
        runtime = self.make_runtime()
        runtime.machine_spec = machine
        root, guarded = runtime._child_mount_guard()
        self.assertEqual(os.path.join(self.root, 'share'), root)
        for name in ('egress', 'login-staging'):
            self.assertIn(os.path.join(self.root, 'share', name), guarded)
        self.assertIn(os.path.join(self.root, 'state'), guarded)
        self.assertIn(os.path.join(self.scratch, 'codex-agents-scratch'), guarded)

    # -- fix round 2 (H-N09 confirm review B2-B4)
    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_a_refusal_after_create_whose_removal_fails_is_never_started_and_says_so(self):
        from codex_agents import container_runtime as cr
        self.changes = lambda m: m + [{'Type': 'bind', 'Source': self.root, 'Destination': '/extra', 'RW': False}]
        self.podman.calls.clear()
        failed = cr.StopResult('stop_failed', 'the container was not proven gone')
        with mock.patch.object(self.runtime, 'stop', return_value=failed) as stop:
            result = self.launch(self.spec(run_id='run:stop-fails'))
        self.assert_refused(result, 'start_check_failed')
        self.assertEqual([], self.podman.commands('start'), 'never started')
        stop.assert_called_once()
        self.assertIs(failed, result.cleanup, 'the failed removal is handed back, so custody is kept')
        self.assertFalse(result.cleanup.gone)
        self.assertIn('before it started', result.message)
        self.assertNotIn('and removed', result.message)
        self.assertIn('could not be proven removed', result.message)
        self.assertEqual(1, len(self.podman.containers), 'the created container is still there (custody held)')

    @requirements('GL-LAUNCH-1', 'GL-CON-1', 'GL-STORE-1')
    def test_a_runner_write_launch_whose_effective_mounts_differ_from_its_plan_is_refused_before_start(self):
        ok = self.launch(self.spec(run_id='run:write-ok', workspace_writable=True))
        self.assertTrue(ok.ok, ok)
        other = os.path.join(self.root, 'other-workspace')
        os.mkdir(other)
        bind = {'Type': 'bind', 'RW': False}
        for label, change in (
                ('the workspace read-only', lambda m: [dict(row, RW=False) if row['Destination'] == '/workspace'
                                                       else row for row in m]),
                ('another workspace added', lambda m: m + [dict(bind, Source=other, Destination='/other')]),
                ('a second writable bind', lambda m: m + [dict(bind, Source=other, Destination='/other', RW=True)]),
                ('the workspace replaced', lambda m: [dict(row, Source=other) if row['Destination'] == '/workspace'
                                                      else row for row in m]),
                ('the marker writable', lambda m: [dict(row, RW=True) if row['Source'] == '/dev/null' else row
                                                   for row in m])):
            with self.subTest(label):
                self.changes = change
                self.assert_refused_before_start(self.spec(run_id='run:write-' + label.replace(' ', '-'),
                                                           workspace_writable=True))

    def machine_runtime(self):
        from codex_agents import container_runtime as cr
        share = os.path.join(self.root, 'share')
        os.makedirs(os.path.join(share, 'workspaces'), exist_ok=True)
        runtime = self.make_runtime()
        runtime.machine_spec = cr.MachineSpec(name='cocolo', workspace_root=share, memory_mib=4096, cpus=2,
                                              disk_gib=30, workspace_base=self.root)
        self.enterContext(mock.patch.object(runtime, '_machine_refusal', return_value=None))
        return runtime, share

    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_on_a_machine_every_planned_source_must_lie_inside_a_child_role_of_the_shared_root(self):
        runtime, share = self.machine_runtime()
        inside = os.path.join(share, 'workspaces', 'project')
        os.mkdir(inside)
        result = self.launch(self.spec(run_id='run:in-role', workspace=inside), runtime)
        self.assertTrue(result.ok, result)
        for label, folder in (('the shared root, no role', os.path.join(share, 'loose', 'project')),
                              ('outside the shared root', os.path.join(self.root, 'elsewhere', 'project'))):
            with self.subTest(label):
                os.makedirs(folder)
                before = set(self.podman.containers)
                self.podman.calls.clear()
                refused = self.launch(self.spec(run_id='run:' + label.replace(' ', '-').replace(',', ''),
                                                workspace=folder), runtime)
                self.assert_refused(refused, 'start_check_failed')
                self.assertIn('before it started', refused.message)
                self.assertEqual([], self.podman.commands('start'))
                self.assertEqual(before, set(self.podman.containers), 'the refused container was removed')

    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_off_a_machine_no_layout_is_required_and_the_protected_roots_still_refuse(self):
        loose = os.path.join(self.root, 'loose', 'project')
        os.makedirs(loose)
        result = self.launch(self.spec(run_id='run:linux-loose', workspace=loose))
        self.assertTrue(result.ok, result)
        private = os.path.join(self.scratch, 'codex-agents-scratch', 'run')
        os.makedirs(private)
        self.assert_refused_before_start(self.spec(run_id='run:linux-private-scratch', workspace=private))


class LaunchPathReadbackPinTests(unittest.TestCase):
    """H-N09 fix round 2 (B2): every production path to a podman create or start of a container, found by an AST walk
    over the launch modules, goes through the reviewed launch whose effective mounts are read back before start (the
    egress proxy through its own hardened read-back). A new path fails here until it is reviewed and pinned."""
    __why_not_scenario__ = 'A source pin over the production modules; nothing is run.'

    PACKAGE = Path(container_launch.__file__).parent
    MODULES = ('container_runtime.py', 'container_launch.py', 'run_network.py', 'runner_store.py')
    LITERAL_VERBS = ('create', 'start', 'run')

    def walk(self, name):
        import ast
        tree = ast.parse((self.PACKAGE / name).read_text())
        found = []

        def visit(node, where):
            for child in ast.iter_child_nodes(node):
                here = where
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    here = where + (child.name,)
                found.append((child, '.'.join(here)))
                visit(child, here)
        visit(tree, ())
        return found

    def literal_sites(self, name):
        import ast
        return sorted((where, node.elts[0].value) for node, where in self.walk(name)
                      if isinstance(node, ast.List) and node.elts and isinstance(node.elts[0], ast.Constant)
                      and node.elts[0].value in self.LITERAL_VERBS)

    def dynamic_sites(self, name):
        import ast
        sites = []
        for node, where in self.walk(name):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', None)
            index = 1 if called == '_call_podman' else 0
            if (called in ('_podman', '_call_podman', 'runner') and len(node.args) > index
                    and not isinstance(node.args[index], ast.List)):
                sites.append((where, called, ast.unparse(node.args[index])))
        return sorted(sites)

    def callers(self, attribute):
        import ast
        found = []
        for path in sorted(self.PACKAGE.rglob('*.py')):
            for node, where in self.walk(str(path.relative_to(self.PACKAGE))):
                if isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', None)) == attribute:
                    found.append((path.name, where))
        return sorted(found)

    def lines(self, name, function, needle):
        source = (self.PACKAGE / name).read_text().splitlines()
        start = next(i for i, line in enumerate(source) if line.lstrip().startswith(f'def {function}('))
        end = next((i for i in range(start + 1, len(source))
                    if source[i].startswith('    def ') or source[i].startswith('def ')), len(source))
        return [i for i in range(start, end) if needle in source[i]]

    @requirements('GL-CON-1', 'GL-STORE-1')
    def test_every_production_podman_create_or_start_is_a_reviewed_and_read_back_launch(self):
        import ast

        self.assertEqual([('ContainerRuntime._launch_reviewed', 'start'),
                          ('ContainerRuntime.create_arguments', 'create')],
                         self.literal_sites('container_runtime.py'))
        self.assertEqual([], self.literal_sites('container_launch.py'), 'the launcher never calls podman itself')
        self.assertEqual([('RunNetworks._ensure_proxy_reviewed', 'start'), ('RunNetworks._proxy_arguments', 'create')],
                         self.literal_sites('run_network.py'))
        self.assertEqual([('planned_create_arguments', 'create')], self.literal_sites('runner_store.py'))
        # Every podman call whose command is not written out at the call: the wrappers and the two create calls.
        self.assertEqual([('ContainerRuntime._launch_reviewed', '_podman', 'arguments'),
                          ('ContainerRuntime._podman', '_call_podman', 'args'),
                          ('MachineHostFiles.read', 'runner', 'args'),
                          ('MachineHostFiles.time_ms', 'runner', 'args'),
                          ('_MachineBoundRunner.__call__', 'runner', 'args'),
                          ('_call_podman', 'runner', 'list(args)')],
                         self.dynamic_sites('container_runtime.py'))
        self.assertEqual([], self.dynamic_sites('container_launch.py'))
        self.assertEqual([('RunNetworks._ensure_proxy_reviewed', '_podman', 'arguments'),
                          ('RunNetworks._podman', 'runner', 'list(args)'), ('RunNetworks._quiet', '_podman', 'args')],
                         self.dynamic_sites('run_network.py'))
        # The child create argv is built only for the reviewed launch (and the unused U6c plan, which runs nothing).
        self.assertEqual([('container_runtime.py', 'ContainerRuntime._launch_reviewed'),
                          ('runner_store.py', 'planned_create_arguments')], self.callers('create_arguments'))
        self.assertEqual([], self.callers('planned_create_arguments'), 'the U6c plan has no production caller')
        self.assertEqual([('container_launch.py', 'TrustedContainerRuntime._launch_reviewed'),
                          ('container_runtime.py', 'ContainerRuntime.launch')], self.callers('_launch_reviewed'))
        self.assertEqual([('container_launch.py', 'TrustedContainerRuntime._effective_mount_refusal'),
                          ('container_runtime.py', 'ContainerRuntime._launch_reviewed')],
                         self.callers('_effective_mount_refusal'))
        trusted_source = self.walk('container_launch.py')
        for method in ('_launch_reviewed', '_effective_mount_refusal'):
            self.assertEqual([f'super().{method}'], [
                ast.unparse(node.func) for node, where in trusted_source
                if where == f'TrustedContainerRuntime.{method}' and isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute) and node.func.attr == method
            ])
        # Inside the reviewed launch: create, then the read-back (refusing returns), then the one start.
        name = 'container_runtime.py'
        [create] = self.lines(name, '_launch_reviewed', 'self._podman(arguments)')
        [readback] = self.lines(name, '_launch_reviewed', 'self._effective_mount_refusal(spec, identity)')
        [start] = self.lines(name, '_launch_reviewed', 'self._podman(["start", identity.name])')
        self.assertLess(create, readback)
        self.assertLess(readback, start)
        source = (self.PACKAGE / name).read_text().splitlines()
        self.assertEqual('if refusal is not None:', source[readback + 1].strip())
        refused = [i for i in range(readback + 2, start) if source[i].strip().startswith('return Refusal(')]
        self.assertTrue(refused, 'a refused read-back returns before the start')
        # The egress proxy: created, read back before start (refused otherwise), then started.
        name = 'run_network.py'
        [create] = self.lines(name, '_ensure_proxy_reviewed', 'created = self._podman(arguments)')
        [readback] = self.lines(name, '_ensure_proxy_reviewed', 'before_start=True')
        [start] = self.lines(name, '_ensure_proxy_reviewed', 'self._podman(["start", container_id])')
        self.assertLess(create, readback)
        self.assertLess(readback, start)


class ProtectedRootsCallerTests(unittest.TestCase):
    """H-N09 fix round 2 (B1): with the host's private scratch unknown, `protected_roots` raises; every caller turns
    that into a plain refusal or reported result, never a crash and never a pass."""
    __why_not_scenario__ = SharedRootLayoutTests.__why_not_scenario__

    plan, setUp, create_fixture = MountPlanTests.plan, SharedRootLayoutTests.setUp, MountPlanTests.create_fixture
    machine, guest, runtime = SharedRootLayoutTests.machine, SharedRootLayoutTests.guest, SharedRootLayoutTests.runtime
    config = SharedRootLayoutTests.config

    @requirements('GL-CON-1', 'GL-CON-10', 'GL-STORE-1')
    def test_every_protected_roots_caller_refuses_plainly_when_the_private_scratch_is_unknown(self):
        from codex_agents import container_runtime as cr, health_containers, health_vm
        runtime, spec, _identity = self.create_fixture()
        plan = container_launch.runner_write_mount_plan(runtime, spec)
        machine = self.machine()
        authority = self.store.root.parent / 'egress'
        authority.mkdir(mode=0o700, exist_ok=True)
        with mock.patch('codex_agents.host_paths.host_scratch_base', return_value=None):
            # container_runtime.ContainerRuntime._machine_refusal (every launch on a machine): refused.
            with mock.patch.object(cr, 'inspect_machine', return_value=self.guest()):
                self.assertEqual('guest_mounts_incomplete', self.runtime(machine_spec=machine)._machine_refusal().reason)
            # health_vm.VmCheck._check (HM-5): reported, never a pass.
            check = health_vm.VmCheck(self.state, spec=lambda: machine, runner=mock.Mock(), runs_live=lambda: False)
            with mock.patch.object(health_vm, 'inspect_machine', return_value=self.guest()):
                [finding] = check._check(machine)
            self.assertEqual(('reported', 'vm_unreadable'), (finding.outcome, finding.reason_code))
            # container_launch.validate_runner_write_plan / egress_paths / networks_for_runtime: a plain ValueError
            # (each caller below turns it into a refusal).
            for label, call in (
                    ('write plan', lambda: container_launch.validate_runner_write_plan(
                        plan, runtime, replace(spec, workspace_writable=True))),
                    ('egress paths', lambda: container_launch.egress_paths(self.runtime())),
                    ('networks', lambda: container_launch.networks_for_runtime(self.runtime(), self.config()))):
                with self.subTest(label), self.assertRaises(ValueError):
                    call()
            # health_containers.ContainerCheck._network_maintenance (HM-1): one reported finding for the project.
            settings = replace(self.config(), workspace_base=str(self.shared))
            sweep = health_containers.ContainerCheck(self.state, settings=lambda: settings)
            def no_engine(args, timeout):
                raise AssertionError('no engine')
            [finding] = sweep._network_maintenance(settings, no_engine, None)
            self.assertEqual(('reported', 'container_check_failed', self.store.project_id),
                             (finding.outcome, finding.reason_code, finding.project_id))
            self.assertIn('could not finish', finding.text)
