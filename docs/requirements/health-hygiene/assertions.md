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

## HG-U2 fix round 2 (scope freeze: HG-3 is a DRY RUN ONLY in 0.4.0; requirement change by the primary)
HG-3 requirement text, old -> new (tests/requirements/hg.json): old = "lists ... and, with --apply, removes only those it can prove
unused ... --apply deletes only while this process holds the exclusive owner lock ..."; new = dry run only: lists, says which
'look unused', unreadable -> 'incomplete: N could not be read' and never listed unused; --apply refuses with a plain message;
no deletion code in the command. Reason: Codex confirm - the runtime lock does not exclude every service (healthy collector,
project starters, project_service take no runtime gate) and same-user rename races remain; a machine-wide service gate is 0.5.0.
Tests, old -> new (all in tests/test_hg_cleanup.py):
- CleanupTests `..._are_removed_and_a_dry_run_only_lists` -> `..._look_unused_and_nothing_is_removed` (no removal; `looks_unused` replaces `would_remove`/`removed`).
- CleanupTests `..._lock_is_missing_is_removed_when_no_service_runs` -> `..._looks_unused_when_no_service_runs`.
- CleanupTests other tests: `report['removed'] == []` -> `report['looks_unused'] == []`; `good` folder removed -> listed in `looks_unused`; default `clean()` is a dry run.
- CleanupTests `test_HG3_the_owner_unknown_warning_names_the_command` -> REMOVED, subsumed by `DryRunOnlyTests...names_the_dry_run_and_the_manual_step` (also asserts 'by hand', no '--apply').
- HardeningTests REMOVED (deletion-only guarantees, the code is gone): `apply_refuses_while_another_process_holds_the_owner_lock...`, `the_owner_lock_is_held_for_the_whole_deletion...`, `an_owner_lock_that_is_a_link_refuses_apply`, `a_scratch_folder_others_can_write...`, `an_ancestor_others_can_write...`, `truncated_discovery_deletes_nothing...` (-> `truncated_discovery_says_incomplete_and_removes_nothing`), `owner_unknown...when_apply_runs` (-> new text test).
- HardeningTests kept, moved to DryRunOnlyTests unchanged in substance: unreadable lock = unknown, non-regular lock = unknown, final removal leaves a replacement folder (the shared remover the health check uses).
- test_health_workspaces PREP-1 pin (`assertIn('cleanup-leftover-folders', text)`) unchanged and still green.
New: apply refuses plainly and removes nothing; deletion code unreachable; unreadable marker / unopenable folder -> incomplete, never listed unused; summary line.
lifetime_caps.json: `_clean` -> `_scan_scratch` (same cap, text/test updated).
