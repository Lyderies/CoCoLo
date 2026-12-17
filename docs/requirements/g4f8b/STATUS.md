# F8b status — Fix round 1

Worktree g4f8b, branch fix/113-f8b, starting revision 2947443a4.
Fix round 1 implementation complete; uncommitted under the Codex sandbox rule.
Runner OFF. No commit, install, live sign-in, activation, push or service changes.
Only fake credentials/sign-in fixtures were used. No raw logs/evidence enter the repo.
Acceptance remains pending primary native/Linux validation and review.

## Corrections and production behavior

G4F8-1 / D1849: reviewed worker-reply.txt and vresult.json in full before edits.
- One lazy four-second transaction cleanup deadline is carried through login cleanup,
  both observer cleanup callers, observe/finally and close. Expiry is a terminal
  retention decision, including after a would-succeed retry. Publication checks the
  same budget. Prelaunch staging inspection has its own bounded scan; final staging
  removal uses the transaction deadline, with incremental non-following enumeration
  and checks around removal operations rather than glob/rmtree.
- Observer wrappers expose streams/PID and anchored wait/poll/signals only. Raw
  communicate/context/Popen reaping is unavailable. providers.stop_process_group
  and ReadOnlyAppServerSession.close delegate to anchored transaction cleanup.
  Claude re-resolves and compares the executable/digest before observing identity.
- Linux fixture signals require WNOWAIT kernel child ownership. Removed post-reap
  helper signalling; replacement setup is inside subreaper restoration protection.
- Added direct protected-copy vm-sign-in refusal through cli.main, ordinary model
  dispatch (login=False) preservation, inexhaustible expiry clocks, asserted actual
  killpg invocation and full owner-sweep unsafe-entry retention (including hardlinks).
- Rejected unshipped 7e7e985c cli.py digest removed from HELPER_DIGEST_HISTORY.
  All changed assertions and four runtime modules' AST pins are old -> new in
  assertions.md. Existing process sinks and release/version pins are unchanged.

## Red -> green evidence

Red-test files: packages/codex-agents/tests/test_golive_u21_binding.py and
packages/codex-agents/tests/test_runner_check_authority.py (the new direct refusal
coverage was already green; behavior defects were red in binding).
No git commit was attempted; primary must preserve the red/green sequence.

- First red wrapper run: 103 tests / 8.612s, 7 failures + 1 error, including
  observe/close retry expiry, raw poll forwarding, unowned fixture signal, missing
  Claude digest comparison and rejected helper digest; one pre-existing activation
  kernel-identity failure is included in that count.
- Expanded red wrapper run: 162 / 22.317s, 10 failures + 1 error, adding owner
  hardlink retention and staging-deadline failures, plus both existing native
  authority/activation failures. No StopIteration is used as failure evidence.
- Final binding coverage passes, including
  test_observe_expiry_is_terminal_through_finally_and_close (both providers),
  test_expired_writer_cleanup_retains_staging,
  test_login_cleanup_expiry_remains_terminal_on_close,
  test_observer_methods_never_forward_raw_reaping_or_signalling,
  test_shared_observer_cleanup_uses_transaction_anchor,
  test_claude_observation_rejects_changed_executable,
  test_linux_fixture_refuses_unowned_file_pid,
  test_owner_sweep_retains_full_unsafe_entry_matrix and
  test_rejected_unshipped_helper_digest_is_not_admitted.
- Three Linux-only lifecycle cases remain skipped on this macOS host. No Linux
  kernel success or owner-live evidence is claimed.

## Final verification

All named tests used the control worktree's tools/run-tests.sh, the wrapper Python
and temporary environment, COCOLO_SKIP_REAL_PODMAN=1, branch fix/113-f8b.
- Codex modules: tests.test_golive_u21_binding, tests.test_runner_check_authority,
  tests.test_providers, tests.test_app_server, tests.test_golive_helpers,
  tests.test_golive_git_inventory, tests.test_s1_launch_inventory,
  tests.test_review_verdict_required, tests.test_lifetime_cap_guard,
  tests.test_golive_activation. Combined 320 tests / 54.833s; two failures only:
  AuthorityTests.test_E3_real_kernel_identity_is_available_for_native_lifecycle and
  OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing.
  Both lack the native process/boot identity in this sandbox. Other checks pass;
  three Linux lifecycle tests skipped. metadata_errors [].
- Root test_generate_test_metadata and tests.test_s1_launch_metadata: 9 tests /
  23.025s, OK, metadata_errors [].
- Guarded parallel_tests for both changed test modules: elapsed 22.1s,
  metadata_errors []; binding passes, authority has only the same native-identity
  failure. No blanket suite pass is claimed.
- Catalogue regenerated twice, byte-identical SHA256
  63388179594109775874f12372fcdb3565881a80805e48bd886c69df3baa3b72.
- Native rerun escalation was rejected by automatic approval review with
  "approval request failed". Primary must run the complete native module lists;
  tests.test_app_server and tests.test_providers were added to the Codex list.
- Ruff check . and git diff --check pass. Existing ignored source __pycache__
  files have timestamp 2026-12-18 05:26:04, before this 08:36 builder; left intact.
- No test processes remain in flight. Wrapper logs/temporary fake fixtures remain
  under /private/tmp for primary cleanup; no raw evidence files were added here.

## Outgoing hand-offs

| ID | Source | Exact obligation | Proof | Receiver/stage |
|---|---|---|---|---|
| H-G4F8B-1 | docs/requirements/g4f8b/REQUIREMENTS.md:3 | Real successful/re-sign-in binding for both providers through cli.py vm-sign-in and trusted observations; review isolation and external writer custody. H-U21-B-1 stays open in U21-CHECKLIST.md. | owner-live + review | G3 / G4.6 and U21 Stage 0 before activation |
| H-G4F8B-2 | docs/requirements/g4f8b/REQUIREMENTS.md:7 | Run native-codex-modules.txt and native-root-modules.txt on the frozen candidate, including all three Linux lifecycle cases, then primary affected/security review. Stage the new owner_vm_login.py before index-selected installer/attestation tests; do not weaken package allowlists. Require metadata_errors []. | native + review | Primary before F8b acceptance/merge |
