#!/bin/sh
# Primary native rerun, after applying the owner-only inherited B2 pin.
# No git writes, installs, live services or real podman.
set -eu
cd "$(dirname "$0")/../../.."
S39B_PY=$HOME/Code/temp/cocolo-tfvenv/bin/python
mkdir -p /tmp/s39b-native
export TMPDIR=/tmp/s39b-native COCOLO_SKIP_REAL_PODMAN=1 COCOLO_WORKER_TIMEOUT=240
"$S39B_PY" -B scripts/parallel_tests.py \
  --module claude:tests.test_contracts \
  --module codex:tests.test_account_observation_backup \
  --module codex:tests.test_account_settlement_wire \
  --module codex:tests.test_account_store_recovery \
  --module codex:tests.test_b2_service_outcome \
  --module codex:tests.test_b2_service_outcome_hosts \
  --module codex:tests.test_b4t_takeover_owner \
  --module codex:tests.test_backup_installed_project \
  --module codex:tests.test_backup_reply_private \
  --module codex:tests.test_batch2_b4s_integration \
  --module codex:tests.test_bridge_contract_boundary \
  --module codex:tests.test_cleanup_contracts \
  --module codex:tests.test_cli_ledger_boundary \
  --module codex:tests.test_contracts \
  --module codex:tests.test_crashed_account \
  --module codex:tests.test_diagnostic_delivery \
  --module codex:tests.test_dispatch_client_runtime \
  --module codex:tests.test_e2a_wake_wire \
  --module codex:tests.test_evaluation \
  --module codex:tests.test_history_api \
  --module codex:tests.test_history_service_upgrade \
  --module codex:tests.test_holds_report \
  --module codex:tests.test_large_project_backups \
  --module codex:tests.test_learning_adapters \
  --module codex:tests.test_learning_chunk_membership \
  --save-timings docs/requirements/s39b/native-1.json
"$S39B_PY" -B scripts/parallel_tests.py \
  --module codex:tests.test_learning_chunk_upgrade \
  --module codex:tests.test_learning_cli \
  --module codex:tests.test_learning_cli_host \
  --module codex:tests.test_learning_cli_keys_upgrade \
  --module codex:tests.test_learning_cli_records \
  --module codex:tests.test_learning_contracts \
  --module codex:tests.test_learning_cycle_core \
  --module codex:tests.test_learning_engine \
  --module codex:tests.test_learning_migration \
  --module codex:tests.test_learning_outcome_pages \
  --module codex:tests.test_learning_qa_upgrade \
  --module codex:tests.test_learning_retention \
  --module codex:tests.test_learning_source_image \
  --module codex:tests.test_learning_source_image_legacy \
  --module codex:tests.test_learning_source_transfer \
  --module codex:tests.test_learning_store \
  --module codex:tests.test_legacy_capacity_upgrade \
  --module codex:tests.test_lifetime_cap_guard \
  --module codex:tests.test_merge_library_contract \
  --module codex:tests.test_owner_backup_streamed \
  --module codex:tests.test_owner_backup_streamed_b \
  --module codex:tests.test_owner_key_contracts \
  --module codex:tests.test_owner_record_payload \
  --module codex:tests.test_project_history \
  --save-timings docs/requirements/s39b/native-2.json
"$S39B_PY" -B scripts/parallel_tests.py \
  --module codex:tests.test_project_holds_schema \
  --module codex:tests.test_project_host_result \
  --module codex:tests.test_project_learning_corpus \
  --module codex:tests.test_project_learning_identity \
  --module codex:tests.test_project_learning_live \
  --module codex:tests.test_project_learning_qa \
  --module codex:tests.test_project_qa_commit \
  --module codex:tests.test_project_request_queue \
  --module codex:tests.test_project_results \
  --module codex:tests.test_project_service \
  --module codex:tests.test_project_worker_result \
  --module codex:tests.test_rate_limit_contracts \
  --module codex:tests.test_refusal_steps \
  --module codex:tests.test_reply_shape_compatibility \
  --module codex:tests.test_rsa_step3 \
  --module codex:tests.test_rsf_s2_regressions \
  --module codex:tests.test_rsf_s3_resumable \
  --module codex:tests.test_rsf_s6_classify \
  --module codex:tests.test_rsf_s7_account \
  --module codex:tests.test_run_holds \
  --module codex:tests.test_run_retention \
  --module codex:tests.test_s14b_upgrade_indexes \
  --module codex:tests.test_s15_contract_caps \
  --module codex:tests.test_s39a_project_evaluation \
  --save-timings docs/requirements/s39b/native-3.json
"$S39B_PY" -B scripts/parallel_tests.py \
  --module codex:tests.test_s39b_project_lifecycle \
  --module codex:tests.test_service_host \
  --module codex:tests.test_validation_cli_client_boundary \
  --module codex:tests.test_record_context \
  --module codex:tests.test_run_provenance \
  --module codex:tests.test_host_open_provenance \
  --module codex:tests.test_project_operational_qa \
  --module root:test_generate_test_metadata \
  --module codex:tests.test_routing \
  --module codex:tests.test_routing_judgment \
  --module codex:tests.test_routing_risk \
  --module codex:tests.test_dispatch_preflight \
  --module codex:tests.test_bridge \
  --module codex:tests.test_route_live_root \
  --module codex:tests.test_route_exhausted_live \
  --module codex:tests.test_route_exhausted_open \
  --module codex:tests.test_usage_recheck_live \
  --save-timings docs/requirements/s39b/native-4.json
"$S39B_PY" -B scripts/parallel_tests.py --profile soak --module codex:tests.test_reply_shape_live --save-timings docs/requirements/s39b/native-reply-shape-live.json
