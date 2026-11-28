# S36e records and upgrade

No new file, table, column, schema version or ledger record type. Additions are optional fields inside existing
rows and free-form values; a record written by S36d reads unchanged, and rows written now read on S36d (extra keys
are ignored by every reader that was checked: core goal views, backup, restore, `GoalStore.upgrade`).

- `units.jsonl` rows: optional `refusals` (int, 1..3), `retry_at` (epoch seconds), `lost` (int, 1..2). A failed unit
  keeps `retry_at` as the launch-hold marker until the time passes; units compact like any finished unit.
- Failure classes (`failures.json`): new codes `silent_refusal` and `unit_lost`, plus whatever coded refusal the
  launcher returns (free text, clipped to 80 characters as before).
- `questions.jsonl`: new question `kind` value `goal_change` (options approve/decline), step id or null. Approving it
  does not yet apply the change; applying an answered goal change belongs to the core/terminal steps (S36g).
- `goal/proposals.jsonl` rows (core-written): the runner now closes a row: `state` is `applied` or `refused`, with
  optional `reason`, `id` (unit or question id) and `outcome: "owner_question"`. The core already treats any
  non-open state as closed and rolls closed rows.
- Engine state kept in memory only (nothing persisted): refused-proposal count per orchestrator session, next idle
  sweep time, new-result lines for the next message.
- Runner: state.json is unchanged. A digest message waits in `held` like any held message.

Backup/restore/upgrade modules run: test_core_api_goal (includes the backup/restore/upgrade test), test_goal_ledger,
test_s36b_goal_records (upgrade), test_s32_runner_records, test_s32_runner_lifetime.

Known edge: the runner decides a proposal in the engine, then closes its row; a crash between the two re-applies that
proposal once at restart (a duplicate unit proposal or question). The engine's own refusals dedupe questions; a
duplicate unit is harmless to correctness but wasteful. A proposal-id stamp on the unit would close it (not built).
