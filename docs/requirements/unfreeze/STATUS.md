# UNFREEZE: status

Builder: code-writing exception (NATIVE-LAUNCHES.md). Worktree ~/Code/temp/cocolo-unfreeze, branch
feat/0889-self-unfreeze, base batch/0887 10e556ca. Brief: BRIEF.md (owner decision 1065 yes, path C).
Requirement registry: tests/requirements/unfreeze.json (UNF-1..UNF-5; UNF-6 = no version bump, evidence: VERSION and
runtime-releases.json untouched).

## Design (current, after fix round 1; the round notes below keep the history)
- `learning-restart-service --project-root P [--state-root S] [--host-client H]` (cli.py; module
  codex_agents/service_restart.py, in runtime_files.py; in PRIMARY_HOST_COMMANDS since round 2).
- Order: host class FIRST, before any record is read (FIX-R1 LOW): child session marker or run custody marker ->
  `restart_child_refused`; a primary's markers via `hosts.resolve_host_client`; no marker and no --host-client ->
  allowed only when `core_api._owner_terminal()` (the existing owner-terminal check) says so, else
  `host_client_unknown` (FIX-R1 M3: a child launched without markers has pipes, no terminal) -> read-only ledger
  (project id; runs the account still counts, `active_run_capacity`, not crashed, LIMIT 65) -> service discovery:
  the project's host lock (`<state>/rt/<digest>/host.lock`) free or absent -> `not_running`; uncheckable ->
  `service_unreadable`; held -> hint (unreadable -> `service_unreadable`, FIX-R1 L-M), runtime folder this uid and
  0700, socket peer this uid, launch line `takeover_process.same_project_service` -> `launch_journal.proof_digest`
  (bounded to MAX_ENTRIES files) -> journal proof `prove_no_child` (every unsettled v1 entry `tree_state` 'gone';
  a v2 container entry proven only when 'gone', an unadmitted intent has none, anything else
  `container_unproven` (FIX-R1 M2); every counted run covered by a proven or settled entry) -> owner enrollment
  (CollectorPaths client type) -> `service.stop_for_restart` {proof_digest} (timeout STOP_REQUEST_SECONDS 20).
- Service side (`_authorize_history` -> RunDriver.close_for_restart -> LaunchJournal.close_for_restart): reads the
  entries OUTSIDE the journal's writer lock `_gate` (FIX-R1 L-M), refusing if any entry blocks a restart whatever
  the digest (`_restart_blocks`, FIX-R1 M1: v1 spawning/launched, watched with a child not `tree_state` 'gone'; v2
  admitted intent/started/stopping/stop_failed) or the digest differs; then under `_gate` compares only the write
  generation (every `_write_locked`/`_remove_locked` counts one) and closes the launch gate for
  `RESTART_COMMIT_SECONDS` (10 s). Reply {stopping: true|false}; false -> `proof_changed`, nothing changed.
- FIX-R1 H1: the host sets `_restart_stop_requested`; its serve loop's `stopping_for_update()` commits the stop
  (`commit_restart_stop`: gate closed for good) only inside the window; after it the stop is withdrawn, the gate
  reopens and the service serves on. The CLI waits STOP_WAIT_SECONDS (30 s, longer than the window) for the host
  lock to be seen free or absent (an uncheckable lock is never "released") -> `stopped`; else
  `service_stop_incomplete` (answered) or `service_stop_unanswered` (the request got no answer). Any unexpected
  error before the request -> `restart_check_failed`. Every outcome is recorded.
- The launch gate (`_launch_open`, under `_gate`): claim intents (v2 container, v3 process), `check_intent` (the
  container read-back before creation) and `spawning`. `claimed`, `admitted` and settlement writes are not gated.
- Reason codes (each with its refusal_steps EXACT step except host_client_unknown, the existing one):
  restart_child_refused, host_client_unknown, restart_project_unknown, restart_records_unreadable,
  service_unreadable, service_unproven, service_not_this_project, process_check_failed, journal_unreadable,
  child_alive, child_unproven, run_unproven, container_unproven, proof_changed, service_stop_incomplete,
  service_stop_unanswered, restart_check_failed.
- Record: `<state>/projects/<id>/service-restarts.json` (0600, atomic replace, last 10 uses; only the latest
  host-class refusal is kept, FIX-R1 LOW); learning-status `service_restarts` {uses, last, summary} or null.
  docs/troubleshooting.md section updated for fix round 1.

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

## Fix round 1 (FIX-R1.md; review reviews/040-unfreeze-security-run-20261206-131049, both NOT READY)
New requirement IDs (tests/requirements/unfreeze.json): UNF-1c (M3 + LOW), UNF-2c (M1 + L-M lock), UNF-2d (M2),
UNF-4b (H1), UNF-5b (L-M + LOW). New module tests.test_unfreeze_live (real collector and project service
processes, the E2c harness; registered scenario/integration).
- RED (before any code, base b35b6331): unfreeze modules 43 tests, 10 failures + 4 errors, each the finding:
  H1 incomplete-stop test JournalError 'closed for a restart' at the new gate-open check; UNF-4b no
  commit_restart_stop; M1 direct op {'stopping': True} on a live child, journal close True on spawning/launched/
  watched; M2 close True on an admitted intent and at podman create, prove_no_child child_unproven/run_unproven
  instead of container_unproven/proven; M3 subprocess child without markers -> service_not_this_project (it went
  on), child on an unregistered root -> restart_project_unknown, 12 child refusals evicted the real use; L-M the
  racing claim blocked by the decision's reads, unreadable hint -> not_running, lock uncheckable -> stopped,
  enrollment error escaped (RuntimeError); LOW HistoryError -> service_stop_incomplete. tests.test_unfreeze_live
  RED: a child with no marker STOPPED a real service. (test_UNF_2d_once_the_gate_is_closed_no_container_is_created
  and the UNF-3 result_capacity_busy assertion held on the base: proofs of existing behaviour.)
- GREEN: test_unfreeze_restart + test_unfreeze_refusals + test_unfreeze_live 44 OK 82 s (live module 7 s).
  parallel_tests --module (all three): metadata_errors [], failed_units [], requirement_failures []. Catalogue
  regenerated twice byte-identical (the replaced racing check removed from UNF-2b by hand, GEN-1).
- Regression (named modules): refusal_steps, reply_shape_compatibility, b2_service_outcome, launch_journal,
  container_launch_journal, rsf_s7_journal 147 OK 31 s; dupd1_idle_handover, dupd1_service_launch,
  b4t_takeover_owner, service_protocol, dcap1_dispatch, health_holds, a4t_custody, host_commands 228 tests 80 s:
  only the 2 known base failures in dcap1_dispatch (ReviewReplyCauseTests/SavedReplyCauseTests, see round 1);
  b4m_compatibility 7 OK; root generate_test_metadata + s1_launch_metadata OK; test_runtime_release fails only on
  the known runtime digest pin (UNF-6). ruff clean.
- Not run here: `parallel_tests.py --affected 10e556ca` (service_host, project_driver and launch_journal are
  widely imported) and test_reply_shape_live (778 s; the stop_for_restart reply shape is unchanged): for the primary
  before merge.
- Remaining (recorded, not fixed): the `recorded` field of a host-class refusal still says whether the project's
  record folder exists; the owner-terminal check cannot tell the owner from a same-user process that opens a pty of
  its own (its documented limit); markers remain a consistency check, not identity (hosts.py trust model); the
  freeze itself is reproduced only in process (a real service cannot be given D-CAP-1 off), the real-process test
  proves the identity check, stop and fresh start.

## Open points for the primary / owner
- (Round 1 open points on the host class and the race are closed by UNF-1b and UNF-2b above.)
- The PRIMARY_HOST_COMMANDS addition changes the rendered Codex rule: installed projects get it at their next setup.
- Finding outside this unit (not changed; another unit handles it): takeover_owner.OwnerOperations.stop_service enrolls with the owner's
  LearningState, but service_enrollment.capability_path accepts only CollectorPaths, so its
  `service.stop_for_update` request carries no host preamble and is refused `service_refused_enrollment` (found here
  the same way: the stop was refused until the enrollment used client_paths(state)). test_dupd1_idle_handover mocks
  enroll_clients, so it does not see it; worth checking against root:test_e2e_dupd1_upgrade_journey.
- runtime digest: test_runtime_release fails until the version is set at merge (UNF-6).
