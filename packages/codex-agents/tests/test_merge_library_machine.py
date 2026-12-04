"""TF-18/19: generated action sequences, real library, modeled persistence, one oracle."""
import errno
import unittest
from dataclasses import replace

from hypothesis import settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from codex_agents import merge_library as ml
from test_framework import requirements
from tests.merge_library_disk import MemoryDisk, ModelCrash
from tests.merge_library_support import (Fixture, ReplayPoint, check_end_state, observed_tree, replay_points,
                                         snapshot_fault)


class MergeMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.f = Fixture()
        self.batch = self.f.batch({'a.txt': b'generated child'})
        self.disk = self.f.disk = MemoryDisk(self.f.root)
        self.test = unittest.TestCase()
        self.last = None
        self.fired_call = self.fault = None
        self.action_kind = 'forward'
        self.operation_name = 'land'
        # Independent expected operation maps, never obtained from the row/report.
        self.f.operation_before = dict(self.f.before)
        self.undo_start = None
        # Independent start tree of each forward landing, by batch number (ML-13 undo target).
        self.forward_starts = {}

    def rows(self):
        return ml.history(self.f.project, self.f.private, hook=self.disk)

    def invoke(self, action, data, mode, *, operation='land'):
        self.operation_name = operation
        import copy
        self.fired_call = self.fault = None
        probe = copy.deepcopy(self.disk)
        probe.calls = []
        action(probe)
        points = replay_points(probe.calls, self.f, lambda call: call.operation in (
            'fsync', 'fullfsync', 'sqlite_commit', 'sqlite_write', 'write', 'mkdir',
            'rmdir', 'unlink', 'exchange', 'rename_noreplace'))
        if mode == 'normal' or not points:
            self.last = action(self.disk)
            return
        key, _ = data.draw(st.sampled_from(points), label='persistence_boundary')
        def inject(call):
            snapshot_fault(self.f, call)
            self.fired_call = call
            self.fault = errno.EIO if mode == 'EIO' else 'power_loss'
            if mode == 'power_loss':
                self.disk.crash(power_loss=True)
                raise ModelCrash()
            raise OSError(errno.EIO, 'generated EIO at persistence boundary')
        point = ReplayPoint(key, self.f, inject)
        def hook(call):
            point(0, call)
            return self.disk(call)
        try:
            self.last = action(hook)
        except ModelCrash:
            self.disk.resume()
            self.fired_call = self.fault = None
            self.last = ml.recover(self.f.project, self.f.private, hook=self.disk)
        point.assert_fired(self.test)
        self.check_operation_report()

    def check_operation_report(self):
        reports = self.last if isinstance(self.last, tuple) else (self.last,) if self.last is not None else ()
        rows = self.rows()
        for report in reports:
            row = next((r for r in rows if r.batch_no == report.batch_no), None)
            # Recovery can report several historical terminal rows. A later
            # durable operation owns today's tree; its endpoint still comes
            # from the independent start/target maps, never from observed bytes.
            previous = getattr(self.f, 'terminal_tree', None)
            if row and rows and row.batch_no < rows[-1].batch_no:
                latest = rows[-1]
                self.test.assertIn(latest.state, ('landed', 'reverted', 'undone', 'resolved'))
                direction = 'undoing' if latest.kind == 'undo' else 'forward'
                self.f.terminal_tree = (self.f.operation_target(self.batch, direction) if latest.state == 'landed'
                                        else self.f.operation_start(self.batch, direction))
            try:
                check_end_state(self.test, self.f, self.batch, report,
                                kind='undoing' if row and row.kind == 'undo' else 'forward' if row else self.action_kind,
                                call=self.fired_call, fault=self.fault, action=self.operation_name)
            finally:
                if previous is None:
                    self.f.__dict__.pop('terminal_tree', None)
                else:
                    self.f.terminal_tree = previous


    @precondition(lambda self: not self.rows() or self.rows()[-1].state == 'reverted')
    @rule(data=st.data(), mode=st.sampled_from(('normal', 'EIO', 'power_loss')), checks=st.booleans())
    def land(self, data, mode, checks):
        self.f.operation_before = self.disk.snapshot(self.f.project, control=False)
        self.undo_start = None
        self.action_kind = 'forward'
        policy = replace(self.f.policy, checks=lambda project: checks)
        start = self.f.operation_before
        try:
            self.invoke(lambda hook: self.f.land(self.batch, hook=hook, policy=policy), data, mode)
        finally:
            for row in self.rows():
                if row.kind == 'forward':
                    self.forward_starts.setdefault(row.batch_no, start)

    @precondition(lambda self: bool(self.rows()) and self.rows()[-1].state in ('applying', 'needs_owner'))
    @rule(data=st.data(), mode=st.sampled_from(('normal', 'EIO', 'power_loss')))
    def retry(self, data, mode):
        number = self.rows()[-1].batch_no
        self.invoke(lambda hook: ml.retry(self.f.project, self.f.private, number, policy=self.f.policy, hook=hook), data, mode, operation='retry')

    @rule()
    def cancel(self):
        self.fired_call = self.fault = None
        self.operation_name = 'cancel'
        snapshot_fault(self.f, None)
        queued = ml.queue(self.f.project, self.f.private, hook=self.disk)
        if not queued:
            queued = (ml.enqueue(self.f.project, self.f.private, self.batch, policy=self.f.policy, hook=self.disk),)
        self.last = ml.cancel(self.f.project, self.f.private, queued[-1].ticket, hook=self.disk)

    @precondition(lambda self: bool(self.rows()) and self.rows()[-1].kind == 'forward' and self.rows()[-1].state == 'landed')
    @rule(data=st.data(), mode=st.sampled_from(('normal', 'EIO', 'power_loss')))
    def undo(self, data, mode):
        number = self.rows()[-1].batch_no
        self.undo_start = self.disk.snapshot(self.f.project, control=False)
        self.f.operation_before = self.undo_start
        self.f.undo_target = self.forward_starts[number]
        self.action_kind = 'undoing'
        self.invoke(lambda hook: ml.undo(self.f.project, self.f.private, number, hook=hook), data, mode, operation='undo')

    @rule()
    def crash(self):
        self.operation_name = 'recover'
        self.fired_call = self.fault = None
        self.disk.crash()
        self.last = ml.recover(self.f.project, self.f.private, hook=self.disk)

    @rule()
    def recover(self):
        self.operation_name = 'recover'
        self.fired_call = self.fault = None
        self.last = ml.recover(self.f.project, self.f.private, hook=self.disk)

    @invariant()
    def durable_history_and_tree_obey_the_single_checker(self):
        self.check_operation_report()
        rows = self.rows()
        reports = ml.status(self.f.project, self.f.private, hook=self.disk)
        if rows:
            latest = rows[-1]
            report = next(report for report in reports if report.batch_no == latest.batch_no)
            check_end_state(self.test, self.f, self.batch, report,
                            kind='undoing' if latest.kind == 'undo' else 'forward')
        else:
            queued = ml.queue(self.f.project, self.f.private, hook=self.disk)
            # A killed call has no report. Admission is observed independently from queue/history.
            observation = ml.Report(queued[-1].state if queued else 'refused', recorded=False)
            check_end_state(self.test, self.f, self.batch, observation)

    def teardown(self):
        self.f.close()


class _ReplayData:
    """Deterministic stand-in for st.data(): picks one recorded persistence boundary by its stable key."""
    def __init__(self, key):
        self.key = key

    def draw(self, strategy, label=None):
        points = list(strategy.elements)
        chosen = [point for point in points if point[0] == self.key]
        assert len(chosen) == 1, (self.key, [point[0] for point in points])
        return chosen[0]


class TestMergeMachineReplays(unittest.TestCase):
    """Stored falsifying examples, replayed exactly on every run (independent of Hypothesis's database)."""
    WHY = 'Replays a generated sequence through the same modeled disk and single oracle.'

    def replay(self, steps):
        machine = MergeMachine()
        try:
            machine.durable_history_and_tree_obey_the_single_checker()
            for rule, kwargs in steps:
                kwargs = dict(kwargs)
                if 'key' in kwargs:
                    kwargs['data'] = _ReplayData(kwargs.pop('key'))
                getattr(machine, rule)(**kwargs)
                machine.durable_history_and_tree_obey_the_single_checker()
            return machine, machine.rows(), machine.disk.snapshot(machine.f.project, control=False)
        finally:
            machine.teardown()

    @requirements('ML-11', 'ML-14', 'TF-19', why_not_scenario=WHY)
    def test_power_loss_between_the_two_parent_flushes_before_commit_b_is_put_back(self):
        """ML-11/ML-14: power loss after the project folder flush but before the staging folder flush
        (validation, before commit B) leaves the cross-folder exchange torn: a.txt and the staging name
        are one inode (two links). Recovery must still put back the applying landing, and the report
        must never name the lander's own bytes as an owner version (found by Hypothesis 2026-12-04)."""
        key = (('full_flush', 'validation', 'after', 'project', None, None, None), 1)
        machine, rows, tree = self.replay([('land', dict(key=key, mode='power_loss', checks=True))])
        self.assertEqual([(1, 'forward', 'reverted')], [(r.batch_no, r.kind, r.state) for r in rows])
        self.assertEqual(machine.f.before, tree)
        self.assertEqual(1, machine.disk.info(machine.f.project / 'a.txt').st_nlink)

    @requirements('ML-13', 'TF-19', why_not_scenario=WHY)
    def test_undo_of_a_landing_made_on_a_changed_tree_restores_that_landings_start(self):
        """ML-13: undo restores the tree its own landing started from. Landing 4 starts with a.txt
        already new (landing 2 stays landed after its undo 3 was put back by EIO), so undoing 4
        leaves a.txt new; the fixture's first tree is not that landing's start (found 2026-12-04)."""
        mkdir = (('mkdir', 'staging', 'before', 'project/.cocolo/staging/child-1', None, None, None), 1)
        machine, rows, tree = self.replay([
            ('land', dict(data=None, mode='normal', checks=False)),
            ('land', dict(data=None, mode='normal', checks=True)),
            ('undo', dict(key=mkdir, mode='EIO')),
            ('land', dict(data=None, mode='normal', checks=True)),
            ('undo', dict(data=None, mode='normal')),
        ])
        self.assertEqual([(1, 'forward', 'reverted'), (2, 'forward', 'landed'), (3, 'undo', 'reverted'),
                          (4, 'forward', 'undone'), (5, 'undo', 'landed')],
                         [(r.batch_no, r.kind, r.state) for r in rows])
        self.assertEqual(machine.f.expected(machine.batch), tree)

    @requirements('ML-5', 'ML-6', 'ML-12', 'TF-19', why_not_scenario=WHY)
    def test_failure_before_commit_a_never_changes_the_tree(self):
        """ML-5/ML-6/ML-12: an I/O failure before commit A  permits no tree
        change. Landing 1 stays landed after its undo 2 was put back; the failed landing 3 must end reverted(io)
        with a.txt still holding landing 1's bytes, never 'putting back' the batch base over them (found 2026-12-04)."""
        before = (('mkdir', 'staging', 'before', 'project/.cocolo/staging/child-1', None, None, None), 1)
        after = (('mkdir', 'staging', 'after', 'project/.cocolo/staging/child-1', None, None, None), 1)
        machine, rows, tree = self.replay([
            ('land', dict(data=None, mode='normal', checks=True)),
            ('undo', dict(key=before, mode='EIO')),
            ('land', dict(key=after, mode='EIO', checks=False)),
        ])
        self.assertEqual([(1, 'forward', 'landed'), (2, 'undo', 'reverted'), (3, 'forward', 'reverted')],
                         [(r.batch_no, r.kind, r.state) for r in rows])
        self.assertEqual(machine.f.expected(machine.batch), tree)

    @requirements('ML-11', 'ML-19', 'TF-19', why_not_scenario=WHY)
    def test_put_back_done_by_an_earlier_failed_retry_is_flushed_before_reverted_is_committed(self):
        """ML-19/ML-11: retry 2 exchanges a.txt back and fails (EIO) before flushing; retry 3 finds a.txt already
        base and commits `reverted`. That commit must follow a flush of the put-back, so a later power loss cannot
        bring the landing's bytes back under a durable `reverted` row (found 2026-12-04)."""
        exchange = ('project/.cocolo/staging/child-1/e00000', 'project/a.txt', None, None)
        machine, rows, tree = self.replay([
            ('land', dict(key=(('full_flush', 'validation', 'after', 'project', None, None, None), 1),
                          mode='EIO', checks=True)),
            ('retry', dict(key=(('exchange', 'reverse', 'before') + exchange, 1), mode='EIO')),
            ('retry', dict(key=(('exchange', 'reverse', 'after') + exchange, 1), mode='EIO')),
            ('retry', dict(data=None, mode='normal')),
            ('land', dict(key=(('write', 'intake', 'before', 'private/history-probe-a', None, None, None), 1),
                          mode='power_loss', checks=False)),
        ])
        self.assertEqual('reverted', rows[0].state)
        self.assertEqual(machine.f.before, tree)

    @requirements('ML-12', 'ML-14', 'ML-17', why_not_scenario=WHY)
    def test_failed_record_for_an_untouched_tree_is_refused_not_pending(self):
        """ML-12/ML-14: a landing fails before commit A, and the record its put-back would write fails too.
        Nothing is durable and the tree is unchanged, so the report is refused(io), not a 'pending' needs_owner
        that blocks nothing; the next landing is admitted (reduction of a falsifier found 2026-12-04)."""
        f = Fixture()
        try:
            failed = []
            def hook(call):
                if call.when != 'before':
                    return None
                if call.operation == 'mkdir' and call.phase == 'staging' and 'staging' not in failed:
                    failed.append('staging')
                    raise OSError(errno.EIO, 'staging mkdir')
                if call.operation == 'sqlite_write' and failed == ['staging']:
                    failed.append('record')
                    raise OSError(errno.EIO, 'record write')
                return None
            report = f.land(hook=hook)
            self.assertEqual(['staging', 'record'], failed)
            self.assertEqual(('refused', 'io', False), (report.state, report.reason, report.recorded))
            self.assertEqual((), ml.history(f.project, f.private))
            self.assertEqual(f.before, observed_tree(f))
            self.assertEqual('landed', f.land().state)
        finally:
            f.close()

    @requirements('ML-6', 'ML-12', why_not_scenario=WHY)
    def test_failure_before_commit_a_after_stage_does_not_put_back_over_an_owner_edit(self):
        """ML-6/ML-12: stage() leaves a 'staged' admission row; land() reuses it. EIO before commit A makes no
        tree change permitted, so the put-back must not act on that row's raw batch events: a.txt already holds
        the batch's new bytes (owner made the same edit) and must keep them (review round 1, MED)."""
        f = Fixture()
        try:
            batch = f.batch({'a.txt': b'same edit\n'})
            ml.stage(f.project, f.private, batch, policy=f.policy)
            (f.project / 'a.txt').write_bytes(b'same edit\n')
            owner_tree = observed_tree(f)
            fired = []
            def hook(call):
                if call.operation == 'sqlite_commit' and call.phase == 'history' and call.when == 'before' and not fired:
                    fired.append(call)
                    raise OSError(errno.EIO, 'before commit A')
                return None
            report = f.land(batch, hook=hook)
            self.assertTrue(fired)
            self.assertEqual(b'same edit\n', (f.project / 'a.txt').read_bytes())
            self.assertEqual(owner_tree, observed_tree(f))
            self.assertEqual(('reverted', 'io'), (report.state, report.reason))
            self.assertEqual(['reverted'], [r.state for r in ml.history(f.project, f.private)])
        finally:
            f.close()

    @requirements('ML-6', 'ML-12', 'ML-14', why_not_scenario=WHY)
    def test_untouched_record_committed_but_save_raised_is_resolved_as_a_noop(self):
        """ML-6/ML-12: commit A fails (EIO), then the tree-untouched put-back record's SQLite commit lands but the
        save raises (report recorded=False). Recovery must resolve that durable 'applying' row without any tree
        change (review round 1, LOW)."""
        f = Fixture()
        try:
            commits = []
            def hook(call):
                if call.operation == 'sqlite_commit' and call.phase == 'history':
                    if call.when == 'before' and not commits:
                        commits.append('A')
                        raise OSError(errno.EIO, 'before commit A')
                    if call.when == 'after' and commits == ['A']:
                        commits.append('record')
                        raise OSError(errno.EIO, 'after record commit')
                return None
            report = f.land(hook=hook)
            self.assertEqual(['A', 'record'], commits)
            self.assertFalse(report.recorded)
            self.assertEqual(f.before, observed_tree(f))
            self.assertEqual(['applying'], [r.state for r in ml.history(f.project, f.private)])
            ml.recover(f.project, f.private)
            self.assertEqual(f.before, observed_tree(f))
            self.assertEqual(['reverted'], [r.state for r in ml.history(f.project, f.private)])
        finally:
            f.close()

    @requirements('ML-4', 'ML-12', why_not_scenario=WHY)
    def test_probe_leftover_from_a_failed_probe_does_not_block_later_landings(self):
        """ML-4/ML-12: EIO right after the probe's no-replace rename leaves the fixed probe name in CoCoLo's own
        folder. The probe's own leftover (content-checked) must not turn every later landing into an I/O
        failure (found 2026-12-04)."""
        f = Fixture()
        try:
            fired = []
            def hook(call):
                if (call.operation == 'rename_noreplace' and call.when == 'after' and call.phase == 'intake'
                        and not fired):
                    fired.append(call)
                    raise OSError(errno.EIO, 'after probe rename')
                return None
            first = f.land(hook=hook)
            self.assertTrue(fired)
            self.assertEqual('io', first.reason)
            self.assertEqual(f.before, observed_tree(f))
            self.assertEqual('landed', f.land().state)
        finally:
            f.close()


TestMergeMachine = MergeMachine.TestCase
TestMergeMachine.__module__ = __name__
TestMergeMachine.__qualname__ = 'TestMergeMachine'
# Reproducible everywhere (decision: ml-powerloss): the same examples locally, under the runner's profiles and in CI,
# with no replay of a local example database. max_examples still comes from the active profile (100 default/ci).
# Falsifiers found by exploratory random runs are pinned in TestMergeMachineReplays.
TestMergeMachine.settings = settings(settings(), stateful_step_count=8, derandomize=True, database=None)
TestMergeMachine.__requirements__ = ('ML-11', 'ML-12', 'ML-13', 'ML-17', 'ML-19', 'TF-18', 'TF-19')
TestMergeMachine.__why_not_scenario__ = 'Generated action sequences and power loss require volatile/durable disk state and exact persistence boundaries.'
