# S33h status

Micro round 3 — decision 646: all non-socket Go tests pass, uncommitted.
The sole Go expectation change is TestS33hReadOnlyCoreSettings 75% -> 80%; all
other test bytes, production code and fixtures are unchanged this round.
assertions.md and ASSERTIONS-round3.log record the authorized old -> new.

REGRESSION-round3.log: full non-socket go test ./... passes (4.989 s Go / 5.610 s
wall), with offline Go, local cache and host-tool failure shims; shim attempts [].
METADATA-round3.log: all existing requirement mappings retained, every mapped test
and authority file exists. gofmt and diff whitespace checks pass (LINT-round3.log).
The package S33h/read/scope checks (22), full in-process core-API selection (270),
and registered S33h/metadata modules (8 + 5) all pass; see its round-3 evidence.
45 package and 84 terminal native socket cases remain deferred to primary.
No sockets, provider CLI, .git writes, commits, VERSION/digest changes or tests
left running. Historical round-2 failures below are superseded by decision 646.

Micro round 2 status (historical) (base 9c742ea): implemented and uncommitted;
**one preserved old expectation still fails**.
SAFE_NAME and core secret checks accept writer-valid kinds (up to 40), with no
provider deny-list. Invalid entries are omitted individually; local and core
omission counts are shown together. F5 says the engine reserve is fixed at 80%
in this version. Only running goals get "The goal may ask..."; other known states
are named and the list remains readable. Health-limit wording is unchanged.

Evidence:
- RED-round2.log -> GREEN-round2.log: two initial regressions fail -> pass;
  the final focused run also includes TestS33hRound2CapturedSettings (three pass,
  0.940 s wall). Real captured API -> snapshot -> F5 verifies hyphenated/uppercase
  kinds, partial lists/counts, stopped/draft wording and fixed reserve.
- REGRESSION-round2.log: full non-socket go test ./..., 5.044 s Go / 5.585 s wall,
  fails only TestS33hReadOnlyCoreSettings's unchanged "75%" assertion. That value
  is ignored by the engine; the screen now correctly shows fixed 80%. All other
  tests pass. Every run uses .gocache GOCACHE/GOTMPDIR, offline Go and failure
  shims; every host-tool shim log is empty. Native sockets remain excluded.
- CAPTURE-round2.log / round2-core-replies.json / FIXTURE-AUDIT-round2.log: seven
  current settings cases match this exact core SHA; all 46 unrelated cases and
  report oracles are unchanged. Reproduce with the durable Python:
  `python -B docs/s33h/capture_round2.py`. Original run_capture.py/capture_settings.py
  retain their superseded 75% assertion, unchanged, as historical evidence.
- requirements.json registers the three new tests under S33H-UI / TERM-20.
  Ruff for the new capture script, gofmt and diff whitespace checks pass.
- ASSERTIONS-round2.log: the complete original Go settings test file is preserved
  verbatim; zero existing assertions changed/removed. The package's four preserved
  expectation failures, passed goal API/read/scope tests and clean metadata checks
  are detailed in ../cocolo-s33h-pkg/docs/requirements/s33h/STATUS.md.

No provider CLI, real host tool, socket, .git write, VERSION bump or digest update.
No tests remain running. Primary: socket-tests.txt still lists 84 excluded native
socket tests; the package list contains 18. S35 health limits remain a batch item.

Original build evidence (historical):

Implemented and verified, uncommitted in feat/s33h-settings-screen from 8d340b1.
No provider CLI, real host tool, socket, .git write, VERSION bump or catalogue digest update.
No background tests remain.

S33H-UI / TERM-20 / TERM-17: requirements.md preceded tests/code. RED.log shows
missing fresh core settings plus missing read-only/empty-list wording (3.102 s wall).
RED-scroll.log shows End then Up failing to scroll back at 80×24 (0.906 s).
Three new tests now pass: real captured API -> snapshot -> F5 owner-ask/budgets,
unknown/empty/malformed handling, and long-list scrolling. A known empty list stays
empty, missing values stay unknown, and S35 health-limit settings say not available yet.
Read-only pages have no edit choices, no preference changes and no writer calls.

Validation:
- GREEN.log: focused new tests pass (0.902 s wall).
- REGRESSION.log: all non-socket Go tests pass (5.516 s wall / 4.920 s Go).
- RACE.log: S33h tests pass with race detector (6.866 s wall / 1.458 s Go).
- Every Go run uses GOCACHE/GOTMPDIR inside .gocache, GOPROXY=off and host-tool
  failure shims. Host-tool shim attempts: [] on every run.
- Ruff (new/edited Python capture tooling), go vet ./..., and diff whitespace checks pass.
- requirements.json maps the new Go tests to S33H-UI / TERM-20 / TERM-17.

CAPTURE.log / docs/s33h/core-replies.json are freshly captured through this S33h
core's actual handle(), with sockets and external processes blocked. FIXTURE-AUDIT.log
proves four shared settings cases match that capture and the current source SHA;
all 46 previous non-settings cases and report oracles are unchanged. The shared
fixture records settings_core_sha256 separately. This package base lacks some newer
F2/F3 report diagnostics already covered by the accepted terminal. Its unrelated
contracts are retained; only settings cases are refreshed. Reproduce:
`~/Code/temp/cocolo-tfvenv/bin/python -B docs/s33h/run_capture.py`.

Existing assertion expressions/snapshots changed or removed: **zero**. assertions.md
lists missing settings method -> successful unknown settings, new captured cases,
and the FakeCore/contract-test fixture extensions. All old shape comparisons remain.

Primary: socket-tests.txt lists 84 native socket tests excluded here. The full Go
suite was not run with sockets. Outside this sandbox:
`~/Code/temp/cocolo-tfvenv/bin/python -B docs/s33h/check_go.py --sockets`.
The package native list is ../cocolo-s33h-pkg/docs/requirements/s33h/socket-tests.txt (18 cases).
