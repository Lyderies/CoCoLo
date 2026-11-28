# S39a P1 — implemented; primary native validation pending

Worktree: `cocolo-s39a`, branch `feat/s39a-learning-p1`; changes are uncommitted as instructed. No git writes. Builder rules 0.4.0 read fully. Authority: PLAN-0.4.0 M5 P1 and PLAN-0.4.0-v2 S39a; migration/activation design and `test_learning_migration.py` inspected.

## Accepted requirements (written before the red tests)

- **S39A-1** Evaluation assignments run against the project store, consume its activated import and live corpus, and record their result there while the shared ledger still refuses moved learning.
- **S39A-2** A trial derived from a durable project assignment and outcome records its result in that project store while the shared ledger still refuses moved learning.
- **S39A-3** A comparison over the complete assigned population and a subsequent durable evidence review records its result in the project store while the shared ledger still refuses moved learning.
- **S39A-4** The owner CLI routes moved-project evaluation, trial, evidence review and comparison to the enrolled project service and fails closed on missing or invalid evidence without launching providers or paid usage.

## Red → green evidence

All test names below are in `tests.test_s39a_project_evaluation.ProjectEvaluationTests`.

| ID | Evidence | Red | Final |
|---|---|---|---|
| S39A-1 | `test_evaluate_assignment_records_in_project_and_shared_still_refuses`; `test_evaluate_candidate_records_decision_in_project` | Missing project operation; evaluate action then refused `history_invalid_request` | PASS: project assignment/decision persisted; shared refusal unchanged |
| S39A-2 | `test_trial_records_in_project_and_shared_still_refuses`; `test_live_result_binding_requires_exact_assigned_configuration_and_fixture`; `test_project_result_owner_passes_evaluation_binding_to_original_outcome` | Missing project operation and live-result binding (two binding tests red in 0.674 s) | PASS: original project result receives durable binding; project trial persisted; shared refusal unchanged |
| S39A-3 | `test_comparison_records_complete_population_in_project_and_shared_still_refuses`; `test_comparison_reads_existing_attested_ready_calibration` | Missing operation; then attested calibration refused (`history_not_authorized`, 0.216 s) | PASS: complete assigned population and post-population review used; comparison persisted in project |
| S39A-4 | `test_moved_cli_routes_each_p1_command_to_project_owner`; `test_assignment_refuses_unfrozen_case_without_writes`; `test_missing_outcome_fails_without_writes` | Missing CLI routes; unfrozen case wrongly accepted (0.085 s) | PASS: enrolled project-owner route; missing/unfrozen evidence fails before writes |

Initial requirement run: four missing-operation errors plus four missing-route subtest failures, 0.337 s. Also added a provenance regression red (`lifecycle` != `evaluator`, 0.205 s), then preserved lifecycle attribution on evaluation decisions. Existing assertions changed/removed: **none**. `assertions.md` contains no old → new proposal.

## Final behavior and files

- Runtime: `cli.py`, `codex_agents/evaluation.py`, `client_runtime.py`, `history_api.py`, `history_service.py`, `project_history.py`, `reply_shapes.py`, `service_host.py` beneath `packages/codex-agents/native-package/.codex/orchestration/`.
- Moved commands: create evaluation assignment, record trial, record evidence review, record comparison, evaluate candidate. Each is a reference-only owner request to the enrolled project service. The service derives results from its activated import plus live corpus and writes live project records.
- Gates: bounded snapshot/refusal, canonical content digests, frozen/reviewed cases predating candidate creation, exact installed configuration/client binding, owner-invalidated evidence excluded, exact assigned trial population, post-population independent review, configuration confounding checks, attested ready calibration, inert evaluated/rejected lifecycle transition. Ordinary host results use a small matching-assignment lookup and do not load the learning snapshot.
- `project_history.py` now derives existing optional evaluation digests from the original task/configuration and durable plan when recording an original host result. Routine project QA preserves these fields; no client supplies an evaluation label or outcome body.
- `learning_store.py` and `learning_cycle_core.py` remain unchanged. The existing project cycle was already routed correctly. Shared-ledger moved-project refusal remains pinned by existing migration assertions and new P1 tests.
- Tests: new `test_s39a_project_evaluation.py` (16 tests); only the driver list in existing `test_reply_shape_live.py` extended. Registered test layers/stages/timings, S39A statements and generated requirement catalogue; two bounded reads registered in `tests/lifetime_caps.json`.
- No table/column, learning-record shape, or reason-code change. Existing evaluation fields now receive their bound values on live outcomes. No provider/model name added to generic code, no provider launch or paid/canary usage, and no import-time persistence I/O. No copy/backup/restore record-shape change requiring additional backup-module runs.

## Verification

All module invocations used `~/Code/temp/cocolo-tfvenv/bin/python -B` and `COCOLO_SKIP_REAL_PODMAN=1`; named modules only, no full suite. Ruff from `~/Code/temp/cocolo-lintvenv/bin/ruff check .`: PASS. Final `git diff --check`: PASS.

Final green selection: 7 modules, 68 tests (16 new P1 tests), no failures, no budget failures, `metadata_errors: []`. Full module evidence and failure logs are saved here, rather than depending on scratch paths. The broader native-dependent selections are **not claimed green**.

| Runner record | Elapsed seconds | Result |
|---|---:|---|
| `core-verification.json` | 116.954 | 10 failing/timeout fragments; primary native rerun; `metadata_errors: []` |
| `compatibility-verification.json` | 3.316 | 1 failing/timeout fragments; primary native rerun; `metadata_errors: []` |
| `reply-producer-verification.json` | 240.465 | 1 failing/timeout fragments; primary native rerun; `metadata_errors: []` |
| `result-binding-verification.json` | 14.025 | 2 failing/timeout fragments; primary native rerun; `metadata_errors: []` |
| `green-verification.json` | 7.968 | PASS; `metadata_errors: []` |

The core dispatch-client module exceeded its 60 s integration budget (116.937 s), waiting for sandbox-denied process startup. The live reply producer module was attempted with `--profile soak` and a 240 s worker ceiling; its worker/process group was reaped at the ceiling (240.5 s), with its stack/log preserved. No test run remains in flight. The other failures show denied socket creation (`PermissionError: [Errno 1] Operation not permitted`), unavailable subprocess endpoints, or operational-check sandbox preflight refusal. The logs include downstream service/moved refusals when their collector cannot start. Do not weaken those tests.

Every named module run (latest seconds; fragmented module time is summed):

| Module | Seconds | Result |
|---|---:|---|
| `codex:tests.test_cli_ledger_boundary` | 0.222 | PASS |
| `codex:tests.test_dispatch_client_runtime` | 116.937 | native rerun |
| `codex:tests.test_evaluation` | 0.172 | PASS |
| `codex:tests.test_history_api` | 1.972 | native rerun |
| `codex:tests.test_history_service_upgrade` | 1.285 | PASS |
| `codex:tests.test_learning_cli` | 16.392 | native rerun |
| `codex:tests.test_learning_cli_records` | 21.372 | native rerun |
| `codex:tests.test_learning_cycle_core` | 3.584 | PASS |
| `codex:tests.test_learning_engine` | 2.812 | native rerun |
| `codex:tests.test_learning_migration` | 26.476 | native rerun |
| `codex:tests.test_learning_store` | 16.174 | native rerun |
| `codex:tests.test_lifetime_cap_guard` | 1.080 | PASS |
| `codex:tests.test_project_history` | 1.619 | PASS |
| `codex:tests.test_project_host_result` | 19.685 | native rerun |
| `codex:tests.test_project_learning_live` | 0.730 | PASS |
| `codex:tests.test_project_qa_commit` | 27.926 | native rerun |
| `codex:tests.test_project_worker_result` | 10.422 | PASS |
| `codex:tests.test_reply_shape_compatibility` | 0.243 | PASS |
| `codex:tests.test_reply_shape_live` | 240.076 | native rerun |
| `codex:tests.test_s39a_project_evaluation` | 3.528 | PASS |
| `codex:tests.test_service_host` | 4.693 | native rerun |
| `codex:tests.test_validation_cli_client_boundary` | 1.249 | native rerun |
| `root:test_generate_test_metadata` | 7.964 | PASS |

## Primary handoff

Builder decision 649 requires the primary's **native** run of the full listed socket/process modules and affected modules before review. Run `native-rerun.sh` from this directory/repo on the primary's native boundary; it contains every named module above and keeps the reply producer soak separate. No approval or assertion change is being requested. The source is implemented and the new P1 evidence is green; native-dependent verification remains the primary's required step before committing. Changes remain uncommitted.
