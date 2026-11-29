# Candidate learning/usage follow-ups

CAND2-1 (S38 L2, decision 700): While the project's service is stopped and its usage-recovery journal exists, learning-run-status and learning-cancel-run print exactly "CoCoLo's service is stopped; the waiting request resumes when it starts" and do not start the service.

CAND2-2 (S38 L3, decision 700): An identical re-run after give-up or cancel starts fresh counters and replies with the fixed line "An earlier recovery for this request ended; this is a new request." without echoing input content.

CAND2-3 (S39a LOW, decision 709): An outcome linked to two QA evidence records, only one attested, is refused on the project store just as the shared ledger refuses it: exactly one linked QA record is required and that record must be attested.

State: IMPLEMENTED, uncommitted as instructed. Native acceptance and the owner assertion proposal remain pending. No git writes, installed services, release bookkeeping, provider choices, schemas, operation sets, reply field sets or vocabulary pins were changed.

## Behavior

- L2 checks the released project-host lock and the registry-bound project's private journal. Status/cancel print the exact fixed line and return 2; neither starts a service or edits the journal. Missing/unsafe metadata or an unavailable registry keeps the ordinary control refusal. Journal content is never read or echoed by this explanation.
- L3 replaces a failed/cancelled recovery only after its send and active run have finished. The new recovery starts resets=0, fresh_resends=0 and mid_run=False. Its first reply names the past recovery with fixed wording, retained when the client renders a local reset time. A refreshed reset timestamp is metadata, not a changed logical request; it still cannot authorize a resend before the account verifies it. Owner and request binding remain checked. Waiting/resending/running requests and pending cleanup are preserved.
- S39a counts every linked QA evidence record before requiring attestation of the single source. A second unattested record now refuses with history_conflict and no write; checked operational QA retains its existing exactly-one-source rule.

## Red-first evidence

Requirements above and tests/requirements/cand2.json were written before tests or implementation.

- CAND2-1: CandidateFollowupTests.test_stopped_service_status_and_cancel_print_exact_line_without_starting: RED for both commands (JSON refusal instead of the exact line), then GREEN. Real private journal/released lock, unchanged journal bytes, both startup entry points asserted unused.
- CAND2-2: CandidateFollowupTests.test_identical_rerun_after_giveup_or_cancel_is_fresh_and_names_past_recovery: RED for both terminal states (old counters/state retained), then GREEN. Covers real journal reload, owner refusal, fixed wording and active-request idempotency. test_cutoff_rerun_resets_fresh_resend_budget_with_updated_reset_metadata was separately RED for both terminal states (history_not_authorized), then GREEN; it proves the cutoff resend budget resets too. test_rerun_never_replaces_live_recovery_or_pending_cleanup is also GREEN.
- CAND2-3: ProjectEvaluationTests.test_two_linked_qa_with_only_one_attested_refuses_like_shared_ledger: RED (shared ledger refused but project accepted), then GREEN. Identical two-QA/one-attestation graphs, exact shared refusal, project history_conflict and no writes.
- Initial red run: 3 tests, 5 failed subcases, 0.111 s. Initial focused green: 3 tests, 0.106 s. Supplemental cutoff red: 1 test, 2 error subcases, 0.001 s. Final S38 module: 41 tests OK, 0.236 s.

## Final named verification

Durable test Python, -B, COCOLO_SKIP_REAL_PODMAN=1; no socket/process module or full suite was run in the builder sandbox.

Final command from the repository root (with the durable interpreter in CAND2_PY):

```sh
COCOLO_SKIP_REAL_PODMAN=1 "$CAND2_PY" -B scripts/parallel_tests.py --jobs 2 \
  --module codex:tests.test_s38_usage_recovery \
  --module codex:tests.test_s39a_project_evaluation \
  --module root:test_generate_test_metadata
```

Result: 70 tests across 3 units (65 Codex, 5 root); S38 and root metadata GREEN. S39a: 23 pass, one ERROR in the unchanged accepted test_review_requires_exactly_one_checked_source, which still requires acceptance of the newly refused case. Runner-reported elapsed 7.7 s, metadata_errors=[], over_budget=[], budget_failures=[]; requirement_failures=[S39A-3] only. This is not an all-green handoff. assertions.md records the unapplied owner proposal. Existing budget-debt warnings name unmeasured modules outside this run.

Requirement registry generated twice after the final test addition, byte-identical. No new/renamed test module was introduced; the existing layer/stage/timing registrations remain valid. Root ruff check, diff whitespace check and shell syntax check pass. All three original test-module contents were checked against HEAD and remain verbatim prefixes: appended tests only.

## Primary handoff

Set CAND2_PY to the durable test interpreter and run `sh docs/requirements/cand2/native-rerun.sh` outside the builder sandbox, after edits finish and without overlapping a full run. The executable script has 135 unique registered named modules: the S38 and S39a modules and affected boundaries, every module in the prior vocabulary audit, current op-set/reply-shape/vocabulary symbol matches and the stored-vocabulary pins. It uses clean environments, a short private TMPDIR, no real Podman, four-module batches and a separate soak invocation for test_reply_shape_live. It continues after a failed batch so all pins get a result, then returns failure if any batch failed. Existing runner class splitting keeps long modules in their registered groups.

StoppedUsageRecoveryLiveTests.test_status_and_cancel_of_stopped_service_print_plain_line_without_restart is appended to the existing S38 live module and registered under CAND2-1. It stops only its disposable host, exercises the actual CLI/registry/journal path and asserts both exact output and no restart/provider execution. It is NOT RUN here; primary native verification is required by builder decision 649.

No run remains in flight. The primary owns commits and native reruns. Owner action: decide/apply the assertion proposal in assertions.md; no accepted assertion has been edited.
