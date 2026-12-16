# U21C2 assertion-change approval request

Status: PROPOSED ONLY; no existing assertion or fixture changed. Runtime implementation
is paused at the primary-approval boundary in the builder brief and
`~/Code/temp/orchestrator-child-liveness/BUILDER-RULES-0.4.0.md`:
“Never edit an existing test to fit the code. Obtain owner approval for any existing
assertion change or removal”. The brief specifically requires STOP for primary approval.

1. `packages/codex-agents/tests/test_golive_proxy_transport.py`,
   `TransportTests.test_invalid_upstream_certificate_refused_before_credentials`:
   old `self.credential.assert_not_called()` after upstream verification failure ->
   proposed credential hook called once before verification, upstream `send` still
   uncalled, no credential sent on failed TLS. Add separate before-upstream refusal
   coverage for both a hook returning None and a hook raising. Reason: U21C2-R4
   explicitly requires ANY refusing hook to open NO upstream connection; the current
   assertion encodes the opposite callback order. The test name should change to
   describe refusal before credential transmission rather than before hook invocation.
   The existing `U21-C4` statement also says “verified system-store upstream TLS before
   credentials”; primary must confirm that this means before transmission, and approve
   that wording clarification in `tests/requirements/s26-golive-u21.json`.

2. `packages/codex-agents/tests/test_golive_proxy_transport.py`,
   `TransportTests.test_ca_key_private_certificate_only_launch_plan_and_real_tls`
   and `test_native_listener_connect_tls_request_and_stop`:
   old `plan = self.transport.launch_plan()` succeeds without roots -> proposed
   supplying the complete checked workload roots, plus a new assertion that empty
   roots refuse. Preserve certificate-only, private modes, trust handshake and TLS
   verification assertions. Reason: U21C2-R2 forbids provisional empty-root plans.
   The shared `start_fake` fixture and all direct `start()` sites must also supply
   complete checked roots; empty-root start becomes a tested refusal. This changes
   accepted setup behavior even where no explicit assertion is written.

No inventory hashes or other assertions have been changed. Any later AST/hash pin
changes require their own exact old -> new record before mutation.
