# F2e fix round 2 status — 2026-12-18 (LAST; tests/docs only)

Base `49af22fd4`, branch `fix/114-f2e`. Requirement updated first, reached-fault
assertions shown red before fixing the test harness. No production changes,
commits, installs, service actions, credentials/sign-ins/container access, raw
logs or evidence files added. Runner OFF, containers OFF; synthetic fixtures
only; COCOLO_SKIP_REAL_PODMAN=1 for every run. Only the existing F2e test module
and this unit's REQUIREMENTS.md, STATUS.md, assertions.md changed.

Incoming IDs: GL-ID-4 / F2e-1, F2e-2, F2e-3, F2e-4; H-G4F2D-1; D1896,
D1849; confirmation HIGH coverage finding reviews/040-g4-f2e-confirm-run-*
(no additional finding ID supplied). F2e-2/F2e-3 product/tests and DeathProof
pins unchanged. H-G4F2D-1 remains OPEN for primary/native proof at G4 4.6,
including the frozen candidate's F2d socket/process, metadata and Linux lists.
Fresh independent confirmation is still required; unit proof grants no activation.

Red-test file: `packages/codex-agents/tests/test_g4_f2e_recovery_intent.py`.
Added exact reached-operation assertions to the incoming harness first: unlink
control, replacement-create and replacement-fsync all RED because their injected
call lists were empty. Red wrapper: 33 tests / 8.698 s; those three failures
plus the previously recorded activation boot-identity None failure. These are
coverage/harness reds against `49af22fd4`, not new product regression claims.

F2e-1/F2e-4 now GREEN in all eight RecoveryIntentTests (nine phase journeys,
including separate initial-directory and successor-file fsync subtests):

- Successor fsync failure is actually reached; original durable intent remains.
- Unlink failure is actually reached exactly once, AFTER real successor file
  AND directory fsync; original intent and successor remain.
- Post-unlink directory fsync fails, restoration create is actually reached and
  fails; the already durable successor remains, with no replacement intent.
- Post-unlink directory fsync and restoration file fsync both actually fail;
  restoration create occurs exactly once and no restoration sync succeeds.
- Directory-open/pre-unlink-directory-fsync controls also count their faults;
  post-unlink-only control asserts successful restoration file + directory fsync.

Every completion phase combines exactly counted fallback record failure,
exactly one inspected note failure and sticky-fchmod failure. Markers start
empty and remain empty; journal settlement stays held while faults are active.
Read-only status and private mode/payload checks preserve every surviving
custody record; fresh-store reserve raises LoginBusy. With faults removed, a
NEW production ContainerRecovery -> ContainerRuntime -> LoginStore recovery
retains permanent refusal, settles fenced and still denies reserve.

Old -> new assertions: blanket _persist_refusal error -> real successor
publication within completion, fallback publication error afterward; unreachable
faults -> exact call/order checks. Unconditional zero intent unlinks -> zero
before successor durability, exactly one AFTER real successor file + directory
fsync for later phases. Unconditional intent existence -> phase-specific durable
custody plus explicit restoration existence/mode/payload checks. Full per-test
accounting is in assertions.md. No requirement weakened; no renamed/new module,
decorator, registry ID, catalogue entry, AST pin or generated file changed.

Checks (control wrapper path as in historical command section below):

- Final codex F2e + mandatory lifetime/activation wrapper: 33 tests / 8.626 s;
  F2e 8/8 and lifetime 7/7 pass; only activation
  test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing fails
  at test_golive_activation.py:747, custody boot unexpectedly None. Same failure
  occurred in the red run and is recorded in fix1; no new exact-base run claimed.
- Root test_generate_test_metadata + tests.test_s1_launch_metadata: 9 passed /
  19.795 s, metadata_errors empty.
- Codex tests.test_review_verdict_required + mandatory lifetime/activation:
  36 tests / 19.660 s; review catalogue 11/11 and lifetime 7/7 pass,
  metadata_errors empty; same single activation failure.
- parallel_tests --module codex:tests.test_g4_f2e_recovery_intent: eight pass,
  metadata_errors and requirement_failures empty; final worker elapsed 0.6 s,
  summed worker time 0.597 s.
- Ruff check . and git diff --check pass. No rule, stage, layer or audit relaxed.
  All test runs have completed; nothing remains running.

Wrapper scratch retained for owner cleanup: /private/tmp/claude-501/
rt-g4f2e-{80437,81280,81648,81841,82518}. Previous parallel run record:
$TMPDIR/cocolo-test-record-yh1358u7 (0.721 s worker elapsed, 0.671 s summed
worker time; all eight passed, metadata_errors empty).

The historical fix1 coverage claims and README.md checklist below this revision
are superseded by this phase-reach correction; their passing tests did NOT
prove the named restoration/unlink phases. No new product fix is claimed.

## Historical status from fix round 1 (superseded phase-coverage claims)

# F2e fix round 1 status — 2026-12-18

Starting revision `382eb488f`, branch fix/114-f2e. Requirements updated first,
then two additive tests shown red on that revision, then product fixes. Runner
OFF, containers OFF, synthetic fixtures only, COCOLO_SKIP_REAL_PODMAN=1 on every
run. Changes remain uncommitted; no real credentials/sign-ins/containers read,
no service operation, install, commit or raw evidence added to the repository.

GL-ID-4 / F2e-1 and F2e-4: `_finish_recovery_intent` now synchronizes a `.refused`
successor before unlinking the intent. Failed successor publication leaves the
original durable intent. Failed post-unlink synchronization keeps that durable
successor even when recreation or replacement fsync fails. For clean completion
only, the successor created by this call is unlinked as the final operation,
after directory synchronization and close. Its deletion need not survive a
crash: resurrection conservatively refuses. Pre-existing permanent refusals
remain. Guard, flock, successful recovery and descriptor budgets are preserved;
no schema, reason, limit or process site changed.

Red-test file: `packages/codex-agents/tests/test_g4_f2e_recovery_intent.py`.
New proofs (both red on `382eb488f` -> green):

- `test_replacement_intent_create_failure_retains_durable_refusal`: missing
  independent intent on base.
- `test_persistent_replacement_fsync_failure_retains_durable_refusal`: base
  unlinks its last durable intent; replacement existence is insufficient.

Both start with an empty marker, combine record + note + fchmod failure with
post-unlink/replacement failure, check read-only status and fresh-store
LoginBusy, then enter a NEW real ContainerRecovery/runtime/store and prove
permanent refusal, journal settlement, unchanged empty marker and LoginBusy.
With publication failing, the original durable intent must never be unlinked.
The initial F2e work had **five red tests and one base-green unlink control**;
this round adds two reds. All eight RecoveryIntentTests now pass.

Checks for this round:

- Initial red wrapper: 33 tests / 8.886 s, two new reds and the existing
  activation boot-identity None failure.
- Exact-base comparison: temporarily restored only login_store.py from HEAD
  `382eb488f`, retained additive tests, ran both requested modules plus mandatory
  lifetime/activation guards, then restored green source in `finally`.
  110 tests / 8.802 s: two new reds, six DeathProof mount-inspection failure
  reports (two methods), one activation failure. All seven remaining failure
  reports therefore reproduce on the exact starting product.
- Final eight-module codex wrapper, using the historical command below:
  166 tests / 23.677 s, seven baseline failure reports, zero errors,
  metadata_errors empty. All eight F2e tests, login/identity tests, lifetime
  guards, inventory and review catalogue pass.
- Root metadata wrapper, command below: 9 passed / 19.596 s;
  metadata_errors empty.
- parallel_tests, both requested modules, command below: 85 tests, 3.837 s
  worker elapsed, 4.397 s summed worker time, metadata_errors empty. All eight
  F2e tests pass; six existing DeathProof component subprocess-audit errors
  remain. No stage, layer, assertion or audit rule was relaxed.
- Catalogue regenerated twice byte-identically; SHA-256
  `f4c1a2e83df924a423fa47e6677f06459a85db157ee6f02866caf42bc24ecb19`.
  Only two own GL-ID-4 check entries added; no new requirement ID or module.
- Ruff check . and git diff --check pass. No test remains running.

Incoming IDs: H-G4F2D-1, GL-ID-4 / F2e-1..4, authorities D1896/D1849;
verifier HIGH in reviews/040-g4-f2e-review-run-* has no separate supplied ID.
H-G4F2D-1 remains OPEN for primary / G4 4.6 native socket/process,
backup/restore, Linux and DeathProof proof plus component-audit disposition,
empty metadata_errors and fresh review. Unit proof does not authorize activation.
F2e-2/F2e-3 assertions are unchanged; D1849 pin accounting is in assertions.md.
README.md here supplies corrected checklist wording; the control worktree's
old review packet was read only and is for the primary to refresh.

Wrapper scratch retained for owner cleanup:
`/private/tmp/claude-501/rt-g4f2e-{7097,7543,8079,8515,9468,10153,10673}`;
parallel scratch `/private/tmp/ptrcszbo78`, run record
`$TMPDIR/cocolo-test-record-q8keug9b`.

## Historical implementation report before fix round 1

The following describes the initial F2e build. Its restoration-only durability
claim is superseded by the durable-successor implementation above.

Implemented on fix/114-f2e, base batch/0.8.114 `5f96502b8`.
Requirements preceded tests and product changes. Runner OFF, containers OFF,
fakes only, COCOLO_SKIP_REAL_PODMAN=1 on every run. Changes are uncommitted;
no git commit, install, push, service operation or real credential access.

## Product and red -> green proof

Red-test file for primary's red/green commits:
`packages/codex-agents/tests/test_g4_f2e_recovery_intent.py`.
The initial wrapper ran 31 tests / 9.114 s before product edits: five new
failures all showed the missing independent intent, plus the existing
activation boot-identity failure. The unlink-failure control already passed
on the base and is not claimed as red evidence.

All six new RecoveryIntentTests pass after the product changes:

| Requirement | Deterministic proof (test suffix) |
| --- | --- |
| F2e-1 / GL-ID-4 | `test_completion_directory_sync_failure_retains_intent`, `test_completion_directory_open_failure_retains_intent`, `test_post_unlink_sync_failure_restores_intent`: red -> green with permanent record, explanatory note and fchmod all failing. |
| F2e-2 / GL-ID-4 | `test_open_and_record_and_note_failure_retain_intent`, `test_operational_flock_and_record_and_note_failure_retain_intent`: red -> green with combined publication failure. |
| F2e-3 / GL-ID-4 / D1849 | DeathProof note pin now filters nonempty skipped mapping at args[3], retains assert_not_called, and wraps the real note writer with exactly-one-write and payload assertions. Sandbox launch inspection blocks reaching this assertion; native proof remains open. |
| F2e-4 / GL-ID-4 | All five red journeys above plus `test_intent_removal_failure_retains_intent` (base-green control). Each enters ContainerRecovery, checks no journal settlement, read-only status, fresh-store LoginBusy and a NEW recovery's durable refusal and settlement without clearing the marker. |

Production caller chain, relative to native-package/.codex/orchestration:
`codex_agents/container_recovery.py:346` ->
`codex_agents/container_runtime.py:2675` -> LoginStore.recover_container.
`login_store.py:1086` synchronizes intent for open/operational flock failure;
`login_store.py:1495` opens and fsyncs the directory before unlink, then syncs
removal. A failed post-unlink sync recreates/synchronizes the intent and raises;
if replacement synchronization also fails, its existence refuses reuse and
journal custody remains held. Initial directory open/sync and unlink failure
leave the original synchronized intent untouched. Existing contended-flock,
multi-marker, publication-serialization and descriptor-budget tests pass.
No record schema, reason vocabulary, lifetime limit or process site changed.

## Completed checks

- Focused green wrapper: 31 tests / 8.945 s; all six additions and seven
  lifetime guards pass, only the existing activation boot identity None fails.
- Final required codex wrapper: 164 tests / 26.077 s, seven failure reports,
  zero errors, metadata_errors empty. All F2e, login, identity, lifetime,
  inventory and review-catalogue checks pass. Remaining reports: six DeathProof
  mount-inspection reports (two tests, including subtests) plus activation boot
  identity None. The targeted base run reproduced that test's five launch
  reports before the pin (26 tests / 8.878 s including mandatory guards).
  No exact-base comparison is claimed for the entire required suite.
- Root test_generate_test_metadata + tests.test_s1_launch_metadata:
  9 passed / 20.856 s, metadata_errors empty.
- parallel_tests, both touched test modules: 83 tests, 4.0 s reported worker
  elapsed (4.646 s summed worker time), metadata_errors empty. Six additions
  pass without audit violations; six existing DeathProof component subprocess
  audit errors remain. No audit/layer/stage/budget rule was relaxed.
- Catalogue generated twice byte-identically; SHA-256
  `a13559c287774148f505960a2aa30b0083f4c196bf14f8029ad9cee6f4a9bd76`.
  Only six new GL-ID-4 checks; no new registered requirement ID.
- Ruff check . and git diff --check pass. No test remains running.

Commands (control wrapper; worktree has no tools directory):

```text
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f2e fix/114-f2e codex tests.test_g4_f2e_recovery_intent tests.test_golive_identity_markers tests.test_golive_logins tests.test_golive_identity tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_review_verdict_required
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f2e fix/114-f2e root test_generate_test_metadata tests.test_s1_launch_metadata
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_g4_f2e_recovery_intent --module codex:tests.test_golive_identity_markers
```

Wrapper scratch directories retained for owner cleanup under
`/private/tmp/claude-501/`: rt-g4f2e-7153 (red), -7311 (base DeathProof),
-7939 (focused green), -8854 (before inventory pin), -8946 (root), -9985
(final required). Parallel scratch: `/private/tmp/ptvhgt1_3y`; generated
catalogue copy: `/private/tmp/g4f2e-catalogue.json`. No raw logs/evidence files
were written or committed to the repository.

## Incoming hand-offs

H-G4F2D-1 (D1896; source docs/requirements/g4f2d/STATUS.md, Outgoing hand-offs):
received; unit product corrections have the five red -> green proofs above.
The production-caller obligation is exercised through ContainerRecovery's
real runtime and store. H-G4F2D-1 remains OPEN for primary / G4 sub-gate 4.6:
run the frozen candidate's F2d native socket/process, backup/restore and Linux
lists in docs/requirements/g4f2d/STATUS.md, plus the F2e commands above, obtain
native green DeathProof (one actual write), resolve/record the component-audit
issue, and require metadata_errors empty before activation. Commit the named
red-test file before the green product/pin changes. No owner requirement
decision is needed; this sandbox result does not authorize activation.

Automatic approval review rejected the fake-only targeted native rerun
(DeathProof test plus lifetime/activation guards) with `approval request failed`;
it never executed. Native proof is therefore explicitly retained, not claimed.
