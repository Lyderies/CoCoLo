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

Evidence: tests/test_p9b_attestation_followups (codex) `test_supersession_waits_for_an_in_flight_admission_and_resumes_when_idle`
(red before the fix: OpenError open_preparation_stale from `_fresh_admission`; green after) and the negative control
`test_a_genuinely_changed_input_is_still_refused_while_supersession_waits` (a newer attestation by another writer is still refused).

Disabled local package 0.8.106: runtime digest `391c59dd6b867f5e1340a057e4ca140381aaa75de1400ee0c49117900015e1f7`; 0.8.105 digest
`456061cf...` stays pinned; earlier records kept.
Spawn inventory: golive_spawn_inventory.json changed only `module_ast_sha256` of attestation_capture.py and signature_job_intake.py;
no spawn call string changed.
