# 110L status

Branch fix/110-rl, worktree q12, base a21f4a026. Builder brief: control project reviews/040-110-analysis/brief-rl.md.
No version bump (the primary bumps 0.8.110). Requirement IDs are L110-1..4 (the catalogue needs IDs that start with a letter).

## Done
- Red commits 7d9739229 (unit, L110-1..3) and 558d4f4fe (e2e L110-4, shown cut at 15 s: all four cases stop at
  `provider-observe` or `dispatch` with `review_step_unreadable`, 76 s run).
- Green: `review_runner.step_limits(name, args, project_root)` is the one table; `project_cli` passes it to
  `runner_proc.run`. Dispatch = PREPARE_WAIT_SECONDS + (effective_dispatch_limits seconds + 60) + DISPATCH_STOP_WAIT_SECONDS
  + 120 margin (2610 s), reply cap 3 MiB. provider-observe --billing-probe = PROBE_DEADLINE_SECONDS + 60 (180 s); plain
  observe 60 + 60. Operational checks = sum of manifest timeouts + 30 s each + 60, bounded at 14400 s. Other review steps
  60 s. Every review step's reply cap 2 MiB. A command that is not a review step (update check, inventory) keeps
  15 s / 1 MiB (existing test_golive_helpers assertion unchanged). `REVIEW_CHILD_BOUNDS` is the one bounds dict the
  runner's assignment uses and the limit derives from.
- Registry: test-layers/stages/timings (unit and e2e), test-requirements.json (regenerated twice, byte-identical),
  tests/requirements/110L.json, golive_spawn_inventory.json (review_runner.py module AST hash re-pinned).
- Tests: codex tests.test_review_step_limits (9 tests, about 1 s); root test_e2e_review_limits (4 cases, 472 s, e2e stage).
- Assertions changed: none.

## Outgoing hand-offs
- H-L110-1 (primary, proof class: review): client_runtime.billing_probe_client waits on the account socket at most 60 s
  (service_transport.MAX_TIMEOUT_SECONDS refuses more; raising it made every probe fail `account_invalid_request`, found by the
  e2e) while the probe's own deadline is 120 s (bridge.PROBE_DEADLINE_SECONDS). A real probe slower than 60 s is cut at the
  socket whatever the review step allows. Not changed here; documented in test_review_step_limits.
- H-L110-2 (primary, review): a worker/verifier pair whose result is large (900 KiB or near the 1 MiB limit, not 300 KiB)
  is refused at `learning-record-operational-qa` with `history_execution_not_ready` (same from the CLI called directly), so a
  near-limit result can never finish a review. Case (b) therefore runs worker and verify only.
- Finding (no hand-off): with each client launch check during a run's preparation taking 20 s (two per run), dispatch is
  refused by the product itself; 9 s each (about 20 s of preparation, over the old 15 s) is waited for.
