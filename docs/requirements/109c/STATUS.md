# 109c STATUS (fix/109-cif)
- Requirement CIF-1/2/3 written (REQUIREMENTS.md, tests/requirements/109c.json). RED first: TestBoundTests in
  packages/codex-agents/tests/test_s13_budgets.py failed (no `test_bound`), then `tests.support.test_bound` added.
- CI detection reused: COCOLO_TEST_CI=1 (parallel_tests.worker_environment, from GITHUB_ACTIONS) via `tests.support.ci_factor`.
- Helper only in packages/codex-agents/tests/support.py (all wrapped bounds are codex tests).
- No existing assertion changed or removed; only the number in each bound is wrapped.

## Wrapped bounds (before -> after), all under packages/codex-agents/tests/
| file:line | before | after |
|---|---|---|
| test_cli_billing_runtime.py:79 (`wait`, 'bounded billing CLI progress expired') | `time.monotonic()+15` | `time.monotonic()+test_bound(15)` |
| test_cli_billing_runtime.py:275 (second-project fresh CLI) | `assertLess(..., 6)` | `assertLess(..., test_bound(6))` |
| test_cli_open_client_runtime.py:59 (`wait_api`, 'bounded original account progress expired') | `time.monotonic()+12` | `time.monotonic()+test_bound(12)` |
| test_e2a_wake_wire.py:1019 (E2a-9 last startup probe, the 1.15 s bound) | `WAKE_STARTUP_SECONDS + 0.15` | `WAKE_STARTUP_SECONDS + test_bound(0.15)` (the product 1.0 s budget is not scaled, only the 0.15 s slack) |
| test_service_host.py:120 (fresh CLI `communicate`) | `timeout=15` | `timeout=test_bound(15)` |

## Result
- Catalogue regenerated (COCOLO_SKIP_REAL_PODMAN=1, from scripts/, twice byte-identical); `"metadata_errors": []` for all five touched modules; root test_generate_test_metadata + test_s1_launch_metadata and codex test_review_verdict_required, test_lifetime_cap_guard, test_golive_activation pass.
- Touched codex modules: 116 tests OK (200 s). Same with COCOLO_TEST_CI=1 for test_s13_budgets, test_e2a_wake_wire, test_service_host: 63 tests OK (95 s). ruff clean.
- No assertion changed or removed (only bound numbers wrapped); no assertions.md needed.
