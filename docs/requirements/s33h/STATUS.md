# S33h status

Micro round 3 — decision 646: all requested checks pass; changes remain uncommitted.
Only the four authorized Python expectation sets and the single Go 75% -> 80%
expectation changed this round. assertions.md itemizes each old -> new; the
incremental ASSERTIONS-round3.log confirms every other test method is unchanged.
Production code, fixtures, VERSION and catalogue digest are unchanged this round.

Evidence:
- INPROCESS-round3.log: S33h plus existing reads and exhaustive scope/handler
  checks, 22 tests pass (0.178 s wall).
- CORE-API-INPROCESS-round3.log: all 270 core-API cases selected by the existing
  S32 R3 in-process runner pass (14.825 s); 45 socket-specific cases remain
  explicitly deferred to primary, never counted as passes.
- RUNNER-round3.log / METADATA-round3.json: registered S33h module (8 pass) and
  root:test_generate_test_metadata (5 pass); metadata_errors [], budget_failures [].
  Worker wall 6.976 s. The partial run makes no claim for unselected requirements.
- Catalogue generation twice is byte-identical to the current catalogue; hashes
  are in catalogue-round3.sha256. Ruff and diff whitespace checks pass.
- Terminal REGRESSION-round3.log: full non-socket go test ./... passes (4.989 s
  Go / 5.610 s wall); host-tool shim attempts []. Terminal metadata also passes.

Decision 646 supersedes the round-2 requirement to preserve rejected round-1
expectations. Bounds, unreadable-record unknown values, private-field exclusion,
read-only behavior, deadline/FIFO guards, scopes and round-2 regressions remain.
No sockets, provider CLI, .git writes, commits or background tests.

Micro round 2 status (historical) (base 1ab845ae): implemented, uncommitted, **not an all-green test run**.
Owner decision 644 corrections: SAFE_NAME + existing secret checks; no provider/model
word deny-list; writer's 40-kind bound; per-entry omission with owner_ask_dropped;
recognized goal_state; reserve always the engine's fixed 80%. F5 describes only
running goals as able to ask. The health-limit wording remains unchanged.

Evidence:
- RED-round2.log -> GREEN-round2.log: two new regressions fail -> pass (0.017 ->
  0.035 s wall), proving create/update accept the kinds, safe partial lists, counts,
  40 entries, fixed reserve and bounded goal state.
- INPROCESS-round2.log: S33h + existing core reads + exhaustive handler/scope
  checks, 22 tests / 0.160 s wall. Four preserved S33h tests fail; all 14 existing
  read/scope checks pass. GOAL-INPROCESS-round2.log: 46 goal API tests pass (0.718 s).
- RUNNER-round2.log / METADATA-round2.json: registered S33h module (8 tests, four
  failures, 0.164 s) + root:test_generate_test_metadata (5 pass, 6.491 s), 6.660 s
  worker wall. metadata_errors [], budget_failures []; the compact JSON preserves
  outcomes from the generated run record (large runner planning files discarded).
- Catalogue generated twice, byte-identical (catalogue-*-round2.sha256); Ruff
  whole-repo and diff whitespace checks pass (LINT-round2.log).
- ASSERTIONS-round2.log proves the entire original settings test file is preserved
  verbatim, and the original scope tests are unchanged: zero assertions altered.

Known preserved expectation conflicts (not waived or marked expected-failure):
1. test_bad_field_shapes_and_sensitive_extras_never_escape expects unknown for an
   invalid stored reserve; the engine still uses 80. Its later whole-list/deny-list
   expectations also predate decision 644.
2. test_empty_and_changed_records_are_not_cached_or_defaulted expects stored 72
   and unknown; the engine uses 80 regardless of the record.
3. test_missing_damaged_oversized_and_unsafe_records_are_unknown expects unknown
   reserve in the complete result; the version's fixed reserve is still known.
4. test_real_goal_records_round_trip_read_only_without_extra_fields compares the
   exact old shape, which lacks the goal_state now needed for truthful F5 wording.

Terminal's full non-socket go test run has one preserved 75% expectation failure;
all three new Go regressions pass. Current settings capture reproduction:
`../cocolo-terminal-s33h/docs/s33h/capture_round2.py` with the durable Python.
Seven cases match this core SHA; 46 unrelated contracts/oracles are unchanged.
The original capture/assertions remain intact as historical build evidence.

No tools/provider CLI, real Podman, sockets, .git writes, VERSION bump or digest
change. Nothing remains running. Primary socket handoff remains socket-tests.txt
(18 cases) and terminal docs/s33h/socket-tests.txt (84 cases).

Original build evidence (historical):

Implemented, verified and left uncommitted in feat/s33h-settings-read, based on 7be3f724.
No VERSION/catalogue digest change, provider CLI, sockets or .git writes. No background tests remain.

- S33H-READ / TERM-20: requirements.md preceded tests/code. RED.log: five tests fail
  for method_not_found (0.037 s); RED-scopes.log: unchanged exhaustive assertions
  fail for settings.get in all five scopes plus handler-table equality (0.098 s).
  GREEN.log: 20 checks pass, 0.204 s wall (six new settings tests, 12 existing reads,
  two exhaustive scope/handler checks), using real records and in-process dispatch.
- S33H-BOUND: RED-boundaries.log additionally demonstrates a model name escaping
  and a potentially blocking FIFO. Green uses regular, nonblocking, no-follow reads
  inside the pinned goal directory; field bounds and a fake monotonic deadline are tested.
  Success changes no record bytes; unknown is explicit; health settings are not available yet.
- RUNNER-settings.log: six registered tests pass, 0.2 s, metadata_errors [],
  failed_units [], budget_failures []. Module is registered in all three registries;
  IDs come from tests/requirements/s33h.json. The first combined runner hit the
  framework's unit-test sleep prohibition; the deadline test now advances a fake
  monotonic clock, with its assertions preserved. Root metadata tests passed in
  that combined run (five checks, 6.898 s; METADATA-tests.log).
- Requirements generated twice, byte-identical: catalogue-first/second.sha256
  both 4b9b6970eb4293291a1f81f74ebca53c1098cfde42a0314024c4f6d9d97dacc5.
  Ruff and diff whitespace checks pass. IMPORT-ASSERTIONS.log proves a fresh core
  import makes no persistence/socket/process calls and all original round4 assertion
  ASTs remain identical. Existing assertion expressions changed/removed: **zero**.
  assertions.md lists READS/CALLS old -> old + settings.get (decisions 568/621).

Reproduce from this root with PY=~/Code/temp/cocolo-tfvenv/bin/python:
`COCOLO_SKIP_REAL_PODMAN=1 $PY -B docs/requirements/s33h/check_inprocess.py`
and `COCOLO_SKIP_REAL_PODMAN=1 $PY -B scripts/parallel_tests.py --module codex:tests.test_s33h_settings`.

Primary native socket handoff: socket-tests.txt lists 18 cases (12 core reads and
six CoverageRound4 cases). None opened a socket here; 14 were also exercised with
the guarded in-process adapter. Outside this sandbox, from packages/codex-agents:
`COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=../../scripts $PY -B -m unittest tests.test_core_api_reads tests.test_core_api_round4.CoverageRound4`.
Terminal native handoff: ../cocolo-terminal-s33h/docs/s33h/socket-tests.txt (84 names).

Terminal capture: the S33h settings cases are freshly captured from this exact core.
The newer terminal's earlier non-settings report contracts remain intact: this goal-core
base lacks some of their F2/F3 diagnostic fields. The scoped fixture provenance and
full fresh capture are in terminal docs/s33h; no unrelated contract was downgraded.

## Raw evidence removed (decision 1017)

24 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): ASSERTIONS-round2.log, ASSERTIONS-round3.log, CORE-API-INPROCESS-round3.log, GOAL-INPROCESS-round2.log, GREEN-round2.log, GREEN.log, IMPORT-ASSERTIONS.log, INPROCESS-round2.log, INPROCESS-round3.log, LINT-round2.log, LINT-round3.log, LINT.log, METADATA-tests.log, METADATA.log, RED-boundaries.log, RED-round2.log, RED-scopes.log, RED.log, REQUIREMENTS-round2.log, REQUIREMENTS-second-round2.log, RUNNER-round2.log, RUNNER-round3.log, RUNNER-settings.log, RUNNER.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
