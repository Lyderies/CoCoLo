# cand1 assertions: proposals for the owner

No existing assertion was changed or removed in the committed code. CAND1-ALERT-1 and CAND1-QA-1 are additive (new modules
`tests/test_cand1_stop_alert.py` 3 tests, `tests/test_cand1_close_qa_scope.py` 2 tests; red on 5b8e1525, green after).

## PROPOSAL (not applied): CAND1-CANCEL-1, a confirmed cancel frees its slot at once
Origin: OWNER-DECISIONS-0.4.0.md decision 656 (cancelled run keeps its project slot up to 120 s, PUBLISHED_VIEW_SECONDS, project_driver.py).
Skipped because the fix changes an ACCEPTED assertion.

What works (built and proven, then reverted): after the dispatching command reads a `cancelled` terminal it sends the existing
`run.recorded` hint (empty value, already accepted by the driver) from `client_runtime.dispatch_codex_client`; the run retires at once
and the next submission launches (red on 5b8e1525: refused `preparation_full` for the whole hold; green with the hint; the red->green test
is below). Releasing in the driver alone is NOT possible: the dispatching command's own read failed with `dispatch_not_authorized`.

Accepted assertions that break (4 variants of one test, test_project_driver.py, 109 tests run, only these 4 failed):
`ProjectDriverTests.test_a_running_child_reports_live_status_and_stops_on_cancellation` and its Claude variants
(`ClaudePrimaryDriverTests`, `ClaudeChildDriverTests`, `ClaudePrimaryClaudeChildTests`), lines 265-278 after the cancelled dispatch ends:
- `settled = self.cli('learning-run-status', *target)` expects exit 0 with `stop_requested` True and `stop_reason == 'cancel_requested'`;
- `self.cli('learning-cancel-run', *target)['stop_reason'] == 'cancel_requested'` (a repeated cancel after the run ended);
- a repeated `dispatch` of the same handle shows the same `terminal_state` and `result`, or is refused, with exactly one execution.
Proposed new assertions (owner decides the wording): after the cancelled dispatch ends and the slot is freed, the run's status/cancel answer is
the plain 'this run was released' reply (the LRS-6 answer for a handle the service no longer holds, exit 2, `ready` False) instead of the
live view; the repeated dispatch is still refused or replays and still starts no second child (`len(self.executions()) == 1` kept).
Also a FINDING: a cancelled run's recorded result keeps its result-space bytes, so a new run beside two still-running ones can still be
refused `result_capacity_busy` after the slot is freed; the test below cancels all three runs to isolate the hold.

Red->green test (was `tests/test_cand1_cancel_release.py`, 15 s; add with the requirement `CAND1-CANCEL-1`, statement: "A cancel whose
cleanup is confirmed and that has no result to publish frees its project slot at once; a run with a result keeps the 120 s hold; a cancel
with unconfirmed cleanup keeps its slot"):

```python
"""CAND1-CANCEL-1: a confirmed cancel frees its slot at once instead of holding it for the 120 s publication hold."""
import json
import time

from tests.test_s37h2_pool_proof import WHY, PER_PROJECT, PoolHelpers
from test_framework import requirements


class ConfirmedCancelReleaseTests(PoolHelpers):
    @requirements('CAND1-CANCEL-1', why_not_scenario=WHY)
    def test_CAND1_CANCEL_1_a_confirmed_cancel_frees_its_slot_at_once(self):
        runs = self.prepare(PER_PROJECT + 1, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs]
        running, _refused = self.settle(runs, processes, PER_PROJECT + 1)
        for run, process in running:  # Every slot of the project's pool is held by a run, then each is cancelled.
            self.cancel(run)
            output, errors = process.communicate(timeout=60)
            self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
            self.assertEqual('cancelled', json.loads(output)['bridge_report']['terminal_state'])
        # The default 120 s hold is untouched. Each slot's release is the driver's next few steps, so the new submission
        # is asked again (each ask a new run: a refused one is over) for 40 s; a held slot never frees in that time.
        deadline = time.monotonic() + 40
        later, process = None, None
        while time.monotonic() < deadline:
            later = self.open_run()
            process = self.separate_dispatch(later[0], later[1], later[3])
            time.sleep(3)
            if process.poll() is None:
                break
            process.communicate(timeout=30)
        self.assertIsNone(process.poll(), 'the new submission was refused for 40 s after every run was cancelled')
        self.wait_for(lambda: len(self.children()) == PER_PROJECT + 1, seconds=40)
        self.cancel(later)
        process.communicate(timeout=60)
```

Client change that made it green (client_runtime.dispatch_codex_client, after the `effective_bounds` line, before `return result`):

```python
if result['bridge_report'].get('terminal_state') == 'cancelled' and (Path(endpoint).parent / 'run.sock').exists():
    try:
        _run_driver(contexts, endpoint, 'run.recorded', run_handle, assignment['attempt'], digest, {}, timeout=5)
    except Exception:
        pass
```

## Notes
- CAND1-ALERT-1: the `stop_failed` list and counts keep their shape; only the `attention` line is kept (saying it is trying again) while a
  retried stop is `stopping` after a failed attempt.
- CAND1-QA-1: `_orchestration_qa` now receives the scope the lifecycle call ran under (the recorded one after an update).
