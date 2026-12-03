# Changed assertions (owner rule 670)

None. HG-1 now keeps a restart in attention unless its age is proven by boot-session identity and monotonic time, so the two
earlier pins (test_cli_status_client_boundary `test_H1c_4_6_...`, test_collector_exit `test_E1_...`: a restart whose age is
unproven shows in `account_health.attention`) hold unchanged; both files are back at their original text.
`account_health.info` and `.summary` are additive fields. The HG-6 positive tests of this unit (own tests, added earlier)
now carry cleanup proof; the case without it expects the refusal `reservation_open`.

## HG-U2 fix round 1 (HG-3 cleanup hardening)
Changed assertion (one): `CleanupTests.test_HG3_a_run_past_the_folder_limit_removes_what_it_listed_and_says_more_are_left`
(old: a run past the listing limit removes what it listed and says more are left, repeated runs finish the job) -> REMOVED,
replaced by `HardeningTests.test_HG3_truncated_discovery_deletes_nothing_and_says_incomplete` (new: truncated discovery
deletes nothing and reports `incomplete`). Reason: Codex finding 4 and owner decision (d): discovery must be complete before
any deletion. The old test had no other assertion of value; its "again and again until all go" path no longer exists.
Added: unreadable / non-regular instance lock = unknown; apply needs the exclusive owner lock (held through deletion, released
after, refused on contention or a link); group/other-writable scratch or ancestor refuses; final removal leaves a replacement
folder; owner_unknown text names the dry run and when apply runs. `test_HG3_the_owner_unknown_warning_names_the_command` stands.
Also lifetime_caps.json entry health_workspaces.py::_clean re-pointed to the truncated-discovery test (its 'ends' text updated: a cap hit now refuses apply).
