# U14 fix round 1 (D1260), from the first review (reviews/040-s26-u14-review-run-20261207-185733: worker and verifier not-ready)
Every item: failing test first (red as an assertion FAILURE, recorded), then code, then green. Everything stays SWITCHED OFF
(ENGINE_DIGESTS stays empty in production; no gate, SETTINGS None). No existing assertion weakened (record old -> new with the reason
in assertions-u14.md). Update STATUS-u14.md with a "Fix round 1, stage <X>" section (red/green per item) and list EVERY changed file
(metadata files included). Three stages, one builder each, in order; each keeps to the 30-call limit.

## Stage A: service-launch selection (GL-STORE-12; the D1233 conflicts)
A1 HIGH: U14 picks the service helper from RUNTIME_ROOT = Path(__file__).parent.parent, so a client loaded from a source clone (or
   from a project's own installed copy) selects that tree's entry, and _service_entry dropped the manifest check, the runtime/build
   compatibility refusal, protected-copy selection and pin_runtime_copy. Bind selection to the registered PROTECTED RUNTIME COPY
   outside the project (the one the pre-U14 code selected and pinned), verified and pinned for the launch's lifetime, plus the
   digest check. Never fall back to a project-local executable; refuse plainly when no trusted protected copy exists.
A2 the D1233 conflicting tests, decided by the review (record each in assertions-u14.md):
   (2) test_a_clone_start_of_an_installed_project_runs_the_installed_copy_not_the_clone: keep result True and the no-clone
       assertion; only the expected path changes from the project's .codex copy to the protected runtime copy.
   (3) test_a_clone_start_prefers_the_verified_protected_runtime_copy: assertion UNCHANGED (restore verification and pinning).
   (4) test_a_clone_start_whose_installed_runtime_differs_starts_nothing: assertion UNCHANGED (False, no spawn): restore the
       compatibility refusal without letting project content select an executable.
   (5) test_the_projects_own_cli_starts_its_own_installed_entry: expected path -> the protected runtime copy, or an explicit
       refusal when no trusted copy exists; never silent loss of service (today U14 refuses it at checked_helper).
   Also test_a_tree_with_no_install_keeps_the_given_runtime: it expects the source-tree project_host.py; decide it the same way
   (protected copy or explicit refusal) and record it.
A3 MEDIUM: checked_helper compares an unresolved helper path with Path(project).resolve(): resolve both (/var vs /private/var,
   symlinked install paths); test both forms.
A4 MEDIUM: the digest is taken from a snapshot and the helper is then run by path: run what was checked (descriptor/pinned copy)
   or prove the protected copy is owner-only and immutable for the launch; test a swap between check and use.
A5 MEDIUM: HELPER_DIGESTS lives in the tree it protects: record the expected digests with the protected copy's recorded provenance
   (manifest), not beside the helper; test that editing a helper and its digest in the same tree is refused.

## Stage B: readers (GL-STORE-11) and the entrypoint
B1 MEDIUM: parse_json accepts NaN/Infinity/-Infinity: reject them by default (parse_constant), keep caller-specific validation; tests.
B2 MEDIUM: health_spiral_drift._read_bounded: a pinned records directory moved away with nothing in its place reads as None; refuse
   (InputInvalid). S34 test_records_are_read_through_the_pinned_directory_descriptor: expect drift.InputInvalid at the swapped read
   (decision (1)), keep an unchanged-directory success case and the replacement test, and add the moved-away case.
B3 MEDIUM: installed_catalogue.installed_policy still reads routing-policy.json directly: convert it to the bounded capture (or show
   enforceable owner-only provenance) with a test; finish classifying the JSONL readers in app_server, claude_runner, runner_usage and
   session_guard (convert or record why each is owner-only, with the caller evidence).
B4 MEDIUM regression: @_handle_store_refused moved from main onto _message_file: put it back on main (keep _message_file's own
   refusal) and add an entrypoint-level refusal test that calls main.
B5 LOW: revert the production getattr for _closed (missing state counted as open); initialise _closed in the test fixture instead.
B6 LOW: _read_bounded catching AttributeError: show every caller passes a RecordsDirectory (or accept a plain descriptor explicitly);
   write_legacy_tombstone oversized README: keep the documented ValueError; _read_nofollow refusing symlinked ancestors above root:
   allow a symlinked home/install path that resolves to an owner-owned directory, or record the narrower rule; _scan_max_id large
   histories: record the availability change in STATUS (accepted) or stream with the bound per line.

## Stage C: helper provenance and sentinels (GL-STORE-12/13 unit portion; helper BODY review stays with U20)
C1 HIGH: signature_process, collector and project_start inventory entries have no digest integration: give each the same
   protected-copy selection and digest check as A1, or concrete existing enforcement evidence per entry.
C2 MEDIUM: process_tree.container_watcher adds the runtime root to sys.path and imports codex_agents/container_runtime without a
   digest: run it from the protected copy (A1) and record the transitive imports for U20.
C3 MEDIUM: the helper sentinel matrix: one adversarial test per inventoried helper (project content planted as a sentinel; the
   helper must not execute or import it), with the real helper body run (not mocked; test_children_check_never_executes_project_content
   mocks runner_proc.run, so only its cwd check is real).
C4 records: STATUS-u14.md:302 subprocess-cleanup uncertainty: confirm by PID listing in the native run, or record it open.

## Stage D: native regressions from stage C (fix round 1 continues; primary's native run 2026-12-08 01:06-01:40, 7 groups, then
## the failing modules side by side with the go-live branch: 151 failures on U14 only, 16 modules)
Primary's reading (verify, do not assume): since stage C, signature_execution._exchange calls
installed_helpers.protected_helper('codex_agents/signature_process.py') with no project; that needs bound_project_root(RUNTIME_ROOT),
which a source-tree run does not have, so the signature helper is never launched ("actual_process_launches" 0 where 2 is expected;
signature_pool_blocked.py:109 'blocked.wait' times out). Everything downstream then fails: ProbeAdmissionError probe_unavailable
(account_billing_admission.py:513, 36 tests), "host open unavailable" / open_preparation_failed from the CLI (56 tests), and the
service harness tearDown finds 'signature-fixed-worker' workers still alive (service_harness.py:282, 61 tests) - the failure path
leaks workers. Modules: test_account_billing_admission, _execution, _jobs, _jobs_2, test_account_claim_jobs, _claim_storage,
test_account_lane_restart, test_account_original_open, test_b4t_takeover, test_bridge, test_collector_exit, test_e2a_wake_wire,
test_golive_exchange, test_project_start_backoff_2, test_s17c_stored_records, test_signature_worker_pool (also check
collector_runtime/process_tree/bridge stage-C changes for the same pattern: collector_exit and e2a_wake_wire fail too).
D1 HIGH: the helpers chosen by stage C must still start where they legitimately run: (a) from a real installed, bound protected copy
   (prove with a test that installs a copy the way the installer does and runs a signature execution and the collector end to end);
   (b) in the test suite, through the SAME explicit trusted fixture pin mechanism build round 4 added for the engine and helpers
   (production stays strict: an unbound source tree still refuses). Never relax production to make a source tree trusted.
D2 HIGH: when helper selection is refused, nothing is left behind: no live 'signature-fixed-worker' (or collector/watchdog) worker,
   no held capacity, the refusal reported plainly (probe_unavailable with a reason), and the runtime pin released on every path.
   Add a red-then-green test for the refused-selection path that checks the worker list is empty afterwards.
D3: rerun every module above natively-equivalent inside the sandbox where possible and record which still need the primary's native
   run (real processes). No assertion weakened (record old -> new in assertions-u14.md). Everything stays SWITCHED OFF.
30-call limit; run only the modules above plus tests.test_golive_helper_bodies, tests.test_lifetime_cap_guard and the metadata checks.

### Stage D part 2 (part 1 committed: fixture pin for protected helpers, refused selection -> signature_execution_worker_failed with no
### start; the builder ran out of calls; its STATUS lists what is open)
D1a OPEN: tests.test_golive_helper_bodies.ProtectedHelperTests.test_installer_bound_copy_executes_signature_end_to_end (ERROR) and
   test_installer_bound_copy_runs_collector_end_to_end (FAIL): find out whether the test's installed copy is not bound the way the
   installer binds it (fix the test setup to use the installer's own path) or whether production refuses a correctly installed copy
   (fix production). This is the proof that real installs still start their helpers: it must pass.
D4: tests.test_golive_activation.OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing fails
   since part 1: the collector now calls require_authorized_collector_runtime before protected_helper; find the cause and fix it
   without weakening the "starts nothing" assertion.
D5: tests.test_golive_exchange.FixRoundTwoTests.test_ordinary_large_event_and_answer_survive_contained_refuses (U14-only in the
   primary's native run): the large-event reader regression; fix it.
D6: test_account_lane_restart BillingLaneRestartTests.test_M10_M5_* still listed in STATUS: diagnose.
Then rerun the 16 regression modules of Stage D (fail-fast is fine) and record what still needs the primary's native run.

### Stage D part 3 (primary's native run 2026-12-08 02:33-03:00 on 27 modules, side by side with the go-live branch: 151 -> 19
### U14-only failures; tests.test_golive_helper_bodies installed-copy proofs and tests.test_golive_activation now PASS natively)
The 19 (verify each): the collector never starts in these tests' own service setups, so status reads unknown, the wake service
answers orchestration_client_unavailable and registration ends collector_not_started_after_registration:
   tests.test_bridge.HostOwnershipTests.test_every_mutation_refuses_another_or_missing_host
   tests.test_collector_exit.CollectorExitProcessTests.test_C10_a_shutdown_request_is_recorded
   tests.test_collector_exit.CollectorExitProcessTests.test_C10_a_signal_is_recorded
   tests.test_collector_exit.CollectorExitProcessTests.test_C10_an_error_in_the_account_loop_is_recorded_without_its_message
   tests.test_collector_exit.CollectorExitProcessTests.test_C10a_an_error_in_the_collector_thread_is_recorded
   tests.test_collector_exit.CollectorExitProcessTests.test_C10c_an_exception_that_is_false_is_still_recorded_and_the_ledger_released
   tests.test_collector_exit.CollectorExitProcessTests.test_S1_U9a_status_reports_how_long_each_start_up_phase_took
   tests.test_e2a_wake_wire.WakeServiceTests.test_E2a_7_a_live_service_publishes_pending_then_exact
   tests.test_e2a_wake_wire.WakeServiceTests.test_E2a_7_killed_after_the_pending_ack_or_after_commit_leaves_pending
   tests.test_e2a_wake_wire.WakeServiceTests.test_E2a_8_a_normal_stop_publishes_clean_stop
   tests.test_e2a_wake_wire.WakeWireTests.test_E2a_5_a_credential_is_bound_to_one_project_and_denials_are_uniform
   tests.test_e2a_wake_wire.WakeWireTests.test_E2a_5_the_wake_key_publishes_nothing_else_and_the_account_key_cannot_publish
   tests.test_e2a_wake_wire.WakeWireTests.test_E2a_6_epochs_are_durable_duplicates_are_no_ops_and_stale_is_refused
   tests.test_project_start_backoff_2.OwnerCommandTests.test_E2c_4_the_owner_start_command_unparks_with_the_collector_down
   tests.test_s17c_stored_records.InstallerPathUpgradeTests.test_a_successful_18_to_19_registration_reports_the_schema_it_upgraded_from
   tests.test_s17c_stored_records.InstallerPathUpgradeTests.test_register_refuses_a_schema_18_ledger_until_the_owner_upgrades_it
   tests.test_s17c_stored_records.InstallerPathUpgradeTests.test_the_upgrade_takes_a_whole_ledger_copy_that_equals_the_ledger_before_the_step
   tests.test_s17c_stored_records.OlderStartWholeLedgerCopyTests.test_a_schema_16_ledger_is_copied_whole_before_its_upgrade_to_19
   tests.test_s17c_stored_records.OlderStartWholeLedgerCopyTests.test_a_schema_17_ledger_is_copied_whole_before_its_upgrade_to_19
D7 HIGH: find why the collector does not start in each of these setups since stages C/D (collector_runtime._start_collector_locked
   now calls require_authorized_collector_runtime and protected_helper('cli.py', project_root)). If the setup starts the collector
   from a copy the test never pinned, give it the SAME explicit trusted fixture pin (helper_pins) the other modules use; if production
   refuses a legitimately installed project (the installer-path upgrade tests in test_s17c_stored_records go through the real installer
   path), fix production. Never make an unbound source tree trusted. Each of the 19 must pass; no assertion weakened.
D8: the expected runtime digest/version test (test_runtime_release) stays failing only because the version is not bumped; say so.
Run the six modules above (fail-fast is fine) and record which still need the primary's native run (real processes, sockets).
