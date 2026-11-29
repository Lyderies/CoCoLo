#!/bin/sh
# Primary native rerun only. Run after edits finish; do not overlap a full run.
# Explicit union of op-set/reply-shape/vocabulary audit and affected S38/S39a boundaries.
# CAND2_PY must name the durable test Python. No service install or git write.
set -eu
cd "$(dirname "$0")/../../.."
: "${CAND2_PY:?Set CAND2_PY to the durable test Python}"
CAND2_TMP=$(mktemp -d /private/tmp/cand2-native.XXXXXX)
trap 'rmdir "$CAND2_TMP" 2>/dev/null || true' EXIT HUP INT TERM
CAND2_RESULT=0
run_batch() {
  env -i PATH="${PATH}" HOME="${HOME}" TMPDIR="$CAND2_TMP" COCOLO_SKIP_REAL_PODMAN=1 COCOLO_WORKER_TIMEOUT=240 \
    "$CAND2_PY" -B scripts/parallel_tests.py --jobs 4 "$@" || CAND2_RESULT=1
}

# Keep batches small; continue after failures so every pin module gets a result.
# Known accepted assertion conflict is documented in assertions.md.
run_batch \
  --module codex:tests.test_account_api \
  --module codex:tests.test_account_billing_jobs \
  --module codex:tests.test_account_claim_jobs \
  --module codex:tests.test_account_claim_operation
run_batch \
  --module codex:tests.test_account_host \
  --module codex:tests.test_account_ingress \
  --module codex:tests.test_account_lane_restart \
  --module codex:tests.test_account_observation_failure
run_batch \
  --module codex:tests.test_account_observation_jobs \
  --module codex:tests.test_account_observation_schema \
  --module codex:tests.test_account_settlement_driver \
  --module codex:tests.test_account_settlement_wire
run_batch \
  --module codex:tests.test_account_store_recovery \
  --module codex:tests.test_admission_inputs \
  --module codex:tests.test_b2_service_outcome \
  --module codex:tests.test_b2_service_outcome_hosts
run_batch \
  --module codex:tests.test_b2_service_outcome_paths \
  --module codex:tests.test_b2_service_outcome_round2 \
  --module codex:tests.test_b4t_record_after_handover \
  --module codex:tests.test_b4t_takeover
run_batch \
  --module codex:tests.test_b4t_takeover_owner \
  --module codex:tests.test_batch2_b4s_integration \
  --module codex:tests.test_bridge \
  --module codex:tests.test_capacity_status_api
run_batch \
  --module codex:tests.test_cli_ledger_boundary \
  --module codex:tests.test_cli_observation_runtime \
  --module codex:tests.test_cli_status_client_boundary \
  --module codex:tests.test_codex_verifier_preparation
run_batch \
  --module codex:tests.test_codex_worker \
  --module codex:tests.test_collector_exit \
  --module codex:tests.test_contracts \
  --module codex:tests.test_control_api
run_batch \
  --module codex:tests.test_control_loop \
  --module codex:tests.test_crashed_account \
  --module codex:tests.test_diagnostic_delivery \
  --module codex:tests.test_dispatch_client_runtime
run_batch \
  --module codex:tests.test_dispatch_delivery_cli \
  --module codex:tests.test_dispatch_wait \
  --module codex:tests.test_e1a_evidence \
  --module codex:tests.test_e2a_wake_wire
run_batch \
  --module codex:tests.test_evaluation \
  --module codex:tests.test_health_contention \
  --module codex:tests.test_health_monitor \
  --module codex:tests.test_health_resources
run_batch \
  --module codex:tests.test_history_api \
  --module codex:tests.test_history_service_upgrade \
  --module codex:tests.test_holds_report \
  --module codex:tests.test_learning_cli
run_batch \
  --module codex:tests.test_learning_cli_host \
  --module codex:tests.test_learning_cli_records \
  --module codex:tests.test_learning_contracts \
  --module codex:tests.test_learning_cycle_core
run_batch \
  --module codex:tests.test_learning_engine \
  --module codex:tests.test_learning_store \
  --module codex:tests.test_ledger_busy_answers \
  --module codex:tests.test_ledger_lock_limits
run_batch \
  --module codex:tests.test_ledger_owner_wiring \
  --module codex:tests.test_legacy_capacity_upgrade \
  --module codex:tests.test_lifetime_cap_guard \
  --module codex:tests.test_lost_run_settlement
run_batch \
  --module codex:tests.test_merge_library_adversarial \
  --module codex:tests.test_merge_library_harness \
  --module codex:tests.test_merge_library_model_sweep \
  --module codex:tests.test_merge_library_review
run_batch \
  --module codex:tests.test_merge_library_states \
  --module codex:tests.test_open_request_lifetime \
  --module codex:tests.test_open_withdrawal \
  --module codex:tests.test_prepared_dispatch
run_batch \
  --module codex:tests.test_project_driver \
  --module codex:tests.test_project_history \
  --module codex:tests.test_project_hold_register \
  --module codex:tests.test_project_host_open
run_batch \
  --module codex:tests.test_project_host_result \
  --module codex:tests.test_project_learning_live \
  --module codex:tests.test_project_learning_qa \
  --module codex:tests.test_project_orchestration
run_batch \
  --module codex:tests.test_project_qa_commit \
  --module codex:tests.test_project_request_queue \
  --module codex:tests.test_project_service \
  --module codex:tests.test_project_service_startup
run_batch \
  --module codex:tests.test_project_start_more \
  --module codex:tests.test_project_worker_result \
  --module codex:tests.test_publication_replay_driver \
  --module codex:tests.test_rate_limit_contracts
run_batch \
  --module codex:tests.test_refusal_steps \
  --module codex:tests.test_reply_shape_compatibility \
  --module codex:tests.test_result_diagnostics \
  --module codex:tests.test_review_qa
run_batch \
  --module codex:tests.test_rsf_s1_ingress \
  --module codex:tests.test_rsf_s1_ingress_socket \
  --module codex:tests.test_rsf_s4_slots \
  --module codex:tests.test_rsf_s6_classify
run_batch \
  --module codex:tests.test_run_provenance \
  --module codex:tests.test_run_retention \
  --module codex:tests.test_s17c_stored_records \
  --module codex:tests.test_s36f_goal_ledger
run_batch \
  --module codex:tests.test_s37_r8b_close_after_update \
  --module codex:tests.test_s37bcd \
  --module codex:tests.test_s38_usage_recovery \
  --module codex:tests.test_s38_usage_recovery_live
run_batch \
  --module codex:tests.test_s39a_project_evaluation \
  --module codex:tests.test_s39b_project_lifecycle \
  --module codex:tests.test_s39c_project_routing \
  --module codex:tests.test_s40_standard
run_batch \
  --module codex:tests.test_s7_owner_load \
  --module codex:tests.test_service_host \
  --module codex:tests.test_service_ownership_audit \
  --module codex:tests.test_service_protocol
run_batch \
  --module codex:tests.test_service_transport \
  --module codex:tests.test_signature_inputs \
  --module codex:tests.test_signature_job_intake \
  --module codex:tests.test_trial_run_driver_bugs
run_batch \
  --module codex:tests.test_upgrade_handover \
  --module codex:tests.test_usage_recheck \
  --module codex:tests.test_validation_cli_client_boundary \
  --module codex:tests.test_workspace
run_batch \
  --module codex:tests.test_write_merge \
  --module root:test_attest \
  --module root:test_e2e_strictness \
  --module root:test_generate_test_metadata
run_batch \
  --module root:test_setup_sh \
  --module root:test_test_framework \
  --module root:test_test_framework_r3

run_batch --profile soak --module codex:tests.test_reply_shape_live

# Additional fixed state/reason/outcome vocabulary pins from the symbol audit.
run_batch \
  --module codex:tests.test_b7b_recovery \
  --module codex:tests.test_billing_probe_api \
  --module codex:tests.test_billing_probe_worker \
  --module codex:tests.test_container_launch_journal
run_batch \
  --module codex:tests.test_container_stop \
  --module codex:tests.test_event_retention \
  --module codex:tests.test_learning_retention \
  --module codex:tests.test_memory_holds
run_batch \
  --module codex:tests.test_retirement_sweep \
  --module codex:tests.test_state_location \
  --module root:test_e2e_learning_guard

exit "$CAND2_RESULT"
