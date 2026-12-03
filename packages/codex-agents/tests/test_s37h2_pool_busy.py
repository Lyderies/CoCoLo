"""S37-POOL-1d: the busy writer lane. Split from test_s37h2_pool_proof to fit its time budget; tests moved verbatim."""
import json
import time
from unittest import mock

from codex_agents import client_runtime, project_driver
from test_framework import requirements

from tests.test_s37h2_pool_proof import WHY, PoolHelpers


class BusyLaneTests(PoolHelpers):
    """S37-POOL-1d: the writer lane's queue is bounded (EARLIER_SLOTS). When it is full at the step that takes a run's
    preparation, the run is asked again, never answered as a final refusal. Under load the 5th/6th submission used to
    read `history_writer_busy`, which the client reports as `dispatch_unavailable` (FLAKES.md F6)."""

    @requirements('S37-POOL-1d', why_not_scenario=WHY)
    def test_S37_POOL_1d_a_busy_writer_lane_never_turns_a_full_pool_into_dispatch_unavailable(self):
        from codex_agents.history_contracts import HistoryError
        from codex_agents.result_persistence import ResultPersistenceLane
        original, asked = ResultPersistenceLane.memory_hold, {}

        def busy(lane, operation, *arguments):
            if operation == 'take_preparation':
                # The fixed step: the lane is full the first two times each run's take is asked (once while the client's
                # own prepare is answered, once from the driver's next step).
                asked[arguments[:2]] = asked.get(arguments[:2], 0) + 1
                if asked[arguments[:2]] <= 2:
                    raise HistoryError('history_writer_busy')
            return original(lane, operation, *arguments)

        runs = self.prepare(4, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        with mock.patch.object(ResultPersistenceLane, 'memory_hold', busy):
            processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs]
            running, refused = self.settle(runs, processes, 4)
        self.assertEqual(1, len(refused))
        # At least three asks each: the two injected busy answers, then one that got through. Real lane maintenance may add
        # more legitimate busy retries, so the count is a floor, never exact.
        self.assertEqual(4, len(asked))
        self.assertTrue(all(count >= 3 for count in asked.values()), asked)
        for run, process in running:
            self.cancel(run)
            process.communicate(timeout=60)

    @requirements('S37-POOL-1d', why_not_scenario=WHY)
    def test_S37_POOL_1d_a_lane_that_stays_busy_ends_the_run_plainly_and_releases_it(self):
        from codex_agents.history_contracts import HistoryError
        from codex_agents.result_persistence import ResultPersistenceLane
        original, drivers, advance = ResultPersistenceLane.memory_hold, [], project_driver.RunDriver._advance

        def busy(lane, operation, *arguments):
            if operation == 'take_preparation':
                raise HistoryError('history_writer_busy')
            return original(lane, operation, *arguments)

        def seen(driver, run):
            if driver not in drivers:
                drivers.append(driver)
            return advance(driver, run)

        runs = self.prepare(1, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        # The run's own registered-idle bound is the deadline for asking again (no new clock).
        with mock.patch.object(project_driver, 'REGISTERED_IDLE_SECONDS', 10.0), \
                mock.patch.object(project_driver.RunDriver, '_advance', seen), \
                mock.patch.object(ResultPersistenceLane, 'memory_hold', busy):
            started = time.monotonic()
            process = self.separate_dispatch(runs[0][0], runs[0][1], runs[0][3])
            output, errors = process.communicate(timeout=60)
            reply = json.loads(output)
            self.assertEqual(2, process.returncode, (output + errors).decode(errors='replace'))
            # CI 0.8.78 N4: the diagnostic names what decides the race between the busy bound and the run's idle abandon.
            self.assertEqual('run_unavailable', reply.get('reason_code'),
                             f"reply={reply} seconds_from_dispatch_to_reply={time.monotonic() - started:.2f} "
                             f"registered_idle={project_driver.REGISTERED_IDLE_SECONDS} "
                             f"busy_retry={project_driver.busy_retry_seconds():.2f} drivers_seen={len(drivers)}")
            self.wait_for(lambda: drivers and not any(run.key[0] == runs[0][3] for d in drivers for run in d._runs.values()),
                          seconds=30)
        self.assertEqual([], self.children())

    @requirements('S37-POOL-1d', why_not_scenario=WHY)
    def test_S37_POOL_1d_the_busy_retry_ends_before_the_client_stops_waiting(self):
        from codex_agents import preparation_reasons
        self.assertIs(client_runtime.PREPARE_WAIT_SECONDS, preparation_reasons.PREPARE_WAIT_SECONDS)
        self.assertLessEqual(project_driver.busy_retry_seconds(),
                             preparation_reasons.PREPARE_WAIT_SECONDS - preparation_reasons.BUSY_RETRY_MARGIN_SECONDS)
        self.assertGreater(preparation_reasons.BUSY_RETRY_MARGIN_SECONDS, 0)

    @requirements('S37-POOL-1d', why_not_scenario=WHY)
    def test_S37_POOL_1d_a_lane_busy_for_the_whole_wait_delivers_run_unavailable_to_the_client(self):
        from codex_agents.history_contracts import HistoryError
        from codex_agents.result_persistence import ResultPersistenceLane
        original, advance, aged = ResultPersistenceLane.memory_hold, project_driver.RunDriver._advance, set()

        def busy(lane, operation, *arguments):
            if operation == 'take_preparation':
                raise HistoryError('history_writer_busy')
            return original(lane, operation, *arguments)

        def later(driver, run):
            # Simulated clock: the run was opened as long ago as the production deadline says (no sleeping).
            if run.key not in aged:
                aged.add(run.key)
                run.opened_at -= project_driver.busy_retry_seconds()
            return advance(driver, run)

        runs = self.prepare(1, [{'type': 'thread.started', 'thread_id': 'pool-child'}, {'sleep': 600},
                                {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        with mock.patch.object(project_driver.RunDriver, '_advance', later), \
                mock.patch.object(ResultPersistenceLane, 'memory_hold', busy):
            process = self.separate_dispatch(runs[0][0], runs[0][1], runs[0][3])
            output, errors = process.communicate(timeout=60)
        reply = json.loads(output)
        self.assertEqual('run_unavailable', reply.get('reason_code'), reply)
        self.assertEqual([], self.children())
