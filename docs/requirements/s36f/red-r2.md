# S36f round 2: red observations on f557928e (round 1 head)

Command: `PYTHONPATH=scripts COCOLO_SKIP_REAL_PODMAN=1 $PY -B -m unittest tests.test_s36f_goal_ledger` from
packages/codex-agents, with the round-2 tests added and the runtime at f557928e. 26 tests, failures=9, errors=2:

| Test | Red on f557928e |
| --- | --- |
| DesignIterationOrder.test_a_running_step_proven_done_launches_nothing_more | `[] != ['U-1']` (U-1 launched, then the step went DONE) |
| CollectorWireOp.test_the_op_stores_once_rejects_foreign_or_oversized_records_and_is_scoped | `'ingest_goal' not found in COLLECTOR_MUTATING_OPERATIONS` |
| CollectorWireOp.test_the_client_writer_drains_the_runner_outbox_through_the_op | `ImportError: cannot import name 'GoalLedgerWriter'` |
| EvidenceLineage.test_the_evidence_copy_keeps_its_source | `['evt_unit_1'] != [None]` |
| EvidenceLineage.test_a_source_arriving_after_its_evidence_copy_is_linked | `[('evt_late', 'gev-G-1-E-1', 'derived_from')] != []` (*) |
| KnownStaleStaysStale.test_unreadable_or_absent_digests_never_clear_a_known_stale_collector | `'BLOCKED' != 'TODO'` |
| InstallQuestionAskedWhenCapacityFrees.test_ten_open_questions_defer_the_install_question_until_one_closes | `1 != 0` (no install question after capacity freed) |
| OwnerStartMilestone.test_an_owner_created_goal_writes_its_running_milestone_and_evidence_has_a_parent | `[('goal', 'goal-G-1-running')] != []` |
| GoalRetentionSweep x2 | `AttributeError: 'LearningLedger' object has no attribute 'sweep_goal_retention'` (*) |
| UntrustedGoalText.test_goal_record_free_text_is_labelled_untrusted | ContractError: unknown field `trust` |

(*) With the `trust` field the round-1 validators reject every new fixture row first (`'stored' != 'rejected'`), so these
were also run once with the `trust` field stripped from the fixtures (scratch copy, deleted) to show the red for the
finding itself; the reasons above are from that run.

# Round 3: red on 23001319 (Codex confirm NEW HIGH, wire authorization)

Probe (scratch, real ledger and CollectorServer._dispatch, no socket) with two registered projects A and B and only the
public runtime digest:
- bare `ingest_goal` request naming B's root with a forged `goal_decision` (`answered_by: "owner"`) ->
  `{'ok': True, 'state': 'stored'}` (stored in B as producer lifecycle);
- the same with `answered_by: "agent"` -> `{'ok': True, 'state': 'stored'}`.
The round-3 tests (`GoalDeliveryAuthentication` x3, S36F-WIRE-AUTH) error on 23001319 with
`AttributeError: 'CollectorServer' object has no attribute '_start_goal_delivery'` (no authenticated delivery exists).

# Round 4: red on ab5dbd3c (integration regression)

`install.py verify` refused "learning producer matrix does not match enforced authority" (validation.py:440;
root:test_setup_wizard_direct_f, _j, _m). Cause: S36f added goal, goal_evidence, goal_decision to the lifecycle
producer's rights in `learning_contracts.PRODUCER_AUTHORITY` but not to the shipped declaration
`native-package/.codex/orchestration/config/learning-producers.json`, which the installer compares for equality.
Red: `InstallerProducerMatrix.test_the_shipped_producer_matrix_matches_the_enforced_authority` (S36F-VOCAB) ->
`[] != ['learning producer matrix does not match enforced authority']`. Fix: the declaration gains the same three
types for `lifecycle` (additive; every other producer and type unchanged).
