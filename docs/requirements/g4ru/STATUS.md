# R-UNREAD builder handoff

Branch `fix/113-ru` at base `731b59aab`. Changes are uncommitted for the primary's red-then-green commits.

- RU-1 and RU-2 are registered in `tests/requirements/g4ru.json`. The red-test files are `packages/codex-agents/tests/test_review_step_stop_process.py` and `packages/codex-agents/tests/test_golive_helpers.py`.
- Before implementation, the four real refusal cases and the review-command case returned `review_step_unreadable`. The separate completed-process fixture reproduced the same failure independently of macOS process custody. That fixture and both existing login-busy checks pass after implementation. [Assertion change](assertions.md)
- The runner derives guidance from the refusal table and saves the checked reason, guidance and command name. Refusals with extra keys still take the unreadable path, including the existing `dispatch_unavailable` envelope when it carries `cause` and `detail`.
- The existing control wrapper redirects stage JSON to `<stage>-reply.txt` and extracts `reason_code` for the terminal summary. Its formatter printed `worker: exit 2 reason_code=result_capacity_busy` when given a saved stage refusal.
- The catalogue was regenerated twice and compared byte for byte. SHA-256 `7ac132f70da214aeecf1f25392272064246b909daed76271181d74827d394665`. Ruff, the root metadata and launch metadata tests, and the Codex verdict metadata tests passed. The required two-module `parallel_tests.py` run also reported `"metadata_errors": []`, with the real subprocess test module failing under sandbox process custody.
- The focused Codex run passed 73 tests in 25.574 s. The root install module passed 48 tests in 78.859 s. The root end-to-end review module failed in setup while trying to create its disposable account cache.
- The full named Codex run completed 359 tests in 222.541 s with 123 failures. Service fixtures failed to create a collector endpoint, the activation check could not read the boot identity, and the subprocess checks did not establish custody or capture a confirmed non-zero exit. This includes the new RU-1 positive cases and the RU-2 review-command case. The lifetime-cap guard passed.

## Native verification for the primary

Run these named modules through `tools/run-tests.sh <worktree> <branch> <suite> <modules...>` on the candidate.

### Codex modules

`tests.test_bytecode_update tests.test_golive_helpers tests.test_host_commands tests.test_project_driver tests.test_review_claude_host tests.test_review_runner tests.test_review_step_limits tests.test_review_step_stop_process tests.test_verified_bytecode tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_refusal_steps tests.test_review_verdict_required`

### Root modules

`tests.test_install tests.test_e2e_review_limits test_generate_test_metadata tests.test_s1_launch_metadata`

The sandbox denied macOS process inspection and creation of the end-to-end test cache under the account's cache directory. The approval system rejected the two native wrapper retry requests, so the primary must establish native green for the subprocess and stage tests.

## Fix round 1

- D1872, branch `fix/113-ru` at `ad6382032`. The red-test file is `packages/codex-agents/tests/test_review_runner.py`. Changes are uncommitted for the primary's red-then-green commits.
- `test_guidance_lookup_exceptions_make_the_review_step_unreadable` reproduced uncaught `KeyError`, `RuntimeError` and `TypeError`. `test_guidance_import_failure_makes_the_review_step_unreadable` reproduced an uncaught `ModuleNotFoundError`. Both passed after `project_cli` caught exceptions from refusal processing and returned `review_step_unreadable`.
- `test_every_known_review_refusal_has_fixed_guidance` and `test_unconfirmed_process_exit_makes_the_review_step_unreadable` passed before and after the fix. The first checks every code in the accepted vocabularies for non-empty fixed guidance and checks the emitted reply. The second covers `None` and `-15` with an otherwise valid refusal.
- The runner retains the accepted vocabulary, including the explicit CLI codes. The guidance table includes family and default text for recognized reasons without exact entries. The `cocolo_login_busy` retry keeps its existing behavior. RU-1, RU-2 and existing assertions are unchanged.
- The focused wrapper run passed all four tests in 0.075 s. Ruff passed. The two generated catalogues were byte-identical with SHA-256 `ad64799cc145dfcba6a9370eecb9a2e0ed7c5651452cdb6bd34041043a9cf92a`.
- The seven requested Codex modules ran 117 tests in 171.611 s. The sandbox run reported seven subprocess failures in `test_review_step_stop_process` involving unconfirmed exits or group custody, and one `test_golive_activation` failure because macOS boot identity was unavailable. The other five modules passed, including the lifetime-cap guard and review verdict metadata check.
- The two root metadata modules passed all nine tests in 22.037 s. The targeted `parallel_tests.py` run for `codex:tests.test_review_runner` reported `"metadata_errors": []`.
- The approval system rejected the request to retry the failing modules outside the sandbox with `approval request failed`. Native confirmation remains pending for the subprocess and activation cases.

## Fix round 2

- Branch `fix/113-ru` at `c100f46e0`. The red-test file is `packages/codex-agents/tests/test_review_runner.py`. Changes are uncommitted for the primary's red-then-green commits.
- RU-1. The new tests reproduced the pass-through of an unknown code, missing and extra keys, duplicate keys, a field of the wrong type and child-supplied guidance. Exit-zero replies with `ready: false` now pass through the same unique-key parser and refusal validator as non-zero replies. The validator returns the known code, fixed guidance and step, or `review_step_unreadable` for invalid replies. The `ready: true` regression check passed before and after the fix. See `packages/codex-agents/native-package/.codex/orchestration/codex_agents/review_runner.py:257` and `packages/codex-agents/native-package/.codex/orchestration/codex_agents/review_runner.py:126`.
- RU-1 parser. `parse_json` decodes UTF-8, bounds nesting and forwards the unique-key hook to `json.loads`. See `packages/codex-agents/native-package/.codex/orchestration/codex_agents/immutable_import.py:144` and `packages/codex-agents/native-package/.codex/orchestration/codex_agents/immutable_import.py:168`.
- RU-1 vocabulary. `START_REASONS` includes the three member sets below. See `packages/codex-agents/native-package/.codex/orchestration/codex_agents/client_runtime.py:87`.
  - `ACCOUNT_REASON_CODES` at `packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_api.py:76`.
  - `CLAIM_DENIAL_CODES` at `packages/codex-agents/native-package/.codex/orchestration/codex_agents/account_claim_contracts.py:19`.
  - `PREPARATION_STAGE_REASONS` at `packages/codex-agents/native-package/.codex/orchestration/codex_agents/preparation_reasons.py:7`.
- RU-2. The test runs `cli.main` with `learning-review` and a completed dispatch process fixture. The stdout assertion passed at baseline because the CLI branch emits the reason and step and `_print` supplies fixed guidance from the refusal table. The saved reply assertion went from red to green. See `packages/codex-agents/native-package/.codex/orchestration/cli.py:3924`, `packages/codex-agents/native-package/.codex/orchestration/cli.py:334` and `packages/codex-agents/tests/test_review_runner.py:304`.
- The four focused tests went from seven failed assertions in 0.515 s to green in 0.512 s. Ruff passed. The two generated catalogues were byte-identical with SHA-256 `916f17d1e7b6a10520290002904bc4b09e9cd7bff37ad53035832e63f3a1e13d`. The targeted `parallel_tests.py` run reported `"metadata_errors": []`. Both catalogue checks and the lifetime-cap guard passed in the named runs.
- The 13 named Codex modules ran 378 tests in 220.381 s with 123 sandbox failures. The project driver reported 114 collector endpoint failures. The Claude-host and subprocess modules had eight failures involving unreadable process replies or group custody. The activation check could not read the boot identity.
- The four named root modules ran 57 passing tests in 90.214 s, with one additional setup error in `tests.test_e2e_review_limits` because the sandbox denied creation of its disposable account cache. The approval system rejected both native retry requests with `approval request failed`. Native verification remains pending for the four affected Codex modules and the root end-to-end module.

## Accepted (D1877, 18 Dec)
Confirmation round 2 (reviews/040-g4-ru-confirm2-run-*): Claude and Codex ready-with-corrections; RU-1 and RU-2 confirmed at 4732466d8,
native 378 + 61 OK. Follow-ups (pre-existing, recorded for 0.5.0 unless the live overlap test needs them):
- RU-F1: exit-zero replies are parsed without the uniqueness hook before classification (ready:false then ready:true bypasses).
- RU-F2: exit-zero ready:true, valid:false with an arbitrary reason_code is propagated without vocabulary checks (output stays JSON and
  the wrapper sanitizes the terminal).
- RU-F3: a real dispatch_unavailable envelope with cause/detail stays review_step_unreadable by RU-1's exact four-key rule; if the live
  overlap test after the 0.8.113 install shows only "unreadable", read the saved <stage>-reply and add cause/detail passthrough then.
