# S36d G2 engine iteration — complete for primary review

2026-11-29. Base 5c972da6, phase-6 run-ahead, uncommitted as instructed.
Work stayed in cocolo-s36d; no .git writes, sockets, provider CLIs, real Podman,
network, installs, merges, or edits in another worktree. No checks remain running.

## Accepted corrections and graduation

All four corrections are **ACCEPTED decision 581** and applied exactly as
recorded in [assertions.md](assertions.md), with final old -> new. The inherited
symlink fixture uses self.root.resolve() (decision 576). Assertion AST comparison
across all 77 existing test methods shows only the accepted GL-9 addition and
root metadata conditional changed; GL-3/4 assertions and all S36b assertions are
unchanged. See [assertion-audit.json](assertion-audit.json). No further existing
assertion is questioned or changed in this unit.

33 expectedFailure markers/pending rows removed: all 29 S36d tests, plus the
already-green recurring-refusal test, adapter parity test, and two pause/stop
tests. Exact names: [graduated.json](graduated.json).
Whole IDs made green: GL-2/3/4/5/7/8/9/10/11/12/19/24/26/27.
Partial proofs: GL-6.G2 and GL-22.G2 (whole IDs remain unchecked while the
coded-refusal test remains pending). GL-27.G2 scopes the extra control probes.
Existing GL-19.G1/26.G1 and core G4 proof tags remain intact.

18 tests remain genuinely red (12 runner, 6 ledger). Runner observations now pin
exact missing-behavior exception types/messages rather than an obsolete missing
engine import; their assertion fingerprints are unchanged. Ledger guards are
unchanged. See [residual-red.json](residual-red.json). G3 still owns event/digest
messages, hand-offs, proposal draining, refusal backoff and reattachment; G5 owns
ledger envelopes/outbox and stale collector checks.

## Implementation and inherited items

`orch_goal_engine.py` is registered in RUNTIME_FILES. It performs deterministic
pick/block/recurring/slot/reserve/routing/review/done policy through GoalStore's
records API; it never writes canonical goal files itself. See
[implementation.md](implementation.md).

All inherited items are done:
- Full ended payloads expire at 90 days; the last-five cap still applies
  immediately. Five bounded identity summaries remain to preserve existing
  count/ID/export assertions; duplicate current-ended evidence is cleared too.
  The new probe also graduates S36B-LOW4.
- Finished results and review evidence are recorded through transaction() while
  paused or draining stop. Stop cannot be resumed into more launches.
- The symlink fixture resolves its parent, testing the link itself on macOS.
- Failure-bin expiry uses the latest event, with a documented one-bin bound.
- Core and engine validate goal targets on controls; confirmation mismatch
  precedence remains confirm_invalid and targets are checked again before intent.
- A failed executable check escalates once via routing, with a persistent flag
  and recorded reason; restart does not produce another escalation.

Additional probes cover step-scoped exact-commit reviews, findings revoking ready,
failed review rejection, tests-first fixes, idempotent recurring resolution,
other running children in the ceiling, long-question deduplication, queued-review
check deferral, input isolation and archive/restore/upgrade of engine fields.

## Validation

[validation.json](validation.json) contains commands/worker evidence, module
seconds, requirement outcomes and the final catalogue hash. Nine affected modules
have 217 distinct tests: 205 passed, 12 expected failures. Latest worker measures
sum to 65.462 seconds (from the recorded passes, not a single wall-clock run).
The nine-module pass took 40.738 wall seconds; subsequent focused engine/metadata
reruns and the final stop-drain class rerun passed. The new module has 19 tests.
All final runner preflights report metadata_errors=[], budget_failures=[],
over_budget=[]; root:test_generate_test_metadata passes.

Required modules: test_orch_16_goal, test_s36b_goal_records, test_s36a_pending,
test_lifetime_cap_guard, test_core_api_goal (in process), root metadata.
Additional affected modules: test_s36d_goal_engine, test_s32_runner_records,
test_routing. Runtime file-set and digest-uniqueness checks also pass; cold import
and constructor with file/SQLite/socket/process I/O blocked pass in 0.047 s.
Ruff 0.16.3 and git diff --check pass. No full-suite run was started.

The catalogue regenerated twice byte-identically; SHA-256
`115a192ee1feee8e125c7855e29fd5272b78700205027125da40689b5e4f7514`.
The initial metadata-rationale and confirmation-order failures were fixed;
[validation-first.log](validation-first.log) retains them as historical evidence.
The original 0.8.77 runtime pin remains intentionally unchanged: the primary
owns the combined batch VERSION/digest refresh, as in the S32/S36b gate. The
optional full test_runtime_release run has that one expected pin failure;
[runtime.json](runtime.json) records the final computed digest and rerun action.

## Primary socket gate

Socket-dependent regression modules from the records/runtime dependency lane:
`codex:tests.test_s32_runner_socket`, `codex:tests.test_host_commands`,
`codex:tests.test_collector_stale`. Core dependency socket modules and lifecycle
gate: `codex:tests.test_core_api_reads`, `codex:tests.test_core_api_events`,
`codex:tests.test_core_api_talk_control`, `codex:tests.test_core_api_transport`,
`codex:tests.test_core_api_terminal`, `codex:tests.test_core_api_hardening`,
`codex:tests.test_core_api_round3`, `codex:tests.test_core_api_round4`,
`codex:tests.test_core_api_round5`, `codex:tests.test_core_api_round6`,
`root:test_e2e_core_api`. See also [S36c PRIMARY](../s36c/PRIMARY.md).

## Stored records

Stored shape changed: **yes**, optional G2 fields in existing schema-1 JSON
records. No database migration, new record file, closed reason enum or collector
operation. Defaults, caps, retention, backup/restore and upgrade rules are in
[records-upgrade.md](records-upgrade.md); recursive archive tests pass.
