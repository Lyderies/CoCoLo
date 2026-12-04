# Live provider probe: review result schema with a required verdict (probe rule, decision 836) — 2026-12-04
codex-cli 0.169.0, model gpt-6-astra (the model that failed twice), read-only, real sign-in used as-is, by the primary.
Schema: codex_schemas(result.schema.json, assignment role codex_agents_verification_worker): semantic_verdict is now a required enum
(no null branch): {"enum": ["pass", "ready", "ready-with-corrections", "not-ready", "blocked", "reject", "not-applicable"]}
Result: exit 0, Codex accepted the schema; returned semantic_verdict = "pass" with all 12 fields.
Verdict: the fix holds on the real provider; before it, 2/2 CoCoLo runs ended invalid_result / missing_required_fields.
