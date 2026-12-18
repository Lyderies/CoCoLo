# S36b G1 runner goal records

2026-11-29 round 2: COMPLETE, uncommitted on e52c5a04. See
[round2.md](round2.md) for accepted sub-IDs and
[round2-validation.json](round2-validation.json) for the final results.

- S36B-MED1: moving-clock 1500-failure proof red → green; 100 bins per class,
  bounded bytes, counts unsaturated and expiry within 14 days. Fixed bins expire
  conservatively by at most about 3h24m; see records.md.
- S36B-MED2: all transaction count/byte overflow cases and public block,
  evidence, answer, update/import write paths pass. Refusals pause the last
  committed active goal with a readable reason, preserving prior records.
- S36B-LOW1: empty/unknown/unevidenced DONE checks and draft/paused transitions
  red → green. S36B-LOW2: escaped pipes red → green; malformed status, missing
  table, >40 rows and active-goal import refusals passed before and after.
- S36B-LOW3: file import absent → bounded, regular-file, descriptor-relative,
  no-symlink import green. S36B-LOW4: S36d explicitly owns resolution and
  implementation of ended-evidence expiry versus retaining the last five full
  goals. Existing retention assertions are preserved.
- S36B-LOW5: catalogue regression red → green; G1 links use GL-19.G1/GL-26.G1.
  Full GL-19/26 remain unchecked while engine tests are pending. Catalogue
  inputs changed; no requirement gate or pending-test guard changed.
- Requested five modules: 85 tests, 40 passed, 45 expected failures; 24.841 s
  worker elapsed, 34.009 job seconds, 9.093 s preflight. All worker exits zero;
  `metadata_errors: []`, `budget_failures: []`, `over_budget: []`.
- Generator ran twice byte-identical, SHA-256
  `56c4549f6b57b8f06f6183546425c36c64ada07319e951df8deb657d2694dbdd`.
  Ruff and diff checks pass. No full suite started; no test remains in flight.
- No existing assertion changed or removed: AST audit against HEAD in
  [round2-assertions.json](round2-assertions.json). Red evidence is in
  [round2-red.log](round2-red.log) and
  [round2-catalogue-red.log](round2-catalogue-red.log).

## Round 1 historical verification

2026-11-29: IMPLEMENTED, named checks complete; Phase 6 run-ahead, not merged
past the gate. Base 168a7934 (0.8.77).
Work is uncommitted as requested; no .git writes, provider CLIs, sockets, Podman,
network, installs or merges. Authority: DESIGN-0.4.0-goal-loop.md §2, GL-1,
GL-19, GL-26 and PLAN-0.4.0-v2.md S36b. S36c owns core API dispatch/scopes/events;
S36d/e own the engine and runner integration.

Baseline: scripts/check_s36a_pending.py verified all 80 pending tests genuinely
red (0.329 s), including the three assigned to S36b. No assertions changed.

## Implemented

`codex_agents/orch_goal.py` is packaged in RUNTIME_FILES beside the S32 runner.
It supplies locked, recoverable goal records, caps/retention, the 17-step LOOP
draft import and generated Markdown export. Backup/restore/upgrade validate the
new local versioned goal structures. No core API or engine was implemented.
See [records.md](records.md) for the durable record shapes and G2/G3/G4 contracts.

Three G0 tests graduated after an unwrapped run passed (3 tests, 0.060 s):

- GL-1: `GL1GoalRecords.test_GL1_one_active_goal_and_agents_cannot_create`.
- GL-1: `GL1GoalRecords.test_GL1_kill_between_writes_reload_equals_a_complete_write`.
- GL-19: `GL19Caps.test_GL19_step_check_block_and_text_caps`.

Each expectedFailure marker and its pending registry row was removed together;
normal GL decorators replaced them. All 80 original assertion fingerprints still
match the base, including the three graduated methods. No assertion was changed
or questioned; see [assertions.md](assertions.md). The other 77 tests remain
pending for their assigned parts. GL-19's engine caps and GL-26's engine adapters
remain those later parts' work, even though the direct G1 proofs now pass.

At round 1, `tests.test_s36b_goal_records` had 16 direct tests. GL-1, GL-19 and
GL-26 reported passed; round 2 corrected the latter two to scoped G1 IDs. The module is
registered in layers/stages/timings; all 11 new cap sites are audited in
`tests/lifetime_caps.json`.

## Verification

Durable per-module times, outcomes, the known failure, metadata correction and
catalogue hash are in [validation.json](validation.json).

- Affected run: 19 modules, 272 tests, 83.099 s. 194 passed, 77 expected failures,
  one known pre-existing runtime digest pin failure. No budget failures.
- Final run: 7 modules, 108 tests, 32.720 s. 31 passed and 77 expected failures;
  `metadata_errors: []`, `budget_failures: []`, `over_budget: []`.
- Final modules: `test_s36b_goal_records` 23.541 s; `test_orch_16_goal` 0.233 s;
  `test_core_api_goal` 0.225 s; `test_goal_ledger` 0.613 s; `test_s36a_pending`
  0.753 s; `test_lifetime_cap_guard` 0.862 s; root `test_generate_test_metadata`
  6.472 s. This final rerun corrected a catalogue/preflight race in the broad run.
- Existing modules in the affected run: S32 runner, records, lifetime, usage,
  rounds 2/3/4; installed catalogue; runtime release; verified bytecode; bytecode
  update; project host start cost. All passed except the known digest pin.
- `generate_test_metadata.py --catalogue` ran twice, byte-identical (SHA-256
  `1c8fe4ca78842a027fbb8920bfc3c3bbf6fc158c8543c87008b980622410eb1f`).
- Root `ruff check .` and `git diff --check` pass. A fresh isolated import and
  constructor passed with file, SQLite, socket and process I/O patched to raise.

No full-suite run was started, and no test run is left in flight.

## Primary gate actions

The pre-existing S32/S34 0.8.77 runtime pin is still stale. The primary must bump
VERSION and record the combined batch digest, then rerun `test_runtime_release`.
No assertion or partial-runtime release pin was changed here.

Socket reruns deferred under the task's socket prohibition:
`codex:tests.test_s32_runner_socket`, `codex:tests.test_host_commands`,
`codex:tests.test_collector_stale`. S36c owns any additional core socket reruns.

Stored record shapes changed: **yes**, new goal flat files plus version-1
`meta.json`/`transaction.json`; explicit upgrade backup, checked restore, rolling
retention and fixed lifetime/byte bounds are covered. Existing runner state,
archive envelope and ledger schema versions are unchanged.

## Raw evidence removed (decision 1017)

4 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): round2-catalogue-red.log, round2-records-first-run.log, round2-red.log, round2-validation.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
