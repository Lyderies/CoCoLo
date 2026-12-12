"""U11 host-helper residuals, with synthetic kernel identities and durable files."""
import json
from pathlib import Path
import signal
import tempfile
import threading
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import runner, runner_proc as rp


@requirements('GL-CUS-9', why_not_scenario='Synthetic kernel tables isolate identity races without signalling host processes.')
class HelperCustodyTests(unittest.TestCase):
    def group(self, descendants=None, **extra):
        return rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'},
            'descendants': descendants or [], **extra}, boot='linux:same')

    def kernel(self, records, sessions=None):
        self.enterContext(mock.patch.object(rp, '_record', side_effect=lambda pid: records.get(pid)))
        self.enterContext(mock.patch.object(rp, '_gone', side_effect=lambda pid: pid not in records))
        self.enterContext(mock.patch.object(rp.os, 'getsid', side_effect=lambda pid: (sessions or {}).get(pid, pid)))
        self.enterContext(mock.patch.object(rp.os, 'getpgid', side_effect=lambda pid: records.get(pid, (0, pid))[1]))
        self.enterContext(mock.patch.object(rp.process_tree, 'process_table', return_value={p: r[0] for p, r in records.items()}))
        self.enterContext(mock.patch.object(rp, 'boot_id', return_value='linux:same'))
        self.enterContext(mock.patch.object(rp, 'group_pids', return_value=[]))
        self.enterContext(mock.patch.object(rp.process_tree, 'group_empty', return_value=True))

    def test_stale_descendant_entry_never_excludes_a_live_session(self):
        self.kernel({41002: (1, 41002, 'parent', False), 41003: (1, 41002, 'new', False)}, {41003: 41002})
        g = self.group([{'pid': 41002, 'birth': 'parent'}, {'pid': 41003, 'birth': 'stale'}])
        g._adopt({41002: 1, 41003: 1})
        self.assertEqual('new', g.descendants[41003])

    def test_reused_leader_pid_is_recorded(self):
        self.kernel({41002: (1, 41002, 'parent', False), 41001: (41002, 41001, 'new', False)})
        g = self.group([{'pid': 41002, 'birth': 'parent'}])
        g._adopt({41002: 1, 41001: 41002})
        self.assertEqual('new', g.descendants.get(41001))
        self.assertEqual('new', g._identities()[41001])

    def test_uninspectable_member_does_not_fail_whole_scan(self):
        self.kernel({41003: (1, 41002, 'live', False)}, {41003: 41002})
        def sid(pid):
            if pid == 41004:
                raise PermissionError('fixture')
            return 41002
        with mock.patch.object(rp.os, 'getsid', side_effect=sid):
            found = rp._members_of([41002], {41004: 1, 41003: 1})
        self.assertIsInstance(found, dict, 'one unreadable member must not discard verified members')
        self.assertEqual('live', found[41003])
        self.assertFalse(found.complete)

    def live_group(self):
        g = object.__new__(rp.ProcGroup)
        g.pid, g.birth, g.sid = 41001, 'old', 41001
        g.released, g.lost = False, None
        g.tracked, g.uncertain = {41001: 'old', 41002: 'child'}, {}
        g._track_lock = threading.Lock()
        g.exited = lambda: False
        return g

    def test_procgroup_failed_led_scan_regression(self):
        self.kernel({41001: (1, 41001, 'old', False), 41002: (41001, 41002, 'child', False)})
        g = self.live_group()
        with mock.patch.object(rp, '_members_of', return_value=None):
            g._adopt({41001: 1, 41002: 41001})
        self.assertIn(41002, g.uncertain)

    def test_live_group_publication_requires_uncertain(self):
        self.kernel({41001: (1, 41001, 'old', False), 41002: (41001, 41002, 'child', False)})
        g = self.live_group()
        g.parent, g.boot = {'pid': 40001, 'birth': 'runner'}, 'linux:same'
        with mock.patch.object(rp, '_members_of', return_value=None):
            g._adopt({41001: 1, 41002: 41001})
        self.assertIn({'pid': 41002, 'reason': rp._LED_UNREAD}, g.record().get('uncertain', []))

    def test_malformed_records_for_identified_leaders(self):
        self.kernel({})
        for field, bad in [('descendants', 'bad'), ('uncertain', [None]), ('malformed', True)]:
            g = self.group(**{field: bad}) if field != 'descendants' else self.group(bad)
            self.assertEqual(rp.UNKNOWN, g.custody().state)
            self.assertTrue(g.record()['malformed'])

    def test_exited_descendant_group_only_checked(self):
        self.kernel({41003: (1, 41002, 'survivor', False)}, {41003: 41999})
        g = self.group([{'pid': 41002, 'birth': 'exited'}])
        self.assertEqual(rp.LIVE, g.custody().state)
        self.assertEqual('survivor', g.descendants[41003])

    def test_exited_descendant_session_only_checked(self):
        self.kernel({41003: (1, 41999, 'survivor', False)}, {41003: 41002})
        g = self.group([{'pid': 41002, 'birth': 'exited'}])
        self.assertEqual(rp.LIVE, g.custody().state)
        self.assertEqual('survivor', g.descendants[41003])

    def test_incomplete_adoption_keeps_verified_member_and_uncertain_led_ids(self):
        self.kernel({41001: (1, 41001, 'old', False), 41002: (41001, 41002, 'child', False)})
        for g in (self.live_group(), self.group([{'pid': 41002, 'birth': 'child'}])):
            with self.subTest(group=type(g).__name__):
                scan = rp.MemberScan({41003: 'verified'})
                scan.complete = False
                with mock.patch.object(rp, '_members_of', return_value=scan):
                    g._adopt({41001: 1, 41002: 41001, 41003: 1})
                members = g.tracked if isinstance(g, rp.ProcGroup) else g.descendants
                self.assertEqual('verified', members.get(41003))
                self.assertEqual(rp._LED_UNREAD, g.uncertain.get(41002))

    def test_id_absent_incomplete_empty_scan_is_unknown(self):
        self.kernel({})
        scan = rp.MemberScan()
        scan.complete = False
        with mock.patch.object(rp, '_members_of', return_value=scan):
            reason = rp._id_absent(41002, {})
            self.assertIsNotNone(reason)
            self.assertIn('could not be inspected', reason)

    def test_identity_rechecked_between_group_and_pid_signals(self):
        with mock.patch.object(rp, '_same', side_effect=[(1, 41002, 'old', False), None]), \
                mock.patch.object(rp.os, 'killpg') as group, mock.patch.object(rp.os, 'kill') as pid:
            rp._signal_verified(41002, 'old', signal.SIGTERM, group=True)
        group.assert_called_once()
        pid.assert_not_called()


@requirements('GL-CUS-10', why_not_scenario='Crash injection reads durable evidence without launching a process.')
class WriteCustodyTests(unittest.TestCase):
    def test_write_custody_fixtures_do_not_start_host_processes(self):
        with mock.patch.object(rp.subprocess, 'Popen', side_effect=AssertionError('component fixture starts a host process')):
            self.test_crash_between_failed_write_and_retry_keeps_custody()
            self.test_missing_boot_identity_blocks_and_names_owner_step()

    def setUp(self):
        # These publication fixtures describe an empty kernel, never the host's processes.
        self.enterContext(mock.patch.object(rp.process_tree, 'process_table', return_value={}))
        self.enterContext(mock.patch.object(rp.process_tree, 'group_empty', return_value=True))
        self.enterContext(mock.patch.object(rp, '_record', return_value=None))
        self.enterContext(mock.patch.object(rp, '_gone', return_value=True))
        self.enterContext(mock.patch.object(rp, 'boot_id', return_value='linux:same'))
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.r = object.__new__(runner.Runner)
        self.r.project = self.r.state_dir = Path(tmp)
        self.r.log_event = mock.Mock()

    def test_crash_between_failed_write_and_retry_keeps_custody(self):
        old = {'version': 1, 'boot': None, 'groups': []}
        self.r._write_custody(old)
        write = runner.orch_records.atomic_write
        count = 0
        def fail_second(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError('crash before retry')
            return write(*args, **kwargs)
        with mock.patch.object(runner.orch_records, 'atomic_write', side_effect=fail_second):
            try:
                self.r._write_custody({**old, 'groups': [{'pid': 41002}]})
            except OSError:
                pass
        data = json.loads((self.r.state_dir / 'custody.json').read_text())
        self.assertTrue(data.get('pending'), 'failed publication must leave durable uncertainty')
        self.assertTrue(rp.release_check(data)[1])

    def test_missing_boot_identity_blocks_and_names_owner_step(self):
        g = rp.RecordedGroup({'pid': 0}, boot=None)
        with mock.patch.object(rp, 'boot_id', return_value='linux:new'):
            status = g.custody()
        self.assertEqual(rp.UNKNOWN, status.state)
        self.assertIn('release-custody', status.reason)


@requirements('GL-CUS-1', 'GL-CUS-10', why_not_scenario='Interleave publication at synthetic crash boundaries with durable files.')
class InterleavedPublicationTests(WriteCustodyTests):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(rp, '_owned', {}))
        self.enterContext(mock.patch.object(rp, '_journal', self.r._write_custody))
        self.enterContext(mock.patch.object(rp, '_journal_error', None))
        self.enterContext(mock.patch.object(rp, '_pending_changes', {}, create=True))

    def crash_during_scan(self, helper):
        g = rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
        path = self.r.state_dir / ('helper.json' if helper else 'custody.json')
        if helper:
            g._custody_writer = lambda data: runner.orch_records.atomic_write(path, data, durable=True, anchor=self.r.project)
        rp._owned[id(g)] = g
        rp._publish()
        prepare = rp._prepare_change
        def crash(group):
            prepare(group)
            rp._publish()  # another group's publication after prepare, before this scan commits
            raise SystemExit('crash before scan commit')
        with mock.patch.object(rp, '_prepare_change', side_effect=crash), self.assertRaises(SystemExit):
            g._adopt({})
        data = json.loads(path.read_text())
        if helper:
            self.assertTrue(data.get('publication_pending'))
            self.assertEqual(rp.UNKNOWN, rp.RecordedGroup(data, boot='linux:same').custody().state)
        else:
            self.assertTrue(data.get('pending'))
            self.assertTrue(rp.release_check(data)[1])

    def test_helper_interleaved_publication_keeps_crash_hold(self):
        self.crash_during_scan(True)

    def test_runner_interleaved_publication_keeps_crash_hold(self):
        self.crash_during_scan(False)

    def test_prefork_interleaved_publication_keeps_crash_hold(self):
        def crash(*args, **kwargs):
            rp._publish()
            raise SystemExit('crash in fork window')
        with mock.patch.object(rp.subprocess, 'Popen', side_effect=crash), self.assertRaises(SystemExit):
            rp.ProcGroup(['synthetic-helper'])
        data = json.loads((self.r.state_dir / 'custody.json').read_text())
        self.assertTrue(data.get('pending'))
        self.assertTrue(rp.release_check(data)[1])

    def test_failed_prepare_still_adopts_descendants_for_retry(self):
        for live in (False, True):
            with self.subTest(live=live):
                g = HelperCustodyTests().live_group() if live else rp.RecordedGroup(
                    {'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
                g.parent, g.boot = {'pid': 40001, 'birth': 'runner'}, 'linux:same'
                rp._owned.clear()
                rp._owned[id(g)] = g
                records = {41001: (1, 41001, 'old', False), 41003: (41001, 41003, 'escapee', False)}
                with mock.patch.object(rp, '_journal', side_effect=OSError('disk full')), \
                        mock.patch.object(rp, '_record', side_effect=records.get), \
                        mock.patch.object(rp, '_session_members', return_value={}), \
                        mock.patch.object(rp, '_members_of', return_value=rp.MemberScan()):
                    g._adopt({41001: 1, 41003: 41001})
                rp._publish()
                data = json.loads((self.r.state_dir / 'custody.json').read_text())
                self.assertIn({'pid': 41003, 'birth': 'escapee'}, data['groups'][0]['descendants'])
                self.assertFalse(data.get('pending'))

    def test_completed_operation_cannot_clear_another_pending_operation(self):
        for helper in (False, True):
            with self.subTest(helper=helper):
                g = rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
                path = self.r.state_dir / ('helper.json' if helper else 'custody.json')
                if helper:
                    g._custody_writer = lambda data: runner.orch_records.atomic_write(
                        path, data, durable=True, anchor=self.r.project)
                rp._owned.clear()
                rp._owned[id(g)] = g
                self.assertTrue(rp._prepare_change(g))
                self.assertTrue(rp._prepare_change(g))
                rp._complete_change(g)
                data = json.loads(path.read_text())
                self.assertTrue(data.get('publication_pending' if helper else 'pending'))
                with mock.patch.object(runner.orch_records, 'atomic_write', side_effect=OSError('commit failed')):
                    rp._complete_change(g)
                self.assertIn(g, rp._pending_changes, 'failed commit retains its operation')
                data = json.loads(path.read_text())
                self.assertTrue(data.get('publication_pending' if helper else 'pending'))
                rp._publish()
                self.assertNotIn(g, rp._pending_changes)
                self.assertFalse(json.loads(path.read_text()).get('publication_pending' if helper else 'pending'))

    def test_scan_commit_cannot_clear_pending_fork(self):
        g = rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
        rp._owned[id(g)] = g
        self.assertTrue(rp._prepare_change())
        g._adopt({})
        data = json.loads((self.r.state_dir / 'custody.json').read_text())
        self.assertTrue(data.get('pending'))
        rp._complete_change(None)
        self.assertFalse(json.loads((self.r.state_dir / 'custody.json').read_text()).get('pending'))

    def test_sequential_prefork_and_runner_cycles_leave_no_pending_state(self):
        with mock.patch.object(rp, '_start_tracker'), \
                mock.patch.object(rp.subprocess, 'Popen') as popen, \
                mock.patch.object(rp.os, 'getsid', return_value=41001):
            popen.return_value.pid = 41001
            for cycle in range(8):
                g = rp.ProcGroup(['synthetic-helper'])
                g._adopt({})
                data = json.loads((self.r.state_dir / 'custody.json').read_text())
                self.assertFalse(data.get('pending'), cycle)
                self.assertTrue(all(not record.get('publication_pending') for record in data['groups']), cycle)
                self.assertEqual({}, rp._pending_changes, cycle)
                rp._disown(g)

    def test_refused_prefork_prepare_completes_once_and_retry_clears_pending(self):
        for cycle in range(8):
            with mock.patch.object(rp, '_journal', side_effect=OSError('disk full')), \
                    mock.patch.object(rp.subprocess, 'Popen') as popen:
                with self.assertRaises(OSError):
                    rp.ProcGroup(['synthetic-helper'])
                popen.assert_not_called()
            rp._publish()
            self.assertFalse(rp.snapshot().get('pending'), cycle)
            self.assertEqual({}, rp._pending_changes, cycle)

    def test_failed_fork_completes_once_without_clearing_another_pending_fork(self):
        for cycle in range(8):
            self.assertTrue(rp._prepare_change())
            with mock.patch.object(rp.subprocess, 'Popen', side_effect=OSError('fork refused')):
                with self.assertRaises(OSError):
                    rp.ProcGroup(['synthetic-helper'])
            self.assertTrue(rp.snapshot().get('pending'), cycle)
            self.assertEqual([1, 0], rp._pending_changes[None], cycle)
            rp._complete_change(None)
            self.assertFalse(rp.snapshot().get('pending'), cycle)
            self.assertEqual({}, rp._pending_changes, cycle)

    def test_interrupted_composite_fixture_does_not_leak_pending_writer(self):
        from tests.test_golive_custody import InterruptedCompositeTests
        fixture = InterruptedCompositeTests('test_failed_helper_scan_publication_preserves_pending_record')
        try:
            fixture.setUp()
            fixture.test_failed_helper_scan_publication_preserves_pending_record()
        finally:
            fixture.doCleanups()
        self.assertEqual({}, rp._pending_changes, 'crash fixture must isolate its unfinished operation')
        rp._publish()
        self.assertIsNone(rp._journal_error)

    def test_scan_exception_completes_and_retry_reconciles(self):
        for partial in (False, True):
            for live in (False, True):
                with self.subTest(partial=partial, live=live):
                    g = HelperCustodyTests().live_group() if live else rp.RecordedGroup(
                        {'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
                    g.parent, g.boot = {'pid': 40001, 'birth': 'runner'}, 'linux:same'
                    rp._owned.clear()
                    rp._owned[id(g)] = g
                    def fail(group, table):
                        if partial:
                            members = group.tracked if live else group.descendants
                            members[41003] = 'verified'
                        raise OSError('scan interrupted')
                    with self.assertRaises(OSError):
                        rp._custody_scan(fail)(g, {})
                    self.assertEqual({}, rp._pending_changes)
                    data = json.loads((self.r.state_dir / 'custody.json').read_text())
                    self.assertTrue(data['groups'][0].get('uncertain'))
                    if partial:
                        self.assertIn({'pid': 41003, 'birth': 'verified'}, data['groups'][0]['descendants'])
                    self.assertEqual(rp.UNKNOWN, rp.RecordedGroup(data['groups'][0], boot='linux:same').custody(fresh=False).state)
                    g._adopt({})
                    self.assertEqual({}, rp._pending_changes)
                    self.assertFalse(g.record().get('uncertain'))
                    self.assertIsNone(rp._journal_error)

    def test_scan_failure_keeps_an_earlier_leader_uncertainty(self):
        # U11 acceptance correction (confirm 2, SCAN-UNREAD-NO-CLOBBER): a failed scan must not replace an earlier,
        # different uncertainty recorded for the leader, and the next good scan must not clear that earlier reason.
        g = rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
        g.parent, g.boot = {'pid': 40001, 'birth': 'runner'}, 'linux:same'
        rp._owned.clear()
        rp._owned[id(g)] = g
        earlier = 'leader identity could not be proven'
        with g._track_lock:
            g.uncertain[g.pid] = earlier
        def fail(group, table):
            raise OSError('scan interrupted')
        with self.assertRaises(OSError):
            rp._custody_scan(fail)(g, {})
        self.assertEqual(earlier, g.uncertain.get(g.pid))
        rp._custody_scan(lambda group, table: False)(g, {})
        self.assertEqual(earlier, g.uncertain.get(g.pid))
        self.assertEqual({}, rp._pending_changes)

    def test_unexpected_prepare_failure_leaves_no_pending_count(self):
        # U11 acceptance correction (confirm 2, PREPARE-UNCAUGHT-COUNTER): an exception the prepare does not handle
        # propagates, nothing is started or scanned, and the operation's pending count is rolled back.
        g = rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
        g.parent, g.boot = {'pid': 40001, 'birth': 'runner'}, 'linux:same'
        rp._owned.clear()
        rp._owned[id(g)] = g
        with mock.patch.object(rp, '_publication_record', side_effect=KeyError('unexpected')), \
                mock.patch.object(g, '_custody_writer', lambda record: None, create=True):
            with self.assertRaises(KeyError):
                rp._prepare_change(g)
        self.assertNotIn(g, rp._pending_changes)
        with mock.patch.object(rp, '_journal', side_effect=KeyError('unexpected')), \
                mock.patch.object(rp.subprocess, 'Popen') as popen:
            with self.assertRaises(KeyError):
                rp.ProcGroup(['synthetic-helper'])
            popen.assert_not_called()
        self.assertNotIn(None, rp._pending_changes)
        rp._publish()
        self.assertFalse(rp.snapshot().get('pending'))
        # U11 acceptance (D1227): with another operation of the same group still pending, the failed prepare
        # rolls back exactly its own start; the other operation's counts stay and the group stays pending.
        rp._pending_changes[g] = [2, 1]
        with mock.patch.object(rp, '_publication_record', side_effect=KeyError('unexpected')), \
                mock.patch.object(g, '_custody_writer', lambda record: None, create=True):
            with self.assertRaises(KeyError):
                rp._prepare_change(g)
        self.assertEqual([2, 1], rp._pending_changes[g])
        del rp._pending_changes[g]

    def test_disowned_helper_is_never_published_after_close_or_settlement(self):
        from tests.test_golive_custody import CompositeCustodyTests
        fixture = CompositeCustodyTests('test_crash_at_each_boundary_with_domains_varied_independently')
        try:
            fixture.setUp()
            a = fixture.start()
            g = rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
            g._custody_writer = a._record_helper
            rp._owned[id(g)] = g
            def fail(group, table):
                raise OSError('scan interrupted')
            with self.assertRaises(OSError):
                rp._custody_scan(fail)(g, {})
            rp._disown(g)
            self.assertTrue(a.close())
            for settled in (False, True):
                if settled:
                    fixture.journal.settled(fixture.token, 'released')
                rp._publish()
                g._adopt({})
                self.assertEqual('gone', fixture.journal.entry(fixture.token)['helpers']['state'])
                self.assertIsNone(rp._journal_error)
            # The real transport cleanup must not write an already settled entry.
            a._started = None
        finally:
            fixture.doCleanups()

    def test_scan_does_not_republish_completed_record(self):
        g = rp.RecordedGroup({'leader': {'pid': 41001, 'birth': 'old'}}, boot='linux:same')
        rp._owned[id(g)] = g
        with mock.patch.object(rp, '_journal', wraps=self.r._write_custody) as writer:
            g.custody()
        self.assertEqual(2, writer.call_count, 'one prepare and one completion, no redundant caller publication')
