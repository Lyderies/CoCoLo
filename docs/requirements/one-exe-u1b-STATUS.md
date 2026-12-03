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
