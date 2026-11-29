# S40 M6 CoCoLo standard: C1 spec + C2 schemas (status)

- Branch feat/s40-cocolo-standard from S39c 70038dec, worktree cocolo-s40. Author: Claude Opus 5.5 high.
- DONE C1: docs/standard/COCOLO-STANDARD-0.1.md (scope = owner decision 345: run states, result envelope,
  core API incl. schema.get, host contract; STD-1..STD-24).
- DONE C2: docs/standard/schemas/{run-states,result-envelope,core-api,host-control}.schema.json, built by
  scripts/cocolo_standard.py from the shipped runtime (`--check` / `--write`); never hand-edited. The shipped
  native schemas folder is untouched (validation.py pins its exact file set).
- Tests: packages/codex-agents/tests/test_s40_standard.py (component/integration, ~1.7 s). Red first:
  docs/requirements/s40/red.txt (1 fail, 23 errors: schemas and spec missing); green after the spec and schemas.
- Requirements: tests/requirements/s40.json (STD-1..24). Linked here: STD-1, 2, 4, 7, 9, 12, 13, 14, 17, 18, 21,
  22, 23, 24. Unchecked until C3: STD-3, 5, 6, 8, 10, 11, 15, 16, 19, 20.
- NEXT C3 (Codex): build from docs/standard/CONFORMANCE-PLAN.md; register under L20.1.
- No existing assertion changed.
