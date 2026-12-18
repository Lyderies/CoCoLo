# S26 go-live U20 part 2: host-helper body corrections (GL-STORE-13), after review 1 REJECT (D1316)
## Stage A (builder)
A1 MEDIUM (watchdog signalling, process_tree.py ~876-988, ~375-384): the birth-record check and os.kill/os.killpg are separate
   calls, so a descendant reaped in between can have its pid reused and an unrelated process of the same user be signalled,
   contradicting the module's claim (process_tree.py:10-12). Fix: signal a process group only while its leader is held unreaped
   by us; for processes we do not own, re-verify identity immediately before the signal and, if it cannot be bound, do NOT signal:
   record cleanup as unconfirmed (fail closed; never report success). Remove the post-reap killpg in end_child or guard it by an
   unreaped leader. Deterministic red-first test: identity changes between check and signal -> no signal, cleanup unconfirmed.
A2 MEDIUM (operational check snapshot, learning_engine.py ~1285-1335): _snapshot_file reads to EOF before the digest check and the
   aggregate size is checked only after all libraries are copied. Enforce per-file and aggregate byte limits and a deadline DURING
   copying (refuse as soon as exceeded), keep the digest check before execution. Red first: a growing source is refused at the
   limit, nothing executes.
A3 MEDIUM (inline -c launches): the attach guard runs 'python -c _GUARD' with GUARD_FLAGS (container_runtime.py ~754) and the
   signature bootstrap may run with -c (signature_execution.py ~36-55). With -c, sys.path[0] is the cwd unless -I/-P is given, so a
   project cwd could shadow select/subprocess/pathlib. Make both launches isolated (-I, or -P plus fixed cwd) and run from a fixed
   non-project cwd; test that a planted select.py/subprocess.py/pathlib.py in the cwd is never imported (real interpreter run, no
   mock of the launch). Also make the signature bootstrap's import filter an allowlist for codex_agents AND install it before
   anything else runs (it is installed after bytecode_runtime today: signature_execution.py:41-52); keep sqlite3 refused.
A4 MEDIUM (tests prove too little): (a) children check: a real protected-helper run (no mock of runner_proc.run) against a project
   with planted sitecustomize.py, usercustomize.py, a planted cli.py and a .pth in a project venv: none executes (sentinel files);
   plus the populated-ledger and host-hint branches of _update_check_report exercised (not the missing-ledger early return), with a
   valid baseline so blanket refusal cannot pass. (b) review dispatch: assert the real protected copy path (copy/ORCHESTRATION_PREFIX
   /cli.py), not the tests.helper_pins substitution; remove the dead checked_helper patch in
   test_review_reply_bounds_refuse_and_recover (review_runner no longer calls it) and record old -> new. (c) project host: tamper a
   VALID protected host entry and show the real spawn boundary refuses.
A5 (host git in the operational check, learning_engine.py ~2320-2323): show which git configuration, hooks and fsmonitor are
   neutralised when git reads the project on the host (cite the exact environment/argv: GIT_CONFIG_NOSYSTEM, GIT_CONFIG_GLOBAL,
   core.hooksPath, core.fsmonitor, safe.directory...); if any is not neutralised, neutralise it with a red-first test (a planted
   .git/config fsmonitor or hook command must not run).
NOT in this stage: whether operational QA may run project test code on the host at all (owner question, D1316).
Everything stays OFF; COCOLO_SKIP_REAL_PODMAN=1. Run the modules you change plus tests.test_golive_helpers (if present on this
branch), tests.test_golive_imports, tests.test_lifetime_cap_guard, tests.test_golive_git_inventory (regenerate the spawn inventory
with the spawn inventory generator if a runtime module changes; record old -> new) and the
metadata checks.

## Stage B (primary, D1327): stage A broke 34 tests that all pass on its base (U14 23ebdc69b)
Native on 042a25d8e: 362 tests, 62 failures and 1 error over 34 IDs; the 33 that exist on the base run there and ALL pass (103 s).
B1 HIGH (macOS): A1 sends signals only through a pidfd, which macOS lacks, so the bridge and its watchdog no longer stop a helper's
   tree on the owner's platform ("grandchild survived": tests.test_bridge DescendantTerminationTests x4, ChildTerminationTests
   test_watchdog_kills_the_child_after_the_bridge_is_sigkilled and test_detached_deadline_survives_fixture_wall_clock_disagreement).
   Leaving a tree running is never the safe outcome. Fix: signal through the strongest binding the platform gives, never weaker:
   (1) a pidfd where available; (2) an own child not yet reaped (its pid cannot be reused before the wait) and a process group whose
   leader is such a child (the group id cannot be reused while the leader exists); (3) only where neither exists (the detached
   watchdog after the bridge is killed), re-read the recorded birth identity immediately before each signal and signal only on a
   match; record this residual window in STATUS as a platform limit. Every existing termination test passes unchanged on macOS;
   keep stage A's tests (identity swap before a bound signal is refused) passing.
B2: the remaining U20-only failures, each to a cause with file:line, fixed without weakening an assertion: ClaudeHostReviewTests
   (init reasons now 'account_unavailable'; probe and ledger cases), ClaudePrimaryTests, BridgeCliLifecycleTests and HostOwnershipTests
   ('account services did not drain'; signature-fixed-worker threads left alive), tests.test_learning_cli_records
   test_trusted_host_lifecycle_opens_and_records_exact_assignment, and tests.test_u20_helper_corrections
   ProtectedRouteTests.test_real_children_protected_route_reads_populated_ledger ('unknown (children check gave no clear answer)'
   instead of 'open children may be running'). Likely causes to check first: the signature bootstrap's fixed cwd and bytecode filter
   (A3) and the shared snapshot budget/deadline (A2) refusing ordinary helper reads.
The 34 IDs: tests.test_bridge.BridgeCliLifecycleTests.test_claude_open_dispatch_validate_and_record_through_the_cli tests.test_bridge.BridgeCliLifecycleTests.test_codex_primary_bridges_a_codex_child_through_the_cli tests.test_bridge.BridgeCliLifecycleTests.test_invalid_result_reason_survives_cli_dispatch_and_host_commit tests.test_bridge.ChildTerminationTests.test_detached_deadline_survives_fixture_wall_clock_disagreement tests.test_bridge.ChildTerminationTests.test_watchdog_kills_the_child_after_the_bridge_is_sigkilled tests.test_bridge.ClaudeHostReviewTests.test_a_bootstrap_run_spends_the_probe_allowance tests.test_bridge.ClaudeHostReviewTests.test_a_probe_reserves_its_account_for_five_minutes tests.test_bridge.ClaudeHostReviewTests.test_a_second_project_reuses_or_waits_instead_of_probing tests.test_bridge.ClaudeHostReviewTests.test_alternate_backends_deny_claude_opens tests.test_bridge.ClaudeHostReviewTests.test_billing_probe_admits_consecutive_claude_children tests.test_bridge.ClaudeHostReviewTests.test_bootstrap_allows_exactly_one_probe tests.test_bridge.ClaudeHostReviewTests.test_BR1_ledger_path_a_saved_reused_then_paid_usage_then_a_repeat_refuses tests.test_bridge.ClaudeHostReviewTests.test_CI_3_each_init_reason_reaches_the_reply_and_survives_a_replay tests.test_bridge.ClaudeHostReviewTests.test_CI_4_a_real_settings_probe_completes_and_a_replay_keeps_the_client_version tests.test_bridge.ClaudeHostReviewTests.test_D40_a_real_problem_during_the_cooldown_is_reported_before_probe_cooldown tests.test_bridge.ClaudeHostReviewTests.test_exhausted_window_blocks_probes_at_ninety_percent tests.test_bridge.ClaudeHostReviewTests.test_explicit_host_client_matches_implicit_routing tests.test_bridge.ClaudeHostReviewTests.test_fresh_evidence_is_reused_and_stale_evidence_is_refreshed tests.test_bridge.ClaudeHostReviewTests.test_H2_a_recent_paid_usage_record_is_refused_by_the_ledger_not_reused tests.test_bridge.ClaudeHostReviewTests.test_legacy_recording_is_codex_only tests.test_bridge.ClaudeHostReviewTests.test_M1a_ledger_paid_usage_during_a_cooldown_is_refused_paid_usage_usable tests.test_bridge.ClaudeHostReviewTests.test_probe_denials_from_existing_evidence tests.test_bridge.ClaudeHostReviewTests.test_probe_is_admitted_like_a_run tests.test_bridge.ClaudePrimaryTests.test_bridged_claude_child_lifecycle_never_binds_a_native_agent tests.test_bridge.ClaudePrimaryTests.test_bridged_codex_child_lifecycle_through_the_cli tests.test_bridge.ClaudePrimaryTests.test_provider_observe_shows_an_attested_credits_waiver tests.test_bridge.ClaudePrimaryTests.test_routes_follow_the_claude_primary tests.test_bridge.DescendantTerminationTests.test_descendants_die_after_normal_completion tests.test_bridge.DescendantTerminationTests.test_descendants_die_after_sigterm_to_the_bridge tests.test_bridge.DescendantTerminationTests.test_descendants_die_after_the_deadline tests.test_bridge.DescendantTerminationTests.test_the_watchdog_kills_the_tree_after_the_bridge_is_sigkilled tests.test_bridge.HostOwnershipTests.test_every_mutation_refuses_another_or_missing_host tests.test_learning_cli_records.LearningCliTests.test_trusted_host_lifecycle_opens_and_records_exact_assignment tests.test_u20_helper_corrections.ProtectedRouteTests.test_real_children_protected_route_reads_populated_ledger
Run every module in that list plus tests.test_golive_helpers, tests.test_golive_git_inventory (regen pins; record old -> new),
tests.test_lifetime_cap_guard and the metadata checks. Bridge and process tests need sockets and real processes: list any you
cannot run as "needs native run" (the primary runs them).

## Stage C (acceptance corrections after the helper re-review, D1333; both fix rounds are used)
Review: reviews/040-s26-u20-helpers2-run-20261208-181302 (worker and verifier REJECT). Each item: failing test first, smallest fix.
C1 HIGH: ProcessTree.terminate returns False on the FIRST failed _signal_bound (process_tree.py ~1018-1024), so one descendant that
   exited or was reaped between the record read and its bind (record None, birth mismatch, ESRCH) stops signalling for every later,
   still-running descendant and skips the later kill rounds; the watchdog (~1223-1231, 1259) and bridge._kill_child ignore the result.
   Fix: never stop early. A pid that process_gone proves gone counts as stopped; any other failed bind marks _cleanup_incomplete and
   the loop continues with the remaining pids and the bounded rounds; return False only at the end. Callers that can act on an
   incomplete cleanup do so (the watchdog reports unconfirmed; the cleanup marker stays gated on cleanup_confirmed). Regression
   through terminate() AND watch(): an earlier tracked descendant disappears (reaped) and a later one stays alive; the later one is
   stopped.
C2 MEDIUM: pidfd_open present but failing with ENOSYS or EPERM (old Linux kernel, seccomp in some container runtimes) goes to the
   refusal path, so no tree is ever stopped on such hosts. Treat ENOSYS/EPERM as "no pidfd on this platform" and use the owned
   unreaped leader or the birth-recheck path (B1 step 3); ESRCH means gone (as C1); other errors fail closed for that pid without
   aborting the loop. Update the stage A test that pinned the refusal (record old -> new). Add a test that the real AttributeError
   fallback runs through terminate() (no create=True pidfd patch) on platforms without pidfd_open.
C3 MEDIUM (GA-19, decision 1317): run_operational_check_suite (learning_engine.py ~2308) accepts any project_root, loads that tree's
   QA configuration, runs git and launches with cwd=root; its callers are cli.py learning-run-operational-checks (both branches,
   ~4243-4285). Add the refusal BEFORE configuration loading, git and launch: refuse unless the resolved root is the project's own
   registered root (the ledger/host project identity the caller already validated) and is not inside any runner or child workspace
   or other location a runner or child can write (the same roots the existing writable-dependency rules name). Tests: a child
   workspace root, a root other than the registered one, a symlink to either: refused with nothing loaded or launched; the
   registered root still runs.
C4 MEDIUM: stage B added learning-update-check to PROTECTED_RUNTIME_COMMANDS and lets it skip the primary-session
   writable-dependency checks after only project_root == BUNDLE_ROOT (cli.py ~1470). Either prove in a test that
   learning-update-check is strictly read-only (writes nothing, launches nothing writable, reads only the protected copy) and record
   why skipping those checks weakens nothing, or keep the checks and make the protected runner pass them. Smallest correct choice.
C5 LOW: the signature cwd test still uses tests.helper_pins.pin_helpers (the substitution seam stage A removed elsewhere): use the
   real protected copy as the other stage A tests do, or record why the seam is needed there.
Run: tests.test_u20_helper_corrections tests.test_golive_helpers tests.test_process_tree (if present) tests.test_bridge
tests.test_container_runtime tests.test_owned_execution tests.test_cli_reports (if present) plus every module that names
process_tree, learning_engine operational checks or PROTECTED_RUNTIME_COMMANDS (grep -lw); regenerate pins (golive_spawn_inventory,
record old -> new) and the catalogue. tests.test_owned_execution has three failures inherited from U14 (they fail identically on
U14 23ebdc69b): leave them, list them in STATUS.

## Stage D (acceptance corrections from per-module native evidence, D1347; both fix rounds used)
Each of the 92 modules that failed in the long one-process run was run ALONE on U20 (f42bc4ada) and on its base (U14 23ebdc69b):
11 tests fail only on U20 (docs/requirements/s26/U20-STAGED-FAILS.txt). Everything else was cross-test leakage or fails
identically on the base. Smallest fix for each; red first where a test is added; no existing assertion weakened.
D1 (test setup, 8 tests, tests.test_prompt_stdin): the tests' fake ProcessTree.terminate does not accept the owned_process keyword
   U20 stage A added (TypeError from bridge._kill_child). Update the fake's signature to match the real one; no assertion change.
D2 (pin, tests.test_golive_transport test_lifetime_registry_existing_entries_are_byte_preserved): the pinned bytes of
   lifetime_caps.json no longer match. Find which U20 change altered the file; if U20 only APPENDED its own entries, refresh the
   pin as earlier units did (go-live's bytes kept, U20's entries added textually, never merged by key; record old -> new hash and
   the appended entries in STATUS). If any existing entry changed, revert that change instead.
D3 (security review list, tests.test_s26_container_dispatch test_r1_production_launcher_call_never_passes_explicit_settings):
   REVIEWED_COMPUTED_ACCESS no longer matches: U20 added computed-import or namespace sites (codex_agents/process_tree.py,
   codex_agents/learning_engine.py locals(), and any other the test lists). For each new site: remove it if it is not needed;
   otherwise add it to the reviewed list WITH a one-line reason in the test and in STATUS showing it cannot reach the activation
   gates or let explicit settings through. Never widen the scan or loosen its matching.
D4 (PRODUCTION, tests.test_audit_a4r_runner test_helper_runs_isolated_with_a_minimal_environment_and_fixed_answers, requirement
   A4R-2): stage C (C4) made runner.py pass CODEX_THREAD_ID into the learning-update-check helper's environment so the primary-session
   check passes. A4R-2 requires that helper to run with only HOME, USER, LOGNAME, PATH and LANG; the assertion stays. Remove
   CODEX_THREAD_ID from that environment and satisfy C4 another way: either (a) prove in a test that learning-update-check is
   strictly read-only (writes nothing, launches nothing writable, reads only the protected copy) and record why exempting it from
   the session checks weakens nothing, or (b) let the protected runner satisfy the check without a session identifier from the
   caller's environment. Choose the smaller correct option and say why in STATUS.
Run tests.test_prompt_stdin, tests.test_golive_transport, tests.test_s26_container_dispatch, tests.test_audit_a4r_runner,
tests.test_u20_helper_corrections, tests.test_golive_helpers, tests.test_lifetime_cap_guard, tests.test_golive_git_inventory and the
metadata checks; regenerate pins if a runtime file changed (record old -> new) and the catalogue twice (check each exit status).

## Stage E (D4 implementation, D1349; design decided by an independent CoCoLo design review: reviews/040-s26-u20-d4-design-run-20261208-213817, worker and verifier PASS)
Design B, in short (the review is authoritative where this summary is shorter):
E1. runner.Runner._children_check_environment returns ONLY HOME, USER, LOGNAME, PATH, LANG (remove CODEX_THREAD_ID). The A4R-2
    assertion and policy forms stay exactly as they are.
E2. session_guard: factor check_session(thread_id, ...) out of check_current_session with every existing refusal kept;
    check_current_session stays the outer-command wrapper and returns the validated record/context. Explicit dependency/TMPDIR
    context instead of the helper's scrubbed environment; the helper rereads the current session record every time.
E3. New codex_agents/runner_check_authority.py: register at protected runner admission AFTER the runner lock is taken (validated
    session, runner pid + kernel start time + boot via launch_journal.runner_identity's representation, project, runtime,
    state root, lock identity); private account-derived namespace separate from the container-session records (those and
    container_launch stay unchanged); exclusive create, no-follow bounded nonblocking reads, receipt-checked retirement on
    shutdown/error before the lock is released; crash/PID-reuse recovery that never removes a live replacement.
E4. cli._require_protected_runtime: for learning-update-check only, refuse child/container callers explicitly, resolve the
    authenticated DIRECT PARENT runner registration (no fallback to CODEX_THREAD_ID), pin project/runtime/state to it (refuse
    other --state-root), then run check_session on its subject; other primary-host commands keep check_current_session.
E5. gather_children treats a report with refused=true as not-a-clean-answer (verifier's defensive correction).
Tests red-first through the real protected runner entry and the real installed helper launch: populated and drained ledgers,
the other-version host hint, both gather_children call sites; refusals: child/container caller (also with markers stripped),
forged caller authority (CODEX_THREAD_ID set by the caller is ignored), project-controlled or symlinked record paths, unsafe or
oversized records, a FIFO record (must not hang), stale pid/birth/boot, unlocked or replaced lock, wrong project/runtime/state,
and a registered session whose permissions later change (must refuse). The stage D test
tests.test_audit_a4r_runner.ChildrenCheck.test_helper_runs_isolated_with_a_minimal_environment_and_fixed_answers goes green unchanged.
