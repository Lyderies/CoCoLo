# S33f core integration

The current read-only core source was inspected and exercised in-process, with socket.socket blocked:
`~/Code/temp/orchestrator-child-liveness/.codex/orchestration/codex_agents/core_api.py`.
Its SHA256 and new captured replies are in core-contract.json. No core source was modified.

Existing methods now connected:
- routing.get is allowed for all five scopes. F5 loads the authoritative core table, not the setup draft.
- routing.set requires owner scope and a confirmation bound to the whole payload. Both first-run runtime
  setup and F5 call it off the UI goroutine, then ask the owner to confirm. Forbidden tokens and missing
  methods give plain failures. A lost write reply is uncertain and never automatically retried.
- health.get {include_capacity:true} supplies F5 limits/bottleneck through the same read used by F3.

Missing core reads/writers:
- settings.get remains method_not_found. The optional free-text summary is displayed when provided.
- No structured owner-ask rule or budget read exists. These entries explicitly say unknown/unavailable.
- No supported limit, owner-ask rule or budget writer/scope exists. F5 has no local policy writer and does
  not invent an API method or an authority level. Subscription-only screens show no money amounts.

Runtime first-run setup with no project/core saves only personal setup completion; routing is deferred
plainly to F5 after project setup. Legacy routing draft keys are preserved, but are not used as the
core's authoritative saved table. The old injected RoutingStore draft adapter remains for compatibility;
production startup uses the coreRouting marker and follows the real owner-scoped API path.

Personal preferences remain per-user, not project settings. A model without a preference-file location
can only show the original read-only API summary. No rendering path reads disk. Terminal and viewer
choices do not launch anything on selection; file actions use the chosen per-type viewer. The built-in
reader displays sanitized text and uses the existing verified private-copy boundary.

Round 2 ownership update: PLAN-0.4.0-v2.md has S33h “Core settings read” (decision 616), after
S33g/S36c, owning settings.get and read-only owner-ask rules/budgets. Limit and policy writers
remain TERM-19, deferred to backlog-050. No core file was modified in this round.
