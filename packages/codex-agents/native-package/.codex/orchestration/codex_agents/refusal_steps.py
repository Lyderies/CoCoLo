"""S1-H1b: the next step for each refusal, in plain words (PLAN H1b-1 to H1b-3).

Fixed text only: no path, name or value ever reaches it. A code has its own step when a specific
action helps; otherwise its family's (the first word of the code); otherwise DEFAULT.
"""
from __future__ import annotations

DEFAULT = "Run learning-status to see what is held, then try again."

EXACT = {
    'codex_personal_instructions_present': "Empty or move AGENTS.md and AGENTS.override.md in the child's Codex home, "
                                           "then try again; CoCoLo helpers must not read personal instructions.",
    'history_canary_paid_usage': 'A canary never spends paid usage: replay only checked stored outcomes with known zero cost.',
    'route_stale': "The installed route has changed: route again, then open the run with that route.",
    'waiting_for_usage': "CoCoLo will resend after the displayed usage reset; use learning-cancel-run to cancel the waiting request.",
    'usage_exhausted': "Partial work was discarded; CoCoLo will resend fresh once after cleanup and the usage reset, or you can cancel.",
    # S44a: the usage report's refusals, each naming what to check.
    'usage_project_root_invalid': "The project root is not a folder this command can read: run it from the project "
                                  "folder with --project-root ., or give the project's full path.",
    'usage_project_not_registered': "This state does not know that project: give the project root CoCoLo was set "
                                    "up in, then try again.",
    'usage_state_unavailable': "CoCoLo's learning state could not be opened safely (its folder or key file has the "
                               "wrong owner or permissions, or is missing): run learning-status for the details.",
    'usage_store_unavailable': "A usage store could not be read: try again in a moment, or run learning-status.",
    'usage_window_invalid': "Give --since and --until as dates, with since earlier than until and at most 366 "
                            "days apart.",
    'account_busy': "The account's records were busy: try again in a moment.",  # M4b E1a-2
    'open_account_busy': "The account's records were busy: try again in a moment.",  # M4b E1a-2
    'status_ledger_busy': "The collector's records were busy: run learning-status again in a moment.",  # S1-H1a-6c
    'runtime_upgrade_required': "The client and the collector must use the same runtime: update this project with its "
                                "setup update command, then try again.",  # RSF-S1
    'result_capacity_full': "Close finished orchestrations (learning-close-orchestration), or wait for their "
                            "results to pass their retention.",
    'result_capacity_busy': "The space for results is used up: running children reserve room, and finished results stay "
                            "until closed. Wait for one, or close still-open finished orchestrations "
                            "(learning-close-orchestration); unattended closes wait for retention.",  # O10 RC-1
    'open_service_other_version': "The project's service is an earlier version's: when no run is active, start "
                                  "this version's with learning-start-project-service.",
    'open_service_not_running': "Start the project's service with learning-start-project-service, then try again.",
    'open_account_starting': "The account services are still starting: wait a moment and try again.",
    'open_account_closing': "The account services are stopping: wait for the collector to restart, then try again.",
    # OP-4: the project's opens in flight, or its runs opened and not yet claimed, are at their limit.
    'open_capacity_full': "This project's runs being opened, or opened and not yet claimed, are at their limit "
                          "(learning-status shows its open requests and pending bindings): wait for those runs to "
                          "start or finish, then open the run again.",
    'open_expired': "This open is older than the account keeps a finished open, and its record was removed: open "
                    "a new run for the task.",  # OP-2
    'billing_attestation_missing': "Attest billing for this project: run attest.py from the COCOLO folder "
                                   "(setup's billing step does this).",
    # S47D-R4: a Claude child reported a memory source at start although CoCoLo turns auto-memory off.
    'init_memory_present': "Claude Code reported a memory source for this child although CoCoLo turns its memory off: "
                           "check for a managed policy or a Claude update that turns memory on, then dispatch a new run.",
    'claude_backend_not_subscription': "This child must use the Claude subscription: sign Claude Code in with the "
                                       "subscription account (not an API key), then try again.",
    'claude_model_override_present': "Remove the model override from the Claude settings or environment, then try "
                                     "again.",
    'provider_exhausted': "The provider's usage window is used up: wait until its reset time (learning-status "
                          "shows it), then try again.",
    # T7 S2 finding 1: a run not yet finished keeps the orchestration open; restarting the service changes nothing.
    # D-CAP-1: a run whose dispatch ended is settled by the same service once its process is proven gone.
    'history_orchestration_pending': "A run has not finished: check it with learning-run-status. The same service settles "
                                     "it once its launch journal proves no child is left, so run "
                                     "learning-close-orchestration again shortly; an older service's run waits for its "
                                     "next start.",
    # UNFREEZE (UNF-5): learning-restart-service's refusals; nothing was changed by any of them.
    'restart_child_refused': "Ask the primary session (or the owner) to run learning-restart-service; a review child "
                             "cannot.",
    # FIX-R2 P1: the caller could not read the owner-only state (where the owner enrollment's key is kept).
    'owner_state_unavailable': "Run learning-restart-service from the primary session or the owner's own terminal, "
                               "as the user who owns CoCoLo's state; a sandboxed review child cannot.",
    'restart_project_unknown': "Give the project root CoCoLo was set up in (run learning-status there), then try again.",
    'restart_records_unreadable': "Run learning-status to check the collector and its records, then try again.",
    'service_unreadable': "Wait a moment and run learning-restart-service again; learning-status shows the service.",
    'service_unproven': "Run learning-status to check this project's service; the restart stays refused until it "
                        "is proven to be your own.",
    'service_not_this_project': "Check the project root you gave: only that project's own service can be restarted "
                                "this way.",
    'process_check_failed': "Wait a moment and try again; if it repeats, run learning-status.",
    'journal_unreadable': "Run learning-status (its unresolved launches show the entry), then try again.",
    'child_alive': "Wait for the running child to finish (learning-run-status shows it), then try again.",
    'child_unproven': "Wait a moment and try again; learning-status shows the runs whose end is not yet confirmed.",
    'run_unproven': "Run learning-status to see the held run; it is released by the account's own rules in time.",
    'container_unproven': "Wait for the container run to end (learning-status shows container holds); its service "
                          "or the next one's container recovery settles it, then try again.",
    'proof_changed': "A run moved on while it was checked: run learning-restart-service again.",
    'service_stop_incomplete': "Run learning-status in a moment to see whether the service stopped; if it still "
                               "serves, run learning-restart-service again.",
    'service_stop_unanswered': "Run learning-status in a moment, then run learning-restart-service again.",
    'service_stopped_for_update': "Run learning-status to see the updated service; if the project still holds stuck "
                                  "runs, run learning-restart-service again.",
    'service_update_stop_unconfirmed': "Run learning-status in a moment to see whether the updated service runs; if "
                                       "the project still holds stuck runs, run learning-restart-service again.",
    'service_stop_cause_unknown': "Run learning-status to see the service; if the project still holds stuck runs, run "
                                  "learning-restart-service again.",
    'restart_check_failed': "Try learning-restart-service again in a moment; if it repeats, run learning-status and "
                            "report it.",
    'history_orchestration_other_scope': "Opened before a CoCoLo update: try learning-close-orchestration with the "
                                         "same handle. Without update hand-over, it ends after 24 idle hours. "
                                         "Open a new one with learning-open-orchestration.",
    'history_orchestration_state': "This change does not fit the orchestration's current state or recorded usage. "
                                   "Nothing was changed. Run learning-orchestration-status to check it.",
    'preparation_managed_configuration': "A managed Codex configuration applies here and this child cannot run under "
                                         "it: ask the configuration's owner for an approved setting.",
    # S10 HM-6 (decision 355): the disk of the workspace or state folder is low or unreadable.
    'resource_low': "Free space on the disk named in the message, or change disk_free_bytes or disk_free_percent in "
                    "user-settings.json (see the configuration guide), then open the run again.",
    'cocolo_login_unavailable': "Check the selected CoCoLo login and its private files, then open the run again.",
    'cocolo_login_busy': "Wait for the selected CoCoLo login writer to finish; if its service stopped, wait for "
                         "recovery to prove its container gone, then open the run again.",
    # S26 go-live U2 (GL-ID-1).
    'cocolo_login_identity_mismatch': "The selected CoCoLo login is not signed in as the account that admits "
                                      "its runs (or a run found it signed in as another account and it is held): "
                                      "sign in again on that login as the account you want it to use, then open "
                                      "the run again.",
    'cocolo_login_identity_lock_busy': "The trusted CoCoLo login identity is being updated: wait a moment, then "
                                       "open the run again.",
    'claim_busy': "Every run slot is in use: wait for a running child to finish, then try again.",
    'probe_cooldown': "A fresh billing probe is not allowed within five minutes of the last one that passed: wait "
                      "until then, then run provider-observe again.",
    'probe_busy': "The billing probe is busy: wait a moment, then try again.",
    'review_invalid_spec': "Fix the review spec: it needs exactly id, summary, packet (a folder inside the "
                           "project), context, objective, verify_objective, expected_output, evidence and task. "
                           "task has exactly type (lookup, summary, bounded_research, open_research, confirmation, "
                           "code_review, design_review, security_review or verification), risk (low, medium or high; "
                           "high for security_review), "
                           "reason (required for security_review, design_review or high risk) and prior_findings "
                           "(the earlier finding ids; required for a confirmation).",
    'review_task_changed': "The spec's task (job type or risk) differs from the one recorded when the worker ran: "
                           "restore the task the worker ran with, or start a new review run.",
    'review_no_verdict': "The child gave no verdict: run that review stage again (a recorded result without one "
                         "cannot pass operational QA).",
    'recheck_result_mismatch': "The result you handed is not the one the service stored: read the stored result "
                               "(learning-record-host-result shows it) and record again with that body.",
    'recheck_inputs_mismatch': "This run was opened with other original inputs than the ones you gave: record it "
                               "with the inputs of its own open.",
    'history_unrecordable_orchestration_closed': "This orchestration has ended, so this run's result can no longer "
                                                 "be recorded; its report stays as it was (unrecorded).",
    'history_unrecordable_other_runtime': "This service cannot verify this run's recording authority. Keep its stored "
                                          "result. Run: bash setup.sh --update.",
    'history_unrecordable_host_class': "This run belongs to the other host (Codex or Claude): record it from that "
                                       "host's own session.",
    'history_unrecordable_context_state': "This run's stored inputs are not in a state that can be recorded: run "
                                          "learning-status, and open the run again if it never finished.",
    'history_unrecordable_legacy_no_context': "This run was stored by an older version without its inputs, so only "
                                              "its primary can record it: record it with the original inputs.",
    'history_result_expired': "This result's recording window has ended, so it can no longer be recorded: dispatch the "
                              "work again.",
    # UX-HCU-1: a plain terminal is not a host; learning-status cannot fix that.
    'host_client_unknown': "This command runs only from the project's host: run it inside the Claude Code or Codex "
                           "session that runs CoCoLo for this project (or name a host that is running there).",
    'service_refused_busy':"The service is busy with other connections: wait a moment, then try again.",
    # RS-E E2a-6 (0.8.60 full-run fixes): an older service's wake publication after a newer one's; only counted.
    'wake_stale': "This start of the project's service sent a wake notice that is out of date or conflicts with the one "
                  "the collector already holds, so it was ignored: nothing to do; if the project is not being "
                  "started, run learning-status.",
}

FAMILY = {
    'withdraw': "The open could not be withdrawn: check learning-run-status; use a new run after it ends.",
    'history': "The project's records refused this: run learning-status; if it repeats and no run is active, "
               "restart the project's service (learning-start-project-service).",
    'claim': "The account refused the launch claim: run learning-status for held slots, then dispatch again with a "
             "new run (never retry a fenced one).",
    'preparation': "The child's workspace could not be prepared: check the project is committed and readable, then "
                   "dispatch a new run.",
    'open': "The account refused the run's open: run learning-status, then open the run again.",
    'probe': "The billing probe did not complete: wait a moment and run provider-observe again.",
    'run': "Check the run with learning-run-status first: only if it says the run has ended, classify it "
           "abandoned (learning-classify-host-run-abandoned) and dispatch a new one.",
    'account': "The account services did not answer as expected: run learning-status; if it says faulted or "
               "unknown, restart the collector.",
    'dispatch': "The dispatch could not be completed: run learning-run-status for this run, then decide whether to "
                "dispatch a new one.",
    'observation': "The provider observation did not complete: run provider-observe again.",
    'service': "The service would not take the connection: wait a moment and try again; if it repeats, run "
               "learning-status.",
    'admission': "The provider refused admission: run provider-observe and check the provider's account state.",
    'claude': "Claude Code is not in the state this child needs: check its sign-in and settings, then try again.",
    'provider': "The provider is not available for this child: run provider-observe to see why.",
    'billing': "Billing evidence is missing or stale: run provider-observe, and attest billing if asked.",
    'codex': "Codex is not in the state this child needs: check its sign-in and configuration, then try again.",
    'client': "The client changed since the run was opened: open a new run from the same client.",
    'paid': "Paid usage would be used: check the provider's billing settings and attestation.",
    'result': "The result could not be recorded: run learning-status, then record it again.",
    'review': "The review stopped at a step: fix what that step's reason says, then run the same stage again.",
    'window': "The provider's usage window is used up: wait for its reset, then try again.",
}


# A result that fails its contract (these codes share no family word).
RESULT_STEP = ("The result does not meet its contract: correct it as the reason says; validate-result returns a "
               "repair_receipt only when a structural repair is allowed.")


def next_step(reason_code: object, retry_at: object = None) -> str:
    """The plain next step for a refusal's fixed reason code."""
    from .contracts import RESULT_VALIDATION_REASON_CODES
    if type(reason_code) is not str:
        return DEFAULT
    if reason_code == 'probe_cooldown':
        from datetime import datetime
        from .billing_probe_contracts import valid_probe_retry
        if valid_probe_retry(retry_at):
            local = datetime.fromisoformat(retry_at).astimezone().strftime('%H:%M')
            return ("A fresh billing probe is not allowed within five minutes of the last one that passed: "
                    f"wait until {local}, then run provider-observe again.")
    if reason_code in RESULT_VALIDATION_REASON_CODES:
        return EXACT.get(reason_code) or RESULT_STEP
    return EXACT.get(reason_code) or FAMILY.get(reason_code.split('_', 1)[0], DEFAULT)
