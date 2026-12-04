# S36d narrow round 4 — complete, uncommitted

2026-11-29, base 3c54660c. Owner decision 406: goal-engine review acceptance now
uses the installed catalogue provider set, excluding the author. Serial child
limits now use optional positive-integer `children_per_account` provider policy;
the shipped Claude entry sets 1, preserving current behavior. Other providers
have no policy limit unless configured. Existing unknown-usage and goal bounds
remain in force. No provider names remain in `orch_goal_engine.py`:
[round4-provider-grep.log](round4-provider-grep.log).

Seven new probes cover third-provider review, author/unknown reviewer refusal,
six concurrent children without policy, limits 1/2, completion and restart,
removal of the historical provider's limit, valid/invalid policy values and
the shipped value. Original red evidence is [round4-red.log](round4-red.log).
All assertions in the 61 existing methods of the two edited test modules are
unchanged: [round4-assertion-audit.json](round4-assertion-audit.json).

Thirteen modules completed: **347 tests, 335 passed, 12 expected failures**.
This includes all eleven round-3 modules plus installed-catalogue and provider-
adapter suites. The initial cap guard caught the new comparison; its registry
now describes both bounds and links the completion/release probe. The successful
guard rerun ran with all three routing modules. Final workers returned zero;
metadata_errors=[], budget_failures=[], over_budget=[]. Preflights took 8.863
and 9.145 seconds. Root metadata passed. See
[round4-validation.json](round4-validation.json) and its two linked run records.
The standalone pending audit verified all 18 pinned raw failures. Ruff and
git diff --check passed. Requirements generated twice byte-identically and
match the worktree catalogue; [round4-catalogue.json](round4-catalogue.json)
records the SHA-256.

Installed catalogue policy shape changed; goal records did not. The primary's
combined batch owns VERSION/digest refresh, as described in
[records-upgrade.md](records-upgrade.md). No pins were refreshed. All changes
remain uncommitted; no checks remain running. No network, installs, provider
CLIs, real Podman, sockets, merges or commits were used.

---

# S36d micro round 3 — complete, uncommitted

2026-11-29, base 6520404b. Confirmed the review's **Round 2 confirm** section in
`orchestrator-child-liveness/reviews/040-s36d-build/RESULT-review.md`. This section
supersedes the reserve-reset and pending-alert wording below. Primary checks
the diff directly; no further review round or sub-agent review was requested.

- **NEW MED:** reserve alerts reset only when both providers have known usage
  below 80%, or the unit that was waiting successfully launches. A durable
  optional `unit.reserve_waiting` flag prevents unrelated successful launches
  from resetting that wait. Four iterations with Codex as author and Claude at
  90% now give **one alert and one reserve log row**, including engine restarts.
  [round3-red.log](round3-red.log) records the original four-alert failure;
  additional probes cover unrelated launches, wait recovery, missing usage and
  all-provider recovery while slots are full.
- **LOW:** `meta.pending_alerts` has a 500-entry count cap. Oldest entries fold
  into a counted summary; repeated compaction preserves the represented count.
  The 1500-alert probe retains a summary of 1001 plus the newest 499, preserves
  them through backup/restore/upgrade, and drains them once in order as strings.
  Existing plain-string queues remain valid. The lifetime-cap registry and
  [records-upgrade.md](records-upgrade.md) document the bound and stored shape.
- **S36f:** outbox redelivery deduplication by stable `record_id` remains deferred
  to S36f. Acceptance followed by a crash before acknowledgement can replay the
  same ID. Ledger delivery's per-record transactions are unchanged.

All existing assertions are unchanged: [round3-assertion-audit.json](round3-assertion-audit.json)
compares all 28 pre-existing methods in the edited test module. The old recovery
fixture now sets both providers to 79%, then both back to 80%, without changing
its assertions. One pinned raw-red failure location moved from line 463 to 470
because of the added cap code; its exception, message and assertion fingerprint
are unchanged. LOW4's original fixture/assertions remain untouched; the review's
public-DONE-path capacity demonstration is acknowledged, while the historical
pending audit still carries its evidence-submission fixture annotation.

The eleven Round-2 modules, including root metadata, passed: **286 tests,
274 passed, 12 expected failures**, 26.915 seconds wall time. All workers returned
zero; metadata_errors=[], budget_failures=[], over_budget=[]. The pending audit
verified all 18 pinned raw failures. Ruff and git diff --check passed. Requirements
were generated twice byte-identically and match the worktree catalogue; SHA-256
`45ded5aa776d0f1e38deac760598e11545a495ee18a19f578a42e47090114273`.
Evidence: [round3-validation.json](round3-validation.json),
[round3-validation.log](round3-validation.log), [round3-pending.json](round3-pending.json),
[round3-catalogue.json](round3-catalogue.json). The initial system-Python preflight
lacked Hypothesis; the passing run used the existing `cocolo-tfvenv` environment.

Changes remain uncommitted. Work stayed in this worktree; no network, installs,
provider CLIs, real Podman, sockets, merges or commits. No checks remain running.
Runtime VERSION/digest refresh and the historical primary socket gate remain
with the primary.

---

# S36d round 2 — ready for primary review, uncommitted

2026-11-29, review base 83a143c4. This section supersedes the historical round-1
status below. All work stayed in cocolo-s36d; no .git writes, network, provider
CLIs, real Podman, sockets, install, merge or commit. No checks remain running.

## Accepted round-2 requirements and evidence

Sub-IDs were registered before adding the reviewer probes and observing them
red in [round2-red.log](round2-red.log). All are now green:

- S36D-MED1 / GL-6.G2: failed recurring analysis counts as started and releases
  the first unblocked step. Retries belong to that recurring step: 60/120/240
  seconds, three retries maximum, durable across restart, without renewing the
  global hold. The failed-analysis probe exercises all retries and exhaustion.
- S36D-MED2 / GL-11: rerun outcome persists per check and submitted evidence ID;
  five iterations and restarts give one command run. Only new evidence permits
  another, even if its commit/ref is unchanged. Review deferral and 300-second
  bound remain. The GL-11 fixture now submits fresh evidence after changing the
  fake result to green; every existing assertion is unchanged.
- S36D-MED3 / GL-11, GL-20.G2 boundary: DONE and its ledger record share the
  GoalStore transaction journal. Refusal/outage retains the record in the design's
  `ledger-outbox.jsonl`, drained later. Collected failures update their existing
  bins within the result commit, eliminating the post-commit report gap.
  Probes cover refusal, outage, crash before delivery, result-commit crash,
  restart, backup/restore/upgrade and 1500 outbox rows with counted compaction.
- S36D-LOW5: pending observations pin nearest worktree failure location, including
  the actual test assertion rather than unittest's shared helper. The new probe
  rejects the same exception/message at another line. All 18 pending rows retain
  their original assertion fingerprints and now carry source locations.
- S36D-LOW6: reserve alert resets on window recovery below 80%, including recovery
  with no free slots, and on successful launch. Alerts have a committed log and
  pending delivery queue so restart before delivery cannot discard them.
- S36D-LOW7: heavy survives unit proposal intake and waits during an active review;
  the probe then finishes the review and proves the unit launches.
- S36D-LOW8: every collected new result requests judgement. Failed review, missing
  verdict or wrong-commit review gives one plain attention alert, without
  accepting review evidence or silently claiming a merge gate passed.

No additional expectedFailure markers or pending rows were removed. Inherited
round-1 items remain green. The lifetime-cap registry now covers the outbox bound,
retry exhaustion and the shared failure-record helper. Stored shape changed:
**yes**, additive optional JSON fields plus the design's ledger-outbox file;
schema 1 and public reply keys are unchanged. See [records-upgrade.md](records-upgrade.md).

## Primary decisions and downstream work

LOW4 stays pending: its 1500 evidence submissions hit EVIDENCE_MAX=400 before
outbox capacity. The fixture and both assertions are untouched. The exact old
-> proposed fixture, design lines 56/171, and pending decision are in
[assertions.md](assertions.md). The raw-red audit explicitly lists this known
fixture defect; it is not evidence that the outbox-cap behavior is missing.

**S36e / GL-23 / LOW9:** launch, checker and core.stop effects still occur inside
the open transaction. A crash after launch but before commit can double-start;
locks can be held for command bounds. Do not graduate GL-23 until S36e owns the
idempotent launch intent/reattachment and durable result-poll contract. No GL-23
implementation was added. Routing's effort-ladder/unknown-effort observation is
also handed to the primary; routing was not changed in this round.

**S36f:** use this shared outbox path and DONE transaction boundary; provide
collector envelopes, summary formatting and idempotent ingestion by record_id.
Delivery is at least once if acceptance precedes a lost acknowledgement. Preserve
pending records across new goals. The separate original GL-20 evidence-submission
refusal/drain test stays red at its original assertion (now an empty outbox file
exists); S36f still owns evidence-level envelopes. Resolve LOW4 before graduating
its original capacity test. Details: [ROUND2-HANDOFF.md](ROUND2-HANDOFF.md).

## Round-2 validation

Eleven modules (the nine round-1 modules plus routing_risk and routing_judgment),
282 tests, 270 passed and 12 expected failures; 27.619 seconds wall time. Every
worker returned zero; metadata_errors=[], budget_failures=[], over_budget=[].
The first complete run caught the cap registration and original GL-11 fixture
conflict; its log is retained. Final evidence and module seconds:
[round2-validation.json](round2-validation.json),
[round2-final-validation.log](round2-final-validation.log).

The standalone pending audit verifies all 18 pinned raw failures while explicitly
flagging LOW4's fixture decision. Ruff and git diff --check pass. Requirement
catalogue regenerated twice byte-identically after final edits; SHA-256
`16d39563f976421bfd34710d7f2ce44b16df778d8273753bc3a1e7bce4b5171e`.
[round2-assertion-audit.json](round2-assertion-audit.json) proves all existing
assertions in the three edited test modules are unchanged. The exact authorized
GL-11 fixture addition and unapplied LOW4 proposal are in assertions.md.

Runtime VERSION/digest pins remain the primary's combined-batch gate. The socket
modules listed in the historical Primary socket gate below remain for the
primary; no socket-dependent run was attempted here.

---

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

## Raw evidence removed (decision 1017)

52 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): baseline-red.json, closeout-timings.json.run.json, closeout-validation.log, engine-first-pass.log, engine-graduation.log, final-boundaries-red.log, final-timings.json.run.json, final-validation.log, fixture-red.json, gates-red.log, goal-id-red.log, inherited-red.log, metadata-timings.json.run.json, metadata-validation.log, residual-red-probe.json, residual-red.json, restart-red.json, round2-final-timings.json, round2-final-timings.json.run.json, round2-final-validation.log, round2-red.log, round2-timings.json, round2-timings.json.run.json, round2-validation.log, round3-catalogue.log, round3-focused.log, round3-lint.log, round3-pending.log, round3-preflight.log, round3-red.log, round3-timings.json, round3-timings.json.run.json, round3-validation.log, round4-catalogue-twice.log, round4-catalogue.log, round4-focused.log, round4-lint.log, round4-pending.log, round4-provider-grep.log, round4-red.log, round4-routing-timings.json, round4-routing-timings.json.run.json, round4-routing-validation.log, round4-timings.json, round4-timings.json.run.json, round4-validation.log, stop-drain-green.log, stop-drain-red.log, validation-first.log, validation-first.run.json, validation-timings.json.run.json, validation.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
