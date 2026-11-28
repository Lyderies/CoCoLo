"""S37-POOL-1: four, five or six children of one project run through the product path with a fake provider.

At most three children of one project run at once (0.3.3 C8). The rest are refused plainly (preparation_full), never with an empty
reply; cancelling a child stops its process and no other. Real processes: each dispatch is its own
primary process and each child is the fake provider's own process group.
"""
import json
import os
import time

from tests.test_project_driver import DriverHarness
from test_framework import requirements
from tests.test_bridge import null_filled, result

PER_PROJECT = 3


class ProjectPoolTests(DriverHarness):
    def prepare(self, count):
        runs = [self.open_run() for _ in range(count)]
        # Far longer than the test: a child ends only because it is cancelled.
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        return runs

    def children(self):
        return [i for i in self.invocations('codex') if 'exec' in i['argv']]

    def alive(self, child):
        try:
            os.killpg(child['pgid'], 0)
        except ProcessLookupError:
            return False
        return True

    def cancel(self, run):
        return self.cli('learning-cancel-run', '--orchestration-handle', run[2], '--run-handle', run[3])

    def exercise(self, count):
        runs = self.prepare(count)
        processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs]
        self.wait_for(lambda: len(self.children()) == PER_PROJECT
                      and sum(p.poll() is not None for p in processes) == count - PER_PROJECT, seconds=90)
        children = self.children()
        running = [(run, p) for run, p in zip(runs, processes) if p.poll() is None]
        refused = [(run, p) for run, p in zip(runs, processes) if p.poll() is not None]
        self.assertEqual(PER_PROJECT, len(running))
        for run, process in refused:
            output, errors = process.communicate(timeout=30)
            self.assertEqual(2, process.returncode, (output + errors).decode(errors='replace'))
            reply = json.loads(output)
            self.assertEqual('preparation_full', reply.get('reason_code'), reply)
            self.assertNotIn('dispatch_invalid_response', output.decode(errors='replace'))
        self.assertEqual(PER_PROJECT, len(children))
        self.assertTrue(all(self.alive(child) for child in children))

        # Cancelling one running child stops that child's process and no other.
        victim_run, victim_process = running[0]
        started = time.monotonic()
        self.cancel(victim_run)
        output, errors = victim_process.communicate(timeout=60)
        self.assertEqual(0, victim_process.returncode, (output + errors).decode(errors='replace'))
        self.assertEqual('cancelled', json.loads(output)['bridge_report']['terminal_state'])
        self.assertLess(time.monotonic() - started, 30)
        self.wait_for(lambda: sum(self.alive(child) for child in children) == PER_PROJECT - 1, seconds=30)
        for run, process in running[1:]:
            self.assertIsNone(process.poll(), 'a child that was not cancelled stopped')

        # The others are cancelled in turn: each ends cancelled, none with an empty reply.
        for run, process in running[1:]:
            self.cancel(run)
            output, errors = process.communicate(timeout=60)
            self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
            self.assertEqual('cancelled', json.loads(output)['bridge_report']['terminal_state'])
            self.assertNotIn('dispatch_invalid_response', (output + errors).decode(errors='replace'))
        # Cancelling a refused run, which never started a child, is answered plainly and starts nothing.
        for run, _process in refused:
            code, answer = self.attempt('learning-cancel-run', '--orchestration-handle', run[2], '--run-handle', run[3])
            self.assertEqual((2, 'control_attempt_not_found'), (code, answer['reason_code']), answer)
        self.assertEqual(PER_PROJECT, len(self.children()))
        for child in self.children():
            self.assertFalse(self.alive(child), 'a child process is left')

    @requirements('S37-POOL-1', why_not_scenario='Real dispatch processes and fake provider children check the project service boundary; no client scenario is involved.')
    def test_S37_POOL_1_four_children_of_one_project(self):
        self.exercise(4)

    @requirements('S37-POOL-1', why_not_scenario='Real dispatch processes and fake provider children check the project service boundary; no client scenario is involved.')
    def test_S37_POOL_1_five_children_of_one_project(self):
        self.exercise(5)

    @requirements('S37-POOL-1', why_not_scenario='Real dispatch processes and fake provider children check the project service boundary; no client scenario is involved.')
    def test_S37_POOL_1_six_children_of_one_project(self):
        self.exercise(6)
