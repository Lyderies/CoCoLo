# S46r changed assertions and fixtures (old -> new)

Each change follows a decided requirement (owner decisions 1357, 1358, 1361; decision 670: tests may change when the
requirement changes, each change listed). No assertion was removed.

## Changed assertions

| Test | Old | New | Requirement |
|---|---|---|---|
| tests/test_routing.py `test_bounded_deterministic_verification_prefers_sol_high` (renamed `..._prefers_luna_high`) | medium-risk bounded deterministic verification routes `("gpt-6.1-sol", "high")` | `("gpt-6-luna", "high")`; the reason `bounded_deterministic_verification` is unchanged | RT2-REVIEW-5 |
| tests/test_routing.py `test_explicit_read_only_project_agent_mapping_preserves_policy_model` | medium-risk research exploration routes `("gpt-6.1-sol", "high")` | `("gpt-6.1-sol", "medium")`; every role, agent-type and agent-path assertion is unchanged | RT2-REVIEW-5 |
| tests/test_routing_risk.py `test_shipped_policy_carries_only_approved_risk_entries` | risk bands exist for `{coding, research, planning}` | `{coding, research, planning, verification}`; new checks: verification has only `bounded`, with only `low` and `medium` bands. Every earlier check stays | RT2-REVIEW-5 |
| tests/test_routing_risk.py `test_shipped_policy_routes_identically_over_the_cross_product` (RT-RX-21 golden) | fixtures/routing-shipped-policy-golden.json at base 2555b3d08 | regenerated. Exactly 42 of the buckets changed: `research/{low,medium}/{0,1,2}`, `research/shapes`, `verification/{low,medium}/{0,1,2}` and `verification/shapes`, under each of the three primaries. No coding, inventory, planning or security bucket changed, and no high or critical bucket changed. The file keeps its one-space style | RT2-REVIEW-5 |
| tests/test_routing_judgment.py `test_low_medium_judgment_routes_codex_first_per_family` | research exploratory/judgment low/medium expected `[sol high, sonnet high]` | `RESEARCH_BANDS`: exploratory low `[sol low, haiku medium]`, the other three `[sol medium, sonnet medium]`; coding and planning expectations unchanged; every route, risk-band and fallback check stays | RT2-REVIEW-5 |
| tests/test_routing_judgment.py `test_medium_complexity_review_reaches_the_banded_cell` | for every family, medium complexity routes the same as extreme | coding and planning unchanged. For research, medium complexity must equal its exploratory band and extreme its judgment band, because these now differ at low risk. The risk-band check stays | RT2-REVIEW-5 |
| tests/test_routing_judgment.py `test_confirmed_quality_failure_escalates_once_to_next_rung` | research retry `("claude", "claude-sonnet-5-5", "high")` | `(..., "medium")`: research now starts on sol medium, so the next rung on the unchanged research ladder is sonnet medium. The next-rung, attempt and required-ladder checks stay | RT2-REVIEW-5 |

Review note: after one confirmed quality failure, a research retry now lands on sonnet medium, where it used to land on sonnet high.
The ladder itself is unchanged.

The provider-candidate table test (`test_provider_candidates_match_the_approved_routing_table`) is unchanged: the shared
`verification.bounded` cell keeps gpt-6.1-sol high / claude-opus-5-5 high for high and critical risk. The cheaper choice is a
new low/medium risk band.

## Changed fixtures (test input, no assertion)

| File | Old | New | Why |
|---|---|---|---|
| tests/test_review_runner.py: the three spec fixtures (setUp, and the two fresh-install specs) | spec without `task` | adds `'task': {'type': 'code_review', 'risk': 'medium', 'reason': '', 'prior_findings': []}` | RT2-REVIEW-1 makes `task` required |
| tests/test_s35_health_spiral.py: the Round2Tests spec | spec without `task` | the same `task` object | RT2-REVIEW-1 |
| tests/test_learning_cli_host.py: `assigned`, `other_assigned` and `primary_assignment`; tests/test_learning_cli_records.py: the two `assigned` | the shared `assignment()` fixture (gpt-6.1-sol high) for a low-risk research task | the same fixture with `effort` set to `"low"`, matching the new route. The shared fixture is unchanged because about 40 other modules use it for other routes | RT2-REVIEW-5 |
| tests/test_contracts.py `assignment()` fixture | `"effort": "high"` for the low-risk research exploration task | `"effort": "low"`, the effort the shipped policy now routes for that task (assignments must match their route) | RT2-REVIEW-5 |

## Added cases (no assertion removed)

- tests/test_review_task_routing.py: the refusal list gains a security_review at medium risk and at low risk. A new test
  routes an accepted security review's worker and verifier child through the shipped policy, expecting
  gpt-6-astra high and claude-opus-5-5 high. `valid_block` gives security_review risk high (RT2-REVIEW-1 amended).

## Review round 1 (additions only, nothing removed or weakened)
- test_review_task_routing: new test_the_verify_step_refuses_a_task_changed_since_the_worker_step (RT2-REVIEW-3 amended).
- test_review_task_routing.test_each_job_type_reaches_its_intended_policy_cell: added family equality and an identity
  check of the chosen route object against routes.families[family][shape]; the first-candidate check is unchanged.

## Review round 2 acceptance corrections (additions only)
- tests/requirements/s46r.json RT2-REVIEW-3 statement extended (verify bound to the worker-step task).
- New tests: test_a_type_only_or_risk_only_change_is_refused_and_no_verifier_is_routed,
  test_a_missing_or_foreign_worker_task_record_refuses_the_verify_step.
