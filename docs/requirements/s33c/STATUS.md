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

## Round 2 accepted requirements (decision 590; before new tests/code)
TERM-9.R2.STARTUP: real argv through main reaches checked capacity; failures include a plain reason.
TERM-9.R2.CACHE: one core-wide bounded 8-second cache includes failed reads, enrollment reused across refreshes for the same routing binding, no proof per poll; stop releases enrollment.
TERM-6.R2.SNAPSHOT: report reads identify saved snapshots and their last report time (legacy fallback: state record mtime), without claiming liveness.
Terminal also owns TERM-7.R2.MODELS/UNKNOWN, TERM-6.R2.CLI/KEYS and TERM-9.R2.LIMIT as described in its STATUS.md.

## Round 2 ready — uncommitted

- TERM-9.R2.STARTUP: `test_main_real_argv_reaches_checked_project_and_real_capacity` red unknown -> real store capacity,
  via actual main argv, canonical project check and fake routing hint; capacity_report_client is never patched.
  `test_capacity_failure_has_plain_content_free_reason` red missing capacity_reason -> plain, content-free reason.
- TERM-9.R2.CACHE: `test_capacity_cache_shared_bounded_and_failures_cached` red 30 reads -> 1 across three sessions;
  expiry at 8 seconds, failures cached and recovery verified. `test_core_reuses_enrollment_across_refreshes_and_releases_on_stop`
  red 5 proofs for 5 polls -> 1; two actual service exchanges use one enrollment. Enrollment is released on stop.
  `test_failed_enrollment_is_retried_after_cache_expiry` red 1 enrollment -> 2 after failed enrollment then recovery.
  Existing service protocol requires a fresh single-use proof for each actual refresh, never reused as authentication;
  cached health calls create none. Unconsumed proofs are withdrawn in finally, including after a delivered request.
- TERM-6.R2.SNAPSHOT: projection metadata says saved snapshot, scope and when; runner stores report_saved_at separately
  from later state updates. Legacy records label their fallback time as state record saved. Both core projection and
  runner timestamp tests red missing fields -> green. This is one additive state field; no database/schema/reason-code change.
- R2-RED.log / R2-RUNNER-RED.log / R2-RECOVERY-RED.log retain the actual failing assertions before each fix.
- R2-CHECKS.log: S33c, runner usage, runner backup/restore/legacy records and metadata; 24 tests, 7.0 s;
  metadata_errors=[]; failed_units=[]. R2-INPROCESS.log: 41 original core read, terminal, method-table and scope tests,
  0.103 s, with only transport setup/client construction adapted; socket.socket forbidden.
- R2-RUFF.log: repository lint passes. R2-requirements-proof.txt: catalogue regenerated twice byte-identically.
- No baseline assertion changed/removed; no provider CLI, live service, database fallback, import-time I/O or .git write.
  The terminal fixture was re-captured against this exact core, including actual in-process orchestration-report CLI.

Primary native socket checks remain the commands/modules listed above; sandbox-safe core assertions already pass.

## Round 3 accepted requirements (MED-3; before new tests/code)
TERM-9.R3.FLIGHT: capacity refresh is single-flight at expiry, including unavailable results; concurrent
callers wait within their own deadline or receive the previous cached value. Waiting never starts another refresh.
TERM-9.R3.PROOFS: every capacity call owns its proof cleanup list, including when enrollment is reused;
one caller finishing must never withdraw another caller's unsent proof.

## Round 3 ready — uncommitted; primary checks the diff

- Confirmed Round 2 MED-3 at f5320fce. R3-RED.log records eight service calls for eight concurrent
  callers at expiry (both success and unavailable refreshes), and first-call cleanup withdrawing the
  second caller's unsent proof. The deadline regression initially records the missing deadline argument.
- Refresh now uses a dedicated lock, rechecks the shared cache after acquiring it, and publishes
  capacity and its plain failure reason together. Lock waits use the caller's monotonic deadline,
  reserving 10 ms to format the previous cached value if the refresh is still running; a waiter never
  starts a second refresh while the first is in flight. The eight-second failure cache remains intact.
- Each capacity invocation creates its own cleanup list in a ContextVar. A retained enrollment resolves
  that list when it creates a proof, and each withdrawal closes over only that list. The context is
  restored in finally. Enrollment reuse and single-use proofs are preserved, without shared cleanup state.
- R3-GREEN.log: all 12 S33c tests pass, including eight callers -> one refresh for success and failure,
  short-deadline fallback to the previous value, and overlapping proofs on first enrollment and reuse.
- R3-INPROCESS.log: 41 existing core read/terminal/method-table/scope assertions pass unchanged (0.104 s),
  with socket.socket forbidden by the established in-process adapter.
- R3-CHECKS.log: package S33c module (12) + root metadata module (5), 17 tests;
  metadata_errors=[], requirement_failures=[], failed_units=[], no budget failures.
- R3-RUFF.log: repository lint passes. R3-requirements-proof.txt records deterministic catalogue
  regeneration and preservation of every existing S33c test/helper method body.
- Primary inspected the diff; no additional review round or native socket checks. No existing assertion
  changed, no provider/service launched, and no .git write or commit. Terminal fixture recapture, if
  desired for its source hash, remains with the primary's terminal workspace.

## Raw evidence removed (decision 1017)

17 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): CHECKS.log, GREEN.log, INPROCESS.log, R2-CHECKS.log, R2-GREEN.log, R2-INPROCESS.log, R2-RECOVERY-RED.log, R2-RED.log, R2-RUFF.log, R2-RUNNER-RED.log, R3-CHECKS.log, R3-GREEN.log, R3-INPROCESS.log, R3-RED.log, R3-RUFF.log, RED.log, RUFF.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
