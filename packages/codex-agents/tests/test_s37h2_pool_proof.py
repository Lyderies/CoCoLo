"""S37-POOL-1a..1c: closing the proof gaps of the per-project pool test (reviews/040-s37a/RESULT-pool1-review.md).

Real dispatch processes and fake provider children, as in test_s37h_project_pool. Each child is its own process group; the
group a run owns is read from the project's launch journal (the child pid the service recorded for that run), never guessed.
"""
import json
import os

from tests.test_project_driver import DriverHarness
from test_framework import requirements
from tests.test_bridge import null_filled, result

PER_PROJECT = 3
WHY = 'Real dispatch processes and fake provider children check the project service boundary; no client scenario is involved.'


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


class PoolHelpers(DriverHarness):
    def prepare(self, count, frames):
        runs = [self.open_run() for _ in range(count)]
        self.frames('codex', frames)
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        return runs

    def children(self):
        return [i for i in self.invocations('codex') if 'exec' in i['argv']]

    def alive(self, pgid):
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        return True

    def cancel(self, run):
        return self.cli('learning-cancel-run', '--orchestration-handle', run[2], '--run-handle', run[3])

    def recorded_groups(self):
        """{run_handle: child pid} from the project's launch journal: the group the service itself recorded for each run."""
        found = {}
        for path in (self.state.root / 'projects').glob('*/launches/*.json'):
            try:
                entry = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            child = entry.get('child') if isinstance(entry, dict) else None
            if isinstance(child, dict) and isinstance(child.get('pid'), int):
                found[entry.get('run_handle')] = child['pid']
        return found

    def settle(self, runs, processes, count):
        """Wait until PER_PROJECT children run and every other dispatch ended; returns (running, refused)."""
        self.wait_for(lambda: len(self.children()) == PER_PROJECT
                      and sum(p.poll() is not None for p in processes) == count - PER_PROJECT, seconds=90)
        running = [(run, p) for run, p in zip(runs, processes) if p.poll() is None]
        refused = [(run, p) for run, p in zip(runs, processes) if p.poll() is not None]
        self.assertEqual(PER_PROJECT, len(running))
        for _run, process in refused:
            output, errors = process.communicate(timeout=30)
            self.assertEqual(2, process.returncode, (output + errors).decode(errors='replace'))
            reply = json.loads(output)
            self.assertEqual('preparation_full', reply.get('reason_code'), (reply, errors.decode(errors='replace')[-1500:]))
            self.assertNotIn('dispatch_invalid_response', output.decode(errors='replace'))
        return running, refused


class PoolProofTests(PoolHelpers):
    @requirements('S37-POOL-1a', why_not_scenario=WHY)
    def test_S37_POOL_1a_a_cancel_ends_that_runs_group_and_no_other(self):
        runs = self.prepare(4, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs]
        running, _refused = self.settle(runs, processes, 4)
        self.wait_for(lambda: len(self.recorded_groups()) == PER_PROJECT, seconds=30)
        groups = self.recorded_groups()
        launched = {child['pgid'] for child in self.children()}
        self.assertEqual(launched, set(groups.values()), 'the journal records the groups the children really run in')
        for run, _process in running:
            self.assertIn(run[3], groups)
        victim_run, victim_process = running[0]
        victim = groups[victim_run[3]]
        others = [groups[run[3]] for run, _p in running[1:]]
        self.cancel(victim_run)
        output, errors = victim_process.communicate(timeout=60)
        self.assertEqual(0, victim_process.returncode, (output + errors).decode(errors='replace'))
        self.wait_for(lambda: not self.alive(victim), seconds=30)
        # Right after the cancel: the group that ended is the victim's recorded one, and every other provider group lives.
        self.assertEqual([True, True], [self.alive(group) for group in others])
        for _run, process in running[1:]:
            self.assertIsNone(process.poll())
        for run, process in running[1:]:
            self.cancel(run)
            process.communicate(timeout=60)
        self.wait_for(lambda: not any(self.alive(group) for group in groups.values()), seconds=30)

    def complete(self, count):
        gate = self.tools / 'release-children'
        runs = self.prepare(count, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'wait_for': str(gate)},
                                    {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs]
        running, _refused = self.settle(runs, processes, count)
        gate.write_text('go')
        for _run, process in running:
            output, errors = process.communicate(timeout=90)
            text = (output + errors).decode(errors='replace')
            self.assertEqual(0, process.returncode, text)
            self.assertEqual('result', json.loads(output)['bridge_report']['outcome'], text)
            self.assertNotIn('dispatch_invalid_response', text)
        self.assertEqual(PER_PROJECT, len(self.children()))

    @requirements('S37-POOL-1b', why_not_scenario=WHY)
    def test_S37_POOL_1b_four_submissions_three_complete(self):
        self.complete(4)

    @requirements('S37-POOL-1b', why_not_scenario=WHY)
    def test_S37_POOL_1b_five_submissions_three_complete(self):
        self.complete(5)

    @requirements('S37-POOL-1b', why_not_scenario=WHY)
    def test_S37_POOL_1b_six_submissions_three_complete(self):
        self.complete(6)
