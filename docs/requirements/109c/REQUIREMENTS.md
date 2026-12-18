# 109c: fixed wall-clock bounds in tests scale on CI (fix/109-cif)

Owner decision Q1791 (15 Dec): tests with fixed time limits keep failing on GitHub's slow machines. CI-only runs
multiply those limits by the measured GitHub slowdown (`ci_factor`, scripts/test-budget-policy.json, now 3.0); local
runs keep today's limits exactly; container checks and real product timeouts are not touched. This also settles
Q1774 (the billing test's 6 s stays as written; on CI it becomes 6 x ci_factor).

CI is detected the existing way: `COCOLO_TEST_CI=1` (set by scripts/parallel_tests.py `worker_environment` when
`GITHUB_ACTIONS == 'true'`), read by `tests.support.ci_factor`.

- CIF-1: `tests.support.test_bound(seconds)` returns `seconds` unchanged when the run is not a CI run, and
  `seconds * ci_factor()` on a CI run.
- CIF-2: on a CI run an unreadable, missing or out-of-range budget policy makes `test_bound` raise `ValueError`
  (as `ci_factor` does); it never silently returns the unscaled value.
- CIF-3: the fixed wall-clock bounds that CI runs 10-13 tripped use `test_bound`; only the number is wrapped. No
  product timeout, container/linux-limits check or assertion meaning changes. The list is in STATUS.md.

The helper lives only in packages/codex-agents/tests/support.py: every bound named is in a codex test module, so
no root-side copy and no new cross-package import is needed.
