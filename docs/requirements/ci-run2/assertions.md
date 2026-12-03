# Changed assertions (CI run 2)
1. tests/test_s17c_stored_records.py test_a_bootstrap_providers_latest_older_billing_and_headroom_per_account_are_kept: query `content LIKE '%stubprov%'` -> `CAST(content AS TEXT) LIKE '%stubprov%'`
   (same rows on any SQLite; reason: BLOB LIKE support differs by build). `assertTrue(older)` now has a diagnostic message.
2. tests/test_s37h2_pool_busy.py: `assertEqual('run_unavailable', reply.get('reason_code'), reply)` -> same assertion with a longer diagnostic message. No expectation changed.
3. test_collector_exit: tests moved (not changed) to test_collector_exit_b: the six listed in PART_B.
