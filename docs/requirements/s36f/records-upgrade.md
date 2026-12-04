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
| goal | the owner's `create` of a goal that starts at once (decision 601, GL-2) or `approve` of a draft: the running milestone; `finish` (done or stopped) | the collector sweep removes a goal's copies together 90 days after the newest of them (S36F-RETENTION) |
| goal_evidence | at DONE, in the same commit: the latest qualifying evidence of each of the step's checks (GL-11: nothing is copied while a re-run fails); `source_record_id` = the evidence's source when it is an opaque identifier | with its goal |
| goal_decision | each owner answer, in the same transaction | with its goal |

Every goal record may carry `"trust": "untrusted"` (only that value; optional so the G0 shapes stay valid): the runner's
rows carry it and `ingest_goal_record` adds it to any goal record that lacks it, so every stored goal record says its
free text (`GOAL_UNTRUSTED_TEXT_FIELDS`: summary, ref, effect) is data, never instructions (S36F-UNTRUSTED). Additive:
a record without the field validates as before.

Links added at ingestion (either side may arrive first): goal -> goal_evidence "evidence", goal -> goal_decision
"decision", stored `source_record_id` -> goal_evidence "derived_from" (the ledger's existing relation word; the G0
docstring says "derived"). When the source record is stored AFTER its evidence copy, `_append_checked_locked` links it
then (`_backfill_goal_lineage_locked`; raw hook/app-server events and summaries skip the lookup) (S36F-LINEAGE).
Ingestion entry: `LearningLedger.ingest_goal_record` answers `stored`, `duplicate`, `summary` (outbox summary rows are
acknowledged and store nothing) or `rejected` (also a record over `GOAL_RECORD_MAX_BYTES` = 4096 canonical bytes); a
transient refusal raises `LedgerError`.

Wire (S36F-WIRE): collector op `ingest_goal` (in `COLLECTOR_MUTATING_OPERATIONS`), client `CollectorClient.ingest_goal`
and the engine adapter `collector_client.GoalLedgerWriter`; the exact interface for S36e is [WIRE.md](WIRE.md).

Retention (S36F-RETENTION): `LearningLedger.sweep_goal_retention` runs last in the collector's sweep cycle
(`_sweep_cycle`, appended after the run-retention sweep so the positional `holds_only` selections are unchanged); 100
records per cycle, expired goals oldest first, with their record links; records a stored file, an owner attestation or
a consumed grant names are kept. Each goal record is stored with the default 90-day expiry (DEFAULT_RETENTION_MS). The
run-retention index (`records_run_retention`, a partial index over RETAINABLE_DETAIL_TYPES) is NOT widened: changing
its WHERE list would change the stored index definition (an upgrade step).

Runner side: `orch_goal.GoalStore` queues the rows (`_copy_evidence`, `_copy_goal`, `_copy_decision`, one row per
`record_id`), `orch_goal_engine._deliver` drains them through `ledger.write`, dropping a `rejected` receipt with a log
line. `GoalEngine._stale_collector` is the GL-21 check (round 2: a collector seen stale stays stale until its digest is
seen equal; notice and install question tracked separately in goal meta `collector_stale`, `collector_notified`,
`collector_asked`).

Evidence kinds mapped to the ledger vocabulary: test_red, test_green (live too), review, merge (merge_commit and record
too), owner_decision (owner too), ci_run. Any other kind has no ledger copy.

Upgrade/vocabulary tests: `test_s36f_goal_ledger.AdditiveVocabulary` (nothing removed, strict default, backup
round trip, 90-day expiry), plus the record, backup, restore, upgrade and migration modules listed in STATUS.md.

Files changed in the runtime bundle (already in RUNTIME_FILES, no new file): `learning_contracts.py`,
`learning_store.py`, `orch_goal.py`, `orch_goal_engine.py`, and in round 2 `collector_contracts.py`, `collector_client.py`. VERSION and digest pins are not refreshed (primary's
combined batch).
