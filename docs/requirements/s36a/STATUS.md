# S36a G0 port status

2026-11-29 — PORT COMPLETE, named-module verification complete; Phase 6 run-ahead,
not merged past the gate. Base a6d5a41a (0.8.77), branch feat/s36a-g0-rebase.
All changes are uncommitted in cocolo-s36a. No production behavior is implemented.
Other worktrees and authority files were read only; no provider CLI, Podman or
network was used. No full-suite run was started (builder rules require named modules).

Authority: orchestrator-child-liveness/PLAN-0.4.0-v2.md S36/S36a,
DESIGN-0.4.0-goal-loop.md GL-1..27 and G0–G7 (lines 243–258),
TRACE-0.4.0-goal-loop.md. Their source locations are recorded in
[mapping.md](mapping.md), with original-to-packaged module names and fixture changes.

## Retained tests and coverage

| Source | Commit | Tests | Destination |
|---|---|---:|---|
| runner (orch-rt19) | 5c3678d | 48 | packages/codex-agents/tests/test_orch_16_goal.py |
| core API (cocolo-0.4.0) | 73bf0fce | 26 | packages/codex-agents/tests/test_core_api_goal.py |
| ledger (cocolo-0.4.0) | 319c870f | 6 | packages/codex-agents/tests/test_goal_ledger.py |

All 80 methods and their original intent remain. [coverage.md](coverage.md) maps
GL-1..24, GL-26 and GL-27 (26 of 27 design IDs) to pending tests and owners.
GL-25's Go tests at c0c71fd are excluded: they remain S36g's input after the separate
S33a terminal fixes. S36h's lifecycle and live stretch remain future work.
The original eight runner fakes and 17-step LOOP fixture are retained. The fixture is
identical except a home-path placeholder on line 140 written with ~.

## Pending-red convention

No existing pending-red convention was found. Every one of the 80 tests uses an
explicit per-method `unittest.expectedFailure` marker. Unexpected success fails its
module. The registry at `tests/requirements/s36a.json` names every method, GL ID(s),
source commit, owner step, dependencies, expected missing behavior and source
assertion fingerprint. `tests.test_s36a_pending` checks marker/registry equality,
owners/IDs and assertion preservation, then calls `check_pending` from
`scripts/check_s36a_pending.py` to check every pending test's missing-behavior failure reason.
Graduated tests must have normal GL metadata.

TF-5 deliberately treats linked expected failures as failed requirement proofs.
Therefore pending GL links live in the separate registry, and GL-1..27 are registered
in the normal generated catalogue with empty executable `checks`. They report
`unchecked`, never passed; no framework semantics were changed. The normal metadata
gate passes with these tests executed. The passing S36A-REGISTRY check proves only
registry consistency and expected missing-behavior reasons, not goal-loop behavior.

The owner of each implementation step must:
1. Make the original assertions pass; remove that method's expectedFailure marker
   and pending registry row together.
2. Add normal `@requirements('GL-…')` metadata, register any moved/split module, and
   regenerate the catalogue. Preserve all assertion meanings or document changes.
3. Run its affected named modules and the registry check. An unexpected pass with
   a retained marker is a failure that requires this graduation work.

Three record-only tests can graduate independently in S36b. The original mixed
records/engine tests (including caps and import/export) still require G2, and are
assigned to S36d with S36b dependencies instead of removing their engine assertions.
The explicit PLAN integration set GL13/14/17/22/23 is retained under S36e. The registry
also assigns runner peer parity/pause/stop to S36e, core API to S36c, and runner
outbox/stale collector plus ledger tests to S36f.

## Evidence

- red-evidence.json (raw file, kept privately by the owner): all 80 tests run with expectedFailure disabled;
  every test is genuinely red in its body, with a verified missing-behavior reason.
  The 48 runner tests preserve the original `self.fail` diagnostic with the underlying
  exact `codex_agents.orch_goal` ModuleNotFoundError; 26 core tests fail for missing
  goal methods/event kinds; six ledger tests fail for unsupported goal record types.
  Test-module import failures, fixture/setup/cleanup failures, skips and passes are
  rejected. The audit is a G0 baseline reason check; downstream owners must inspect
  changed failure reasons as implementation progresses.
- [verification.json](verification.json), [module-run.log](module-run.log): named-module
  run of the three ported modules, the pending-registry guard, and
  root:test_generate_test_metadata. 85 tests: 80 expected failures and five passes.
  `metadata_errors: []`, no failed units, no requirement failures or budget overruns.
  Root generator's four checks include two byte-identical regenerations and exact
  equality with scripts/test-requirements.json.
- [runner-fixture-evidence.json](runner-fixture-evidence.json): the new GL13 harness
  actually launches the packaged Runner with S32's Python fake, waits at 205k, rolls
  over once after a manual boundary, and stops/joins cleanly (1.080 s). This checks
  the ported transport fixture; it does not prove the still-missing goal attachment.
- `~/Code/temp/cocolo-lintvenv/bin/ruff check .`: passed.
- [assertions.md](assertions.md): exactly two meaning changes, schema pins 15 → 19,
  preserving the no-new-migration requirement on this head. No assertions weakened.
  All 243 per-test assertion/refusal/contract calls match source fingerprints after
  those two substitutions and lint-only variable renaming; helper assertions remain.

## Named-module timings

Latest run (seconds, including each worker's startup):

| Module | Seconds |
|---|---:|
| codex:tests.test_core_api_goal | 0.221 |
| codex:tests.test_goal_ledger | 0.625 |
| codex:tests.test_orch_16_goal | 0.161 |
| codex:tests.test_s36a_pending | 0.440 |
| root:test_generate_test_metadata | 6.303 |

Worker wall time: 6.306 s; summed worker time:
7.749 s. Metadata discovery/preflight are reported separately
in verification.json. Timing registrations use these measured module costs.

## Reproduce

From this worktree's root (no install or provider executable required):

```sh
PY=~/Code/temp/cocolo-tfvenv/bin/python
COCOLO_SKIP_REAL_PODMAN=1 "$PY" -B scripts/check_s36a_pending.py --output red-evidence.json (raw file, kept privately by the owner)
COCOLO_SKIP_REAL_PODMAN=1 "$PY" -B scripts/parallel_tests.py --jobs 2 \
  --module codex:tests.test_orch_16_goal \
  --module codex:tests.test_core_api_goal \
  --module codex:tests.test_goal_ledger \
  --module codex:tests.test_s36a_pending \
  --module root:test_generate_test_metadata
~/Code/temp/cocolo-lintvenv/bin/ruff check .
```

No owner decision is needed for this port. Implementation owners must choose no
new module aliases silently: the planned package names are explicitly
`codex_agents.orch_goal` and `codex_agents.orch_goal_engine` (mapping.md).
The primary still owns review and the subsequent full-suite/merge gate.

## Round 2 review corrections (2026-11-29, head 6839c3c6)

Changes remain uncommitted. MED-1 restores GL3's source per-case reset: each case
calls `setUp()` followed by `prepare_goal()`. An instrumented execution of the
unchanged table body reproduced `goal_active` on case 2 before the fix (one store);
afterward all four cases completed with four fresh stores. No existing assertion
was changed or removed; all 243 source assertion fingerprints still match.

MED-2 connects the audit's `check_pending` callable to the existing
`tests.test_s36a_pending` registry check. The callable disables and restores pending
markers, runs all 80 bodies, and checks their reasons with `RedResult`/
`reason_matches`. `RedResult.addSubTest` now checks table failures too, retaining
one result per parent and rejecting it if any subcase fails for a wrong reason.
The final gate runs in process within the unit layer's normal guards.

Wrong-reason proof used disposable copies under `/private/tmp`, with no changes to
assertions or registry fingerprints. Before the gate fix, injecting each of
`ModuleNotFoundError`, `FileNotFoundError` and `AttributeError` at the start of
`GL1GoalRecords.test_GL1_one_active_goal_and_agents_cannot_create` still let
`tests.test_s36a_pending` exit 0, although the standalone audit exited 1. After the
fix, all three copies failed the registry test (exit 1, `verified: false`), and the
unmodified copy passed (exit 0). A separate copy injected `AttributeError` only
into GL3's second subcase: the gate rejected it despite the other three subcases
having valid missing-module reasons. All broken copies were removed.

The five requested modules were rerun through `scripts/parallel_tests.py --jobs 2`
using the exact module selection above: 85 tests, 80 expected failures, five passes;
`metadata_errors: []`, no failed units, requirement failures or budget overruns.
Worker wall time was 6.519 s; summed worker time 8.386 s. Per-module seconds:
runner 0.165, core API 0.223, ledger 0.676, pending gate 0.805, root metadata 6.516.
The root generator verified two byte-identical regenerations matching the catalogue.
The earlier evidence files and timing table above describe the initial port run.
`~/Code/temp/cocolo-lintvenv/bin/ruff check .` passed after these corrections.
LOW's fixture descriptions now disclose the line-140 home-path placeholder written
with ~. No owner decision is needed.

## Raw evidence removed (decision 1017)

2 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): module-run.log, red-evidence.json. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
