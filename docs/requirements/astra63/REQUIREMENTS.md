# Astra 6.3 routing (0.8.91)

- AS-1: The model catalogue includes `gpt-6.3-astra` for codex, alias `codex-host-v1`, efforts low, medium, high, xhigh, max, and read-only mode.
- AS-2: Every current routing-policy pick, baseline, candidate, and alternative using `gpt-6-astra` uses `gpt-6.3-astra`. D1361 governs effort and cell changes, including security Astra high to 6.3 Astra medium.
- AS-3: `gpt-6-astra` remains valid in the catalogue and all existing schema enums; the learning-candidate, learning-grader-calibration, and learning-outcome schema enums also accept `gpt-6.3-astra`.
- AS-4: Production router candidate and route_task decisions select `gpt-6.3-astra` wherever the policy previously selected `gpt-6-astra`.
- AS-5: Release 0.8.91 updates VERSION, CHANGELOG, and the runtime release digest while retaining 0.8.90; generated requirement metadata is byte-stable over two runs.
- AS-6: Every review job type reaches section 5's Claude and Codex first choices at every applicable risk through the production router; verifier stays on the other provider and at least as strong for confirmation, code, design, and security reviews. Amended by D1768 (owner, 15 Dec 2026): the bounded_research Claude first choice is claude-sonnet-5-5 high (was claude-haiku-5-5 high); see docs/requirements/109 109-Q.
- AS-7: Retired Codex models remain readable in catalogue and schema enums, but no policy pick, candidate, alternative, or ladder selects them; gpt-6.2-sol is known and selectable.
- AS-8: Opus and Astra start only design and security reviews and the existing hard end-to-end coding cell; elsewhere they are escalation rungs.
- AS-9: Verified failure escalation follows section 5's next tier where policy ladders exist.
- AS-10: Learning candidate protection derives every hard end-to-end model, including legacy models, from the policy/catalogue without a hard-coded model name.
