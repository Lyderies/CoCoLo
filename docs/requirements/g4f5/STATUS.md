# F5 — implementation complete; native/live acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh; continued scope D1902, not a fix round. Worktree g4f5, branch fix/114-f5, HEAD 5f96502b8 (batch/0.8.114). All changes remain uncommitted; no git commit, push, install or activation. Runner OFF; containers OFF. Every test run used COCOLO_SKIP_REAL_PODMAN=1, fake engines/frames and disposable sign-in stand-ins. No real credentials, sign-in files, containers or live services were accessed. No raw logs/evidence entered the repository.

## Requirement and incoming hand-offs

G4F5-1 / BLK-15 / S47D-K1: requirements preceded failing tests and implementation. Red-test file: `packages/codex-agents/tests/test_g4_f5_contained_init.py` (primary separates this plus additive requirement/catalogue files from product/pin changes for red then green commits). Prerequisite F4/F4d D1894 is retained. Every incoming ID and pin/fixture old → new is in assertions.md.

| ID | Unit disposition and production proof |
| --- | --- |
| H-G4F5-CODES | Implemented: launch_journal.py:101 registers all twelve exact codes and status wording. Grep checked every closed-set consumer: journal entry validation, stopping(), launcher _stop_record(), bridge cleanup and status wording; no backup/restore/migration/source-transfer/reply-shape tests enumerate this set. `InitStopRecoveryTests.test_all_exact_codes_survive_stop_status_restart_and_recovery` proves exact stop, failed-stop status, reopened journal and recovery settlement for every code. |
| H-G4F5-MONITOR | Implemented: runner.py:503/506 calls real start_dispatch then container_launch.py:1480 monitor_dispatch. Prompt init is checked by the same host-policy adapter fence; rejected streams stop before success/consumer trust. Valid init ends only the local `podman logs --follow` reader and returns the still-running handle without waiting for EOF; this route publishes no frames/results. `PromptDispatchInitTests` reaches the actual Runner method and real launcher with fake attach processes, no prepared ticket, checks each applicable rejection and open-pipe valid control. Stop/create probes verify journal gate released and a fresh policy flock can be taken; no journal callback acquires network_policy. |
| H-G4F5-TESTFIX | Implemented: valid init prepended and filtered only in BridgeRefusalTests fixture setup. All 21 existing assertions identical to HEAD; all eight tests pass. |

The owned bridge reader still checks before scrubbing/callbacks and preserves every refusal/result/write/ledger assertion. The schema-held version check remains conditional on a held schema, matching the bridge; unsupported-client stop durability is covered among all twelve codes. Requirements are unchanged in strength. No result_scrubbing.py, proxy, project_driver.py or Cd alias edit.

## Validation

- Continued-scope red: **38 tests / 9.875 s, 39 subtest failures** (includes known activation failure): missing exact registry codes and production direct launches returning success for rejected init. Open-pipe control refinement was separately red: **38 / 16.815 s, 2 failures**, valid init timed out plus the known activation failure.
- Final focused wrapper (F5, accc, exchange, inventory, review-verdict, lifetime guard, activation): **91 / 36.174 s; 1 failure, 0 errors**, solely activation `test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing` (custody boot None). All F5, exact-code recovery, open-pipe control, fixture, exchange, inventory, review-verdict and lifetime-guard checks pass; metadata_errors: [].
- Final touched-module metadata runner: **21/21 / 11.078 s elapsed**, metadata_errors: []. Final root generate-test-metadata + s1 launch metadata: **9/9 / 19.014 s**, metadata_errors: []. Catalogue generated twice byte-identically (digest in assertions.md).
- Required broader named sets were run before the final init-only refinement: Claude/bridge **379 / 298.007 s, failures=235, errors=159**; result/lifetime **266 / 308.120 s, failures=44, errors=2** (every golive_results* module and inventory passed); container/journal/stop/recovery/exchange **343 / 441.503 s, failures=46, errors=0**. Sandbox denies ps/kernel identity and local sockets; service endpoints/fixture state cannot be established. These are not final-candidate native acceptance evidence.
- Runner set (all test_runner* plus s32/audit supplements): one lane **75 / 68.178 s, failures=14, errors=3**; the other was **killed by wrapper at 900 s with no summary**. No full runner pass is claimed. Final separate native_c + strict_records + guards: **37 / 25.466 s, failures=9, errors=0** (eight native identity/lock subtest refusals and known activation failure); strict_records and lifetime guard pass. Primary must complete the frozen candidate's entire affected/native set below.
- Native rerun was requested and rejected: **“approval request failed”**. No native pass is claimed. Every wrapper session has ended. Process cleanup could not be verified because ps is denied; earlier bridge warnings named PIDs 37613 and 38158 (check current identity before any signal). Three generated runtime cache directories were moved intact to `/private/tmp/g4f5-cache-77ecv7gi` for owner cleanup; final runtime cache scan empty. Private wrapper/metadata temporary data remains for owner cleanup.
- Ruff and whitespace checks pass; no existing assertion weakened. Final candidate needs primary native checks and independent review before acceptance.

## Outgoing hand-offs

| ID | Source / obligation | Proof | Receiver / stage |
| --- | --- | --- | --- |
| H-G4F5-LIVE | BLK-15 / control GO-LIVE-BLOCKERS.md.txt:25: after G3 owner sign-ins, prove real contained Claude init and relevant refusal stops; fake tests do not close the live gate. | live | Owner / primary, G4 sub-gate 4.8 |
| H-G4F5-NATIVE | This validation section: verify fake-test descendants safely and run the frozen completed candidate's entire affected set below outside the sandbox; complete the timed-out runner set before review/acceptance. | native | Primary / F5 acceptance |

## Exact primary verification commands (fake engines; native process/socket access required)

```sh
F5_WORKTREE=~/Code/temp/g4f5
F5_TESTS=~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh
COCOLO_SKIP_REAL_PODMAN=1 "$F5_TESTS" "$F5_WORKTREE" fix/114-f5 codex tests.test_g4_f5_contained_init tests.test_claude_init_plugins tests.test_claude_activity tests.test_claude_gate_transport tests.test_claude_structured_output tests.test_s17c_provider_adapters tests.test_bridge tests.test_bridge_liveness tests.test_bridge_contract_boundary tests.test_bridge_deadline_delivery tests.test_s1_child_launch tests.test_s47d_claude tests.test_lifetime_cap_guard tests.test_golive_activation
COCOLO_SKIP_REAL_PODMAN=1 "$F5_TESTS" "$F5_WORKTREE" fix/114-f5 codex tests.test_golive_results tests.test_golive_results_fix1 tests.test_golive_results_fix2 tests.test_golive_results_acca tests.test_golive_results_accb tests.test_golive_results_accc tests.test_golive_results_accd tests.test_golive_results_acce tests.test_golive_results_accf tests.test_golive_results_accg tests.test_golive_results_acch tests.test_golive_results_exact_offsets_03 tests.test_golive_results_exact_offsets_12 tests.test_golive_results_wrapped_standard tests.test_golive_results_wrapped_urlsafe tests.test_lifetime_cap_guard tests.test_result_lifetime tests.test_result_lifetime_b tests.test_open_request_lifetime tests.test_cleanup_receipt_lifetime tests.test_watchdog_lifetime tests.test_u1_orchestration_lifetime tests.test_s32_runner_lifetime tests.test_golive_activation tests.test_golive_git_inventory tests.test_review_verdict_required
COCOLO_SKIP_REAL_PODMAN=1 "$F5_TESTS" "$F5_WORKTREE" fix/114-f5 codex tests.test_container_launch tests.test_container_launch_journal tests.test_container_stop tests.test_container_recovery tests.test_s26_container_dispatch tests.test_golive_exchange tests.test_lifetime_cap_guard tests.test_golive_activation
COCOLO_SKIP_REAL_PODMAN=1 "$F5_TESTS" "$F5_WORKTREE" fix/114-f5 codex tests.test_runner_check_authority tests.test_runner_check_authority_native tests.test_runner_check_authority_native_b tests.test_runner_check_authority_native_c tests.test_runner_strict_records tests.test_s32_runner tests.test_s32_runner_usage tests.test_s32_runner_records tests.test_s32_runner_git tests.test_s32_runner_socket tests.test_audit_a4r_runner tests.test_lifetime_cap_guard tests.test_golive_activation
COCOLO_SKIP_REAL_PODMAN=1 "$F5_TESTS" "$F5_WORKTREE" fix/114-f5 root test_generate_test_metadata tests.test_s1_launch_metadata
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_g4_f5_contained_init --module codex:tests.test_golive_results_accc
```
