# ONE-EXE U1b STATUS (branch one/u1b from one/u1a 48ecfa05, worktree ~/Code/temp/cocolo-one-u1b)

Built: inproc kinds installer / nested / git / handoff; install.py RUNNER + DEADLINE_CHECK hooks (nested package installers and
the installer's owner-CLI calls run in the engine process); protected scopes (SCOPES in inproc.py; docs/requirements/one-exe-u1b.md);
flow.py run_inproc_op (installer, prepare-bytecode, commit, hand-over CLI ops, attest hand-offs); shim FAKE_* branches for
installer/hand-off; W13 tests ONE-3 (<=2 first run, update adds <=1, counted through every descendant, unknown starts fail).
Tests added: ONE-9b protected-scope latch, expired installer deadline rolls back, scope table documented.
Assertions changed: docs/requirements/one-exe-u1a/assertions.md (section U1b).
Green (--jobs 1): test_setup_w13_starts, test_setup_sh, test_setup_wizard_source, test_s33g_setup, test_owner_tool_bounds,
direct set, straight*, update*, vm*, s33e (63 units, ~15 min).
TODO (blocked by the primary's full run): red proof of the new tests against u1a code; L1 e2e; test_install/test_attest runs.

## Red proof (throwaway worktree at one/u1a 48ecfa05 with the new tests, shim, registry and test_setup_sh copied in; deleted)
RED on u1a code: test_a_cancellation_inside_a_protected_scope_waits_for_the_writes_then_stops (no `scope`), test_an_expired_installer_deadline_fails_and_rolls_back_before_the_next_step (no DEADLINE_CHECK), test_every_protected_scope_has_a_documented_bounded_deadline (no SCOPES), test_a_full_straight_set_up_starts_python_at_most_twice and test_an_update_adds_at_most_one_python_start (installer, nested installers, commit, hand-offs were processes), test_owner_tools_..._start_no_python (the u1a branch with the new stand-in). GREEN at f9a0fcd2.

## Green after the red proof: test_install, test_attest, codex:tests.test_lifetime_cap_guard (scans only the runtime package; the ONE-9b deadlines live in scripts/, no entry needed), test_test_framework, test_generate_test_metadata, test_s33d_terminal_release, test_s14g_hold_queries.
## L1 e2e on one/u1b: 939 s, 1 check FAILED (u1a passed 32/32 at 829 s): g5_after_close_every_claimed_run_released_next_probe_gets_a_slot_and_nothing_active (279 s; "the next billing probe, the one refused while the machine was full, gets a slot and completes", reason g1_unexpected_exit; G1 and G5 requirements). Not yet known whether it is a U1b regression or load (the machine was shared); needs a rerun or the report at /tmp/claude-501/u1b/e2e-l1.json. Rebase onto 0.8.79 not done yet.

## L1 e2e investigation (g5)
Run 1 and run 2 (one/u1b f9a0fcd2): FAILED g5 (279.5 s both; u1a: passed, g5 131 s), reason g1_unexpected_exit, i.e. some captured step in a World during that check exited non-zero unexpectedly. The report names no process.
Evidence gathered: the capacity scene run alone (twice, 120 s): probe_free code 0, ready true, probe launched, CAPTURE_BREAKS []. A third L1 run with a temporary debug dump (not committed): g5's probe_free was code 0, ready, launched. A fourth L1 run (same code plus the dump): PASSED, g5 123 s, all checks. So the failure is timing/environment dependent and not reproducible; the probe the check names always succeeded when observed. Not root-caused: no capture-break dump from a failing run exists (the dump only ran in passing runs). If g5 fails again, rerun with the temporary dump in e2e_support.capture_breaks (log code and the tail of the captured text for g1_unexpected_exit). Debug patches reverted.
Rebased onto version/0.4.0 145e391c (conflict in tests/wizard_direct_driver.py resolved keeping both sides). --affected degenerates to a full run here (u1a/u1b files are new to the base; the map has no record of them), so the named modules (76 units, 702 s at --jobs 2, plus test_install, test_attest, test_test_framework, test_generate_test_metadata) were run instead: all green, metadata [].

## Fix round 1 (Codex review: 1 HIGH, 3 MED)
H1 valid: `checkpoint()` no longer raises inside a protected scope (the outer guard delivers the cancellation after the scope);
  `inproc.checkpointed` is the wrapper. Test: test_a_cancellation_between_hand_over_phases_lets_the_hand_over_finish_first (real CLI
  step order: records moved, then signal, then register still runs; unprotected it is cut off).
M2 valid: install.py checks the deadline before each package step, AFTER the last one and before the settings write and success, and
  in commit_paths before the ref moves (the last safe boundary); every plumbing git step has a 120 s timeout (each step is atomic);
  rollback/reconciliation is not cut short (it is a write) and is bounded by the package installers' own timeouts. A single CLI
  hand-over call is not interruptible by design: its deadline is checked at the boundary before each call. Tests: deadline passing
  after the first package wrote, deadline passing during the final package (settings not written, not reported done), expired commit
  deadline leaves the branch where it was, a cancellation after the first package wrote lets the whole transaction finish.
M3 valid: attest.py `CLI_RUNNER` runs run_cli's CLI calls in this process (grant on stdin, `/dev/fd/N` signature, `--state-root`, reply
  validation unchanged); the owner-key and billing commands joined the in-process allowlist, run in the "handover" scope; the project
  is marked unproven before a hand-off. Test: test_attestation_cli_calls_run_in_process_... A REAL (not FAKE_ATTEST) billing
  hand-off count was not measured: the L1 lifecycle flows run real attestation and should be rerun natively.
M4 valid: `inproc.preload()` (U2's name and body kept, so one/u2 merges cleanly) now also loads every `codex_agents` module named by an
  import statement anywhere in the CLI and the package (lazy imports), and runs at the start of setup.sh's wizard too
  (setup-wizard.py `_wizard_main`); the engine path calls it at initialize (one/u2). Test: after preload, the CLI, a tool and the
  installer import no new application module. check_origins now also covers `claude_agents`.
Red proof: against 29441848 five of the new tests fail (missing checkpointed/preload/CLI_RUNNER; final-phase deadline and commit
deadline not enforced); the first-package deadline and the cancellation-after-first-package tests already held and stay as guards.
Green: 75 named units (setup, direct, straight, update, vm, s33e, install, attest, framework, metadata).
Not done: the inproc_shim FAKE_SLOW branch still sleeps in a child (the real cancellation-after-first-package behaviour is the unit test).

## Fix round 2 (Codex confirm: H1 closed; M2, M3, M4 partly) - the LAST round
M2: every protected kind now sees the scope deadline. git and installer get install.DEADLINE_CHECK; tool and hand-off get attest.DEADLINE_CHECK
  (run_cli refuses to start a CLI call after it); CLI hand-overs, nested package installers (prepare-bytecode) and the attest hand-off's CLI calls
  check `expired()` before each call (`_runner`, `_hand_off_cli`, `checkpointed` steps raise DeadlineExpired) and before success
  (`guarded(verify_deadline=True)` turns a late 0 into status 1 with the TIME_LIMIT text). Reconciliation: the installer rolls back through its
  journal, the commit stops before the ref moves, a hand-over/prepare-bytecode reports failure and the project stays marked unproven (the
  next setup run re-checks it); nothing kills a write. The interactive hand-off itself has no scope (the owner's typing time is not bounded);
  each CLI call inside it has the "handover" scope. Test: test_every_protected_kind_receives_the_scope_deadline_at_its_safe_boundaries.
M3: MEASURED. tests/billing_handoff_driver.py runs attest.py's REAL attest_provider (observe, ask, sign with ssh-keygen, check-novalidate,
  record with the signature over /dev/fd) through the REAL run_cli -> CLI_RUNNER -> inproc._hand_off_cli -> execute -> guarded path, in a child
  Python started under the self-logging start counter (inproc_shim --audit). Only the CLI body (provider-observe / record endpoint, i.e. the
  provider network and the billing store) is replaced by a recording stand-in. Python starts counted: 1 (the driver itself) = 0 added by the
  hand-off (ONE-3 bound: setup 2, update +1). Test: test_a_real_billing_hand_off_adds_no_python_start. The real CLI's own internal launches
  are not in this number (its body is faked); the pty runs (SetupPythonStartsTests) cover the CLI calls the wizard makes.
M4: preload loads from SOURCE: effects.SourceOnly loader + effects.source_only() (swaps the activated cache loader's get_code away for the
  length of a load, so modules that install.py/attest.py load by their own spec are source-loaded too) + a meta-path finder for the
  application packages; it now also covers every claude_agents module (package.py imports it inside main) and scans attest.py, install.py and
  the codex package installer for lazy imports. Test: tests/preload_probe.py via test_the_preload_covers_claude_packaging_and_loads_every_application_module_from_source
  (cache-loader stand-in never sees an application module; every loaded application module's loader is SourceOnly; the persisting ops then import nothing new).
Red proof: against 1c0828a9 the M2 test failed (git check inactive), the M4 probe failed (claude_agents not loaded); the M3 measurement passed first time (0 added).
Assertions changed: none.
