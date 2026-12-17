# F2d — GL-ID-4 activation blocker correction

Current: **Fix round 2** (last), 18 December 2026, base `9bbb6a73b`, branch
`fix/113-f2d`. The section below supersedes earlier implementation summaries.
Changes remain uncommitted; runner OFF. Native validation remains H-G4F2D-1.


## Fix round 2 — final confirmation corrections

Authority: the final fix brief and both full review replies in control review
`040-g4-f2d-confirm-run-20261218-102552` (worker ready-with-corrections,
verifier NOT-READY). The four accepted requirements are recorded in REQUIREMENTS.md.
Only `login_store.py` changes in production; ContainerRecovery's existing
ReconcilePersistenceError path continues to retain journal custody and back off.

Before inspecting a flocked marker, recovery creates an empty private
`<provider>-<login>.recovering` intent, validates its descriptor and synchronizes
both file and parent directory. It does not inspect or truncate the marker if
that synchronization fails. A failed read therefore already has durable custody,
independent of later `.refused`, note and fchmod failures. A fresh store/recovery
recognizes the intent before any read or truncate, even after same-inode chmod.
It must publish a synchronized `.refused` before retiring that earlier intent;
failure retains ContainerRecovery custody again. A clean operation alone removes
its own fresh intent and synchronizes the directory. Reservation and read-only
status recognize either record, including with no marker, and status names every
record the owner must reconcile. A crash during normal recovery conservatively
leaves an owner refusal; recovery never treats an earlier intent as clean success.

The scan includes `.lock`, `.refused` and `.recovering` names, deduplicated by
login. Record-only refusals retry file and directory synchronization before
settlement. Operational flock errors take the refusal/note publication path and
leave other locks recoverable. One marker descriptor at a time is held through
its own record and note publication under the directory guard; no marker lock
is awaited under that guard. Note failures are collected across markers, and
stale-note cleanup is limited to the relevant marker before releasing its flock.
No marker note shape, reason vocabulary, ledger schema or account op changes.

### GL-ID-4 red -> green

Red-test file for the primary's red/green commits:
`packages/codex-agents/tests/test_golive_identity_markers.py`.
The four new `F2dFix2Tests` below ran RED before product edits (29 tests,
8.207 s total including mandatory lifetime/activation modules; five failure
reports and two errors, including the existing activation boot failure):

- `test_combined_persistence_failures_survive_normalization_and_new_recovery`:
  original marker was cleared on retry -> bytes preserved across combined pread,
  record, note and fchmod failures, same-inode normalization, another failed
  custody retry, and successful synchronization by a NEW recovery/store. The
  test also checks read-only visible intent, busy refusal and final settlement.
- `test_record_without_marker_retries_failed_sync_before_settlement`: no retry
  or error -> record-only recovery raises ReconcilePersistenceError for file OR
  directory fsync failure, then retries successfully without recreating a marker.
- `test_operational_flock_error_refuses_one_lock_and_recovers_the_next`: whole
  scan aborted -> first marker retained/refused and second marker cleared.
- `test_descriptor_budget_processes_all_markers_without_stalling`: guard open
  failed and no markers processed -> all 13 markers cleared with at most four
  simultaneous fake-opener descriptors, all closed, no leftover intent/refusal.

All four now pass. The fifth additive check,
`test_unsynchronized_intent_never_reads_marker`, verifies failed intent sync
prevents pread, even with the other refusal signals unavailable. It was added
as synchronization-order coverage after the four initial red proofs, so it is
not claimed as an additional before-product red test.
No existing assertion/fixture changed; earlier D1849 old -> new pins remain
intact, as recorded in assertions.md. An intermediate unsafe/unreadable diagnostic
regression was fixed in production to preserve the original unsafe assertions.

### Completed validation and limits

All commands use the control repository's wrappers, synthetic state and
COCOLO_SKIP_REAL_PODMAN=1. No real credentials or sign-in files were accessed.
No raw test logs/evidence were written into the repository.

- Required F2 list: **225 tests / 158.861 s, 17 failure reports, zero errors**;
  all five new checks and all 55 dispatch tests pass; `metadata_errors: []`.
  Remaining reports: six existing DeathProof mount-inspection reports, activation
  boot identity None, one container-recovery collector setup, four CLI-open
  socket/process startup and five dispatch-client account/process fixtures.
  This is a sandbox result, not native-green proof or a paired base comparison.
- After final test-only strengthening (note writing also unavailable on the
  second custody retry), the focused wrapper ran **30 tests / 8.167 s**: all
  five additions and seven lifetime guards pass; only the same activation boot
  identity assertion fails. No product logic changed after the F2 run.
- Root `test_generate_test_metadata` + `tests.test_s1_launch_metadata`:
  **9 passed / 17.529 s**, `metadata_errors: []`.
- Additional record/backup/migration/status consumers: **437 tests / 94.580 s,
  10 failures and 25 errors**. These include denied collector sockets and process
  inspection, the previously documented backup fixture cleanup assertion and
  bounded activity observations. No new F2d test is in this list. Native proof
  and any necessary exact-base comparison remain primary obligations.
- Required parallel_tests run for the only touched test module: **77 tests /
  3.045 s test time (3.8 s reported run elapsed), `metadata_errors: []`**.
  All five additions pass; six existing DeathProof subprocess-audit errors remain.
  No layer/stage/audit/budget rule was relaxed.
- Catalogue generated twice byte-identically; exactly five GL-ID-4 checks added,
  no new module/requirement. SHA-256:
  `be93530b6b5e81fcbccd535b90b76b10dd8409f78c747962f6b87b12828de70d`.
  Final production login_store.py SHA-256:
  `56f2cf13ec7b299ee329c27459aa50c5e41b8f4057909b89afdfcddb75e3f9fe`.
- Ruff check . and git diff --check pass. No test remains running. Changes are
  uncommitted; runner OFF; no install, service operation, real engine or commit.

Both requested outside-sandbox reruns (F2 and additional consumers) were rejected
by automatic approval review with `approval request failed`; neither executed.
No owner requirement decision is needed. H-G4F2D-1 remains with primary/G4
sub-gate 4.6 before acceptance or activation, now including the `.recovering`
intent's crash/retry semantics and the lists below on the frozen committed head.
The primary must record native metadata_errors empty and the existing audit
issues' disposition; Linux platform proof remains outstanding.

Exact final commands, from the control repository (all completed in the sandbox):

```text
tools/run-tests.sh ~/Code/temp/g4f2d fix/113-f2d codex tests.test_golive_identity_markers tests.test_golive_logins tests.test_container_recovery tests.test_s26_container_dispatch tests.test_learning_migration tests.test_dispatch_client_runtime tests.test_cli_open_client_runtime tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required
tools/run-tests.sh ~/Code/temp/g4f2d fix/113-f2d root test_generate_test_metadata tests.test_s1_launch_metadata
tools/run-tests.sh ~/Code/temp/g4f2d fix/113-f2d codex tests.test_account_observation_backup tests.test_backup_installed_project tests.test_backup_reply_private tests.test_large_project_backups tests.test_owner_backup_streamed tests.test_owner_backup_streamed_b tests.test_learning_migration_p2 tests.test_learning_migration_p3 tests.test_learning_migration_p4 tests.test_golive_migration tests.test_learning_source_image tests.test_learning_source_image_legacy tests.test_learning_source_transfer tests.test_refusal_steps tests.test_learning_store tests.test_learning_cli_upgrade_paths tests.test_learning_qa_upgrade tests.test_s20_logins tests.test_golive_identity tests.test_golive_git_admission tests.test_golive_helpers tests.test_cli_status_client_boundary tests.test_status_write_frequency tests.test_lifetime_cap_guard tests.test_golive_activation
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_golive_identity_markers
```

Wrapper scratch directories (synthetic, retained by the wrapper for owner cleanup):
`/private/tmp/claude-501/rt-g4f2d-16898` (red), `rt-g4f2d-17898` (intermediate),
`rt-g4f2d-19478` (intermediate full), `rt-g4f2d-37614` (final F2),
`rt-g4f2d-45401` (root), `rt-g4f2d-46560` (consumers), and
`rt-g4f2d-55921` (final focused check), and `/private/tmp/ptfcw3fr15` /
`/private/tmp/ptp7ol0j7v` (parallel metadata checks).

## Earlier rounds (historical)

Base: `81a5fa61c8f8d9d05f6e201441f287ab051f94a5` (accepted F2), branch
`fix/113-f2d`. COCOLO-EXCEPTION builder under the control repository's
`tools/cocolo-builder.sh` and `BUILDER-RULES-0.4.0.md`. Runner remains OFF.
No credentials were read, copied or logged; fixtures are disposable synthetic
state. No commit, install, push, merge, service operation or real engine run.
Changes are uncommitted for the primary's red/green commits.

Authority: F2d brief, GL-ID-4, D1878, the accepted-dark section of
`docs/requirements/g4f2/STATUS.md`, and authoritative `vresult.json` in control
reviews `040-g4-f2-decision-run-20261218-022349` / `040-g4-f2-confirm3-run-20261218-011749`.
The requirement file preceded the first failing test and all product edits.

## Product behaviour

Only `login_store.py` changes in production. Every recovery skip creates an
empty private `<provider>-<login>.refused` record in the private `login-locks`
root with O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC. The new descriptor and parent
directory are fsynced. No marker read, fstat, chmod, truncate, marker fsync, note
write or note replacement is needed to persist that record. For skips while a
writer flock is held, this happens before releasing it. An open failure also
creates the separate record. Existing records are never replaced or deleted.

Reservation checks the record even if its lock is absent, and checks current
metadata, legacy sticky and the record again after flock. Recovery re-reads
metadata, records and notes after flock before reading/truncating. Status lists
records without opening them and always shows the exact owner step, including
when the lock was chmodded, truncated, replaced or removed. Owner guidance
names both the lock and the separate record to remove after checking that no
run uses the login. Existence alone refuses, including an unsafe record object.
Later recovery cannot clear the signal. It cannot invent an original container
from a later recovery call: absent the original note, subsequent notes say
`unknown`. The explanatory note shape and reason vocabulary are unchanged.

The previous F2 sticky write is removed. Existing sticky locks remain refused
for compatibility; encountering one in recovery creates the independent record.
Ordinary 0600 successful recovery/reservation creates no refusal record.

## Incoming hand-offs and unit proof

Paths below are in `packages/codex-agents/tests/` unless stated otherwise.
All F2d marker tests are `test_golive_identity_markers.F2dTests`.

| Incoming ID | Implementation and proof |
| --- | --- |
| H-G4F2-1 | `test_f2d_pread_and_fchmod_and_note_failure`: settlement through real ContainerRuntime / `_settle_gone`, marker pread and fchmod unavailable, note write unavailable; separate visible refusal persists. |
| H-G4F2-2 | `test_f2d_ftruncate_and_note_failure`: read succeeds, truncate fails; original bytes remain, note also fails, refusal survives later recovery and normalization. |
| H-G4F2-3 | Deterministic nested recovery before the outer flock acquisition: `test_f2d_{second_recovery,reservation}_rechecks_refusal_after_flock`; `test_f2d_{recovery,reservation}_rechecks_{mode,note,legacy_flag}_after_flock`. Note-only cases remove the separate signal and normalize mode so note checks are independently exercised. Legacy-bit cases inject fstat metadata and do not require OS sticky retention. |
| H-G4F2-4 | `test_f2d_open_and_note_failure`, `test_f2d_fstat_and_note_failure`, `test_f2d_truncate_success_fsync_and_note_failure`. The last asserts the marker is already empty immediately after settlement, while failed truncate asserts original bytes. All also fail the note writer. |
| H-G4F2-5 | Every fault journey normalizes the same inode to 0600, then recovers again, verifies bytes, truncates in place and verifies refusal. Removing the lock alone still refuses; explicit record removal permits reservation. `test_learning_migration.LearningMigrationTests.test_login_refusal_survives_real_project_backup_and_rollback` exercises real `create_sanitized_backup`, `verify_sanitized_backup` (isolated restore integrity `ok`), migration backup/staging and rollback; record remains and normalized/empty lock still refuses. |

`test_f2d_later_recovery_never_invents_skipped_container` also checks unknown
attribution after the original note fails. All five fault journeys show a
plain read-only status step naming the separate record before any later retry.
No test relies on sticky being stored: fchmod fails throughout fault injection.

## Production caller chain

Relative to `packages/codex-agents/native-package/.codex/orchestration/`:
`codex_agents/container_recovery.py:346` calls runtime recovery after death proof
in `_settle_gone`; `container_runtime.py:2651` delegates to LoginStore.
`login_store.py:1009` defines recovery, `1062` refreshes inputs under flock,
`1083` persists skipped refusal before descriptor close; `793` defines
reservation, `831` revalidates after flock; `1334` checks records, `1349`
persists them, and `1575` supplies status steps.
`client_runtime.py:610` loads those steps into status; its health-attention
rendering includes them. The new fault tests enter the production settlement
path and read through `status_client`, with only unavailable services replaced.
No launcher, runner gate or container setting changes.

The backup/restore test calls the public production methods:
`learning_store.py:12249` documents `verify_sanitized_backup` as restoring to an
isolated verifier; streamed format 3 uses the restored SQLite copy itself
(`project_backup.py:1`). Project backups contain ledger partitions, not login
credentials or the machine's login-lock directory. Verification/restore and
migration rollback leave that directory untouched, as the test proves. This is
not a claim that a project backup is a full-machine credential-store backup.

## Supported-platform sticky behaviour

On macOS, sticky has directory deletion semantics and is ignored for regular
files ([sticky(7)](https://man.freebsd.org/cgi/man.cgi?query=sticky&sektion=7&manpath=macOS+27.0));
the local `/usr/share/man/man7/sticky.7` says the same. On Linux it has no
regular-file writer-lock enforcement: the documented restriction is on directory
entries ([inode(7)](https://man7.org/linux/man-pages/man7/inode.7.html)); chmod
accepts sticky as a mode bit, subject to filesystem restrictions
([chmod(2)](https://man7.org/linux/man-pages/man2/chmod.2.html)). Ignored OS semantics
do not establish that the metadata bit cannot be stored. Neither platform
turns a regular file's sticky bit into an OS writer lock; flock provides that.
F2d does not rely on sticky storage or semantics. It writes no sticky bit and
all new fault tests force fchmod to fail. The legacy-bit interleavings inject
metadata so they run even on a filesystem that discards the bit. These are
macOS sandbox runs, not an assertion of a completed Linux native run.

## Red -> green and validation

Red-test files (left uncommitted):
- `packages/codex-agents/tests/test_golive_identity_markers.py`
- `packages/codex-agents/tests/test_learning_migration.py`

Initial marker run before product edits: 36 tests / 8.364 s; five new visibility
errors, five new stale-check failures, and the known activation boot-identity
failure. Initial backup test red: no visible reconciliation step. A first
backup invocation had an incorrect test location and was corrected before the
actual red proof; it was not counted as product evidence.

Final regression bodies replayed against exact accepted-base login_store.py:
40 tests / 9.245 s, 9 failures + 6 errors. Fourteen of 15 new checks are red;
reservation/note coverage already passes the base. One failure is the base
activation boot identity. Product source was restored byte-exactly afterward.
Base source SHA-256: `d752b0df41cdf463fdde29d85f45c32fe095d8c0122cd0e51384b425bb359f87`.
Final/restored source SHA-256: `6204eb384c5a1baceb96194f8cf05fda74742a73d869b25f61df72d9cd43640b`.

Final focused wrapper run: 89 tests / 20.097 s, one failure (activation boot
identity None), zero errors. All 53 marker/backup checks selected there pass,
including all 15 additions, along with lifetime and review-catalogue checks;
`metadata_errors: []`. Full marker module is also included in the required run.

Required recovery/client/status list: 203 tests / 137.470 s, 19 failure reports
+ 28 errors. Sandbox denies collector sockets/process inspection; reports also
include six known DeathProof mount checks, missing boot identity and process
fixture startup. One catalogue failure in this early run was fixed by the
catalogue/rationale registration and verified by the final focused/root runs.
Record/backup/migration/status list: 448 tests / 87.252 s, 10 failures + 25 errors.
These include denied ps/socket operations and resulting CLI assertions, the
previously documented backup fixture cleanup assertion, and bounded activity
fixture observations. None is in a new F2d test. Native validation is pending;
these runs are not represented as fully green or as a paired base comparison.

Final root metadata + S1 launch metadata: 9 passed / 18.620 s.
Final required parallel_tests check of both touched modules: 65 tests / 8.7 s,
`metadata_errors: []`; migration module passes, marker module retains six
pre-existing component-subprocess audit errors in DeathProofTests. No policy
was relaxed. Catalogue regenerated twice byte-identically; SHA-256:
`0d065efd3b403502ff4e9633998c960c54e49d394501f07568e18ab6f6606878`.
Exactly 15 GL-ID-4 check registrations added. No new module or requirement ID,
so layer/stage/timing registrations remain unchanged.

Assertion re-pins: lock removal/replacement alone -> explicit `.refused` removal;
replacement status `[]` -> one step until reconciliation; replacement reservation
allowed -> LoginBusy until reconciliation. All original post-reconciliation
assertions remain. Full nine-test accounting is in `assertions.md`.
Ruff check . and git diff --check pass (rerun after documentation completion).

Both required native rerun requests were rejected by automatic approval review
with `approval request failed`; neither executed. No owner requirement decision
is needed; acceptance and activation still require the primary's native proof.

## F2d completion — dispatch reconciliation (18 December 2026)

Candidate base is `b8351ba652478298f17577b013e2fbccf4e6ab06`; the primary's
uncommitted dispatch/assertion edits were retained and completed. Product code
is unchanged. GL-ID-4 and this unit's REQUIREMENTS require explicit owner
reconciliation of every remaining refusal, including a matching note.

Cause: after the test replaces the unsafe lock, `complete_custody` calls
`recover_container` while `.refused` still exists. The post-flock refusal skips
that safe replacement; `_note_skipped` replaces the old inode's note with a note
for the replacement inode. `unattributed` makes its container `unknown` rather
than inventing attribution from the current recovery. Removing `.refused` alone
then encounters `_waits_for_owner` for that matching note, so custody stays
incomplete and the skip persists `.refused` again. This is the required refusal,
not a product defect. Birth matching cannot make the replacement differ from a
note just written for that replacement.

Assertion change (pre-approved D1849): replacement -> immediate True becomes
replacement -> False; record removal alone -> False; after checking no run uses
the login, explicit matching-note AND record removal -> original True. The test
also checks the replacement note's device/inode, `unknown` attribution and
recreated refusal record. All earlier refusals, untouched marker bytes and final
successful lease remain. Exact accounting is in `assertions.md`. No new test,
requirement, tag, module or catalogue registration is introduced.

Red evidence: the primary's intermediate test failed at its final custody
assertion in the required four-module wrapper run: 134 tests / 20.638 s,
8 failure reports, zero errors. After complete owner reconciliation, the same
wrapper list ran 134 tests / 20.632 s, 7 failure reports, zero errors:

- `tests.test_s26_container_dispatch`: 55 tests pass, including the previously
  red `DispatchTests.test_r1_unsafe_login_lock_never_turns_proven_gone_into_stop_failed`.
- `tests.test_golive_identity_markers`: 54 tests, six existing DeathProof mount
  inspection failure reports (four subtests and two test-level failures).
  All other marker tests, including all F2d additions, pass.
- `tests.test_lifetime_cap_guard`: 7 pass.
- `tests.test_golive_activation`: 18 tests, the existing boot-identity None failure.

Both runs used the control `tools/run-tests.sh` with the four modules above,
`~/Code/temp/g4f2d fix/113-f2d codex`. These are sandbox results;
the remaining seven failures are identical before/after the test alignment.
Automatic approval review rejected the requested outside-sandbox rerun with
`approval request failed`; it did not execute. Primary native proof remains
required under H-G4F2D-1, now also including `tests.test_s26_container_dispatch`.
Ruff check . and git diff --check pass. Changes stay uncommitted; runner OFF.
No test remains running. Raw evidence retained for owner cleanup:
`/private/tmp/claude-501/rt-g4f2d-67706` (red) and
`/private/tmp/claude-501/rt-g4f2d-69371` (completed alignment).

## Fix round 1 — persistence, serialization and read-only status

Scope: the four findings in authoritative `vresult.json` from
`040-g4-f2d-review-run-20261218-040654`; no unrelated production files.
Production changes are `login_store.py` and `container_recovery.py` only.

- H-G4F2-1/2/4: every record failure is collected, remaining locks are processed,
  and the independent explanatory note is attempted before custody is released.
  A truncate-success/marker-fsync failure followed by record ENOSPC restores the
  original marker bytes. Recovery also attempts the legacy mode signal and its
  sync as an independent fallback; correctness does not require sticky retention.
  A plain `ReconcilePersistenceError` names the refused locks at the end. It is
  distinct from note-only failure after a successfully synchronized record.
  `_settle_gone` retains the journal entry and backs off on persistence or other
  unconfirmed recovery errors. Ordinary durable skips and note-only failures
  retain their settlement behavior. Existing regular refusal records retry BOTH
  file and directory fsync; unsafe existing objects refuse without being followed.
- H-G4F2-3: recovery acquires marker flocks before metadata checks and holds every
  acquired descriptor through record and note publication. A no-follow private
  directory flock serializes even open-failure refusals with the final truncate
  and lease checks. Marker flocks precede that guard; no caller waits for a marker
  under it. Final record checks follow pread immediately before truncate/lease
  creation. Fresh reservation checks the captured note content AND file identity
  before unlinking; a newly published note, even with identical bytes, is retained.
- Status opens `login-locks` with O_DIRECTORY|O_NOFOLLOW, validates owner and exact
  0700 mode, lists its descriptor and stats relative names without following links.
  Note directories and note reads are also descriptor-relative. Linux statx for
  note matching accepts the pinned directory descriptor. Untrusted roots and
  traversal failures show “reconciliation state unavailable”, without foreign
  login deletion instructions. An absent empty store still reports no steps.
- The reused-inode post-removal snapshot is restored, the inode fixture also
  covers descriptor-relative stats, and safe reservation races require LoginBusy.
  The older unconditional-error-settlement expectation now checks held custody
  followed by the original successful retry journey. Exact old -> new accounting
  is in `assertions.md`; no assertion is dropped.

### Fix round 1 proof

Red-test files, left uncommitted for primary red/green commits:
`packages/codex-agents/tests/test_golive_identity_markers.py` and
`packages/codex-agents/tests/test_s26_container_dispatch.py`.

All 18 added tests are `test_golive_identity_markers.F2dFix1Tests`, GL-ID-4.
The first 11 were run before any product edit: 36 tests / 8.269 s, eight new
failures and three new errors, plus the existing activation failure. They cover
record ENOSPC after pread and after truncate/fsync, independent note/other-lock
attempts, retry sync, journal custody, flock publication, final checks, fresh
notes, linked/foreign roots and listing failure. The later identical-content
note test was red before its identity fix (42 tests / 8.042 s); arbitrary-error
custody was red before its settlement fix (43 tests / 8.079 s). Remaining
additions strengthen both-direction threaded open-failure races, directory-sync
retry, pinned traversal and foreign refusal objects.

Final parallel_tests result for the marker module: 72 tests / 3.261 s test time,
all 18 additions passed; `metadata_errors: []`. Six existing DeathProof component
subprocess-audit errors remain; no layer, stage or audit rule was relaxed.
Catalogue regenerated twice byte-identically, SHA-256
`d622ecca5c53680807e14a5c35b285ba061d8ab0c035440dcbb683e52b4311e8`;
exactly 18 GL-ID-4 checks added, no new module or requirement ID.
Root wrapper `test_generate_test_metadata` + `tests.test_s1_launch_metadata`:
9 passed / 19.339 s. The codex review-catalogue module also prints
`metadata_errors: []` in the required F2 wrapper run.

Required F2 run before the final assertion alignment: 220 tests / 151.382 s,
18 failure reports, zero errors. One report was the now-corrected unconditional
settlement expectation; the other 17 match sandbox socket/process, mount audit
and boot-identity restrictions. Earlier same-product-scope run: 202 tests /
150.609 s, those 17 reports. Alignment run: 109 tests / 38.482 s, only the known
activation boot-identity failure; all 55 dispatch tests, 18 additions, seven
lifetime guards and 11 review-catalogue tests pass. Final F2 rerun after assertion alignment: **220 tests / 151.799 s, 17 failure
reports, zero errors**, `metadata_errors: []`. All 18 additions and all 55
dispatch tests pass; every remaining report is in the same sandbox-restricted
client/container/activation journeys named above. This is not a green native
run and no paired exact-base comparison is claimed.

Final parallel_tests run includes BOTH touched test modules: 127 tests,
`metadata_errors: []`; 55 dispatch tests and all 18 additions pass. Marker
module test time is 4.092 s, with its six existing DeathProof component-audit
errors. Evidence: `/private/tmp/g4f2d-fix1-completed-metadata.log` and
`/private/tmp/pt8d8a1_hp`. No metadata rule was changed.

Final production SHA-256:
- `login_store.py`: `35763082facdeebcc498ad68d764f25b0620d69ae823896be7a996f536666625`
- `container_recovery.py`: `01c2186dd1655b6cd1cc6a32aebfe5c9b2fd1aedd12fe8817fbc0d00fe3271d3`

Final `ruff check .` and `git diff --check` pass. No test remains running.
Changes remain uncommitted for primary red/green commits; runner OFF.

Native F2 rerun was requested with the same control wrapper and rejected by
automatic approval review: `approval request failed`; it did not execute.
H-G4F2D-1 remains with primary/G4 sub-gate 4.6 before acceptance or activation,
including native socket/process tests, Linux behavior and metadata clearance.
No credentials, service operation, real engine, install, commit, push or merge.

Final required commands (control repository wrappers):

```text
tools/run-tests.sh ~/Code/temp/g4f2d fix/113-f2d codex tests.test_golive_identity_markers tests.test_golive_logins tests.test_container_recovery tests.test_s26_container_dispatch tests.test_learning_migration tests.test_dispatch_client_runtime tests.test_cli_open_client_runtime tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required
tools/run-tests.sh ~/Code/temp/g4f2d fix/113-f2d root test_generate_test_metadata tests.test_s1_launch_metadata
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_golive_identity_markers --module codex:tests.test_s26_container_dispatch
```

Raw synthetic evidence remains in `/private/tmp/g4f2d-fix1-*.log`, wrapper
`rt-g4f2d-*` directories, and `/private/tmp/pt72kh1jts` / `/private/tmp/pt8d8a1_hp` for owner cleanup.

## Outgoing hand-offs

H-G4F2D-1 — source: `docs/requirements/g4f2d/STATUS.md:106` (current native obligation).
Receiver: primary / G4 sub-gate 4.6, before acceptance or activation.
Proof class: native. Commit the named red tests then green changes from this
uncommitted worktree; run the frozen candidate's lists below, resolve/record the
existing component audit issues, and require metadata_errors empty. This native
obligation carries all incoming H-G4F2-1..5 beyond their completed unit proof.
Use control-repository wrappers (this product worktree has no tools/ directory):

```text
tools/run-tests.sh ~/Code/temp/g4f2d fix/113-f2d codex tests.test_golive_identity_markers tests.test_golive_logins tests.test_container_recovery tests.test_dispatch_client_runtime tests.test_cli_open_client_runtime tests.test_health_contention tests.test_health_hygiene tests.test_health_monitor tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required
tools/run-tests.sh ~/Code/temp/g4f2d fix/113-f2d codex tests.test_account_observation_backup tests.test_backup_installed_project tests.test_backup_reply_private tests.test_large_project_backups tests.test_owner_backup_streamed tests.test_owner_backup_streamed_b tests.test_learning_migration tests.test_learning_migration_p2 tests.test_learning_migration_p3 tests.test_learning_migration_p4 tests.test_golive_migration tests.test_learning_source_image tests.test_learning_source_image_legacy tests.test_learning_source_transfer tests.test_refusal_steps tests.test_learning_store tests.test_learning_cli_upgrade_paths tests.test_learning_qa_upgrade tests.test_s20_logins tests.test_golive_identity tests.test_golive_git_admission tests.test_golive_helpers tests.test_cli_status_client_boundary tests.test_status_write_frequency tests.test_lifetime_cap_guard tests.test_golive_activation
tools/run-tests.sh ~/Code/temp/g4f2d fix/113-f2d root test_generate_test_metadata tests.test_s1_launch_metadata
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_golive_identity_markers --module codex:tests.test_learning_migration
```

Raw evidence is retained privately for owner cleanup: `/private/tmp/g4f2d-*.log`,
restoration JSON and source copy, catalogue copy, wrapper rt-g4f2d directories,
and parallel-tests directory `/private/tmp/ptpxr9vd_j`. No test run remains active.
