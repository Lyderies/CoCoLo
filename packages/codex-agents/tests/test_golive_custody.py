"""U5: independent engine enforcement before any task bytes or gate opening."""
from contextlib import contextmanager
from datetime import datetime, timezone
import io
from pathlib import Path
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import container_launch, container_runtime as cr
from tests.runner_owner_support import exercise_owner_run, owner_runner
from tests.test_container_launch_journal import BRIDGE, deadline_ms, fake_launcher, private_folder, write_intent


class DeadlineAdmissionTests(unittest.TestCase):
    __why_not_scenario__ = 'Real journal and launcher, synthetic engine and host files; no provider or watchdog starts.'

    def setUp(self):
        self.launcher = fake_launcher(self)
        self.token = write_intent(self.launcher)
        self.journal.admitted(self.token, BRIDGE, deadline_ms())

    def start(self, seconds=60):
        return self.launcher.start(BRIDGE, ('python3', '-c', 'pass'), workspace=self.workspace,
                                   run_tag='0' * 32, deadline_ns=time.monotonic_ns() + int(seconds * 1e9),
                                   stdin_data=b'private task')

    def assert_no_delivery(self):
        self.assertFalse(any(cr.GATE_FILE in call or '--interactive' in call for call in self.podman.calls),
                         self.podman.calls)

    @requirements('GL-CUS-2')
    def test_unsupported_timeout_and_no_watchdog_refuses_admission(self):
        self.podman.versions = ('3.4.2', '3.4.2')
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            self.start()
        self.assertIn('independent deadline', str(caught.exception))
        self.assertFalse(caught.exception.may_exist)
        self.assertNotIn(self.token, self.launcher._runtimes)
        self.assert_no_delivery()
        self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CUS-2')
    def test_missing_mismatched_timeout_or_dead_monitor_never_delivers_a_task(self):
        for label in ('missing timeout', 'wrong timeout', 'missing monitor', 'reused monitor', 'stopped monitor'):
            with self.subTest(label=label):
                self.setUp()
                original = self.podman.inspect_json
                def inspect(container):
                    info = original(container)
                    if label == 'missing timeout':
                        info['Config'].pop('Timeout', None)
                    elif label == 'wrong timeout':
                        info['Config']['Timeout'] = 0
                    elif label == 'missing monitor':
                        info['State']['ConmonPid'] = 0
                    else:
                        pid = info['State'].get('ConmonPid', 49000)
                        info['State']['ConmonPid'] = pid
                        path = f'/proc/{pid}/' + ('cmdline' if label == 'reused monitor' else 'status')
                        self.host.files[path] = '/bin/sleep\0' if label == 'reused monitor' else 'Name:\tconmon\nState:\tT (stopped)\n'
                    return info
                with mock.patch.object(self.podman, 'inspect_json', side_effect=inspect):
                    with self.assertRaises(container_launch.ContainerLaunchRefused):
                        self.start()
                self.assert_no_delivery()
    @requirements('GL-CUS-2')
    def test_persisted_admission_deadline_cannot_be_extended_by_a_fresh_host_timer(self):
        entry = self.journal.entry(self.token)
        self.journal._write(self.token, {**entry, 'deadline_at_ms': deadline_ms(-1)})
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.start(600)
        self.assertEqual([], self.podman.commands('create'))
        self.assert_no_delivery()

    @requirements('GL-CUS-2')
    def test_successor_timeout_never_exceeds_remaining_admission_or_seven_days(self):
        entry = self.journal.entry(self.token)
        deadline = deadline_ms(4)
        self.journal._write(self.token, {**entry, 'deadline_at_ms': deadline})
        self.start(cr.MAX_TIMEOUT_SECONDS * 2)
        [create] = self.podman.commands('create')
        timeout = int(next(arg.split('=')[1] for arg in create if arg.startswith('--timeout=')))
        self.assertLessEqual(timeout, 4)
        self.assertLessEqual(timeout, cr.MAX_TIMEOUT_SECONDS)
        self.assertEqual(deadline, self.journal.entry(self.token)['deadline_at_ms'])
        self.assertTrue(any(cr.GATE_FILE in call for call in self.podman.calls))

    @requirements('GL-CUS-2')
    def test_enforcement_lost_while_staging_stdin_keeps_the_gate_closed_and_custody_held(self):
        write = self.podman.write_input
        def lose_monitor(args, timeout, raw):
            result = write(args, timeout, raw)
            for path in list(self.host.files):
                if path.endswith('/cmdline'):
                    del self.host.files[path]
            self.podman.stop_does_nothing = self.podman.rm_fails = True
            return result
        with mock.patch.object(self.podman, 'write_input', side_effect=lose_monitor):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.start()
        self.assertTrue(caught.exception.may_exist)
        self.assertFalse(any(cr.GATE_FILE in call for call in self.podman.calls))
        self.assertEqual('stop_failed', self.journal.entry(self.token)['state'])
        self.assertIn(self.token, self.launcher._runtimes)

    @requirements('GL-CUS-2')
    def test_replaced_container_during_stdin_staging_never_opens_the_gate(self):
        write = self.podman.write_input
        def replace_container(args, timeout, raw):
            result = write(args, timeout, raw)
            container = self.podman.find(args[2])
            container.id = 'f' * 64
            self.host.files[f'/proc/{container.conmon_pid}/cmdline'] = (
                f'/usr/bin/conmon\0-c\0{container.id}\0-T\0{container.timeout}\0')
            return result
        with mock.patch.object(self.podman, 'write_input', side_effect=replace_container):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.start()
        self.assertFalse(any(cr.GATE_FILE in call for call in self.podman.calls))

    @requirements('GL-CUS-2')
    def test_monitor_lost_during_start_checks_refuses_before_stdin_bytes(self):
        call = type(self.podman).__call__
        def lose_monitor(engine, args, timeout):
            result = call(engine, args, timeout)
            if 'unshare' in args:
                for path in list(self.host.files):
                    if path.endswith('/cmdline'):
                        del self.host.files[path]
            return result
        with mock.patch.object(type(self.podman), '__call__', lose_monitor):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.start()
        self.assert_no_delivery()


    @requirements('GL-CUS-2')
    def test_delayed_start_reserves_time_inside_the_original_deadline(self):
        now = (time.time_ns() // 1_000_000_000) * 1_000_000_000
        inspect = self.podman.inspect_json
        def delayed(container):
            value = inspect(container)
            value['State']['StartedAt'] = datetime.fromtimestamp(now / 1e9 + 5, timezone.utc).isoformat()
            return value
        call = type(self.podman).__call__
        clock = mock.Mock(return_value=now)
        def engine(podman, args, timeout):
            if args[0] == 'start':
                clock.return_value = now + 5_000_000_000
            return call(podman, args, timeout)
        original_deadline = self.journal.entry(self.token)['deadline_at_ms']
        with mock.patch.object(type(self.podman), '__call__', engine), \
                mock.patch.object(self.podman, 'inspect_json', side_effect=delayed), \
                mock.patch.object(cr.time, 'time_ns', clock):
            try:
                self.start()
            except container_launch.ContainerLaunchRefused as error:
                self.fail(f'a five-second startup inside the deadline must be admitted: {error}')
        self.assertEqual(original_deadline, self.journal.entry(self.token)['deadline_at_ms'])
        self.assertTrue(any(cr.GATE_FILE in call for call in self.podman.calls))

    @requirements('GL-CUS-2')
    def test_expired_engine_timeout_refuses_delivery_before_journal_deadline(self):
        inspect = self.podman.inspect_json
        def expired(container):
            value = inspect(container)
            value['State']['StartedAt'] = datetime.fromtimestamp(
                time.time() - 120, timezone.utc).isoformat()
            return value
        with mock.patch.object(self.podman, 'inspect_json', side_effect=expired):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.start()
        self.assert_no_delivery()
        self.assertEqual({}, self.podman.containers)

    @requirements('GL-CUS-2')
    def test_vm_clock_ahead_and_behind_is_measured_and_excess_skew_refused(self):
        for skew in (1, -1, 30, -30):
            with self.subTest(skew=skew):
                self.setUp()
                now = (time.time_ns() // 1_000_000_000) * 1_000_000_000
                inspect = self.podman.inspect_json
                def shifted(container):
                    value = inspect(container)
                    value['State']['StartedAt'] = datetime.fromtimestamp(
                        now / 1e9 + skew, timezone.utc).isoformat()
                    return value
                with mock.patch.object(self.host, 'time_ms', create=True,
                                       return_value=now / 1e6 + skew * 1000) as sample, \
                        mock.patch.object(cr.time, 'time_ns', return_value=now), \
                        mock.patch.object(self.podman, 'inspect_json', side_effect=shifted):
                    if abs(skew) > 2:
                        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                            self.start()
                        self.assertIn('clock skew', str(caught.exception))
                        self.assert_no_delivery()
                    else:
                        try:
                            self.start()
                        except container_launch.ContainerLaunchRefused as error:
                            self.fail(f'bounded VM offset must be accounted for: {error}')
                        self.assertTrue(any(cr.GATE_FILE in call for call in self.podman.calls))
                    self.assertTrue(sample.called, 'must sample the engine clock, including behind-host cases')

    @requirements('GL-CUS-2')
    def test_assertions_document_describes_never_run_timeout_as_zero(self):
        from tests.support import REPOSITORY_ROOT
        text = (Path(REPOSITORY_ROOT).parents[1] / 'docs/requirements/s26/assertions-u5.md').read_text()
        self.assertIn('never-run containers report Config.Timeout 0', text)

    @requirements('GL-CUS-2')
    def test_vm_clock_reader_is_bound_read_only_and_rejects_unreadable_samples(self):
        runner = mock.Mock(return_value=cr.PodmanResult(0, '1800000000.125000000\n', ''))
        reader = cr.MachineHostFiles(runner, 'cocolo-test-vm', timeout=3)
        self.assertEqual(1800000000125, reader.time_ms())
        runner.assert_called_once_with(['machine', 'ssh', 'cocolo-test-vm', 'date +%s.%N'], 3)
        for result in (cr.PodmanResult(0, 'nan', ''), cr.PodmanResult(0, '', ''),
                       cr.PodmanResult(125, '1800000000.125', 'unavailable')):
            with self.subTest(result=result):
                runner.return_value = result
                with self.assertRaises(cr.HostUnreadable):
                    reader.time_ms()

    @requirements('GL-CUS-2')
    def test_startup_beyond_reserved_allowance_refuses_without_extending_deadline(self):
        now = (time.time_ns() // 1_000_000_000) * 1_000_000_000
        inspect = self.podman.inspect_json
        def delayed(container):
            value = inspect(container)
            value['State']['StartedAt'] = datetime.fromtimestamp(now / 1e9 + 20, timezone.utc).isoformat()
            return value
        original_deadline = self.journal.entry(self.token)['deadline_at_ms']
        call = type(self.podman).__call__
        clock = mock.Mock(return_value=now)
        def engine(podman, args, timeout):
            if args[0] == 'start':
                clock.return_value = now + 20_000_000_000
            return call(podman, args, timeout)
        with mock.patch.object(type(self.podman), '__call__', engine), \
                mock.patch.object(self.podman, 'inspect_json', side_effect=delayed), \
                mock.patch.object(cr.time, 'time_ns', clock):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.start()
        self.assert_no_delivery()
        self.assertEqual(original_deadline, self.journal.entry(self.token)['deadline_at_ms'])


@requirements('GL-CUS-1', why_not_scenario='Real journal and sealed transport, synthetic container and host helper.')
class CompositeCustodyTests(unittest.TestCase):
    def setUp(self):
        from tests import test_golive_transport as transport
        transport.TransportTests.setUp(self)
        self.start = lambda: transport.TransportTests.start(self)

    def test_recovery_cannot_erase_a_concurrent_prepare(self):
        from codex_agents import runner_proc as rp
        a = self.start()
        self.enterContext(mock.patch.object(rp, '_pending_changes', {}))
        g = rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
        g._custody_writer = a._record_helper
        self.addCleanup(rp._complete_change, g)
        a._record_helper(g.record())
        self.journal.stopping(self.token)
        self.journal.stopped(self.token, True, 'synthetic death')
        def interleave(data):
            self.assertTrue(rp._prepare_change(g))
            return [], []
        with mock.patch.object(rp, 'release_check', side_effect=interleave):
            self.assertFalse(self.journal.recover_helpers(self.token))
        self.assertTrue(self.journal.entry(self.token)['helpers']['record']['groups'][0]['publication_pending'])
        self.assertFalse(self.journal.custody_closed(self.token))
        rp._complete_change(g)
        a.close()

    def test_failed_popen_completes_helper_intent(self):
        from codex_agents import runner_proc as rp
        from tests.test_golive_transport import REAL_PROC_GROUP
        self.factory.side_effect = REAL_PROC_GROUP
        with mock.patch.object(rp.subprocess, 'Popen', side_effect=OSError('fork refused')):
            with self.assertRaises(OSError):
                self.start()
        self.assertEqual('gone', self.journal.entry(self.token)['helpers']['state'])
        self.assertTrue(self.journal.custody_closed(self.token))

    def test_crash_at_each_boundary_with_domains_varied_independently(self):
        a = self.start()
        entry = self.journal.entry(self.token)
        self.assertEqual('runner', entry['labels']['cocolo.kind'])
        self.assertIn('helpers', entry, 'composite custody must be durable in the launch journal')
        for container in (False, True):
            for helper in (False, True):
                with self.subTest(container=container, helper=helper):
                    self.journal._write(self.token, {**entry, 'container_gone': container,
                        'state': 'gone' if container and helper else 'stop_failed',
                        'helpers': {'state': 'gone' if helper else 'pending', 'record': None}})
                    self.assertEqual(container and helper, self.journal.custody_closed(self.token))
        self.journal._write(self.token, entry)
        a.proc.gone = False
        self.assertFalse(a.close())
        self.assertFalse(self.journal.custody_closed(self.token))
        a.proc.gone = True
        self.assertTrue(a.close())
        self.assertTrue(self.journal.custody_closed(self.token))

    def test_identity_is_durable_before_input_gate(self):
        call = type(self.podman).__call__
        def check(engine, args, timeout):
            if cr.GATE_FILE in args:
                entry = self.journal.entry(self.token)
                self.assertTrue(entry['container_id'], 'container ID missing before task gate')
                self.assertTrue(entry['cgroup_path'], 'cgroup missing before task gate')
            return call(engine, args, timeout)
        with mock.patch.object(type(self.podman), '__call__', check):
            self.start()

    @requirements('GL-CUS-7')
    def test_host_reboot_never_proves_container_death(self):
        from codex_agents import runner_proc
        self.start()
        self.assertTrue(callable(getattr(self.journal, 'recover_helpers', None)), 'durable helper recovery missing')
        self.journal.helpers(self.token, 'recorded', {'version': 1, 'boot': 'linux:old',
            'groups': [{'leader': {'pid': 41001, 'birth': 'old'}, 'descendants': []}]})
        with mock.patch.object(runner_proc, 'boot_id', return_value='linux:new'), \
                mock.patch.object(runner_proc, '_record', return_value=None):
            self.journal.recover_helpers(self.token)
        self.assertEqual('gone', self.journal.entry(self.token)['helpers']['state'])
        self.assertFalse(self.journal.custody_closed(self.token))


@requirements('GL-CUS-7', why_not_scenario='Unreadable evidence copy failures use disposable files.')
class UnreadableEvidenceTests(unittest.TestCase):
    def setUp(self):
        from codex_agents import runner, runner_proc
        root = Path(private_folder(self))
        project, state = root / 'project', root / 'state'
        project.mkdir()
        state.mkdir(mode=0o700)
        self.r = owner_runner(project, runner.load_policy(), state, out=io.StringIO())
        self.r.log_event = mock.Mock()
        self.enterContext(mock.patch.object(runner_proc, '_owned', {}))
        self.path = self.r.state_dir / 'custody.json'
        self.path.write_bytes(b'{unreadable original')

    def test_injected_copy_failure_never_replaces_the_unreadable_record(self):
        from codex_agents import runner, runner_proc

        def exercise():
            with mock.patch.object(runner.orch_records, 'atomic_write', side_effect=OSError('copy failed')), \
                    mock.patch.object(runner_proc, 'set_journal') as writer, \
                    mock.patch.object(runner_proc, 'restore'):
                with self.assertRaisesRegex(OSError, 'custody evidence could not be preserved'):
                    self.r._restore_custody()
            self.assertFalse(any(c.args == (self.r._write_custody,) for c in writer.call_args_list),
                             'failed preservation must not install a replacement writer')

        exercise_owner_run(self.r, exercise)
        self.assertEqual(b'{unreadable original', self.path.read_bytes())

    def test_failed_copy_leaves_no_empty_evidence_file(self):
        from codex_agents import runner

        def exercise():
            with mock.patch.object(runner.orch_records, 'atomic_write', side_effect=OSError('copy failed')):
                with self.assertRaisesRegex(OSError, 'custody evidence could not be preserved'):
                    self.r._keep_unreadable_custody()

        exercise_owner_run(self.r, exercise)
        self.assertEqual([], list(self.r.state_dir.glob('custody.unreadable-*')))
        self.assertEqual(b'{unreadable original', self.path.read_bytes())
        self.assertEqual([], list(self.r.state_dir.glob('.custody.unreadable-*.tmp')))

    def test_two_copies_in_one_second_get_distinct_names(self):
        from codex_agents import runner

        def exercise():
            with mock.patch.object(runner, 'datetime') as date:
                date.now.return_value.strftime.return_value = 'same-second'
                self.r._keep_unreadable_custody()
                self.r._keep_unreadable_custody()

        exercise_owner_run(self.r, exercise)
        copies = list(self.r.state_dir.glob('custody.unreadable-*'))
        self.assertEqual(2, len(copies))
        self.assertTrue(all(p.read_bytes() == self.path.read_bytes() for p in copies))
        self.assertEqual([], list(self.r.state_dir.glob('.custody.unreadable-*.tmp')))


@requirements('GL-CUS-1', 'GL-CUS-10', why_not_scenario='Interruptions at real launcher boundaries use only the synthetic engine.')
class InterruptedCompositeTests(CompositeCustodyTests):
    def test_failed_identity_write_never_delivers_task(self):
        with mock.patch.object(self.journal, 'started', side_effect=OSError('disk full')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.start()
        self.assertFalse(any(cr.GATE_FILE in call for call in self.podman.calls))

    def test_crash_after_create_keeps_intent_and_cannot_settle(self):
        from codex_agents.launch_journal import JournalError
        call = type(self.podman).__call__
        def crash(engine, args, timeout):
            result = call(engine, args, timeout)
            if args[0] == 'create':
                raise SystemExit('crash after create')
            return result
        with mock.patch.object(type(self.podman), '__call__', crash), self.assertRaises(SystemExit):
            self.start()
        self.assertFalse(self.journal.custody_closed(self.token))
        self.assertEqual('intent', self.journal.entry(self.token)['state'])
        with self.assertRaises(JournalError):
            self.journal.settled(self.token, 'released')
        with self.assertRaises(JournalError):
            self.journal.remove(self.token)

    def test_helper_fork_window_never_reports_gone(self):
        self.factory.side_effect = OSError('fork may have happened')
        with self.assertRaises(OSError):
            self.start()
        self.assertFalse(self.adapter.successor_allowed)
        self.assertEqual('pending', self.journal.entry(self.token)['helpers']['state'])
        self.assertFalse(self.journal.custody_closed(self.token))

    def test_helper_unknown_keeps_login_network_and_one_container_stop(self):
        a = self.start()
        lease = mock.Mock()
        self.launcher.runtime._login_leases[a._started.name] = lease
        network = mock.Mock()
        network.data = {'phase': 'prepared', 'project': self.launcher.runtime.project_id,
                        'token': self.token, 'owner_id': 'synthetic-owner'}
        network.runtime = self.launcher.runtime
        network.read_record.return_value = dict(network.data)
        network.manager.authority_dir = str(Path(self.workspace).parent / 'network-authority')
        network.release.return_value = True
        self.launcher._network_runs[self.token] = network
        a.proc.gone = False
        self.assertFalse(a.close())
        lease.finish.assert_not_called()
        self.assertIn(self.token, self.launcher._network_runs)
        stops = len(self.podman.commands('stop'))
        a.proc.gone = True
        self.assertTrue(a.close())
        self.assertEqual(stops, len(self.podman.commands('stop')))
        lease.finish.assert_called_once_with(gone=True)

    def test_failed_helper_scan_publication_preserves_pending_record(self):
        from codex_agents import runner_proc as rp
        from tests.test_golive_helper_custody import HelperCustodyTests
        # This crash deliberately never completes its operation. Keep its writer
        # local to the fixture, whose launch entry is removed during cleanup.
        self.enterContext(mock.patch.object(rp, '_pending_changes', {}))
        a = self.start()
        from tests.test_golive_transport import REAL_PROC_GROUP
        with mock.patch.object(rp, "ProcGroup", REAL_PROC_GROUP):
            g = HelperCustodyTests.live_group(self)
        g.parent, g.boot = {'pid': 40001, 'birth': 'runner'}, 'linux:same'
        g._custody_writer = a._record_helper
        self.assertTrue(rp._prepare_change(g))
        data = self.journal.entry(self.token)['helpers']['record']
        self.assertTrue(data['groups'][0]['publication_pending'])
        with mock.patch.object(rp, '_record', return_value=None), \
                mock.patch.object(rp, '_gone', return_value=True), \
                mock.patch.object(rp.process_tree, 'group_empty', return_value=True), \
                mock.patch.object(rp.process_tree, 'process_table', return_value={}), \
                mock.patch.object(rp, 'boot_id', return_value='linux:same'):
            self.assertFalse(self.journal.recover_helpers(self.token))


@requirements('GL-CUS-7', why_not_scenario='Force a random-name collision while preserving both evidence files.')
class CopyCollisionTests(UnreadableEvidenceTests):
    def test_random_name_collision_cannot_overwrite_prior_copy(self):
        from codex_agents import runner

        def exercise():
            with mock.patch.object(runner, 'datetime') as date, \
                    mock.patch.object(runner.secrets, 'token_hex', return_value='same'):
                date.now.return_value.strftime.return_value = 'same-second'
                self.r._keep_unreadable_custody()
                self.path.write_bytes(b'second unreadable')
                self.r._keep_unreadable_custody()

        exercise_owner_run(self.r, exercise)
        self.assertEqual({b'{unreadable original', b'second unreadable'},
            {p.read_bytes() for p in self.r.state_dir.glob('custody.unreadable-*')})


@requirements('GL-CUS-1', why_not_scenario='Independent orphan runtime may stop a runner container but cannot release composite leases.')
class OrphanLeaseTests(unittest.TestCase):
    def test_container_only_lease_can_finish_after_its_journal_entry_is_removed(self):
        from tests.test_s26_container_dispatch import DispatchTests, ClaudeAdapter
        fixture = DispatchTests('test_probe_finishes_lease_after_hm1_orphan_removal')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        started = fixture.start(ClaudeAdapter())
        runtime = fixture.launcher.runtime_of(started)
        lease = runtime._login_leases[started.name]
        fixture.journal.remove(started.token)
        with mock.patch.object(runtime, 'gone', return_value=cr.StopResult('gone', 'OS proof')):
            self.assertTrue(runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path),
                            'absent-by-construction helpers must not hold a container-only lease')
        self.assertFalse(lease.active)
        self.assertNotIn(started.name, runtime._login_leases)
        self.assertNotIn(started.name, runtime._login_kinds)

    def test_container_only_helper_domain_is_closed_but_missing_entry_is_unknown(self):
        launcher = fake_launcher(self)
        token = write_intent(launcher)
        self.assertTrue(self.journal.recover_helpers(token), 'no helper domain was ever recorded')
        self.assertFalse(self.journal.custody_closed(token), 'container death is still required')
        self.assertFalse(self.journal.recover_helpers('lnc_' + '0' * 32))

    def test_recorded_unreadable_helper_domain_keeps_lease_after_container_death(self):
        from tests.test_golive_transport import TransportTests
        TransportTests.setUp(self)
        adapter = TransportTests.start(self)
        started = adapter._started
        runtime = self.launcher.runtime_of(started)
        lease = mock.Mock()
        runtime._login_leases[started.name] = lease
        self.journal.helpers(self.token, 'recorded', {'unreadable': True})
        self.journal.stopping(self.token)
        self.journal.stopped(self.token, True, 'container death proven')
        self.assertFalse(self.journal.recover_helpers(self.token))
        with mock.patch.object(runtime, 'gone', return_value=cr.StopResult('gone', 'OS proof')):
            self.assertFalse(runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path))
            # Losing the entire composite record must also keep its lease held.
            self.addCleanup(self.journal._write, self.token, self.journal.entry(self.token))
            (self.journal.directory / (self.token + '.json')).write_bytes(b'{unreadable')
            self.assertFalse(runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path))
        lease.finish.assert_not_called()
        self.assertIs(lease, runtime._login_leases[started.name])

    def test_runner_stop_without_composite_journal_keeps_login_lease(self):
        launcher = fake_launcher(self)
        runtime = launcher.runtime
        lease = mock.Mock()
        runtime._login_leases['orphan-runner'] = lease
        with mock.patch.object(runtime, '_stop', return_value=cr.StopResult('gone', 'fixture proof')), \
                mock.patch.object(runtime, 'recover_login') as recover:
            result = runtime.stop('orphan-runner', labels={cr.KIND_LABEL: cr.RUNNER_KIND})
        self.assertTrue(result.gone)
        lease.finish.assert_not_called()
        recover.assert_not_called()


@requirements('GL-CUS-1', why_not_scenario='Direct lease completion uses synthetic death proof and guards.')
class DirectLeaseGuardTests(unittest.TestCase):
    @contextmanager
    def _lease_runtime(self):
        # Sequential rows need a fresh launcher but must not outlive each other.
        fixture = unittest.TestCase()
        try:
            yield fake_launcher(fixture).runtime
        finally:
            self.assertTrue(fixture.doCleanups(), 'lease fixture cleanup failed')

    def test_finish_and_stop_require_guard_unless_explicit_run_kind(self):
        from tests import helper_pins
        enclosing = helper_pins._fixture_users.copy()
        for method in ('finish_login_lease', 'stop'):
            for kind, guard, expected in ((cr.RUNNER_KIND, None, False), (None, None, False),
                    (cr.RUN_KIND, None, True), (cr.RUN_KIND, False, True),
                    (cr.RUNNER_KIND, False, False), (cr.RUNNER_KIND, True, True), (None, False, False)):
                with self.subTest(method=method, kind=kind, guard=guard), self._lease_runtime() as runtime:
                    lease = mock.Mock()
                    runtime._login_leases['fixture'] = lease
                    if kind is not None:
                        runtime._login_kinds['fixture'] = kind
                    if guard is not None:
                        runtime.custody_guard = lambda ref: guard
                    with mock.patch.object(runtime, '_stop', return_value=cr.StopResult('gone', 'fixture')), \
                            mock.patch.object(runtime, 'gone', return_value=cr.StopResult('gone', 'fixture')), \
                            mock.patch.object(runtime, 'recover_login', return_value=()):
                        getattr(runtime, method)('fixture')
                    self.assertEqual(expected, lease.finish.called)
                    self.assertEqual(not expected, 'fixture' in runtime._login_leases)
                self.assertEqual(enclosing, helper_pins._fixture_users)

    def test_every_kind_label_and_guard_outcome_agree(self):
        from tests import helper_pins
        enclosing = helper_pins._fixture_users.copy()
        for kind in (None, cr.RUN_KIND, cr.RUNNER_KIND, 'unknown'):
            for label in (None, cr.RUN_KIND, cr.RUNNER_KIND, 'unknown'):
                for guard in (None, False, True):
                    for method in ('stop', 'finish_login_lease'):
                        with self.subTest(kind=kind, label=label, guard=guard, method=method), self._lease_runtime() as runtime:
                            lease = mock.Mock()
                            runtime._login_leases['fixture'] = lease
                            if kind is not None:
                                runtime._login_kinds['fixture'] = kind
                            if guard is not None:
                                runtime.custody_guard = lambda ref: guard
                            labels = {} if label is None else {cr.KIND_LABEL: label}
                            expected = (kind if kind is not None else label) == cr.RUN_KIND or guard is True
                            with mock.patch.object(runtime, '_stop', return_value=cr.StopResult('gone', 'fixture')), \
                                    mock.patch.object(runtime, 'gone', return_value=cr.StopResult('gone', 'fixture')), \
                                    mock.patch.object(runtime, 'recover_login', return_value=()):
                                if method == 'stop':
                                    runtime.stop('fixture', labels=labels)
                                else:
                                    import inspect
                                    kwargs = {'labels': labels} if 'labels' in inspect.signature(runtime.finish_login_lease).parameters else {}
                                    runtime.finish_login_lease('fixture', **kwargs)
                            self.assertEqual(expected, lease.finish.called)
                        self.assertEqual(enclosing, helper_pins._fixture_users)
