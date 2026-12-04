# Assertion changes

No existing assertion is changed, removed or weakened. Proposed additions: the PG-2 CI wiring test
in `tests/test_ci_stages.py` and the PG-1/3/4/5 integration tests in `tests/test_publish_gate.py`.

Review fixes (040-0885fast H1, H2, H3, M1): still no existing assertion changed, removed or weakened.
Added tests: `PublishGateReviewTests` (PG-6..PG-9) in `tests/test_publish_gate.py`. The existing PG-2
assertion `python scripts/check_identifiers.py --range "$base..$head"` still holds (the command now also
passes `--ref "$REF_NAME" $require`). Policy schema: `forbidden_added_lines` is now a required key.

Decision 1034 (design A) round, for the primary to check against the original. Only assertions that encode the
deleted `AO_IDENTIFIER_DENYLIST` secret (decision 1023, superseded) changed; every other assertion is intact.

- `test_pg6_ci_never_runs_candidate_code_with_the_secret`:
  - old `assertRegex(job, trap 'rm -f "$RUNNER_TEMP/identifier-denylist.txt"' EXIT)` -> removed: no secret file
    exists to delete; replaced by PG-10 `assertNotIn('DENYLIST', job)` and the empty-RUNNER_TEMP check (kept).
  - old `assertEqual(1, whole.count('secrets.AO_IDENTIFIER_DENYLIST'))` -> `assertEqual(0, ...)`.
  - old `assertIn('denylisted-term', result.stderr)` -> `assertNotIn(...)`: CI scans general patterns only.
    The marker (candidate scanner never runs) and the narrowed-policy `raw-evidence` assertions are unchanged.
- `test_pg7_missing_secret_fails_in_repo_and_forks_say_general_only`, empty-secret loop:
  - old `assertEqual(2, returncode)`, `assertIn('AO_IDENTIFIER_DENYLIST', stderr)`, `assertIn('missing or empty',
    stderr)` -> `assertEqual(1, returncode)` (the raw-evidence finding), `assertIn('general patterns only', stdout)`,
    `assertIn('raw-evidence', stderr)`. The marker assertion, the fork assertions and the `--require-denylist`
    empty-list refusal are unchanged. Private-term enforcement moved to PG-16 (local protected gate).
- Helper `PublishGateTests.hook` now installs the protected gate (temporary HOME) before running the tracked
  hook; no assertion in the PG-3/PG-8 hook tests changed.
- Policy schema: optional `known_case_variant_exceptions` list; matching is case-insensitive (description updated).
- PG-17: `PublishGateTests.hook` takes an optional remote argument pair (default unchanged `origin unused`); no
  existing assertion changed. `test_pg3_new_refs_scan_history_...` still passes: with no readable remote the new ref
  is refused (fail closed) rather than scanning all history.
