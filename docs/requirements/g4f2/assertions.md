# F2 assertion accounting — Fix round 2

GL-ID-4 requires visible owner guidance even when an initially safe writer lock
cannot be read and its reconciliation note cannot be written. The round-2 brief
explicitly corrects the old expectation that this case could stay invisible.

One existing assertion changes in
`packages/codex-agents/tests/test_golive_identity_markers.py`,
`FixRound1Tests.test_note_write_failure_still_leaves_a_visible_step_or_says_so`:

- Old: `self.assertIn('status cannot show', str(raised.exception))`.
- New: `self.assertIn('status still shows', str(raised.exception))`, plus
  `self.assertEqual(1, len(self.steps(self.status())))`.

This replaces the old invisibility expectation with the required visible step;
the error assertion and unsafe-case assertions remain. No other existing
assertion was changed or removed. Three added SkippedMarkerTests cover owner
guidance, durable bound-marker refusal and durable empty-lock refusal through
production settlement. STATUS.md records each base red and final green.

Round 1 added only the unsafe note-write-failure settlement test and changed no
existing assertion. Round 2 is this unit's first product change. All changes
remain uncommitted for the primary; no Codex builder commit was attempted.
