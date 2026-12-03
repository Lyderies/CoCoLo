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
