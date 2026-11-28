# S33c core reads — in progress

Accepted before tests/code: TERM-6/7/8/9/17, d258 and d309 (PLAN-0.4.0-v2.md S33c T3).
Existing runs.list and usage.get expose the runner's real report projections; preserve their contracts.
Missing read: opt-in health.get {include_capacity:true} extension (existing read scope), bound to the startup project/state root, using the same capacity_report_client as learning-status. Return plain bottleneck reasons and pending preparation cleanup warnings, unknown if unavailable. Never start services, change records or run cleanup from this read.
No record/schema change. No pre-existing assertions changed. Initial new-test API invocations used capacity.get; changed to health.get include_capacity before final validation to preserve the existing exact method-set assertion. Socket tests reserved for primary; uncommitted handoff.

## Ready for primary native socket checks — uncommitted

health.get {include_capacity:true} adds capacity, bottlenecks and warnings; the no-parameter reply and exact method
set remain unchanged. Same read authority for read/agent/orchestrator/confirm/owner. Uses learning-status's
capacity_report_client, bound by --project and optional --state-root at startup. Unbound/unavailable is unknown.
Cleanup stays with the existing service retry/backoff engine. The read neither starts a service nor changes a
record. New warning codes are reply-only: no persisted schema/record/account/collector/reason-code change.

Evidence:
- RED.log: 3 missing-interface errors before implementation. GREEN.log: all 3 focused tests green (~0.2–0.3 s),
  proving every read scope, plain bottlenecks, pending/cleared warning, and unavailable/unbound unknown.
- CHECKS.log: new suite + runner usage + runner records backup/restore/legacy upgrade + root metadata;
  17 tests; module times 0.3 + 0.6 + 1.0 + 6.5 s; metadata_errors=[] and failed_units=[].
- INPROCESS.log: 14 original read and exact method/scope assertions pass unchanged, 0.083 s. Only transport
  setup/client construction replaced in check_inprocess.py; socket.socket fails if attempted.
- RUFF.log: repository ruff clean. Requirements regenerated twice byte-identically (cmp exit 0); TERM-8/TERM-9
  and codex:tests.test_s33c_core_reads registered in all module/requirement registries.
- No import-time persistence I/O added. No baseline assertion or snapshot changed. No .git writes/commits.
- Terminal capture re-captures this exact real core. Disposable project records feed real learning-report
  functions and an actual read-only usage CLI comparison. Capacity's service boundary is replaced only to
  prohibit sockets; real store capacity counts remain in the fixture.

Primary socket checks (not attempted here), from repository root with short TMPDIR and clean environment:
COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=scripts ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_core_api_reads --module codex:tests.test_core_api_terminal --module codex:tests.test_core_api_round4
Also reserve core transport/security/reconnect modules: test_core_api_transport, test_core_api_hardening,
test_core_api_events, test_core_api_talk_control, test_core_api_round3/round5/round6 and root:test_e2e_core_api.
No full suite is running. No permission exception is needed; the original exact method-set pin is intact.
