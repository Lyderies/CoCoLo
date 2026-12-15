# 109v (CRV) status

Branch fix/109-crv in worktree q09, base 7587a4805. Red commit 6eafe15c9; green commit follows it (see git log).

## Done

- Red: `codex tests.test_review_claude_host` CRV-1 failed on the protected copy's Codex-session guard
  ("did not come from a Codex session"); the other four tests passed on the 0.8.108 code.
- Fix (review_runner.py): `_claude_primary_caller()` decides per step. The project's installed CLI
  (`<project>/.codex/orchestration/cli.py`, cwd = project, same isolated flags, 15 s and 1 MiB limits) is chosen only
  when `hosts.detect_host_client(os.environ)` names a host client of the `claude` provider, there is no
  `COCOLO_CHILD_SESSION`, and this runner is not inside a protected runtime copy (`bound_project_root(RUNTIME_ROOT)`
  is None; an unreadable binding keeps the protected copy). Otherwise the 0.8.108 path is unchanged.
- The choice is made inside `protected_helper('cli.py', project)`: the protected copy is byte-checked once against
  the project's installed files and the COPY is pinned; the project files themselves are not locked, so a
  check-to-exec window remains. That window is no wider than the Claude primary's own direct CLI calls, which have no
  check at all. A mutated installed CLI found by the check is still refused before any spawn (GL-STORE-13 test
  unchanged and green).
- Test correction (new 109v test, after the red commit): the step used `validate`, which exits 1 in the fixture
  project (no hooks or routing configuration), so CRV-1 could never pass for a reason unrelated to the requirement.
  It now uses `inventory` (also a primary-host command, same gates); `reply['valid'] is True` became
  `reply['candidates']` is a list. Red was re-shown with the corrected test on the unfixed code. Class rationale
  `__why_not_scenario__` added (metadata rule for non-unit layers).
- Pin: tests/golive_spawn_inventory.json review_runner.py module AST hash re-pinned (only entry that changed).
- Catalogue regenerated twice, byte-identical; metadata modules and parallel_tests `--module` show no errors.

## Findings, not changed (outside CRV-1..4)

- runner.py `_gather_children` runs the protected copy's `learning-update-check` with a minimal environment; the
  protected gate returns for that command before the session guard, so a Claude primary is not refused there.
- collector_runtime.py `_start_collector_locked` starts the protected copy's `learning-serve`, which also returns
  before the session guard; `verify_account_writer` only verifies and pins, it runs no CLI.
- GL-STORE-12/13 wording vs CRV-1: decided by the primary (D1802), see H-109v-2.

## Outgoing hand-offs

- H-109v-1 (review_runner.py `_claude_primary_caller`, proof class owner-live): a live Claude-primary
  learning-review on the installed build that includes this fix; receiver: the 0.8.109 batch acceptance.
- H-109v-2 (proof class review): reconcile CRV-1/3 with GL-STORE-12/13 wording. CLOSED by the primary (D1802):
  GL-STORE-12/13 cover the account and collector host helpers; review_runner is imported by the project CLI the
  Claude primary already runs (cli.py:3916), so it is not a host helper.
- H-109v-3 (review_runner.py `_claude_primary_caller`; child_launch.py:261; proof class review; receiver S47e client
  isolation, road step 3): COCOLO_CHILD_SESSION is set only for Codex children (child_launch.py:261). A host Claude
  child carrying CLAUDECODE can run the project CLI's primary-host commands on the host (pre-existing in 0.8.108: the
  project CLI checks children only in protected mode or a container), and with 109v it would also pass
  `_claude_primary_caller`. No code change in 109v.
