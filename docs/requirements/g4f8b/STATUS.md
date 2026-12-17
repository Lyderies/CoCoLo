# F8b status — Fix round 2

Worktree g4f8b, branch fix/113-f8b, starting revision f761ba1b1.
Last authorized fix round implemented; changes intentionally uncommitted under the
Codex sandbox rule. No git commit was attempted. Runner OFF. Fakes only: no real
credentials/sign-in files read, copied or logged; no install, live sign-in,
activation, push or service changes. No raw logs or evidence files enter the repo.
Both 040-g4-f8b-confirm-run-20261218-101250 review replies were read in full.

## Corrections (G4F8-1 / D1849)

- A single cleanup allowance starts with first cleanup. Active observation pauses
  its clock without replenishing time already consumed. Sticky expiry bars
  publication and retries, but every registered writer/observer gets one anchored,
  kernel-child/group/session-checked termination attempt even after expiry.
- Binding completion, writer custody and staging removal are separate outcomes.
  Main returns failure on incomplete close even after successful binding. Expiry
  during removal retains the known-stopped custody result. A successful final root
  rmdir completes removal even if the clock expires immediately afterward.
- Staging root is pinned by an O_DIRECTORY|O_NOFOLLOW descriptor and captured
  device/inode identity. Recursive traversal, unlink and rmdir use directory
  descriptors, with no-follow opens and identity checks before descent/removal.
  Root symlink substitution, root-directory replacement (including repeat close)
  and a child swap cannot redirect deletion to fake external sentinels.
- Unsafe-entry matrix freezes monotonic time; the 100 ms cutoff and removal's own
  mid-walk deadline have separate deterministic tests. Linux normal-exit coverage
  now requires captured PID/starttime disappearance AND ECHILD, restoring the
  previously weakened liveness requirement. Linux execution remains outstanding.
- All assertion changes and three runtime AST inventory pins are old -> new in
  assertions.md. No new process sinks, requirements, module moves or release pins.

## Red -> green evidence

Red-test file: packages/codex-agents/tests/test_golive_u21_binding.py.
Primary must preserve red then green; this builder cannot commit.
- Initial pre-fix red: 117 tests / 8.857s, 9 behavioral assertion failures plus
  the known activation kernel-identity failure, no errors.
- Expanded pre-fix red: 119 tests / 8.612s, 11 behavioral assertion failures plus
  activation, no errors. For this second red proof, only the runtime was restored
  to HEAD while the final regression tests ran; fixed runtime was then restored.
- Red -> green names: test_slow_successful_observation_signals_observer_group,
  test_live_observer_timeout_signals_observer_group,
  test_expiry_still_signals_every_owned_live_group_once,
  test_close_expiry_mid_removal_preserves_known_writer_custody,
  test_close_expiry_after_final_rmdir_reports_complete_removal,
  test_main_reports_binding_and_cleanup_boundaries,
  test_owner_entry_reports_completed_binding_with_incomplete_removal,
  test_staging_root_substitution_never_deletes_external_files,
  test_staging_root_directory_replacement_fails_identity_check and
  test_staging_child_swap_never_redirects_deletion.
- test_remove_staging_own_mid_walk_deadline and the separate sweep cutoff were
  already green on the pre-fix runtime; these close coverage gaps, not new defects.
- Existing observe-expiry test now advances time inside cleanup rather than during
  active observation; its no-publication/no-retry/retention assertions are intact.

## Final verification

All named module tests use the control worktree's tools/run-tests.sh, the wrapper's
read-only Python and temporary environment, branch fix/113-f8b and
COCOLO_SKIP_REAL_PODMAN=1.
- Codex: tests.test_golive_u21_binding, tests.test_runner_check_authority,
  tests.test_lifetime_cap_guard, tests.test_golive_activation,
  tests.test_golive_git_inventory, tests.test_s1_launch_inventory,
  tests.test_review_verdict_required, tests.test_golive_helpers,
  tests.test_providers and tests.test_app_server: 332 tests / 45.603s,
  metadata_errors []. Only two known sandbox failures:
  AuthorityTests.test_E3_real_kernel_identity_is_available_for_native_lifecycle and
  OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing.
  Both require native kernel process/boot identity unavailable in this sandbox.
  Binding and all new regression cases pass; three Linux lifecycle cases skipped.
- Root: test_generate_test_metadata and tests.test_s1_launch_metadata: 9 tests /
  17.772s, OK, metadata_errors [].
- Guarded parallel_tests for the changed binding module: exit 0, 5.376s test
  execution (4.088s discovery + 14.003s preflight), metadata_errors []; no
  requirement failures. Three Linux cases remain skipped.
- Catalogue regenerated twice, byte-identical SHA256
  5aa5306967230e9c0ff183def9659749ca7918ae6d5ffbd8f4fbe6f084db73be.
- Ruff check . and git diff --check pass.
- Native rerun escalation was rejected by automatic approval review with
  "approval request failed". Primary must collect native/Linux and owner-live
  evidence; no blanket suite pass or Linux kernel success is claimed.
- No test process or wrapper run remains in flight.
- Wrapper logs, guarded run records and temporary fake fixtures remain only under
  /private/tmp for primary cleanup. No raw evidence is written into this worktree.

## Outgoing hand-offs

| ID | Source | Exact obligation | Proof | Receiver/stage |
|---|---|---|---|---|
| H-G4F8B-1 | docs/requirements/g4f8b/REQUIREMENTS.md:3 | Real successful/re-sign-in binding for both providers through cli.py vm-sign-in and trusted observations; review isolation and external writer custody. H-U21-B-1 stays open in U21-CHECKLIST.md. | owner-live + review | G3 / G4.6 and U21 Stage 0 before activation |
| H-G4F8B-2 | docs/requirements/g4f8b/REQUIREMENTS.md:7 | Run native-codex-modules.txt and native-root-modules.txt on the frozen candidate, including all three Linux lifecycle cases, then primary affected/security review. Stage the new owner_vm_login.py before index-selected installer/attestation tests; do not weaken package allowlists. Require metadata_errors []. | native + review | Primary before F8b acceptance/merge |
