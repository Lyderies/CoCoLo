# 113v assertion changes

D1885 sets the batch version to 0.8.113. D1849 approves requirement-driven assertion changes.

- `test_runtime_release` and `test_upd0888_older_install_bytecode` change the current version from `0.8.112` to `0.8.113`. Both lists change from `[-20:]` ending in `0.8.112` to `[-21:]` ending in `0.8.113`, retaining every earlier entry.
- `test_s47d_claude` changes the current version and the release key for `COLLECTOR_RUNTIME_DIGEST` from `0.8.112` to `0.8.113`. Its list changes from `[-20:]` ending in `0.8.112` to `[-21:]` ending in `0.8.113`.
- All three runtime release modules add an exact historical pin for `0.8.112` from published merge `2a213a3b`, `741b71a994034dc59e82696f356619ef09d54567c606da7e2d047def99b15066`, and require it to differ from the current digest.
- `test_b4t_native_p69` changes the stored floor and the equal-version check from `0.8.112` to `0.8.113`. The docstring, scenario explanation and refusal comment make the same change.
- `test_b4t_takeover_store` changes the runtime floor from `0.8.112` to `0.8.113` so the test covers every released version below the new floor.
- Claude `test_previous_release_catalogue` changes both expected counts from `58` to `59` and adds `0.8.112` to the comment listing the accepted records. The new record comes from published merge `2a213a3b` (PR #17), with Claude package version `0.0.0` and bundle digest `eb34209dacdac6d3fe00fcd8a3f4c055bb3cdf661683ea270abc527f95ff62d3`.

## Merged-head spawn inventory re-pin (primary, D1849, 18 Dec)
packages/codex-agents/tests/golive_spawn_inventory.json: 12 module_ast_sha256 values re-pinned to the merged batch head (keys unchanged,
no site added or removed). Old values were the 731b59aab base or lane C's; new values are the AST hashes of the accepted unit code:
container_launch, contained_transport, review_runner, login_proxy (+3 call-site entries), result_scrubbing, login_store, runner,
egress_proxy, contained_custody. Found by the batch affected run (test_golive_git_inventory C1, Y7_Z8).

## test_golive_results matrix deadline (primary, D1849, 18 Dec)
test_fix1_exact_wrapped_surfaces_at_every_split (F4) streams 64 subtests of thousands of fragments through one real attachment with the
fixture's fixed deadline_seconds=5; in the loaded 12-lane batch runs (twice, 12 subtests each) the attachment reported 'timed_out'
(alone: passes). run_result gains deadline_seconds (default 5, unchanged for every other caller); this matrix test passes 60. Every
assertion is kept, including outcome == 'result'. No product change.
