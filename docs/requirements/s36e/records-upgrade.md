# S36e records and upgrade (rounds 1 and 2)

No new file, table, column, schema version, ledger record type or collector op. Additions are optional fields inside
existing rows; a record written by S36d reads unchanged, and the readers that were checked ignore extra keys (core
goal views, backup, restore, `GoalStore.upgrade`). Round 2 fixture: test_s36e_goal_runner.Round2Archive (backup,
restore, current upgrade and legacy upgrade keep every field below byte-for-byte in the records).

- `units.jsonl` rows: optional `refusals` (int 1..3), `retry_at` (epoch seconds; only while a retry is due: removed
  at the terminal failure, so a failed unit holds nothing), `lost` (int 1..2).
- `failures.json`: codes `silent_refusal`, `unit_lost`, and any launcher refusal code (clipped to 80 characters).
  Round 2: a time bin may carry optional `retries` (how many of its `count` were the same unit's retries); old bins
  without it count every event as an occurrence, as before.
- `questions.jsonl`: kind `goal_change` (options approve/decline). Round 2: optional `change` object, the proposal
  to apply on approval: `{"kind":"check","step","text","check_kind","command"?,"record"?}` (round 4: the check kind has its own field) or
  `{"kind":"step","title","order"?,"tags"?,"checks"?:[check id | {text, kind, command?, record?}]}`.
  A round-1 `goal_change` question without `change` is answered with effect `not_applied: no_change_recorded`.
- `decisions.jsonl` (goal): `effect` is now also `applied`, `declined` or `not_applied: <code>`.
- `meta.json`: round 2 adds `proposals` (decided proposal id -> outcome, newest 300) and `commands` (performed goal
  command id -> [state, reason], newest 200); `ids.Q` now carries over to a new goal (question ids never reset,
  because they are shown to the owner as core decisions under that id).
- `goal/proposals.jsonl` rows (core-written, closed by the runner): `state` applied/refused, optional `reason`,
  `outcome: "owner_question"`. Round 2: the row keeps its own `id`; the unit or question it made is `result_id`
  (round 1 overwrote `id`, which the core's P counter reads).
- Core `decisions.jsonl` (round 2): the runner appends one row per open goal question,
  `{"id","text","why","options"?,"ts","source":"goal","goal_id","kind"}` (one O_APPEND line under the records-folder
  flock and the file flock, the core's protocol); the core's views keep only their neutral keys. Answers come from
  the core's owner-only `decision.answer` as before.
- Engine state in memory only: refused-proposal count per session, next idle sweep, result lines waiting for a
  message (newest 200), steps named to split this session; runner: decisions.jsonl stat (round 4: no delivered
  ledger record ids; the collector dedupes). state.json is unchanged.

Backup/restore/upgrade modules run (round 2): test_s36e_goal_runner (Round2Archive), test_core_api_goal (backup,
restore, upgrade), test_s36b_goal_records (upgrade, restore refusal), test_goal_ledger, test_s32_runner_records,
test_s32_runner_lifetime.

Round-1 known edge (crash between deciding a proposal and closing its row) is closed by S36E-6.

Round 3: no new stored field. goal.create / goal.import commands write the same goal records `GoalStore.create` and
`import_markdown` write (now through `_create_into` / `_import_into` in the command's commit) and the same
`meta.commands` entry as the other goal commands.

Round 4: no new stored field; a goal_change check question stores `check_kind` beside `kind: "check"`.
