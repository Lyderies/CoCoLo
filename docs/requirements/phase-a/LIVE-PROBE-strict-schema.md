# Live provider probe: strict-schema gate (probe rule, decision 836) — 2026-12-04
Client: codex-cli 0.169.0, model gpt-6.1-sol, read-only, by the primary (real sign-in, no copied credentials).
1. result.schema.json through bridge.strict_output_schema: strict_schema.accepts_strict_schema = True; real Codex accepted it with
   --output-schema and returned a schema-valid object (exit 0):
   {"assignment_id": "main", "status": "completed", "execution_state": null, "semantic_verdict": null, "admission_state": null, "retry": null, "summary": "", "artifacts": [], "evidence": [], "unverified_claims": [], "remaining_risks": [], "usage": null}
2. Same schema plus a 'not' keyword: accepts_strict_schema = False; real Codex refused it (exit 1):
   Invalid schema for response_format 'codex_output_schema': 'schema.properties.assignment_id.not' is not permitted when strict is true.
Verdict: the shared rule set and real Codex agree on the schema CoCoLo sends and on the 836 refusal.
