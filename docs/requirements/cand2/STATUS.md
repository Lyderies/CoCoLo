# Candidate learning/usage follow-ups

CAND2-1 (S38 L2, decisions 700/777): While the project's service is stopped and its private journal holds the requested handle in waiting_for_usage, usage_exhausted or resending, learning-run-status and learning-cancel-run print exactly "CoCoLo's service is stopped; the waiting request resumes when it starts" and do not start the service. Finished entries and other handles retain the ordinary refusal. A starting host says it is starting; an unavailable collector retains the ordinary answer.

CAND2-2 (S38 L3, decisions 700/777): An identical re-run after give-up or cancel starts fresh counters and replies with the fixed line "An earlier recovery for this request ended; this is a new request." without echoing input content. An interrupted resend whose outcome is unknown uses its chance and cannot be reopened fresh.

CAND2-3 (S39a LOW, decisions 709/777): An outcome linked to two QA evidence records, only one attested, is refused on the project store just as the shared ledger refuses it: exactly one linked QA record is required and that record must be attested. A sole linked QA record with its attestation is accepted on the project store.


State: fix round 1 IMPLEMENTED against 4360000f, decision 777. No git writes; the primary owns commits and native acceptance. No accepted assertions changed. No schema, record shape, operation set, reason code or reply field set changed.

## Fix round 1 behavior

- CAND2-1 / MED1: after private owner/mode checks, a bounded read-only journal read must match the registry project, requested run handle, host class and orchestration handle. Only waiting_for_usage, usage_exhausted and resending qualify. Finished-only, unrelated and missing entries retain the existing refusal. No journal bytes change and no service starts.
- CAND2-1 / LOWs: host liveness is probed under a shared hint lock. An exclusively held hint lock reports that the service is starting, including the interval before host.lock is taken. Collector failure retains the existing control answer.
- CAND2-2 / LOW: decision 700 says a failed resend uses a chance. The existing persisted interrupted-resend message now prevents identical re-open from replacing that uncertain failed recovery with fresh counters. Both an already failed journal and an in-flight journal recovered after restart retain the failed state and used chance. Ordinary give-up/cancel still starts fresh, as the existing tests require.
- CAND2-3 / MED2: a separate positive test creates exactly one linked qa_evidence record with its attestation and no operational QA. Project review stores exactly one accepted evidence_review; repeat review is idempotent. The existing two-QA/one-attestation refusal test is unchanged.

## Red-first evidence

The requirement clarifications above and tests/requirements/cand2.json were updated before the new tests or runtime changes.

- CandidateCorrectionTests.test_finished_only_or_another_waiting_handle_keeps_existing_refusal: RED for 10 subcases, then GREEN (both status/cancel; failed, cancelled, running, another waiting handle, and finished requested handle plus another waiting handle).
- CandidateCorrectionTests.test_starting_host_says_starting_without_claiming_stopped: RED for both commands, then GREEN with a real exclusively held hint lock.
- CandidateCorrectionTests.test_uncertain_resend_cannot_be_reopened_fresh_after_reload: RED for both reload paths (fresh waiting state/reset counters), then GREEN with identical persisted failed snapshots before/after re-open and reload.
- CandidateCorrectionTests.test_requested_waiting_handle_gets_stopped_line and test_collector_also_down_keeps_existing_refusal: initially GREEN, retained as positive/fallback guards.
- ProjectEvaluationTests.test_one_linked_qa_with_its_attestation_is_accepted_on_project_store: initially GREEN; restores the requested positive coverage without runtime QA changes.
- Red run: 6 tests in 0.202 s; 14 failing subcases. The first direct invocation lacked the repository scripts on PYTHONPATH and failed import; the corrected invocation above reached the behavioral failures.
- Direct green: both S38/S39a modules, 71 tests in 5.407 s, OK. Existing learning_support launcher ResourceWarnings are unrelated.

## Assertion preservation

No accepted assertion was edited or removed. The original CAND2 stopped-line test retains every assertion; its empty journal fixture is now a valid waiting entry for its requested handle. The pre-existing decision-776 assertion update remains unchanged (see assertions.md).

## Verification and native handoff

Durable test Python, -B, clean environment, COCOLO_SKIP_REAL_PODMAN=1. No socket/process module or full suite runs in this builder sandbox.

Named runner command from the repository root (CAND2_PY names the durable interpreter):

```sh
env -i PATH="$PATH" HOME="$HOME" TMPDIR=/private/tmp COCOLO_SKIP_REAL_PODMAN=1 \
  "$CAND2_PY" -B scripts/parallel_tests.py --jobs 2 \
  --module codex:tests.test_s38_usage_recovery \
  --module codex:tests.test_s39a_project_evaluation \
  --module root:test_generate_test_metadata
```

Result: 76 tests across 3 units, all GREEN (71 Codex, 5 root), runner-reported elapsed 9.1 s; metadata_errors=[], requirement_failures=[], failed_units=[], over_budget=[], budget_failures=[]. Existing budget-debt warnings concern unmeasured modules outside this run. No run remains in flight.

The requirement registry was generated twice, byte-identical. No new/renamed module or requirement ID was introduced; existing layer/stage/timing registrations remain valid. Root pinned ruff, diff whitespace and native-rerun shell syntax checks pass.

Primary: with CAND2_PY set to the durable interpreter, run `sh docs/requirements/cand2/native-rerun.sh` outside the sandbox after edits finish, without overlapping a full run. Its existing named module list already includes every changed module plus the S38 native tests and affected boundaries, so no module-list edit is needed. Native acceptance is required by builder decision 649. No installed or account/project services were touched.
