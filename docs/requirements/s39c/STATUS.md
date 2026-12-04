# S39c requirements and build status

Worktree: cocolo-s39c, base aa5b5cfc. Changes remain uncommitted for the primary.
Read BUILDER-RULES-0.4.0.md in full, both S39a/S39b review directories, plan M5
(PLAN-0.4.0.md:1911-1915), v2 S39c (:740-744) and decision 728.
Owner history decisions 20 and 23: no paid replay/canary; promotions under a set
grant whose scope derives from evidence. Existing P2 exact evidence-bound grants
remain the authority; no model session can mint or bypass them.

S39C-1: An owner-signed grader calibration is derived, verified and stored with
its attestation on the moved project's store, usable by project comparisons;
unsigned or changed records fail closed and the shared ledger remains retired.
S39C-2: Project canary and promotion grants enforce owner signature, project,
candidate, champion, evidence, bounds, service-clock expiry and durable single
use; rejected requests append nothing and launch nothing.
S39C-3: Moved routing reads only the project store's activated import plus live
state with bounded indexed reads; only released promoted candidates route,
and project rollback, drift or invalidation defeats pre-move shared promotions.
S39C-4: Lift S39B-7's interim pause: moved promoted candidates route normally
without the pause note; baseline bindings remain stable on unchanged installs,
and non-moved routing is unchanged.
S39C-5: learning-route-canary reads the moved project's reviewed case and live
canary state, checked QA and pre-grant champion evidence; stale shared state
never authorizes it.
S39C-6: P1-P3 complete on project stores, calibration is protected against
migration rollback, wire contracts are closed, imports perform no persistence
I/O, and the candidate-pipeline RQ has executable evidence.

The brief's RQ L18 is the former candidate-pipeline label: decision 447
renumbered it L19 (tests/e2e/requirements.json); L18 now means owner landing edits.
No accepted e2e assertion will be silently changed; proposed activation is
recorded in assertions.md for the owner.

Implementation complete; verification and handoff below.

Implementation:
- `learning_contracts.validate_calibration_submission` is a pure closed contract.
  The moved CLI derives a calibration, obtains an owner signature, and sends it
  through existing `history.learning_evaluation` action `calibrate`. The adapter
  asks the collector to verify that exact project/record/signature against the
  current owner key; the owner verifies its bound digest again and atomically
  appends the record plus project_owner_attestations. Comparisons consume it.
- Existing P2 grants remain exact signed evidence-derived grants. Nine scope/time
  mutations, forged signature, no authority, failed atomic commit and exact
  repeat/single-use are covered. This gate already passed on the base; it was
  retained rather than weakened. Canary subscription proof is unchanged (d20).
- `history.learning_routing` is read-only, registered in operation/large-reply/
  owner-authorization/reply tables and closed request/result codecs. Clients get
  at most one general candidate, bound to the requested slice and released digest,
  or a reviewed frozen case plus one current canary candidate. It grants no run.
- Moved lifecycle routing and canary readers ask that project's authenticated owner
  service using its registered canonical root, never the frozen shared lifecycle.
  Unavailable project routing reads keep the baseline with a plain advisory;
  actual store refusals stay distinct. No shared promotion fallback is allowed.
  Task reconnaissance refs use the existing project routing-evidence service.
- Promotion resolution merges activated import transitions before live transitions;
  reverted/drift_detected states and owner rejection suppress a candidate. Signed
  versioned releases remain required. The CLI's interim pause note is removed;
  route_identity still ignores advisory notes for existing route binding parity.
- Reads use existing P1 digest/reference/run indexes and two new optional `slice`
  expression indexes (live/import tables) for candidate task-slice and case outcome
  lookup. ProjectHistory already creates and verifies the exact optional index
  catalogue on open; S39a's backup/reopen/forged-index tests cover the additions.
  Older builds refusing these indexes is consistent with owner 129.3 (no pre-1.0
  backwards runtime opening). No table, record shape, collector op or reason added.
- At most 256 release identities per request; one aggregate P1 count/64 MiB budget
  covers all release dependencies. Canary reads have the same aggregate budget,
  including all candidates of its slice and the case's outcomes. Unrelated lifetime
  outcomes are never scanned, and EXPLAIN proves indexed reads with LIMIT and no
  temp B-tree. Exactly one accepted attested or sealed operational QA source counts.
  Sealed QA verifies digest, linkage, acceptance and seal. No provider is launched.
- grader_calibration joins DERIVED_TYPES, protecting migration rollback.

Red evidence:
`red-corrected.txt` replays corrected tests against aa5b5cfc runtime from a
scratch git archive: 11 tests, 2 failures + 8 errors; only the retained P2 grant
scope test was already green. `red.txt` is the original first run (its calibration
wire fixture missed timeout); the corrected replay removes that fixture error.
`attested-red.txt` proves the attested canary path red before implementing it;
`extra-red.txt` caught an unhashable malformed routing action, now a named refusal.
The native-signature calibration test first failed because the collector's verify
operation only accepted feedback/grants; it now checks calibrations as well.
The end-to-end owner-store test uses current seven-axis task slices with a fixture
adapter proof for calibration and real owner signatures for both P2 grants; the
separate native-adapter test verifies the real calibration signature and project.
These are disposable owner/service tests, not installed-provider execution claims.


Verification (latest tree):
- `verified-focused.json.run.json` is the final named-module proof: P1, P2, P3,
  lifetime-cap guard and root metadata tests. All S39C-1..6 and L19.1..3 must be
  passed, with metadata_errors and budget_failures empty (final counts below).
- `compat-records`: 20 modules / 24 fragments, 363 tests, 25.881 s; 344 pass,
  19 fail. One is the intentionally UNAPPLIED accepted migration routing pin.
  Others cannot bind sockets/start collector/project services in this sandbox;
  traces are retained in compat-records-failures. All backup/restore/migration
  named modules and the prior-source layouts were attempted; metadata/budgets [].
- `compat-contract-routing`: 11 modules, 300 tests, 20.211 s; 295 pass. B2's
  intentionally UNAPPLIED operation pin fails for learning_evaluation (inherited)
  and learning_routing (new); four history socket/process checks fail before ready.
  Other contract, reply compatibility, routing/risk/judgment and P3 tests pass;
  metadata/budgets []. Native reply-producer soak remains for primary.
- `final-project`: 14 modules, 181 tests, 116.657 s; 175 pass, six socket/process
  tests fail (one project QA, five dispatch runtime). Dispatch exceeds its 60 s
  module budget at 116.647 s while waiting for its unavailable account service.
  This is recorded, not waived. Metadata []. P1/P2/P3 and L19 assertions pass.
- Owner pin preview: owner-pin-edits.patch is applied IN MEMORY only; the B2
  operation pin and migration routing assertion both pass (2 tests, 0.717 s).
  The accepted files remain byte-unchanged. No accepted pin edit is applied.
- Import invariant: a fresh isolated Python preloads collector_client's existing
  code/version fingerprint, then guards builtins.open, Path.open and sqlite3.connect
  while importing every changed runtime module and CLI. No persistence access.
- Catalogue regeneration is twice byte-identical; pinned repo-wide Ruff, whitespace
  and native script syntax checks pass. assertion-audit.json shows only the six
  explicitly authorized S39b pause-test/helper assertion updates.

Primary handoff:
1. Review/apply ONLY owner-pin-edits.patch (B2 operation pin only, exact old/new in
   assertions.md), then run native-rerun.sh. It contains 108 named modules,
   including test_learning_cli_records, every located op/reply/contract pin,
   every migration/backup/restore module and every routing module; live reply
   shape runs separately under the soak profile. Batches continue after a failure
   and preserve nonzero exit status, so a pending pin cannot hide later checks.
2. Natively prove sockets/process paths before review (builder rule / decision 649).
   The sandbox does not prove live installed service or provider execution. No
   full suite, real Podman, paid use, install, live-service action or git write
   was performed. Work remains uncommitted on feat/s39c-learning-p3.

Final focused result: 86 tests PASS in 11.202 s; metadata_errors=[], budget_failures=[]; all S39C and L19.1-.3 passed. No test process remains running.


Fix round 1 (supersedes the migration-pin proposal and preview above):
- The accepted migration test is unchanged. Shared trusted_routing_evidence_refs
  again raises LEARNING_MOVED_ERROR for moved cited evidence. All four CLI route
  callers use _trusted_route_evidence, which asks history.routing_evidence for
  moved projects and fails closed on an unavailable project reader.
- New dual-boundary regression: red first (1 failure, 1 error, 0.250 s), then
  green together with the unchanged accepted assertion and project reader
  availability test (3 tests, 0.848 s). See fix-round-1-red.txt.
- S39c's own reader test now targets the separate CLI path; exact invocation
  changes are recorded in assertions.md. The migration patch proposal is removed.
- No git writes, installed-service changes or paid/provider launches.

- Named-module run completed: 427 outcomes, 306 passed, 121 failed/errored;
  elapsed 57.420 s, preflight 9.751 s. All S39C-1..6 passed; S39a 23/23,
  S39b 32/32, S39c 20/20, routing 59/59, CLI boundary 3/3 and metadata 5/5 pass.
  Migration: 15/17 pass, including the accepted exact shared refusal; its two
  CLI service-start checks fail in this socket-denied sandbox (the same
  pre-existing moved-cycle failure is recorded above). Learning store has five
  collector socket errors; bridge has 114 socket/process-tracking failures.
  metadata_errors=[], budget_failures=[]; no test remains running.
  See fix-round-1-summary.json and fix-round-1-green.json.run.json for details.
- Catalogue regeneration is byte-identical; pinned Ruff and git diff --check pass.
  test_learning_migration.py remains byte-unchanged. Native rerun of the nine
  selected modules is required for the sandbox-blocked service/process checks.


## Fix round 2 — decision 731 (head 86013a85)

All existing test assertions and all requirement statements remain unchanged.
No git writes, install, live-service operation or provider launch was performed.

- MED1 / S39C-3,4: ordinary promoted routing starts the moved project's host,
  then asks its store under the calling host's enrolled label. Only an unavailable
  service/transport produces the installed baseline with empty learned digests and
  the plain `learning_routing_note`. Conflict, request-budget and authorization
  refusals keep separate plain reasons. The host, CLI and result readers share
  this handling; canary requests still require a current project-store answer.
  Recovery changes the bound candidate/configuration and therefore cannot silently
  open a baseline route as a learned route. Red-first CLI and ledger evidence:
  `fix-round-2-red-corrected.txt` (7 tests, 11 failed subtests + 1 error before code;
  the error is the missing input-type guard reaching the collector).
- MED2 / S39C-5: ledger success then completion refusal uses the real project
  reader. Another regression freezes shared canary_approved rows while the project
  rolls back, then exercises both ledger and learning-route-canary CLI, requiring
  action=canary, the project refusal, and no shared-record SELECT. The missing
  plain refusal was red first; the existing moved branch is additionally guarded
  by these tests.
- MED3: PLAN-0.4.0-v2.md S39c's old “RQ L18” means candidate pipeline L19.1-3
  after decision 447. S40's old “L19” means conformance, now L20.1; L20.1 remains
  deferred to S40. No current L19 item belongs to S40. L19.1-3 now name executable
  checks in tests/e2e/requirements.json; their exact metadata edits are listed in
  assertions.md. The checks run the installed scene's product imports with real
  disposable project-owner stores/signatures and no skips. L19.1 proves an
  accepted bounded request plus a beyond-budget request with its CLI plain reason;
  L19.2 proves persisted dependency/lifecycle order; L19.3 proves the end state and
  project routing. Registration itself was red first (three empty check lists).
  `fix-round-2-lifecycle-checks.json` proves the exact check bodies on a relocated
  native-package copy. This is not a full installed-service lifecycle claim;
  primary must still run the L19 lifecycle scene natively before sign-off.
- LOW1: routing enrollment follows the actual Codex/Claude host; both were red
  as owner-cli-v1 first (`fix-round-2-host-red.txt`). Owner writes retain owner
  authority. LOW2: moved calibration rejects incorrect labels/configuration
  types plainly; the real conflicting-record wire test already passes, because
  OwnerRecordRefused already inherits HistoryError and the service preserves
  history_conflict. No redundant mapping change was needed.
- LOW3: restore the five original literal UTF-8 strings in lifetime_caps.json;
  decoded values and the additive routing bound remain unchanged. LOW4: refresh
  route_identity's compatibility/outage note. LOW5: an added test uses a nonempty
  release registry omitting the candidate and proves baseline plus empty digests.
- Test-only S39b fixture plumbing now consumes the host_client keyword and mocks
  project-host startup; every existing assertion is unchanged. See
  fix-round-2-assertion-audit.json (AST audit, unchanged migration/B2 pins and
  unchanged lifecycle requirement statements).

Verification is recorded below when complete. Native rerun command list:
`fix-round-2-native-rerun.sh`. The earlier inherited B2 pin proposal is unchanged.


Fix round 2 verification complete:
- Focused named modules: 239 tests, 237 pass, 2 service/socket failures; 22.356 s
  plus 9.307 s preflight. Compatibility: 22 tests, 19 pass, 3 service/socket
  failures; 16.806 s plus 9.751 s preflight. All five failing methods reproduce
  on the original 86013a85 runtime reconstructed in a scratch package (5 failures,
  23.596 s). Evidence: fix-round-2-focused/compat JSON records and failure logs,
  fix-round-2-base-compat.txt. These failures are not waived or reported green.
- Final S39c + lifecycle-registry named modules: 35/35 pass, 7.394 s plus 9.714 s
  preflight; metadata_errors=[], budget_failures=[]; all S39C-1..6 and L19.1..3
  pass in the named owner-store catalogue. See fix-round-2-final.json.run.json.
- Moved-canary branch deletion IN MEMORY fails both ledger and CLI subtests plus
  the live-then-completed ledger regression (fix-round-2-canary-mutation.txt).
- All three exact lifecycle check bodies pass against a relocated package copy,
  2.459 s total, including product-import-origin pins; the actual installed L19
  scene is pending primary native verification. No installed-service claim.
- Catalogue generated twice byte-identically; pinned repo-wide Ruff, shell syntax
  and git diff --check pass. Existing assertion ASTs, accepted migration/B2 pins,
  lifecycle requirement statements and decoded lifetime-cap values are unchanged.
- No test remains running. No git writes. Primary native socket/process and L19
  lifecycle verification is the remaining handoff step, via
  fix-round-2-native-rerun.sh (inherited full native inventory remains in
  native-rerun.sh). Evidence paths use ~ instead of the account's home path.

## Native L19 timeout diagnosis (2026-11-29)
- The primary's 900 s `--flows L19` timeout is slowness, not a hang, and not S39c: a partial run also
  runs the every-flow G1..G9 checks (~620-930 s at jobs 1); the three `setup_added` lines are G7's.
- The three L19 checks alone pass natively on 820eb62c in 29.7 s (27.259 / 0.840 / 0.822 s).
  Same G sequence on S39b aa5b5cfc (still in G3 at 200 s). No code changed. Evidence:
  l19-native-diagnosis.txt. Run the gate with --jobs 4 and a timeout above ~300 s plus margin.


## Raw evidence removed (decision 1017)

23 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): attested-red.txt, compat-contract-routing.json.run.json, compat-records.json.run.json, extra-red.txt, final-project.json.run.json, fix-round-1-green.json, fix-round-1-green.json.run.json, fix-round-1-green.txt, fix-round-1-red.txt, fix-round-2-compat.json.run.json, fix-round-2-final.json.run.json, fix-round-2-focused.json.run.json, fix-round-2-host-red.txt, fix-round-2-red-corrected.txt, fix-round-2-red.txt, fix-round-2-registry-red.txt, focused-green.txt, green-initial.txt, green-round1.txt, green-round2.txt, red-corrected.txt, red.txt, verified-focused.json.run.json. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
