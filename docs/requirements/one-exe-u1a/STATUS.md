# ONE-EXE U1a STATUS (branch one/u1a, worktree ~/Code/temp/cocolo-one-u1a, base int/p8-owner-edits 118d99fb)

Scope: owner tools (attest.py), the clone's cli.py operations and the path helper run IN-PROCESS (design ONE-4, ONE-6, ONE-9a).
Installer operations, nested package installers, `_owner_cli`, attest hand-offs: U1b. Engine, protocol, tty: U2.

Built: scripts/setup_wizard/inproc.py (call table + `guarded` wrapper), Terminal.run_inproc, flow.py call sites
(owner_tool, run_owner_cli, owner_cli_reply: codex-session-scan, learning-update-check, path helper `paths`).
Tests: tests/test_setup_w13_starts.py (+ InProcessOperationTests), tests/inproc_shim.py (observer), driver `_ops_hook`.
Requirements: tests/requirements/one-exe-u1a.json (ONE-4, ONE-6, ONE-9a), docs/requirements/one-exe-u1a.md.

Measured Python starts, one straight first-run set-up through setup.sh in a pty (stand-in python3 count / audit):
before 17 counted (+ at least 8 nested installer launches the stand-in cannot see = at least 25); after 7 counted (+9 nested
audited = at least 16). Descendants are counted by an audit hook in every process the stand-in starts (sees only its own
launches, any interpreter path); processes those launch by absolute path are NOT hooked, so both numbers are lower bounds.

The strict lifecycle e2e (L1) was started once and stopped unfinished after 5+ min (over budget; primary full run began): NOT proven there, rerun `python3 -I -B scripts/e2e_lifecycle.py --flows L1` natively.

Open for U1b/U2: no spinner during an in-process call (single thread; label shown once); the installer's nested launches;
`learning-serve` is refused in-process (os.execv); ONE-6 source preload (modules the call will import are loaded lazily here,
from source; the gate marks the project unproven first for every clone-CLI run step, as before).

## Fix round 1 (Codex review REJECT: 3 HIGH, 2 MED) - code and tests written, NOT YET RUN (primary full run in progress)
1 HIGH cancellation: valid. `inproc.Cancelled` (BaseException) is raised by the call's signal latch; `guarded` re-raises the engine's
  own Stop after restoring; CLI mutating steps are wrapped with `checkpoint()` at load (`_CHECKPOINTED`). Test:
  `test_a_cancellation_inside_the_real_collector_start_cannot_let_the_service_start_continue` (real `_start_collector_quietly`).
2 HIGH atomic restore: valid. Cleanup registered per acquisition (`undo`), cancellation signals blocked during setup and restore,
  each restore step isolated, pending cancellation delivered last. Test: `test_a_failure_during_setup_restores_every_descriptor_and_stream`.
3 HIGH provenance: valid. `check_origins` fails closed (before load, before and after each CLI call) on codex_agents/bytecode_runtime
  modules outside this clone; `ORIGINS` records the loaded CLI and package files. Test: `..._installed_runtime_or_another_checkout_stop_the_call`.
4 MED counter: valid. Every Python start now logs ITSELF (starts.log, generation+pid) and rewrites its children's Popen/exec/posix_spawn
  (absolute paths too; long-lived services excluded by name). Tests: `..._follows_every_descendant_launch` (ratchet 14 = MEASURED (was a placeholder)
  from the earlier lower bound: set it to the measured value on the first run) and the three-generation absolute-path chain test.
  The seven-start ratchet is separate and unchanged.
5 MED production log: valid. `inproc.execute` is the one boundary: started line, then outcome (`exit N` or `interrupted: ... changes
  unknown`), sanitized argv, monotonic seconds, into the wizard's step log (`Wizard.record_operation`). Test:
  `test_every_operation_is_logged_once_with_sanitized_argv_outcome_and_duration`.
Risks to check on the first run: step-log line counts asserted anywhere; stand-in now routes `-c` launches through the shim too.
Fix round 1 RUN: all named modules green, no step-log assertion changed; ratchet measured 14 (7 counted through PATH).

## Fix round 2 (final): masking inside the outer try (removed cwd), restore failures raise Stop (mask always restored), idempotent launch rewriting, any interpreter flags + posix_spawnp, unknown starts fail the ratchet (unknown.log). New tests were written with the code (no separate red run). Named modules green.

## Red proof for the round-2 tests (throwaway worktree at 1de78f82 with only the new test files copied in; worktree deleted)
- test_a_removed_working_folder_never_leaves_cancellation_signals_blocked: RED (FileNotFoundError from os.getcwd before the mask was guarded) -> GREEN at ee5094bf.
- test_a_restore_that_fails_is_reported_not_a_normal_return: RED (AssertionError: Stop not raised, status returned normally) -> GREEN.
- test_the_start_counter_counts_each_launch_once_whatever_call_flags_or_path_made_it and the unknown-start check in
  test_the_true_start_count_follows_every_descendant_launch: RED against the round-1 shim (ImportError: unknown_starts missing; the
  round-1 shim also rewrote only exact isolation flags) -> GREEN with the round-2 shim. With the round-2 shim alone these two pass on round-1 product code, because the instrumentation is test infrastructure.

L1 strict lifecycle e2e on the rebased branch: ran 829 s, all checks passed (report kept outside the repo).
