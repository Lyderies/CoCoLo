# fix/m11b (base 70c06b20, decision 824): follow-ups of the M11 Opus review. Status: DONE, see commit

1. Bound test (pin): exhausted() False while a cancelled run's record is due and the 120 s hold has not passed, True after.
2. Defect fixed: a run in `cleanup_unconfirmed` (held, not busy) made exhausted() true at once on a full host, so the
   result record raced the host stop. `_Run.held_at` is set when the run enters that state; `records_due()` counts a held
   run whose result is not yet recorded (not result_admitted, or record_due) for PUBLISHED_VIEW_SECONDS from held_at.
   Red on 70c06b20 (`True is not false`), green after.
3. Harness: start_project_host waits for the started host's own serve thread to be listed.
