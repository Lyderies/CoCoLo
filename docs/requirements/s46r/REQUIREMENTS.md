# S46r: review routing by job type (RT-2, RT-3; owner decisions 1357, 1358, 1361)

Source: control project PLAN-0.4.0-v2.md S46r, RESEARCH-0.4.0-model-routing-deep.md section 5,
ANALYSIS-0.4.0-plan-vs-routing-evidence.md part (c). Before this change learning-review routed every review as family
`security`, risk `high` (review_runner.task), so every review got the strongest worker and verifier.

- RT2-REVIEW-1 A learning-review spec carries a required `task` object with exactly `type`, `risk`, `reason` and
  `prior_findings`. `type` is one of: lookup, summary, bounded_research, open_research, confirmation, code_review,
  design_review, security_review, verification. `risk` is low, medium or high. `reason` is a string, non-empty when the type is
  security_review or design_review or the risk is high. `prior_findings` is a list of non-empty strings, non-empty for a
  confirmation. A security_review is always high risk: its verifier child is routed by risk, and below high it would fall
  from claude-opus-5-5 high to claude-sonnet-5-5 medium (found while preparing the review; before S46r every review was
  high risk). Anything else is refused as review_invalid_spec before any step.
- RT2-REVIEW-2 The worker task's family, operation, complexity, ambiguity, context breadth and acceptance fields come from the
  job type's fixed row, and its risk from the spec; no review is fixed to security or high risk.
- RT2-REVIEW-3 The verifier task names the worker's family (verification_for_family) and carries the spec's risk, so the
  policy's risk-banded verifier applies. The verify step takes the job type and risk only as recorded at the worker step:
  if the spec's task at verify would build a different worker task than the saved one, the step is refused
  (review_task_changed) before any verifier is routed (review round 1, gap a).
- RT2-REVIEW-4 Through the shipped policy and the real router, each job type reaches its intended policy cell; a confirmation
  and a security review route to different models; a security review keeps the strong security route.
- RT2-REVIEW-5 Shipped policy cells changed (D1361, evidence-favoured first choice): verification bounded at low and medium risk
  (new risk bands) -> gpt-6-luna high, claude-haiku-5-5 high; research exploratory low -> gpt-6.1-sol low, claude-haiku-5-5 medium; research exploratory medium and
  research judgment low/medium -> gpt-6.1-sol medium, claude-sonnet-5-5 medium. Security, high-risk and critical routes unchanged.
- RT2-REVIEW-6 The review_invalid_spec next step names the task object and its allowed types.

Out of scope (own steps): retired model ids gpt-5.6-sol and gpt-6-sol (S46r2, needs a live client probe, RT-17); the per-run
evidence record (S45e); a review-specific Claude role (the coding family's role text says "patch"; the role is read-only and the
assignment prohibits changes).
