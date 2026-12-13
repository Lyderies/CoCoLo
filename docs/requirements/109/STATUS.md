# 109 STATUS (builder, worktree c109, branch fix/109-batch-tests, base dafacf106 = 0.8.107)

Fixed by fixture (each shown red, then green): 109-A test_stale_pending_binding (10 tests), 109-B test_a2a3_followups
(marker, app-server and observation setup; 8 tests) and test_prompt_stdin (1), 109-C test_s17c_installed_catalogue (1),
109-D test_host_slots (1), 109-E test_golive_results_fix1 (1) and fix2 (2). test_s47d_claude passes on this base when run
on its own (no change made).

Applied, approved by owner D1681 (see assertions.md): P1 test_a2a3_followups observation argv (1 test), P2 test_golive_exchange 'orch'
(1 test), P3 test_golive_transport lifetime-registry pin (1 test).

No product code changed. Outgoing hand-offs: none.

109-F (D1682): test_golive_recovery restores test_bridge._PROJECT_TEMPLATE after its mocked-git fixture setUp, plus a
tearDownModule guard. Fixed by fixture only; cured test_host_slots (4) and test_s47d_claude (7) in the same process.
