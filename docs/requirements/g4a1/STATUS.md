# G4 A1 status — contained cleanup windows

Base **3ddb2e6bd**, branch **fix/114-a1**, batch 0.8.113. COCOLO-EXCEPTION
builder; changes remain **UNCOMMITTED** as required for Codex sandbox routes.
Requirements preceded red tests and implementation. Runner OFF, containers OFF;
only temporary filesystem fixtures and fake activation were used. No engine,
credentials, installed runtime, container_launch.py or proxy source was touched.

## Incoming obligations and disposition

Authority: reviews/040-n094b-confirm1/STATUS.md AB9/AB12/AB13 and
H-N094B-LATER; docs/requirements/n094/STATUS.md activation blockers.

| Obligation | Implementation and unit disposition |
| --- | --- |
| AB13 / H-N094B-AB13 | Source reopen mismatch persists the rejected dev/ino, retaining its empty staging and original expected-child binding. No empty-staging housekeeping discards rejection evidence. Every retry performs a bounded evidence preflight (only its shared-tree traversal is read-only; it persists private intent/evidence) before deleting any descendant; an empty bound stage, rejected inode or mismatched staged tree refuses. If rejection persistence fails, the earlier durable empty-stage intent still blocks adoption. `test_source_reopen_rejection_survives_repeated_retries` and `test_source_rejection_persist_failure_still_blocks_retry_deletion` reach production `_remove` / recorded cleanup and preserve replacement identity through three retries. |
| AB9 | All custody `unlink` / `rmdir` syscalls now occur only in `_remove_entry_at`, with a pinned owner-only parent and immediate no-follow dev/ino recheck. This covers final isolated root/tree removal, staging cleanup/recovery, scanned leaves, private export handover, failed atomic-write temporary cleanup and external marker removal. Marker removal carries the identity sampled by `_remove`, rather than adopting a fresh replacement. Leaf name mismatch persists its rejected identity too. `test_final_detached_identity_rechecked_before_rmdir`, `test_checked_delete_preserves_replacements_and_pins_parent`, and `test_final_leaf_rejection_is_durable_across_retries` prove directory/file/link replacements and parent-path replacement survive. |
| AB12 / H-N094B-AB12 | Recorded empty root staging is reclaimed only AFTER the recorded run is found and removed in the same attempt. Staging identity is rechecked, emptiness is checked through its pinned descriptor, and the binding is dropped only after removal/fsync. Resumed nested staging drops its binding only after its owned tree is removed. Any unresolved binding prevents terminal removal. Empty ambiguous nested staging, missing run identities, unowned replacements and unknown staging remain retained with private custody. `test_empty_root_staging_is_reclaimed_only_after_owned_run_removal` proves no leak outlives discarded private custody; `test_empty_interrupted_staging_retains_binding_and_reports_unknown` proves conservative retention. |
| AB12 first error | Staging/temporary housekeeping preserves the first exception when later housekeeping also fails, with a fixed diagnostic. `test_detach_surfaces_first_error_when_housekeeping_also_fails` requires the original error object and durable intent. `verify_contained_mount` preserves the first public refusal (`preparation_not_authorized`), chains a failing `remove_created` exception as its cause, emits a fixed cleanup-failure diagnostic, and leaves private custody. `test_mount_refusal_surfaces_first_error_and_retains_cleanup_failure` proves both remain visible. |
| AB12 saturation | At 64 retained rejected identities, persist evidence and refuse all further shared access on retries. Never evict evidence or turn saturation into absence. The existing 8192-byte atomic-record bound remains; failure to persist retains earlier detachment intent. `test_rejection_saturation_retains_custody_before_shared_access` proves the persisted record is unchanged, the source survives and a fixed saturation diagnostic is emitted. Bounds are registered in lifetime_caps.json. |

AB9 reachability qualification: `codex_preparation._write_owner_marker` has an
older private-marker error unlink with no preceding identity-authorization check;
it runs BEFORE `contained_export` in `_build`, before any shared allocation or
child access. The production `_build` branch in
`test_checked_delete_preserves_replacements_and_pins_parent` injects a short
marker write and observes its unlink while shared `workspaces` is still absent.
It cannot reach shared/staging deletion and is outside this
identity-check window. The unchanged private-folder remover runs only after
shared proof; it is not used to remove shared trees. Portable unlink/rmdir cannot
atomically compare an inode: AB9 uses the requested verified-parent + dir_fd +
final identity-recheck boundary. All child namespace writers MUST already be
stopped (existing AB4, lane C/Cd / U21 obligation); A1 does not claim that gate.

## H-N094B-LATER explicit dispositions

| Concern | Disposition |
| --- | --- |
| Retry diagnostics | Implemented: production `_remove` emits only the fixed `Contained cleanup unproved; private custody retained for retry.` diagnostic, never exception text, paths or record contents. Saturation and secondary-housekeeping failures have separate fixed diagnostics. The rejection-persist-failure regression requires retry diagnostics. No persistent retry history or unbounded log list is introduced. |
| Terminal removed retention | Retained until private cleanup succeeds. `removed` is persisted only after shared removal and resolution of all detachment bindings. It short-circuits shared reopening on later authorized retries. Runner-off still refuses and keeps custody even for terminal records. `test_terminal_removed_custody_survives_private_cleanup_failure` and existing `test_removed_phase_does_not_reopen_or_scan_shared_root` prove this policy. |
| Marker lookup errors other than ENOENT | Implemented fail-closed observation: only ENOENT means absent. When both internal custody files are missing, external marker presence OR a lookup error prevents host fallback and private deletion. Existing absent-private logic also retains on non-ENOENT. `test_marker_lookup_error_and_marker_only_crash_retain_private_custody` reaches both cleanup entries and forbids private removal. |
| Marker-only crash leaks | Explicitly retained with custody. The marker has no root/run identity and cannot authorize scanning/adoption/deletion. No automatic marker-only GC is introduced; manual adjudication or a later explicitly authorized recovery design must establish shared absence. Serialization and invalid-component assertions now require retained private custody and exact external marker bytes; zero shared writes remain required. |
| Rejection-list qualification | A bounded quarantine of actually sampled rejected dev/ino pairs within THIS custody record, not a general ownership list, path blacklist, cross-record ban or proof of absence. Never adopt an entry merely because it is absent from the list. Durable staging bindings and expected identities remain necessary. Pending leaf/preflight intent blocks retries if evidence persistence fails; removal_begun is persisted before freeing the run inode and forbids later inode-only adoption. See Fix round 1; this protection must not be inferred from rejection-list membership alone. Saturation cannot silently reset the list. |

## Red evidence (before corresponding product changes)

Red-test file: **packages/codex-agents/tests/test_contained_preparation.py**.

- Initial named contained + lifetime + activation: **73 tests / 46.318 s**,
  8 failures + 1 error: seven new regression methods demonstrated product gaps;
  activation contributed its known sandbox boot-identity failure. Lifetime passed.
- Empty root-staging follow-up: **26 tests / 9.403 s**, one new leak assertion
  plus known activation failure, before the reclamation correction.
- Durable leaf rejection follow-up: **26 tests / 8.825 s**, one new absent
  rejection-evidence assertion plus known activation failure, before correction.
- The first-error fixture was corrected to fail only shared `rename(..., 'tree')`,
  permitting the private intent rename first. Its error identity/retention
  assertions were preserved; see assertions.md.

## Verification

- Final named core: **93 tests / 47.378 s**. All **53 contained**, **7 lifetime**
  and **11 review-verdict** tests pass; `metadata_errors: []`. The three failures
  are two inventory assertions from unchanged-base stale pins and the known
  activation boot-identity sandbox assertion. A1's two runtime pins match.
- Final named affected run (all nine listed codex modules): **310 tests /
  83.104 s**. The **148-test contained + health + lifetime + review-verdict lane
  passes**, including all **53 contained** tests and both final strengthened
  assertions; `metadata_errors: []`. Workspace's 36 tests also pass. Remaining
  **4 failures / 43 errors**: preparation's 32 sandbox `ps` PermissionErrors;
  mounts' 11 native-scratch errors plus the known machine_share_protected versus
  guest_mounts_incomplete mismatch; two unchanged-base inventory assertions;
  one known activation boot-identity assertion. No A1 regression assertion failed.
  This is NOT native acceptance evidence. Earlier 305-test / 58.350 s broader
  run preceded catalogue regeneration and therefore also reported metadata /
  runner-registry errors; final affected run resolves those.
- Root `test_generate_test_metadata tests.test_s1_launch_metadata`:
  **9 tests / 18.238 s PASS**, `metadata_errors: []`.
- Catalogue regenerated twice byte-identically with the required read-only test
  interpreter; SHA256
  `72cdcdc2d2b883e1f0c9a97acc07204c0de80c9a08dae6e0b9758e860aee0cda`.
  Existing contained module stage/layer/timing registrations are retained; new
  G4A1 requirement IDs are registered via tests/requirements/g4a1.json.
- Final parallel contained validation: **53 PASS / 48.3 s**,
  `failed_units: []`, `metadata_errors: []`; all four G4A1 requirements
  demonstrated. An earlier same-runtime pass also had 53 PASS / 51.6 s.
- Pinned Ruff 0.16.3 and `git diff --check`: PASS.

No `test_n094*` modules are present in this tree; the only present
`test_contained_*` module is included in every core run.

The system interpreter lacked Hypothesis for catalogue discovery; regeneration
was rerun successfully with cocolo-tfvenv. No dependency was installed.
Native fake-only rerun via the named wrapper was attempted with escalation;
the tool rejected it with **"approval request failed"**. No native run started.

Inventory baseline proof: recomputed HEAD sources have the same stale digests
as the untouched working files for adapters/contained_transport.py,
container_launch.py, egress_proxy.py, login_proxy.py, login_store.py,
result_scrubbing.py, review_runner.py and runner.py. Their inventory rows were
left untouched. Only contained_custody.py and codex_preparation.py pins change,
with exact old -> new hashes and two behavioral expectation changes recorded
in assertions.md. No spawn sites changed.

## Outgoing hand-offs

- **H-G4A1-NATIVE** — source: this verification section and
  `packages/codex-agents/native-package/.codex/orchestration/codex_agents/contained_custody.py:109`
  (`_remove_entry_at`) and the adjacent `codex_preparation.py:123`
  (`verify_contained_mount`).
  Receiver **primary / G4 / U21 activation checklist**, before enabling runner
  or containers. Proof class **native + review**: rerun named codex modules
  `tests.test_contained_preparation tests.test_codex_preparation
  tests.test_golive_mounts tests.test_workspace tests.test_health_workspaces
  tests.test_lifetime_cap_guard tests.test_golive_activation
  tests.test_golive_git_inventory tests.test_review_verdict_required`; root
  `test_generate_test_metadata tests.test_s1_launch_metadata`.
  Resolve the unchanged-base stale inventory pins in the receiving batch;
  preserve lane C/Cd's AB4 stopped-child precondition. A1's implementation/unit
  closure does not enable activation or waive earlier AB7/H-N094-ORPHAN duties.

Raw logs remain under /private/tmp/g4a1-*.log and wrapper rt-g4a1-* folders for
owner cleanup. No commit, push, install, full/heavy run or live-engine check.

## Fix round 1

Authority: 2026-12-18 fix brief and both full review replies from
040-g4-a1-review-run-20261218-080927. Base 2f7c8a385; uncommitted Codex
sandbox changes, Runner OFF, fake filesystem evidence only.

1. G4A1-AB12 freed run identity: `removal_begun` is persisted immediately
   before final run rmdir, including isolated recovery. Every retry in this
   state refuses before opening shared custody; no dev/ino-only adoption.
   Red -> green: `test_retry_after_run_deletion_refuses_reused_identity`.
2. G4A1-AB9/AB13 leaf rejection: `leaf_pending` is durable before final leaf
   checking/unlink; clear it only after successful unlink and directory fsync.
   Rejection-write failure leaves retry refusing, even with 63 prior rejections.
   Red -> green: `test_failed_leaf_rejection_persistence_refuses_retry` (0/63).
3. G4A1-AB13 preflight reopen: persist `preflight_pending` before reopening
   each sampled child, record any mismatch as a rejection, and refuse ambiguous
   retries. Preserve the exit identity check with the same durable intent.
   Red -> green: `test_preflight_reopen_substitution_preserves_replacement`.
4. G4A1-AB12 staging recovery: require the exact durable stage dev/ino -> run
   dev/ino binding before accepting its tree or deleting its parent. The test
   moves the owned tree into an unbound replacement; it never restores custody.
   Red -> green: `test_unbound_staging_parent_containing_owned_run_is_preserved`.
5. G4A1-LATER capacity cost: marker-only retention deliberately holds a lane
   slot AND its reserved bytes until explicit adjudication proves safe release.
   It can exhaust preparation capacity. The same conservative capacity cost
   applies to ambiguous removal/leaf/preflight intent. Keep the refusal; no GC
   or dev/ino-only recovery is authorized. Existing red -> green coverage:
   `test_marker_lookup_error_and_marker_only_crash_retain_private_custody` and
   `test_custody_serialization_failure_cleans_both_locations`. Corrected the
   stale initial-write comment; the earlier broad inode-safety claim applies
   only with the durable intent/binding checks now described here.
6. G4A1-AB12 first error: capture the protected operation's error explicitly,
   replacing both sys.exception() uses; unrelated outer handled exceptions
   cannot suppress housekeeping failures. Red -> green:
   `test_outer_handled_error_does_not_suppress_temporary_cleanup_error`.
   Both source substitution tests assert the exact sampled-child-to-stage
   mapping; the failed-persistence test now preserves nonempty content too.
   Restored pre-A1 lifetime inventory formatting, with additions only at END
   of sites. Pre-approved pins old -> new are in assertions.md (D1849).

Red-test file: packages/codex-agents/tests/test_contained_preparation.py.
Before product edits, the wrapper ran 83 tests / 47.245 s: five new cases
exposed six regression outcomes (leaf 0/63 failures; absent preflight rejection;
missing removal phase; suppressed housekeeping error; deleted unbound stage).
The separate activation boot-identity sandbox assertion also failed.
First green core: 83 tests / 46.570 s; all 58 contained and 7 lifetime tests
passed; only the same activation sandbox assertion failed.
Final verification follows below. No raw logs/evidence files are added to Git.

### Fix round 1 final verification

- Final core wrapper: **83 tests / 46.887 s**; **58 contained + 7 lifetime
  pass**. Only activation's known sandbox `boot is None` assertion fails.
- Affected wrapper: **358 tests / 84.742 s**, 4 failures + 45 errors.
  The four failures are two stale inventory assertions, the boot assertion,
  and mounts' scratch-dependent machine_share_protected/guest_mounts_incomplete
  mismatch. Errors: 32 preparation + 2 verifier preparation `ps` permission
  failures, and 11 mounts native-scratch failures. All contained tests pass.
  Exact modules: codex `tests.test_contained_preparation
  tests.test_codex_preparation tests.test_codex_verifier_preparation
  tests.test_golive_mounts tests.test_workspace tests.test_health_workspaces
  tests.test_lifetime_cap_guard tests.test_golive_activation
  tests.test_golive_git_inventory tests.test_review_verdict_required
  tests.test_golive_custody`. The final production diff is confined to custody;
  codex_preparation.py is unchanged from base.
- Independently recomputed inventory: eight mismatched module AST rows are
  byte-equivalent ASTs to HEAD (contained_transport, container_launch,
  egress_proxy, login_proxy, login_store, result_scrubbing, review_runner,
  runner). The changed custody AST matches its new pin. These baseline rows
  were preserved; no other pin was refreshed.
- Root wrapper `test_generate_test_metadata tests.test_s1_launch_metadata`:
  **9 PASS / 20.217 s**, `metadata_errors: []`.
- Required parallel metadata execution: contained **58 PASS / 52.981 s**, exit
  zero and `metadata_errors: []`. Existing layer/stage/timing module entries
  remain valid; the five new checks use existing G4A1 requirement IDs.
- Catalogue regenerated twice byte-identically: SHA256
  `36ea3fb0dc5a5c549931f447bbded4109ade62c0db947213fde668381fabfd35`.
  Pinned Ruff 0.16.3 and whitespace check PASS.
- Native replay of the exact 11-module affected command was requested because
  of sandbox failures. The tool rejected it: **approval request failed**.
  No native run started. H-G4A1-NATIVE remains with primary / G4 / U21:
  run the above 11 codex modules plus the two root modules using the control
  worktree's tools/run-tests.sh against this worktree, branch fix/114-a1,
  before activation. This is unit evidence, not native acceptance.

All seven changed files remain uncommitted. No raw logs or evidence files
were added to the repository; only wrapper-owned temporary outputs remain.
No credentials were accessed, no live engine was called, and no commits,
installs or running tests remain from this fix round. Marker-only and ambiguous-intent capacity remains charged
until adjudication; no owner policy decision is requested by this change.


## Fix round 2

Authority: final fix brief, worker-reply.txt and vresult.json read in full from
040-g4-a1-confirm-run-20261218-100817. Starting HEAD 38ad03353782a07f9ec2349951e8dc114569b435,
branch fix/114-a1. COCOLO-EXCEPTION; Runner OFF, fake filesystem fixtures only.
No product behavior changes: custody differs only in its preflight docstring;
ASTs excluding docstrings compare equal to starting HEAD.

1. G4A1-AB12 reused-identity regression now applies one identity transformer to
   DirEntry.stat, os.stat and os.fstat, preserving real metadata except dev/ino
   for the replacement. Explicit discovery and opened-descriptor checks prove
   BOTH see the recorded run identity. The real remover runs if reached;
   replacement-file existence/content, refused cleanup and no remover call
   remain required. The final phase assertion reloads persisted custody instead
   of inspecting the cached pre-retry record (old -> new in assertions.md).
   Red-test file: packages/codex-agents/tests/test_contained_preparation.py.
   Red proof through tools/run-tests.sh: temporarily remove ONLY
   `removal_begun` from remove_contained_run's early refusal set, leaving
   leaf_pending/preflight_pending and all persistence unchanged. Run
   codex tests.test_contained_preparation.ContainedPreparationTests.test_retry_after_run_deletion_refuses_reused_identity:
   **1 test / 2.925 s, FAIL** at the replacement-file existence assertion:
   retry deleted the other lane's valuable file. Restore the guard immediately.
   Green proof is the final full 58-test contained module pass below. The final
   no-remover-call assertion uses a wraps spy, preserving real deletion in a
   regressed implementation rather than intercepting it with a raised error.
2. G4A1-AB13 documentation: only shared-tree traversal is read-only; private
   intent/evidence persistence occurs during preflight. Clarified the custody
   docstring, incoming obligation above and assertions.md. Custody's docstring
   AST pin old -> new is recorded in assertions.md under D1849; no spawn sites
   changed and no unrelated pins were refreshed.
3. Lifetime inventory verified with exactly
   `git diff 3ddb2e6bd -- packages/codex-agents/tests/lifetime_caps.json`:
   its sole hunk appends four new entries at the END of sites. No unrelated
   escaping, indentation or prior content changes remain; no restoration edit
   was needed. Parsed comparison also confirms every existing site and all
   non-sites content are unchanged, with existing key order preserved.

Final named wrapper checks (no full/heavy or engine run):
- Codex tests.test_contained_preparation tests.test_golive_git_inventory
  tests.test_lifetime_cap_guard tests.test_golive_activation:
  **87 tests / 48.656 s, 3 failures, 0 errors**. All **58 contained** and
  **7 lifetime** tests pass. Inventory fails its two whole-inventory equality
  assertions; activation fails its known sandbox `custody['boot'] is None`
  assertion. The earlier same-module run was 87 tests / 47.503 s with the same
  three failures, before refreshing the documentation-only custody pin.
- Root test_generate_test_metadata: **8 PASS / 11.570 s** through the wrapper.
- Independently recomputed inventory after the custody pin update: exactly
  eight module AST mismatches remain (contained_transport, container_launch,
  egress_proxy, login_proxy, login_store, result_scrubbing, review_runner,
  runner); every corresponding source is byte-identical to starting HEAD.
  Custody's new pin matches. These pre-existing rows remain for the receiving
  batch, as required by H-G4A1-NATIVE; this run is not native acceptance.
- Pinned Ruff 0.16.3 `ruff check .` and `git diff --check`: PASS.

All five round-2 changed files remain uncommitted; no git commit was attempted.
No raw logs/evidence files were written into the repository. Wrapper-owned
temporary outputs are retained under /private/tmp/claude-501/rt-g4a1-* for
owner cleanup. No real credentials were read, copied or logged. No tests remain
in flight. H-G4A1-NATIVE and the stopped-writer prerequisite remain with primary.
