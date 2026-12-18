# RU-F3 status

## Revision and primary native evidence

Round 2 started at `e1925aee7` on `fix/114-ruf3`. Red commit `f45343dbd` added the requirements and `packages/codex-agents/tests/test_g4_ruf3_dispatch_refusal.py`. Green commit `0aa7f9dee` implemented RU-F3. Pin commit `0f477f81c` updated the `review_runner.py` `module_ast_sha256` under D1849. [Old and new values](assertions.md)

Final-head native results (primary, `tools/run-tests.sh`, `COCOLO_SKIP_REAL_PODMAN=1`, 18 Dec) at `4bdf3895d` supersede the earlier two-revision rows below, which are kept as history.

| Revision | Suite | Modules | Result |
| --- | --- | --- | --- |
| `4bdf3895d` | Codex | `test_g4_ruf3_dispatch_refusal`, `test_review_runner`, `test_review_runner_provenance`, `test_golive_helpers`, `test_review_step_limits`, `test_refusal_steps`, `test_lifetime_cap_guard`, `test_golive_activation`, `test_golive_git_inventory`, `test_review_verdict_required` | 156 passed |
| `4bdf3895d` | Codex | `test_review_step_stop_process`, `test_review_step_limits` | 14 passed |
| `4bdf3895d` | Root | `test_generate_test_metadata`, `test_s1_launch_metadata`, `test_e2e_review_limits` | 13 passed; the 2 errors in that run were loader errors for the two Codex-only modules also named on the root command |
| `4bdf3895d` | Codex (red) | `test_g4_ruf3_dispatch_refusal` against the `5f96502b8` runner | 7 methods, 33 failures, 0 errors |
| `0f477f81c` | Codex (history) | seven modules | 103 passed |
| `0aa7f9dee` | Root (history) | three modules | 13 passed |

The primary's red run was recorded at worktree revision `0aa7f9dee` and used the RU-F3 test module with `review_runner.py` from base `5f96502b8`. All three test methods ran and recorded 26 failures including subtests, with no errors, in 0.876 s.

The original Codex review was `not-ready` on incomplete evidence and reported no demonstrated code defect. Its packet's Codex run was at pre-pin `0aa7f9dee` and had two Git inventory failures. The later pinned-head Codex run passed. The second confirmation, `040-g4-ruf3-confirm2-run-20261218-164628`, returned `not-ready` on evidence and reported no code defect.

## Round 2 coverage

| Requirement | Coverage in `test_g4_ruf3_dispatch_refusal` |
| --- | --- |
| RU-F3-1 | A four-field dispatch refusal keeps its reason and fixed guidance. On the otherwise valid open-host-run retry, either optional field alone or both together disqualify the envelope. |
| RU-F3-2 | Missing and mistyped required fields produce `invalid_envelope`. Exit-zero coverage checks a valid extended refusal, a duplicate-key refusal, and a successful dispatch. RU-F1 and RU-F2 remain deferred to 0.5.0. |
| RU-F3-3 | A synthetic guidance lookup failure produces `refusal_guidance_unavailable` in the saved and command replies. |

The revised module ran seven methods against the historical `5f96502b8` runner loaded in memory. It recorded 33 failures including subtests and zero errors in 0.845 s. All seven passed in 0.813 s against the runner at `e1925aee7` using fake process replies.

The named checks ran with a disposable home and `COCOLO_SKIP_REAL_PODMAN=1`. The test wrapper and `parallel_tests.py --module` write logs or run records, so this round used direct unittest with the wrapper's Python and import paths. Root `test_generate_test_metadata` and `test_s1_launch_metadata` passed all 9 tests in 30.020 s. The builder's sandbox Codex run (102 of 103; the one failure was the known sandbox boot-identity assertion) is superseded by the final-head native run above (156 passed). Both metadata checks reported `"metadata_errors": []`. Ruff and `git diff --check` passed.

## Original requirement evidence

| Requirement | Test and result |
| --- | --- |
| RU-F3-1 | `test_optional_fields_keep_the_refusal_and_only_a_known_cause` changed from every extended refusal returning `review_step_unreadable` to retaining allowed causes and discarding child detail. |
| RU-F3-2 | `test_only_well_formed_refusals_from_completed_steps_get_through` initially failed at the positive control. Invalid captures stayed unreadable and the same complete envelope is now accepted when capture completes. |
| RU-F3-3 | `test_rejections_report_a_fixed_rule_in_the_command_and_saved_reply` initially found missing rejection names. The command and saved replies now expose the tested fixed rule names. |

## Dispatch refusal producers

- `cli.py:5206–5219` prints the `DispatchError` reason and, for `dispatch_unavailable`, the validated cause or `unclassified` with nullable detail. The shared service-version and host-client handlers also produce bare refusals (`cli.py:5175–5204`). The printer adds fixed `next_step` (`cli.py:334–338`).
- `dispatch_api.py:177–196,256–258` writes and decodes the reason-only service frame. `dispatch_api.py:276–286,309–343` supplies `submit_unreachable`, `status_unreachable`, `service_refused`, `dispatch_stopped`, `wait_timed_out` and `result_unreadable`.
- `client_runtime.py:2255,2274,2326–2340,2356,2378` supplies `service_unreachable`, `service_refused`, `prepare_unreachable`, `prepare_refused`, `prepare_timed_out`, `dispatch_stopped` and `interrupted`.

All emitted causes are in `DISPATCH_CAUSES` (`dispatch_api.py:53–65`). An otherwise well-formed envelope carrying a cause outside the allow-list stays `review_step_unreadable` with `unknown_cause`. A well-formed bare refusal keeps its `reason_code` with fixed runner guidance (`review_runner.py:137–164,293–295`). The review command and the saved step reply use these diagnostics.

## Historical builder runs

The three new methods failed on the base (26 failures including subtests, 1.001 s) and passed after implementation. The focused Codex wrapper passed 63 tests in 0.853 s across the new module, `test_review_runner` and `test_review_runner_provenance`. Three additional dispatch cause compatibility tests passed in 0.012 s.

Root `test_generate_test_metadata` and `tests.test_s1_launch_metadata` passed all 9 tests in 20.377 s. Codex `tests.test_review_verdict_required` passed 11 tests in 20.473 s. Both launch metadata and the targeted `parallel_tests.py` run reported `"metadata_errors": []`. Re-running catalogue generation produced byte-identical output. Ruff and `git diff --check` passed.

The nine-module Codex wrapper ran 141 tests in 170.674 s. The seven `test_review_step_stop_process` failures involved capture of confirmed exits and process-group custody. The one `test_golive_activation` failure was an unavailable macOS boot identity. These match the sandbox failures recorded by G4 RU. The other seven modules passed, including `test_golive_helpers`, `test_review_step_limits`, `test_refusal_steps` and `test_lifetime_cap_guard`.

Root `tests.test_e2e_review_limits` stopped in class setup because the sandbox denied creation of the fake account under `~/.cache`. Both unsandboxed wrapper retries returned `approval request failed`. The primary later passed `test_golive_activation` at `0f477f81c` and `test_e2e_review_limits` at `0aa7f9dee`.
