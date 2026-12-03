# Changed assertions (owner rule 670: requirement changed, decision 799 HG-1)

Both pinned that a 2023 self-restart (older than 24 h, its lane not faulted) is shown in `account_health.attention`.
HG-1 moves it to `account_health.info` (history) once its age is PROVEN (restart before a reboot and uptime over 24 h, or
same boot and the monotonic clock over 24 h); while the age is unproven (e.g. a freshly rebooted machine) it stays in
attention. The tests therefore expect `info` or `attention` according to this machine's uptime.

1. packages/codex-agents/tests/test_cli_status_client_boundary.py `test_H1c_4_6_status_says_why_a_stuck_account_is_not_restarting`
   - old: `assertIn('restarted itself at', attention_text)` and `assertIn('ingress_cleanup_failed', attention_text)`
   - new: the same two strings in `info` when the uptime proves the age, in `attention` otherwise (and exactly one of them).
2. packages/codex-agents/tests/test_collector_exit.py `test_E1_the_last_self_restart_is_shown_from_start_up`
   - old: waits for 'restarted itself at' in `account_health.attention`
   - new: waits for it in `info` or `attention` (the line is always shown; where depends on uptime).

No assertion was removed. `account_health.info` and `.summary` are additive fields.
