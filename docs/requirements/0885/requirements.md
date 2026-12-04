# 0.8.85 result fields (owner decision 1017 item 8)

Code-writing builder exception; work only in ~/Code/temp/cocolo-0885 on
fix/0885-result-fields, cleaned public base cd061472. No commit, install or version bump.

## Existing contract authority (read before tests)

Control sources below are in ~/Code/temp/orchestrator-child-liveness (read-only):
- PLAN-0.4.0-v2.md:8-13, 228, 868, 949: evidence-based lifecycle and VF lineage;
  this plan delegates the original VF details to PLAN-0.4.0.md.
- PLAN-0.4.0.md:384-409 (VF-1..6): providers receive the strict result schema;
  exact evidence fields, no usable output means refusal, schema tool grants no authority.
- PLAN-0.4.0.md:559-567 and 1216-1217 (H1d-2): a completed review states its
  verdict; a missing verdict must stop the review, never become an inferred pass.
- DESIGN-0.4.0-VF-schema.md:22-37, 47: both providers use the same strict schema
  conversion; the full assignment/evidence validator remains authoritative.
- OWNER-DECISIONS-0.4.0.md:195,198 (840,836): provider schema compatibility needs
  a live probe; stripping unsupported keywords must not weaken runtime validation.
- OWNER-DECISIONS-0.4.0.md:23 (1017.8): repair this systematic missing-fields defect.

R0885-RESULT: A bridged security reviewer or verification worker receives a strict
schema requiring an explicit, non-null semantic_verdict, matching result-preflight
and validate_result. Positive and negative completed reviews validate with exactly
one evidence entry per required criterion. Missing/null verdicts and missing/duplicate
evidence remain refused with the existing plain contract reason. Non-review legacy
results and published/stored result shapes remain compatible. Both providers share
the launch schema rule; provider/model routing is unchanged.

## Reproduction boundary

The two allowed saved review packets have security-review assignments, gpt-6-astra
routes, explicit verdicts in their preflight templates, and dispatch failures with
missing_required_fields. Their raw answers are unavailable in these files. Under
the strict schema all seven common required fields must be present; semantic_verdict
is optional in the published schema, made nullable by strict_output_schema, then
dropped by remove_optional_nulls. validate_result refuses a completed review lacking
it. This is a source-proven contract mismatch and a fake-client reproduction, not
a claim to have inspected either private raw answer.

The source chain (under packages/codex-agents/native-package/.codex/orchestration/):
- schemas/result.schema.json:7-15 requires seven common fields; line 20's
  semantic_verdict enum is outside that required list.
- codex_agents/bridge.py:1109-1110 wraps optional fields in anyOf(value, null).
- codex_agents/adapters/codex.py:162,189 sends that strict schema with --output-schema;
  bridge.py:1316-1359 sends the preflight template and the instruction never to leave
  the verdict null. The prompt is stronger than the provider schema.
- adapters/codex.py:325 normalizes optional nulls through bridge.py:1143;
  contracts.py:1015-1023 then refuses a completed review with missing/null verdict.
  All evidence entry fields are already required in the schema; missing criterion
  coverage and duplicate criterion entries have different validator reasons.

The fix is at bridge.py:1450-1458: add semantic_verdict to a copy's required list
before strict conversion for the same review-role predicate the validator uses.
Both adapters and preparation pass the assignment. The original schema used for
normalization, published schema, result-preflight, validator, and routing are unchanged.
