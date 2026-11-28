# S36e assertions

No assertion was changed, added to or removed from any existing test. Each of the nine S36e tests in
`packages/codex-agents/tests/test_orch_16_goal.py` changed only in its decorator: `@unittest.expectedFailure`
became `@requirements(...)`. The header docstring is untouched on purpose, so the line pins of the remaining
pending rows (GL-20, GL-21) in `tests/requirements/s36a.json` stay valid.

Assertions questioned against the design: none. One reading to confirm (design GL-22, lines 227-228):

- `test_GL22_a_coded_refusal_retries_three_times_then_is_a_failure_class` expects exactly three launch attempts
  over five hourly iterations, and `failures[code].count == 3`. The recurring rule (GL-6) fires at a count of 2,
  and its analysis unit would also try to launch (the fake refuses the first ten launches). The engine meets the
  test by (a) counting the failure only when the third refusal ends the retries, three counts at once, and
  (b) holding every launch while any refused unit's wait (`retry_at`) is open, which is 1 h, 2 h, then 4 h after
  the third refusal. A coded refusal is a system-wide condition (billing probe, capacity), so holding all launches
  is consistent with the design; the primary may want it per provider later.

| Test | Old decorator | New decorator |
|---|---|---|
| GL13Handoff x2 | expectedFailure | requirements('GL-13') |
| GL14NoIdleTurns | expectedFailure | requirements('GL-14') |
| GL17Proposals x2 | expectedFailure | requirements('GL-17') |
| GL22Refusals coded refusal | expectedFailure | requirements('GL-6', 'GL-22') |
| GL22Refusals silent refusal | expectedFailure | requirements('GL-22') |
| GL23CrashRecovery x2 | expectedFailure | requirements('GL-23') |

## Round 2 (2026-11-29)

No existing assertion was changed, added to or removed: every G0 test and every round-1 test in
test_s36e_goal_runner.py is unchanged; round 2 only appends new test classes (Round2*). One metadata pin moved:
`tests/requirements/s36a.json`, pending row GL20Outbox.test_GL20_the_outbox_is_capped_at_500_oldest_summarised,
`red_observation.failure_site` orch_goal.py:470 -> orch_goal.py:491 (the same `raise GoalRefused('evidence_cap')` in
`add_evidence`, moved by the new store helpers above it; same exception, message and function; S36f removes the row).

The round-1 reading of GL-22 is withdrawn (global hold, failures counted only at the third refusal). Round 2: every
coded refusal is in the failure history at once; the backoff holds only that unit and other units on the same route
(provider and model), never other routes or recurring analysis, and nothing waits after the terminal failure.

G0 conflict to decide (not changed; listed per the brief). DESIGN-0.4.0-goal-loop.md line 227-228 (GL-22: "a repeat
triggers GL-6") and section 6 "Refusals" ("the code is a failure class, so a repeat triggers the recurring rule"):
- If every refusal is an occurrence for GL-6, the second refusal of one unit inserts the recurring step, its
  analysis unit is launched (and refused by the fake's ten refusals), and the unit is held behind it, so
  `test_GL22_a_coded_refusal_retries_three_times_then_is_a_failure_class` cannot pass:
  old `self.assertEqual(3, len(self.launcher.launches))` -> proposed
  `self.assertEqual(3, len([x for x in self.launcher.launches if x["unit"] == u]))` (and its
  `failure_class` assertion would need the unit to finish its retries while the analysis waits).
- Built instead (G0 passes unchanged): one unit's retries of the same refusal are ONE occurrence for GL-6 (bins
  carry `retries`); `failures[code].count` still counts every refusal (3 in that test). A second occurrence
  (another unit, a reported failure, a later series) triggers GL-6, also after the first unit's retries succeeded
  (test_every_refusal_is_in_the_failure_history_even_when_a_later_try_succeeds).

## Round 3 (2026-11-29, decision 604)

No assertion changed, added to or removed from an existing test (tests/test_orch_16_goal.py untouched; round 1/2
tests in test_s36e_goal_runner.py untouched; round 3 only appends classes Round3*).

Decision 604, fixture only (GL13 255k flake root cause: the fake started every session at FAKE_BASE):
- tests/fixtures/s32/fake_agent.py, old: `base = FAKE_BASE` for every session ->
  new: `base = FAKE_FRESH_BASE` for a session after the first one logged in FAKE_LOG, when FAKE_FRESH_BASE is set
  (unset keeps the old behaviour for every other user of the fake, e.g. the S32 modules).
- tests/goal_runner_support.py `Env.setUp`, old: no FAKE_FRESH_BASE -> new: `FAKE_FRESH_BASE=20000`.
- Proof: gl13-flake.txt, 20 of 20 consecutive GL13 runs green; S36E-15 test pins the fake's behaviour.

Decision 604 (1): the GL-22 reading of round 2 stands (one unit's retry cycle is one occurrence; a later repeat with
the same code within 14 days is the second and inserts step 0). Proof tests Round3Recurring x2 (green already on
268b1f3a, as the reading was built in round 2). The pending-registry pin for GL20 moved again: orch_goal.py:491 -> :496
(same raise in add_evidence, shifted by the create/import helpers).

## Round 4 (2026-11-29, Codex confirm NOT-READY, decision 612)

G0 tests unchanged. Two round-2 tests of S36E-13 are REMOVED because decision 612 withdrew the contract they pinned
(a runner-built `ingest_goal_record(project_id, record)` call and a runner-side set of delivered record ids). Each
removed assertion and its replacement (Round4Ledger, against a fake mirroring S36f's GoalLedgerWriter):

| Removed (test_the_outbox_drains_through_the_ledger_ingestion_entry_once_per_record_id) | Replacement |
|---|---|
| outbox keeps 2 rows while the ingest raises | outbox keeps all 4 rows while the writer raises CollectorTransportError, then CollectorError (test_the_outbox_drains_through_the_injected_writer_and_a_refusal_keeps_the_rows) |
| outbox empty after recovery | same, after the writer answers again |
| calls == [r-1, r-1, r-2] | writer calls == [r-1, r-1, r-1, r-2, r-3, r-4] (one per refusal, then each row once) |
| every call carried project-1 | withdrawn: the writer owns the project binding (S36f), the runner passes only the record |
| write(r-2) again -> {state: duplicate, ok: True} without a call (runner dedupe) | write(r-1) again -> duplicate answered by the writer, the call IS made (7 calls): dedupe stays on the collector side |
| rejected record -> state rejected | rejected row dropped from the outbox with the log line `ledger copy rejected, dropped: r-3` |
| summary row -> {state: summary, ok: True} | summary row leaves the outbox (part of the 4-row drain) |

| Removed (test_delivered_record_ids_are_remembered_within_a_bound) | Replacement |
|---|---|
| remembered ids capped at GOAL_LEDGER_SENT_KEPT | withdrawn with the id memory itself (no runner-side dedupe; its lifetime_caps.json entry runner.py::write removed) |
| a forgotten id is sent again (5 calls) | covered: every write reaches the writer (7 calls above) |
| an answer with no state raises ValueError | test_an_answer_outside_the_contract_keeps_the_row: {ok: true} without a state keeps the row queued |

Removed source, for the record:

```python
    @requirements('S36E-13', 'GL-20')
    def test_the_outbox_drains_through_the_ledger_ingestion_entry_once_per_record_id(self):
        from codex_agents import runner

        class Ingest:
            def __init__(self):
                self.calls, self.fail, self.stored = [], False, set()

            def ingest_goal_record(self, project_id, record):
                self.calls.append((project_id, record['record_id']))
                if self.fail:
                    raise RuntimeError('project binding is not active')
                if record.get('bad'):
                    return {'state': 'rejected'}
                if record.get('summary'):
                    return {'state': 'summary'}
                if record['record_id'] in self.stored:
                    return {'state': 'duplicate'}
                self.stored.add(record['record_id'])
                return {'state': 'stored'}
        self.prepare_goal()
        ingest = Ingest()
        delivery = runner.GoalLedgerDelivery(ingest, 'project-1')
        self.engine = self.make_engine(ledger=delivery)
        self.new_goal(step('S', {'text': 't', 'kind': 'check', 'command': 'c'}))
        with self.store.transaction() as data:
            data['ledger-outbox'] = [{'record_type': 'goal_evidence', 'record_id': 'r-1'},
                                     {'record_type': 'goal_evidence', 'record_id': 'r-2'}]
        ingest.fail = True
        self.engine.iterate()
        self.assertEqual(2, len(self.store._snapshot()['ledger-outbox']))     # a refusal that may pass keeps the rows
        ingest.fail = False
        self.engine.iterate()
        self.assertEqual([], self.store._snapshot()['ledger-outbox'])
        self.assertEqual(['r-1', 'r-1', 'r-2'], [rid for _, rid in ingest.calls])
        self.assertEqual({'project-1'}, {pid for pid, _ in ingest.calls})
        self.assertEqual({'state': 'duplicate', 'ok': True},
                         delivery.write({'record_type': 'goal_evidence', 'record_id': 'r-2'}))
        self.assertEqual(3, len(ingest.calls))                                 # a delivered record_id is not sent again
        self.assertEqual('rejected', delivery.write({'record_type': 'goal', 'record_id': 'r-3', 'bad': True})['state'])
        self.assertEqual({'state': 'summary', 'ok': True},
                         delivery.write({'record_type': 'goal_evidence', 'record_id': 'r-4', 'summary': True, 'count': 3}))


    @requirements('S36E-13')
    def test_delivered_record_ids_are_remembered_within_a_bound(self):
        from codex_agents import runner
        ledger = mock.Mock()
        ledger.ingest_goal_record.return_value = {'state': 'stored'}
        delivery = runner.GoalLedgerDelivery(ledger, 'p')
        with mock.patch.object(runner, 'GOAL_LEDGER_SENT_KEPT', 2):
            for n in range(4):
                delivery.write({'record_id': 'r-%d' % n})
            self.assertEqual(['r-2', 'r-3'], list(delivery._sent))
            delivery.write({'record_id': 'r-0'})                 # forgotten: sent again, and the ledger dedupes it
        self.assertEqual(5, ledger.ingest_goal_record.call_count)
        ledger.ingest_goal_record.return_value = {'nothing': True}
        with self.assertRaises(ValueError):
            delivery.write({'record_id': 'r-9'})

```
