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

Disabled local package 0.8.106: runtime digest `d9cb54b5c949f9351799319de26eb0ec60604d63814b8bdf851a2506ef547f91`; 0.8.105 digest
`456061cf...` stays pinned; earlier records kept.
Spawn inventory: golive_spawn_inventory.json changed only `module_ast_sha256` of attestation_capture.py, signature_job_intake.py and learning_store.py;
no spawn call string changed.
