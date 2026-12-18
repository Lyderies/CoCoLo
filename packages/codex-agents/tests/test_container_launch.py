"""H-U21C-2 production-entry regressions; containers remain disabled outside this fixture.

These tests intentionally describe the missing launch integration. Network and workload
engines are fake; admission, journal, login store, launcher and runtime are production code.
No test calls ProxyTransport, release_run or validate_effective directly.
"""
from pathlib import Path
import io
import json
import time
import os
import socket
import ssl
import sys
import unittest
import threading
import fcntl
import select
from unittest import mock
from weakref import WeakValueDictionary

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_container_launch_journal import HANDLE
from tests.test_golive_identity import ADMITTED, ContainedCase, FakeListenerProcess
from tests.test_run_network import option_values
from codex_agents import container_launch, host_paths, run_network, login_proxy, egress_proxy
from codex_agents.container_runtime import SubprocessPodman
from codex_agents.adapters.codex import CodexAdapter

REAL_LISTENER_PROCESS = login_proxy.ListenerProcess


def isolate_preparation_registry(test):
    from codex_agents import codex_preparation

    # These fixtures can deliberately leave custody unresolved. Their temp
    # directories are removed at teardown, and Linux can reuse the inodes
    # while the old launcher and preparation still reference each other.
    test.enterContext(mock.patch.object(codex_preparation, '_PREPARATION_OWNERS', WeakValueDictionary()))
    test.enterContext(mock.patch.object(container_launch, '_PREPARATION_TREES', {}))


class ContainedPreparationLaunchTests(unittest.TestCase):
    """Production binder/lane/launcher, real custody and mount checks, fake engine."""
    __why_not_scenario__ = 'Native mounted-object identity through start remains H-G4C-1 on the G2 machine.'

    def setUp(self):
        isolate_preparation_registry(self)
        from tests.test_project_runtime import ProjectRuntimeTests
        from tests.test_container_launch_journal import fake_launcher, write_intent, deadline_ms
        from codex_agents import codex_preparation as prep
        fixture = ProjectRuntimeTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.project = fixture.start()
        base = fake_launcher(self)
        from dataclasses import replace
        configured = Path(self.workspace).parent / 'configured-share'
        configured.mkdir(mode=0o700)
        config = replace(base.config, workspace_base=str(configured))
        runtime = container_launch.runtime_for(self.project.monitor.scope().project_id, None,
            runner=self.podman, host_files=self.host, platform='linux',
            workspace_base=str(Path(self.workspace).parent), state_root=base.runtime.state_root,
            monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        self.launcher = container_launch.ContainerLauncher(runtime, self.journal, config)
        self.addCleanup(self.launcher.close)
        self.enterContext(mock.patch.object(container_launch, 'SETTINGS', self.launcher.config))
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        self.prep = prep
        self.limits = prep.PreparationLimits(1, prep.MAX_PREPARATION_BYTES, prep.MAX_PREPARATION_EXPORT_BYTES)
        self.token = write_intent(self.launcher)
        self.bridge_id = 'brg_' + self.token[4:]
        self.journal.admitted(self.token, self.bridge_id, deadline_ms())
        self.events = []
        call = type(self.podman).__call__
        def observed(engine, args, timeout):
            if args[0] in {'create', 'start', 'rm'}:
                self.events.append(args[0])
            return call(engine, args, timeout)
        self.enterContext(mock.patch.object(type(self.podman), '__call__', observed))

    def bind(self):
        return self.project.bind_preparation(self.limits, authorizer=lambda context: True,
            contained=True, runtime=self.launcher.runtime, launcher=self.launcher)

    def prepare(self):
        from codex_agents import bridge, contained_custody
        lane = self.bind()
        self.enterContext(mock.patch.object(bridge, 'temp_roots', return_value=set()))
        self.enterContext(mock.patch.object(bridge, 'scratch_base', return_value=Path(self.workspace).parent))
        errors = []
        def build(*args, **options):
            self.assertTrue(options['contained'])
            self.assertIs(self.launcher.runtime, options['runtime'])
            workspace = bridge.private_workspace('prepare-', claude=False, project_root=None)
            export = contained_custody.contained_export(workspace, options['runtime'])
            (export / 'source.txt').write_text('approved export')
            return self.prep._Artifact(b'{}', workspace, (1, 'a'*40, 'b'*64),
                'c'*64, ('/fixture-client', 'd'*64), export), None, workspace, False
        def checked_build(*args, **kwargs):
            try:
                return build(*args, **kwargs)
            except Exception as error:
                errors.append(repr(error))
                raise
        with mock.patch.object(self.prep, '_build', side_effect=checked_build):
            handle = lane.submit(self.prep.PreparationContext(b'fixture input'))
            self.until(lambda: lane.snapshot(handle)['state'] in {'ready', 'failed', 'unknown'})
        self.assertEqual([], errors)
        self.assertEqual('ready', lane.snapshot(handle)['state'], lane.snapshot(handle))
        return lane, handle, lane.prepared(handle)

    def until(self, predicate):
        end = time.monotonic() + 5
        while not predicate():
            self.project.run_once()
            self.assertLess(time.monotonic(), end)
            time.sleep(.002)

    def launch(self, prepared):
        return self.launcher.start(self.bridge_id, ('/usr/bin/true',), workspace=prepared.export,
            run_tag='a'*32, deadline_ns=time.monotonic_ns() + 60_000_000_000)

    @requirements('G4C-1')
    def test_production_binding_refuses_while_blocked_or_switch_off(self):
        for blockers, settings in ((('activation blocker',), self.launcher.config), ((), None)):
            with self.subTest(blockers=blockers), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', blockers), \
                    mock.patch.object(container_launch, 'SETTINGS', settings):
                with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
                    self.bind()
                self.assertIsNone(self.project.preparation)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_production_binding_and_launch_use_same_runtime_config_and_only_export(self):
        lane, handle, prepared = self.prepare()
        self.assertIs(self.launcher.runtime, lane._runtime)
        self.assertIs(self.launcher.config, lane._runtime.launch_config)
        self.assertNotEqual(self.launcher.config.workspace_base, lane._runtime.workspace_base)
        self.assertTrue(prepared.export.is_relative_to(self.launcher.config.workspace_base))
        effective = type(self.launcher.runtime)._effective_mount_refusal
        verify = self.prep.verify_contained_mount
        def mounts(runtime, *args):
            self.events.append('effective')
            return effective(runtime, *args)
        def gate(*args, **kwargs):
            self.events.append('verify')
            return verify(*args, **kwargs)
        with mock.patch.object(type(self.launcher.runtime), '_effective_mount_refusal', mounts), \
                mock.patch.object(self.prep, 'verify_contained_mount', side_effect=gate):
            started = self.launch(prepared)
        self.assertLess(self.events.index('create'), self.events.index('effective'))
        self.assertLess(self.events.index('effective'), self.events.index('verify'))
        self.assertLess(self.events.index('verify'), self.events.index('start'))
        arguments = str(self.podman.commands('create'))
        self.assertIn(str(prepared.export), arguments)
        self.assertNotIn(str(prepared.workspace), arguments)
        self.assertIs(self.launcher.runtime, self.launcher.runtime_of(started))
        lane.discard(handle)
        self.until(lambda: lane.snapshot(handle)['state'] == 'cleaned')

    def replace_at_create(self, prepared):
        call = type(self.podman).__call__
        def replaced(engine, args, timeout):
            result = call(engine, args, timeout)
            if args[0] == 'create':
                prepared.export.rename(prepared.export.with_name('original-export'))
                prepared.export.mkdir(mode=0o700)
                (prepared.export / 'replacement').write_text('keep')
            return result
        self.enterContext(mock.patch.object(type(self.podman), '__call__', replaced))

    @requirements('G4C-1')
    def test_production_mismatch_removes_created_child_and_never_starts(self):
        lane, handle, prepared = self.prepare()
        self.replace_at_create(prepared)
        with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
            self.launch(prepared)
        self.assertIn('create', self.events)
        self.assertIn('rm', self.events)
        self.assertNotIn('start', self.events)
        self.assertTrue(prepared.workspace.exists())
        self.assertEqual('gone', self.journal.entry(self.token)['state'])

    @requirements('G4C-1', 'G4C-2')
    def test_production_mismatch_removal_error_keeps_custody_and_prevents_start(self):
        lane, handle, prepared = self.prepare()
        self.replace_at_create(prepared)
        with mock.patch.object(self.launcher.runtime, 'stop', side_effect=OSError('remove unavailable')):
            with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
                self.launch(prepared)
            lane.discard(handle)
            self.until(lambda: lane.snapshot(handle)['state'] == 'unknown')
        self.assertNotIn('start', self.events)
        self.assertTrue(prepared.workspace.exists())
        self.assertIn(self.token, self.launcher._runtimes)
        self.assertEqual(prepared.workspace, lane.workspace_of(handle))

    @requirements('G4C-2')
    def test_production_child_stop_precedes_cleanup_and_failed_stop_is_retryable(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        remove = self.prep._remove
        def cleanup(workspace):
            self.assertIn('rm', self.events)
            self.assertEqual('gone', self.journal.entry(started.token)['state'])
            self.events.append('cleanup')
            return remove(workspace)
        with mock.patch.object(self.prep, '_remove', side_effect=cleanup), \
                mock.patch.object(self.launcher.runtime, 'stop', side_effect=OSError('stop unavailable')):
            lane.discard(handle)
            self.until(lambda: lane.snapshot(handle)['state'] == 'unknown')
            self.assertNotIn('cleanup', self.events)
            self.assertTrue(prepared.workspace.exists())
        with mock.patch.object(self.prep, '_remove', side_effect=cleanup):
            lane.retry_cleanup(handle)
            self.until(lambda: lane.snapshot(handle)['state'] == 'cleaned')
        self.assertFalse(prepared.workspace.exists())
        self.assertLess(self.events.index('rm'), self.events.index('cleanup'))

    @requirements('G4C-1')
    def test_effective_mount_inspection_still_refuses_before_start(self):
        lane, handle, prepared = self.prepare()
        inspect = type(self.podman).inspect_json
        def mismatched(engine, container):
            info = inspect(engine, container)
            info['Mounts'][0]['Source'] = str(prepared.workspace)
            return info
        with mock.patch.object(type(self.podman), 'inspect_json', mismatched):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.launch(prepared)
        self.assertEqual('start_check_failed', caught.exception.reason)
        self.assertIn('rm', self.events)
        self.assertNotIn('start', self.events)

    @requirements('G4C-1')
    def test_unregistered_private_workspace_cannot_be_used_as_child_export(self):
        lane, handle, prepared = self.prepare()
        with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
            self.launcher.start(self.bridge_id, ('/usr/bin/true',), workspace=prepared.workspace,
                run_tag='a'*32, deadline_ns=time.monotonic_ns() + 60_000_000_000)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_preparation_runtime_cannot_override_a_newly_selected_launch_machine(self):
        from tests.test_container_launch_journal import write_intent, deadline_ms
        from codex_agents import container_runtime
        lane, handle, prepared = self.prepare()
        selected = container_runtime.ContainerRuntime(self.launcher.runtime.project_id, machine='cocolo-new',
            runner=self.podman, state_root=self.launcher.runtime.state_root, platform='linux',
            workspace_base=self.launcher.runtime.workspace_base, launch_config=self.launcher.config)
        self.launcher._resolve = lambda: None
        with mock.patch.object(self.launcher, 'current_runtime', return_value=selected):
            token = write_intent(self.launcher, run_handle='hrn_'+'e'*48)
            self.bridge_id = 'brg_' + token[4:]
            self.journal.admitted(token, self.bridge_id, deadline_ms())
            with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
                self.launch(prepared)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-2')
    def test_shutdown_stops_every_associated_child_before_cleanup(self):
        from tests.test_container_launch_journal import write_intent, deadline_ms
        lane, handle, prepared = self.prepare()
        started = [self.launch(prepared)]
        other = write_intent(self.launcher, run_handle='hrn_'+'e'*48)
        self.bridge_id = 'brg_' + other[4:]
        self.journal.admitted(other, self.bridge_id, deadline_ms())
        started.append(self.launch(prepared))
        remove = self.prep._remove
        def cleanup(workspace):
            self.assertEqual(2, len(self.podman.commands('rm')))
            self.assertTrue(all(self.journal.entry(child.token)['state'] == 'gone' for child in started))
            return remove(workspace)
        with mock.patch.object(self.prep, '_remove', side_effect=cleanup):
            self.project.request_close()
            end = time.monotonic() + 5
            while not self.project.threads_stopped():
                self.assertLess(time.monotonic(), end)
                time.sleep(.002)
        self.assertEqual('cleaned', lane.snapshot(handle)['state'])
        self.assertFalse(prepared.workspace.exists())

    @requirements('G4C-2')
    def test_discard_waits_for_inflight_create_then_stops_child_before_cleanup(self):
        lane, handle, prepared = self.prepare()
        created, proceed = threading.Event(), threading.Event()
        self.addCleanup(proceed.set)
        call = type(self.podman).__call__
        launched, errors = [], []
        def blocked(engine, args, timeout):
            result = call(engine, args, timeout)
            if args[0] == 'create':
                created.set()
                if not proceed.wait(5):
                    raise TimeoutError('fixture create barrier')
            return result
        def launch():
            try:
                launched.append(self.launch(prepared))
            except BaseException as error:
                errors.append(error)
        remove = self.prep._remove
        def cleanup(workspace):
            self.assertIn('rm', self.events)
            return remove(workspace)
        with mock.patch.object(type(self.podman), '__call__', blocked), \
                mock.patch.object(self.prep, '_remove', side_effect=cleanup) as removed:
            thread = threading.Thread(target=launch)
            thread.start()
            try:
                self.assertTrue(created.wait(5))
                lane.discard(handle)
                self.assertEqual('cleanup', lane.snapshot(handle)['state'])
                self.assertFalse(removed.called)
                self.assertTrue(prepared.workspace.exists())
            finally:
                proceed.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual([], errors)
            self.assertEqual(1, len(launched))
            self.until(lambda: lane.snapshot(handle)['state'] == 'cleaned')
        self.assertFalse(prepared.workspace.exists())

    @requirements('G4C-2')
    def test_recorded_child_death_allows_cleanup_after_production_journal_pruning(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        self.assertTrue(self.launcher.stop(started, now=True))
        self.journal.settled(started.token, 'released')
        self.journal.remove(started.token)  # RunDriver's releasing -> retiring order
        self.assertIsNone(self.journal.entry(started.token))
        lane.discard(handle)
        self.until(lambda: lane.snapshot(handle)['state'] in {'cleaned', 'unknown'})
        self.assertEqual('cleaned', lane.snapshot(handle)['state'])
        self.assertFalse(prepared.workspace.exists())
        self.assertEqual(1, len(self.podman.commands('rm')))

    @requirements('G4C-2')
    def test_missing_journal_without_child_death_proof_retains_custody(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        self.journal.remove(started.token)
        lane.discard(handle)
        self.until(lambda: lane.snapshot(handle)['state'] in {'cleaned', 'unknown'})
        self.assertEqual('unknown', lane.snapshot(handle)['state'])
        self.assertTrue(prepared.workspace.exists())
        self.assertTrue(prepared.export.exists())
        self.assertEqual([], self.podman.commands('rm'))

    def unbound_launcher(self):
        runtime = container_launch.runtime_for(self.project.monitor.scope().project_id, None,
            runner=self.podman, host_files=self.host, platform='linux',
            workspace_base=self.launcher.runtime.workspace_base, state_root=self.launcher.runtime.state_root,
            monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        owner = container_launch.ContainerLauncher(runtime, self.journal, self.launcher.config)
        self.addCleanup(owner.close)
        return owner

    @requirements('G4C-1')
    def test_registration_is_exclusive_even_after_owner_removes_its_row(self):
        lane, handle, prepared = self.prepare()
        other = self.unbound_launcher()
        container_launch.bind_preparation_launcher(other, other.runtime)
        for removed in (False, True):
            if removed:
                self.assertTrue(self.launcher.stop_preparation(prepared.workspace))
            with self.subTest(removed=removed), self.assertRaises(self.prep.PreparationError):
                other.register_preparation(prepared, other.runtime)
            self.assertFalse(other.stop_preparation(prepared.workspace))

    @requirements('G4C-1')
    def test_removed_preparation_cannot_be_registered_again_by_its_owner(self):
        lane, handle, prepared = self.prepare()
        self.assertTrue(self.launcher.stop_preparation(prepared.workspace))
        with self.assertRaises(self.prep.PreparationError):
            self.launcher.register_preparation(prepared, lane._runtime)

    @requirements('G4C-1')
    def test_unbound_classification_uses_actual_runtime_and_resolves_it_once(self):
        lane, handle, prepared = self.prepare()
        other = self.unbound_launcher()
        # Construction root is deliberately different from the runtime used to launch.
        other.runtime.launch_config = container_launch.ContainerLaunchConfig('image', 'profile',
            workspace_base=str(prepared.workspace.parent / 'elsewhere'))
        with mock.patch.object(other, 'current_runtime', return_value=self.launcher.runtime) as resolve:
            with self.assertRaises(self.prep.PreparationError):
                other.start(self.bridge_id, ('/usr/bin/true',), workspace=prepared.export.parent / 'unregistered',
                    run_tag='a'*32, deadline_ns=time.monotonic_ns()+60_000_000_000)
        self.assertEqual(1, resolve.call_count)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_overlapping_tree_claims_are_rejected_in_both_directions(self):
        from dataclasses import replace
        lane, handle, prepared = self.prepare()
        for root in (prepared.workspace / 'nested', prepared.workspace.parent):
            root.mkdir(exist_ok=True)
            export = root / 'distinct-export'
            export.mkdir(exist_ok=True)
            candidate = replace(prepared, workspace=root, export=export)
            with self.subTest(root=root), self.assertRaisesRegex(self.prep.PreparationError,
                    'preparation_not_authorized'):
                self.launcher.register_preparation(candidate, lane._runtime)

    @requirements('G4C-1', 'G4C-2')
    def test_cleanup_equivalent_workspace_string_still_stops_live_child(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        with mock.patch.object(self.launcher.runtime, 'stop', side_effect=OSError('still alive')):
            self.assertFalse(self.launcher.stop_preparation(str(prepared.workspace) + '/.'))
        self.assertTrue(prepared.workspace.exists())
        self.assertTrue(self.launcher.stop_preparation(str(prepared.workspace)))
        self.assertEqual('gone', self.journal.entry(started.token)['state'])

    @requirements('G4C-1')
    def test_alias_identity_cannot_bypass_foreign_custody(self):
        lane, handle, prepared = self.prepare()
        other = self.unbound_launcher()
        alias = Path(self.workspace).parent / 'case-alias'
        alias.mkdir()
        from codex_agents import container_runtime as cr
        identity = cr._identity
        def alias_identity(path):
            return identity(str(prepared.export) if os.fspath(path) == str(alias) else path)
        with mock.patch.object(cr, '_identity', side_effect=alias_identity):
            with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
                other.start(self.bridge_id, ('/usr/bin/true',), workspace=alias,
                    run_tag='a'*32, deadline_ns=time.monotonic_ns()+60_000_000_000)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_darwin_case_alias_keeps_foreign_owner(self):
        lane, handle, prepared = self.prepare()
        alias = str(prepared.export).upper()
        if not Path(alias).exists():
            self.skipTest('case-sensitive filesystem; inode-alias witness runs separately')
        self.assertTrue(os.path.samefile(alias, prepared.export))
        other = self.unbound_launcher()
        with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
            other.start(self.bridge_id, ('/usr/bin/true',), workspace=alias,
                run_tag='a'*32, deadline_ns=time.monotonic_ns()+60_000_000_000)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-2')
    def test_precreate_argument_failure_does_not_establish_generation(self):
        lane, handle, prepared = self.prepare()
        with mock.patch.object(self.launcher.runtime, 'create_arguments', side_effect=ValueError('changed')):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.launch(prepared)
        self.assertFalse(caught.exception.may_exist)
        self.assertNotIn(self.token, self.launcher._generations)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-2')
    def test_late_stop_after_recorded_keeps_full_metadata_on_failed_delivery(self):
        lane, handle, prepared = self.prepare()
        recorded = self.journal.started
        def late(*args):
            recorded(*args)
            partial = container_launch.StartedContainer(self.token,
                self.journal.entry(self.token)['container_name'], '', '')
            self.launcher._stop_record(partial, 'run_ended', None)
            raise OSError('journal delivery failed')
        with mock.patch.object(self.journal, 'started', side_effect=late), \
                mock.patch.object(self.launcher.runtime, 'stop', return_value=container_launch.StopResult(
                    'stop_failed', 'uncertain removal')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.launch(prepared)
        record = self.launcher._stops[self.token]
        entry = self.journal.entry(self.token)
        self.assertEqual(entry['container_id'], record.started.container_id)
        self.assertEqual(entry['cgroup_path'], record.started.cgroup_path)
        self.assertTrue(record.started.cgroup_path)
        with mock.patch.object(self.launcher.runtime, 'stop', return_value=container_launch.StopResult(
                'stop_failed', 'uncertain removal')) as stop:
            self.assertFalse(self.launcher.stop(record.started, now=True))
        self.assertEqual(entry['cgroup_path'], stop.call_args.kwargs['cgroup_path'])

    @requirements('G4C-1', 'G4C-2')
    def test_switch_off_while_waiting_for_creation_lock_refuses_before_create(self):
        lane, handle, prepared = self.prepare()
        checked = threading.Event()
        errors = []
        original = self.prep.require_contained_owner
        guards = []
        def guard(*args):
            result = original(*args)
            guards.append(True)
            if len(guards) == 2:
                checked.set()
            return result
        def launch():
            try:
                self.launch(prepared)
            except BaseException as error:
                errors.append(error)
        # Observe the run lock through a stop paused in its primitive, then launch
        # the same run. The new guard must run after that lock becomes available.
        child = container_launch.StartedContainer(self.token,
            self.journal.entry(self.token)['container_name'], '', '')
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise TimeoutError('stop barrier')
            return container_launch.StopResult('stop_failed', 'not removed')
        stop_errors = []
        def stopping():
            try:
                self.launcher.stop(child, now=True)
            except BaseException as error:
                stop_errors.append(error)
        with mock.patch.object(self.launcher.runtime, 'stop', side_effect=blocked), \
                mock.patch.object(self.prep, 'require_contained_owner', side_effect=guard), \
                mock.patch.object(self.journal, 'stopping'), mock.patch.object(self.journal, 'stopped'):
            stop_thread = threading.Thread(target=stopping)
            thread = threading.Thread(target=launch)
            stop_thread.start()
            self.assertTrue(entered.wait(3))
            thread.start()
            try:
                self.assertTrue(checked.wait(3))
                container_launch.SETTINGS = None
            finally:
                release.set()
                thread.join(10)
                stop_thread.join(10)
                container_launch.SETTINGS = self.launcher.config
        self.assertFalse(thread.is_alive())
        self.assertFalse(stop_thread.is_alive())
        self.assertEqual([], stop_errors)
        self.assertEqual(1, len(errors))
        self.assertIsInstance(errors[0], self.prep.PreparationError)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-2')
    def test_slow_stop_does_not_block_unrelated_run(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        from tests.test_container_launch_journal import write_intent
        other_token = write_intent(self.launcher)
        unrelated = container_launch.StartedContainer(other_token,
            self.journal.entry(other_token)['container_name'], '', '')
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        errors = []
        primitives = []
        def primitive(name, **kwargs):
            primitives.append(name)
            if name == started.name:
                entered.set()
                if not release.wait(10):
                    raise TimeoutError('stop barrier')
            return container_launch.StopResult('stop_failed', 'held')
        def stop(child):
            try:
                self.launcher.stop(child, now=True)
            except BaseException as error:
                errors.append(error)
            finally:
                if child is unrelated:
                    finished.set()
        with mock.patch.object(self.launcher.runtime, 'stop', side_effect=primitive):
            first = threading.Thread(target=stop, args=(started,))
            second = threading.Thread(target=stop, args=(unrelated,))
            first.start()
            self.assertTrue(entered.wait(3))
            second.start()
            try:
                self.assertTrue(finished.wait(5), 'unrelated stop waited on launcher-wide lock')
                self.assertIn(unrelated.name, primitives)
            finally:
                release.set()
                first.join(10)
                second.join(10)
        self.assertEqual([], errors)

    @requirements('G4C-2')
    def test_contested_run_stop_has_bounded_wait_and_retains_retry(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        entered, release = threading.Event(), threading.Event()
        errors, answers = [], []
        primitive = self.launcher.runtime.stop
        def blocked(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise TimeoutError('stop barrier')
            return primitive(*args, **kwargs)
        def first_stop():
            try:
                answers.append(self.launcher.stop(started, now=True))
            except BaseException as error:
                errors.append(error)
        with mock.patch.object(self.launcher.runtime, 'stop', side_effect=blocked), \
                mock.patch.object(container_launch, 'RUN_LOCK_WAIT_SECONDS', .05, create=True):
            thread = threading.Thread(target=first_stop)
            thread.start()
            try:
                self.assertTrue(entered.wait(3))
                began = time.monotonic()
                self.assertFalse(self.launcher.stop(started, now=True))
                self.assertLess(time.monotonic() - began, 5)
                self.assertIsNotNone(self.launcher._stops[started.token].retry_at)
            finally:
                release.set()
                thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual([], errors)
        self.assertEqual([True], answers)

    @requirements('G4C-2')
    def test_stop_listener_runs_outside_creation_and_record_locks(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        completed, errors = threading.Event(), []
        observed, answers = [], []
        def listener():
            def same_run_stop():
                try:
                    answers.append(self.launcher.stop(started, now=True))
                except BaseException as error:
                    errors.append(error)
                finally:
                    completed.set()
            thread = threading.Thread(target=same_run_stop)
            thread.start()
            observed.append(completed.wait(5))
            thread.join(10)
        with mock.patch.object(container_launch, 'RUN_LOCK_WAIT_SECONDS', .05):
            self.assertTrue(self.launcher.stop(started, now=True, on_gone=listener))
        self.assertTrue(completed.wait(10))
        self.assertEqual([True], observed, 'listener called under creation/record lock')
        self.assertEqual([True], answers, 'nested stop must acquire the locks and succeed')
        self.assertEqual([], errors)

    @requirements('G4C-1', 'G4C-2')
    def test_changed_workspace_spelling_refuses_cleanup_with_live_child(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        old = prepared.workspace
        moved = old.with_name(old.name + '-moved')
        old.rename(moved)
        unrelated = old.with_name(old.name + '-unrelated')
        unrelated.mkdir()
        old.symlink_to(unrelated, target_is_directory=True)
        try:
            self.assertFalse(self.launcher.stop_preparation(old))
            self.assertIn(started.name, self.podman.containers)
            self.assertTrue(self.launcher._preparations)
        finally:
            old.unlink()
            moved.rename(old)

    @requirements('G4C-1', 'G4C-2')
    def test_case_alias_of_swapped_workspace_refuses_live_child_cleanup(self):
        from codex_agents import container_runtime
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        old = prepared.workspace
        alias = str(old).swapcase()
        canonical, lstat = container_runtime._canonical, os.lstat
        # Model a case-insensitive volume without depending on the host's volume.
        def folded(path):
            return str(old) if os.fspath(path) == alias else path
        with mock.patch.object(container_runtime, '_canonical', side_effect=lambda p: canonical(folded(p))), \
                mock.patch.object(os, 'lstat', side_effect=lambda p, *a, **kw: lstat(folded(p), *a, **kw)):
            registered = next(iter(self.launcher._preparations.values()))['workspace']
            self.assertTrue(registered.same(container_launch._Tree.at(alias)))
            moved = old.with_name(old.name + '-moved')
            unrelated = old.with_name(old.name + '-unrelated')
            old.rename(moved)
            unrelated.mkdir()
            old.symlink_to(unrelated, target_is_directory=True)
            try:
                self.assertFalse(self.launcher.stop_preparation(alias))
                self.assertIn(started.name, self.podman.containers)
                self.assertTrue(self.launcher._preparations)
            finally:
                old.unlink()
                moved.rename(old)

    @requirements('G4C-2')
    def test_runtime_construction_runs_outside_map_lock_and_is_cached(self):
        self.launcher._resolve = lambda: 'cocolo'
        constructor = container_launch.TrustedContainerRuntime
        def construct(*args, **kwargs):
            self.assertFalse(self.launcher._stops_lock._is_owned(),
                             'runtime constructor resolves the home directory')
            return constructor(*args, **kwargs)
        with mock.patch.object(container_launch, 'TrustedContainerRuntime', side_effect=construct) as built:
            runtime = self.launcher.runtime_on('cocolo')
            self.assertIs(runtime, self.launcher.runtime_on('cocolo'))
        built.assert_called_once()
        self.assertIs(self.launcher, runtime._custody_launcher)

    @requirements('G4C-2')
    def test_malformed_inspection_cgroup_runs_real_cleanup(self):
        lane, handle, prepared = self.prepare()
        inspect = self.podman.inspect_json
        def malformed(container):
            info = inspect(container)
            info['State']['CgroupPath'] = ['bad-cgroup']
            return info
        with mock.patch.object(self.podman, 'inspect_json', side_effect=malformed), \
                mock.patch.object(self.launcher.runtime, '_effective_mount_refusal', return_value=None), \
                mock.patch.object(self.prep, 'verify_contained_mount'):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.launch(prepared)
        self.assertEqual('start_check_failed', caught.exception.reason)
        self.assertEqual({}, self.podman.containers)
        self.assertTrue(self.podman.commands('stop'))
        self.assertTrue(self.podman.commands('rm'))

    @requirements('G4C-2')
    def test_partial_inspection_preserves_created_identity(self):
        self.inspection_preserves_identity(None)

    @requirements('G4C-2')
    def test_conflicting_inspection_preserves_created_identity(self):
        self.inspection_preserves_identity('conflicting-container')

    def inspection_preserves_identity(self, identity):
        lane, handle, prepared = self.prepare()
        inspect = self.podman.inspect_json
        def malformed(container):
            info = inspect(container)
            if identity is None:
                info.pop('Id', None)
            else:
                info['Id'] = identity
            return info
        checks = self.launcher.runtime._start_checks
        def checked(*args):
            generation = self.launcher._generations[self.token]
            self.assertEqual(generation.container_id,
                self.launcher._generation_metadata[self.token].container_id)
            return checks(*args)
        with mock.patch.object(self.launcher.runtime, '_start_checks', side_effect=checked), \
                mock.patch.object(self.podman, 'inspect_json', side_effect=malformed), \
                mock.patch.object(self.launcher.runtime, '_effective_mount_refusal', return_value=None), \
                mock.patch.object(self.prep, 'verify_contained_mount'), \
                mock.patch.object(self.launcher.runtime, 'stop', return_value=container_launch.StopResult(
                    'stop_failed', 'held')):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.launch(prepared)
        self.assertEqual('start_check_failed', caught.exception.reason)
        generation = self.launcher._generations[self.token]
        partial = container_launch.StartedContainer(self.token, generation.name, '', '')
        record = self.launcher._stop_record(partial, 'run_ended', None)
        self.assertTrue(generation.container_id)
        self.assertEqual(generation.container_id, record.started.container_id)

    @requirements('G4C-2')
    def test_launch_lock_timeout_queues_first_stop_and_retry_runs_primitive(self):
        lane, handle, prepared = self.prepare()
        entered, release = threading.Event(), threading.Event()
        errors, launched = [], []
        create = self.launcher.runtime.create_arguments
        def blocked(*args):
            entered.set()
            if not release.wait(10):
                raise TimeoutError('launch barrier')
            return create(*args)
        def launching():
            try:
                launched.append(self.launch(prepared))
            except BaseException as error:
                errors.append(error)
        partial = container_launch.StartedContainer(self.token,
            self.journal.entry(self.token)['container_name'], '', '')
        with mock.patch.object(self.launcher.runtime, 'create_arguments', side_effect=blocked), \
                mock.patch.object(container_launch, 'RUN_LOCK_WAIT_SECONDS', .05):
            thread = threading.Thread(target=launching)
            thread.start()
            try:
                self.assertTrue(entered.wait(5))
                self.assertNotIn(self.token, self.launcher._stops)
                self.assertFalse(self.launcher.stop(partial, now=True))
            finally:
                release.set()
                thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual([], errors)
        with mock.patch.object(self.launcher.runtime, 'stop', wraps=self.launcher.runtime.stop) as stop:
            self.assertEqual(1, self.launcher.retry_stops())
        stop.assert_called_once()
        self.assertNotIn(launched[0].name, self.podman.containers)

    @requirements('G4C-2')
    def test_record_lock_timeout_queues_retry_and_launch_cleanup_is_bounded(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        record = self.launcher._stop_record(started, 'run_ended', None)
        # A deterministic lock double refuses every bounded acquisition. An
        # unbounded context-manager acquisition is itself the regression.
        class Busy:
            def acquire(self, *, timeout):
                self.timeout = timeout
                return False
            def __enter__(self):
                raise AssertionError('unbounded record wait')
            def __exit__(self, *args):
                pass
        record.lock = Busy()
        self.assertFalse(self.launcher.stop(started, now=True))
        self.assertIsNotNone(record.retry_at)
        self.assertFalse(self.launcher._record_stop(self.token, 'launch_refused', False, 'held'))

    @requirements('G4C-2')
    def test_retirement_prunes_operation_maps_without_repeating_stop(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        self.assertTrue(self.launcher.stop(started, now=True))
        for mapping in (self.launcher._run_locks, self.launcher._create_attempts,
                        self.launcher._generation_metadata):
            self.assertNotIn(started.token, mapping)
        with mock.patch.object(self.launcher.runtime, 'stop') as primitive:
            self.assertTrue(self.launcher.stop(started, now=True))
        primitive.assert_not_called()
        lane.discard(handle)
        self.until(lambda: lane.snapshot(handle)['state'] == 'cleaned')

    @requirements('G4C-2')
    def test_primitive_recording_never_waits_without_deadline(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        record = self.launcher._stop_record(started, 'run_ended', None)
        class Busy:
            def acquire(self, *, timeout):
                return False
            def __enter__(self):
                raise AssertionError('unbounded record wait')
            def __exit__(self, *args):
                pass
        record.lock = Busy()
        self.assertFalse(self.launcher._record_stop(self.token, 'launch_refused', False, 'held'))
        self.assertIsNotNone(record.retry_at)

    @requirements('G4C-1')
    def test_preparation_identity_inspection_runs_outside_registry_lock(self):
        identity = container_launch._Tree.at
        def inspected(source):
            self.assertFalse(self.prep._PREPARATION_OWNERS_LOCK._is_owned())
            self.assertFalse(self.launcher._stops_lock._is_owned())
            return identity(source)
        with mock.patch.object(container_launch._Tree, 'at', side_effect=inspected):
            lane, handle, prepared = self.prepare()
            self.launch(prepared)

    @requirements('G4C-2')
    def test_overlapping_shared_runtime_cleanup_keeps_each_budget(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        from dataclasses import replace
        other = replace(started, token='lrn_' + 'e'*48, name='other-cleanup')
        first_entered, second_entered, first_done = (threading.Event() for _ in range(3))
        values, errors, answers = {}, [], []
        runtime = self.launcher.runtime
        def budget():
            state = getattr(runtime, '_custody_context', runtime)
            return getattr(state, 'deadline', getattr(runtime, '_custody_deadline', None))
        def recover(name):
            values[name] = budget()
            if name == started.name:
                first_entered.set()
                self.assertTrue(second_entered.wait(5))
            else:
                second_entered.set()
                self.assertTrue(first_done.wait(5))
                self.assertEqual(values[name], budget())
            return ()
        def cleanup(child):
            try:
                answers.append(self.launcher.complete_custody(child))
            except BaseException as error:
                errors.append(error)
            finally:
                if child is started:
                    first_done.set()
        with mock.patch.object(self.journal, 'custody_closed', return_value=True), \
                mock.patch.object(self.launcher, '_release_network', return_value=True), \
                mock.patch.object(runtime, 'recover_login', side_effect=recover), \
                mock.patch.object(runtime, 'finish_login_lease', return_value=True):
            first = threading.Thread(target=cleanup, args=(started,))
            second = threading.Thread(target=cleanup, args=(other,))
            first.start()
            self.assertTrue(first_entered.wait(5))
            second.start()
            first.join(10)
            second.join(10)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual([], errors)
        self.assertEqual([True, True], answers)
        self.assertTrue(all(value is not None for value in values.values()))

    @requirements('G4C-1')
    def test_unresolved_namespace_refuses_before_create(self):
        other = self.unbound_launcher()
        with mock.patch('codex_agents.container_runtime.contained_share_root', side_effect=ValueError('unknown')):
            with self.assertRaises(self.prep.PreparationError):
                other.start(self.bridge_id, ('/usr/bin/true',), workspace=self.workspace,
                    run_tag='a'*32, deadline_ns=time.monotonic_ns()+60_000_000_000)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_workspace_fspath_is_the_authorized_and_mounted_source(self):
        lane, handle, prepared = self.prepare()
        ordinary = Path(self.workspace)
        other = self.unbound_launcher()
        class SplitPath:
            def __fspath__(self):
                return str(ordinary)
            def __str__(self):
                return str(prepared.export)
        other.start(self.bridge_id, ('/usr/bin/true',), workspace=SplitPath(),
            run_tag='a'*32, deadline_ns=time.monotonic_ns()+60_000_000_000)
        [create] = self.podman.commands('create')
        self.assertIn('--volume=' + os.path.realpath(ordinary) + ':/workspace:ro', create)

    @requirements('G4C-2')
    def test_queued_stop_receives_full_started_metadata(self):
        lane, handle, prepared = self.prepare()
        check = self.journal.check_intent
        def queued(*args):
            check(*args)
            partial = container_launch.StartedContainer(self.token,
                self.journal.entry(self.token)['container_name'], '', '')
            self.launcher._stop_record(partial, 'run_ended', None)
        with mock.patch.object(self.journal, 'check_intent', side_effect=queued):
            started = self.launch(prepared)
        self.assertEqual(started, self.launcher._stops[self.token].started)

    @requirements('G4C-2')
    def test_primitive_death_does_not_skip_composite_stop_and_cleanup(self):
        lane, handle, prepared = self.prepare()
        self.journal.runner_custody(self.token)
        started = self.launch(prepared)
        self.launcher._record_stop(self.token, 'launch_refused', True, 'primitive gone')
        with mock.patch.object(self.journal, 'custody_closed', return_value=False), \
                mock.patch.object(self.launcher, 'complete_custody', return_value=False) as cleanup:
            self.assertFalse(self.launcher.stop(started, now=True))
            self.assertFalse(self.launcher._stops[self.token].gone)
        with mock.patch.object(self.launcher, 'complete_custody', return_value=True) as cleanup:
            self.assertTrue(self.launcher.stop(started, now=True))
            cleanup.assert_called()

    @requirements('G4C-1')
    def test_noncanonical_symlink_dotdot_cannot_select_another_mount(self):
        lane, handle, prepared = self.prepare()
        other = prepared.export.parent / 'other'
        other.mkdir()
        (other / 'export').mkdir()
        (prepared.export / 'jump').symlink_to(other / 'export', target_is_directory=True)
        alternate = str(prepared.export) + '/jump/..'
        self.assertEqual(str(prepared.export), os.path.abspath(alternate))
        self.assertNotEqual(str(prepared.export), os.path.realpath(alternate))
        with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
            self.launcher.start(self.bridge_id, ('/usr/bin/true',), workspace=alternate,
                run_tag='a'*32, deadline_ns=time.monotonic_ns()+60_000_000_000)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_unbound_launcher_refuses_export_even_when_runner_is_on(self):
        lane, handle, prepared = self.prepare()
        other = self.unbound_launcher()
        with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
            other.start(self.bridge_id, ('/usr/bin/true',), workspace=prepared.export,
                run_tag='a'*32, deadline_ns=time.monotonic_ns()+60_000_000_000)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_contained_lane_requires_bound_owner_and_runner_on(self):
        lane, handle, prepared = self.prepare()
        for owner, off in ((None, False), (self.launcher, True)):
            with self.subTest(owner=owner is not None, off=off), \
                    mock.patch.object(container_launch, 'SETTINGS', None if off else self.launcher.config):
                with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
                    unexpected = self.prep.CodexPreparationLane(lane._scope, lane._pool, self.limits,
                        contained=True, runtime=lane._runtime, launch_owner=owner)
                    unexpected.request_close()

    @requirements('G4C-1')
    def test_registration_and_bound_and_unbound_start_refuse_runner_off(self):
        lane, handle, prepared = self.prepare()
        other = self.unbound_launcher()
        with mock.patch.object(container_launch, 'SETTINGS', None):
            with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
                self.launcher.register_preparation(prepared, lane._runtime)
            for owner in (self.launcher, other):
                with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
                    owner.start(self.bridge_id, ('/usr/bin/true',), workspace=prepared.export,
                        run_tag='a'*32, deadline_ns=time.monotonic_ns()+60_000_000_000)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_runner_switched_off_after_create_never_reaches_engine_start(self):
        lane, handle, prepared = self.prepare()
        call = type(self.podman).__call__
        def switch_off(engine, args, timeout):
            result = call(engine, args, timeout)
            if args[0] == 'create':
                container_launch.SETTINGS = None
            return result
        try:
            with mock.patch.object(type(self.podman), '__call__', switch_off):
                with self.assertRaisesRegex(self.prep.PreparationError, 'preparation_not_authorized'):
                    self.launch(prepared)
        finally:
            container_launch.SETTINGS = self.launcher.config
        self.assertNotIn('start', self.events)
        self.assertIn('rm', self.events)

    @requirements('G4C-2')
    def test_ownerless_contained_cleanup_retains_trees(self):
        lane, handle, prepared = self.prepare()
        lane._launch_owner = None  # lost association must fail closed even for existing lanes
        lane.discard(handle)
        self.until(lambda: lane.snapshot(handle)['state'] in {'unknown', 'cleaned'})
        self.assertEqual('unknown', lane.snapshot(handle)['state'])
        self.assertTrue(prepared.export.exists())
        lane._launch_owner = self.launcher
        lane.retry_cleanup(handle)
        self.until(lambda: lane.snapshot(handle)['state'] == 'cleaned')

    @requirements('G4C-2')
    def test_cleanup_owner_exception_keeps_slot_alive_for_retry(self):
        lane, handle, prepared = self.prepare()
        with mock.patch.object(self.launcher, 'stop_preparation', side_effect=OSError('journal unavailable')):
            lane.discard(handle)
            self.until(lambda: lane.snapshot(handle)['state'] == 'unknown')
        self.assertTrue(lane._slots[0].thread.is_alive())
        lane.retry_cleanup(handle)
        self.until(lambda: lane.snapshot(handle)['state'] == 'cleaned')

    @requirements('G4C-2')
    def test_refused_child_death_survives_journal_pruning(self):
        lane, handle, prepared = self.prepare()
        with mock.patch.object(self.prep.contained_custody, 'check_contained_export', side_effect=ValueError('changed')):
            with self.assertRaises(self.prep.PreparationError):
                self.launch(prepared)
        self.journal.settled(self.token, 'released')
        self.journal.remove(self.token)
        lane.discard(handle)
        self.until(lambda: lane.snapshot(handle)['state'] in {'cleaned', 'unknown'})
        self.assertEqual('cleaned', lane.snapshot(handle)['state'])

    @requirements('G4C-2')
    def test_identity_failure_during_worker_handoff_withdraws_and_cleans(self):
        lane, handle, prepared = self.prepare()
        job = lane._jobs[handle]
        lane._pool.withdraw_prepared(prepared.worker)
        job.artifact = self.prep._Artifact(b'{}', prepared.workspace, prepared.export_info,
            prepared.inputs_digest, prepared.client_identity, prepared.export)
        job.prepared = job.prepared_snapshot = None
        job.state = 'exported'
        with mock.patch.object(self.prep.contained_custody, 'check_contained_export', side_effect=ValueError('changed')):
            lane.drive()
        self.until(lambda: lane.snapshot(handle)['state'] in {'cleaned', 'unknown'})
        self.assertEqual('cleaned', lane.snapshot(handle)['state'])
        self.assertEqual({}, lane._pool._jobs)

    @requirements('G4C-2')
    def test_independent_stop_waits_between_intent_check_and_create(self):
        self.stop_during_create('stop')

    @requirements('G4C-2')
    def test_requested_stop_waits_between_intent_check_and_create(self):
        self.stop_during_create('request')

    @requirements('G4C-2')
    def test_retry_stop_waits_between_intent_check_and_create(self):
        self.stop_during_create('retry')

    def stop_during_create(self, route):
        lane, handle, prepared = self.prepare()
        checked, release, stopping, attempted = (threading.Event() for _ in range(4))
        self.addCleanup(release.set)
        original = self.journal.check_intent
        def check(*args):
            result = original(*args)
            checked.set()
            if not release.wait(5):
                raise TimeoutError('intent barrier')
            return result
        results, errors = [], []
        def launch():
            try:
                results.append(self.launch(prepared))
            except BaseException as error:
                errors.append(error)
        entry = self.journal.entry(self.token)
        child = container_launch.StartedContainer(self.token, entry['container_name'], '', '')
        primitive = self.launcher.runtime.stop
        def observed(*args, **kwargs):
            attempted.set()
            return primitive(*args, **kwargs)
        def stop():
            try:
                stopping.set()
                if route == 'request':
                    self.launcher.request_stop(child, 'run_ended').result(5)
                elif route == 'retry':
                    record = self.launcher._stop_record(child, 'run_ended', None)
                    record.retry_at = self.launcher._clock()
                    self.launcher.retry_stops()
                else:
                    self.launcher.stop(child, now=True)
            except BaseException as error:
                errors.append(error)
        with mock.patch.object(self.journal, 'check_intent', side_effect=check), \
                mock.patch.object(self.launcher.runtime, 'stop', side_effect=observed):
            launch_thread = threading.Thread(target=launch)
            stop_thread = threading.Thread(target=stop)
            launch_thread.start()
            self.assertTrue(checked.wait(5))
            stop_thread.start()
            self.assertTrue(stopping.wait(5))
            try:
                self.assertFalse(attempted.wait(.1), 'stop sampled absence before create finished')
            finally:
                release.set()
                launch_thread.join(5)
                stop_thread.join(5)
        self.assertFalse(launch_thread.is_alive())
        self.assertFalse(stop_thread.is_alive())
        self.assertEqual([], errors)
        self.assertEqual(1, len(results))
        self.assertLess(self.events.index('start'), self.events.index('rm'))
        self.journal.settled(self.token, 'released')
        self.journal.remove(self.token)
        lane.discard(handle)
        self.until(lambda: lane.snapshot(handle)['state'] == 'cleaned')

    @requirements('G4C-1')
    def test_runner_off_while_waiting_for_preparation_lock_refuses_before_create(self):
        from codex_agents import runner
        lane, handle, prepared = self.prepare()
        checked = threading.Event()
        row = self.launcher._preparations[str(prepared.export)]
        real = runner.runner_refused
        def observed():
            refused = real()
            checked.set()
            return refused
        errors = []
        def launch():
            try:
                self.launch(prepared)
            except BaseException as error:
                errors.append(error)
        with mock.patch.object(runner, 'runner_refused', side_effect=observed):
            with row['lock']:
                thread = threading.Thread(target=launch)
                thread.start()
                self.assertTrue(checked.wait(5))
                container_launch.SETTINGS = None
            thread.join(5)
        container_launch.SETTINGS = self.launcher.config
        self.assertFalse(thread.is_alive())
        self.assertEqual(1, len(errors))
        self.assertIsInstance(errors[0], self.prep.PreparationError)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4C-1')
    def test_runner_off_after_verification_refuses_at_engine_start_boundary(self):
        lane, handle, prepared = self.prepare()
        original = self.prep.verify_contained_mount
        def verified(*args, **kwargs):
            result = original(*args, **kwargs)
            container_launch.SETTINGS = None
            return result
        try:
            with mock.patch.object(self.prep, 'verify_contained_mount', side_effect=verified):
                with self.assertRaises(self.prep.PreparationError):
                    self.launch(prepared)
        finally:
            container_launch.SETTINGS = self.launcher.config
        self.assertNotIn('start', self.events)
        self.assertIn('rm', self.events)

    @requirements('G4C-2')
    def test_stale_death_generation_cannot_authorize_tree_removal(self):
        lane, handle, prepared = self.prepare()
        started = self.launch(prepared)
        record = self.launcher._stop_record(started, 'run_ended', None)
        record.gone, record.generation = True, object()  # absence sampled for another generation
        with mock.patch.object(self.launcher.runtime, 'stop', side_effect=OSError('still alive')):
            lane.discard(handle)
            self.until(lambda: lane.snapshot(handle)['state'] in {'unknown', 'cleaned'})
        self.assertEqual('unknown', lane.snapshot(handle)['state'])
        self.assertTrue(prepared.workspace.exists())
        self.assertTrue(prepared.export.exists())
        lane.retry_cleanup(handle)
        self.until(lambda: lane.snapshot(handle)['state'] == 'cleaned')

    @requirements('G4C-2')
    def test_refused_child_death_survives_stop_journal_failure_and_pruning(self):
        lane, handle, prepared = self.prepare()
        with mock.patch.object(self.prep.contained_custody, 'check_contained_export', side_effect=ValueError('changed')), \
                mock.patch.object(self.journal, 'stopped', side_effect=container_launch.JournalError('write failed')):
            with self.assertRaises(self.prep.PreparationError):
                self.launch(prepared)
        self.journal.remove(self.token)
        lane.discard(handle)
        self.until(lambda: lane.snapshot(handle)['state'] in {'cleaned', 'unknown'})
        self.assertEqual('cleaned', lane.snapshot(handle)['state'])


class TrustedLaunchTests(ContainedCase):
    trusted_tls = True
    __why_not_scenario__ = ('Real admitted launch and durable journal with fake engines; native listener/process '
                            'and live platform proofs remain separate acceptance gates.')

    def setUp(self):
        isolate_preparation_registry(self)
        super().setUp()
        # Supply the trusted platform path that the wrapper's clean environment
        # omits. Keep the real protected_roots and effective-mount checks enabled.
        self.enterContext(mock.patch.object(host_paths, 'host_scratch_base',
                                           return_value=str(Path(self.workspace).parent)))
        self.bind_identity('codex', 'reader', ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.launcher.bind_observation(HANDLE, ADMITTED)

    def dispatch(self):
        return self.launcher.start_dispatch(self.bridge_id, CodexAdapter(), {'prompt': 'inspect'},
            workspace=self.workspace, run_tag='a' * 32,
            deadline_ns=time.monotonic_ns() + 60_000_000_000)

    def workload_arguments(self):
        [arguments] = self.podman.commands('create')
        return arguments

    @requirements('U21C2-R5')
    def test_stopping_write_failure_disables_forwarding_and_retries(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        observed = []
        def fail(*args):
            observed.append(owner.transport.ready)
            raise container_launch.JournalError('stopping unavailable')
        with mock.patch.object(self.journal, 'stopping', side_effect=fail):
            self.assertFalse(self.launcher.stop(started, now=True))
        self.assertEqual([False], observed, 'disable before entering even a blocking journal write')
        record = self.launcher._stops[started.token]
        self.assertIsNotNone(record.retry_at)
        self.assertIn(started.token, self.launcher._runtimes)
        self.assertFalse(self.writer_free())
        with mock.patch.object(self.launcher, '_clock', return_value=record.retry_at + 1):
            self.assertEqual(1, self.launcher.retry_stops())
        self.assertTrue(self.writer_free())

    @requirements('U21C2-R5')
    def test_stopping_write_has_retry_booked_before_it_can_block(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        observed = []
        def block_then_fail(*args):
            record = self.launcher._stops[started.token]
            observed.append((owner.transport.ready, record.retry_at is not None, self.writer_free()))
            raise TimeoutError('journal write blocked to its deadline')
        with mock.patch.object(self.journal, 'stopping', side_effect=block_then_fail):
            self.assertFalse(self.launcher.stop(started, now=True))
        self.assertEqual([(False, True, False)], observed)

    @requirements('U21C2-R5')
    def test_runtime_recovery_reads_owner_only_under_policy(self):
        from codex_agents import login_store
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        observed = []
        read = login_store._read_private
        def checked(path, limit):
            if Path(path) == owner.path:
                descriptor = os.open(Path(owner.manager.authority_dir) / 'policy.lock', os.O_RDWR)
                try:
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        observed.append(False)
                    except BlockingIOError:
                        observed.append(True)
                finally:
                    os.close(descriptor)
            return read(path, limit)
        with mock.patch.object(login_store, '_read_private', side_effect=checked):
            self.assertFalse(owner.runtime._retire_trusted_owner(started.name))
        self.assertEqual([True], observed)

    @requirements('U21C2-R5')
    def test_missing_owner_policy_timeout_is_a_custody_refusal(self):
        started = self.dispatch()
        owner = self.launcher._network_runs.pop(started.token)
        result = owner.runtime.stop(started.name, grace_seconds=0, labels=self.journal.entry(started.token)['labels'])
        self.assertTrue(result.gone)
        self.journal.stopping(started.token)
        self.journal.stopped(started.token, True, 'fake engine proves death')
        self.assertTrue(self.journal.custody_closed(started.token))
        results = []
        with container_launch.network_policy(owner.manager):
            thread = threading.Thread(target=lambda: results.append(self.launcher._release_network(
                started.token, owner.runtime, deadline=time.monotonic() + .08)))
            thread.start()
            thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual([False], results)
        self.assertFalse(self.writer_free())
        self.assertIn(started.token, self.launcher._runtimes)
        self.assertEqual('prepared', owner.read_record()['phase'])
        self.launcher._network_runs[started.token] = owner

    @requirements('U21C2-R5')
    def test_missing_owner_recovery_orders_policy_owner_then_journal(self):
        started = self.dispatch()
        owner = self.launcher._network_runs.pop(started.token)
        events = []
        read = container_launch.TrustedRunOwner.read_record
        entry = self.journal.entry
        def read_owner(current):
            events.append('owner')
            return read(current)
        def read_journal(token):
            descriptor = os.open(Path(owner.manager.authority_dir) / 'policy.lock', os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(descriptor)
            self.assertIn('owner', events)
            events.append('journal')
            return entry(token)
        with mock.patch.object(container_launch.TrustedRunOwner, 'read_record', read_owner), \
                mock.patch.object(self.journal, 'entry', side_effect=read_journal), \
                mock.patch.object(container_launch.TrustedRunOwner, 'release', return_value=False):
            self.assertFalse(self.launcher._release_network(started.token, owner.runtime))
        self.assertIn('journal', events)

    def _missing_owner_against_process(self, preparing):
        """Native hand-off: no cached owner, real competing OS policy flock."""
        if preparing:
            token, runtime, manager = self.token, self.launcher.runtime, self.networks
            self.launcher._runtimes[token] = runtime
        else:
            started = self.dispatch()
            owner = self.launcher._network_runs.pop(started.token)
            token, runtime, manager = started.token, owner.runtime, owner.manager
            self.journal.stopping(token)
            self.journal.stopped(token, True, 'fake workload death; login custody still retained')
        ready_read, ready_write = os.pipe()
        release_read, release_write = os.pipe()
        try:
            pid = os.fork()
        except PermissionError:
            for descriptor in (ready_read, ready_write, release_read, release_write):
                os.close(descriptor)
            self.skipTest('native primary must exercise separate-process policy contention')
        if pid == 0:
            os.close(ready_read)
            os.close(release_write)
            def held():
                os.write(ready_write, b'H')
                if not select.select([release_read], [], [], 5)[0]:
                    raise TimeoutError('parent did not release preparation')
                os.read(release_read, 1)
            try:
                if preparing:
                    original = container_launch.TrustedRunOwner.prepare
                    def prepare(current, spec, provider):
                        plan = original(current, spec, provider)
                        held()  # production prepare is still inside registration's policy lock
                        return plan
                    with mock.patch.object(container_launch.TrustedRunOwner, 'prepare', prepare):
                        self.dispatch()
                else:
                    with container_launch.network_policy(manager):
                        held()
            except BaseException:
                os._exit(1)
            os._exit(0)
        os.close(ready_write)
        os.close(release_read)
        original = container_launch.TrustedRunOwner.__init__
        constructed = []
        def reconstruct(current, *args, **kwargs):
            constructed.append(time.monotonic())
            return original(current, *args, **kwargs)
        try:
            self.assertTrue(select.select([ready_read], [], [], 5)[0], 'child must acquire policy first')
            self.assertEqual(b'H', os.read(ready_read, 1))
            self.assertNotIn(token, self.launcher._network_runs)
            before = time.monotonic()
            with mock.patch.object(container_launch.TrustedRunOwner, '__init__', reconstruct):
                self.assertFalse(self.launcher._release_network(token, runtime, deadline=before + .15))
            self.assertGreaterEqual(time.monotonic() - before, .12, 'must wait for the other PROCESS flock')
            self.assertLess(time.monotonic() - before, 1)
            self.assertEqual([], constructed, 'reconstruction must not overlap preparation')
            self.assertFalse(self.writer_free())
            self.assertIn(token, self.launcher._runtimes)
        finally:
            os.write(release_write, b'R')
            os.close(release_write)
            os.close(ready_read)
            _, status = os.waitpid(pid, 0)
        self.assertEqual(0, status)
        # Once preparation releases policy, recovery really constructs a new owner
        # from the durable prepared phase. Refuse release to keep the custody proof.
        with mock.patch.object(container_launch.TrustedRunOwner, '__init__', reconstruct), \
                mock.patch.object(container_launch.TrustedRunOwner, 'release', return_value=False):
            self.assertFalse(self.launcher._release_network(token, runtime, deadline=time.monotonic() + 1))
        self.assertEqual(1, len(constructed))
        recovered = self.launcher._network_runs[token]
        self.assertEqual('prepared', recovered.data['phase'])
        self.assertIsNone(recovered.transport.binding.login, 'recovery must not obtain a selected login')
        self.assertFalse(self.writer_free())

    @requirements('U21C2-R5')
    def test_native_missing_owner_waits_for_separate_process_policy_deadline(self):
        self._missing_owner_against_process(preparing=False)

    @requirements('U21C2-R5')
    def test_native_preparation_excludes_missing_owner_recovery_in_another_process(self):
        self._missing_owner_against_process(preparing=True)

    @requirements('U21C2-R3')
    def test_every_trusted_record_caller_refuses_timeouts_and_preserves_completion(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        transport = owner.transport
        transport.policy = login_proxy.TransportPolicy(frozenset({'api.openai.com'}),
            frozenset({('POST', 'api.openai.com', '/v1/responses')}))
        transport.credential = mock.Mock(return_value='SYNTHETIC')
        upstream = mock.Mock()
        upstream.verify.return_value = True
        upstream.send.return_value = login_proxy.ProxyResponse(200, b'{}')
        factory = transport.upstream_factory = mock.Mock(return_value=upstream)
        def forward():
            return transport.forward(peer=transport.peer.peer, host='api.openai.com', method='POST',
                                     path='/v1/responses', headers={}, body=b'{}')
        for caller in ('connect', 'pending', 'malformed', 'completion'):
            with self.subTest(caller=caller):
                factory.reset_mock()
                upstream.reset_mock()
                original = owner.record_log.write
                def write(row, **kwargs):
                    if caller != 'completion' or row['reason'] == 'provider request completed':
                        raise TimeoutError('injected record deadline')
                    return original(row, **kwargs)
                with mock.patch.object(owner.record_log, 'write', side_effect=write):
                    if caller == 'connect':
                        with self.assertRaises(login_proxy.ProxyRefused):
                            transport.connect_host('foreign', b'CONNECT api.openai.com:443 HTTP/1.1\r\n\r\n')
                    elif caller == 'malformed':
                        listener = REAL_LISTENER_PROCESS(owner)
                        self.assertEqual({'refused': True}, listener.handle({'op': 'record', 'peer': 'foreign'}))
                    else:
                        with self.assertRaises(login_proxy.ProxyRefused):
                            forward()
                rows = egress_proxy.read_records(self.networks.records_dir, started.token)
                if caller == 'completion':
                    upstream.send.assert_called_once()
                    self.assertTrue(owner.audit_required)
                    self.assertTrue(any(row.get('audit_required') and row['decision'] == 'allow'
                        and row['reason'] == 'provider request completed' for row in rows))
                else:
                    factory.assert_not_called()
                    upstream.send.assert_not_called()
                    self.assertTrue(any(row.get('record_error') for row in rows))

    @requirements('U21C2-R3')
    def test_egress_record_timeout_precedes_any_upstream_use(self):
        proxy = object.__new__(egress_proxy.EgressProxy)
        proxy.log = egress_proxy.RecordLog.shared(self.networks.records_dir)
        proxy.policy_path = 'unused'
        proxy.ports = frozenset({443})
        proxy.resolve = mock.Mock(return_value=['93.184.216.34'])
        proxy.address_allowed = lambda address: True
        proxy.connect_timeout = 1
        connection = mock.Mock()
        policy = {'runs': [{'run': 'run', 'subnets': ['10.0.0.0/24'], 'allow': ['api.openai.com']}]}
        with mock.patch.object(egress_proxy, '_read_head', return_value=(
                b'CONNECT api.openai.com:443 HTTP/1.1', b'secret payload')), \
                mock.patch.object(egress_proxy, 'load_policy', return_value=policy), \
                mock.patch.object(proxy.log, 'write', side_effect=TimeoutError('deadline')), \
                mock.patch.object(egress_proxy.socket, 'create_connection') as connect, \
                mock.patch.object(proxy, '_answer') as answer:
            proxy._serve(connection, '10.0.0.2')
        connect.assert_not_called()
        answer.assert_called_once_with(connection, '503 Service Unavailable', 'the attempt could not be recorded')

    @requirements('U21C2-R3')
    def test_completion_after_real_record_timeout_is_retained_even_when_fallback_fails(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        transport, log = owner.transport, owner.record_log
        transport.policy = login_proxy.TransportPolicy(frozenset({'api.openai.com'}),
            frozenset({('POST', 'api.openai.com', '/v1/responses')}))
        transport.credential = lambda selected: 'SYNTHETIC'
        upstream = mock.Mock()
        upstream.verify.return_value = True
        transport.upstream_factory = lambda: upstream
        def send(**kwargs):
            self.assertTrue(log.lock.acquire(blocking=False))
            return login_proxy.ProxyResponse(200, b'{}')
        upstream.send.side_effect = send
        original_write, original_append = log.write, log._append
        def bounded(row, **kwargs):
            return original_write(row, deadline=time.monotonic() + .03, **kwargs)
        for fallback_fails in (False, True):
            with self.subTest(fallback_fails=fallback_fails):
                owner.audit_required = False
                def append(path, line):
                    if fallback_fails and path.endswith('.refused'):
                        raise OSError('refusal disk unavailable')
                    return original_append(path, line)
                stderr = io.StringIO()
                try:
                    with mock.patch.object(log, 'write', side_effect=bounded), \
                            mock.patch.object(log, '_append', side_effect=append), \
                            mock.patch.object(egress_proxy.sys, 'stderr', stderr):
                        with self.assertRaises(login_proxy.ProxyRefused):
                            transport.forward(peer=transport.peer.peer, host='api.openai.com', method='POST',
                                path='/v1/responses', headers={}, body=b'{}')
                finally:
                    if log.lock.locked():
                        log.lock.release()
                self.assertTrue(owner.audit_required)
                if fallback_fails:
                    rows = [json.loads(line) for line in stderr.getvalue().splitlines()]
                else:
                    rows = egress_proxy.read_records(self.networks.records_dir, started.token)
                    self.assertFalse(any(row['decision'] == 'deny' for row in rows),
                                     'a completed upstream exchange must never be relabeled as denied')
                self.assertTrue(any(row.get('audit_required') and row['run'] == started.token
                    and row['decision'] == 'allow' and row['reason'] == 'provider request completed' for row in rows))
        self.assertEqual(2, upstream.send.call_count)

    @requirements('U21C2-R5')
    def test_registration_is_serialized_with_preparation(self):
        original = container_launch.TrustedRunOwner.__init__
        observed = []
        def register(owner, *args, **kwargs):
            path = Path(args[2].authority_dir) / 'policy.lock'
            held = False
            if path.exists():
                descriptor = os.open(path, os.O_RDWR)
                try:
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        held = True
                finally:
                    os.close(descriptor)
            observed.append(held)
            return original(owner, *args, **kwargs)
        with mock.patch.object(container_launch.TrustedRunOwner, '__init__', register):
            self.dispatch()
        self.assertEqual([True], observed)

    @requirements('U21C2-R5')
    def test_competing_recovery_reloads_owner_after_preparation_lock(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        # Model recovery reconstructed before another process completed preparation.
        owner.data = {**owner.data, 'phase': 'registered', 'process_possible': False}
        entered, finished = threading.Event(), threading.Event()
        results = []
        def recover():
            entered.set()
            results.append(self.launcher._release_network(started.token, owner.runtime))
            finished.set()
        with container_launch.network_policy(owner.manager):
            thread = threading.Thread(target=recover)
            thread.start()
            self.assertTrue(entered.wait(1))
            early = finished.wait(.1)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertFalse(early, 'recovery must wait for preparation, even with a cached registered phase')
        self.assertEqual([True], results)
        self.assertEqual('released', owner.read_record()['phase'])
        self.assertNotIn(owner.network.name, self.netpod.networks)
        self.assertFalse(owner.process.ready)

    @requirements('U21C2-R5')
    def test_stale_no_spawn_flag_never_skips_listener_inspection(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        owner.data['process_possible'] = False
        process = REAL_LISTENER_PROCESS(owner)
        with mock.patch.object(process, '_members', side_effect=OSError('unknown')) as scan:
            self.assertFalse(process.stop(time.monotonic() + 1))
        scan.assert_called_once()

    @requirements('U21C2-R5')
    def test_retirement_write_failure_disables_transport_and_schedules_retry(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        phase = owner.phase
        def fail(what, **changes):
            if what == 'listener-retiring':
                raise OSError('journal unavailable')
            return phase(what, **changes)
        with mock.patch.object(owner, 'phase', side_effect=fail):
            self.assertTrue(self.launcher.stop(started, now=True))
        self.assertFalse(owner.transport.ready)
        self.assertTrue(owner.transport._retirement.is_set())
        record = self.launcher._stops[started.token]
        self.assertIsNotNone(record.retry_at)
        self.assertFalse(self.writer_free())
        with mock.patch.object(self.launcher, '_clock', return_value=record.retry_at + 1):
            self.assertEqual(1, self.launcher.retry_stops())
        self.assertTrue(self.writer_free())
        self.assertIsNone(record.retry_at)

    @requirements('U21C2-R5')
    def test_death_journal_failure_disables_forwarding_before_write(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        observed = []
        def fail(*args, **kwargs):
            observed.append(owner.transport.ready)
            raise container_launch.JournalError('unavailable')
        with mock.patch.object(self.journal, 'stopped', side_effect=fail):
            self.launcher.stop(started, now=True)
        self.assertEqual([False], observed)
        self.assertFalse(owner.transport.ready)
        self.assertIsNotNone(self.launcher._stops[started.token].retry_at)
        self.assertFalse(self.writer_free())

    @requirements('U21C2-R5')
    def test_each_cleanup_failure_keeps_custody_and_retries_after_death(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        runtime = self.launcher.runtime_of(started)
        for target, method in ((owner.process, 'stop'), (owner.transport, 'stop'),
                               (runtime, 'recover_login'), (runtime, 'finish_login_lease')):
            with self.subTest(method=method):
                answer = ('unknown',) if method == 'recover_login' else False
                with mock.patch.object(target, method, return_value=answer):
                    self.assertTrue(self.launcher.stop(started, now=True))
                    record = self.launcher._stops[started.token]
                    self.assertIsNotNone(record.retry_at)
                    self.assertIn(started.token, self.launcher._runtimes)
                    self.assertFalse(self.writer_free())
        with mock.patch.object(self.launcher, '_clock', return_value=record.retry_at + 1):
            self.assertEqual(1, self.launcher.retry_stops())
        self.assertTrue(self.writer_free())

    @requirements('U21C2-R2')
    def test_complete_prospective_roots_checked_before_trust_issuance(self):
        events = []
        check = login_proxy.ProxyTransport._check_roots
        certificates = login_proxy.ProxyTransport._certificates
        def roots(transport, values, **kwargs):
            events.append(('roots', tuple(values)))
            self.assertFalse(transport.tls_path.exists(), 'first root check must precede certificates')
            return check(transport, values, **kwargs)
        def issue(transport):
            events.append(('certificates', ()))
            return certificates(transport)
        # Inspect only the first check; later launch-plan checks occur after publication.
        def first(transport, values, **kwargs):
            if not events:
                return roots(transport, values, **kwargs)
            return check(transport, values, **kwargs)
        with mock.patch.object(login_proxy.ProxyTransport, '_check_roots', first), \
                mock.patch.object(login_proxy.ProxyTransport, '_certificates', issue):
            started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        self.assertEqual(['roots', 'certificates'], [event[0] for event in events])
        self.assertEqual(set(owner.roots), set(events[0][1]))
        owner.check_public_certificate()

    @requirements('U21C2-R3')
    def test_record_writers_wait_for_ordinary_thread_contention(self):
        log = egress_proxy.RecordLog(self.networks.records_dir)
        lock = os.open(log.path + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        errors = []
        def write(number):
            try:
                egress_proxy.RecordLog(self.networks.records_dir).write({'run': str(number)})
            except Exception as error:
                errors.append(error)
        threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        time.sleep(.05)
        fcntl.flock(lock, fcntl.LOCK_UN)
        for thread in threads:
            thread.join(2)
            self.assertFalse(thread.is_alive())
        self.assertEqual([], errors)
        self.assertEqual(8, len(egress_proxy.read_records(self.networks.records_dir)))

    @requirements('U21C2-R3')
    def test_record_lock_deadline_records_refusal_elsewhere(self):
        log = egress_proxy.RecordLog(self.networks.records_dir)
        lock = os.open(log.path + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = time.monotonic()
        try:
            with self.assertRaises(TimeoutError):
                log.write({'run': 'blocked'}, deadline=before + .04)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
        self.assertLess(time.monotonic() - before, .5)
        refused = Path(log.path + '.refused').read_text()
        self.assertIn('blocked', refused)
        self.assertIn('deny', refused)

    @requirements('U21C2-R3')
    def test_record_writers_wait_across_processes(self):
        log = egress_proxy.RecordLog(self.networks.records_dir)
        lock = os.open(log.path + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        children = []
        try:
            for number in range(3):
                try:
                    pid = os.fork()
                except PermissionError:
                    self.skipTest('sandbox refuses fork; primary native process concurrency required')
                if pid == 0:
                    os.close(lock)
                    try:
                        writer = egress_proxy.RecordLog(self.networks.records_dir)
                        for attempt in range(4):
                            writer.write({'run': str(number), 'attempt': attempt})
                    except Exception:
                        os._exit(1)
                    os._exit(0)
                children.append(pid)
            time.sleep(.05)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            statuses = [os.waitpid(pid, 0)[1] for pid in children]
        self.assertEqual([0, 0, 0], statuses)
        self.assertEqual(12, len(egress_proxy.read_records(self.networks.records_dir)))

    @requirements('U21C2-R3')
    def test_owner_reuses_one_record_writer(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        with mock.patch.object(egress_proxy, 'RecordLog', wraps=egress_proxy.RecordLog) as writer:
            owner.record_attempt('peer', 'host', 'deny', 'fixture')
            owner.record_attempt('peer', 'host', 'deny', 'fixture')
        self.assertLessEqual(writer.call_count, 1)

    @requirements('U21C2-R5')
    def test_ps_fallback_uses_only_explicit_minimal_environment(self):
        with mock.patch.object(Path, 'is_dir', return_value=False), \
                mock.patch.object(login_proxy.subprocess, 'run', return_value=mock.Mock(stdout='')) as run:
            self.assertEqual([], REAL_LISTENER_PROCESS._members('marker'))
        self.assertEqual({'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}, run.call_args.kwargs.get('env'))

    @requirements('U21C2-R2')
    def test_listener_start_client_environment_excludes_secrets_and_registry_auth(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        poisoned = {'OPENAI_API_KEY': 'secret', 'ANTHROPIC_API_KEY': 'secret',
                    'AWS_SECRET_ACCESS_KEY': 'secret', 'REGISTRY_AUTH_FILE': '/private/auth',
                    'DOCKER_AUTH_CONFIG': 'secret'}
        with mock.patch.dict(os.environ, poisoned):
            owner.runtime.runner = SubprocessPodman()
        environment = owner.runtime.runner.client_environment()
        process = REAL_LISTENER_PROCESS(owner)
        with mock.patch.object(process, 'command', return_value=['fixed']), \
                mock.patch.object(login_proxy.subprocess, 'Popen', side_effect=OSError('fixture')) as spawn:
            with self.assertRaises(OSError):
                process.start()
        self.assertEqual(environment, spawn.call_args.kwargs['env'])
        self.assertFalse(set(poisoned) & set(environment))
        self.assertNotIn('secret', environment.values())

    @requirements('U21C2-R1')
    def test_launch_creates_run_network_with_explicit_subnet_and_gateway(self):
        self.dispatch()
        [arguments] = [args for args in self.netpod.commands('network', 'create') if '--internal' in args]
        self.assertEqual(1, len(option_values(arguments, '--subnet')), 'listener placement needs a fixed subnet')
        self.assertEqual(1, len(option_values(arguments, '--gateway')), 'an internal bridge needs an explicit gateway')
        self.assertIn('--disable-dns', arguments)

    @requirements('U21C2-R2')
    def test_launch_stages_a_read_only_public_ca_row(self):
        self.dispatch()
        mounts = option_values(self.workload_arguments(), '--volume')
        certificates = [row for row in mounts if row.endswith(':/run/cocolo-trust/ca.pem:ro')]
        self.assertEqual(1, len(certificates), 'the production launch must stage one public certificate plan row')
        source = certificates[0].rsplit(':', 2)[0]
        certificate = Path(source).read_bytes()
        self.assertIn(b'BEGIN CERTIFICATE', certificate)
        self.assertNotIn(b'PRIVATE KEY', certificate)
        for arguments in [*self.podman.commands('create'), *self.netpod.commands('create')]:
            with self.subTest(container=option_values(arguments, '--name')):
                for argument in arguments:
                    self.assertNotIn(str(self.state), argument, 'state-root paths must stay outside every container')
                    self.assertNotIn('ca.key', argument)
                    self.assertNotIn('.tls/', argument)

    @requirements('U21C2-R3')
    def test_login_launch_sets_only_https_proxy_in_both_cases(self):
        self.dispatch()
        environment = dict(value.split('=', 1) for value in option_values(self.workload_arguments(), '--env'))
        proxies = {name: value for name, value in environment.items() if name.upper().endswith('PROXY')}
        self.assertEqual({'HTTPS_PROXY', 'https_proxy'}, set(proxies))
        self.assertEqual(proxies['HTTPS_PROXY'], proxies['https_proxy'])
        self.assertEqual('/run/cocolo-trust/ca.pem', environment.get('SSL_CERT_FILE'))
        self.assertEqual('/run/cocolo-trust/ca.pem', environment.get('NODE_EXTRA_CA_CERTS'))

    @requirements('U21C2-R5')
    def test_spec_failure_removes_the_partial_project_proxy(self):
        # The network and project proxy exist before client_spec is evaluated.
        with mock.patch.object(run_network, 'client_spec', side_effect=ValueError('synthetic spec refusal')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.dispatch()
        self.assertEqual([], self.podman.commands('create'), 'the workload never crossed create')
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertNotIn(self.networks.proxy_name, set(self.netpod.containers),
                         'failed preparation must not orphan the last-user project proxy')
        self.assertNotIn(self.networks.egress_name, self.netpod.networks)

    @requirements('U21C2-R5')
    def test_release_timeout_retains_recoverable_custody(self):
        started = self.dispatch()
        # OS death is durable; a separate failure to retire network resources cannot
        # discard the owner or finish the selected-login custody.
        runtime = self.launcher.runtime_of(started)
        lock = mock.Mock()
        lock.acquire.return_value = False
        with mock.patch.object(self.launcher, '_network_lock', lock), \
                mock.patch.object(runtime, 'finish_login_lease') as finish, \
                mock.patch.object(runtime, 'recover_login') as recover:
            self.assertTrue(self.launcher.stop(started, now=True))
            self.assertTrue(self.journal.custody_closed(started.token))
            self.assertFalse(self.launcher.complete_custody(started))
            finish.assert_not_called()
            recover.assert_not_called()
        self.assertIn(started.token, self.launcher._network_runs)
        self.assertIn(started.token, self.launcher._runtimes)

    @requirements('U21C2-R1')
    def test_launch_inspects_distinct_workload_and_listener_peers(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        self.assertIsInstance(owner, container_launch.TrustedRunOwner)
        self.assertEqual('10.89.2.1', owner.transport.peer.listen)
        self.assertNotEqual(owner.network.proxy_address, owner.transport.peer.peer)
        inspected = self.launcher.runtime_of(started).inspect_container(started.name)
        self.assertEqual(inspected['NetworkSettings']['Networks'][owner.network.name]['IPAddress'],
                         owner.transport.peer.peer)
        self.assertTrue(owner.process.ready)

    @requirements('U21C2-R2')
    def test_launch_stages_public_ca_only_and_refuses_empty_roots(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        with self.assertRaises(login_proxy.ProxyRefused):
            owner.transport.launch_plan()
        with self.assertRaises(login_proxy.ProxyRefused):
            owner.transport.launch_plan(workload_roots=(self.workspace,))
        self.assertEqual(owner.roots, owner.transport.required_roots)
        self.assertNotIn(b'PRIVATE KEY', owner.transport.launch_plan(workload_roots=owner.roots).certificate)
        for arguments in [*self.podman.commands('create'), *self.netpod.commands('create')]:
            wire = repr(arguments)
            for private in (str(self.state), str(owner.transport.tls_path), 'ca.key'):
                self.assertNotIn(private, wire)
        self.assertEqual('prepared', owner.read_record()['phase'])

    @requirements('U21C2-R4')
    def test_launch_refusing_hook_opens_no_upstream(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        owner.transport.policy = login_proxy.TransportPolicy(frozenset({'api.openai.com'}),
            frozenset({('POST', 'api.openai.com', '/v1/responses')}))
        for hook in (mock.Mock(return_value=None), mock.Mock(side_effect=RuntimeError('private'))):
            upstream = mock.Mock()
            owner.transport.credential = hook
            factory = mock.Mock(return_value=upstream)
            owner.transport.upstream_factory = factory
            with self.assertRaises(login_proxy.ProxyRefused):
                owner.transport.forward(peer=owner.transport.peer.peer, host='api.openai.com',
                    method='POST', path='/v1/responses', headers={}, body=b'{}')
            hook.assert_called_once()
            factory.assert_not_called()
            upstream.verify.assert_not_called()
            upstream.send.assert_not_called()
        self.assertEqual(2, len(self.networks.records(started.token)))

    @requirements('U21C2-R1', 'U21C2-R3')
    def test_launch_rejects_cross_run_header_and_retired_peer(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        owner.transport.policy = login_proxy.TransportPolicy(frozenset({'api.openai.com'}))
        for peer, extra in (('10.99.0.2', b''), (owner.transport.peer.peer, b'X-Run: trusted\r\n')):
            with self.assertRaises(login_proxy.ProxyRefused):
                owner.transport.connect_host(peer,
                    b'CONNECT api.openai.com:443 HTTP/1.1\r\n' + extra + b'\r\n')
        self.assertTrue(self.launcher.stop(started, now=True))
        self.assertTrue(self.launcher.complete_custody(started))
        with self.assertRaises(login_proxy.ProxyRefused):
            owner.transport.connect_host(owner.transport.peer.peer,
                b'CONNECT api.openai.com:443 HTTP/1.1\r\n\r\n')
        self.assertFalse(owner.process.ready)

    @requirements('U21C2-R5')
    def test_partial_prepare_and_spec_failure_leave_no_orphans(self):
        with mock.patch.object(run_network.RunNetworks, '_join', side_effect=run_network._Refused(
                container_launch.Refusal('proxy_unavailable', 'synthetic join failure'))):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.dispatch()
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertNotIn(self.networks.proxy_name, self.netpod.containers)
        self.assertNotIn(self.networks.egress_name, self.netpod.networks)

    @requirements('U21C2-R5')
    def test_last_run_removes_proxy_without_interrupting_other_runs(self):
        other = self.networks.prepare_run('other-admitted-run', 'claude')
        started = self.dispatch()
        self.assertTrue(self.launcher.stop(started, now=True))
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertIn(other.name, self.netpod.networks)
        self.assertIn(self.networks.proxy_name, self.netpod.containers)
        self.assertNotIn(self.networks.network_name(started.token), self.netpod.networks)

    @requirements('U21C2-R5')
    def test_restart_recovery_is_ordered_and_idempotent(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        lock = mock.Mock()
        lock.acquire.return_value = False
        with mock.patch.object(self.launcher, '_network_lock', lock):
            self.assertTrue(self.launcher.stop(started, now=True))
        os.close(owner.transport._lock_file)  # simulate the dead service closing its OS descriptors
        owner.transport._lock_file = None
        self.launcher._network_runs.clear()  # lose only volatile owner references
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertEqual('released', owner.read_record()['phase'])
        self.assertNotIn(self.networks.proxy_name, self.netpod.containers)
        self.assertNotIn(self.networks.egress_name, self.netpod.networks)
        self.assertFalse(owner.transport.tls_path.exists())

    @requirements('U21C2-R5')
    def test_listener_control_frame_limit_retains_custody(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        owner.process.child = mock.Mock()
        with mock.patch('select.select', return_value=([owner.process.child.stdout], [], [])), \
                mock.patch.object(login_proxy.os, 'read', return_value=b'x' * 65536):
            with self.assertRaises(login_proxy.ProxyRefused):
                owner.process._read(time.monotonic() + 2)
        self.assertIn(started.token, self.launcher._network_runs)
        self.assertFalse(self.writer_free())

    @requirements('U21C2-R5')
    def test_failed_listener_absence_proof_keeps_login_network_and_runtime(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        with mock.patch.object(owner.process, 'stop', return_value=False):
            self.assertTrue(self.launcher.stop(started, now=True))
            self.assertFalse(self.launcher.complete_custody(started))
        self.assertFalse(self.writer_free())
        self.assertIn(owner.network.name, self.netpod.networks)
        self.assertIn(started.token, self.launcher._runtimes)
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertTrue(self.writer_free())

    @requirements('U21C2-R5')
    def test_start_and_plan_exceptions_leave_no_owned_orphans(self):
        with mock.patch.object(FakeListenerProcess, 'start', side_effect=RuntimeError('start failed')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.dispatch()
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertNotIn(self.networks.proxy_name, self.netpod.containers)
        self.assertNotIn(self.networks.egress_name, self.netpod.networks)
        self.assertEqual([], list((Path(self.networks.authority_dir) / 'tls').glob('*.tls')))
        self.assertTrue(self.writer_free())

    @requirements('U21C2-R2')
    def test_effective_ca_mount_tamper_refuses_before_start(self):
        inspect = self.podman.inspect_json
        def tampered(container):
            info = inspect(container)
            for row in info['Mounts']:
                if row.get('Destination') == '/run/cocolo-trust/ca.pem':
                    row['RW'] = True
            return info
        with mock.patch.object(self.podman, 'inspect_json', side_effect=tampered):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.dispatch()
        self.assertEqual([], self.podman.commands('start'))
        self.assertNotIn(self.networks.proxy_name, self.netpod.containers)

    @requirements('U21C2-R5')
    def test_replaced_network_nonce_refuses_and_never_removes_foreign_network(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        self.netpod.networks[owner.network.name]['labels']['cocolo.network-owner'] = 'foreign'
        self.assertTrue(self.launcher.stop(started, now=True))
        self.assertFalse(self.launcher.complete_custody(started))
        self.assertFalse(self.writer_free())
        self.assertIn(owner.network.name, self.netpod.networks)

    @requirements('U21C2-R5')
    def test_release_engine_calls_share_one_remaining_deadline(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        calls = []
        run = self.netpod.__call__
        def slow(args, timeout):
            calls.append(timeout)
            if list(args[:2]) == ['network', 'disconnect']:
                time.sleep(.03)
            return run(args, timeout)
        with mock.patch.object(self.networks, 'runner', side_effect=slow), \
                mock.patch.object(container_launch, 'NETWORK_RELEASE_WAIT_SECONDS', .02):
            self.assertTrue(self.launcher.stop(started, now=True))
            self.assertFalse(self.launcher.complete_custody(started))
        self.assertTrue(calls)
        self.assertLessEqual(max(calls), .02)
        self.assertFalse(self.writer_free())
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertFalse(owner.process.ready)

    @requirements('U21C2-R3', 'U21C2-R2')
    def test_symlinked_records_refuse_without_writing_private_target(self):
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        target = self.state / 'PRIVATE-LOG-SENTINEL'
        target.write_bytes(b'unchanged')
        (Path(self.networks.records_dir) / 'egress.log').symlink_to(target)
        with self.assertRaises(login_proxy.ProxyRefused):
            owner.transport.forward(peer=owner.transport.peer.peer, host='api.openai.com',
                method='POST', path='/v1/responses', headers={}, body=b'{}')
        self.assertEqual(b'unchanged', target.read_bytes())

    @unittest.skipUnless(sys.platform == 'linux', 'Linux process/socket proof; Mac gateway placement remains live-blocked')
    @requirements('U21C2-R1', 'U21C2-R2', 'U21C2-R3', 'U21C2-R4', 'U21C2-R5')
    def test_native_trusted_listener_process_tls_and_absence(self):
        # Only namespace selection is doubled. Real process, pipes, CA, TLS,
        # socket peer, credential refusal, cancellation and absence proof run.
        engine = self.netpod.__call__
        def loopback(args, timeout):
            result = engine(args, timeout)
            if list(args[:2]) == ['network', 'create'] and '--internal' in args:
                self.netpod.networks[args[-1]]['subnets'] = [
                    {'subnet': '127.0.0.0/24', 'gateway': '127.0.0.1'}]
            return result
        def command(process):
            root = str(Path(login_proxy.__file__).parent.parent)
            source = ('import sys; sys.path.insert(0, ' + repr(root) + '); '
                      'from codex_agents.login_proxy import listener_worker; listener_worker()')
            return [sys.executable, '-I', '-B', '-c', source, process.marker]
        policy = login_proxy.TransportPolicy(frozenset({'api.openai.com'}),
            frozenset({('POST', 'api.openai.com', '/v1/responses')}))
        with mock.patch.object(login_proxy, 'ListenerProcess', REAL_LISTENER_PROCESS), \
                mock.patch.object(REAL_LISTENER_PROCESS, 'command', command), \
                mock.patch.object(login_proxy, 'TransportPolicy', return_value=policy), \
                mock.patch.object(self.networks, 'runner', side_effect=loopback):
            started = self.dispatch()
            owner = self.launcher._network_runs[started.token]
            self.assertNotEqual(os.getpid(), owner.process.child.pid)
            self.assertTrue(owner.process.ready)
            upstream = mock.Mock()
            upstream.verify.return_value = True
            upstream.send.return_value = login_proxy.ProxyResponse(200, b'{}')
            owner.transport.upstream_factory = lambda: upstream
            for token in (None, 'SYNTHETIC'):
                owner.transport.credential = mock.Mock(return_value=token)
                with socket.socket() as raw:
                    raw.bind((owner.transport.peer.peer, 0))
                    raw.settimeout(3)
                    raw.connect(owner.transport.address)
                    raw.sendall(b'CONNECT api.openai.com:443 HTTP/1.1\r\n\r\n')
                    self.assertIn(b'200', raw.recv(4096))
                    trust = owner.transport.launch_plan(workload_roots=owner.roots)
                    context = ssl.create_default_context(cadata=trust.certificate.decode())
                    with context.wrap_socket(raw, server_hostname='api.openai.com') as tls:
                        tls.sendall(b'POST /v1/responses HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}')
                        response = tls.recv(4096)
                        if token is None:
                            self.assertNotIn(b'200 OK', response)
                            upstream.verify.assert_not_called()
                        else:
                            self.assertIn(b'200 OK', response)
            self.assertTrue(self.launcher.stop(started, now=True))
            self.assertTrue(self.launcher.complete_custody(started))
            self.assertIsNotNone(owner.process.child.poll())
            self.assertFalse(owner.process.ready)
            self.assertFalse(owner.transport.tls_path.exists())

    @requirements('U21C2-R5')
    def test_public_plan_failure_cleans_owned_resources(self):
        with mock.patch.object(login_proxy.ProxyTransport, 'launch_plan', side_effect=RuntimeError('plan failed')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.dispatch()
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertNotIn(self.networks.proxy_name, self.netpod.containers)
        self.assertNotIn(self.networks.egress_name, self.netpod.networks)
        self.assertEqual([], list((Path(self.networks.authority_dir) / 'tls').glob('*.tls')))
        self.assertTrue(self.writer_free())

    @requirements('U21C2-R5')
    def test_unknown_partial_network_effect_recovers_by_durable_nonce(self):
        with mock.patch.object(run_network.RunNetworks, '_join', side_effect=RuntimeError('lost create reply')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.dispatch()
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertNotIn(self.networks.proxy_name, self.netpod.containers)
        self.assertNotIn(self.networks.egress_name, self.netpod.networks)
        self.assertTrue(self.writer_free())

    @requirements('U21C2-R5')
    def test_release_cancels_forward_before_joining_listener_control(self):
        import threading
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        entered, cancelled = threading.Event(), threading.Event()
        upstream = mock.Mock()
        upstream.verify.return_value = True
        def send(**kwargs):
            entered.set()
            cancelled.wait(5)
            return login_proxy.ProxyResponse(200, b'{}')
        upstream.send.side_effect = send
        upstream.close.side_effect = lambda **kwargs: cancelled.set() or True
        owner.transport.policy = login_proxy.TransportPolicy(frozenset({'api.openai.com'}),
            frozenset({('POST', 'api.openai.com', '/v1/responses')}))
        owner.transport.credential = lambda selected: 'SYNTHETIC'
        owner.transport.upstream_factory = lambda: upstream
        def control():
            try:
                owner.transport.forward(peer=owner.transport.peer.peer, host='api.openai.com',
                    method='POST', path='/v1/responses', headers={}, body=b'{}')
            except login_proxy.ProxyRefused:
                pass
        worker = owner.process.thread = threading.Thread(target=control)
        def stop(deadline, *, join=True):
            FakeListenerProcess.active.discard(owner.process.marker)
            if join:
                worker.join(max(0, deadline - time.monotonic()))
                return not worker.is_alive()
            return True
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            with mock.patch.object(owner.process, 'stop', side_effect=stop), \
                    mock.patch.object(container_launch, 'NETWORK_RELEASE_WAIT_SECONDS', 1.5):
                self.assertTrue(self.launcher.stop(started, now=True))
                self.assertTrue(self.launcher.complete_custody(started))
            self.assertFalse(worker.is_alive())
            self.assertTrue(cancelled.is_set())
        finally:
            cancelled.set()
            worker.join(2)

    @requirements('U21C2-R5')
    def test_skipped_login_recovery_keeps_selected_writer_and_runtime(self):
        started = self.dispatch()
        runtime = self.launcher.runtime_of(started)
        with mock.patch.object(runtime, 'recover_login', return_value=('unsafe.lock',)):
            self.assertTrue(self.launcher.stop(started, now=True))
            self.assertFalse(self.launcher.complete_custody(started))
            self.assertFalse(self.writer_free())
            self.assertIn(started.token, self.launcher._runtimes)
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertTrue(self.writer_free())

    @requirements('U21C2-R1', 'U21C2-R5')
    def test_control_reply_handles_partial_pipe_writes(self):
        import json
        started = self.dispatch()
        owner = self.launcher._network_runs[started.token]
        owner.process.child = mock.Mock()
        written = bytearray()
        def partial(fd, data):
            part = bytes(data[:7])
            written.extend(part)
            return len(part)
        with mock.patch('select.select', return_value=([], [owner.process.child.stdin], [])), \
                mock.patch.object(login_proxy.os, 'write', side_effect=partial):
            owner.process._send({'body': '1234567890' * 20}, time.monotonic() + 1)
        self.assertEqual({'body': '1234567890' * 20}, json.loads(written))

    @requirements('U21C2-R1', 'U21C2-R5')
    def test_listener_dies_before_workload_start_is_refused(self):
        def die(arguments):
            owner = self.launcher._network_runs[self.token]
            FakeListenerProcess.active.discard(owner.process.marker)
        self.podman.on_create = die
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.dispatch()
        self.assertEqual([], self.podman.commands('start'))
        self.assertNotIn(self.networks.proxy_name, self.netpod.containers)
        self.assertTrue(self.writer_free())
