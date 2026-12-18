# D-CAP-1: dispatch refusals name their cause and never hold capacity until a restart

Code-writing builder exception (COCOLO-EXCEPTION, NATIVE-LAUNCHES.md). Worktree cocolo-dcap1, branch
fix/dcap1-dispatch, base batch/0887 9e3c1693. Brief: reviews/040-dcap1-fix/brief.md (control project). Owner
decisions 1044, 1051, 1052. Analysis first: ANALYSIS.md (cause: path C5, a dispatch job that went `unknown` after its
child ran leaves its run `ready` for good, holding every reservation).

## Accepted requirements (from the brief; how each is met is said under it)
- DCAP1-1. Every dispatch refusal records its specific cause (a fixed reason code plus a scrubbed detail) in the reply,
  the run status and learning-status; `dispatch_unavailable` is never returned without a cause.
  - The dispatch service keeps a fixed cause for each job that goes `unknown`: the worker's own error code when the
    child returned without a body (`worker_failed`, `worker_input_invalid`, ...), else the failing step's fixed code
    (a reason_code identifier), else `dispatch_step_failed`. Never exception text.
  - The run driver fails such a run `run_dispatch_failed` and keeps that cause; its run view says it
    (`message`: "the dispatch stopped: <cause>").
  - Every client-side `dispatch_unavailable` carries `cause` (one of DISPATCH_CAUSES: prepare_unreachable,
    prepare_refused, prepare_timed_out, submit_unreachable, submit_refused, dispatch_stopped, status_unreachable,
    wait_timed_out, result_unreadable, interrupted) and `detail` (a fixed identifier: the transport refusal, the
    driver's code or the job's cause). The `dispatch` CLI reply and the `learning-review` reply print both.
  - learning-run-status of a run the driver failed adds `run_failure` {reason_code, cause}.
  - learning-status (`project_service`) shows the last dispatch failure of this service: reason, cause and age.
- DCAP1-2. A dispatch refused before a child launched releases every reservation it took (result-in-flight, run slot)
  and leaves its orchestration closable (or closes it) without a service restart; results_in_flight never counts a run
  that never launched.
  - A run failed `run_dispatch_failed` with an admitted claim is settled by THIS service with the steps a later service
    uses for a lost run: the launch journal's process proof (`claimed` = never spawned; `watched` -> `process_gone`, the
    two-sample kernel proof), the account's `settle_lost_run` (account slot released), the store's closure
    (`record_account_settlement`: the reservation `retiring`, its hold released), then the journal `settled`. It is
    tried only once the dispatch job is `unknown` (or never submitted) and the run's worker is not queued or active,
    so nothing can launch or publish it afterwards; a missing proof is asked again later and never forced.
  - A run that became `ready` but whose dispatch was never submitted (its client gave up first, paths C1-C4) fails
    `run_dispatch_failed` (cause `dispatch_never_submitted`) after PREPARE_WAIT_SECONDS and is settled the same way.
  - Its orchestration then closes (`history_orchestration_pending` no longer), and results_in_flight drops once the
    store's expiry pass retires the `retiring` reservation (EXPIRY_SECONDS).
- DCAP1-3. An existing stuck attempt (run `ready` with a dead dispatch job, run status cleanup_confirmed) is settled on
  the next status/admission check, not only at the next service start, with proof that no child process exists for it.
  - The check is state-based and runs on every driver step (before the service answers any status or admission
    request), so an attempt that was already stuck when the check is first able to run is found too. The proof is the
    launch journal's (above); an attempt without it stays held and is reported, never released on age alone.
  - An attempt of an earlier, STOPPED service is settled by the existing lost-run sweep (unchanged, SWEEP_SECONDS).
    One held by today's live 0.8.85 service can only be settled by code that runs in it: that still needs the owner's
    restart (D1052) or the 0.8.87 install; this unit changes no running service.
- DCAP1-4. Tests reproduce tonight's sequence red first: a refused dispatch, then a second refused retry, then a third
  review admitted (fails today with result_capacity_busy).
  - tests/test_dcap1_dispatch.py, real CLI + in-process collector/account/project service harness (DriverHarness):
    one finished, unclosed review leaves a committed result (as tonight); two reviews whose child returns no result are
    refused; the third is admitted and returns its result. Red on the base: the third is refused
    result_capacity_busy and the refusals carry no cause.

## Round 2 (brief reviews/040-dcap1-fix-r2; findings: the CoCoLo freeze analysis, criteria dcap1-coverage and prevention,
## the verifier's additions as requirements). Test first for each (tests/test_dcap1_dispatch.py).
- DCAP1-5 (MED, safety). Settlement fails CLOSED when the worker-pool snapshot raises: the run is skipped and asked
  again later (capped backoff), never treated as an absent worker. Test: SettlementFailsClosedTests (snapshot raises
  while the worker is queued: nothing settled, retried, settled only once the worker is readable and not queued).
- DCAP1-6 (MED). No run holds capacity in this service until a restart:
  - a job that ended `retired` (or `unknown`) without a committed result is reported by `failure()` like `unknown`
    (`retired` is reachable only after `published`, so this is a guard), and settled by the same proof-gated path;
  - a job gone unknown after the lane left the unpublished states: the lane already holds the result, so it commits
    and the run releases normally (test: job unknown partway through publication); a publication the lane can never
    commit (refused for good, or still failing at the run's deadline) fails the run `run_failed` as before, and the
    run is now settled by the same proof-gated path instead of held until the next service;
  - no premature release: missing, corrupt, `spawning`/`launched` or unknown-version journal entries, and a
    surviving descendant (no `process_gone` proof), keep the run held and asked again.
  - Out of scope, unchanged: a lane whose writer faulted (`unknown`, `run_unavailable`) cannot write a store closure in
    this service; the next service's lost-run sweep settles it.
- DCAP1-7 (LOW/MED). A valid child result (worker returned, no error code) whose hand-over (`lane.submit`, the owner's
  result) fails transiently is retried with a capped backoff until the run's hard deadline; only a permanent refusal
  (the dispatch no longer authorized or in conflict, an invalid packet) or the deadline ends the job (`unknown`, with
  the step's fixed code as its cause).
- DCAP1-8. Client-side causes are persisted: after any client-side `dispatch_unavailable` (other than a stopped job,
  which the driver knows), the client tells the run driver (`run.dispatch_cause`, best effort); the run keeps it per
  attempt (`client_failure` {cause, detail} in learning-run-status) and learning-status `last_dispatch_failure` shows
  it (reason `dispatch_unavailable`, cause, detail, age). A later `dispatch_never_submitted` keeps it: run status keeps
  `client_failure`, and the service's last failure names it as its detail. `cause_detail` accepts only members of
  `dispatch_api.CAUSE_DETAILS`, a fixed catalogue (history, control, transport, dispatch, preparation and run-driver
  codes, worker packet codes, service-hint codes, a few fixed step names), never any identifier.
- DCAP1-9. The 30 s (5 s without a cause) wait for a stopped dispatch's cause passes only the remaining wait into
  each run.describe; a blocking exchange never runs past the limit.
- DCAP1-10 (diagnostic). learning-status `project_service.result_holders` {live, committed_unclosed, retiring}: the
  store's result reservations by state, so "2 of 3, busy" explains itself (a committed unclosed result's bytes count).
- Also tested: a submission racing the 600 s boundary launches nothing after settlement (LateSubmissionTests); a
  settlement cut between the account and the store, then a restart, finishes once (SettlementRestartTests).

## Round 3, the last (findings: reviews/040-dcap1-review-run-20261205-134051, result.json and vresult.json; the verifier
## wins where they differ). Test first for each.
- DCAP1-11 (MED, verifier LOW-MED): a valid result is never dropped on a transient fault. A failed hand-over whose
  check (the pool read) also fails keeps the job `running` and hands over again until the run's hard deadline.
- DCAP1-12 (verifier HIGH-MED): settlement tells "the pool no longer holds this worker" (absent for certain, still
  gated by the journal's process proof) from a pool read error (held and asked again).
- DCAP1-13 (verifier, race): settlement re-reads the dispatch job just before using the journal's proof; a job
  accepted and not ended, or an unreadable dispatch service, keeps the run held.
- DCAP1-14 (MED, DCAP1-F1): a store-writer fault (`run_unavailable`) is an explicit, bounded hold. The refusal names
  `service_writer_fault`; the faulted service stops at once (O10 D13) and the next command's service settles the run
  with the journal's process proof (lost-run sweep). No store closure can be written without a writer, so it is not
  settled in the faulted service itself; nothing waits for a manual restart.
- DCAP1-15 (review MED, verifier LOW, pre-existing): a review step's saved reply keeps only approved cause codes.
- Coverage the review asked for: a job gone unknown partway through publication keeps its committed result (DCAP1-6);
  a settlement cut before its journal mark, then a restart, finishes once (DCAP1-3).
