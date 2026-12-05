# UNFREEZE: status

Builder: code-writing exception (NATIVE-LAUNCHES.md). Worktree ~/Code/temp/cocolo-unfreeze, branch
feat/0889-self-unfreeze, base batch/0887 10e556ca. Brief: BRIEF.md (owner decision 1065 yes, path C).
Requirement registry: tests/requirements/unfreeze.json (UNF-1..UNF-5; UNF-6 = no version bump, evidence: VERSION and
runtime-releases.json untouched).

## Design
- New `learning-restart-service --project-root P [--state-root S]` (cli.py; module codex_agents/service_restart.py,
  listed in runtime_files.py). Not a primary-host command, so a protected runtime copy refuses it.
- Order: read-only ledger (project id; runs the account still counts, `active_run_capacity`, not crashed, LIMIT 65)
  -> host class (any Codex/Claude marker, a CoCoLo child marker or an explicit --host-client refuses
  `owner_host_required`) -> service identity (hint names the registered project; runtime folder this uid and 0700;
  socket peer this uid; launch line `takeover_process.same_project_service`: this state and project) -> journal proof
  (`prove_no_child`: every unsettled entry of any instance must be `launch_journal.tree_state` 'gone'; every counted
  run must have such an entry or a settled one; `legacy_unknown` never proven) -> journal re-read must equal the
  snapshot taken before the proof (`proof_changed`) -> the service's own `service.stop_for_update` as OWNER_CLIENT
  (enrolled with the CollectorPaths client type) -> wait for the host lock release (STOP_WAIT_SECONDS 30) ->
  re-read the counted runs (released_at_stop).
- No service running: outcome `not_running`, nothing done. The command never starts a service: the next request does.
- Reason codes (fixed, each with its own refusal_steps EXACT step): owner_host_required, restart_project_unknown,
  restart_records_unreadable, service_unreadable, service_unproven, service_not_this_project, process_check_failed,
  journal_unreadable, child_alive, child_unproven, run_unproven, proof_changed, service_stop_incomplete.
- Record: `<state>/projects/<id>/service-restarts.json` (0600, atomic replace, last 10 uses: at_ms, outcome,
  reason_code, held_slots, released_at_stop); only into the existing owner-only project folder. learning-status:
  `service_restarts` {uses, last, summary} or null. docs/troubleshooting.md has a new section.

## Tests (RED first, then GREEN)
- RED (before any code): tests.test_unfreeze_restart 2 errors (argparse: invalid choice 'learning-restart-service'
  AFTER the frozen part of UNF-3 had passed: 2 stuck runs held, close refused history_orchestration_pending, new review
  refused result_capacity_busy); tests.test_unfreeze_refusals ImportError (no service_restart). RefusalWordsTests
  (added later) RED 13 failures before the refusal_steps entries.
- GREEN: test_unfreeze_restart 2 OK 26 s; test_unfreeze_refusals 15 OK 31 s. parallel_tests --module for both:
  metadata_errors [], failed_units [], requirement_failures []. Catalogue regenerated twice byte-identical.
- Regression (named modules): runtime_release, cli_status_client_boundary, reply_shape_compatibility, refusal_steps,
  dupd1_idle_handover, contracts 92 tests (1 expected failure: runtime digest pin, see assertions.md); host_commands,
  rsf_s6_classify, b4t_takeover_owner, health_hygiene, launch_journal 178 OK 50 s; a4t_custody, health_holds,
  dupd1_service_launch, b4m_compatibility 85 OK 22 s; dcap1_dispatch 21 tests: 2 fail identically on the base code
  (ReviewReplyCauseTests/SavedReplyCauseTests, reverted-code run shows the same), not this unit; root
  generate_test_metadata + s1_launch_metadata OK. ruff clean.
- Not run here: `parallel_tests.py --affected 10e556ca` (cli.py is widely imported): for the primary before merge.

## Open points for the primary / owner
- Host class: the command refuses when Codex/Claude markers are present (the brief: non-owner host class refused).
  The primary's own Bash tool carries CLAUDECODE, so the primary would have to run it with the markers removed
  (env -u CLAUDECODE -u CLAUDE_CODE_SESSION_ID ...), or the owner decides that a primary host class may run it.
- Residual race: between the journal re-read and the service acting on the stop (milliseconds) the live service
  could move a `claimed` run to spawn; that child would then be stopped as lost by the service's own close.
- Finding outside this unit (not changed): takeover_owner.OwnerOperations.stop_service enrolls with the owner's
  LearningState, but service_enrollment.capability_path accepts only CollectorPaths, so its
  `service.stop_for_update` request carries no host preamble and is refused `service_refused_enrollment` (found here
  the same way: the stop was refused until the enrollment used client_paths(state)). test_dupd1_idle_handover mocks
  enroll_clients, so it does not see it; worth checking against root:test_e2e_dupd1_upgrade_journey.
- runtime digest: test_runtime_release fails until the version is set at merge (UNF-6).
