# RU-F3 status

## Final head and primary native evidence

Branch `fix/114-ruf3` is at `0f477f81c`. Red commit `f45343dbd` added the requirements and `packages/codex-agents/tests/test_g4_ruf3_dispatch_refusal.py`. Green commit `0aa7f9dee` implemented RU-F3. Pin commit `0f477f81c` updated the `review_runner.py` `module_ast_sha256` under D1849. [Old and new values](assertions.md)

The primary reported these native results at `0f477f81c` in the fix brief.

| Suite | Modules | Result |
| --- | --- | --- |
| Codex | `test_g4_ruf3_dispatch_refusal`, `test_review_runner`, `test_review_runner_provenance`, `test_lifetime_cap_guard`, `test_golive_activation`, `test_golive_git_inventory`, `test_review_verdict_required` | 103 passed |
| Root | `test_generate_test_metadata`, `test_s1_launch_metadata`, `test_e2e_review_limits` | 13 passed |

The primary's red run used the RU-F3 test module with `review_runner.py` from base `5f96502b8`. All three test methods ran and recorded 26 failures including subtests, with no errors, in 0.876 s.

The original Codex review was `not-ready` on incomplete evidence and reported no demonstrated code defect. Its packet's Codex run was at pre-pin `0aa7f9dee` and had two Git inventory failures. The table above records the primary's later pinned-head results.

| Requirement | Test and result |
| --- | --- |
| RU-F3-1 | `test_optional_fields_keep_the_refusal_and_only_a_known_cause` changed from every extended refusal returning `review_step_unreadable` to retaining allowed causes and discarding child detail. |
| RU-F3-2 | `test_only_well_formed_refusals_from_completed_steps_get_through` initially failed at the positive control. Invalid captures stayed unreadable and the same complete envelope is now accepted when capture completes. |
| RU-F3-3 | `test_rejections_report_a_fixed_rule_in_the_command_and_saved_reply` initially found missing rejection names. The command and saved replies now expose the tested fixed rule names. |

## Dispatch refusal producers at the final head

- `cli.py:5206–5219` prints the `DispatchError` reason and, for `dispatch_unavailable`, the validated cause or `unclassified` with nullable detail. The shared service-version and host-client handlers also produce bare refusals (`cli.py:5175–5204`). The printer adds fixed `next_step` (`cli.py:334–338`).
- `dispatch_api.py:177–196,256–258` writes and decodes the reason-only service frame. `dispatch_api.py:276–286,309–343` supplies `submit_unreachable`, `status_unreachable`, `service_refused`, `dispatch_stopped`, `wait_timed_out` and `result_unreadable`.
- `client_runtime.py:2255,2274,2326–2340,2356,2378` supplies `service_unreachable`, `service_refused`, `prepare_unreachable`, `prepare_refused`, `prepare_timed_out`, `dispatch_stopped` and `interrupted`.

All emitted causes are in `DISPATCH_CAUSES` (`dispatch_api.py:53–65`). An otherwise well-formed envelope carrying a cause outside the allow-list stays `review_step_unreadable` with `unknown_cause`. A well-formed bare refusal keeps its `reason_code` with fixed runner guidance (`review_runner.py:137–164,293–295`). The review command and the saved step reply use these diagnostics.

## Historical builder runs

The three new methods failed on the base (26 failures including subtests, 1.001 s) and passed after implementation. The focused Codex wrapper passed 63 tests in 0.853 s across the new module, `test_review_runner` and `test_review_runner_provenance`. Three additional dispatch cause compatibility tests passed in 0.012 s.

Root `test_generate_test_metadata` and `tests.test_s1_launch_metadata` passed all 9 tests in 20.377 s. Codex `tests.test_review_verdict_required` passed 11 tests in 20.473 s. Both launch metadata and the targeted `parallel_tests.py` run reported `"metadata_errors": []`. Re-running catalogue generation produced byte-identical output. Ruff and `git diff --check` passed.

The nine-module Codex wrapper ran 141 tests in 170.674 s. The seven `test_review_step_stop_process` failures involved capture of confirmed exits and process-group custody. The one `test_golive_activation` failure was an unavailable macOS boot identity. These match the sandbox failures recorded by G4 RU. The other seven modules passed, including `test_golive_helpers`, `test_review_step_limits`, `test_refusal_steps` and `test_lifetime_cap_guard`.

Root `tests.test_e2e_review_limits` stopped in class setup because the sandbox denied creation of the fake account under `~/.cache`. Both unsandboxed wrapper retries returned `approval request failed`. The primary's pinned-head sets passed `test_golive_activation` and `test_e2e_review_limits`. The recorded primary sets do not include a native run of `test_review_step_stop_process`.
