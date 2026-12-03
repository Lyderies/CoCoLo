# CI run 8 fixes (fix/ci-run8, base c6108cac)
Source: reviews/ci-0878/ROOT-CAUSES.md "Run 8" (primary repo). Test-harness only; no product change.
- R8-1 DONE: billing hand-off start test runs its driver on TRUSTED_PY (skip when None).
- R8-2 DIAGNOSTIC: the unknown-start assertion now prints unknown.log and starts.log (bounded, scrubbed). Cause unproven; not reproducible on macOS (trusted Homebrew Python). Read the next CI log.
- R8-3 DONE: StarterBase.stop_all waits up to 20 s for host_pids() to be empty, then fails naming the pids.
- R8-4 DONE: check_due and check_b6_budget use ci_factor().
- R8-5 DIAGNOSTIC: second-start assertion message adds check_project_runtime's text and a bounded .codex/orchestration listing. Product session.py:101 untouched.
Modules green: root:test_setup_w13_starts, codex:tests.test_project_start_stranded_b, codex:tests.test_s13_budgets, root:test_engine_session.
