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
