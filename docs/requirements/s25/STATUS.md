# S25 BUILD round 2 — security corrections complete, uncommitted

Base/head remains 8d7c6b8bcc8516c528bd5d6eb94648563e64ebf6.
User's round-2 instruction overrides the generic commit rule: no commit or .git
mutation. Builder rules and RESULT-security.md read fully. Named modules only;
COCOLO_SKIP_REAL_PODMAN=1; no provider CLI, podman, network, socket rerun or
activation. All test processes finished. No other worktree touched.

## Requirements and red -> green

Accepted sub-IDs recorded first in ../s25.md, registered in
`tests/requirements/s25.json` and generated `scripts/test-requirements.json`.
Existing module registration in layers/stages/timings is unchanged and verified.

`r2-red.txt`: five new tests on the original runtime at 8d7c6b8b produced ten
assertion failures, before runtime edits (three MED probes plus LOW boundaries).
`r2-green.txt`: all 23 review tests passed in 0.583 s after corrections.

- MED-1 -> S25-R2-1 -> `test_other_sealed_execution_expectations_refuse`.
  Red: genuinely sealed same-envelope receipts with another command, image or
  baseline were accepted. Green: explicit caller-owned command/image/baseline
  inputs reject all three; omitting a retained baseline also refuses. Refused
  publication creates neither terminal nor private body.
- MED-2 -> S25-R2-2 -> `test_self_rehashed_forged_undo_refuses_without_mutation`.
  Red: forged executable EVIL bytes with recomputed hashes were returned.
  Green: compare the entire undo to `make_undo` recomputed from the verified S23
  envelope and checked BaseSnapshot before applying any in-memory delta. Missing
  trusted inputs refuse. Candidate/base and persistent result state stay intact.
- MED-3 -> S25-R2-3 -> `test_catalogue_reassignment_cannot_create_independence`.
  Red: moving the builder model's catalogue ownership accepted a same-provider
  reviewer. Green: builder provider/adapter/revision pins come from the captured
  registered run record; same captured provider refuses, ownership mismatch holds.
  `test_captured_builder_pins_survive_revision_changes` also checks retained pins,
  unknown captured provider -> held, and zero adapter calls.
- LOW-1/3 -> S25-R2-4 -> `test_request_binds_run_and_attempt` and
  `test_read_reverifies_patch_and_receipt_digests`: red -> green. Publication
  checks the target; read checks the retained request against the actual target,
  reconstructs and verifies the S23 envelope/patch, recomputes exact receipt bytes
  with S24's UTF-8 canonical encoding, and compares all artifact/result digests.
  Non-ASCII sealed bytes still read after S24 key-folder pruning. RS-D remains
  the keyed read authority; no current provider/receipt-store dependency is added.

No existing assertion expectation changed or was removed. Two assertions gained
trusted API arguments; exact old -> new adaptations and reasons: assertions.md.
S28 reviewer-authorship proof and summary-field routing notes: ../s25.md.

## Verification

`r2-metadata.txt` / `r2-verification-summary.json`: 12 named modules,
297 codex + 4 root tests pass; 25.861 s execution, 51.569 s aggregate workers;
metadata_errors [], failed_units [], budget_failures [], over_budget [].
Unmeasured unrelated budget debt/unchecked requirements in the partial selection
are not claimed as tested. The per-worker final output is retained in the summary.
The catalogue regenerated twice byte-identically; SHA-256 is in the summary.
`ruff check .` and `git diff --check` pass.

Named module worker seconds (includes harness overhead):
- tests.test_review_binding 0.946; tests.test_test_receipt 19.429;
- tests.test_s17c_provider_adapters 0.819; tests.test_result_publication 1.030;
- tests.test_publication_replay 1.472; tests.test_record_context 8.524;
- tests.test_deadlines_retention 8.439; tests.test_project_results 2.032;
- tests.test_history_service_upgrade 0.862; tests.test_legacy_history_compatibility 0.627;
- tests.test_lifetime_cap_guard 0.841; root:test_generate_test_metadata 6.548.

Runtime changes are confined to review_binding.py; no other runtime module,
ledger schema, stored reason enum, account op, key or storage location changes.
The format-1 summary payload now includes run/attempt and captured builder pins
in its request. Pre-correction unbound S25 payloads fail secure read_review;
RS-D read_result still retains and reads their original authenticated bytes.
Existing S25 custody copy/restore/upgrade/retention tests and the named RS-D
record/migration regressions pass. No full suite or --affected run was attempted.

## Primary socket reruns and integration

No socket reruns attempted in round 2. Carry forward round 1's required reruns,
in the primary's socket-enabled environment with a short clean TMPDIR, from
packages/codex-agents (prescribed durable PY):

```
TMPDIR=<scratch> PYTHONPATH=../../scripts COCOLO_SKIP_REAL_PODMAN=1 \
  ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest \
  tests.test_result_lifetime tests.test_result_read_api tests.test_history_api \
  tests.test_project_service tests.test_project_host_result tests.test_upgrade_handover
```

Create the short TMPDIR first. The previous round's result_lifetime socket
setup failure remains recorded below, not reported as passed. Primary should
run full affected checks only after taking the finished diff into its own
isolated checkout. Primary owns release digest/VERSION refresh and eventual
merge; after merge regenerate catalogue twice and rerun root metadata tests.
S28 must supply authenticated reviewer authorship before consuming any verdict
for landing, and route summary-stored S25 bodies through read_review. The module
stays dormant and enables no write children.

---

The following is the preserved round-1 historical handoff:

# S25 BUILD round 1 — ready for independent review, uncommitted

Branch feat/s25-review-binding from 0.8.77 / 9451a734, initially clean.
Builder rules, PLAN v2 S25/W6/GA-9, choice 16 SETTLED and d124.4 read.
No provider CLI, network or podman used; write children stay disabled.
No VERSION bump, release digest refresh, commit or .git mutation.

## Requirements and red -> green evidence

Requirements ../s25.md; IDs registered in tests/requirements/s25.json and generated
scripts/test-requirements.json; module registered in layers/stages/timings.

- S25-1: test_each_binding_mismatch_refuses,
  test_envelope_receipt_and_base_tamper_refuse,
  test_type_confusion_and_malformed_inputs_refuse.
- S25-2: test_provider_identity_is_catalogue_owned,
  test_same_provider_is_not_independent, test_no_other_provider_is_held,
  test_no_selected_reviewer_with_no_other_provider_is_held,
  test_finished_builder_need_not_still_be_enabled.
- S25-3: test_undo_is_exact_reverse, test_changed_undo_input_refuses,
  test_restart_keeps_all_records_and_retry_identity,
  test_crash_before_body_and_before_commit.
- S25-4: test_private_copy_restore_keeps_bundle_and_older_result,
  test_consented_upgrade_keeps_bundle_and_before_copy,
  test_body_cap_and_retention_allow_later_work.
- S25-5: test_dormant_shipped_and_inert.

red.txt: initial 13 tests red (14 missing-module errors, including a subtest).
red-boundaries.txt: two boundary cases red (binding bool/int equality, absent
reviewer with no other provider). red-validation.txt: malformed non-JSON binding
and disabled finished-builder identity red. Final green.txt: 16 tests green.
No existing assertion changed or removed: assertions.md.

Fixture corrections before green: real lease/context/holds for replay; exact
pre-takeover schema-21 layout for upgrade; original capture time on retries but
fresh capture for a later reservation; mutate a non-null undo value. Component
import guard caught a Git version probe from an inherited S24 test helper; replaced
that import with a local pure synthetic envelope and fake runner (no Git needed).

## Implementation and custody

New runtime codex_agents/review_binding.py, included in RUNTIME_FILES. Trusted
callers supply captured models, availability, current base, S24 receipt authority
and existing pre-reserved RS-D binding. Catalogue + installed adapter resolve
provider identity; same provider refuses as not independent; unavailable other
provider holds work plainly, including when no reviewer is selected. A finished
builder's provider need not remain enabled. This API supplies no authentication
or launch authority; S28 must connect it to trusted execution provenance.

One format-1 payload in the existing private result summary keeps the exact S23
envelope, sealed S24 receipt, bound review, exact inverse undo and original summary.
RS-D publishes all together; immutable prepared identity refuses changed retries;
a successor replays a final body after a crash. No partial bundle is readable.
Undo is an in-memory byte/mode delta, bound to base commit, patch digest and full
source/target manifests; adds/deletes/binary/mode-only cases round-trip. Excluded
verifier inputs stay outside the patch/undo. No filesystem landing/undo is exposed.
Negative review is valid custody, never landing permission.

NO ledger shape/schema, persisted reason enum, account/collector op, key or file
shape change. Return-value refusals are internal, not new stored reason codes.
RS-D's existing 1 MiB whole-body cap, live slots/bytes and original retention
(at most seven days) cover the bundle; the cap is in lifetime_caps.json. Oversize
refuses before publication; retiring a full-capacity slot permits later work.
Private copy/restore includes SQLite + private result files + external key and
keeps S25 and older plain bodies readable. Consent-only 21->23 upgrade keeps the
before-copy and exact body; ordinary predecessor open refuses without mutation.
Sanitized learning backups intentionally exclude private result bodies; they
are not private-custody backups. No separate archive/store was introduced.

## Verification (no tests left running)

Final metadata.txt: 16 review + 7 cap guard + 4 root metadata tests green,
metadata_errors [], failed_units [], no budget failure. Unit timings in
verification.json: test_review_binding ~0.9 s worker total; test_lifetime_cap_guard
~0.9 s; root:test_generate_test_metadata ~6.2 s. Catalogue regenerated twice,
byte-identical (catalogue.txt). ruff check . and git diff --check clean.

regressions.txt / regression-summary.json / regression-logs/: nine modules,
267 tests pass; 19.3 s batch execution / 51.171 s aggregate worker time including
the failed socket module. Passing module unittest seconds:
- test_test_receipt 44 tests / 19.032 s; test_record_context 27 / 8.394 s;
- test_publication_replay 40 / 1.059 s; test_deadlines_retention 36 / 8.169 s;
- test_project_results 46 / 2.095 s; test_s17c_provider_adapters 25 / 0.955 s;
- test_result_publication 14 / 0.889 s; test_history_service_upgrade 30 / 0.630 s;
- test_legacy_history_compatibility 5 / 0.304 s.

A mistake in regression selection included test_result_lifetime: it inherits
service_harness and attempted socket creation. The sandbox blocked the collector
endpoint; all 10 tests failed at service setup (2 shards / 1.774 + 1.767 s).
This is recorded as FAILED, not passed/skipped. No socket test was retried here.

## Primary reruns / decisions

1. Independent review by a different provider (Claude); this builder has not
   supplied the mandatory independent review or enabled any write path.
2. In the primary's socket-enabled environment, with short clean TMPDIR,
   COCOLO_SKIP_REAL_PODMAN=1 and the prescribed PY, run named modules:
   `tests.test_result_lifetime`, `tests.test_result_read_api`, `tests.test_history_api`,
   `tests.test_project_service`, `tests.test_project_host_result`,
   `tests.test_upgrade_handover`. Only result_lifetime was attempted here;
   remaining socket modules are listed for the primary, not claimed as tested.
3. Primary full affected run after taking this uncommitted diff into an isolated
   checkout. Release digest/VERSION bookkeeping stays with the primary; expect
   test_runtime_release's digest equality to need the intentional later refresh.
4. After merge regenerate the requirement catalogue twice and rerun
   root:test_generate_test_metadata per builder rules. No ledger schema step is
   needed for this change. S28 still supplies availability/execution custody,
   reservations, passing-test and approval checks, and eventual landing policy.

## Raw evidence removed (decision 1017)

18 raw evidence file(s) were kept in this folder (2026-11-28): green-initial.txt, green.txt, r2-green.txt, r2-red.txt, red-boundaries.txt, red-validation.txt, red.txt, regression-logs/1.log, regression-logs/10.log, regression-logs/11.log, regression-logs/2.log, regression-logs/3.log, regression-logs/4.log, regression-logs/5.log, regression-logs/6.log, regression-logs/7.log, regression-logs/8.log, regression-logs/9.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
