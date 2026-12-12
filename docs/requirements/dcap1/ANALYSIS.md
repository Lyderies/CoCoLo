# D-CAP-1 analysis: dispatch refusals with no cause, and slots only a service restart frees

Unit: fix/dcap1-dispatch (worktree cocolo-dcap1, base batch/0887 9e3c1693). Decisions 1044, 1051, 1052. Code-writing
builder exception (COCOLO-EXCEPTION, NATIVE-LAUNCHES.md). Paths below are under
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/` unless named otherwise. The installed copy
(0.8.85) was compared read-only: `prepared_dispatch.py`, `result_persistence.py`, `codex_worker.py`, `dispatch_api.py`,
`dispatch_codex_client` and the driver's `ready` step are byte-identical to this source, so the analysis holds for it.

## Evidence (control project, read-only)
- `reviews/040-verifier-extras-run-20261204-233732`: open 23:37:39, dispatch refused `dispatch_unavailable` 23:39:17
  (98 s later). Its run `run:f0ca44bd` later reads `cleanup_confirmed` in learning-run-status, is "stalled" in the
  health monitor and its orchestration close is refused `history_orchestration_pending` (D1044, D1051).
- `reviews/040-audit-a4t-design-run-20261205-001936`: verify refused `dispatch_unavailable` ~10 s after it started.
- `reviews/040-batch0886-review-run-20261205-010550`: open 01:05:57, dispatch refused `dispatch_unavailable` at
  01:10:27 (270 s later); `close-after-refusal.json` refused `history_orchestration_pending`.
- `reviews/040-a4r-review-run-20261205-011237`: the next review is refused `result_capacity_busy` at dispatch;
  live status reads results_in_flight 2 of 3 with no review running (D1052). Only a restart has settled such runs.
- In every reply the only field is `reason_code: dispatch_unavailable`; nothing names a cause (D1051 item 1).

## Every path that answers `dispatch_unavailable` during learning-review worker/verify dispatch
The CLI `dispatch` command (`cli.py` -> `client_runtime.dispatch_codex_client`) is the only dispatch step of
`review_runner.child`. `DispatchError` maps any code outside `DISPATCH_REASONS | known` to `dispatch_unavailable`
(`dispatch_api.py` `DispatchError.__init__`). The client gives that code on:

| # | Where | When | Reservations held at that moment |
|---|-------|------|------------------------------------|
| C1 | `dispatch_codex_client`, `run.prepare` loop | the run-driver exchange raises (transport refusal such as `service_refused_late`/`service_refused_busy` under load, timeout, or a reply shape `_run_driver` does not accept) | orchestration (open), host run registration, open binding; claim/lease only if preparation already went that far |
| C2 | same loop | the driver answers `failed`/`refused` with a code outside START_REASONS (`resource_low`, `history_service_unavailable`, `cocolo_login_*`, `history_orchestration_unavailable`, `history_conflict`, `history_invalid_input`): the code and its plain message are thrown away | as C1 |
| C3 | same loop | PREPARE_WAIT_SECONDS (600 s) pass while the run is still preparing | as C1 |
| C4 | `DispatchClient.call('dispatch.submit')` | transport failure, or the service's own refusal `dispatch_unavailable` (no dispatch service bound, re-entrant call) | claim admitted: account slot, result lease (`results_in_flight`), run slot, preparation, worker; no child yet |
| C5 | `DispatchClient.dispatch` status loop | the job reads `unknown` or `retired` | claim admitted, child launched (or about to be) |
| C6 | status loop | a status call fails other than by timeout (e.g. `service_refused_late`) | as C5; the job itself goes on |
| C7 | status loop / result read | the wait passes `wait_seconds` (timeout + 60 s), or the published result cannot be read or parsed | as C5 |
| C8 | `KeyboardInterrupt` (SIGINT/SIGTERM) | the waiting command is interrupted; a cancel is sent | as C5 |

Server side, `prepared_dispatch.PreparedDispatchService.drive` turns ANY exception of one job step into
`job.state = 'unknown'` and `supervisor.request_stop('monitor_unavailable')`, and keeps nothing of why (C5). Steps that
raise there: `_current` (the run is no longer `ready` in the driver, so authorization lapses), `_original`
(`history_conflict`), `issue_execution` (`history_execution_not_ready`), `lane.bind`, `pool.submit`, and, after the
child returned, `self._lane.submit`, which raises `history_result_unavailable` whenever the worker packet carries an
`error_code` and no body (`result_persistence.ResultPersistenceLane.submit`). `codex_worker._execute` returns such a
packet for ANY exception inside the child's run or result preparation (`worker_input_invalid`, `worker_failed`,
`worker_interrupted`; also `worker_unavailable`, `worker_result_discarded`), and keeps no reason.

## What happens to the reservations after C5 (the stuck slot)
After a job goes `unknown`, nothing in the service ever publishes its result: only the dispatch job's `running ->
publishing` step calls `lane.submit`. The run driver keeps the run in state `ready` and waits for the lane to read
`committed` (`project_driver.RunDriver._advance`, `ready` branch), which never happens. So the run:
- is never failed, so never fenced, settled or released; its account slot, result reservation (`results_in_flight`,
  state `reserved`, body NULL) and lease stay;
- counts as `busy()` (state `ready` is under way), so the O0c M3 rule that replaces a host holding stranded slots once
  idle never applies (`replace_when_idle` needs `not busy()`), and `idle_ns()` stays 0 while the pool/lane hold jobs;
- blocks its orchestration's close: `_unfinished` sees a reservation not `committed` (`history_orchestration_pending`);
- reads `cleanup_confirmed` in learning-run-status (the monitor saw the stopped child's tree end) and "stalled" in the
  health monitor.
Only a new service settles it, through the lost-run sweep of a stopped instance (`_settle_lost`, `_settle_entry`:
`process_gone` proof, `settle_lost_run` at the account, `record_account_settlement` in the store). That matches D1052
exactly: two runs, no child alive, results_in_flight 2 of 3, every new review refused `result_capacity_busy`.

## Most likely cause of tonight's refusals
`run:f0ca44bd` reads `cleanup_confirmed` in run status. That flag comes only from the bridge-liveness owner after a
dispatch job bound a supervisor (`bridge_liveness._synchronize` -> `monitor.observe_cleanup`), i.e. after
`dispatch.submit` was accepted and the job advanced past `queued`. So the child was launched; the refusal came 98 s and
270 s later, after the child ran: path C5. The run then stayed `ready` with its result never committed, which is the
stuck state D1052 describes; C1-C4 and C6-C8 do not leave a run in that state (C1-C3 never claim or fail closed; C6/C8
leave the job running to its normal release). Within C5 the evidence fits the child-side failure best: the child ran
for minutes, then its worker packet had no body (`_execute` caught an exception: `worker_failed` or
`worker_input_invalid`), `lane.submit` refused `history_result_unavailable`, `drive` marked the job `unknown`. Which
exception the child path raised is NOT recorded anywhere (the worker keeps no reason, `drive` keeps none, the client
reports none) - this is exactly D1051 item 1, and the fix makes the next one name itself. Both refusals at 23:37 and
01:05 happened while heavy local runs were in progress (HANDOFF: full run 00:42-01:05), so a load-related failure in the
child path is plausible; packet size is ruled out (bigger packets dispatched fine). The A4-T verify refusal at 00:23
(~10 s) is too quick for a child run; it most likely is C1/C2 (no claim), which is consistent with D1052 counting two
stuck runs, not three.

## Fix direction (requirements in REQUIREMENTS.md)
1. Record the cause: the dispatch job keeps a fixed cause when it goes `unknown` (the worker's error code, else the
   failing step's fixed code); the driver fails the run `run_dispatch_failed` with that cause; the client asks the
   driver after `unknown` and every client-side `dispatch_unavailable` carries `cause` + `detail` (fixed codes only).
2. Release in service: a run failed `run_dispatch_failed` whose claim was admitted is settled by THIS service with the
   same steps a later service uses (process-gone proof from the launch journal, account `settle_lost_run`, store
   closure), as soon as its worker is no longer active and the process proof holds; the orchestration is then closable
   and results_in_flight drops at the next expiry pass.
3. A run of the running service that is already in that state (job `unknown`, run `ready`) is found by the same driver
   step; one of an earlier, stopped service is settled by the existing sweep (unchanged).
