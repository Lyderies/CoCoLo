# Changed assertions (owner rule 670: requirement changed, decision 799 HG-1)

Both pinned that a 2023 self-restart (older than 24 h, its lane not faulted) is shown in `account_health.attention`.
HG-1 moves it to `account_health.info` (history). The data shown is the same; only where it is listed changed.

1. packages/codex-agents/tests/test_cli_status_client_boundary.py `test_H1c_4_6_status_says_why_a_stuck_account_is_not_restarting`
   - old: `assertIn('restarted itself at', attention_text)` and `assertIn('ingress_cleanup_failed', attention_text)`
   - new: `assertNotIn('restarted itself at', attention_text)`; both strings asserted in the `info` text.
2. packages/codex-agents/tests/test_collector_exit.py `test_E1_the_last_self_restart_is_shown_from_start_up`
   - old: waits for 'restarted itself at' in `account_health.attention`
   - new: waits for it in `account_health.info`.

No assertion was removed. The new `account_health.info` list and `summary` string are additive fields.
