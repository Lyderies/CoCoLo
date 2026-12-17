# G4 F6d status

2026-12-18, fix/113-f6d, accepted F6 base 7a4fe7a3e.
Built; primary native acceptance/review still required. Runner OFF.
Requirements were written before failing tests and implementation. All changes
remain uncommitted under the Codex sandbox rule; no commit, push, install, live
service change, heavy/full-suite run or real-engine test was performed.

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

## Red -> green evidence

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

## Final validation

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

- H-G4F6D-NATIVE-1 — source: this Validation section and builder native-run rule.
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
