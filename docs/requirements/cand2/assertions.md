# Assertion preservation and owner proposal

No accepted assertion is changed or removed.

Applied assertion update in tests.test_s39a_project_evaluation.ProjectEvaluationTests.test_review_requires_exactly_one_checked_source: old `self.assertTrue(self.call('review', subject_digests=[content_digest(outcome)])['stored'])` -> new `HistoryError('history_conflict')` and no evidence_review write, after deleting one of two attestations while retaining both linked QA evidence records. Status: applied, decision 776: S39a's own never-owner-accepted run-ahead test. Reason: decision 709 and the shared ledger's commit_evidence_review rule require exactly one linked QA record, then require that record's attestation. Counting only attested records admits ambiguous evidence.


Fix round 1 (decision 777): no assertion changes or removals. The original CAND2-1 stopped-service test retains all assertions; only its journal fixture changes from `{}` to a real waiting entry bound to the requested handle, host class and orchestration. New regression and positive QA tests are additive. The decision-776 update above predates this round and is unchanged.
