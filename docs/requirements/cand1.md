# cand1: three recorded follow-up candidates (host items)

Authority: OWNER-DECISIONS-0.4.0.md decisions 656 (cancelled run keeps its slot up to 120 s), 671 (the 'could not be stopped' alert drops
during a retried stop), 664 (a close of a pre-update orchestration reads qa under the current scope); started as decision 775.

| ID | Observable contract |
| --- | --- |
| CAND1-ALERT-1 | The owner alert that a run container could not be stopped stays in the project's status attention list for as long as the stop is being retried: while the retried stop is under way (the journal says `stopping`, after an earlier failed attempt) the alert is still shown, saying it is being tried again, and it ends only when the stop is confirmed (the container is gone). The counts by state are unchanged. |
| CAND1-QA-1 | A close of an orchestration opened before an update carries the same `qa` field as a close after no update: when a run's QA pair was not accepted, the reply names the not-accepted reasons. The qa read stays authorized under the current runtime and never takes an older scope as caller input. (Verdict 2026-11-30: no defect; pinned by `tests.test_qa1_preupdate_close`.) |
