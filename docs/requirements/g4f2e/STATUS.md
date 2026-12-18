# F2e status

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
