# S33e T5 F4 — in progress (uncommitted)

Authority: PLAN-0.4.0-v2.md S33e T5; PLAN-0.4.0-terminal.md §2 and TERM-10/11/12/14;
BUILDER-RULES-0.4.0.md; owner Install script / User-friendly first; decision 578.
Accepted requirements (recorded before new tests or implementation):
- TERM-10: F4 shows installed/reviewed versions and each clean-clone, digest, verdict, suite and child gate with plain reasons. Missing evidence closes reviewed install; details and action pick-list are available.
- TERM-11: update and project setup invoke only the existing setup wizard. First run without installed projects offers that wrapper. The terminal implements no installation steps.
- TERM-12: suspend Bubble Tea and give the wizard the real terminal descriptors. No passphrase field, pipe, capture, environment/argv transfer or log; resume on success, failure and cancel with a fixed plain status.
- TERM-14: reviewed install is offered only for the control project, for a reviewed build with every gate passed; the wizard rechecks the authoritative gates before invoking the reviewed installer. No arbitrary project or script from core replies is executable authority.
- S33E-CLEANUP (decision 578): remove each private verified launch copy after use, and abandoned copies at next start, preserving active launches and unrelated files. Tests use fake executors only.

Safety: no real wizard/installer/setup, host launch tool, provider/network, sockets or .git writes.
Existing assertions must stay unchanged. Package changes restricted to wizard/launcher hooks.

## Implementation and evidence — ready for code review, production integration blocked

Only wizard/launcher integration hooks and their metadata/tests are changed; no core method, scope,
reason code, database/record shape, provider, service or install step changed.

`setup-wizard.py.main` delegates to terminal_actions.dispatch. Update/setup continue through the existing
wizard unchanged. Reviewed install never falls back to ordinary setup. Non-TTY/absent integration is
refused before any installer step. A trusted in-process adapter can provide inspect/install; inspection
is repeated at invocation, verifies canonical control-project identity, a reviewed build, owner script
allowance and every gate. Only the adapter's canonical control path/build reach its installer. There is
no CLI/answers/environment flag to grant that authority and no passphrase data path or output capture.
The real entry parser is tested with the entire wizard/terminal/signal lifecycle fake. Adapter errors
never leak child exception text or falsely claim nothing changed after an installer has started.

Accepted S33d terminal_release.py (git object 7a714c96) is the base for the decision-578 cleanup hook because
it is not in this S33c branch. A native-terminal supervisor lives outside the setup wizard's Python/Git
process boundary; the existing audited-wizard source assertions still pass unchanged. The supervisor
inherits terminal descriptors and passes the shared lease to the verified child, pins this package's
setup.sh via --setup-script, and returns its exit code. The Go side separately holds a shared lease in
each launched project window. Finally/next-start cleanup uses no-follow, descriptor-relative opens and
checks owner/mode/marker/closed filenames under a nonblocking exclusive lease. Active windows, links,
unknown/unmarked directories and unrelated files are preserved. Imports perform no filesystem I/O.

Requirement -> test evidence in root:test_s33e_wizard:
- TERM-11/12: test_update_and_setup_stay_in_wizard; test_real_entry_reaches_existing_wizard_with_update_and_setup.
- TERM-10/14/12: test_reviewed_hook_rechecks_control_build_and_owner_allowance;
  test_reviewed_install_refuses_missing_trusted_integration;
  test_trusted_reviewed_adapter_runs_only_after_recheck_at_real_tty;
  test_installer_failure_never_claims_nothing_was_installed.
- S33E-CLEANUP/TERM-11: test_package_entry_propagates_supervised_terminal_exit;
  test_verified_copy_supervisor_cleans_on_exit_and_failure;
  test_next_start_removes_abandoned_but_keeps_active_unrelated_and_links;
  test_native_windows_can_share_lease_and_launcher_pins_wizard;
  test_new_launcher_modules_have_no_import_time_file_io.
- RED.log, RED-cleanup.log, RED-lease.log, RED-import.log, RED-entry.log, RED-entry-exit.log and RED-install-failure.log show
  the corresponding pre-implementation failures. GREEN-final.log: all 11 new tests pass, 0.037 s.
- METADATA-REGRESSION.log: new module plus existing wizard-source, wizard-terminal and metadata-generator
  modules; metadata_errors=[], failed_units=[], no requirement/budget failures. Exact elapsed seconds are
  in that log. Global pre-existing unmeasured budget-debt warnings are not failures of this module run.
- Registry entries: scripts/test-layers.json, test-stages.json, test-timings.json; source tests/requirements/s33e.json.
  Requirements regenerated twice, cmp identical; requirements-proof.txt records both SHA-256 hashes.
- RUFF.log: full repo ruff clean. Existing assertions changed/removed: NONE; git diff --check clean.
- No Python socket tests were added or run. All new subprocess/installer/prompt boundaries are fake.
  No real setup.sh, wizard step, installer, provider, Podman, network or native app ran.

Missing production integration (not silently declared complete):
1. install-reviewed.py and its authoritative gate-report source are absent from both named starting
   worktrees. The default CLI reviewed hook stays closed. The trusted adapter is exercised with fakes,
   not wired to an invented script path, gate file, approval flag or fake reviewed build.
2. The existing optional core install.get read remains unsupported; supply the real read-only source
   before making F4 reviewed install ready. No new core methods were smuggled into this wizard-only unit.
3. Merge the accepted S33d files with this cleanup hook. The entry script is based on the accepted
   7a714c96 version and now returns execute()'s supervised exit status (RED-entry-exit -> GREEN-final).
   Its stdlib fallback import is lazy, so the cleanup hook does not need S33d's unmerged plain/catalogue
   files to import. S33d supplies those release artifacts; this unit does not fabricate their digests.
4. Pre-S33e unmarked abandoned temporary copies require owner inspection; they are not guessed safe to
   delete. Owner reviews/allows the actual script/build, then real-TTY/native resume smoke tests.

Primary Go socket reruns: terminal docs/s33e/socket-tests.txt lists all 83 reserved cases; use the terminal's
existing docs/s33c/check_go.py --sockets [--race] outside this sandbox, with a short native TMPDIR.
Everything is uncommitted. No .git writes or live-project changes. No background test pass remains running.
