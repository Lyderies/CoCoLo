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
| AB13 / H-N094B-AB13 | Source reopen mismatch persists the rejected dev/ino, retaining its empty staging and original expected-child binding. No empty-staging housekeeping discards rejection evidence. Every retry performs a bounded read-only evidence preflight before deleting any descendant; an empty bound stage, rejected inode or mismatched staged tree refuses. If rejection persistence fails, the earlier durable empty-stage intent still blocks adoption. `test_source_reopen_rejection_survives_repeated_retries` and `test_source_rejection_persist_failure_still_blocks_retry_deletion` reach production `_remove` / recorded cleanup and preserve replacement identity through three retries. |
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
| Rejection-list qualification | A bounded quarantine of actually sampled rejected dev/ino pairs within THIS custody record, not a general ownership list, path blacklist, cross-record ban or proof of absence. Never adopt an entry merely because it is absent from the list. Durable staging bindings and expected identities remain necessary; read-only preflight protects incomplete rejection persistence. Inode reuse can conservatively retain custody; it never grants deletion. Saturation cannot silently reset the list. |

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
