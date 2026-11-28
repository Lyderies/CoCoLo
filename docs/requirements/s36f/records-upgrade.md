# G5 record vocabulary and upgrade contract

New ledger record types `goal`, `goal_evidence`, `goal_decision` (schema_version 1 each, closed objects) added to
`RECORD_TYPES`, `VALIDATORS` and to the `lifecycle` producer's rights in `PRODUCER_AUTHORITY`. Nothing is removed
or loosened: every earlier type, validator and producer right is unchanged; the default for an unknown type or an
unlisted producer stays refusal. They are stored in the existing `records` and `record_links` tables: ledger schema
stays 19 (`LEDGER_SCHEMA_VERSION`), no migration, no new table or column, so an older ledger opens unchanged and a
ledger holding goal records is read by this version only (an older collector would not know the types; that is why
S36f goes live only with the next installed version).

| Record | Written when (runner outbox) | Retention |
| --- | --- | --- |
| goal | `approve` of a draft; `finish` (done or stopped) | 90 days (the default learning window) |
| goal_evidence | at DONE, in the same commit: the latest qualifying evidence of each of the step's checks (GL-11: nothing is copied while a re-run fails) | 90 days |
| goal_decision | each owner answer, in the same transaction | 90 days |

Not written: the `running` goal record of a goal the owner creates directly. S36d's
`test_outbox_past_500_summarises_then_drains_without_evidence_growth` pins exactly 1,500 outbox rows after `create`, so
`create` cannot queue one. The end record carries the goal id and final state.

Links added at ingestion (either side may arrive first): goal -> goal_evidence "evidence", goal -> goal_decision
"decision", stored `source_record_id` -> goal_evidence "derived_from" (the ledger's existing relation word; the G0
docstring says "derived"). Ingestion entry: `LearningLedger.ingest_goal_record` answers `stored`, `duplicate`, `summary`
(outbox summary rows are acknowledged and store nothing) or `rejected`; a transient refusal raises `LedgerError`.

Runner side: `orch_goal.GoalStore` queues the rows (`_copy_evidence`, `_copy_goal`, `_copy_decision`, one row per
`record_id`), `orch_goal_engine._deliver` drains them through `ledger.write`, dropping a `rejected` receipt with a log
line. `GoalEngine._stale_collector` is the GL-21 check. There is no collector wire op yet: the runner's `ledger` adapter
that calls `ingest_goal_record` through the collector client is runner integration (G3/IP-E) and is not in S36f.

Evidence kinds mapped to the ledger vocabulary: test_red, test_green (live too), review, merge (merge_commit and record
too), owner_decision (owner too), ci_run. Any other kind has no ledger copy.

Upgrade/vocabulary tests: `test_s36f_goal_ledger.AdditiveVocabulary` (nothing removed, strict default, backup
round trip, 90-day expiry), plus the record, backup, restore, upgrade and migration modules listed in STATUS.md.

Files changed in the runtime bundle (already in RUNTIME_FILES, no new file): `learning_contracts.py`,
`learning_store.py`, `orch_goal.py`, `orch_goal_engine.py`. VERSION and digest pins are not refreshed (primary's
combined batch).
