# F2d assertion accounting — GL-ID-4 / D1878

Authority: the F2d brief pre-approves re-pinning old expectations. A durable
refusal record is independent of a lock's mode, inode and existence. The owner
must reconcile and remove that record explicitly; deleting/replacing only the
lock must not authorize reuse. No exception assertion was weakened or removed.

All changes below are in
`packages/codex-agents/tests/test_golive_identity_markers.py`.

| Existing test | Old -> new |
| --- | --- |
| `SkippedMarkerTests.test_settle_gone_unreadable_without_note_survives_later_recovery_until_owner_removal` | Delete lock -> explicitly delete lock AND `.refused` before expecting no step / a new lease. |
| `SkippedMarkerTests.test_settle_gone_unreadable_empty_lock_without_note_stays_refused` | Delete lock -> explicitly delete lock AND `.refused` before expecting a new lease. |
| `SkippedMarkerTests.test_skipped_marker_shows_owner_reconciliation_step` | Delete lock -> explicitly delete lock AND `.refused` before expecting no step / a new lease. |
| `SkippedMarkerTests.test_unreadable_bound_marker_keeps_login_refused_and_shows_step` | Safe replacement immediately gives `[]` -> replacement still gives one step; explicit `.refused` removal then gives `[]`. The original final `[]` assertion remains. |
| `SkippedMarkerTests.test_notes_are_owner_only_and_bounded` | Delete lock -> explicitly delete lock AND `.refused` before expecting stale-note cleanup. |
| `FixRound1Tests.test_unsafe_active_marker_is_skipped_and_noted` | Delete lock -> explicitly delete lock AND `.refused` before testing a fresh ordinary active marker. |
| `FixRound1Tests.test_noted_unsafe_lock_is_never_cleared_or_reused_after_its_permissions_recover` | Both owner-reset transitions delete only the lock -> both explicitly remove `.refused` too. Same-inode chmod refusal and all original assertions remain. |
| `ReusedInodeTests.test_status_recognises_a_replacement_that_reuses_the_noted_inode` | Replacement immediately gives `[]` -> replacement retains one step; after explicit `.refused` removal, the original `[]` assertion still verifies stale-note inode handling. Read-only snapshot assertion remains. |
| `ReusedInodeTests.test_reservation_recognises_a_replacement_that_reuses_the_noted_inode` | Replacement immediately permits lease -> replacement raises `LoginBusy`; after explicit `.refused` removal the original lease assertion remains. |

Nine existing tests, ten owner-reset transitions. Two old empty-step assertions
are strengthened to one-step assertions before reconciliation, with their
original empty-step assertions retained afterward. A new busy assertion
strengthens the replacement reservation test. No layer/stage/budget policy was
changed. New F2d tests independently prove that lock removal alone still refuses
and that explicit record removal permits reuse.

The 14 new marker tests and one new real backup/isolated-restore/rollback test
are additions, not replacements. The existing reservation/note interleaving
already passes the accepted base and is retained as coverage; the other 14 new
checks reproduce red on the accepted base. No other existing test assertions
were changed.

## Primary alignment (native run at b8351ba65, D1849)

| Existing test | Old -> new |
| --- | --- |
| `tests.test_s26_container_dispatch.DispatchTests.test_r1_unsafe_login_lock_never_turns_proven_gone_into_stop_failed` | Replacing the lock with a new private inode -> `complete_custody` True. New: replacement still gives False; the retry writes a note matching the replacement inode with `unknown` attribution. Removing only `.refused` still gives False and recreates that record. After checking no run uses the login, explicitly remove BOTH the matching note and `.refused` -> original True, unchanged marker bytes and successful lease assertions. |

The primary's intermediate expectation (`.refused` removal alone -> True) was
red because recovery while the record exists notes the replacement itself.
GL-ID-4 never guesses away that matching note; the F2d requirement makes the
separate record an additional refusal, not a replacement for note-based refusal.
This pre-approved alignment models complete explicit owner reconciliation.
All earlier refusal assertions remain; new checks prove note identity, unknown
attribution and refusal after removing only one of the two records. No product
change or assertion weakening is needed.
