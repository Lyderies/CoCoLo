# S36f G5 ledger records, ingestion, outbox drain, stale-collector check

Branch feat/s36f-goal-ledger (cocolo-s36f), base 0fb3f9da. Phase 6 run-ahead, not merged. Goes live only with the next
installed version (IP-E): an older collector does not know the three record types or the `ingest_goal` op. No provider
CLI, network, podman, install or push was used; the live ledger and the control project were not touched. VERSION and
runtime digest pins are NOT refreshed (primary's combined batch).

- Round 1 (Claude Sonnet, f557928e): types, validators, ingestion, outbox drain, stale check. Codex review NOT-READY
  (reviews/040-s36f-build/RESULT-codex-review.md): 4 HIGH, 3 MED, untrusted labelling unproven.
- Round 2 (Claude Opus, decision 601): every finding fixed with a red test first (red on f557928e: [red-r2.md](red-r2.md)).
- Codex confirm (reviews/040-s36f-build/RESULT-codex-confirm.md): every round-2 finding CLOSED, the four S36d
  expectation changes FAIR; NEW HIGH: `ingest_goal` trusted the request's project_root (a forged owner decision into
  another project with only the public digest).
- Round 3 (Claude Opus): S36F-WIRE-AUTH. The project is derived from the runner's authenticated goal delivery key
  (per-project key issued by the collector, proof in the owner-only goal proof folder; the 0.2.x capability-enrollment
  trust level); other roots, other credentials, key readers without a proof, unsigned requests and replays are refused;
  only owner answers land as goal_decision. Red on 23001319: red-r2.md (round 3 section). Tests:
  GoalDeliveryAuthentication x3; round-2 wire fixtures now sign (one expectation, see assertions.md round 3).

## Round 2: finding -> requirement -> test (all in tests/test_s36f_goal_ledger.py)

| Finding | ID | Test (red on f557928e -> green) |
| --- | --- | --- |
| HIGH engine:510 launch before done | S36F-ORDER | DesignIterationOrder.test_a_running_step_proven_done_launches_nothing_more |
| HIGH store:5212 no collector wire op | S36F-WIRE | CollectorWireOp x2 (op scope/dedupe/size/shape; client writer drains the engine outbox) |
| HIGH goal:229 source dropped; store:11723 no backfill | S36F-LINEAGE | EvidenceLineage x2 |
| HIGH engine:191 unknown digests clear known stale | S36F-STALE-KEEP | KnownStaleStaysStale |
| MED engine:212 ask latched with ten open questions | S36F-ASK-LATER | InstallQuestionAskedWhenCapacityFrees |
| MED goal:429 no running milestone at owner create | S36F-MILESTONE | OwnerStartMilestone x2 (decision 601) |
| MED contracts:2204 no automatic 90-day sweep | S36F-RETENTION | GoalRetentionSweep x3 (incl. through `_sweep_cycle`, past-batch) |
| untrusted labelling unproven | S36F-UNTRUSTED | UntrustedGoalText |
| confirm NEW HIGH: wire authorization | S36F-WIRE-AUTH | GoalDeliveryAuthentication x3 (forgery into another project, child/reader capability, same project runner) |

GL-20 and GL-21 tests (test_goal_ledger.py, test_orch_16_goal.py GL20Outbox/GL21StaleCollector) pass with NO change:
GL20's first test passes under the restored design order because the owner-created goal's running milestone (601) is
the row the outage keeps. `picked` fallback (GL-3) kept.

## Decision 606 (closed)

Decision 601 also broke test_s36d_goal_engine.py:410, :413 and :453; the primary accepted the proposed expectations
(decision 606) and they are applied, each checked to be the running milestone record only ([assertions.md](assertions.md)).

## Where things are

- Vocabulary/validators: `learning_contracts.py` (goal types, optional `trust` label, `GOAL_UNTRUSTED_TEXT_FIELDS`).
- Ledger: `learning_store.py` `ingest_goal_record` (bounds, label, dedupe), `_link_goal_records_locked`,
  `_backfill_goal_lineage_locked`, `sweep_goal_retention` (+ `_sweep_cycle`), `CollectorServer._dispatch` op `ingest_goal`.
- Wire: `collector_contracts.py` (op in COLLECTOR_MUTATING_OPERATIONS), `collector_client.py` (`CollectorClient.ingest_goal`,
  `GoalLedgerWriter(client, project_root, host_client)`), `service_enrollment.py` (goal delivery key, verifier, preamble),
  `learning_store.py` (`_start_goal_delivery`, `_goal_runner_project`, key at register); interface for S36e in [WIRE.md](WIRE.md).
- Runner: `orch_goal.py` (`_copy_*`, milestone at create, evidence source, trust), `orch_goal_engine.py` (`_deliver`,
  `_stale_collector`, design order restored, `picked` fallback).
- Record shapes and retention: [records-upgrade.md](records-upgrade.md). Assertion changes: [assertions.md](assertions.md).
- Registry: IDs in tests/requirements/s36f.json (8 new in round 2, S36F-WIRE-AUTH in round 3), catalogue regenerated twice byte-identical; lifetime caps
  entries `ingest_goal_record` (validation), `sweep_goal_retention` (count), `_stale_collector` ends updated.

## Validation (round 2)

`scripts/parallel_tests.py --jobs 2` with 46 named codex modules + root:test_generate_test_metadata, clean env,
TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1: 53 units, 933 tests, 172 s wall; metadata_errors [],
budget_failures [], over_budget []; failed only test_s36d_goal_engine (the decision-606 assertions, then not yet applied).
After decision 606: test_s36d_goal_engine, test_s36f_goal_ledger, test_goal_ledger, test_orch_16_goal, test_s36a_pending,
root:test_generate_test_metadata: exit 0, 51 s wall, failed_units [], metadata_errors [], requirement_failures []; catalogue
regenerated twice byte-identical; ruff clean.
Modules: the goal modules (s36f, goal_ledger, orch_16_goal, s36d, s36a_pending, core_api_goal), lifetime_cap_guard,
learning contracts/store/engine/analysis/live/migration/qa upgrade/retention/source image (+legacy)/chunk upgrade and
membership, event retention, run retention (+integration), large project backups, owner backup streamed (a, b),
backup installed project, backup reply private, account observation backup, project history, history api, history
service upgrade, legacy history compatibility, project learning corpus/live, admission metadata, collector read scope,
rsf_s1 ingress (+socket), ledger lock limits, ledger owner wiring, lockhold, health contention, s14b upgrade indexes,
s15 owner caps, s32 runner records, upgrade handover. Ruff clean.

Round 3 run: the round-2 set plus the collector/enrollment/wire modules (account_host, e2a_wake_wire,
e2a_launch_record, collector_first_response, collector_stale, collector_exit, collector_paths, project_start,
project_start_more, project_service_startup, service_host, updfix, usage_report, rsf_s4_slots, learning_hook,
signature_inputs): 71 units, 1224 tests, exit 0, 301 s wall, failed_units [], metadata_errors [], budget_failures [],
over_budget [], requirement_failures []; catalogue regenerated twice byte-identical; ruff clean.

## Round 4 (integration regression: install.py verify)

Cause: S36f gave the lifecycle producer goal, goal_evidence and goal_decision in `PRODUCER_AUTHORITY` but the shipped
declaration `config/learning-producers.json` (which `validation._validate_learning_producers` compares for equality)
still listed only `promotion`, so `install.py verify` refused "learning producer matrix does not match enforced
authority" (root:test_setup_wizard_direct_f, _j, _m). Fix: the declaration lists the same three types for lifecycle
(additive). Red -> green: `InstallerProducerMatrix.test_the_shipped_producer_matrix_matches_the_enforced_authority`
(S36F-VOCAB). No existing assertion changed. packages/PROVENANCE.json (historical 0.2.x digests, unchecked) untouched.
Runs (clean env, TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1, 2 jobs):
- every root setup_wizard_direct module (13), root test_generate_test_metadata, codex validation, b5a_validation_privacy,
  validation_cli_client_boundary, s17c_installed_catalogue, goal_ledger, s36f_goal_ledger: 25 units, 149 tests, exit 0,
  140 s; metadata_errors [], budget_failures [].
- root attest, install, install_b/_c/_d, install_report_validation, install_claude_upgrade (8 modules), codex
  installer, installer_2, providers: 24 units, 177 s; three units (test_install x2 shards, test_install_c) errored in
  a snapshot copytree of a temporary target's `.git/objects` (files vanished mid-copy under parallel load, shutil.Error
  ENOENT); rerun alone (`--jobs 1 --module root:test_install --module root:test_install_c`): exit 0, 65 s.
Catalogue regenerated twice byte-identical; ruff clean.

## P6 integration fix step (int/p6-runahead, docs/p6-integration/FIXES.md group B)

Fixed on the integration head: lineage backfill parsed JSON in SQL on every append, also on the account claim
owner (now only for a project with goal evidence); the status harness's folder precondition (the collector now
makes client-runtimes for goal keys) and the health monitor's late cleanup registration (leaked collector threads,
600 s hang). Details and the two fixture lines: assertions.md, "P6 integration fix step".

## Raw evidence removed (decision 1017)

1 raw evidence file(s) were kept in this folder (2026-11-29): red-r2.md. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
