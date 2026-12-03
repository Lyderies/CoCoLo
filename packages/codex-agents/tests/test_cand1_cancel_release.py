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
