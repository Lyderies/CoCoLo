# F2d — GL-ID-4 activation blocker correction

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

## Outgoing hand-offs

H-G4F2D-1 — source: `docs/requirements/g4f2d/STATUS.md:120` (validation).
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
