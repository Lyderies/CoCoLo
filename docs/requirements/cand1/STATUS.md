# cand1 STATUS

Branch feat/cand-host-items (cocolo-cand1) from 5b8e1525. Origins: decisions 656 (cancel hold), 671 (alert drops during retried stop),
664 (pre-update close QA scope); started as 775.
- CAND1-ALERT-1 done: launch_journal.container_holds keeps the attention line while `stopping` follows a failed attempt.
- CAND1-QA-1 done: client_runtime.orchestration_client passes the lifecycle scope to `_orchestration_qa`.
- CAND1-CANCEL-1 SKIPPED: the fix changes an accepted test_project_driver assertion; exact proposal in assertions.md.
Registered in scripts/test-layers/stages/timings.json; requirements regenerated twice identical.
