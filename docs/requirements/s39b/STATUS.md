# S39b P2 project lifecycle

Accepted before tests, 2026-11-29. Work only in cocolo-s39b; no git writes.

- S39B-1: Separate owner-authorized canary and promotion transitions run on project stores, consume durable project evidence and record their results there; the shared ledger still refuses moved learning.
- S39B-2: Canary completion replays only bounded durable paired outcomes with checked QA and a verified original subscription admission; any paid, credits or unknown billing route is refused with a plain reason and no writes or provider launch.
- S39B-3: Rollback records exact failback to the previous promoted configuration and refuses invalid lifecycle states.
- S39B-4: Drift uses a bounded indexed slice of later durable rejecting comparison evidence, records detection in the project store, and fails back to the previous champion.
- S39B-5: Migration rollback protects every P2 record type, including canary reports and owner grants, in empty and activated-import cutovers.
- S39B-6: The owner CLI and existing project evaluation wire route all P2 actions to the project owner, fail closed on authorization/evidence/capacity failures, and perform no I/O at import.
- S39B-7: Until S39c supplies project-store routing, a project whose learning has moved never routes any shared-ledger promotion, whether promoted before or after the move; it routes the baseline/default and plainly reports "learned routing is paused for this project until its project store routing is available". Non-moved project routing is unchanged, with providers remaining pluggable.

**Current round-2 result: H3 / S39B-7 implemented and focused checks green; primary native rerun pending.**
S39c owns the project-store routing read. S39B-7 pauses learned routing after
cutover. Existing assertions remain immutable; the inherited owner-only B2 pin
proposal is still unapplied in assertions.md.

## Implemented

P2 is replay-only. `project_learning_owner.project_lifecycle` derives transitions from
project evidence, using S39a's indexed, bounded dependency reader and activated import.
`learning_engine.require_free_canary_outcome` now requires a verified original subscription admission;
no P2 operation has a provider/launch adapter. Completion requires the exact bounded
case set, paired configuration/case/fixture bindings, checked QA and an accepted durable
review of exactly those outcomes. Reports and their lifecycle transitions commit together.

Canary and promotion retain separate signed owner grants. The native host asks the
account owner's existing verification endpoint to verify the exact grant against its
current key; the authenticated adapter binds that proof to the project request. The
project owner enforces project/candidate/champion/review/bounds/time/single use and appends
the grant with its transition atomically. A missing proof fails closed. Grant time must
postdate both evidence ingestion and its claimed observation. No new wire operation,
table, index or record shape is introduced. One refusal code has a plain explanation and
next step. P3 remains responsible for its broader grants/calibration work; ordinary
review/rollback/drift retain S39a's enrolled-primary authorization convention.

The immutable candidate base is the previous champion configuration. Reverted and
`drift_detected` lifecycles resolve to that exact base; drift requires later durable
rejecting comparison evidence. All P2 types are migration rollback guarded, including
`canary_report` and `owner_grant`. The shared ledger's moved refusal is unchanged.

## Requirement evidence

- S39B-1: `test_canary_and_promotion_record_in_project_shared_refuses`, plus exact-grant,
  failed-atomic-commit and grant-ingestion-time tests.
- S39B-2: `test_paid_or_unknown_canary_refused_plainly_without_writes`,
  `test_canary_requires_checked_qa_and_complete_review`, and the CLI refusal test.
- S39B-3: `test_rollback_restores_previous_promoted_configuration`.
- S39B-4: `test_drift_reads_indexed_evidence_past_lifetime_cap_and_fails_back` uses
  10,001 unrelated outcomes and checks the actual SQL plans for indexed LIMIT reads,
  no table scan and no temporary sort.
- S39B-5: `test_migration_rollback_protects_each_p2_type` tests each P2 type under
  both cutovers. `migration-guard-red-replay.txt` restores only the original guard
  in memory and reproduces four unsafe rollbacks; production guard passes.
- S39B-6: `test_cli_routes_all_p2_commands`, exact authorized-grant wire tests,
  native host/account verifier test and request-capacity release test.

`red.txt`: six initial tests fail before implementation (five absent P2 methods and
all five CLI routes). `grant-time-red.txt` and `cli-failed-canary-red.txt` isolate two
additional defects before their fixes. All existing assertions remain unchanged.
Fixtures are explicitly synthetic sealed/attested evidence, not claims of original
runner custody or paid provider execution. Initial green: 12 tests, 26.724 s.

## Previous build verification (9fa9e507; superseded by round 1 below)

**All 15 S39b checks PASS**, including the final missing/unchecked/owner-rejected
canary evidence regressions. `p2-final-evidence.json` lists the registered checks;
`stable-results.json` records the final frozen-source selection: 24 modules,
391 tests, 73.1 s, `metadata_errors: []`. P1, P2, evaluation and GEN all pass.
Six service/socket/CLI-upgrade modules still fail in this sandbox and require the
primary's native rerun; their complete traces are in `stable-failures/`.
Unlike the superseded compat-3 selection, stable has **zero package-integrity
failures**. Every selected test process has finished; no run remains in flight.

The earlier three compatibility selections exercised 67 modules, 1,280 tests,
in 122.3 / 143.7 / 70.1 s. All have `metadata_errors: []`. They include every
migration/backup/restore-named module and all located op-set/reply/contract pins.
Core and the separate Claude contracts check bring the unique selected total to
77 modules. The inherited B2 op-set failure remains exactly the known S39a
`history.learning_evaluation` omission. See assertions.md; it is UNAPPLIED.
The expensive live reply producer is deferred to the primary's native run.

Functional lifetime-cap and RS-F S2 checks pass, but their two-module isolated
runner still exceeds unit timing budgets on this machine; isolated-budget-results.json
preserves the measured overruns. Broader selections also have socket/process wait
budget overruns. These are **not claimed green**. Do not change existing budget
assertions: rerun natively. No full suite was run.

Final catalogue regeneration is twice byte-identical (metadata-idempotence.txt);
GEN passes. Repo-wide pinned Ruff, git diff --check and native shell syntax pass.
No pre-existing test Python file or assertion was changed. The cap registry has
one additive entry only. native-rerun.sh contains exactly all 77 listed modules
plus the live reply producer. Apply the owner-only B2 pin first; the script stops
on failures. The primary commits and runs native verification.

The checkout remains `feat/s39b-learning-p2` at a029d3ef, uncommitted. A reopen probe
passes (1.730 s): promotion survives closing/reopening the actual project store,
then rollback restores the champion. The import probe blocks explicit file/database
I/O for all four learning modules after the existing collector runtime source-digest
initialization. A separate retained trace identifies that pre-existing source hash
boundary; no new module-level persistence access was added.

## Final fail-closed refinement

Two added red tests (`canary-feedback-red.txt`, `canary-missing-qa-red.txt`) prove that
promotion must revisit the report's exact outcome references. The shared bounded
reader now follows only those references; promotion refuses later owner rejection,
missing outcomes or unchecked QA. This adds no index, table or count check. The
new P2 module now has 15 tests. The completed stable selection reran all 19 modules from the
source-overlapped compatibility batch plus P1, P2, evaluation, lifetime caps and GEN.
No runtime file is edited during that selection. Its final result supersedes the
older 13-test focused selection and the overlapped compat-3 result.

## Fix round 1 accepted requirements (decision 717)

H1/M1: qualify replay from the exact run's protected subscription admission, never
from a numeric cost or its coverage. Paid, credits and unknown billing routes
refuse. H2: retain the ledger's champion-before-start / candidate-strictly-after-start
sequence ordering, and independently reject any comparison/evaluation trial outcome
reused in a canary. M2: return the durable canary report alongside the transition.
Existing assertions remain immutable; fixture adaptations will be listed separately.

Routing design search (read before implementation): PLAN-0.4.0.md:1911-1915
requires P1-P3 on project stores; PLAN-0.4.0-v2.md:734-741 assigns P2 lifecycle
to S39b and `trusted_routing_evidence_refs` to S39c. OWNER-DECISIONS-0.4.0.md:726
(d20) forbids paid replay/canary; :38 (717) settles recorded billing route and
requires a stop if moved routing authority is not settled. The requested grep of
both plans, every DESIGN-0.4.0-*.md and the owner decisions found no design for
resolving moved-project promotions in routing (DESIGN RS-D addresses stored run
inputs, not candidate lifecycle authority).

**Round-1 H3 question (resolved by decision 722, implemented in round 2):** Does S39b add a bounded project-owner
routing read (including release evidence), or does S39c own that read with
`trusted_routing_evidence_refs`? Which authority supplies the release check for
an imported pre-move promotion? P2's high-level requirement does not settle that
interface. Routing code is left unchanged; the reviewed pre-move rollback/drift
routing defect remains open, and this round is not ready to merge until resolved.

### Fix implementation and review LOWs

H1/M1 uses the run's **recorded passing subscription-only admission**, authenticated
by its original account provenance, consumed grant and protected original host
open, and tied to the exact outcome by the host admission receipt. It does not
infer billing from model/provider names, tokens, an API-equivalent cost estimate,
or any cost-coverage value. This route classification relies on the fixed
subscription admission policy: admission_metadata.py:248-265 requires the owner
no-paid/no-credits attestation and subscription identity and refuses paid usage;
:267-299 refuses unknown billing except the explicitly attested bootstrap path.
account_run_provenance.py:140-155 binds that exact passing admission into the
protected proof. Any missing, inconsistent or unverified original is unknown and
refused. Operational QA follows its sealed worker/verifier links and proves both
original admissions. Imported/legacy evidence without retained proof refuses.
Two derived optional run-reference indexes (live and imported records) keep
these lookups bounded; no record format/table/schema version changes.

H2 restores the ledger's champion-before / candidate-strictly-after start rule
(learning_store.py:11414-11417) using import/live sequence tuples, and separately
excludes every trial outcome in the comparison's evaluation assignment. The
comparison reader follows its assignment and exact trial digests through indexed
bounded reads. M2 returns `canary_report` on first completion and idempotent replay;
the wire checks its type, digest, candidate and pass/fail action before the CLI
forwards it, so promotion scripts can sign the returned report's digest.

- L1: intentional ledger parity. An enrolled primary can request rollback with
  an opaque audit `evidence_digest`; it is not a claim that the referenced record
  exists. Rollback still requires promoted state and restores the exact base.
  No new proof requirement or existing assertion change is introduced.
- L2: intentional safe-direction parity. Drift may fail back on an authentic
  rejecting comparison even after the owner invalidates its underlying outcomes;
  owner invalidation never prevents failback. It still must postdate promotion.
- L3: the collector verifier call has a 10-second timeout per authorization
  (service_host.py:613). It runs on the persistence writer, not the frontend accept
  path: ProjectRuntime.attach_project queues ingress (project_runtime.py:99-102),
  ResultPersistenceLane owns a separate writer (result_persistence.py:194),
  constructs HistoryService there (:1511) and executes the queued request (:1520;
  project_request_queue.py:136 calls service.handle). Other queued writer requests
  can wait behind this bound; frontend enrollment/control continues.
- L4: client observation times remain audit values, as on the ledger. Sequence
  tuples control evidence ordering; owner grants use the service clock. No new
  time authority is inferred from those client fields.

### Round-1 final verification and primary handoff

- H1/M1 red -> green: `test_production_shaped_canary_passes_without_recorded_cost`,
  `test_original_subscription_admission_proves_production_outcome_without_cost`,
  `test_checked_production_qa_resolves_original_subscription_without_cost`,
  `test_zero_cost_without_subscription_proof_refuses_every_coverage`,
  `test_paid_credits_and_unknown_routes_refuse_even_with_complete_zero_cost`,
  and `test_corrupt_subscription_consumption_is_unknown`. Real builders and
  actual committed QA record no cost. Original proof/receipt binding is checked,
  with missing/corrupt proof failing closed. Red traces: fix-round-1-red-confirmed.txt,
  fix-round-1-red.txt, fix-round-1-qa-billing-red.txt and fix-round-1-corrupt-billing-red.txt.
- H2 red -> green: `test_candidate_outcome_before_canary_start_is_refused_without_writes`
  and `test_comparison_trial_outcome_reuse_is_refused_independently_of_order`.
  The reuse test ingests an evaluation trial after start, independently proving
  replay exclusion rather than merely failing the ordering gate.
- M2 red -> green: `test_completion_returns_report_for_promotion_grant_on_repeat_and_wire`:
  returned report, repeat, wire digest binding, malformed replies and CLI forwarding.
- H3 has no implementation/test: stopped under 717 because the searched design
  does not settle the project-owner routing/release interface. The full requested
  grep is retained in fix-round-1-routing-design-search.txt. Do not treat a P2
  transition's ready reply as proof that moved routing now observes it.

Final frozen-source selection: **7 modules, 84 tests PASS, 9.6 s test wall time**
(plus 2.9 s discovery / 9.8 s preflight), `metadata_errors: []`,
`budget_failures: []`, `requirement_failures: []`. All **24 S39b tests** pass.
Exact modules and evidence: fix-round-1-final-green.json.run.json and .txt.
The catalogue was regenerated twice byte-identically; GEN passes. Repository
Ruff, shell syntax and diff whitespace checks pass. No existing assertion changed:
all 15 original methods retain their 60 original assertion expressions.

Compatibility/provenance selection: **24 units / 304 tests, 28.3 s**,
metadata/budget errors both empty. All backup/source-copy units pass; the existing
socket QA tests refuse bind (Operation not permitted), S14b CLI cannot restart
its collector, and migration CLI returns service/moved refusals. These require
native validation, not assertion edits. Earlier history API process tests and
learning-engine operational sandbox preflight also require native execution.
The six module traces are retained in fix-round-1-native-needed/ (migration is
split into two units). No blanket green claim is made for this selection.
The earlier core selection's two S39b fixture errors were corrected and are
superseded by the final green run. Across selections, **29 distinct modules ran**.

`native-rerun.sh` now covers all **81 named modules plus the live reply producer**,
including every original op/reply/contract pin and migration/backup/source-copy
module, and the original admission, host-open, stored-context and operational-QA
modules used by the new billing reader. The primary should apply only its known
670 B2 pin, run that script natively, resolve H3, and commit/review. No git writes,
installs, live-service actions, full-suite run or real Podman calls were made.
No test process is left running. The worktree remains on feat/s39b-learning-p2
at 9fa9e507 with this round uncommitted.


## Fix round 2 accepted requirement (decision 722)

S39c owns `trusted_routing_evidence_refs` and the project-store routing read.
S39B-7 supplies the interim fail-closed guard described above. H3 is resolved
by this decision; implementation and red/green evidence follow.

### Round-2 implementation and final evidence

`LearningLedger.routing_candidates` now returns no shared candidates for a moved
project, checking cutover while holding the ledger before any candidate/promotion
read. The guard has no promotion-time or provider exception. CLI/host release
lookup also skips the shared registry after cutover, so even signed shared
releases cannot revive frozen promotions or prevent baseline routing. Provider
selection still uses the installed policy and availability rules.

`learning-route`, trusted host routes and their receipt-authorized fallbacks
carry `learning_routing_note` with the exact sentence in S39B-7. The empty-release
store-free route includes it when the collector confirms cutover. Non-moved
routing and its reply remain unchanged. Result recording uses the same guarded
release lookup. No project-store routing read is added; that remains S39c.
No stored shape, schema, operation, reason code or import-time I/O is added.

- Requested (a): `MovedRoutingTests.test_pre_move_shared_promotion_rolled_back_in_project_is_not_routed`
  verifies a shared promotion routes before a real migration, then performs the
  actual project-owner rollback against the activated import. Both the direct
  shared candidate reader and the host route must ignore the stale promotion.
- Requested (b): `test_moved_shared_promotion_routes_baseline_with_plain_note`
  checks exact baseline execution configuration, baseline selection and note.
- Requested (c): `test_non_moved_shared_promotion_routes_exactly_as_before`
  compares the entire reply with the existing candidate-application behavior.
- `fix-round-2-red.txt` records (a)/(b) failing on the round-1 runtime and (c)
  passing, before implementation. `fix-round-2-green.txt` records all six new
  tests passing (1.286 s), including actual CLI main, the empty-release fast
  route, and refusal to consult shared release authority after cutover.

Fixtures use synthetic durable promotion transitions and the existing synthetic
cohort eligibility seam, not claims of real provider execution or grants. Routing,
migration/import activation and project rollback themselves are real code paths.
Only policy input, release registry and collector/provider ownership are isolated.

Final focused runner: **6 modules, 152 tests PASS, 11.204 s test wall time**
(2.973 s discovery, 9.955 s preflight). All **30 S39b tests** pass and S39B-7 is
`passed`; `metadata_errors: []`, `budget_failures: []`, all workers exit zero.
See `fix-round-2-focused.json.run.json` and `.txt`.

Compatibility runner: **4 modules / 5 units, 133 tests, 20.340 s**, 125 passed,
5 socket-bind errors (`Operation not permitted`) in `test_learning_store`, and
3 existing CLI/service failures in `test_learning_cli_host` / `_records`.
The exact same CLI failures are already retained in `compat-1-failures/1.log`
and `compat-2-failures/1.log`; they are not claimed green. Dispatch preflight's
23 checks pass. `metadata_errors: []`, `budget_failures: []`. Full new traces
are retained in `fix-round-2-native-needed/`; see the compatibility run record.
No test process remains running; no full suite was run.

Catalogue regeneration was twice byte-identical; GEN and repo-wide pinned Ruff
pass, as do diff whitespace and native script syntax checks. The assertion AST
audit confirms **all 24 pre-existing methods retain all 81 assertions unchanged**.
The owner-only B2 pin in assertions.md remains UNAPPLIED; no additional pin edit
is proposed. No git write, install, live-service action or real Podman call was
made. This round remains uncommitted for the primary.

`native-rerun.sh` now has **90 named modules plus the live reply producer**,
including the routing/risk/judgment suites, bridge, dispatch preflight, live-root,
exhaustion and usage-recheck routes, as well as all inherited ledger/CLI/socket
modules. Primary: apply only the known owner B2 pin, run this native script,
then review/commit. H3 needs no further authority decision under decision 722.

## Raw evidence removed (decision 1017)

77 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): canary-feedback-red.txt, canary-missing-qa-red.txt, cli-failed-canary-red.txt, compat-1-failures/1.log, compat-1-failures/12.log, compat-1-failures/18.log, compat-1-failures/4.log, compat-1-failures/5.log, compat-1-failures/7.log, compat-1-timings.json, compat-1-timings.json.run.json, compat-1.log, compat-2-failures/1.log, compat-2-failures/11.log, compat-2-failures/3.log, compat-2-failures/4.log, compat-2-failures/5.log, compat-2-failures/6.log, compat-2-failures/8.log, compat-2-timings.json, compat-2-timings.json.run.json, compat-2.log, compat-3-failures/1.log, compat-3-failures/14.log, compat-3-failures/19.log, compat-3-failures/2.log, compat-3-failures/20.log, compat-3-failures/3.log, compat-3-failures/5.log, compat-3-failures/8.log, compat-3-timings.json, compat-3-timings.json.run.json, compat-3.log, core-failures/2.log, core-failures/3.log, core-failures/5.log, core-tests.json.run.json, core-tests.log, final-tests.log, final-timings.json, final-timings.json.run.json, fix-round-1-copy-provenance.json.run.json, fix-round-1-core.json.run.json, fix-round-1-corrupt-billing-red.txt, fix-round-1-final-green.json, fix-round-1-final-green.json.run.json, fix-round-1-final-green.txt, fix-round-1-focused-green.txt, fix-round-1-green.json, fix-round-1-green.json.run.json, fix-round-1-green.txt, fix-round-1-modules-run.txt, fix-round-1-qa-billing-red.txt, fix-round-1-red-confirmed.txt, fix-round-1-red.txt, fix-round-2-compat.json.run.json, fix-round-2-focused.json.run.json, fix-round-2-green.txt, fix-round-2-red.txt, grant-time-red.txt, green-first.txt, green.txt, isolated-budget-timings.json, isolated-budget-timings.json.run.json, isolated-budget.log, metadata-generate.log, migration-guard-red-replay.txt, red.txt, stable-failures/16.log, stable-failures/22.log, stable-failures/24.log, stable-failures/3.log, stable-failures/6.log, stable-failures/9.log, stable-tests.log, stable-timings.json, stable-timings.json.run.json. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
