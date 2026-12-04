#!/bin/sh
# Primary native verification only; never run this inside the builder sandbox.
set -eu
cd "$(dirname "$0")/../../.."
S39A_PY=$HOME/Code/temp/cocolo-tfvenv/bin/python
mkdir -p /tmp/s39a-native
export TMPDIR=/tmp/s39a-native COCOLO_SKIP_REAL_PODMAN=1 COCOLO_WORKER_TIMEOUT=240
"$S39A_PY" -B scripts/parallel_tests.py \
  --module codex:tests.test_b2_service_outcome \
  --module codex:tests.test_cli_ledger_boundary \
  --module codex:tests.test_dispatch_client_runtime \
  --module codex:tests.test_evaluation \
  --module codex:tests.test_history_api \
  --module codex:tests.test_history_service_upgrade \
  --module codex:tests.test_learning_cli \
  --module codex:tests.test_learning_cli_records \
  --module codex:tests.test_learning_cycle_core \
  --module codex:tests.test_learning_engine \
  --module codex:tests.test_learning_migration \
  --module codex:tests.test_learning_store \
  --module codex:tests.test_lifetime_cap_guard \
  --module codex:tests.test_project_history \
  --module codex:tests.test_project_host_result \
  --module codex:tests.test_project_learning_live \
  --module codex:tests.test_project_qa_commit \
  --module codex:tests.test_project_worker_result \
  --module codex:tests.test_reply_shape_compatibility \
  --module codex:tests.test_s39a_project_evaluation \
  --module codex:tests.test_service_host \
  --module codex:tests.test_validation_cli_client_boundary \
  --module root:test_generate_test_metadata \
  --save-timings docs/requirements/s39a/native-tests.json
"$S39A_PY" -B scripts/parallel_tests.py --profile soak --module codex:tests.test_reply_shape_live --save-timings docs/requirements/s39a/native-reply-producer-tests.json

# Fix round 1: all migration/backup/restore and indexed-record compatibility modules.
"$S39A_PY" -B scripts/parallel_tests.py \
  --module codex:tests.test_learning_migration \
  --module codex:tests.test_learning_source_image \
  --module codex:tests.test_learning_source_image_legacy \
  --module codex:tests.test_learning_source_transfer \
  --module codex:tests.test_learning_chunk_upgrade \
  --module codex:tests.test_learning_qa_upgrade \
  --module codex:tests.test_learning_cli_keys_upgrade \
  --module codex:tests.test_backup_installed_project \
  --module codex:tests.test_backup_reply_private \
  --module codex:tests.test_account_observation_backup \
  --module codex:tests.test_large_project_backups \
  --module codex:tests.test_owner_backup_streamed \
  --module codex:tests.test_owner_backup_streamed_b \
  --save-timings docs/requirements/s39a/native-fix-round1-backup-migration.json
"$S39A_PY" -B scripts/parallel_tests.py \
  --module codex:tests.test_project_learning_corpus \
  --module codex:tests.test_project_learning_qa \
  --module codex:tests.test_project_learning_identity \
  --module codex:tests.test_learning_chunk_membership \
  --module codex:tests.test_learning_outcome_pages \
  --module codex:tests.test_learning_contracts \
  --module codex:tests.test_refusal_steps \
  --module codex:tests.test_account_store_recovery \
  --module codex:tests.test_project_results \
  --module codex:tests.test_project_holds_schema \
  --module codex:tests.test_rsa_step3 \
  --module codex:tests.test_rsf_s2_regressions \
  --module codex:tests.test_rsf_s3_resumable \
  --module codex:tests.test_rsf_s6_classify \
  --module codex:tests.test_rsf_s7_account \
  --module codex:tests.test_s14b_upgrade_indexes \
  --module codex:tests.test_legacy_capacity_upgrade \
  --module codex:tests.test_learning_retention \
  --module codex:tests.test_run_holds \
  --module codex:tests.test_run_retention \
  --save-timings docs/requirements/s39a/native-fix-round1-record-copy.json
