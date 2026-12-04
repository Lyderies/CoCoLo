# Status

Implemented, uncommitted on fix/0885-result-fields at cleaned public base cd061472.
No VERSION bump. No existing assertion changed; see assertions.md. Live acceptance
and native lifecycle checks remain unproven in this sandbox.

## Red before implementation

R0885-RESULT: tests.test_review_verdict_required ran 9 tests in 0.392 s, with five
failing subcases. FAKE_CHILD emitted a schema-valid null verdict on the exact
gpt-6-astra launch. The real parser removed it; validation/fencing reported
missing_required_fields, naming semantic_verdict. The new assertion that a review
launch must not offer null failed, as did both providers' review-role launch checks.
Positive, negative, blocked and evidence-refusal guards already passed.

The fixture subprocess runs FAKE_CHILD with real adapter arguments, strict schema,
stdin and output-file parsing. Only process supervision is replaced with a bounded
subprocess runner: sandbox process enumeration is unavailable. This is result-contract
evidence, not a claim of native supervision or live-provider proof.

## Final green checks (all through the required run-tests.sh)

Command prefix: ~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh
~/Code/temp/cocolo-0885 fix/0885-result-fields

| Suite and named modules | Tests | Seconds | Result |
|---|---:|---:|---|
| codex tests.test_review_verdict_required tests.test_result_diagnostics tests.test_bridge.StrictSchemaTests tests.test_contracts tests.test_prompt_stdin tests.test_s40_standard | 159 | 25.953 | PASS |
| root test_generate_test_metadata | 8 | 7.594 | PASS |

The final module run includes all six R0885-RESULT checks: the null-verdict fake
reproduction now passes; correct positive/negative/blocked reviews validate without
repair; both providers require explicit review verdicts; legacy non-review and failed
review shapes still work; missing/duplicate evidence is refused; metadata_errors is [].
An earlier 116-test subset passed in 4.531 s before the final metadata/legacy guards.

Catalogue regenerated twice, byte-identical SHA-256
c05d8239826e6990661f9acb01270b335652f260ae032ca9b1e2673930e7992c.
Existing module/stage/layer registrations retained; the new requirement is registered
in tests/requirements/0885.json and scripts/test-requirements.json. Ruff check . and
git diff --check pass. All written durable text uses ~ for the home directory.

## Checks attempted but not green

| Suite and named modules | Tests | Seconds | Observed limitation |
|---|---:|---:|---|
| codex tests.test_review_runner tests.test_review_runner_provenance tests.test_s40_standard | 88 | 8.346 | 13 failures, 23 errors: review_state_unavailable before dispatch; wrapper TMPDIR is under the /tmp symlink, refused by CollectorPaths |
| codex tests.test_codex_preparation tests.test_codex_verifier_preparation | 34 | 7.403 | 34 errors: sandbox denies ps and Unix-socket bind |
| codex tests.test_claude_structured_output | 13 | 5.627 | 14 failing subcases and 14 errors: process_tracking_unavailable and denied ps cleanup |

No assertion or security guard was weakened to bypass those limitations. Native
checks must be rerun outside this sandbox; review-runner checks also need a canonical
non-symlink temporary path in the approved harness. No full/--affected run was launched:
the task permits only named modules through run-tests.sh. No stored format/reason-code
change was made, so backup/restore/migration vocabulary modules are unaffected.

One real codex exec probe was attempted using the fixed adapter's exact strict schema,
gpt-6-astra/high and a tiny arithmetic review prompt; exit 1, permission_denied,
0.037 s. No result, no retry, no credentials copied, no private CoCoLo state inspected.
Schema digest and the scrubbed record are in live-probe.md. This is not live acceptance.
The two historical raw answers remain unavailable in the permitted packet files;
the demonstrated root defect is the provider-schema/validator mismatch.

## Changed files

Under packages/codex-agents/native-package/.codex/orchestration/codex_agents:
bridge.py, adapters/codex.py, adapters/claude.py, codex_preparation.py.
Tests: packages/codex-agents/tests/test_review_verdict_required.py.
Registration: tests/requirements/0885.json, scripts/test-requirements.json.
Documentation: NATIVE-LAUNCHES.md and docs/requirements/0885/{requirements.md,
assertions.md,STATUS.md,live-probe.md}.
