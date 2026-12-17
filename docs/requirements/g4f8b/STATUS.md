# F8b status — D1882 redo

Worktree g4f8b, branch fix/113-f8b, base 731b59aab. Implementation complete for
primary native validation and review; acceptance is NOT claimed. All changes are
uncommitted under the Codex builder rule. Runner OFF. No install, live sign-in,
commit, push or activation. Only fake credentials were used.

## Requirement and production callers

G4F8-1 / H-U21-B-1 / H-N20: requirements were written before implementation.
Confirmed-good F8 parts were ported from f9220a8de after their tests were red on
this base: opaque metadata-checked rename, fixed fresh-home observer launches,
complete identity writes, validated process witnesses/ECHILD, staging retention
with an owner reconciliation step, global staging lock before invalidation and
CLI positional `--`. The rejected reserve sweep was removed from the shared path.

- cli.py:3067 dispatches the owner command; owner_vm_login.py:425 calls
  login_store.owner_vm_sign_in, whose production controller call is at
  login_store.py:1263. VMLoginController._sign_in_selected calls the existing
  lease-checked bind_identity at login_store.py:1166. No alternative binder exists.
- Ordinary LoginStore.reserve AND start have ASTs identical to the base. They
  never enumerate, diagnose or remove login-folder entries. Legacy cleanup exists
  only in ProviderSignIn.commit -> _sweep_legacy (owner_vm_login.py:293), under the
  selected writer: incremental enumeration, 128-entry/0.1-second work bounds,
  unsafe entries retained and directory errors ignored without warning escalation.
- Both launch paths mark writers_gone=False and launch_uncertain=True BEFORE
  Popen. Registration and session-marker interruption keep that uncertainty.
  close cannot infer absence from an empty process list after an ambiguous launch:
  independent validated process witnesses and kernel ECHILD are required.
- _process_metadata uses incremental scandir and checks the shared monotonic
  deadline before/after each stat. _session_gone carries it through both scans,
  validation and every waitpid iteration. Expiry refuses cleanup/publication and
  retains staging. No credential bytes, argv or environments enter these scans.
- _wait_for_exit uses deadline-controlled WNOHANG|WNOWAIT polling. Login and both
  observers keep the unreaped leader: _AnchoredProcess replaces observer waits.
  _stop_writers verifies private group/session ownership, signals while anchored,
  reaps the leader, then proves descendant absence. Already-reaped leaders never
  authorize a numeric group signal.
- ProcessLookupError during proc stat is treated as an exit race. Orphan fixtures
  now contain both witnesses and mocked ECHILD, with distinct group/session/parent
  cases. Linux fixture cleanup bounds every launched original/replacement wait and
  orphan drain, always restoring the previous subreaper state in finally.

## Requirement -> red -> green

Red-test file: packages/codex-agents/tests/test_golive_u21_binding.py.
The primary must preserve red/green commits; this sandbox never committed.

- Port red: 88 tests / 8.490s; 32 missing-owner-module errors plus the unchanged
  activation boot-identity assertion. D1882 red after port: 94 / 8.713s, 10 failures
  and 2 errors, including activation. Incremental-scan red: 95 / 8.592s, scan
  regression plus activation. Raw fake-only logs: /private/tmp/g4f8b-*-red*.log.
- Dispatch: test_dispatch_reservation_never_scans_or_removes_login_entries was red
  on the F8 sweep; now reserve AND production start preserve foreign, symlink,
  directory, FIFO and matching regular entries under warnings-as-errors.
- Custody: test_interrupted_spawn_and_registration_keep_custody_for_both_launches
  was red in all six login/observer spawn/append/marker cases. It now proves
  retention without absence proof and deletion only after independent proof.
  test_owner_entry_interrupt_during_each_launch_retains_unbound_staging additionally
  reaches both providers' production CLI login/observer interruption paths.
- Bounds: test_child_drain_and_process_scan_obey_shared_deadline and
  test_process_scan_is_incremental_and_checks_each_entry_deadline were red;
  now pass, as does test_expired_writer_cleanup_retains_staging.
- Anchor: test_exit_wait_keeps_leader_unreaped_and_is_deadline_bounded was red for
  the absent waiter; now passes. Linux normal-leader-exit/same-group-helper proof
  is added but SKIPPED on this macOS host; no Linux result is claimed.
- LOW: test_process_lookup_race_does_not_refuse_valid_process_view and
  test_linux_fixture_cleanup_restores_subreaper_after_wait_timeout were red;
  now pass. Strengthened orphan/witness/ECHILD cases pass.
- Final guarded binding run: 73 tests / 4.142s, 70 PASS and 3 Linux-only skips;
  parallel_tests reports metadata_errors [] and only the authority native kernel
  identity test fails (combined 129 tests, elapsed 21.4s).

## Final verification and limits

All named unit runs used tools/run-tests.sh from the control worktree, with
COCOLO_SKIP_REAL_PODMAN=1 and the wrapper's Python/temp environment.

- Login/provenance: binding, golive_logins, s20_logins, identity_markers, lifetime,
  activation, helpers, both launch inventories, review-verdict metadata and
  runner_check_authority: 247 tests / 39.741s, 8 failures, no errors. Binding,
  login modules, helper pins, both inventories and review metadata pass. Failures
  are unavailable authority/boot identity and six identity-marker preflight cases.
- Dispatch: all ten test_*dispatch* modules plus lifetime/activation: 169 tests /
  144.991s, 24 failures, no errors. Failures report collector endpoints unable to
  start, process/account readiness timeouts and unavailable activation identity.
  This is sandbox evidence only; a native baseline/pass is not inferred.
- Root metadata and login-start: test_generate_test_metadata,
  tests.test_s1_launch_metadata, tests.test_login_start: 61 tests / 18.287s OK;
  metadata_errors []. Guarded parallel_tests also covers both changed test modules
  (binding and runner_check_authority) with metadata_errors [].
- Additional identity/proxy/checklist caller run: 94 / 10.274s, 3 failures and
  2 errors: activation identity, two native socket/proxy errors and two genuine
  new checklist row-format failures. Corrected the document to seven columns and
  status `open`, without changing its assertions. Final checklist/lifetime/
  activation: 29 / 8.516s; checklist and lifetime PASS, only activation fails.
- Catalogue generated twice, byte-identical, SHA256
  ca4aeb291448253ef817694d6e9d599ed3e5ff34333379102f35cd754a92bab5.
  Ruff check . and git diff --check pass. Source .codex has no __pycache__ files.
  No test wrappers remain in flight. Raw logs remain under /private/tmp/g4f8b-*.log
  and the wrapper temporary paths printed there; durable results are summarized here.
- Automatic approval review rejected focused native escalation with
  "approval request failed". No native or Linux acceptance is claimed.
- Pins/inventories and every changed inherited assertion are recorded base -> new
  in assertions.md. No release/version pin was changed. No record schema changed.

## Outgoing hand-offs

| ID | Source | Exact obligation | Proof | Receiver/stage |
|---|---|---|---|---|
| H-G4F8B-1 | docs/requirements/g4f8b/REQUIREMENTS.md:3 | Real successful/re-sign-in binding for both providers through cli.py vm-sign-in and trusted observations; review isolation and external writer custody. H-U21-B-1 stays open in U21-CHECKLIST.md. | owner-live + review | G3 / G4.6 and U21 Stage 0 before activation |
| H-G4F8B-2 | docs/requirements/g4f8b/REQUIREMENTS.md:7 | Run native-codex-modules.txt and native-root-modules.txt on the frozen candidate, including all three Linux lifecycle cases, then primary affected/security review. Stage the new owner_vm_login.py before index-selected installer/attestation tests; do not weaken package allowlists. Require metadata_errors []. | native + review | Primary before F8b acceptance/merge |
