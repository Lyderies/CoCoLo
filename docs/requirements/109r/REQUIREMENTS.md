# 109r: review model table, worker/verifier reliability (D1797, owner decision answering Q1797, 15 Dec 2026; product change, local package 0.8.109)

Measured over review runs 12-15 Dec: Codex gpt-6.3-astra as WORKER returned no usable result in 11 of 35 runs (6 of 6 on
high-risk security reviews on 15 Dec) but 0 of 77 as VERIFIER; claude-haiku-5-5 as worker on research failed 4 of 6.
This amends AS-6 (astra63) and 109-Q (docs/requirements/109).

- 109R-1: A security review (review task.type security_review, always high risk; policy cell
  provider_candidates.security.default) routes Claude claude-opus-5-5 at effort high as the WORKER and Codex
  gpt-6.3-astra at effort medium as the VERIFIER (one of each provider kept). The Claude Opus worker is the first
  candidate of the cell; the Codex Astra candidate stays second. The verifier cell verification.by_cell
  security.default keeps both provider entries (codex gpt-6.3-astra medium, claude claude-opus-5-5 high). On a Codex
  client older than 0.177.0 the Astra 6.3 verifier still falls back to gpt-6-astra (rule 0.8.92, CC-1); the
  fallback keeps the verifier floor and independence.
- 109R-2: No research cell routes claude-haiku-5-5 as a worker. Policy cells provider_candidates.research.bounded
  (claude entry) and risk_candidates.research.exploratory.low (claude entry) route claude-sonnet-5-5 instead, at the
  same effort (high, medium; Sonnet accepts both).
- 109R-3: Every other model-table cell is unchanged, including inventory, verification, coding, planning, the
  research judgment and bounded_research cells, the Codex routes (routes.families, including security.default
  gpt-6.3-astra medium) and the escalation ladders. No schema sent to a provider changes.
