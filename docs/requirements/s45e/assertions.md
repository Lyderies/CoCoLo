# S45e product step 1: assertion changes

No existing assertion was removed or changed.

Additive changes only:
- tests/goal_support.py `FakeLauncher.finish(...)` takes `**extra` result fields (for example `outcome_record_id`). Every
  existing call passes none of them, so its result rows are byte-identical to before.
- New module tests/test_s45e_goal_links.py (S45E-LINK-1, 5 tests).

Code paths covered by the existing tests:
- `_review_evidence` with no `outcome_record_id` keeps `source = unit id` (test_orch_16_goal, test_s36e_goal_runner,
  test_s36f_goal_ledger: unchanged and green). The new `unit` key on review evidence rows is additive; goal file readers
  ignore unknown keys.
- Unit compaction now protects both `source` and `unit` ids (test_s36b_goal_records GL-19.G1 unchanged and green).

## Review round 1 (2026-12-12, control reviews/040-s45e-goal-links-run-20261212-012311; worker and verifier not-ready on test proof)
Additions only; no assertion removed or weakened.
- test_without_an_outcome_record_the_source_stays_the_unit, test_an_outcome_record_that_is_not_a_ledger_identifier_is_not_used:
  also assert row["unit"] == review (both now fail without the change); the invalid list gains "out_1\n".
- test_the_real_ledger_links_the_review_outcome_to_the_goal_evidence_copy: the copy now comes from the production copy path
  (store._copy_evidence on the stored evidence row, as the engine calls it at the milestone) and its source_record_id is
  asserted; the hand-built evidence_row copy is gone.
- New guard test_a_findings_review_with_its_outcome_record_still_gets_its_fix_unit (passes on the base too, by design).
