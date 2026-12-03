# Health hygiene status (branch fix/health-hygiene, worktree ~/Code/temp/cocolo-hg)

- HG-U1 (HG-1, HG-2, HG-5): DONE. client_runtime.py: `_restart_is_history`, `INFO_ONLY_CHECKS`, `_summarize_health`
  (new `account_health.info` and `.summary`).
- HG-U3 (HG-4): DONE. Root cause in requirements.md. health_spiral.py run_unclosed text names the full id and working commands.
- HG-U2 (HG-3, prep-folder command): NOT started (separate unit).
- Tests: packages/codex-agents/tests/test_health_hygiene.py (6 tests, registered; ids in tests/requirements/hg.json).
  Affected modules re-run green: s35_health_spiral, health_monitor, health_holds, cli_status_client_boundary,
  health_ledger, health_contention, reply_shape_live/compatibility, refusal_steps, account_lane_restart,
  collector_exit, s12_account_lanes, account_restart. Changed assertions: assertions.md.
