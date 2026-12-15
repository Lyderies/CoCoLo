# 109r assertion changes (owner approval: Q1797, D1798 covers the model-table change; version bump is mechanical)

Table change (security worker Claude Opus high, verifier Astra 6.3 medium; research Haiku -> Sonnet), old -> new:
- test_review_task_routing test_security_worker_uses_runnable_astra_for_resolved_client: worker codex astra medium -> claude opus high; the Astra (client-version fallback) assertion moved to route['verifier'].
- test_review_task_routing (worker alternatives test): setup sorts the security candidates codex-first so it still exercises the Codex worker's alternatives (the shipped cell now starts on Claude); assertions unchanged.
- test_review_task_routing confirmation-vs-security: security worker codex astra -> claude opus high; verifier opus high -> astra medium.
- test_review_task_routing accepted security review: worker astra -> opus; verifier opus -> astra.
- test_review_task_routing shipped cells: research exploratory low claude haiku medium -> sonnet medium; security default order (codex, claude) -> (claude, codex).
- test_routing shipped table: research bounded claude haiku high -> sonnet high; security default order flipped.
- test_routing_judgment: research exploratory low haiku -> sonnet; security worker/verifier swapped (worker opus high, verifier astra medium).
- test_routing_risk ShippedVerifierBand: security worker/verifier swapped; the verification-for request now names provider claude (the worker) and shape default instead of provider codex.
- test_route_exhausted_open: security route provider codex astra -> claude opus high; the client-version Astra model is asserted on route['verifier'].
- fixtures/routing-shipped-policy-golden.json: regenerated cells for the same two table changes.

Version bump 0.8.108 -> 0.8.109 (mechanical, not final; primary redoes it on the merged batch): test_runtime_release, test_s47d_claude,
test_upd0888_older_install_bytecode (version literal, last-N release list, added pin that 0.8.108 digest is kept and differs from current),
test_b4t_takeover_store (floor), test_b4t_native_p69 (floor literals, docstring/text).
