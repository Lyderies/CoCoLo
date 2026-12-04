# Assertion changes

No existing assertion is changed, removed or weakened. Proposed additions: the PG-2 CI wiring test
in `tests/test_ci_stages.py` and the PG-1/3/4/5 integration tests in `tests/test_publish_gate.py`.

Review fixes (040-0885fast H1, H2, H3, M1): still no existing assertion changed, removed or weakened.
Added tests: `PublishGateReviewTests` (PG-6..PG-9) in `tests/test_publish_gate.py`. The existing PG-2
assertion `python scripts/check_identifiers.py --range "$base..$head"` still holds (the command now also
passes `--ref "$REF_NAME" $require`). Policy schema: `forbidden_added_lines` is now a required key.
