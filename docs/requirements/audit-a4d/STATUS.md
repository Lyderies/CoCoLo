# Audit A4-D fixes: status

Branch fix/audit-a4-driver (worktree cocolo-a4d), base bab8d074. No push, no install, no version bump; the runtime
digest is NOT refreshed here (the batch does it). Runs via tools/run-tests.sh only.

## Red (base code, product files unchanged) - commit c07d3ac5
codex:tests.test_audit_a4d_driver: 13 tests, 12 red (6 failures + 6 errors), 0.03 s. The one green is the positive
control (a cleaned preparation authorises its resend). Every requirement A4D-1..A4D-4 has a red test:
A4D-1 x5 (no completeness/pending; older intent + AccountError gives True), A4D-2 x3 (resend submitted on unknown
cleanup; no stored gate after restart), A4D-3 (usage_cancel answered as the recorded hint), A4D-4 x3 (OSError escapes
step(); record written in verify).

## Green A4D-1..A4D-4 (code committed after these runs)
- codex: test_audit_a4d_driver (13/13), test_e2a_wake_wire, test_s38_usage_recovery, test_review_runner,
  test_review_runner_provenance, test_launch_journal: 182 tests OK, 37.0 s.
- codex: test_crashed_driver_unit, test_container_stop, test_container_recovery, test_account_settlement_driver,
  test_b7b_recovery, test_lost_run_settlement, test_container_launch_journal, test_publication_replay_driver,
  test_publication_replay_proofs, test_project_service_startup, test_memory_holds_crash, test_memory_holds_lane,
  test_s13d_regressions, test_batch2_b4s_integration: 229 tests OK (11 skipped), 154.5 s.
- One fixture change (test_e2a_wake_wire E2a-8), no assertion changed: assertions.md item 1.

## A4D-5 green (test strengthening; the product needed no change for it)
- codex: tests.test_project_driver: 110 tests OK, 307.3 s (includes the 25 Claude-primary variants back).
- D1 crash window: first run errored on a wrong class name in the patch (fixed: ResultPersistenceLane), then green:
  context `committed` with 0 recorders at the stop, one recorder after restart, same digest twice.
- l6_2_a: the first run showed the old test was weak (its refusal was `export_path_not_granted`, reason_code None,
  not the uncommitted refusal after route resolution). With the path granted it is `read_path_not_committed` after
  ['route', 'read_paths']; the committed control reaches the host start.
- HostRedactionBindingTests: real host digests `~`, runner redaction changes nothing, changed body refused
  `recheck_result_mismatch`.

## Metadata
- scripts/test-requirements.json regenerated twice, byte-identical; A4D-1..A4D-5 each have checks.
- parallel_tests --module codex:tests.test_audit_a4d_driver: metadata_errors has 43 entries, all in
  root:test_s53g_enforce (33) and codex:tests.test_s53g_health_enforce (10) from the base batch (why_not_scenario
  missing; stage/layer unit/scenario); none in this unit's modules. For the primary.
- ruff check . clean.

## For the primary
- Runtime files changed (project_driver.py, launch_journal.py, review_runner.py): runtime digest NOT refreshed.
- Path C: needs the affected run (`parallel_tests.py --affected bab8d074`) and the security review.
- Follow-ups: REQUIREMENTS.md list; sibling test_l6_2 uses the same ungranted path (assertions.md item 3).

## Fix round 1 (branch fix/a4d-r1, base batch/0887 6a7918d2; brief reviews/040-a4d-fix-r1/brief.md)
Review 040-a4d-review-run-20261205-092727 (worker + verifier, both not-ready): three MEDs, fixed test first.
- F1 (A4D-2): `active_retired` was a bool never cleared, so a run rerouted to (B) inherited the retirement confirmed for an
  earlier active run (A) and its cutoff could be resent early, also after a restart. Now `active_retired` is the confirmed
  run's key (journal: [handle, attempt]; a bool is refused on read, 0.8.87 is installed nowhere) and a cutoff promotes it
  to `cut_retired` only when it equals the cut-off run's key. Reachable on a first request's resend whose open was
  refused before launch and rerouted. Test red on base (cut_retired True for B) -> green.
- F2 (A4D-4): `_usage_executor.submit` raising after the reservation left the recovery `resending` with no future forever.
  Now it is `not_sent` (nothing opened), attempted_at/reset_source dropped, persisted; the second such failure ends it
  `failed`. Test red on base (`resending`) -> green.
- F3 (A4D-5): D1 now waits (bounded) for the restarted service's own record (`recorded`, 1 row, recorded_by `service`)
  before any explicit record. Green on the product; a mutation keeping record_pass stopped makes it fail.
- Tests (tools/run-tests.sh, codex): test_audit_a4d_driver, test_s38_usage_recovery, test_s38_usage_recovery_live,
  test_s40_standard, test_e2a_wake_wire, test_project_driver.StoredContextRestartTests: 139 OK, 58.3 s.
  parallel_tests --module codex:tests.test_audit_a4d_driver: metadata_errors []. Catalogue regenerated twice,
  byte-identical. ruff clean. Runtime digest NOT refreshed (project_driver.py changed).

### LOW follow-ups (from the round-1 verifier; not fixed here)
- The AccountError clean-stop test only asserts settle_on_exit False; also assert HANDLE in `_settle_lost(True).pending`.
- The live `recovery.begin_resend` after the trial is not checked (adopt the trial or assert True).
- `active_persisted` is set before its persist; a failed persist is not retried, so the replacement run's identity may
  not reach disk before a restart.
- review_runner finish: `load('result.json')`/`load('vresult.json')` around record_round are unguarded (review_runner.py
  not in this round's scope).
- l6_2_a's order spy cannot see an earlier check inside the stubbed validate_assignment.
- Unverified by the verifier: what the lost sweep does with an older instance's intent whose instance_stopped is not True.
