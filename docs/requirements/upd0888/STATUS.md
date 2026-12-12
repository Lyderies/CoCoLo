# UPD-0888 status (branch fix/0888-update-bytecode, worktree ~/Code/temp/cocolo-0888upd)

State: fix round 1 (FIX-R1.md) DONE (46f68a83); UPD-0888-7 hand-over stop (FIX-STOP.md) DONE (d3741f04); its fix
round 1 (FIX-STOP-R1.md, UPD-0888-8..10) DONE (e7145171); its fix round 2 (FIX-STOP-R2.md, UPD-0888-11..15, the LAST
round) DONE (3a91b1d9); the acceptance corrections (CORRECTIONS.md, K1-K4, UPD-0888-16 new) DONE, committed on top of 3a91b1d9 (see git
log and the last section); the independent decision's accept corrections (ACCEPT-CORRECTIONS.md 1-5, wording only) DONE. Brief: BRIEF.md. Changed assertions: assertions.md. Round 1 section at
the end.

## Cause (confirmed by a failing test before any code change)
`scripts/install.py _bytecode_problem` named the INSTALLED bytecode folder by THIS release's
`runtime_files.RUNTIME_FILES`. 0.8.87's list has child_launch.py, enforce_guard.py and health_enforce.py, which a
0.8.85 install lacks, so it fell back to a digest of all installed .py files, a folder 0.8.85 never wrote. Red run on
10e556ca code with a tree installed by the REAL 0.8.85 installer (git archive 7ef0adf5): the proof process failed with
exactly the owner's error, "installed: bytecode verification failed: [Errno 2] No such file or directory:
'63151cb85d4941d03be14b20e48da6caff254989fc8d69229fdfee389d445fef'" (the owner saw '63151cb8...'), and removed the
folder; after removal it failed with "No such file or directory: '.cocolo-bytecode'". 5 of the new tests were red.

## Fix (choice explained)
- install.py `_installed_runtime_digest` (new): the folder is named by the runtime list the INSTALLED version shipped
  (its own codex_agents/runtime_files.py, read with ast, never executed: `bytecode_runtime.declared_runtime_files`,
  extracted from `runtime_contents`, which launch/installed_inventory already use for the same purpose), with the
  same rule the installing version's `_prepare_bytecode` used (all listed files present -> that list's digest, else the
  digest of all .py files). Chosen over "find the bytecode manifest the install manifest binds" because it is the exact
  rule the installed runtime itself uses (bytecode_runtime.folder/installed_inventory) and needs no directory scan.
  Not weaker: the digest only names the folder; the bytecode there must still be bound by the install manifest's
  bytecode_digest, record this digest, list exactly the installed .py sources and equal a fresh compilation of each.
  An edited or unreadable installed list is refused (tests).
- install.py `_bytecode_problem(..., absent_is_proven=True)` from `verify_bytecode` only (installer `verify` stays
  strict): the bound folder simply absent (ENOENT; O_NOFOLLOW makes a symlink ELOOP, never absent) is nothing to
  prove (UPD-0888-3) ONLY if `_absent_bytecode_problem` finds nothing else unproven in `.cocolo-bytecode`: beside the
  bound name only this release's prepared candidate may be there, and it is proven against a fresh compilation of the
  candidate bundle (new: the proof did not check the candidate before). Anything else (another version's folder, a
  name the installed list was edited away from) is a problem and is removed, as before.
- `_private_folder` (new helper: O_NOFOLLOW open, owner and 0700 checks, the same checks as before).
- Wider except in `_bytecode_problem` (SyntaxError, StopIteration, RecursionError from the installed list) -> a plain
  "installed" problem instead of the proof's general fail-closed path.

## Other places checked (brief: "fix every place that judges an older install's bytecode by the new file list")
- `_prepare_bytecode`, `_bytecode_paths(files)`, `_staged_bytecode`, `_load_pending`, `orchestration_extras(candidate)`,
  prepare-bytecode's launch-copy contents: all judge the NEW bundle (the candidate) -> the new list is right. Unchanged.
- Obsolete old-version bytecode in update (`installed_bytecode_files` -> `bytecode_runtime.installed_inventory`) and
  `host_commands.project_extra_files`: already use the installed tree's own list (runtime_contents). Unchanged; the
  update test proves the old 0.8.85 folder is removed by the update.
- `host_commands.runtime_copy_root/_runtime_contents/runtime_copy_problem`: use the constant list by design (module doc:
  never a project-supplied list). On an older install `runtime_copy_root` raises HostCommandError ("an installed
  runtime file is missing"), which verify_bytecode treats as "no protected copy": the predecessor's protected copy is
  skipped by the proof, not removed. NOT changed (launch path; see decisions below).
- `takeover_preflight` already parses the predecessor's own RUNTIME_FILES. `collector_runtime` checks only the running
  version. Unchanged.

## UPD-0888-4 (0.8.88)
VERSION 0.8.88; runtime-releases.json "0.8.88": 5f8d9349... (refreshed to 2c63c2ed... by UPD-0888-7; 0.8.87 2f004c8a... unchanged); Claude previous-releases.json
0.8.87 record (source 10e556ca, bundle eb34209d, compiled from 10e556ca); packaging.py comment; floor pins (assertions.md);
CHANGELOG; tests/fixtures/b4t/README.md; catalogue regenerated twice byte-identical.

## Tests
New module codex:tests.test_upd0888_older_install_bytecode (integration, scenario layer, ~38 s, 14 tests; registered in
test-stages/test-layers/test-timings; tests/requirements/upd0888.json). Red on unchanged code: 5 of 13 (ENOENT on
'63151cb8...' and on '.cocolo-bytecode'); UPD-0888-4 test red with VERSION 0.8.87. All green after.
Named-module runs (scripts/parallel_tests.py --jobs 4, COCOLO_SKIP_REAL_PODMAN=1), failed_units [] and metadata_errors []:
- run 1 (101 s wall): upd0888, test_bytecode_update, test_verified_bytecode, test_upgrade_0885_preservation,
  test_setup_bytecode_exit_proof, _2, test_bytecode_takeover_native, _active, _security, test_runtime_release,
  test_b4t_takeover_store, test_b4t_native_p69, claude test_previous_release_catalogue, test_host_commands_cli,
  test_health_ledger_fix, root test_install_journal, test_attest, test_download_layout, test_entrypoint_inventory,
  test_generate_test_metadata (one metadata error, fixed; rerun below).
- run 2 (22 s): upd0888 + root test_generate_test_metadata: metadata_errors [].
- run 3 (25 s): codex test_installer, test_host_commands, test_audit_a4r_runner.
Not run here: --affected (bytecode_runtime.py is imported almost everywhere, so it is a near-full run: primary), root
test_setup_sh (269 s ceiling). ruff check . clean.

## Open for the primary / owner
- The proof does not prove the PREDECESSOR's protected copy while the project still runs an older install (runtime_copy_root
  uses this release's constant list), nor this release's prepared candidate copy if an update stops between
  prepare-bytecode and install. Pre-existing; a decision whether the proof should cover them.
- runner.py RUNNER_OFF still says "not offered in 0.8.87" (user-visible text, pinned by test_audit_a4r_runner); left as is.
- Exactly which step-4 failure made the owner's setup stop first was not reproduced; the proof failed on every exit path
  with an older install, which this fixes.

## Fix round 1 (FIX-R1.md; security review reviews/040-upd0888-security-run-20261206-120052, NOT READY, 2 MEDIUM)
- M1 (partial absence) -> UPD-0888-5. install.py: `_absent_bytecode_problem` is gone; setup's proof
  (`_bytecode_problem(..., absent_is_proven=True)`, verify-bytecode only) now runs `_proven_bytecode_tree`, which judges
  the whole `.cocolo-bytecode` folder. Absent means ONLY the whole folder missing or the bound digest folder missing.
  When a digest folder exists, `_proven_digest_folder` requires it to hold exactly this interpreter's folder and proves
  it (a missing current-interpreter folder, an empty digest folder, another interpreter's folder, staging leftovers,
  a dangling symlink: refused, so verify_bytecode removes the folder; launch uses source).
- M2 (siblings only inspected when absent) -> UPD-0888-6. `_proven_bytecode_tree` always inspects siblings, also when
  the bound folder verified: the only allowed sibling is this release's prepared candidate (S13H-U2), proven against a
  fresh compilation of the candidate bundle (`_prepare_bytecode`, compiled only when a sibling exists); anything else
  is refused and removed.
- Installer `verify` (strict, no absent_is_proven) is unchanged: the bound interpreter folder must exist and verify; it
  does not judge siblings (not in FIX-R1 scope; prepare-bytecode's candidate may legitimately sit there mid-setup).
- Behaviour note: an interrupted `_write_bytecode` staging folder (`.building-*`) or a folder from another Python
  version under the bound digest is now refused and removed by the proof (fail closed; the next setup run passes and the
  update rebuilds). Before, those survived the proof unexamined.
- Tests (codex:tests.test_upd0888_older_install_bytecode, real 0.8.85 install + real verify-bytecode process; 8 new):
  red on be1399f2 install.py (proof exit 0, "AssertionError: 0 == 0"), 7 of 8:
  test_a_missing_current_interpreter_folder_beside_a_planted_one_is_refused_and_removed (layout a),
  test_a_planted_interpreter_folder_beside_the_proven_one_is_refused_and_removed, test_an_empty_bound_digest_folder_is_not_absence,
  test_an_unproven_sibling_digest_beside_a_proven_folder_is_refused_and_removed (layout b),
  test_a_tampered_prepared_candidate_beside_a_proven_folder_is_refused_and_removed (layout b),
  test_an_unsafe_mode_prepared_candidate_beside_a_proven_folder_is_refused_and_removed,
  test_a_foreign_file_in_a_prepared_candidate_beside_a_proven_folder_is_refused_and_removed.
  test_a_dangling_symlink_as_the_current_interpreter_folder_is_refused_and_removed already passed on be1399f2 (ELOOP);
  kept as a regression guard. All 22 tests of the module green after the fix (67.5 s, none skipped).
- Not fixed (LOW, recorded above): the protected launch copy coverage gap.
- Named-module run (parallel_tests --jobs 4, COCOLO_SKIP_REAL_PODMAN=1, 126 s wall): upd0888, test_bytecode_update,
  test_verified_bytecode, test_upgrade_0885_preservation, test_setup_bytecode_exit_proof, _2, test_bytecode_takeover_native,
  _active, _security, test_installer, test_host_commands, test_host_commands_cli, root test_install_journal,
  test_generate_test_metadata: failed_units [], metadata_errors []. Report-only budget note: upd0888 integration/scenario
  75.3 s > 60 s (3 fragments). Catalogue regenerated twice byte-identical; ruff check . clean.

## UPD-0888-7 hand-over idle stop (FIX-STOP.md)
- Answer: YES, refused today. `OwnerOperations.stop_service` (takeover_owner.py) enrolled with the owner command's
  `LearningState`; `service_enrollment.capability_path` accepts only `CollectorPaths`, so `read_capability` raised
  EnrollmentError, `enroll_clients` sent no preamble and the real service refused `service.stop_for_update` with
  `service_refused_enrollment`. The refusal is swallowed (HistoryError -> not acknowledged); the stop then depends on
  the service leaving by itself after the hint withdrawal. An idle service does (project_service: withdrawn and no work
  held), so idle updates and both e2e journeys passed. A service holding work (the owner's stuck run, D1121) does not:
  after the 30 s bound the hand-over failed `service_stop_failed` at phase hint_withdrawn, exactly the owner's D1121.
  The bug is client side and identical in 0.8.87 (10e556ca: takeover_owner, client_runtime, service_enrollment,
  service_host unchanged since), so the in-process service of this build is a faithful predecessor for it.
- Fix: stop_service enrolls through `takeover_preflight.client_paths(self.state)` (as withdraw_hint,
  _stop_project_straggler and the UNFREEZE command do). If no client paths can be built (StateError/OSError), the old
  behaviour is kept (unenrolled; the lock proof decides). Every check of the idle stop is untouched (preflight: no child
  counted, owner-only runtime folder, peer uid, launch line naming this project and state); the stop never signals.
- Test (new module codex:tests.test_upd0888_handover_stop, integration/scenario layer, 12.1 s): DcapHarness in-process
  collector/account/project services, real enrollment and sockets, real TakeoverJournal (0.8.87-shaped stop_op
  predecessor), real withdraw_hint then stop_service from a LearningState. Set by the test: successor digest
  (takeover_owner.COLLECTOR_RUNTIME_DIGEST) and the service pid/birth (this process, the in-process service's peer).
  Red on 46f68a83 (2/2, 71 s): stop request `('service.stop_for_update', 'refused', 'service_refused_enrollment')`,
  hand-over `service_stop_failed` (idle test: the in-process service's pid is this process, so it can never be gone;
  in production an idle service exits on the withdrawn hint). Green after (2/2, 11 s).
- e2e journeys (root test_e2e_dupd1_upgrade_journey, _busy): real processes, real enrollment code, nothing mocked, but
  they cannot see the refusal: their service is idle at the hand-over, so it exits on the withdrawn hint and the
  swallowed refusal does not matter. Both pass after the fix (68 s wall, not skipped).
- 0.8.88 runtime digest refreshed in runtime-releases.json (takeover_owner.py is a runtime file): 5f8d9349... ->
  2c63c2ed... (0.8.88 is not installed or published; 0.8.87 unchanged).
- Named-module run (parallel_tests --jobs 4, COCOLO_SKIP_REAL_PODMAN=1, 49 s wall): upd0888_handover_stop,
  test_dupd1_idle_handover, test_dupd1_service_launch, test_b4t_takeover_owner, test_b4t_takeover, test_b4t_takeover_store,
  test_b4t_native, _p68, _p69, test_runtime_release, test_stale_pending_binding, root test_generate_test_metadata:
  failed_units [], metadata_errors []. First attempt without the StateError guard failed two existing unit tests
  (they pass a SimpleNamespace state with a non-existent root and mock enroll_clients); the guard keeps them unchanged.
  Catalogue regenerated twice byte-identical; ruff check . clean. Not run: --affected (primary).

## UPD-0888-7 fix round 1 (FIX-STOP-R1.md; review reviews/040-upd0888-stop-review-run-20261206-124512, NOT READY)
- M1 -> UPD-0888-8. The idle-plan stop is decided by the SERVICE. Wire: `service.stop_for_update` payload `{}` (bare) or
  `{'lose_running': True}` (history_api accepts exactly these). service_host: the bare stop is granted on the writer
  thread (where requests are authorized) only while the last finished owner pass held no work (`_work_seen`, under
  `_stop_gate`; True until a first pass ends); otherwise refused `history_orchestration_pending` (existing reason code:
  unfinished work). After every pass the owner thread recomputes `work_held()` and withdraws a granted idle-only stop if
  work was admitted meanwhile (never ends that work; the hand-over then fails service_stop_failed, named). `lose_running`
  stops as before. "Work held" = the service's existing `work_held()` (runs, pool and result jobs), the same rule its
  withdrawn hint already uses. Plan: read_plan records `predecessor_service.busy = True` when it counted a child of this
  project (report service 'busy', the plan the wizard warns "ends as lost"); takeover_journal accepts `busy` only as
  True. takeover_owner.stop_service: busy plan -> `lose_running` to >= 0.8.88, bare `{}` to earlier services (their only
  stop, documented loss); idle plan -> bare `{}`; for an EARLIER service (< 0.8.88, no idle-only stop: it ends runs on
  any stop) the hand-over first re-reads the account census (`_registry`, as the signal path does; the collector has
  stopped by this phase) and sends nothing while the project counts a child. A refused (or unsent) idle stop then waits
  as a hint stop: locks free and endpoint gone, else `service_still_finishing` (existing message: finishes, then rerun).
  Version gate `FIRST_IDLE_ONLY_STOP_VERSION = (0, 8, 88)` (journal version is the trusted predecessor identity).
- T1 -> UPD-0888-9. The test journal was already written by `TakeoverJournal.create` (entry_b64 + directory_digest, so
  `_old` binds the endpoint to this project's runtime folder); now also the busy mark from the planning census. New
  guards: a journal bound to another runtime folder -> predecessor_unverified, no request, hint kept; a stop naming
  another project or another runtime digest -> the real service refuses history_not_authorized (HistoryService checks
  project/digest before the authorizer, so no stop flag), nothing stopped. Both passed on d3741f04 (guards) except the
  new refusal naming.
- L1 -> UPD-0888-10. The StateError/OSError fallback is removed: `client_paths(self.state)` fails before any request.
  The two unit fixtures that relied on it patch `takeover_preflight.client_paths` (assertions.md F2/F3).
- L2 -> UPD-0888-10. `TakeoverError(refusal=...)` (sanitised reason code, appended to the message: "The old service
  refused the stop request (X)."); stop_service records the HistoryError reason and names it if the stop then fails;
  UpdateTakeover.run keeps it when re-raising with the phase.
- Tests (codex:tests.test_upd0888_handover_stop, 12 tests, 30-32 s; 10 new + 2 UPD-0888-7 with fixture F1): red on
  d3741f04 code 11 of 12 (idle-plan child test: the stop was accepted and the service killed its child, killpg SIGKILL
  x3; earlier-predecessor test: the same; busy plan / stuck-run tests: JournalError, no busy mark; payload test:
  0.8.88 busy sent `{}`; L1 test: "Exception not raised" (fallback sent the unenrolled stop); L2 tests: no `refusal`;
  plan test: no busy mark). Guard green on both: journal bound to another runtime folder. Green after: 12/12.
  Not covered in-process: the resume after the child ends (the withdrawn service holds the finished run in `releasing`
  until its result is recorded, then stops by itself; re-run = the existing hint-stop proof).
- Named-module runs (parallel_tests --jobs 3, COCOLO_SKIP_REAL_PODMAN=1), failed_units [] and metadata_errors []:
  run 1 (92 s wall): upd0888_handover_stop, test_b4t_takeover(*), test_b4t_takeover_owner(*), test_b4t_takeover_store,
  test_dupd1_idle_handover, test_dupd1_service_launch, test_b4t_native, _p68, _p69, test_runtime_release,
  test_b4m_compatibility, test_stale_pending_binding, test_b2_service_outcome, root test_install_journal,
  test_generate_test_metadata(*) [(*) failed here: the three fixtures F2/F3 and the uncommitted catalogue; fixed];
  run 2 (136 s): test_b4t_takeover, test_b4t_takeover_owner, test_service_host, test_gate_socket, test_collector_exit,
  test_host_slots, test_dcap1_dispatch, test_s15_owner_caps, test_upd0888_older_install_bytecode, root
  test_generate_test_metadata, test_setup_update_b4t, test_setup_update_b4t_2, test_e2e_dupd1_upgrade_journey (43.6 s),
  test_e2e_dupd1_upgrade_journey_busy (54.2 s); run 3 (64 s): upd0888_handover_stop, test_s12_account_lanes,
  test_ledger_owner_wiring, test_learning_cli_host, test_b2_service_outcome, test_b4t_native, test_dupd1_idle_handover,
  root test_generate_test_metadata. Report-only budget: test_upd0888_older_install_bytecode 72 s > 60 s (unchanged
  module). Catalogue regenerated twice byte-identical; ruff check . clean. Not run: --affected (service_host.py and
  takeover code are imported almost everywhere: near-full run, primary).
- 0.8.88 runtime digest refreshed: 2c63c2ed... -> 1412f43c... (runtime files changed; never installed or published).
- Open for the primary/owner: (1) the 'signal' plan (old predecessors without stop_op) still re-reads the census at stop
  time and signals a child admitted after an idle plan (pre-existing, outside FIX-STOP-R1 scope). (2) A rare race (work
  admitted in the same owner pass that a bare stop was granted) leaves an acknowledged stop withdrawn: nothing is ended
  and the hand-over fails service_stop_failed after its 30 s bound (named, resumable). (3) The busy mark is the plan the
  hand-over itself reads under the runtime lock (T0), not the wizard's earlier display: a child admitted between the
  wizard's plan and T0 is in the busy plan (ends as lost, as documented) although the wizard showed no warning for it.

## UPD-0888-7 fix round 2 (FIX-STOP-R2.md; review reviews/040-upd0888-stop-r1-confirm-run-20261206-132239, NOT READY)
- C1 -> UPD-0888-11 (consent). Setup passes the child count its warning showed: `learning-update-takeover
  --lose-children N` (scripts/setup_wizard/flow.py `prepare_update_takeover`, only when the warning was shown). The CLI
  records it in the intent the journal is created from (`takeover_preflight.consented_intent` -> predecessor_service
  `lost_consent`, int >= 1, validated by takeover_journal). The ONLY authority to end a running child is
  `OwnerOperations._loss_accepted`: busy plan AND 0 < children counted now <= lost_consent. Two gates:
  (1) the final census, `reconcile_runs(late=False)` (phase collector_stopped -> runs_reconciled: collector stopped, hint
  not yet withdrawn): an unaccepted counted child raises `child_run_started`; the coordinator undoes (authorization
  restored, journal removed), no stop request, no signal, hint kept, the child keeps running. Chosen over "wait at the
  stop" because the old service's account calls need the collector (account service lives in collector_host), which
  the hand-over keeps paused after hint withdrawal: a counted child could not finish there, so waiting would hold the
  update until the run's deadline. (2) the stop-time census in `_stop_service` (resume past the hint, or the store
  adoption straggler): without acceptance no lose_running, no bare stop to a < 0.8.88 service, no signal; it waits as a
  hint stop -> `service_still_finishing`.
- C2 -> UPD-0888-12. The signal path (no stop op) uses the same two gates: an unaccepted counted child -> service_stop
  'hint' (no pin, no signal); accepted -> pinned signal as before.
- C3 -> UPD-0888-13 (service_host). The bare grant ('if_idle', writer thread) is a request only. `update_stop_due()`
  (owner thread; project_service's serve loop now calls it instead of stopping_for_update) decides under `_stop_gate`:
  work_held() -> cancelled (False), else committed ('idle'). `_admitting()` (under the same gate) is called by every
  host admission point (control/driver attach, orchestration, result, non-owner history authorizations): it cancels a
  waiting grant, and refuses once committed. A failed pass (exception path) withdraws a waiting grant. lose_running
  (True) is acted on as before. A repeated stop request keeps a committed stop.
- T -> UPD-0888-14 + test changes: resume test through child completion (coordinator `UpdateTakeover.run` with only the
  collector side stubbed: idle plan, a run held by the service but not counted by the final census, 0.8.88 refusal ->
  service_still_finishing at hint_withdrawn with the journal kept; gate opened, dispatch returns its result, run
  released (wait_released), withdrawn service stops by itself; re-run of the retained journal reaches account_done with
  outcomes lost=0/lost_held=0, then installed() and complete() (finish stubbed: it checks the successor service) remove
  the journal). Busy mark and stop path derived by the real read_plan in
  `AcceptedPlanTests.test_UPD_0888_11_the_plan_the_owner_accepted_decides_the_stop` (read_plan -> consented_intent ->
  TakeoverJournal.create/read -> reconcile_runs -> stop_service, 5 rows). Foreign-folder test without withdraw_hint; L1
  test asserts StateError (assertions.md A1/A2).
- D -> UPD-0888-15. service_still_finishing text: no "told to stop", no plan child count; says nothing was stopped.
  New child_run_started text (undone or not). docs/troubleshooting.md 'Update hand-over' rewritten (consent rule,
  child_run_started, resumed hand-over, cancelled idle-only stop); the broader "old service makes the last check
  itself" promise removed. CHANGELOG entry updated.
- Red on e7145171 (test_upd0888_handover_stop with the new tests, 93 s): 16 of 27 failing incl. the idle-screen test (child
  killed: `killpg SIGKILL` x3), resume test (child signalled SIGTERM/SIGKILL), signal no-consent test (reconcile did not
  stop; would pin), admission-after-grant ("True is not false"), failed-pass grant ("True is not false"), wizard
  (`--lose-children` absent), CLI (no consented_intent); UPD-0888-15 on base: message "was told to stop ... (3 child
  runs)", docs without child_run_started. Green after: 29/29 (46.6 s, 2 fragments).
- Fixture-only changes in other modules: test_b4t_takeover_owner (2 tests patch an empty census; assertions.md F5).
- Named-module runs (parallel_tests, COCOLO_SKIP_REAL_PODMAN=1), failed_units [] and metadata_errors [] at the end:
  run 1 (111 s, jobs 3): upd0888_handover_stop, b4t_takeover, b4t_takeover_owner (2 fixtures failed, F5, rerun 17 s
  green), b4t_takeover_store, dupd1_idle_handover, dupd1_service_launch, b4t_native, _p68, _p69, runtime_release,
  b4m_compatibility, stale_pending_binding, s15_owner_caps, root test_install_journal, test_setup_update_b4t, _2,
  test_generate_test_metadata. run 2 (272 s, jobs 3): service_host, gate_socket, collector_exit, host_slots, _2,
  dcap1_dispatch, project_driver, project_service_startup, b2_service_outcome_hosts (failed: its stub host calls
  `ProjectServiceHost._authorize_history(stub)`, which had no `_admitting` method; fixed in product by making the gate a
  module function `service_host._admitting(host)`, no fixture change), e2a_wake_wire, s37_r8b_close_after_update,
  s37bcd, s39b_project_lifecycle, account_host, lost_run_settlement, _c, publication_replay_driver, holds_report,
  health_hygiene, learning_cli_host, s12_account_lanes, ledger_owner_wiring. run 3 after that fix (45 s):
  b2_service_outcome_hosts, upd0888_handover_stop, b4t_takeover. run 4 (70 s): runtime_release, root
  test_generate_test_metadata, test_e2e_dupd1_upgrade_journey (44.6 s), _busy (55.4 s), dupd1_idle_handover,
  service_host. Catalogue regenerated twice byte-identical; ruff check . clean. Not run: --affected (service_host and
  takeover code are imported almost everywhere: near-full run, primary).
- 0.8.88 runtime digest refreshed: 1412f43c... -> 5666d212... (never installed or published).
- Open for the primary/owner: (1) consent is the count setup's warning SHOWED; setup still shows the warning and goes on
  (no yes/no prompt), as the documented rule "an update can proceed while a child runs" says. A yes/no prompt before a
  lossy hand-over is an owner UX decision. (2) After a `child_run_started` undo the collector "starts again on next
  use" (existing rule); until some CoCoLo command starts it, the still-running child's account calls retry (up to 600 s
  per call in project_driver). (3) The version gate trusts '0.8.88' for the idle-only stop (earlier 0.8.88 builds were
  never installed).

## Acceptance corrections (CORRECTIONS.md K1-K4; review reviews/040-upd0888-stop-r2-confirm, NOT READY, no HIGH)
- K1 -> UPD-0888-16 (new). `test_UPD_0888_16_an_undone_hand_over_restarts_on_next_use_its_child_finishes_and_the_rerun_
  completes`: the real `learning-update-takeover` command (no --lose-children) with nothing of the collector side
  stubbed: quiesce, collector stop, final census, undo, authorize and the hand-over's collector start are product code;
  only the process launch of a collector is the harness's in-process restart (ServiceHarness, every harness test).
  The undo restores the authorization byte for byte and removes the journal; the next command (`learning-status`,
  ensure_collector under the restored authorization) starts the collector; the child finishes, its result is recorded
  and its slot released (no service restart); the rerun (idle plan) stops the old service by its idle-only stop and
  reaches account_done (lost 0, nothing signalled), then `--action installed`. Set by the test, which build is which
  only: `planned_identities` (successor digest, catalogued predecessor, installed tree, peer = this process) and
  `successor_build` (the store and ledger adoption name SUCCESSOR; the second same-build lineage link is accepted;
  validate_collector_runtime reports SUCCESSOR's identity). Not exercised: `--action complete` (finish checks a
  successor-build service). No defect found, so no red. Primary decision (coordinator): the CLI reply after an undone
  hand-over no longer says `takeover: True`: it says `takeover: False, undone: True` (cli.py `_run_update_takeover`);
  red on 3a91b1d9 ("(True, None)"), green after.
- K2 -> UPD-0888-15 (message only; accepted by the coordinator). service_still_finishing and docs/troubleshooting.md:
  the update keeps the collector paused until it finishes, so the held work cannot reach the collector and may wait
  until its run's deadline; the old service stops by itself once its work has ended. "Nothing else needs doing" gone.
  (The driver retries an unreachable account for ACCOUNT_RETRY_SECONDS, 600 s per call, then fails the run; a failed
  run is not held, so the service then stops.)
- K3 -> UPD-0888-13. `test_UPD_0888_13_the_serve_loop_acts_through_the_act_point_so_work_held_since_the_grant_cancels_it`:
  the real serve loop and a real idle-only grant; work held since the grant is visible at the act point only. Red with
  project_service `finished()` reverted to `stopping_for_update()` ("the serve loop acted on the grant and stopped with
  work held"), green with `update_stop_due()`.
- K4 -> UPD-0888-11/-12/-14/-15. Wording: consent is a number of runs (child_run_started, docs, CHANGELOG, flow.py
  comment); "keeps running" after the undo is conditional on the collector starting again (next use); not undone: the
  collector stays paused, run setup again. Integration tests derive busy/stop path from the real read_plan (fixture F6).
  Census None fails closed: the final census refuses predecessor_unverified; the stop sends nothing that ends runs and
  no signal; a journal with no service_stop is gated like 'signal' (takeover_owner.py). Red on 3a91b1d9: census test
  ("TakeoverError not raised" x2), no-stop-path test ("signalled without consent"), wording tests (2).
- Assertions: A3-A5 replaced (narrower promise asserted, old one asserted absent), fixtures F6/F7; none weakened
  (assertions.md).
- Runs (parallel_tests, COCOLO_SKIP_REAL_PODMAN=1, jobs 3), failed_units [] and metadata_errors [] both: batch 1 (103 s):
  upd0888_handover_stop, b4t_takeover_owner, b4t_takeover, b4t_takeover_store, dupd1_idle_handover,
  dupd1_service_launch, runtime_release, b4m_compatibility, b4t_native, _p68, _p69, root generate_test_metadata,
  setup_update_b4t, _2, install_journal. Batch 2 after the cli.py change (118 s): upd0888_handover_stop (52.0 s, 35
  tests), root test_e2e_dupd1_upgrade_journey (43 s), _busy (54 s), b4t_takeover_owner, setup_update_b4t, _2,
  install_journal, generate_test_metadata, runtime_release. Catalogue regenerated twice byte-identical; ruff clean.
  Not run: --affected (primary), service_host modules (service_host.py unchanged this round).
- 0.8.88 runtime digest: 5666d212... -> 881b6da9... (never installed or published).

## Accept corrections (ACCEPT-CORRECTIONS.md 1-5; independent decision reviews/040-upd0888-stop-independent, ACCEPT)
Wording/reporting only, no behaviour change. Assertions: assertions.md "Accept corrections" (C1-C4, all stricter).
- 1: setup's warning (flow.py) "The update may end up to N child runs as lost, including runs that replace those
  currently running"; the consented_intent docstring, CHANGELOG quote and troubleshooting description follow.
- 2: child_run_started not undone (message + troubleshooting): "Run ./setup.sh --update again now to retry restoring
  the previous state" (no guaranteed restore).
- 3: takeover_owner `_final_census` docstring: the child "can finish normally after the collector restarts".
- 4: UPD-0888-16 test renamed `..._the_rerun_reaches_installed`; comments and statement narrowed (complete() not
  exercised).
- 5: the 10-minute per-call bound (ACCOUNT_RETRY_SECONDS) in child_run_started (undone / not undone) and
  service_still_finishing, mirrored in troubleshooting.md, CHANGELOG and the UPD-0888-15 statement.
- Red before the change: 3 failures (both UPD-0888-15 wording tests, UPD-0888-11 setup warning); green after.
- Run (parallel_tests --jobs 2, COCOLO_SKIP_REAL_PODMAN=1): upd0888_handover_stop, root test_e2e_dupd1_upgrade_journey,
  _busy, generate_test_metadata, setup_update_b4t_2, runtime_release: 9 units, failed_units [], metadata_errors [],
  90 s. Catalogue regenerated twice byte-identical; ruff clean.
- 0.8.88 runtime digest: 881b6da9... -> 37d7f38b... (never installed or published).
