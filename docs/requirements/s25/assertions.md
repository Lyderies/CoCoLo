# Existing assertions changed

No existing expected value, comparison or assertion predicate changed or was
removed in either build round.

Round 2 API argument adaptations against 8d7c6b8b (no expectation changes):

- `test_changed_undo_input_refuses`: `assertFalse(apply_undo(altered, candidate,
  base_commit=..., patch_digest=...).ok)` -> same assertion with
  `envelope=self.envelope, base=self.base` added. Expected refusal is unchanged;
  this exercises the altered undo against trusted S23/base inputs rather than
  merely refusing for missing authority.
- `test_restart_keeps_all_records_and_retry_identity`: `assertEqual(base.files,
  apply_undo(bundle['undo'], candidate, base_commit=..., patch_digest=...))` ->
  same assertion with `envelope=self.envelope, base=self.base` added. Expected
  exact bytes/modes are unchanged; the hardened API requires trusted authority.

The two other existing `apply_undo` calls assign a local result before unchanged
assertions; they gained the same trusted inputs. Shared request fixtures now
supply caller-retained execution expectations, the captured builder run record,
and the existing target's run ID/attempt. Crash/retry fixtures use their actual
target, including the later reservation. No assertion was weakened.
