# G4 F6d status

## Fix round 2 — 2026-12-18

Base: fix/113-f6d at 18bbafd73. Runner OFF. This round's changes are
uncommitted; no git commit was run. Earlier sections below are historical.
Scope: ONLY the startup drain/acknowledgement race, deterministic flock proof,
and lost forced reconciliation in the latest confirmation verdict:
040-g4-f6d-confirm-run-20261218-073841/vresult.json (control checkout).

- H-G4F6-2: `drain_inbox` and `flush_acks` now hold the retirement mutex.
  `_runner_write` observes current descriptor/inode/OS-lock ownership before
  effects, including startup sync/question writers; each acknowledgement also
  reobserves ownership immediately before `core.ack`. Serialized shutdown
  writers can observe the lock without requiring the run thread. On observed
  loss, cleanup fences subsequent writes while continuing resource retirement.
  Retired drains cannot process commands, clear dirty or publish acknowledgements.
  `save_state` returns True only after its durable atomic write; a skipped save
  returns None, keeps dirty set and stops the drain before acknowledgement.
- Four existing flock tests now observe TWO actual failed LOCK_NB acquisitions
  against a separately held OS lock. They freeze monotonic time at 100 (deadline
  101), block the second failure until shutdown intent is observed, and require
  shutdown completion while the external holder still owns the lock. A separate
  fake-clock test advances 100 -> 100.5 -> 101 with cancellation always false,
  requiring three failed acquisitions before deadline expiry. Immediate
  abandonment fails all four cancellation tests (4.755 s); ignoring cancellation
  and relying only on expiry also fails all four (3.524 s). These temporary
  product mutations were restored before final validation.
- Forced goal decision reconciliation remains pending after a failed pass and
  clears only on success. The test consumes a real goal trigger, times out at
  the record-lock boundary with unchanged decision signature, then reconciles
  on the next ordinary step at the same clock value, without a second iteration
  or minute tick. A third pass verifies that successful reconciliation clears
  the pending force.

Red-test file: packages/codex-agents/tests/test_g4f6_owner.py.
Exact-base product wrapper: 49 tests, 4 failures / 0 errors in 13.812 s,
BEFORE product edits. These four new OwnerConstructionTests regressions are
red -> green under existing H-G4F6-2 (no new requirement/module/stage/layer):

- test_startup_retry_drain_after_shutdown_keeps_dirty_and_never_acks
- test_external_unlock_before_ack_preserves_pending_and_staging
- test_skipped_staging_save_does_not_clear_dirty_or_ack
- test_forced_decisions_timeout_retries_without_new_trigger_or_tick

The fifth new test,
test_record_lock_deadline_requires_failed_acquisition_and_retry, passes on
base and candidate: it strengthens proof for the already-correct bounded lock
implementation. Existing flock assertion changes are mapped old -> new in
assertions.md; no existing run-return or routing-count pin changed this round.
Primary red-commit guidance: take the four regressions above against base
product; the fifth test and four strengthened tests validate existing lock
behavior. Keep the durable-save receipt and writer fencing with green product.

Validation (all runs ENDED; no wrapper or scheduler remains in flight):

- Focused owner + routing + S36e goal-runner wrapper: 167 tests pass, longest
  lane 25.230 s (owner 49/49, 16.020 s; routing 68/68; goal-runner 50/50).
  /private/tmp/g4f6d-fix2-green3.log.
- Owner scheduler: 49 pass, 14.9 s, metadata_errors: [], failed_units: [].
  /private/tmp/g4f6d-fix2-metadata.log; logs /private/tmp/pti5rtxmzr/.
- Root test_generate_test_metadata + tests.test_s1_launch_metadata: 9 pass,
  18.011 s, metadata_errors: []; /private/tmp/g4f6d-fix2-root.log.
- Catalogue regenerated twice byte-identically; SHA256
  3029e49189a7bb5f9d1f2a1f21be1eb94f17d1c280061a0632741cf1299e2f09.
  Five checks added under existing H-G4F6-2. Repository Ruff 0.16.3 and
  git diff --check pass.
- Required 17-module wrapper (exact module list retained in the native command
  below, including test_audit_a4r_runner and test_s32_runner_lifetime):
  391 completed tests, 30 failures / 0 errors, longest completed lane 857.617 s.
  Audit lane 1 hit the 900 s cap without a summary; this is NOT a full green
  run. Completed failures are 21 custody, 8 authority/lifetime/runner/scope,
  and the activation boot-identity check. All owner tests pass in that run.
  /private/tmp/g4f6d-fix2-f6-sandbox.log and
  /private/tmp/claude-501/rt-g4f6d-95063/.

The requested native 17-module invocation was rejected BEFORE execution by
automatic approval review: `approval request failed`. Sandbox `ps` was denied;
its native read-only retry was also rejected with `approval request failed`.
No descendant cleanup is claimed and no unverified PID was killed. Raw red,
mutation and validation logs stay in /private/tmp, never in the repository:
g4f6d-fix2-red.log, g4f6d-fix2-mutant-abandon.log,
g4f6d-fix2-mutant-deadline-only.log, and the validation paths above.

H-G4F6D-NATIVE-1 remains OPEN for the primary's acceptance stage and now covers
this Fix round 2 candidate: inspect current process identities and clean any
disposable test descendants, then run all 17 named modules natively. Its source
is this validation paragraph and the existing Outgoing hand-offs entry below;
proof class native, receiver primary before acceptance. Linux fdinfo and
installed/live owner-store proof remain separate retained obligations.

## Fix round 1 — 2026-12-18

Base: fix/113-f6d at 637847bbd. Runner OFF; changes left uncommitted.
Product fixes and focused validation complete; native acceptance remains open.
Scope: the three HIGH findings in the fix brief and latest independent verdict
040-g4-f6d-review-run-20261218-044626/vresult.json.

- Startup: `_startup_write` holds `_check_mutex` and checks current owner
  authority before `_close_orphan_launches` or `_keep_unreadable_custody`
  can perform persistent effects. Retirement uses that same mutex, so shutdown
  cannot release runner.lock while either admitted startup writer is writing.
  A delayed writer resumed after shutdown raises controlled authority loss.
- Record locks: all four identified blocking flock sites use LOCK_NB retries,
  a one-second monotonic deadline, 10 ms retry sleeps and shutdown/stop checks
  before acquisition and again after success. Inbox contention leaves the
  prefix intact; goal contention aborts the pass for its existing retry path.
- Global lock order: **Runner._check_mutex -> ContainedTransport._lock**.
  Real contained construction supplies the owner mutex to the transport. Every
  transport critical section acquires it before the transport mutex, including
  pump, send, poll, usage recording and close. Gate callbacks re-enter the same
  owner RLock; no path holding only the transport lock may acquire the owner
  mutex. Custody publication retains its separate mutex and the prior journal
  fence; this change does not add a journal-to-owner edge.

Red-test file: packages/codex-agents/tests/test_g4f6_owner.py. Before product
edits, the wrapper ran 44 tests on exact base product: 6 failures / 1 error in
19.052 s. All seven new regressions failed: two startup tests pause at the real
run call boundary until real shutdown releases runner.lock; four tests retain
each target flock in another process while shutdown must finish (final bound
750 ms, below the one-second contention deadline, proving cancellation); the pump/poll
test forces the owner/transport lock cycle, with a timed transport-lock probe
so the red test terminates. New tests retain existing requirement IDs.

Regression identities, all in `OwnerConstructionTests` of the red-test file:

| Finding | Requirement | Test |
| --- | --- | --- |
| Startup orphan close after release | H-G4F6-2/4 | test_startup_orphan_close_after_shutdown_cannot_write |
| Startup custody copy after release | H-G4F6-2/4 | test_startup_unreadable_custody_after_shutdown_cannot_write |
| Retained inbox directory flock | H-G4F6-2 | test_shutdown_cancels_inbox_folder_flock |
| Retained proposal directory flock | H-G4F6-2 | test_shutdown_cancels_goal_proposals_flock |
| Retained decisions directory flock | H-G4F6-2 | test_shutdown_cancels_goal_decisions_folder_flock |
| Retained decisions append flock | H-G4F6-2 | test_shutdown_cancels_goal_decisions_append_flock |
| Pump/poll inversion | H-G4F6-2 | test_pump_and_runner_poll_share_owner_then_transport_lock_order |

The owner wrapper now passes all 44 tests in 12.406 s. Four pre-approved
existing pins change run 0 -> 1 because authority loss is caught at the next
startup write; full old -> new mapping is in assertions.md. Raw evidence:
/private/tmp/g4f6d-fix1-red.log, /private/tmp/g4f6d-fix1-owner.log (old pins),
/private/tmp/g4f6d-fix1-owner2.log (first green).

Required 17-module wrapper has ENDED, including test_audit_a4r_runner and
test_s32_runner_lifetime: 386 completed tests, 32 failures / 0 errors, longest
completed lane 858.806 s. Audit lane 1 hit the 900 s cap without a summary.
Completed failures: 21 custody, 8 authority/lifetime/scope, 1 sandbox boot identity,
1 old routing count pin and 1 missing new-test catalogue registration. The last
two are corrected in the final assertion/catalogue pass; no runtime code changed
after the 17-module run. The lifetime lane reports cleanup_failed because the
process list could not be read; this is not green native evidence. Raw evidence:
/private/tmp/g4f6d-fix1-f6.log and
/private/tmp/claude-501/rt-g4f6d-20160/. Disposable descendant cleanup is unverified;
primary must inspect current identities before any cleanup, without trusting
old numeric PIDs. No wrapper lane remains active.

Native 17-module execution was rejected by automatic approval with
`approval request failed`. The existing H-G4F6D-NATIVE-1 primary native obligation
remains open, now covering this fix-round candidate and its raw run evidence.

Final metadata/root validation: catalogue regenerated twice byte-identically,
SHA256 16b21bf2b5b5a5b8e38cfceb03a494dc51c191ba673dc77ac3c7f82a13d7b59e.
Root test_generate_test_metadata + tests.test_s1_launch_metadata: 9 pass in
22.999 s, metadata_errors: []; /private/tmp/g4f6d-fix1-root.log. Repository-wide
Ruff 0.16.3 and git diff --check pass.

Final six-module codex wrapper (owner, routing, transport, review-verdict,
lifetime-cap, activation): 194 tests in 52.522 s, 193 pass, 1 failure / 0 errors.
Only activation's test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing
fails, because custody boot identity is None in the sandbox. All 44 owner tests,
including all seven new regressions and the final 750 ms shutdown bounds, pass.
Routing's four-check pin and catalogue validation also pass. Evidence:
/private/tmp/g4f6d-fix1-final.log and
/private/tmp/claude-501/rt-g4f6d-94720/.

Final touched-module scheduler (owner + routing): 112 tests pass, 29.2 s,
metadata_errors: [], failed_units: []; /private/tmp/g4f6d-fix1-metadata.log,
raw logs /private/tmp/pt8_bs9ot2/. No test run remains in flight.
Primary red-commit guidance: take the seven new tests in test_g4f6_owner.py
and their generated requirement checks against base product; keep the four
run-return pins and one routing count pin with the green implementation.
No new module, requirement ID, stage or layer; generated catalogue adds checks
only for the seven new regressions under existing H-G4F6-2/4 IDs.

## Earlier status (retained evidence)

2026-12-18 completion correction, fix/113-f6d at 2a3d5ab81 plus
uncommitted changes. Product deadlock correction and bounded regression complete;
primary native confirmation remains required. Runner OFF. No commit, push,
install, live service change or real-engine check was performed.

## Completion correction: custody publication deadlock

The reported native test positions (46 audit tests completed; one lifetime test
completed) identify, in unittest order:

- tests.test_audit_a4r_runner.RealChildren.
  test_early_eof_with_a_live_descendant_is_emptied_before_the_retry
- tests.test_s32_runner_lifetime.RunnerLifetimeTests.
  test_export_retention_never_reuses_a_handoff_filename

Cause: F6d added `_runner_write` to `_write_custody`, introducing the order
`runner_proc._journal_lock -> Runner._check_mutex` on the background custody
tracker. The production loop and shutdown already hold `_check_mutex` while
calling process cleanup/publication that needs `_journal_lock`. Each thread can
therefore wait forever for the other. The per-test sandbox dumps instead show
`runner_proc.wait_empty -> end -> retry_unfinished` and a sleeping tracker:
sandbox kernel process/boot identity is unavailable, so these dumps are not
claimed as a native reproduction of the journal cycle.

Product correction in runner.py:308, :773, :2281 and :3024: custody publication
uses a separate `_custody_write_mutex`. Authority loss and retirement fence
custody callbacks with that mutex, draining in-flight writes before retirement
and preventing later writes. Retirement releases it before acquiring any journal
lock. Construction/dispatch/loop serialization and H-G4F6-1..4 remain in place;
contained_transport.py is unchanged by this completion. Partial Runner cleanup
keeps the existing null-context fallback used by the routing fixtures.

Red-test file: packages/codex-agents/tests/test_g4f6_owner.py.
`OwnerConstructionTests.test_custody_publication_finishes_while_runner_mutex_is_held`
enters through production Runner.run, invokes real journal publication on a
thread, and requires completion within a two-second join while the runner mutex
is held. On exact 2a3d5ab81 product code it fails at that timeout (4.278 s overall),
then releases the mutex in finally so the test itself terminates. With the fix
it passes (2.147 s standalone). It also verifies no stale custody write after
production shutdown. No existing test expectation changed in this completion;
assertions.md remains the prior, pre-approved F6d changes only.

Completion validation:

- Final named wrapper: owner, routing, helper-custody, review-verdict, mandatory
  lifetime-cap and activation: 173 tests in 44.230 s, 172 pass, one failure,
  zero errors. Only activation's existing
  test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing fails:
  custody boot identity is None in the sandbox. Owner/routing/helper-custody and
  all retained H-G4F6-1..4 tests pass. Final evidence:
  /private/tmp/g4f6d-completion/final-fenced-boundaries.log.
- Final metadata scheduler: owner 37/37 pass in 13.3 s, metadata_errors: [],
  failed_units: []; /private/tmp/g4f6d-completion/final-metadata-owner.log.
- Root test_generate_test_metadata + tests.test_s1_launch_metadata: 9 pass,
  19.465 s, metadata_errors: []; root-metadata.log in the same evidence folder.
  Catalogue regenerated twice byte-identically; only the new H-G4F6-2 test check
  is added. No new requirement ID, module, stage or layer.
- Audit and lifetime were each run alone, verbose, with faulthandler reset for
  each test (initial 15 s; final 30 s per-test bound and 240 s process cap).
  Neither is a green full-module result in this sandbox. Lifetime times out in
  export_retention during custody cleanup; audit has two child-cleanup failures
  and times out during cleanup of CloseBeforeReplace.test_codex_window_block
  after prior custody could not be retired. Exact audit native-position test
  was also run alone and timed out in retry_unfinished. Evidence: audit-red.log,
  lifetime-red.log, audit-exact-red.log, audit-final.log, lifetime-final.log in
  /private/tmp/g4f6d-completion/. These final module probes preceded only the
  additional authority-loss mutex fence; final boundary tests above include it.
- Initial six-module sandbox wrapper was interrupted after exposing the partial
  Runner retirement error, before the null-context correction. Its two slow
  real-child lanes have no summary; it is not green evidence. Evidence:
  wrapper-green.log and /private/tmp/claude-501/rt-g4f6d-56264/.
- Native timed lifetime, native six-module wrapper, and process inspection were
  rejected with `approval request failed`. No bypass was attempted. All tool
  sessions ended; disposable child cleanup cannot be verified with process
  inspection denied. Existing native cleanup/acceptance hand-off remains open.
- Ruff 0.16.3 repository check and git diff --check pass.

## Incoming hand-offs and implementation

All runner paths below are in
packages/codex-agents/native-package/.codex/orchestration/codex_agents/runner.py;
transport paths are in its adapters/contained_transport.py.

| Incoming ID | Production caller and behavior | Unit proof in tests.test_g4f6_owner.OwnerConstructionTests |
| --- | --- | --- |
| H-G4F6-1 | _begin_session:1851 rechecks after _start_launch_record and before start; _gate:1697 verifies current authority for contained adapters; transport start:209 rechecks after reservation, pump:396 gates before queued dispatch, and _write:308 retains its cancellation check | test_unlock_after_launch_record_stops_before_launch and test_replace_after_launch_record_stops_before_launch; test_unlock_before_{first,later,queued}_send_stops and test_replace_before_{first,later,queued}_send_stops (8 distinct tests) |
| H-G4F6-2 | stopping:1427 sees intent and retirement; loop:2930 serializes each iteration with release; shutdown:3038 does persistent cleanup once before releasing authority; _runner_write serializes/fences owner writes after loss or retirement | test_concurrent_shutdown_real_failed_start_no_retry_or_write_after_release; real failed_start, real shutdown, forced successor OS-lock ownership before run unwinds, file snapshots and stale write attempts |
| H-G4F6-3 | begin_session:1763 catches the distinguished owner-check OSError from fresh Codex construction; _begin_session does not turn that refusal into a failed-start record; run:2738 and _lifetime_call:845 also stop on owner loss before persistence | test_fresh_codex_owner_loss_on_initial_is_controlled, test_fresh_codex_owner_loss_on_retry_is_controlled, test_fresh_codex_owner_loss_on_later_is_controlled; real retry enters twice, increments failed_starts once, then stops; owner files stay byte-identical after loss |
| H-G4F6-4 | run:2837 -> _prepare_runner_writer:811 and _lifetime_call:865 -> _prepare_runner_writer verify shutdown-aware authority immediately before reservation, including after predecessor custody inspection | test_shutdown_during_writer_preparation_does_not_reserve and test_shutdown_during_predecessor_custody_check_prevents_reservation; concurrent production shutdown, no writer reservation/capacity/service handoff |
| G4F6-OWNER / D1048 retained | _open_runner_session still refuses before resolving/invoking the provider factory without registered-store authority | test_clean_legacy_run_refuses_before_provider_construction; private unregistered settings and valid fixture model mapping; controlled return 1, no retry, no factory/create, runner descriptor closed; prior owner boundary tests retained |

Authority-loss stop state is memory only: no new persisted reason code or record
shape. Cleanup can retire the adapter's separate container custody, but cannot
write the lost owner store. A paused transport still accepts bounded memory-only
queued input; its dispatch remains gated. These are current advisory-lock
observations, not an atomic claim against external changes after a check.

## Earlier F6d red -> green evidence (before completion correction)

Red-test file: packages/codex-agents/tests/test_g4f6_owner.py.
Fifteen new tests fail on exact base runner.py and contained_transport.py, then
pass with the fix: 8 H-G4F6-1, 1 H-G4F6-2, 3 H-G4F6-3, 2 H-G4F6-4 and 1 clean
early-refusal test. Final baseline run: 61 tests, 14 failures / 7 errors,
22.838 seconds, /private/tmp/g4f6d-final-red3.log. The 15 new regressions account
for 11 failures / 4 owner-check OSErrors. Five additional baseline outcomes are
the deliberately re-pinned existing assertions (2 failures / 3 errors); the last
failure is the sandbox boot-identity assertion in activation. None is mislabeled
as a new regression. The earlier red runs preceded product edits; this final
baseline repeat uses the final tests and restores both product files afterward.

Primary red commit guidance: retain the 15 new test identities and requirement
registration against the base; keep the existing assertion re-pins with green.
Exact accepted old -> new pins are in assertions.md. No requirement was weakened.

## Earlier F6d validation (before completion correction)

- Final metadata scheduler: all 150 affected tests pass (owner 36, routing 68,
  transport 46), elapsed 57.904 seconds; metadata_errors: [], no failed workers.
  /private/tmp/g4f6d-final-metadata2.json.run.json and its .log.
  Routing's 53.817 seconds exceeds its local report-only budget; no budget gate
  was disabled. No new module/stage/layer was added; new IDs are registered in
  tests/requirements/g4f6d.json and the generated catalogue.
- Final five-module named wrapper: 175 tests, 62.237 seconds, 1 failure / 0 errors.
  All owner, routing, transport and mandatory lifetime-cap tests pass. The only
  failure is test_golive_activation.OrchSubcommandTests.
  test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing:
  custody boot identity is None in the sandbox.
  /private/tmp/g4f6d-final-green2.log.
- Root test_generate_test_metadata + tests.test_s1_launch_metadata: 9 pass,
  28.038 seconds, metadata_errors: []; /private/tmp/g4f6d-root.log.
- Catalogue generated twice byte-identically, SHA256
  8ca2043f1cc1748c0ce72040f72d383d82417bae88028ccc74de09cca2fd7f4f.
  Ruff 0.16.3 and git diff --check pass.
- Required 17-module wrapper command ENDED, but is not a green native result:
  378 completed tests, 30 failures / 1 error, maximum completed-lane duration
  867.015 seconds; audit lane 1 was killed at 900 seconds without a test summary.
  Failures concern process/boot identity, custody and contaminated lifetime
  rollovers. The one concrete transport error was the new refusal of paused
  queue admission; that change was removed and all 46 transport tests pass on
  the final candidate. runner.py is unchanged since this full-list
  attempt; the later test changes strengthen the successor/early-refusal proof.
  /private/tmp/g4f6d-f6-sandbox.log and
  /private/tmp/claude-501/rt-g4f6d-52920/ retain raw evidence.
- Native execution of the 17 modules was rejected: automatic approval returned
  `approval request failed`. Sandbox process inspection was denied, and its
  native retry was also rejected with `approval request failed`. No bypass or
  unverified PID kill was attempted. No wrapper/scheduler run remains in flight;
  test descendant cleanup is unverified. Warning/uncertain PIDs include 53210,
  55655, 57201, 59879 and 60402; primary must inspect current command/start
  identities and the full logs before any cleanup (PIDs may have been reused).

## Outgoing hand-offs

- H-G4F6D-NATIVE-1 — source: Completion validation above and builder native-run rule.
  Proof: native. Receiver: primary, G4/F6d acceptance before activation/review.
  Inspect/clean sandbox test descendants using the retained run evidence, then
  require all 17 modules below green on the final candidate. Retain the original
  H-G4F6-NATIVE-1 obligation for native Linux fdinfo observation as well.
- H-G4F6-LIVE-1 retained — source: docs/requirements/g4f6/STATUS.md and
  docs/requirements/s26/U21-CHECKLIST.md H-N19. Proof: live. Receiver: U21 entry
  re-check before activation. Verify installed owner-store construction/release;
  disposable fake-engine tests do not discharge installed/live proof.

Required primary native command (control checkout's wrapper):

```text
tools/run-tests.sh ~/Code/temp/g4f6d fix/113-f6d codex tests.test_g4f6_owner tests.test_golive_routing tests.test_golive_transport tests.test_golive_scope tests.test_golive_scope_process tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_s32_runner tests.test_s32_runner_lifetime tests.test_audit_a4r_runner tests.test_a4t_custody tests.test_golive_usage_acceptance tests.test_golive_accounting tests.test_runner_check_authority tests.test_golive_helpers tests.test_golive_spawn_guard tests.test_review_verdict_required
```
