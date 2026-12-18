# S37b-d status — round 2 fix committed; primary gates pending

Worktree `~/Code/temp/cocolo-s37bcd`, branch `feat/s37bcd-drain`, base `9451a734` (0.8.77). Round 1 = `312d2119` (Codex, sandboxed). Round 2 = the commit after it (Claude). No VERSION bump, digest refresh, provider CLI, real Podman, network access, or live-install write.

## Round 2 (2026-11-29): primary's native regressions fixed

Regressions (pass on 9451a734, fail on 312d2119; reproduced in round2-regressions-red.txt): test_upgrade_handover (Earlier0855 drained stop refused; UPG_5 drained stop from another runtime / without digest -> JSONDecodeError), test_learning_cli_records, test_learning_cli_host, test_learning_migration #0/#1 ("collector response is invalid"; migration stayed 'pending').

Single cause, S37-R4c: `CollectorServer._dispatch` for `shutdown_if_drained` took `self.ledger._held()` and set `self.ledger._claim_admission_stopped` from the server thread. In a real collector process `self.ledger` is the `LedgerOwner` client (`collector_host.py`: `CollectorServer(owner.client)`); its `__getattr__` calls `owner.guard()` for `_`-prefixed names, raising `RuntimeError('ledger wrong owner')` off the owner thread. Dispatch does not catch RuntimeError, so the collector dropped the connection with no reply (empty frame -> JSONDecodeError / response_invalid) and never stopped. In-process tests with a plain ledger (test_s37bcd) could not see it. S37-R4a and S37-R4b changes were not involved.

Fix (code only, no test or assertion changed): new `LearningLedger.close_admission_if_drained(on_closed, *, children_only)` holds the admission lock across the drained check, closing admission and calling `on_closed` (the server's `_stop.set`). The server calls it as a public ledger method, so through the owner client it runs on the owner thread; with a plain ledger it runs directly. S37-R4c holds: one lock across check, admission close and stop publication; later claims refuse `claim_unavailable`. `CollectorServer.start()` reopens admission on the real ledger (a drained stop closes it for that collector's life only).

Evidence: round2-regressions-green.txt (the 4 regressed modules + test_s37bcd, 6 units, 0 failed, 42.1 s). Full rerun list = primary-modules.txt minus codex:tests.test_reply_shape_live (soak), plus codex:tests.test_s37bcd and root:test_generate_test_metadata, --jobs 3: round2-full-rerun.txt — 63 units, 1278 tests, 0 failed, 293.9 s wall (870.1 job s), metadata_errors [], requirement_failures [], budget_failures []; over_budget warnings only: test_bridge 217.7 s, test_trial_run_driver_bugs 62.9 s (60 s scenario budget). Ruff and git diff --check pass.

Primary remainder: affected run, test_reply_shape_live (--profile soak), lifecycle e2e, other-provider review per plan.

## Round 1 (summary)
- S37b / S37-R4a: route_stale with "route again" (test_preinstall_route_names_route_stale_and_route_again, test_route_stale_next_step_is_specific red -> green).
- S37c / S37-R4b: all drained decisions use `_capacity_clock_reference` (static) (test_drained_uses_account_clock_for_crashed_claim, test_capture_and_revalidation_use_account_clock, test_update_check_uses_account_clock).
- S37d / S37-R4c: test_one_lock_covers_drain_stop_and_later_admission, test_prepared_claim_cannot_commit_after_stop, test_foreign_callers_cannot_stop_an_active_claim.
- Assertions changed: none (refusal_steps matrix gained the route_stale pair; assertions.md). Details: requirements.md, VERIFICATION.md, verification.json.

## Raw evidence removed (decision 1017)

16 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): green-core.txt, green-final-fixed.txt, green-final.txt, green-focused.txt, green-initial.txt, green-large-backups.txt, green-records.txt, green-vocabulary-extra.txt, green-vocabulary-safe.txt, green-vocabulary.txt, red-clock-errors.txt, red-provider-refresh.txt, red-update-check.txt, red.txt, round2-regressions-green.txt, round2-regressions-red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
