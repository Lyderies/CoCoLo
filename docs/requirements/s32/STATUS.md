# S32 JSON depth follow-up — S9-HM4-4 complete, uncommitted

Base `a74238da`, branch `fix/s32-json-depth`. Existing
`tests.test_health_ledger_fix.JsonLoaderDeepNestingTests.test_no_loader_that_handles_malformed_json_lets_recursion_error_escape`
failed before edits with ten sites: claude_runner:48, codex_runner:272/206,
runner_usage:165, runner:1708/311/800/705, runner_core_records:60 and
runner_records:91. Each handler now catches `RecursionError` alongside its
existing malformed-JSON exceptions, preserving the same refusal/skip behavior.
The unchanged existing static regression covers every edited loader; no new test
or requirement ID was needed. Tests and existing assertions changed: **none**.

Registered verification passed: **88 tests, nine named modules, 7.3s worker
elapsed / 24.806s combined worker time**; `metadata_errors`, `failed_units`,
`requirement_failures` and `budget_failures` are all empty. Modules:
`codex:tests.test_health_ledger_fix`, `codex:tests.test_s32_runner`,
`codex:tests.test_s32_runner_lifetime`, `codex:tests.test_s32_runner_records`,
`codex:tests.test_s32_runner_usage`, `codex:tests.test_s32_round2`,
`codex:tests.test_s32_round3`, `codex:tests.test_s32_round4`, and
`root:test_generate_test_metadata`. Run with the prescribed Python via
`scripts/parallel_tests.py --module <suite:module>` for each module above and
`COCOLO_SKIP_REAL_PODMAN=1`. Ruff and `git diff --check` pass.

No VERSION/digest changes, git metadata writes, sockets, provider CLIs, network,
installs or live-service changes. No test remains in flight. Native socket
verification remains with the primary under builder decision 649.

---

# S32 round 4 — final capped corrections complete, uncommitted

Base/head `5d49869c846b010dde5c4654ca175704d28c68a6` remains unchanged.
Read builder rules 0.4.0 and the entire `RESULT-confirm-r3.md`; accepted only
**S32-R4-1** and **S32-R4-2**. All six new tests failed against the unchanged
baseline runtime before code edits ([red output](R4-red.txt)); all six now pass.
Existing assertions changed: **none**. Requirements and evidence: [R4.md](R4.md).

Whole-query recovery is tested at 320 and 630 bytes after both refusal and
restart. Pending hand-offs use bounded 1/2/4/8/16/30-second retry delays, with
phase-marker, trigger/cap and blocked-usage evaluation before retries.
[Registered verification](R4-verification.txt): **73 tests, nine modules, 6.5s
worker elapsed / 19.891s combined worker time**, empty metadata, requirement,
budget and unit failures. All seven socket-free `test_s32_*` modules ran, plus
`test_lifetime_cap_guard` and root `test_generate_test_metadata`.
[Core verification](R4-core-green.txt): **224 original tests, 14.346s**, using
[R3's unchanged fixture-only in-process harness](R3-core-inprocess.py).

Ruff and diff whitespace checks pass. Catalogue regenerated twice byte-identically,
SHA-256 `5ac04f3ca23822e9f988ebe2cd3476764d5589c366f8c7424aa7c137dbae7c1f`.
No test remains in flight. No sockets, provider CLIs, Podman, network, installs,
commits or live services were used. Primary retains `test_s32_runner_socket` and
45 wire-specific core cases. Other LOW findings remain recorded residuals.

---

# S32 round 3 — allowed reply record restored; primary socket reruns pending

Base/head `5e3c4d24`; changes deliberately uncommitted. **S32-R3-1** restores the
canonical `queries.jsonl` append bypassed by round 2's answered-query early return.
Replays retain the first answer/token count and emit no duplicate event. Answer
and audit appends remain under the records lock; audit files are not rewritten;
runner byte bounds and refusal recovery remain green. Existing assertions changed:
**none**. Requirement, cause, red/green mapping and durable evidence: [R3.md](R3.md).

The exact original round4 scope matrix passes alone, and 224 socket-free original
core-API tests pass in-process (14.329s), including 42 round4 cases. Registered
S32/metadata/cap verification: 67 tests, eight modules, 9.3s elapsed, zero metadata,
requirement, unit or budget failures. Catalogue regenerated twice identically;
Ruff and diff whitespace checks pass. No test run remains in flight. No sockets,
provider CLIs, Podman, network, install or live services were used. Primary owns
the 45 deferred core wire cases and the S32 socket module rerun.

---

# S32 round 2 — security corrections implemented; primary reruns pending

Head c64317c4; all changes deliberately uncommitted. No install, provider CLI,
Podman, network or socket use. Fake-only Phase 6 run-ahead remains within the
builder constraint; no live release or measurement is claimed.

Accepted S32-R2-* sub-IDs and test mapping: [R2.md](R2.md). The first 18 tests
were red before runtime edits, with output in [R2-red.txt](R2-red.txt). Both exact
round3/round4 lock regression bodies were red against c64317c4 and green against
current code through the real in-process adapter; [harness](R2-lock-regressions.py),
[red](R2-lock-red.txt), [green](R2-lock-green.txt). Existing assertions changed: none.

Implemented reply byte bounds/refusal recovery/idempotence; append-only command
audit with shared append locking; retry/backoff and exact pending exchange replay;
bounded quoted resume data after the preamble; one API query per runner turn;
locked report projection; validated Codex UUIDs; policy-file command and containment
allow-lists; explicit legacy helper migration rejection; preserved unrelated emit
read caches; and checkpoints only when bounded continuation data changes.
Installed e2e rows require exact named starts/passes and zero skips.

Final registered verification: **102 tests, eight modules, 19.8 seconds**, zero
metadata, requirement, budget or unit failures. Modules: test_s32_round2,
test_s32_runner, test_s32_runner_lifetime, test_s32_runner_records,
test_s32_runner_usage, test_lifetime_cap_guard, test_health_holds, and root
 test_generate_test_metadata. [Full output](R2-verification.txt). The requirement
catalogue regenerated twice byte-identically, SHA-256
`256fa04418abc5765a61db7f19fd3672ebb1fec18430efbb038717632e5d0d5c`.
Ruff and git diff --check pass. No test process remains in flight.

The ten package core-API socket modules, root:test_e2e_core_api, S32 socket proof
and installed lifecycle rows remain primary reruns: [R2-PRIMARY.md](R2-PRIMARY.md).
The socket-free root DeclaredTests subset has six passes and one inherited stale
DEFERRED failure ([output](R2-root-static.txt)); c64317c4 already activates the five
rows that assertion still requires to be deferred. That assertion was preserved.
L4 explicitly rejects legacy {orch} policies rather than silently returning unknown;
configure an installed child reader using {runtime}, or set children_check=null.

---

# S32 build round 1 — implementation built, primary/owner gates pending

Branch `feat/s32-runner-package`, base 9451a734 / 0.8.77. Changes are deliberately
uncommitted. No git metadata write, install, merge, VERSION bump or runtime
catalogue refresh. Phase 6 remains behind its gate. Only this worktree was edited.

Source confirmed read-only: `orch-rt19` HEAD **a92d479**; cocolo-tools does not
contain that commit. Ten runner modules and four adapter transport/helper modules
are now in the installed `codex_agents` runtime and `RUNTIME_FILES`.

## Implemented

- Installed adapter registry owns stream transport selection; generic model
  ownership and effort validation, including a third installed fixture adapter.
  Handoffs infer provider ownership from installed model configuration, including
  an explicit CLI model override. No provider-name routing branch was introduced.
- `cli.py orch ...` controls an independent runner. Safe-point query/push delivery
  uses core file records and acknowledges only accepted blocks. Runner replies
  emit query.answered; a separate core tails those events for active subscribers.
- Exact persisted S3 identities precede session/capacity exchanges. Provider
  replacement follows committed atomic rollover. Lost replies replay exactly.
  Successor packets include sealed state and the current handle/sequence.
- Fake Claude and fake Codex each complete two automatic hard-point rollovers;
  fake phase markers prove two soft-point rollovers without owner handoff steps.
  A real SIGKILL of a fixture process after a runner checkpoint is recovered from
  the sealed records. Unknown usage remains null/unknown, not invented zero.
- Counts project the actual orchestration report; usage uses the same since/until
  read-only report as the CLI. Failed/unreadable projections become unknown.
- Versioned runner files, legacy intake upgrade, pre-upgrade backup, checked
  no-replace restore, bounded packets/full+summary retention, automatic consumed
  inbox/command retirement. Export numbering remains monotonic after retention.
  Archive raw-data and serialized-envelope bounds are checked independently so
  every successfully published archive remains readable at its data boundary.
- Import guards show no filesystem/database/process/socket effects from new
  runner/transport imports. Existing test assertions were not changed.

## Red → green evidence

Initial package contracts: 6 failures on missing runner; lifetime/record modules
were absent. Subsequent behavior reds: hard trigger incorrectly waited for minimum
session life; queries stayed delivered instead of answered; separate subscribers
saw zero runner reply events; consumed inbox stayed 315 bytes past a reduced
64-byte threshold; exports stalled at 4 instead of 6 handoffs after retention;
an accepted exact-size archive could not be restored; a next-model selection
inherited the wrong default provider instead of using installed ownership. Each
now has a passing
regression. API-1's socket/process check is written and registered but **unrun**
here, as required by the no-socket builder constraint. The installed lifecycle
checks are also reserved for primary after release identity work.

## Verification

Final registered run: **51 tests, 8 modules, 6.4s worker elapsed**, zero
metadata, budget, requirement or unit failures (`"metadata_errors": []`).
Modules: `test_s32_runner`, `test_s32_runner_lifetime`, `test_s32_runner_records`,
`test_s32_runner_usage`, `test_lifetime_cap_guard`, root `test_e2e_requirements`,
`test_entrypoint_inventory`, and `test_generate_test_metadata`. The generator
ran twice byte-identically. Complete result: `verification.txt`.
Selected pre-existing project/U1/usage/history-upgrade/backup-reader regressions
plus exact runtime inventory: 120 tests in 10.407s, passed. Ruff and diff whitespace
checks passed. The existing missing-endpoint regression attempted a local Unix
socket connection; no listener was started. No real provider or Podman ran.

See [requirement mapping](../s32.md), [record rules](records-upgrade.md),
[assertion accounting](assertions.md), [primary reruns](PRIMARY.md), and
[OWNER live proof](OWNER.md). No full suite or background run is left in flight
at handoff. RT-18's live two-rollover/day metrics remain OWNER evidence.

## Raw evidence removed (decision 1017)

8 raw evidence file(s) were kept in this folder (2026-11-28): R2-lock-green.txt, R2-lock-red.txt, R2-red.txt, R3-core-green.txt, R3-matrix-green.txt, R3-red.txt, R4-core-green.txt, R4-red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
