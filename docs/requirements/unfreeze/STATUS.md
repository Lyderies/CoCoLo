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

## Round 2 (primary decisions on the round-1 report)
- UNF-1b: `learning-restart-service` joins PRIMARY_HOST_COMMANDS (so the Codex rule and a protected runtime copy serve
  it, and the A2M2-1 child guard covers it there). The command's own check uses `hosts.resolve_host_client`: a
  Claude Code or Codex primary, or the owner's terminal (no host marker, no --host-client), may run it; the child
  session marker or the per-run custody marker (`COCOLO_RUN_TAG`) refuses `restart_child_refused` whatever host
  it names; markers missing, mixed or disagreeing with --host-client refuse `host_client_unknown` (existing code and
  step). `owner_host_required` is gone. Nobody is told to unset markers.
- UNF-2b: the final decision is the service's. New history op `service.stop_for_restart` (request id
  `restart-stop`, payload {proof_digest}, reply {stopping: bool}; OWNER_CLIENT enrollment as for the update stop).
  The CLI reads `launch_journal.proof_digest` (every entry file's checked content) BEFORE its proof and sends it;
  the service (service_host `_authorize_history` -> RunDriver.close_for_restart -> LaunchJournal.close_for_restart)
  compares it with its journal under `_gate`, the RLock every entry write and removal now takes, and only if equal
  closes its launch gate (process_intent, container intent, check_intent and spawning then raise JournalError: no
  claim, no spawn, no container) and sets the stop. Otherwise reply stopping false -> `proof_changed`, nothing
  stopped, gate open. `claimed` (written after an admission already made) and settlement writes are not gated.
  The client-side journal re-read of round 1 is removed (the service decides).
- RED: the deterministic race test (a claim intent written as the CLI enrolls for the stop, after every CLI check)
  stopped the service on the round-1 code: (0, stopped) instead of (2, proof_changed); the host-class tests 12
  failures; JournalGateTests 3 errors (no close_for_restart/proof_digest). GREEN: unfreeze modules 31 OK 59 s.
- Round 2 regression (named modules): b2_service_outcome, reply_shape_compatibility, host_commands,
  host_commands_own_root_a, host_commands_cli_2, a2a3_followups, cli_ledger_boundary, s40_standard, launch_journal,
  container_launch_journal, rsf_s7_journal, refusal_steps, service_protocol: first pass 647 tests, failures only in
  the op-set pin, the live reply-shape proof and the standard's command classification (all fixed, assertions.md);
  then b2_service_outcome + s40_standard 96 OK 28 s; reply_shape_live 5 OK 778 s (it drives ~40 modules).
  parallel_tests --module (both unfreeze modules): metadata_errors [], failed_units [], requirement_failures [];
  catalogue regenerated twice byte-identical (the renamed round-1 check removed from UNF-4 by hand: GEN-1 keeps
  committed checks); root generate_test_metadata + s1_launch_metadata OK; ruff clean.

## Open points for the primary / owner
- (Round 1 open points on the host class and the race are closed by UNF-1b and UNF-2b above.)
- The PRIMARY_HOST_COMMANDS addition changes the rendered Codex rule: installed projects get it at their next setup.
- Finding outside this unit (not changed; another unit handles it): takeover_owner.OwnerOperations.stop_service enrolls with the owner's
  LearningState, but service_enrollment.capability_path accepts only CollectorPaths, so its
  `service.stop_for_update` request carries no host preamble and is refused `service_refused_enrollment` (found here
  the same way: the stop was refused until the enrollment used client_paths(state)). test_dupd1_idle_handover mocks
  enroll_clients, so it does not see it; worth checking against root:test_e2e_dupd1_upgrade_journey.
- runtime digest: test_runtime_release fails until the version is set at merge (UNF-6).
