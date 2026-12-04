# cand1 STATUS

Branch feat/cand-host-items (cocolo-cand1) from 5b8e1525. Origins: decisions 656 (cancel hold), 671 (alert drops during retried stop),
664 (pre-update close QA scope); started as 775.
- CAND1-ALERT-1 done: launch_journal.container_holds keeps the attention line while `stopping` follows a failed attempt.
- CAND1-QA-1 REVERTED (decision 779 review): sending the old runtime digest to the history service is refused (history_service.py requires the current digest) and the advisory read swallows it, so qa was always omitted; the report itself is keyed by orchestration id and read under the current runtime authority. A safe change needs a history-operation change (service checks a recorded scope against the run record): not small, left for the owner/primary.
- CAND1-CANCEL-1 SKIPPED: the fix changes an accepted test_project_driver assertion; exact proposal in assertions.md.
Registered in scripts/test-layers/stages/timings.json; requirements regenerated twice identical.
