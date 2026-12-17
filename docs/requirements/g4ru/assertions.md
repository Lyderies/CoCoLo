# RU-1 assertion change

In `test_golive_helpers.py`, `test_busy_label_does_not_accept_other_failed_process_replies` previously expected `review_step_unreadable` for a four-field `cocolo_login_unavailable` reply. It now expects that reason, fixed guidance and `learning-open-host-run`. An unregistered `cocolo_login_unknown` keeps the unreadable assertion in the invalid-reply cases. The existing busy retry assertions are unchanged.
