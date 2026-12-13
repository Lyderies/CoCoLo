# Local package 0.8.106 (D1655, L6.1): open and billing probe refused after maintenance supersession

Defect: root test_e2e_scripted_first_install.FirstRunControlTests.test_fresh_routing_containment_and_stops failed in about half of
the runs (2 of 4 at 26af149f8): `learning-open-host-run` exit 2 open_preparation_stale (then a dispatch_unavailable cascade) or
`provider-observe --billing-probe` exit 2 probe_conflict.

Mechanism (confirmed by temporary raise tracing, reverted, and a deterministic test): setup writes two billing attestations of one
account. The collector's maintenance pass (`attestation_capture.sweep`, via `sweep_superseded_attestations`) verifies them and, in its
publish step, removes the older one from `temp.capture_candidates`. Every later admission capture therefore lacks that row. An open
(`account_original_open._fresh_admission`, account_original_open.py:572) or a billing probe (`AccountBillingAdmission._fresh`,
account_billing_admission.py:447, from `_admit`) that captured before the publish and compares after it sees different rows
(`same_admission_inputs`) and refuses. In the traced failure the sweep publish was 0.34 s before the probe_conflict. It was not the
previous child's completion: the previous run wrote no admission rows between the steps (per-step record trace).

Fix: `attestation_capture.sweep` does not publish while any signature job still holds an admission capture
(`SignatureJobIntake.jobs_held()`, read under the ledger lock; a job is reserved before its capture, so a held job is a complete
test). The pass is retried at the next maintenance tick; with no job held it publishes exactly as before.

## Fix round 1 (D1657, after CoCoLo run 040-106-sweep-race-run-20261213-195347 held)
1. Lifetime evidence. Constructor registration: signature_job_intake.py:135 sets `ledger._signature_job_intake`. Both paths take their
   capture through `SignatureJobIntake.capture_admission` (billing probe: account_billing_admission.py:395 `prepare`; open: claim jobs),
   which reserves first (`_reserve`) and reads the rows under `ledger._held()` (account_service.py `capture_admission_inputs`). The job is
   released only after the owner's comparison: billing `_pool.discard` at account_billing_admission.py after `_fresh` (524/719/744)
   inside `_account_transaction`; open `finish_open_from_signature_job` (account_original_open.py:581, `_fresh_admission` at 633/699)
   leaves the handle to the claim job layer, which discards after publishing the reply (account_claim_jobs.py:380-385). Tests:
   test_account_billing_admission `test_D1657_maintenance_supersession_does_not_change_a_probe_in_flight` (probe path, `_fresh` runs with
   the job held; red without the fix: `probe_conflict`) and test_p9b `test_the_open_comparison_runs_while_its_job_is_still_held`.
2. Consistency. `sweep` reads `jobs_held()` inside `with ledger._held():` (attestation_capture.py:208-217), the same ledger lock the
   publish runs under and the capture takes; a capture that starts after the check waits for the lock and reads the published state.
   A job that is only `reserved` counts as held (its capture may come at any moment), so there is no gap between assignment and capture.
3. Bounded deferral. `jobs_held()` no longer counts every job: a cancelled job, a plain (non-admission) job, and a returned job whose
   worker result is expired or otherwise not completed (existing `signature_execution_expired` deadline of the worker pool) are not held;
   released jobs leave `_jobs`. No new timer. Test `test_an_expired_or_cancelled_job_does_not_hold_supersession_back`.
   Residual (stated, not hidden): a completed returned job that an owner never discards still defers; every owner path discards it.
4. The fail-open `getattr` is gone: `LearningLedger._signature_job_intake = None` is a declared default (learning_store.py) and `sweep`
   reads `ledger._signature_job_intake` directly; a broken hook raises. Test `test_sweep_does_not_guess_when_the_intake_hook_is_missing`.
5. Negative control strengthened: `test_a_genuinely_changed_input_is_still_refused_while_supersession_waits` now also proves the deferral did
   not publish (superseded rows still captured), that the refusal is `same_admission_inputs` answering False (spied), and that publication
   resumes once the job is released. It fails if the deferral is removed (the superseded rows disappear) or if freshness were disabled.

Evidence: tests/test_p9b_attestation_followups (codex) `test_supersession_waits_for_an_in_flight_admission_and_resumes_when_idle`
(red before the fix: OpenError open_preparation_stale from `_fresh_admission`; green after) and the negative control
`test_a_genuinely_changed_input_is_still_refused_while_supersession_waits` (a newer attestation by another writer is still refused).

Disabled local package 0.8.106 (after round 2: see below): round 1 digest `d9cb54b5...`; 0.8.105 digest
`456061cf...` stays pinned; earlier records kept.
Spawn inventory: golive_spawn_inventory.json changed only `module_ast_sha256` of attestation_capture.py, signature_job_intake.py and learning_store.py;
no spawn call string changed.

## Fix round 2 (D1657 round 2, after CoCoLo run 040-106-sweep-race-run-20261213-201306 rejected round 1)
1. Starvation bound. `sweep` records when it first deferred (`ledger._supersession_deferred_since_ns`, in memory, declared default None)
   and publishes anyway once the deferral is `SUPERSESSION_DEFER_MAX_NS` (3600 s = the worker timeout ceiling) old; the window resets only at a sweep that finds nothing held or after a past-cap
   publish, not when a job is released. Safe because publishing mid-
   admission only makes the held admission's own comparison refuse (open_preparation_stale / probe_conflict): fail closed.
   Clock is the module function `attestation_capture._now_ns` (tests patch it, no sleeps). Tests (p9b):
   `test_deferral_is_bounded_and_publishing_past_the_cap_fails_the_held_admission_closed` (cap-1 deferred; cap published with the job
   held; the open's `_fresh_admission` then refuses with the comparator answering False) and
   `test_deferral_window_resets_when_the_job_is_released`. Red first: attribute errors on the missing cap and clock.
2. One intake per ledger. Already enforced: `SignatureJobIntake.__init__` refuses a second one on the ledger
   (signature_job_intake.py:123, `signature_job_unavailable`; also test_signature_job_intake 299/341/343). The worker's concern is closed
   by that refusal; new test `test_a_second_intake_on_the_same_ledger_is_refused_and_the_first_stays_consulted`.
3. Locking. The intake and the worker pool have no lock of their own: they are single-owner-thread objects (`_guard`,
   `SignatureWorkerPool._owner`; only `slot.custody` exists, for worker slots). `jobs_held()` therefore reads atomic copies
   (`dict.copy()` of `_jobs` and `pool._returned`, one C call under the GIL, no callbacks) and takes no lock, so there is no
   lock-order inversion with `ledger._held()` (order: ledger._held() -> nothing). Documented in the docstring. A job reserved after
   the copy captures only after sweep releases the ledger lock. Test `test_jobs_held_is_safe_while_the_owner_thread_reserves_and_releases`
   (regression guard; not red before, the copy was already effectively atomic).
4. Open path through the real path. test_account_original_open `test_D1657_a_real_open_holds_its_job_from_capture_to_comparison_and_supersession_waits`
   drives `AccountClaimJobs.submit_open` / `drive` / `take` with the real signature worker: held after capture, a sweep between capture and
   finish is deferred (older attestations still captured, returns 0), `_fresh_admission` runs with the job held and not yet discarded
   (handle still in `pool._returned`), the open is `opened`, the job is released afterwards. Control
   `test_D1657_negative_control_without_the_deferral_the_real_open_is_refused_fail_closed` (jobs_held forced False): the sweep publishes and the
   real open is refused `open_preparation_stale`.
5. `jobs_held` docstring now matches the code (reserved jobs held including plain ones; plain queued/selected jobs without admission are not).

Runtime digest of 0.8.106 refreshed in place (never installed): `d9cb54b5...` -> `c27d78f8...`. Spawn inventory: only `module_ast_sha256`
of attestation_capture.py, learning_store.py, signature_job_intake.py changed.

## Accepted (D1663, independent decision reviews/040-106-independent-run-20261213-203922)
Both reviewers ACCEPT with wording corrections; no HIGH or unresolved MED. Requirement as accepted: maintenance defers supersession
while admissions are held, except when an eligible sweep observes at least 3600 s since the first deferral without an intervening
reset. Publication may then invalidate affected captures (possibly several), whose freshness checks refuse stale inputs (fail closed,
retryable). The timer resets at a sweep, not on release, so a later job can inherit an expired window after an idle gap or sustained
overlap (LOW, availability only). The wording correction to the source comment is carried in 0.8.107. Deferred LOW (0.5.0): stale-window,
rolling-overlap and multi-admission tests, direct probe refusal at the cap, and a source citation for production wiring of
`intake._signature_worker_pool`. Rejected: an oldest-held-job timer, which would allow starvation under rolling overlap.
