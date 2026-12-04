# Batch 0.8.86 status
- Builder exception (code-writing, logged by the primary). Worktree cocolo-0886, branch batch/0886, base 4b523e7e. No push, install or service change.
- Mirrors the 0.8.85 bump (83a66b9e). VERSION 0.8.86. Runtime digest `5ae634e1d8bc1773708c01a7463ddbc94547e7f8410d6441f9b761621775b375` (COLLECTOR_RUNTIME_DIGEST from the repo's own code; test_runtime_release agrees). Claude previous-releases gains 0.8.85 (source 7ef0adf5); packaging.py provenance note updated; bundle digest eb34209d... unchanged (Claude package inputs identical).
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
