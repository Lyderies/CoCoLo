# Assertions

No existing assertion was changed or removed. All 26 graduated G0 methods retain
their original assertion counts and AST fingerprints from 168a7934; see
assertion-verification.txt. No G0 assertion is questioned.

Primary review needed for an existing **socket-suite** assertion, left unchanged:

- `tests.test_core_api_round4.CoverageRound4.test_the_handler_table_equals_the_declared_methods`,
  line 694: old `self.assertEqual(EXPECTED_SCOPES["owner"], declared)` pins the
  pre-goal owner set as the entire schema → proposed: assert the union of all
  updated scope sets equals `declared`, keeping the separate equality between
  schema and handlers. Add the five goal reads to every scope, pause/resume to
  confirm/owner, create/import/approve/update/stop to owner, and propose only to
  orchestrator. The owner set alone cannot cover an orchestrator-only method.
  Authority: DESIGN-0.4.0-goal-loop.md lines 114–126 (method/scope table),
  218–224 (GL-15..18); owner create exception line 281.

This is a proposed primary-owned test update, not a local edit or a claim that
the socket suite passes. Its related CALLS/scope fixtures need new goal records
and valid params to exercise the expanded matrix. G0 already tests the new matrix.
