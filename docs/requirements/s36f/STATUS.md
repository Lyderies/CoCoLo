# S36f G5 ledger records, ingestion, outbox drain, stale-collector check

2026-11-29, base 0fb3f9da, branch feat/s36f-goal-ledger (cocolo-s36f). Phase 6 run-ahead, not merged. Goes live only with
the next installed version (IP-E): an older collector does not know the three new record types. No provider CLI, network,
podman, install or push was used; the live ledger and the control project were not touched. VERSION and runtime digest
pins are NOT refreshed (primary's combined batch).

## Requirement evidence

| ID | Green tests | Was red |
| --- | --- | --- |
| GL-20 | six tests in `test_goal_ledger.py`; `GL20Outbox` x2 | S36a pending rows (S36f), markers removed |
| GL-21 | `GL21StaleCollector` | S36a pending row, marker removed |
| S36F-INGEST / S36F-VOCAB / S36F-STALE | `test_s36f_goal_ledger.py` (14 probes) | new, red first against the missing `ingest_goal_record` / stale rules |

Registry: nine rows removed from `tests/requirements/s36a.json`; four remaining pending rows (GL22, GL23) only had
their pinned `failure_site` line numbers moved. New IDs in `tests/requirements/s36f.json`. Catalogue regenerated twice,
byte-identical. Module registered in test-layers, test-stages, test-timings. Lifetime-cap registry has the
`_stale_collector` entry.

## Where things are

- Ledger vocabulary and validators: `codex_agents/learning_contracts.py` (types, closed validators, lifecycle rights).
- Ingestion, links, dedupe: `codex_agents/learning_store.py` (`_link_goal_records_locked`, `ingest_goal_record`). Schema
  stays 19; retention is the default 90 days; duplicate record_id is stored once.
- Runner side: `orch_goal.py` (`_copy_*` outbox rows, queued in the transaction of DONE / approve / finish / answer),
  `orch_goal_engine.py` (`_deliver` drain, `_stale_collector`, `_done` copies proofs, `picked` fallback, `_done` after
  `_launch`).
- Details and the one changed fixture: [assertions.md](assertions.md), [records-upgrade.md](records-upgrade.md).

## Open for the primary

1. No collector wire op yet: the runner's `ledger` adapter that calls `ingest_goal_record` through the collector client is
   runner integration (G3/IP-E). Nothing in S36f's red tests required it.
2. The `running` goal record of an owner-created goal is not queued (S36d's 1,500-row pin forbids a row at `create`);
   approve (drafts) and the end write goal records.
3. `iterate` order changed (`_done` after `_launch`) and `picked` names the first pickable step when nothing launched, so
   two pinned G0 tests could pass; see assertions.md. No assertion was edited.
4. Relation word for evidence -> source record is `derived_from` (existing), not `derived`.

## Validation (named modules, two jobs, 121 s wall, COCOLO_SKIP_REAL_PODMAN=1)

37 modules: the goal modules, the record/ledger/backup/restore/upgrade/migration modules (learning contracts, store,
retention, event/run retention, large project backups, chunk upgrade/membership, source image, project history, history
api, corpus, live, legacy history, admission metadata, collector read scope, runner records, s15 caps, learning
migration, qa upgrade, history service upgrade, s14b upgrade indexes, upgrade handover, analysis, engine) and root
`test_generate_test_metadata`. Result: exit 0, metadata_errors [], budget_failures [], over_budget [], requirement_failures
[]. Ruff clean. Slowest goal module: test_orch_16_goal ~40 s (fixture change adds ~11 s).
