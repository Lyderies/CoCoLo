# D-CAP-1: status

Builder: code-writing exception. Worktree ~/Code/temp/cocolo-dcap1, branch fix/dcap1-dispatch, base batch/0887 9e3c1693.
Requirements: REQUIREMENTS.md; analysis: ANALYSIS.md; assertion changes: assertions.md.

## State
- 1. ANALYSIS.md and REQUIREMENTS.md written (this commit). Next: failing tests (tests/test_dcap1_dispatch.py), then code.
- 2. Tests first: packages/codex-agents/tests/test_dcap1_dispatch.py (registered: test-layers scenario, test-stages
  integration, test-timings, tests/requirements/dcap1.json, catalogue regenerated twice byte-identical).
  RED on the base (3e02408f code): 6 tests, 5 failures + 1 error, 70 s. The injected fault (the child's result
  preparation raising) reproduces tonight's reply exactly: `dispatch_unavailable`, no cause. A probe of the same
  sequence without the cause checks (not committed) showed the base state of D1052: account slots 2, results in flight
  2, close refused history_orchestration_pending, third review refused result_capacity_busy.
