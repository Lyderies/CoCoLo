# S33c T3 — in progress

Authority: PLAN-0.4.0-v2.md S33c T3, PLAN-0.4.0-terminal.md TERM-6/7/8/9/17, owner decisions 258 and 309.

Accepted requirements, before tests/code:
- TERM-6: F2 shows runs.list report counts, distinct from CoBit activity; same records as learning-orchestration-report.
- TERM-7: F3 renders usage.get extra's exact learning-usage-report window, provider/model token counts and completeness; unreadable values are unknown.
- TERM-8/d309: plain health reasons and a warnings list retaining pending preparation cleanup until removed; no client cleanup/retry logic.
- TERM-9: core capacity counts/limits, bottleneck reasons and unknown when unavailable.
- TERM-17: screens read only the core API; capture real core replies in-process.

No existing assertion may change. Socket tests are reserved for primary. Changes stay uncommitted.

## Ready for primary native socket checks — uncommitted

Implemented TERM-6/7/8/9/17: report counts separate from CoBits; exact windowed usage per provider/model;
partial/unknown token semantics; health reasons; capacity/limits/bottlenecks; pending preparation warnings that
clear when the core reports removal; bounded keyboard/wheel scrolling. No provider CLI or local record read runs
in the client. Older cores retain their existing unit/usage summaries; new cases use real captured replies.

Evidence:
- RED.log: three initial T3 failures on the original terminal. BOUNDARIES-RED.log, STORES-RED.log and SCROLL-RED.log
  expose unreadable-data and scroll-boundary failures before their fixes.
- GREEN.log: all six TestS33c tests plus the extended existing recursive contract check pass (0.154 s).
- REGRESSION.log: 107 socket-free tests selected, 4.321 s; RACE.log: same, 7.029 s, no races. Existing accepted
  baseline skipped superseded tests remain. Original snapshots and assertions are unchanged.
- Host-tool failure shims: zero attempts in both regression runs. No OS sockets opened. gofmt/diff check clean.
- Core fixture re-captured from the package worktree; usage oracle compared with the actual windowed CLI.
  The fixed disposable digest key makes report rows reproducible.
- Baseline assertions changed/removed: none. round2_test.go only adds five captured-reply fixture-setup lines.

Primary: the 83 reserved Go tests are in socket-tests.txt. Run with host-tool shims retained:
python3 docs/s33c/check_go.py --sockets
python3 docs/s33c/check_go.py --sockets --race
Without --sockets, that script reproduces the sandbox-safe selection. It creates only gitignored .gocache state.
Package native socket suites/commands are in its docs/requirements/s33c/STATUS.md. No full suite is running.

Core read added: health.get {include_capacity:true}, existing read scope; no new method/persisted record shape.
Start the core with --project and optional --state-root to bind its diagnostic source. No permission exception is
needed: the health extension preserves the original exact method-set assertion.

## Round 2 accepted requirements (decision 590; before new tests/code)
- TERM-9.R2.STARTUP: main(real argv) reaches real capacity through the checked project path; failed diagnostics carry a plain visible reason.
- TERM-9.R2.CACHE: all read sessions share one bounded 8-second capacity cache, including failures; enrollment is retained for the core binding and removed on stop; polling creates no per-call proof files.
- TERM-7.R2.MODELS: F3 alone permits sanitized usage model names; new report data cannot expose names on Home/details/CoBit.
- TERM-7.R2.UNKNOWN: real usage:"unknown" is explicit; a single unreadable report source is labeled partial.
- TERM-6.R2.SNAPSHOT: F2 counts and F3 usage are labeled saved snapshots with when, never asserted current after a stopped runner.
- TERM-6.R2.CLI: count capture also executes learning-orchestration-report main in-process and compares its runs.
- TERM-6.R2.KEYS: strip control characters from count keys and use plain labels for active runs and observed time limits.
- TERM-9.R2.LIMIT: an explicit null limit means "no limit set"; absent/unreadable limit remains unknown.

## Round 2 ready — uncommitted

Decision 590 implemented without changing any baseline assertion (including s33c_test.go:89 and FIX-4).
New tests are in s33c_round2_test.go; requirement-first declarations above predate the red runs.
- TERM-7.R2.UNKNOWN -> TestS33cR2RealUnreadableUsage / PartialSource: red -> green for the real usage:"unknown"
  wire shape and one unreadable source; missing values stay unknown and partial numbers are labeled.
- TERM-7.R2.MODELS + TERM-6.R2.KEYS -> TestS33cR2ModelIsolationAndCountControls: control/model-bearing count key
  red -> cleaned copy; sanitized model names remain visible on F3 only; Home/details/CoBit are checked together.
  Count labels say "started child runs" and "time limits reached"; count values are never summed or dropped.
- TERM-6.R2.SNAPSHOT -> TestS33cR2SavedReportWhenAndScope: red -> saved snapshot / not current / when;
  F2 explicitly says this orchestration. Exact report time comes from the core; legacy state mtime is labeled.
- TERM-6.R2.CLI -> TestS33cR2CountCLIOracle: red missing CLI oracle -> actual learning-orchestration-report
  main invoked once in-process, at only a fake service boundary backed by the same real store, with equal runs.
- TERM-9.R2.STARTUP/LIMIT -> TestS33cR2CapacityReasonAndNoLimit: red -> plain core failure reason and explicit
  null limit shown as "no limit set"; absent/unreadable limit stays unknown. Package main(real argv) tests
  additionally prove this startup path reaches capacity_report_client and real store capacity.
- R2-RED.log records all six new tests failing before changes; R2-GREEN.log records all S33c tests green.
  R2-SANDBOX.log: full socket-free Go selection passes (~4.2 s), zero host-tool shim attempts.
- R2-FULL.log: requested go test ./... attempted under failure shims; 83 native Unix-socket tests are blocked
  (81 sandbox bind denials, 2 Darwin socket path-length failures), not asserted green. Primary list remains
  socket-tests.txt; use short test paths for native checks. Command:
  python3 docs/s33c/check_go.py --sockets
- R2-CAPTURE.log verifies this exact core hash and repeated report-read/oracle equality. Confirmation/write
  IDs remain fresh random values. Re-captured fixture includes projection metadata and capacity_reason.
  fakecore_test.go and round2_test.go add only fixture transport data for the new usage reply; assertions unchanged.
- Package: S33c + runner usage/records + metadata = 24 tests, 7.0 s; original core API in-process checks = 41,
  0.103 s; ruff clean; metadata_errors=[]; failed_units=[]; requirements regenerated twice byte-identically.
- Core extension remains health.get {include_capacity:true}, existing read scope; no new methods/scopes.
  Cache holds one result (including errors) for 8 seconds across sessions. Enrollment survives successful
  refreshes, is retried after a failed refresh, and is released on stop. Polls create no proofs; actual
  service refreshes still require fresh single-use proofs and withdraw any unconsumed proof on return.
No real tools/providers/services, no .git writes, no commits. No full test run remains in flight at handoff.
