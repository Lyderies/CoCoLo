# Batch 0.8.86 status
- Builder exception (code-writing, logged by the primary). Worktree cocolo-0886, branch batch/0886, base 4b523e7e. No push, install or service change.
- Mirrors the 0.8.85 bump (83a66b9e). VERSION 0.8.86. Runtime digest `5ae634e1d8bc1773708c01a7463ddbc94547e7f8410d6441f9b761621775b375` at the bump (COLLECTOR_RUNTIME_DIGEST from the repo's own code; test_runtime_release agreed). Refreshed in place by the seam builder (0.8.86 is installed nowhere) to `c3589b7b6ffae035788befc0ecc6396b06077007bd13fb6d57accb990ab0c2de` after the JSON-loader fix; note the head before it (bab8d074) already computed `f11a342a...` because the EN-10 and publish-gate merges changed runtime files after the bump. To refresh again: compute `codex_agents.collector_client.COLLECTOR_RUNTIME_DIGEST` from packages/codex-agents (PYTHONPATH=tests:../../scripts, `import tests.support` first), write it as the 0.8.86 entry of packages/codex-agents/runtime-releases.json, rerun tests.test_runtime_release and tests.test_verified_bytecode. Claude previous-releases gains 0.8.85 (source 7ef0adf5); packaging.py provenance note updated; bundle digest eb34209d... unchanged (Claude package inputs identical).
- CHANGELOG 0.8.86: publish gate A, S-1, P-1, S-2, audits A1/A2/A3, D-UPD-1, S53g ENFORCE.
- Catalogue generated twice byte-identical and equal to committed: SHA256 `98ea2c341e93cc0dbb4fa564beaa49b52056d6124a2a8407caa983cff614df10`.

## Verification (tools/run-tests.sh, one at a time)
| Suite | Module | Tests | Result | Seconds |
|---|---|---:|---|---:|
| codex | tests.test_runtime_release | 3 | pass | 0.010 |
| codex | tests.test_verified_bytecode | 47 | pass | 14.226 |
| codex | tests.test_s17c_installed_catalogue | 31 | pass | 0.458 |
| codex | tests.test_b4t_native_p69 | 3 | pass | 9.803 |
| codex | tests.test_b4t_takeover_store | 52 | pass | 10.710 |
| claude | test_previous_release_catalogue | 14 | pass | 0.305 |
| root | test_generate_test_metadata | 8 | pass | 7.474 |

Ruff clean. No full or affected run (named modules only, per brief).

## Merge seams (builder, after the affected run against 7ef0adf5)
| Seam | Cause | Fix | Evidence | State |
|---|---|---|---|---|
| metadata (357, 691) | S53g classes declared requirements without `why_not_scenario` (non-unit layer rule); `test_s53g_health_enforce` was stage unit / layer scenario (incompatible) | rationale on every S53g class decorator; health module is layer component / stage integration (it runs a HealthMonitor thread, so unit refuses it; component still refuses processes and sockets) | `parallel_tests.metadata()` errors 39 -> []; root:test_s1_launch_metadata OK (13.3 s); codex:tests.test_review_verdict_required OK (13.6 s); health module green under its layer guard | committed |
| publish gate PG-4 (540) | S53g committed raw evidence `docs/requirements/s53g/red.log`; PG-4/PG-19 (decision 1017) refuse raw evidence and it was not (and must not be) a known exception | `git rm` red.log; s53g/STATUS.md carries a short scrubbed summary of the red result instead; known_exceptions untouched (700 entries, sorted, equal to the tracked matches after the decision-1040 merge) | root:test_publish_gate 37 tests OK (17.9 s) | committed |
| download preload (548) | S53g's umbrella `scripts/install.py` loads `scripts/enforce.py` at import (to install the guard); the ONE-A download manifest did not ship it, so the engine preload from a built download failed (FileNotFoundError) | `scripts/enforce.py` added to the manifest's SCRIPT_FILES (the installer needs it to install the guard and the owner runs it for exceptions; a lazy import would leave a download-made install without the guard) | root:test_download_layout 9 tests OK (2.6 s), red before (1 failure) | committed |
| JSON loaders (407) | S53g's guard grant-use reader (`enforce_guard.py`, `except (ValueError, AttributeError)`) and the health check's install-record reader (`health_enforce.py`, `except ValueError`) let RecursionError escape (S9-HM4-4) | both also catch RecursionError: the guard refuses the grant (GuardError, fail closed, no use recorded); the check reports `enforcement_not_installed` | red: scan lists both sites + 2 new behavioural tests error with RecursionError; green: codex:tests.test_health_ledger_fix OK (3.1 s); root:test_s53g_enforce 33 OK (48.5 s); codex:tests.test_s53g_health_enforce 9 OK; runtime digest refreshed, tests.test_runtime_release 3 OK, tests.test_verified_bytecode 47 OK (13.7 s) | committed |
| lifetime caps (617) | A3 (spiral_records, test_receipt) and S53g (enforce_guard, health_enforce) added count/size checks without registry entries; A3 moved the `read` provider-count check into `_usage_record` | registry: `read` entry replaced by `_usage_record` (same rule, move described); 11 new entries with kind and ends (validation for per-call input/range checks; `append_log` bytes, `bypass_findings` time, `_sweep_leftovers` count, each with its past-limit test); new test `test_the_guard_log_past_its_size_limit_rotates_and_keeps_recording` (EN-7/EN-8) proves recording continues past LOG_ROTATE_BYTES with at most two files | codex:tests.test_lifetime_cap_guard + tests.test_s14g_hold_queries 18 OK (2.0 s); test_s53g_health_enforce 10 OK; catalogue regenerated twice byte-identical | committed |
