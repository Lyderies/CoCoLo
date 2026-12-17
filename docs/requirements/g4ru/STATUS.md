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
