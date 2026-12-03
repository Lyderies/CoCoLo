"""HG-6 (decision 799, owner HG-C = B): CoCoLo closes a leftover orchestration by itself, as interrupted, when it can
prove nothing runs under it. Root cause: an update's takeover left the run's reservation `releasing` and unverified
(hold_unverified_takeover); `_unattended_eligible` counted every non-released reservation, so the idle close was refused
for ever, and the refusal was swallowed by the back-off with no record of why.

Real project store and the real orchestration owner (the B6 fixtures); fixture keys only.
"""
import json
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_b6_unattended_close as b6
from tests import test_record_context as rc

from codex_agents import health_holds
from codex_agents.health_monitor import CheckContext
from codex_agents.orchestration_api import OrchestrationLimits

WHY = b6.WHY
UNVERIFIED = 'a' * 64


class UnverifiedReleasingTests(rc.RecordedContextFixture):
    def setUp(self):
        super().setUp()
        if self.store._orchestration_limits is None:
            self.store._orchestration_limits = OrchestrationLimits(4, 12)

    owner = b6.EligibilityWithRunsTests.owner
    handle = b6.EligibilityWithRunsTests.handle
    snapshot = b6.EligibilityWithRunsTests.snapshot
    past_due = b6.EligibilityWithRunsTests.past_due
    primary_close = b6.EligibilityWithRunsTests.primary_close

    def leave_unverified(self):
        """What an old update's takeover left: the reservation `releasing`, recorded as unverified."""
        db = self.store._connection
        with self.store._transaction():
            db.execute("INSERT INTO takeover_record VALUES(?,?,'0.2.9',?,'0.8.78','complete',1000,1,0)",
                       ('1' * 32, 'a' * 64, 'b' * 64))
            db.execute("UPDATE project_holds SET state='releasing',request_id='lost-1',request_digest=? "
                       "WHERE kind='reservation' AND identity=?", ('c' * 64, self.binding.claim_id))
            db.execute('INSERT INTO takeover_obligations VALUES(?,?,?,?,?,?)',
                       ('reservation', self.binding.claim_id, '1' * 32, 'lost-1', 'unverified', UNVERIFIED))

    def refusal(self):
        row = b6.hold(self.store, self.handle)
        return None if row is None or not row[5] else json.loads(row[5]).get('refused')

    @requirements('HG-6', why_not_scenario=WHY)
    def test_HG_6_an_old_update_leaves_a_releasing_unverified_reservation_and_the_idle_close_now_ends_it(self):
        self.recorded()
        self.leave_unverified()
        self.past_due()
        self.assertEqual(1, self.owner.end_idle(self.fixture.base.stamp))
        self.assertEqual('interrupted', self.snapshot()['status'])
        self.assertEqual(('released', 'interrupted_unattended'), b6.hold(self.store, self.handle)[:2])
        self.assertEqual('closed', b6.state_column(self.store, self.handle))

    @requirements('HG-6', why_not_scenario=WHY)
    def test_HG_6_a_sealed_older_scope_closes_under_its_own_scope(self):
        self.recorded()
        self.leave_unverified()
        self.past_due()
        sealed = self.snapshot()['scope']
        self.assertEqual(1, self.owner.end_idle(self.fixture.base.stamp))
        self.assertEqual(sealed, self.snapshot()['scope'])  # closed with the scope it was sealed under, not today's

    @requirements('HG-6', why_not_scenario=WHY)
    def test_HG_6_a_verified_or_plain_releasing_reservation_is_not_dead_and_stays_open_with_its_reason(self):
        self.recorded()
        with self.store._transaction():  # releasing, but NOT recorded as unverified: a takeover still working on it
            self.store._connection.execute(
                "UPDATE project_holds SET state='releasing',request_id='x-1',request_digest=? "
                "WHERE kind='reservation' AND identity=?", ('c' * 64, self.binding.claim_id))
        self.past_due()
        self.assertEqual(0, self.owner.end_idle(self.fixture.base.stamp))
        self.assertEqual('active', self.snapshot()['status'])
        self.assertEqual('reservation_open', self.refusal())

    @requirements('HG-6', why_not_scenario=WHY)
    def test_HG_6_an_unverified_reservation_whose_run_has_no_terminal_record_is_not_proven_gone(self):
        self.recorded()
        self.leave_unverified()
        with self.store._transaction():
            self.store._connection.execute('PRAGMA foreign_keys=OFF')
            self.store._connection.execute('UPDATE result_reservations SET terminal_record_id=NULL')
        self.past_due()
        self.assertEqual(0, self.owner.end_idle(self.fixture.base.stamp))
        self.assertEqual('active', self.snapshot()['status'])
        self.assertEqual('reservation_open', self.refusal())

    @requirements('HG-6', why_not_scenario=WHY)
    def test_HG_6_a_live_lease_of_the_run_keeps_it_open(self):
        self.recorded()
        self.leave_unverified()
        with self.store._transaction():
            self.store._connection.execute("UPDATE project_holds SET state='held',released_at_ms=NULL,release_kind=NULL "
                                           "WHERE kind='lease' AND identity=?",
                                           (f'{self.binding.run_handle}:{self.binding.attempt}',))
        self.past_due()
        self.assertEqual(0, self.owner.end_idle(self.fixture.base.stamp))
        self.assertEqual('active', self.snapshot()['status'])

    @requirements('HG-6', why_not_scenario=WHY)
    def test_HG_6_the_refusal_reason_is_shown_in_plain_words_by_the_holds_check(self):
        self.recorded()
        with self.store._transaction():
            self.store._connection.execute(
                "UPDATE project_holds SET state='releasing',request_id='x-1',request_digest=? "
                "WHERE kind='reservation' AND identity=?", ('c' * 64, self.binding.claim_id))
        self.past_due()
        self.owner.end_idle(self.fixture.base.stamp)
        import time
        from contextlib import closing
        check = health_holds.HoldsCheck(None, sweep_interval_seconds=60)
        with closing(health_holds.open_reader(self.fixture.directory / 'history.sqlite3')) as reader:
            found = {f.reason_code: f for f in check.check_project(
                reader, self.binding.project_id, CheckContext(time.monotonic() + 5, self.fixture.base.stamp + 1, 60_000),
                self.store._result_key)}
        self.assertIn('orchestration_close_blocked', found)
        text = found['orchestration_close_blocked'].text
        self.assertIn('cannot prove is finished', text)
        self.assertNotIn(self.handle, text)
        self.assertLessEqual(len(text), 240)


if __name__ == '__main__':
    unittest.main()
