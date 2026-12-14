# 110 acceptance corrections (fix/110-ac, base 2148857b1), STATUS

Source of truth: control project `reviews/040-110-batch-fixes/ac-brief.md` (items 1-8). Test runs: `tools/run-tests.sh` only, `COCOLO_SKIP_REAL_PODMAN=1`.
Resume rule: read `git log` on this branch, then this table. Everything listed DONE is committed.

| Item | State | Evidence |
|---|---|---|
| 1 UPD_0888_14 full ordered call list | DONE | test_upd0888_handover_stop: `[adopt_ledger, authorize, start_collector]` after installed(), `+ finish` after complete() (existing `calls[3:] == ['finish']` kept) |
| 2 writer-proof mocks | DONE | tests/support.py run_installed_takeover, UPD_0888_14, UPD_0888_16, tests/test_install_journal.py: `mock.Mock` + call-count assertion. installed() calls the proof TWICE from `authorized` (after the start, and the retry-safe recheck) and ONCE from `account_done`; the brief's "exactly once" is true only from `account_done`. Real proof (pass and refusal): `test_b4t_takeover_owner.test_live_writer_must_answer_for_this_build_and_account_before_advancement`, `test_collector_first_response.test_protected_launch_survives_interrupted_acknowledgement_without_replacement` |
| 3 dead-socket cleanup holds writer lock | DONE | collector_runtime `_writer_held` + `_clear_dead_endpoint`; tests in test_collector_startup_guard (symlink dead/live, replaced inode, timeout/OSError, writer lock held during unlink [red before], writer appearing after the probe is refused busy [red before]) |
| 4 rollback direct tests | DONE | test_bytecode_update (discard bound/unbound/no manifest), tests/test_install_journal.py `FailedUpdateRollbackUnitTests` (folder mode, handover `discarded`, pending takeover with no home, ignored cleanup). Exit proof that catches a leftover candidate: `tests/test_setup_bytecode_exit_proof` (packages/codex-agents/tests) `test_a_failed_install_after_prepare_bytecode_is_proven` |
| 5 `_scan_max_id` | DONE | carry capped at READ_MAX_BYTES, vanished-after-first-window refused; 2 new tests in test_golive_imports (red before). The existing `test_whole_history_refuses_over_bound_and_recovers` was RED on the batch head and is green again |
| 6 e2e fault loader | DONE | `scripts/e2e_support.py` BOOT now overrides `SourceFileLoader.get_code` for a listed module; `test_e2e_run_control` new test (red before: cached bytecode bypassed the rewrite) |
| 7 assertions.md narrowings | DONE | docs/requirements/110/assertions.md items 5-8 |
| 8 order/isolation failures | 3 of 4 pairs fixed (E2c_10 NOT reproducible) | see below |

## Item 8 notes
Reproduced with `RT_LANES=1 RT_ORDERED=1` through tools/run-tests.sh.
- golive_activation u1k2 + test_removing_the_last_gate: RED with `test_e2a_launch_record test_health_ledger_fix test_golive_activation` (3 failures); health_ledger_fix is clean
  (`test_health_ledger_fix test_golive_activation` OK), the leaker is test_e2a_launch_record. Cause: `StoreBase.setUp` runs `LearningStoreTests.setUp()` by hand;
  its `pin_helper_processes` uses `enterContext` on THAT case, whose cleanups only `doCleanups()` runs, so the `host_paths.account_home` pin leaked into later
  modules (default state root pointed at a real registry, `registry_unreadable`). Fix (test-only): `self.addCleanup(self.fixture.doCleanups)` before the tearDown cleanup.
  GREEN: `test_e2a_launch_record test_golive_activation` OK (39 tests).
- R8b_10 (`test_s37_r8b_close_after_update` portable_formats, x2 classes): RED with `test_b4t_native test_s37_r8b_close_after_update` (also with either b4t class alone,
  i.e. ANY earlier module that imports learning_store). Not a leak: import-order dependence. `build_identity` patches `PACKAGE_VERSION` in collector_client (read by the
  fence check) but not in learning_store (written as the ledger floor); alone, learning_store was first imported under the patch and bound 0.8.65, after another
  module it kept the real version, so the floor check refused. Fix (test-only, no assertion): R8b_10 pins `learning_store.PACKAGE_VERSION` to the patched release.
  GREEN: `test_b4t_native test_s37_r8b_close_after_update` OK (116 tests); alone still OK.
- E2c_10 (`test_project_start_stranded_b`): NOT an order failure. In the load logs it ran FIRST in its lane (the other modules ran after it). It passes in the lane's
  order (holds, monitor, stranded_b: 70 tests OK), in reverse order (stranded_b first: 70 OK) and under 6 parallel lanes of heavy modules (OK). The failure is
  `('starting', None)` instead of `('failed', 'start_timeout')`: the stranded claim was released by `_reconcile_claim` (no process group of the project's host found
  by `_find_child`) and a new attempt began. Not fixed; needs the 9-lane condition or an owner decision (see the final report).
- Same unpaired-doCleanups pattern still present (not shown to leak anything yet): test_health_holds (5 places), test_health_monitor (2), test_learning_source_image.

## Runtime digest
Refreshed: 0.8.108 -> e076da6a5784abfdc860e11b8a1a3a3b168cb650d4545d6b9d5aabb3f0bb43c0 (D1689; was 3995eb24... after D1688) (packages/codex-agents/runtime-releases.json; never installed, no version bump).
Also refreshed because runtime bytes changed: tests/golive_spawn_inventory.json (three `module_ast_sha256` values only; no spawn call site changed) and
tests/lifetime_caps.json `core_api.py::_scan_max_id` checks 0 -> 1 (the carry cap is a new count/byte limit check; registry entry, not an assertion).

## Test runs (all through tools/run-tests.sh, COCOLO_SKIP_REAL_PODMAN=1)
- codex, 20 modules, 4 lanes: 446 tests 101.8 s, 1 FAIL (lifetime_cap_guard, fixed by the registry entry above, then 7 tests OK).
- root, 7 modules (install_journal, e2e_run_control, e2e_learning_guard, e2e_recovery, generate_test_metadata, e2e_update_safety, login_start): 325 tests OK 95.6 s.
- root test_e2e_dupd1_upgrade_journey_rollback: 1 test OK 51.9 s. ruff check .: clean. Catalogue regenerated twice, byte-identical (d769abb9...).

## D1689 corrections
- (a) Absent writer lock fails closed: `_writer_held` yields False when collector.lock is absent and `collector_startup` then refuses a present endpoint with
  "collector endpoint is still present" (no endpoint and no lock file, a first start, still proceeds). Red-first: `test_a_dead_socket_is_kept_and_refused_when_there_is_no_writer_lock_file_to_hold`.
  Crash-restart still works because a crashed collector leaves collector.lock behind: proven by E2c_10 / test_project_start_stranded_b (real kill and relaunch, 14 tests OK).
  Existing-test fixture line (NEEDS OWNER APPROVAL, listed in assertions.md): `test_a_leftover_socket_with_no_listener_is_removed_and_startup_proceeds` created a dead socket with NO lock file
  (never real); one line `LearningLedger(self.state).close()` now creates the lock file first. No assertion changed.
- (b) `_scan_max_id` refuses any line over READ_MAX_BYTES, completed or not. Red-first boundary test `test_a_line_is_read_at_exactly_the_limit_and_refused_one_byte_over_completed_or_not`
  (completed refused only after the fix; unfinished already was). lifetime_caps.json `_scan_max_id` checks 1 -> 2.
- (c) E2c_10 under the exact 30-module, 9-lane selection (ac-load-codex.txt), instrumented, FAILED as before (679 tests, 630 s). Evidence at the moment the helper returned: the row was a NEW attempt
  (attempt c945c5ec..., claimed_at_ms new, outcome 'starting', child_pid None); one second later the same new attempt had child_pid 54554 and a fresh child_birth, i.e. a real new start of a real new child,
  NOT an old claim whose outcome was not yet written. So waiting for the outcome in the helper would not help (not a test timing gap in the helper). The old claim was released without a failure record:
  `_reconcile_claim` releases a stranded claim when `_find_child` finds no process group of the project's host ("released when no child or a child gone", by design), so under load the old unserved child
  was gone (or not found) before the new collector's first reconcile, and the test's final assertion (a start_timeout failure) only holds when the old child is still alive. Whether the old child really died or
  `_find_child` missed it under load was not established (time box). NOT changed; needs an owner decision (product: should a released stranded claim record a failure/backoff; or test: make the
  child's survival certain).

## test_E2c_6_location_refusals_hold_in_the_product_path (D1689 follow-up)
Passed on b9901c760, failed on 2148857b1 and here (`launch_target_problem` returned None). Cause: a fixture leak made visible by 110-S (1359c6a30), which changed helper_pins `_located` to
plain patches (`temp_roots -> set()`, `account_home`, HOME) that are only undone by the owning case's `doCleanups`. `LedgerStartTests.setUp` in the same module ran
`LearningStoreTests.setUp()` by hand (which pins helpers via `enterContext` on that case) and registered only `tearDown`, so the empty `temp_roots` stayed patched for the later
TrustBoundaryTests, where `_copy_root` then no longer refused a copy under a temporary root. Product code is unchanged. Fix (test-only, no assertion): `addCleanup(fixture.doCleanups)` before
`tearDown` in test_project_start_ledger (the leaker) and the same unpaired pattern in test_health_holds (5), test_health_monitor (2), test_learning_source_image (1).
GREEN: 9 modules (project_start*, ledger, health_holds, health_monitor, learning_source_image, s37_r8b) 234 tests OK, 48 s. E2c_10 is left as described above (no fix).

## D1690 layer-guard moves and legacy helper digest
- Guard reproduced with scripts/test_worker.py under COCOLO_TEST_LAYER=component: test_golive_scope 1, test_reply_shape_lanes 4, test_golive_mounts 1, test_collector_startup_guard 9 failures. After the moves every original module is clean
  under the component layer and every new module (test_golive_scope_process, test_reply_shape_lanes_process, test_golive_mounts_socket, test_collector_startup_guard_socket) is clean under scenario. Id map: assertions.md "D1690 moves".
- test_golive_helpers `test_every_legacy_helper_digest_matches_its_file`: HELPER_DIGESTS['cli.py'] is the recorded identity of the installed CLI helper that `checked_helper` verifies before use (a launch-time provenance pin, not a test fixture).
  Refreshed to e4316f0c... exactly as 133fd56e4 did (old digest kept in HELPER_DIGEST_HISTORY); 0.8.108 runtime digest re-pinned 437855d9... in runtime-releases.json (never installed, no version bump).

## D1692 acceptance correction (fix/110-ac from 13efbcedc)
Primary ruling: every dead-socket test was written in unit 110, never accepted; fixture fixes are primary-decided (assertions.md "D1692 primary-decided", items 9-14). No assertion changed.
- Item 1: `LearningLedger(self.state).close()` added as the first line of test_a_socket_with_a_live_listener_is_refused_and_kept, test_a_symlink_to_a_dead_socket_is_refused_and_left_in_place,
  test_a_symlink_to_a_live_socket_is_refused_and_left_in_place (they previously passed through the absent-lock refusal). Local breaks in collector_runtime.py (NOT committed, restored with git checkout), module test_collector_startup_guard_socket:
  - break 1 (`probe.connect(...)` replaced by `raise ConnectionRefusedError()`): live_listener RED (also connect_timeout x3 and replacement_race RED); restored GREEN 9/9.
  - break 2 (both `lstat()` in _clear_dead_endpoint -> `stat()`): symlink_to_dead RED; restored GREEN.
  - break 3 (both breaks together): symlink_to_live RED (also all of the above, 7 failures); restored GREEN 9/9 (0.46 s). The live-symlink test is certified only by the combined break: each single break leaves it green because a live socket and a symlink each independently still refuse.
- Item 2: assertions.md D1690 moves corrected (14 relocated: 6 + 8; counts of byte-identical, fixture-gained and new tests) and item 9 moved to "D1692 primary-decided" with items 9-14 old -> new.

## Outgoing hand-offs
- H-110-1: source: packages/codex-agents/tests/test_project_start_stranded_b.py:69 `test_E2c_10_after_the_collector_s_loss_an_unrecorded_child_keeps_its_claim_until_it_is_gone` (final assertion line 79, start_timeout),
  and packages/codex-agents/native-package/.codex/orchestration/codex_agents/project_start.py:358 `_reconcile_claim` / :666 `_find_child` (diagnosis in "D1689 corrections (c)" above).
  Obligation: decide whether the old unserved child died or was missed by `_find_child` when its attempt row was replaced under 9-lane load, then fix it or record a disposition.
  Proof class: native-under-load. Receiver: the primary, road step 2 (the D1631 real-container diagnosis, before any activation gate).
  Scheduled capture: one 9-lane selection (ac-load-codex.txt module list) with instrumentation of child death versus discovery.

## H-110-1 disposition (fix/110-e2c10 from fe31a1172): TEST race, closed with a synchronisation-only test change
- Closure basis (review 040-110-e2c10-review, D1781): closed on SUBSTITUTE evidence accepted by the primary: the scheduled 9-lane native-under-load capture
  is not evidenced; the forced-timing probe below shows the mechanism. Linking CI run 6 to it is an inference from the matching symptom.
- Root cause: the old unserved child DIED; `_find_child` did not miss it. The child is the real project_host.py, whose own startup talks to the collector
  (`require_authorized_collector_runtime` / `ensure_collector` / the registry lookup). When the collector is killed while the host is still in that startup, the
  host ends itself with the report `{"ready": false, "reason_code": "runtime_unauthorized"}`. The new collector's first stranded pass then finds no process group
  of the project's host and releases the claim (by design: "released when no child or a child gone"), and its first claim pass starts a new attempt with a new
  child, so the test read `('starting', None)` of the NEW attempt (as CI run 6 and the D1689 (c) capture showed). The test's fixed 0.5 s after the pid refusal
  lands inside that startup window only on a slow runner.
- Evidence (macOS, a scratch probe module run through tools/run-tests.sh, never committed): a sampler every 20 ms of group liveness, leader liveness and
  `_find_child`'s answer, plus the host's exit report (`<state>/.project-start-*.json`, left behind by the killed collector).
  Baseline (kill 0.5 s after the refusal, 3 runs) and under 20 CPU busy loops on 18 cores (8 runs): all passed; the old host lived and `_find_child` found it in
  every sample until the new collector stopped it at twice the timeout (report `ready: true, stopped: true`). CPU load alone on macOS does not reach the window.
  Kill delays 0.15-0.3 s after the refusal (forcing the CI timing), 8 runs: 8 of 8 FAILED (7 as `('starting', None)`, 1 read between release and re-claim as
  `(None, None)`); in every run the host's report was `runtime_unauthorized`, its group was gone before the new collector was ready, and `_find_child` returned
  None only after the group was gone. Kill delays 0, 0.05 and 0.1 s passed (the host had not reached its collector call yet; the relaunched collector answered it).
- Not a stuck start in this scenario (the unserved file hides serving, so it does not show a healthy replacement recovering; a deterministic
  loss-during-startup-then-healthy-replacement test is deferred to test cleanup C-E): in every failing run the replacement attempt itself ended `failed` / `start_timeout` 4.2 s later (twice START_TIMEOUT), owned
  and timed out by the new collector. A real collector crash during a host's startup therefore ends that host, releases its claim and restarts it with its own timeout.
- Change (test only, no assertion or threshold changed, no product change): in `test_E2c_10_after_the_collector_s_loss_an_unrecorded_child_keeps_its_claim_until_it_is_gone`,
  before `self.collector.kill()`, wait (up to 20 s) until the host really serves (`self.serving('alpha')`, the real project_host_serving; the `unserved` file
  only hides serving from the collector). The scenario's premise, a live unrecorded child surviving the collector's loss, is then certain.
- RED/GREEN (same probe, forced window): without the wait 8 of 8 failed at delays 0.15-0.3 s; with the wait 12 of 12 passed at delays 0-0.3 s, each old host
  ending `ready: true, stopped: true` and the claim ending `failed` / `start_timeout`.
- Runs: codex test_project_start_stranded_b, _stranded, test_project_start, _more, _backoff, _backoff_2, _drain, _drain_2, _ledger, test_lifetime_cap_guard,
  test_golive_activation: 64 tests OK, 40.3 s (11 lanes). ruff check .: clean. No test names changed, so the catalogue is unchanged.
- Side note for the primary (not changed): the host reports a lost collector during its startup as `runtime_unauthorized`, which reads as a trust failure; a
  distinct reason code would be clearer in the host's report. No user-visible record carries it today (the report file is read only by the collector that spawned it).
