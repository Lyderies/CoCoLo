# F2 — Fix round 2 (last)

Base: `13e3d7108f0c2f1d9817be0e543e85b0b58037e1`, branch `fix/113-f2`.
First product change in this unit. Runner remains OFF. No commits were made;
the Codex builder leaves all changes uncommitted for the primary's red/green commits.

Authority: the round-2 brief and control repository
`reviews/040-g4-f2-confirm2-run-20261217-234642/vresult.json` (`not-ready`, authoritative
over `result.json`). Both HIGH GL-ID-4 findings are addressed: missing guidance
after a safe marker read and note write both fail, and later recovery forgetting
that unnoted skip.

## Product change

When recovery holds the OS writer lock and reading its previously safe marker
fails, it sets and fsyncs the existing inode's sticky mode bit before attempting
the reconciliation note. This durable refusal flag grants no access, creates no
fallback file and preserves the marker bytes. Reservation refuses the flagged
file; subsequent recovery skips it without reading or truncating it. Status can
see the flag through lstat and show the existing `unreadable` reason, failed-note
explanation, no-run check and exact owner removal step. No container attribution
is invented when there is no note. Owner removal permits a fresh reservation.

The unsafe/unnoted path retains its existing guidance and refusal. Note JSON
shape/version and reason-code vocabulary are unchanged; the stored lock-mode
flag is new, so the record/backup/migration/source/refusal checks below were run.

## Red tests on 13e3d7108 -> green

Red-test file: `packages/codex-agents/tests/test_golive_identity_markers.py`.
Three new GL-ID-4 tests in `SkippedMarkerTests`, all through `_settle_gone` with
a real default-enabled ContainerRuntime and actual on-disk locks:

- `test_settle_gone_unreadable_without_note_shows_owner_step`: base returns no
  step (`ValueError: not enough values to unpack (expected 1, got 0)`). Green
  requires the unreadable reason, plain owner step, health attention and repeated
  status with unchanged bytes/modes.
- `test_settle_gone_unreadable_without_note_survives_later_recovery_until_owner_removal`:
  base truncates `b'container:cocolo-run-aaaaaaaaaaaa\n'` to `b''`. Green repeats
  recovery with fresh runtime/store objects, preserves bytes and refusal, then
  removes the exact lock as the owner step directs and successfully reserves it.
- `test_settle_gone_unreadable_empty_lock_without_note_stays_refused`: base
  accepts the empty skipped lock (`AssertionError: ... not raised`). Green also
  repeats recovery while note writing still fails, verifies refusal without any
  note, and verifies explicit owner removal restores reservation.

All three were first red before implementation (2 tests / 0.244 s and 1 / 0.211 s).
Their final versions were also run with the exact base login_store.py restored:
all three red again. That run also reproduces the unrelated backup-cleanup
assertion on the base (4 tests / 2.684 s). Base source SHA-256:
`9180b113876984d4884cda07e65f2149da56db812ce16cb34fb3f59a9cd1cca9`.
Final product source restored byte-exactly, SHA-256:
`d752b0df41cdf463fdde29d85f45c32fe095d8c0122cd0e51384b425bb359f87`.
Final focused run: 38 passed / 0.917 s, including the unchanged unsafe settlement
regression, existing reconciliation tests and inode-reuse cases.
One existing assertion changes with GL-ID-4: `status cannot show` -> `status still
shows`, with an added visible-step assertion; exact accounting is in assertions.md.

## Production source chain

Paths below are relative to `packages/codex-agents/native-package/.codex/orchestration/`:

- `codex_agents/container_recovery.py:346` calls runtime `recover_login` inside
  `_settle_gone`; lines 347–348 suppress its exception. The new tests enter this
  production seam with the caller's established death-proof precondition.
- `codex_agents/container_runtime.py:2651–2657` delegates to LoginStore recovery;
  `login_store.py:1000` defines it, `1043–1051` persists the read-failure flag,
  `1062` writes skipped notes, `819` refuses flagged reservations, `1305` defines
  the shared safety predicate, `1513` supplies read-only status steps and `1566`
  renders unnoted guidance.
- `codex_agents/client_runtime.py:610–611` loads reconciliation steps;
  `732–746` adds their text to health attention and degrades otherwise healthy
  status. `cli.py:3424–3426` routes learning-status to status_client.
- `codex_agents/project_driver.py:653` calls launcher_for; its definition in
  `container_launch.py:827–855` returns None with SETTINGS off, refuses activation
  blockers and otherwise passes the journal state root through runtime_for
  (`749–756`) to TrustedContainerRuntime. ContainerRuntime defaults recovery on
  (`container_runtime.py:1759`) and stores it (`1773`). ProjectDriver creates
  ContainerRecovery only with a launcher (`project_driver.py:3604–3614`). No gate
  was enabled or engine invoked in this unit.

## Validation

Earlier native proof is complete, not pending: the primary's
`reviews/040-g4-f2-confirm2/native-tests.txt` records 274 codex + 9 root tests
passing at this round's base `13e3d7108`. That validates round 1, not this product delta.

Final F2 list: 277 tests / 135.182 s, 30 failure reports, zero errors. Failure
identities are exactly the same multiset as the stored round-1 sandbox run:
22 collector-endpoint failures, six DeathProof mount-inspection reports, boot
identity None and process identity uncertain. No new regression test fails.
Final record list: 411 tests / 107.137 s, 6 failures + 13 errors: blocked ps/socket
operations and consequent CLI assertions, plus the backup fixture's cleanup
assertion independently reproduced on the base. Failure identities match the
earlier record run. This list includes every backup/migration/learning_source/
refusal_steps-named module found by the prescribed grep, learning-store and
upgrade paths, and the login/identity/protected-file modules.
Additional callers: 185 tests / 365.141 s, 39 failure reports, all in
container-stop process tracking / child startup. Custody, routing and acceptance
passed all 125 tests (maximum lane 56.070 s). The stop lane exceeded the
approximate five-minute target but completed inside the wrapper hard limit.
Final root metadata + S1 launch metadata: 9 passed / 17.044 s, with
"metadata_errors": [].
Ruff check . and git diff --check pass.

Final required parallel_tests marker-module run: 40 tests / 2.992 s,
`"metadata_errors": []`; six errors are the pre-existing DeathProof subprocess
audit violations. No layer/stage policy was weakened. The F2 review-verdict
module also reports `"metadata_errors": []`.
Catalogue regenerated twice byte-identically; SHA-256:
`60ddaa432fc5aa88248c1494cee1db3343e023e2da4f1faddac6f13e1a178d29`.
scripts/test-requirements.json adds exactly the three new GL-ID-4 checks; no new
test module or requirement ID needed a layer/stage/timing registration.

Native F2, record and caller rerun requests were rejected by the approval system with
`approval request failed`; they did not execute. Current-delta native proof is
pending, clearly distinguished from the completed round-1 native proof above.

## Outgoing hand-offs

H-G4F2-1 — source: docs/requirements/g4f2/STATUS.md:82. Receiver: primary / G4 sub-gate 4.6.
Proof class: native. Run the frozen product delta's F2, record and caller lists
below, verify metadata_errors is empty, and resolve or record the pre-existing
component audit violations before acceptance. No owner requirement decision is
needed. Commit the red-test and green-product changes from this uncommitted tree.

```text
tools/run-tests.sh ~/Code/temp/g4f2 fix/113-f2 codex tests.test_golive_identity_markers tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_account_settlement_recovery tests.test_account_settlement_driver tests.test_s26_container_dispatch tests.test_container_recovery tests.test_golive_recovery tests.test_review_verdict_required
tools/run-tests.sh ~/Code/temp/g4f2 fix/113-f2 codex tests.test_account_observation_backup tests.test_backup_installed_project tests.test_backup_reply_private tests.test_large_project_backups tests.test_owner_backup_streamed tests.test_owner_backup_streamed_b tests.test_learning_migration tests.test_learning_migration_p2 tests.test_learning_migration_p3 tests.test_learning_migration_p4 tests.test_golive_migration tests.test_learning_source_image tests.test_learning_source_image_legacy tests.test_learning_source_transfer tests.test_refusal_steps tests.test_learning_store tests.test_learning_cli_upgrade_paths tests.test_learning_qa_upgrade tests.test_s20_logins tests.test_golive_logins tests.test_golive_identity tests.test_golive_git_admission tests.test_golive_helpers
tools/run-tests.sh ~/Code/temp/g4f2 fix/113-f2 codex tests.test_container_stop tests.test_golive_custody tests.test_golive_routing tests.test_s47e_acceptance
tools/run-tests.sh ~/Code/temp/g4f2 fix/113-f2 root test_generate_test_metadata tests.test_s1_launch_metadata
```

Raw evidence remains private for owner cleanup: `/private/tmp/g4f2-fix2-*.log`,
the base/restoration helper, wrapper temporary folders and parallel_tests logs.

## Accepted dark (D1878, 18 Dec): independent decision split (Claude A, Codex B only on legacy sticky-lock compatibility)
Primary acceptance correction (D993.3, as D1733): base 731b59aab creates login locks only with mode 0600 (login_store.py:812 O_CREAT|O_EXCL
0o600) and never sets S_ISVTX on a lock (git grep), so no CoCoLo-produced 01600 lock exists; a hand-made one is refused fail-closed with
the owner step (no data loss). Ordinary 0600 locks keep base behaviour.
ACTIVATION BLOCKERS (GL-ID-4, before activation; follow-up unit F2d, failing tests first):
- H-G4F2-1 (HIGH) pread AND fchmod fail AND note write fails: no flag, no note; later recovery can truncate.
- H-G4F2-2 (HIGH) pread ok, ftruncate fails: unreadable skip without the flag; with note failure no guidance, later recovery can clear.
- H-G4F2-3 (HIGH) reservation and recovery inspect mode before flock: a second recovery or a reservation can act after the first flags
  the lock; require post-acquisition validation with deterministic interleaving tests.
- H-G4F2-4 (MED) open/fstat failure followed by note failure bypasses flag creation; distinguish truncate-ok + fsync-fail from failed truncate.
- H-G4F2-5 (MED) same-inode permission normalization can drop an unnoted flag; backup/restore handling of the flag; supported-platform
  sticky-bit behaviour on regular files (macOS, Linux).
