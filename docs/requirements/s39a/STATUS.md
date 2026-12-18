# S39a P1 fix round 1 — implementation complete; owner edits/native verification pending

Work ONLY in `~/Code/temp/cocolo-s39a`, `feat/s39a-learning-p1`, starting head `373300d4`.
Builder rules 0.4.0 reread first. Decision 707 overrides commit instruction: **no git writes; all changes remain uncommitted**.
Review: 040-s39a-build, NOT-READY (H1–H3, M1–M2, L1–L4). No other worktree or running service modified.

## Accepted requirements (written before the red tests)

- **S39A-1** Evaluation assignments run against the project store, consume its activated import and live corpus, and record their result there while the shared ledger still refuses moved learning.
- **S39A-2** A trial derived from a durable project assignment and outcome records its result in that project store while the shared ledger still refuses moved learning.
- **S39A-3** A comparison over the complete assigned population and a subsequent durable evidence review records its result in the project store while the shared ledger still refuses moved learning.
- **S39A-4** The owner CLI routes moved-project evaluation, trial, evidence review and comparison to the enrolled project service and fails closed on missing or invalid evidence without launching providers or paid usage.

## Decision 707 requirements and implementation

Accepted before regression tests (the original red log is retained): rollback must keep/refuse every P1 type; P1 reads only bounded indexed referenced evidence regardless of project lifetime; ordinary host results must avoid scanning the records table; reviews require exactly one checked/attested source. Cover evaluate CLI routing, distinguish refusals from outage, and correct lifetime-cap metadata. Existing assertions are immutable.

| Finding | Change and files | Red → green evidence |
|---|---|---|
| H1 | Existing operation-set pin **untouched**. Exact owner old → new in `assertions.md` (question 670). Audit found no other op/reply/contract pin needing edits. | Full `test_b2_service_outcome`: 54/55 pass; ONLY `AuthorityTests.test_operation_set_unchanged` fails for `history.learning_evaluation`. |
| H2 | `project_learning_activation.py` DERIVED_TYPES now includes assignment, trial, review, comparison and promotion alongside existing case/candidate/feedback. | `test_rollback_refuses_each_p1_record`: ten rollback attempts wrongly succeed → all refuse `migration_reconciliation_required` and keep records/moved authority, across empty and activated-import cutovers. |
| H3 | `evaluation.py::_project_evaluation_rows` follows candidate/case/assignment/trial/outcome/feedback/review/calibration/promotion references. Indexed per-key newest-first limits and request byte/kind budgets replace the lifetime corpus snapshot. Binding reads only its candidate and case. | `test_p1_calls_and_binding_ignore_outcomes_past_lifetime_cap`: capacity refusal → every P1 call plus original-result binding works with **10,001 unrelated outcomes**; actual SQL plans require indexed reads without table scans or temporary sorts. Existing request-budget refusal assertions still pass. |
| M1 | `evaluation.py`, `project_history.py`: four derived indexes cover live/import content digest, type and per-kind reference. Ordinary results search only the assignment portion of the type index. Exact optional SQL is validated on open; indexes are installed on reopen/upgrade and carried in SQLite backups. | `test_ordinary_result_binding_uses_assignment_index`: wrong plan → required `records_evaluation_digest` plan. `test_evaluation_indexes_survive_backup_and_are_rebuilt_on_reopen`: backup/rebuild/forged-index checks PASS. Existing chunk-corruption tests exposed malformed JSON during index writes → JSON validity guard → all 13 chunk-membership tests PASS. |
| M2 | `evaluation.py`: operational QA must have canonical bytes/digest, exact outcome id/digest and evidence linkage, accepted verdict, matching host pair and owner row seal. Exactly one checked source counts. `cli.py` help names both supported QA sources. | Rejected QA, bad digest, bad seal and multiple attested QA + operational row all wrongly pass old checks → refuse. Valid sealed operational QA and exactly one attested QA pass. New rejection and exactly-one tests PASS. |
| L1/L2 | New test covers `learning-evaluate-candidate` without editing existing subtests; `cli.py` preserves outage text for unavailable/timeout and returns evidence/budget refusal text otherwise. | `test_evaluate_cli_route_and_p1_refusal_text`: routing PASS; three misleading outage messages red → correct refusal wording green. |
| L3 | Existing enrolled-primary authorization convention retained, as review permits for P1. | P3 grants (d23) must revisit owner-only review/evaluation authority; no authority change made here. |
| L4 | `tests/lifetime_caps.json`: place S39a entries beside existing evaluation entries, accurately describe indexed dependency reads and assignment-only json_each scan. | `test_lifetime_cap_guard`: PASS; request buffers end on return/refusal, unrelated lifetime records are never counted. |

## Existing assertions / primary action

**No existing assertion changed or removed.** AST comparison confirms all 21 pre-existing S39a methods are unchanged; only seven tests and a fixture helper were added. B2 test file is unchanged.

`assertions.md` contains exact owner-only old → new proposals for H1 and the existing M2 success fixture. The old `test_review_requires_durable_qa_and_records_verified_project_review` expects acceptance from `{'accepted': True}` plus a fake seal and a relinked outcome; the corrected service now refuses it. It is deliberately left red. The owner proposal supplies checked/sealed QA and rebuilds the linked trial while preserving the existing assertions. Do not restore acceptance of unchecked rows to make this test pass.

The operation/reply/contract audit covers dynamic operation sets, old-release fixture, reply-shape live driver, API request/result validators, owner/host sets and learning record shapes. The prior-release reply catalogue must remain unchanged. No new record shape, table, column, reason code, provider or model name was added; four exact optional derived indexes were added.

## Verification and durability

Seven new tests: **7/7 PASS, 2.719 s**. Full S39a module: 22/23 pass, only the owner fixture above red. Full B2: 54/55 pass, only the owner op-set pin red. Final core/backup/record-copy/affected runner selections have `metadata_errors: []`; no budget failures. Every migration/backup/restore-named module and broader record enumeration/recovery modules were run; complete module list, times and limits are in `fix-round1-modules.md`, structured outcomes in `fix-round1-verification.json`, full failure traces in `fix-round1-failures/`.

`fix-round1-red.txt` records original H2/H3/M1/M2/L2 reds; `fix-round1-qa-red.txt` separately demonstrates rejected/digest/seal/exactly-one defects against the original QA check; `fix-round1-index-corruption-red.txt` records the index-corruption regression; `fix-round1-new-tests-green.txt` records all seven final greens. Metadata regenerated twice byte-identically; `root:test_generate_test_metadata`, lifetime-cap guard, repo-wide pinned Ruff and `git diff --check` PASS.

Remaining non-owner module failures show sandbox-denied sockets/processes or operational-check preflight (full traces retained); these are **not claimed green**. Decision 649 requires the primary's native socket/process rerun before review. Updated `native-rerun.sh` retains the prior complete socket/process list, adds B2 plus all fix-round migration/backup/restore/record-copy modules, and keeps live reply production separate. Apply owner-approved proposals first because the script stops on failures. No test/full run remains in flight. The primary commits and performs native verification; this builder performs no git write.

## Raw evidence removed (decision 1017)

11 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): fix-round1-affected.log, fix-round1-backup-migration.log, fix-round1-core-final.log, fix-round1-final-regressions.log, fix-round1-index-corruption-red.txt, fix-round1-metadata-final.log, fix-round1-new-tests-green.txt, fix-round1-qa-red.txt, fix-round1-record-copy-contracts.log, fix-round1-red.txt, green-verification.json. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
