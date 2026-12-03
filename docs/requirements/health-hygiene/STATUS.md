# Health hygiene status (branch fix/health-hygiene, worktree ~/Code/temp/cocolo-hg)

- HG-U1 (HG-1, HG-2, HG-5): DONE. client_runtime.py: `_restart_is_history`, `INFO_ONLY_CHECKS`, `_summarize_health`
  (new `account_health.info` and `.summary`).
- HG-U3 (HG-4): DONE. Root cause in requirements.md. health_spiral.py run_unclosed text names the full id and working commands.
- HG-U2 (HG-3, prep-folder command): NOT started (separate unit).
- Tests: packages/codex-agents/tests/test_health_hygiene.py (6 tests, registered; ids in tests/requirements/hg.json).
  Affected modules re-run green: s35_health_spiral, health_monitor, health_holds, cli_status_client_boundary,
  health_ledger, health_contention, reply_shape_live/compatibility, refusal_steps, account_lane_restart,
  collector_exit, s12_account_lanes, account_restart. Changed assertions: assertions.md.

## Fix round 1 (Codex review: 3 HIGH, 2 MED), all fixed with red tests first
- HG-4 text now two findings (run_unclosed, run_unclosed_close) with complete commands (--project-root, --status); tests parse them with the real cli parser; ids not matching `orc:[0-9a-f]{64}` are never printed (generic warning).
- HG-1 history needs wall age > 24 h, lane known and not faulted, and (same boot) monotonic agreement; malformed record -> generic attention line; no silent vanish.
- HG-5 ok -> degraded whenever attention is non-empty (after all lines are assembled).
- HG-2 tests use the real HoldsCheck on a real store. No new assertion changes beyond assertions.md.
