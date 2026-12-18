# RU-F3 builder hand-off

Branch `fix/114-ruf3` at `5f96502b8` (`batch/0.8.114`). Changes are uncommitted. The red-test file is `packages/codex-agents/tests/test_g4_ruf3_dispatch_refusal.py`.

| Requirement | Test and result |
| --- | --- |
| RU-F3-1 | `test_optional_fields_keep_the_refusal_and_only_a_known_cause` changed from every extended refusal returning `review_step_unreadable` to retaining allowed causes and discarding child detail. |
| RU-F3-2 | `test_only_well_formed_refusals_from_completed_steps_get_through` initially failed at the positive control. Invalid captures stayed unreadable and the same complete envelope is now accepted when capture completes. |
| RU-F3-3 | `test_rejections_report_a_fixed_rule_in_the_command_and_saved_reply` initially found missing rejection names. The command and saved replies now expose the tested fixed rule names. |

The three new methods failed on the base (26 failures including subtests, 1.001 s) and passed after implementation. The focused Codex wrapper passed 63 tests in 0.853 s across the new module, `test_review_runner` and `test_review_runner_provenance`. Three additional dispatch cause compatibility tests passed in 0.012 s.

Root `test_generate_test_metadata` and `tests.test_s1_launch_metadata` passed all 9 tests in 20.377 s. Codex `tests.test_review_verdict_required` passed 11 tests in 20.473 s. Both launch metadata and the targeted `parallel_tests.py` run reported `"metadata_errors": []`. Re-running catalogue generation produced byte-identical output. Ruff and `git diff --check` passed.

The nine-module Codex wrapper ran 141 tests in 170.674 s. The seven `test_review_step_stop_process` failures involved capture of confirmed exits and process-group custody. The one `test_golive_activation` failure was an unavailable macOS boot identity. These match the sandbox failures recorded by G4 RU. The other seven modules passed, including `test_golive_helpers`, `test_review_step_limits`, `test_refusal_steps` and `test_lifetime_cap_guard`.

Root `tests.test_e2e_review_limits` stopped in class setup before running cases because the sandbox denied creation of the fake account under `~/.cache`. The approval system rejected both unsandboxed wrapper retries with `approval request failed`. Native checks pending for the primary are the Codex `tests.test_review_step_stop_process` and `tests.test_golive_activation` modules and root `tests.test_e2e_review_limits`.

The runner enables rejection diagnostics for production review stage replies and their saved step replies. Calls to the low-level step wrapper that omit diagnostics retain the existing unreadable reply shape. No existing assertions or pins changed. [Assertion mapping](assertions.md)
