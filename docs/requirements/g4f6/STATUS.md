# G4 F6 status — Fix round 1

2026-12-17, fix/113-f6, base 494f08570 (original red 3fb24a489).
Fixes address the HIGH and two MED findings in review run
040-g4-f6-review-run-20261217-221743; vresult.json is authoritative.
Changes are uncommitted as required for the Codex sandbox. Runner remains OFF.
No installed account/project service, live checkout, prohibited lane, or billing-release
implementation was changed.

## Implementation

- G4F6-OWNER: Runner.run's successful acquire_lock records the actual locked fd
  and its `(st_dev, st_ino)` in `_RunnerLockEvidence`. Verification compares that
  evidence with fstat(fd) and the current runner.lock stat under `_check_mutex`.
  There is no verification open or flock, so no competing holder can supply proof
  and verification cannot temporarily take an unlocked lock.
- A retained identity alone cannot detect raw external LOCK_UN. Darwin therefore
  registers a vnode NOTE_FUNLOCK/REVOKE observer before publishing the fd; observed
  loss is latched. Linux checks FLOCK WRITE evidence for that exact open file
  description in `/proc/self/fdinfo/<fd>`. Observation failure refuses authority.
  Real kernel tests here exercise Darwin; Linux execution remains for CI/native Linux.
- Verification and provider resolution/construction share the reentrant check
  mutex. Shutdown now clears the run/store scope inside the same mutex in the
  authority-release path, which also disposes the observer and closes the fd.
  The constructor's scoped check remains before Adapter.__init__.
- Every contained pending writer, including a newly constructed one, is checked
  after the factory and before reservation. This check and reservation share the
  mutex. begin_session's contained reservation also keeps its check and reservation
  under that mutex. Local `pol` is `self.policy`; no policy behavior changed.
- G4F6-RELEASE is preserved: the unchanged concurrent production runner.main
  release-custody test refuses while a real registered Runner.run holds runner.lock,
  retains the record, and removes it successfully after shutdown.

## Red -> green proof

Red-test file: `packages/codex-agents/tests/test_g4f6_owner.py`.
The FINAL test source was run against the exact runner.py from 494f08570 via
`git show`, then the fixed source was restored. No commits or resets were used.
Final red: 14 tests, 10 failures, 0 errors, 8.132 seconds. Final green: all 14 pass
in both the named wrapper and scheduler runs below. Every new test is listed here:

| New test (OwnerConstructionTests) | Actual failure on 494f08570 | Fixed result |
| --- | --- | --- |
| test_released_descriptor_with_competing_holder_refuses_in_run | OSError not raised; another holder supplies probe success | pass |
| test_external_unlock_refuses_without_reacquiring_or_probing | verification calls flock once on the unlocked inode | pass |
| test_real_run_constructs_codex_begin_branch_without_lock_probe | three verification flocks | pass |
| test_real_run_constructs_claude_begin_branch_without_lock_probe | three verification flocks | pass |
| test_replaced_inode_refuses_through_real_run | valid pre-replacement verification probes the inode | pass |
| test_wrong_thread_refuses_both_begin_session_factories | legitimate run-thread construction still probes three times | pass |
| test_legacy_rejection_with_all_other_authority_intact | legitimate verification/construction probes four times | pass |
| test_direct_constructor_in_run_initializes_no_adapter_state | legitimate scoped construction probes three times | pass |
| test_shutdown_cannot_clear_owner_during_factory | shutdown clears owner scope before acquiring the mutex | pass |
| test_new_writer_rechecks_after_factory_before_successor_reservation | reserve_runner_writer called once after external unlock | pass |

The replacement, wrong-thread, isolated legacy, and pre-initialization refusal
predicates already passed on 494f08570. Those tests also require the legitimate
owner path to be probe-free, which is their red failure; this table does not claim
the already-correct predicates were broken. Direct construction checks both that
Adapter.__init__ was never called and that the new object's vars remain empty.
The writer regression reaches run's real selection -> writer -> lifetime.start
path and asserts that neither reservation nor capacity is taken after lost authority.
Both provider branches perform real ContainedTransport initialization and sealed
fake-engine starts with unmocked owner and constructor checks.

All ten new tests enter Runner.run and leave Runner.loop intact. `run_once`
wraps the real load_state and begin_session, then requests a stop after the first
attempt and disables failed-start retries. Mutations are injected after real state
loading. This bounds execution without replacing the loop or authorization.
The pre-existing unlocked-descriptor and release tests retain their loop seams.

## Existing fixture authorization overrides (complete F6 inventory)

These are component-test boundaries, not evidence of authorized production
construction. No new owner/constructor bypass was added in this fix. Their
assertions remain supported by the unmocked F6 integration cases above.

| Fixture override | Why its limited claim remains sound |
| --- | --- |
| test_golive_routing.RunnerScrubberIntegrationTests.setUp: `_require_contained_construction` patched | Low-level transport/scrubber fixtures construct adapters directly over fake engines. F6 setUp restores the saved real function. |
| test_golive_routing.RunnerScrubberIntegrationTests.production_runner, only owner_scope=False: instance `_require_contained_owner` mocked | Direct begin_session/scrubber component tests do not enter a registered run. registered_runner explicitly uses owner_scope=True, including every new F6 case. |
| test_golive_routing.RoutingTests.setUp: `_require_contained_construction` patched | Writer-selection/lock component tests deliberately create adapters before a runner exists; they make no owner-run authorization claim. |
| test_golive_routing.RoutingTests.lifetime_runner: instance `_require_contained_owner` mocked | Partial `Runner.__new__` fixture isolates writer/capacity ordering. Fully initialized production runners always have the real RLock; the existing nullcontext compatibility for partial fixtures grants no authority without these test mocks. |
| test_golive_transport.TransportTests.setUp: `_require_contained_construction` patched | Exercises bounded event I/O and pipe behavior on direct component instances, not factory authorization. |
| test_golive_transport.TransportTests.runner_for: instance `_require_contained_owner` mocked | Isolates rotation of already-created fake-engine adapters; the real-run F6 tests cover construction authority. |
| test_golive_accounting.AccountingTests.setUp: `_require_contained_construction` patched | Direct synthetic contained transports isolate accounting and synchronized poll/pump behavior. Its nested S32 fixture also uses the owner-check override below. |
| test_s32_runner.RunnerTests.runner: instance `_require_contained_owner` mocked | Native/fake adapter unit contracts have no admitted owner run; construction authority is separately enforced and tested by F6. |
| test_s32_runner.test_third_installed_adapter_needs_no_runner_branch: instance `_require_contained_owner` mocked | Synthetic third-provider registry test proves provider extensibility with a Mock transport, not permission to launch a contained child. |
| test_s32_runner_lifetime.RunnerLifetimeTests.setUp: class `_require_contained_owner` patched | Authenticated lifetime-service/fake-client scenarios isolate rollover and delivery with legacy fixture layouts. They supply lifetime evidence, not F6 owner-store evidence. |
| test_a4t_custody.RUNNER_CODE: child runner `_require_contained_owner = lambda: None` | Native toy-client crash/custody fixtures intentionally reach process handling outside registered owner-store construction. No contained production authorization is asserted. |

Other relevant seams are explicit: inherited production_runner uses a fake
`_gate`, disables weighted/launch usage refusal, bypasses selection validation,
and fake-launcher fixtures clear ACTIVATION_BLOCKERS and supply synthetic admitted
journal/login evidence. These permit disposable fake-engine dispatch only; they
do not authorize a real runner or model. ProcGroup is a synthetic attachment.
The F6 positive tests substitute provider factories/catalogue entries solely to
route to the REAL ContainedTransport constructor over that fake engine; the owner
checks, run thread, registered store, runner lock, writer locks and constructor
scope remain real. The legacy test temporarily relocates the same store and locked
inode to `.orch`, updates that real store object's root and the project predicate,
and restores them; it never clears run scope or releases the lock. This isolates
legacy rejection from the other authority predicates. The shutdown race patches
`_shutdown_sessions` only to isolate the authority transition from session cleanup;
shutdown's real release path and construction mutex remain active. Its event is
set upon entering that release path, so the baseline race is deterministic.

## Assertions changed

Exactly one pre-existing assertion changed; see `assertions.md`:
`test_registered_runner_busy_before_capacity_releases_project_lock` changes
`owner.assert_called_once()` -> exact `[mock.call(), mock.call()]` equality.
The accepted post-factory recheck requires both calls. No assertion was removed
or weakened. All newly added assertions are in the red-test file named above.

## Validation

- Final named owner + routing run: **82 passed**, 39.667 seconds. The 14 owner
  cases include all ten red -> green tests and unchanged G4F6-RELEASE coverage.
- Owner/routing scheduler: **82 passed**, worker times 10.712 and 33.822 seconds;
  `metadata_errors: []`. Record: `/private/tmp/g4f6-fix1-final-metadata.json.run.json`.
- Named owner/routing/lifetime_cap_guard/golive_activation run: **107 tests**,
  30.719 seconds, **106 passed**; only the pre-existing sandbox-unavailable boot
  identity assertion in OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing failed.
- Root test_generate_test_metadata + test_s1_launch_metadata: **9 passed**,
  33.420 seconds, `metadata_errors: []`. review_verdict_required passed in the
  completed full-list lane. Ruff 0.16.3 and git diff --check passed.
- Final catalogue generation twice was byte-identical, SHA256
  `58ad6d27a0eed49f9e4ff3559db7b7ff6b265cf6c591fbb55a9e8f4d9fc6d378`.
- The complete required 17-module command below WAS RUN through tools/run-tests.sh.
  The audit lane hit its 900-second hard limit without a test summary. Other lanes
  completed **356 tests**, with **31 failures**, no errors; maximum completed lane
  time 863.583 seconds. One was the now-corrected one-check assertion. Others were
  in process/custody/lifetime/boot-identity scenarios under unavailable sandbox
  process inspection. This is not a green native result. Raw logs are retained at
  `/private/tmp/g4f6-fix1-f6-sandbox.log` and
  `/private/tmp/claude-501/rt-g4f6-29019/` for native diagnosis/fixture cleanup.
- Native execution and a subsequent read-only native process inspection were
  requested and rejected with `approval request failed`.
  No approval bypass was attempted. All wrapper/scheduler runs have ended;
  native inspection of possible descendants after the audit timeout is still
  part of H-G4F6-NATIVE-1. No full/heavy run was started in this fix round.

Final red log: `/private/tmp/g4f6-fix1-final-red2.log`.
Final named green log: `/private/tmp/g4f6-fix1-owner-routing-green.log`.
For the primary's red commit, stage the red-test file and regenerated catalogue
against 494f08570. Put runner.py, the existing routing assertion update and these
documents in green. No git commit was run by this builder.

## Outgoing hand-offs

- H-G4F6-NATIVE-1 — source: BUILDER-RULES-0.4.0.md native-run rule and this
  Validation section. Proof: native. Receiver: primary, G4 sub-gate 4.8 acceptance.
  Run the entire list below on the final uncommitted candidate/primary commits,
  require green including process/boot identity, and inspect retained process
  evidence/cleanup after the sandbox audit timeout. Include Linux owner-module
  execution in CI/native Linux for the descriptor fdinfo observer.
- H-G4F6-LIVE-1 — source: docs/requirements/s26/U21-CHECKLIST.md:27 (H-N19).
  Proof: live. Receiver: U21 entry re-check before activation. Confirm construction
  and release behavior on the installed owner-store runner; this unit supplies
  disposable-thread/OS-lock and fake-engine evidence. Runner remains OFF.

Required native affected command (control checkout's wrapper):

```text
tools/run-tests.sh ~/Code/temp/g4f6 fix/113-f6 codex tests.test_g4f6_owner tests.test_golive_routing tests.test_golive_transport tests.test_golive_scope tests.test_golive_scope_process tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_s32_runner tests.test_s32_runner_lifetime tests.test_audit_a4r_runner tests.test_a4t_custody tests.test_golive_usage_acceptance tests.test_golive_accounting tests.test_runner_check_authority tests.test_golive_helpers tests.test_golive_spawn_guard tests.test_review_verdict_required
```
