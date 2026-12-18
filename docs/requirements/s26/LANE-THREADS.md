# Go-live test fix: test_account_lane_restart leaves signature worker threads alive (D1297; test-only, production unchanged)
Found 2026-12-08 by the primary: in one unittest process, tests.test_account_lane_restart followed by tests.test_account_settlement_driver
fails 9 tests (go-live e08af2266): service_harness.stop_services asserts no 'signature-fixed-worker' thread is alive, and
SignatureLaneRestartTests deliberately ABANDONS stuck pools ("as the collector abandons it", setUp comment) whose daemon worker threads
then outlive the test. In production the collector process ends and takes them with it; in a test process they persist. Both pieces
predate go-live (c7921ab17, 4292385ca); every combined unit run that orders lane_restart first shows ~60 such failures.
L1: red first: a test (new module tests/test_lane_restart_threads.py or inside test_account_lane_restart) that runs
   SignatureLaneRestartTests' cases through a unittest suite in-process and then asserts no 'signature-fixed-worker' thread they started
   is alive (bounded wait); show it FAIL now.
L2: fix TEST-ONLY: each abandoned pool is ended at the test's cleanup (stop events, release any gate or blocked handle the test holds,
   bounded join) so its worker threads exit; the abandonment behaviour the tests prove stays exactly as asserted. Do NOT change
   service_harness's assertion and do NOT change production code. If a worker cannot be ended without a production change, stop and
   report exactly why (which call it is blocked in) instead of changing production.
L3: green: L1 passes; tests.test_account_lane_restart passes alone; the pair "tests.test_account_lane_restart tests.test_account_settlement_driver"
   passes in one process (the builder's sandbox may need a native run for the socket/process parts: list them by name).
Register the new test (layers, stages, timings, requirements); regenerate the catalogue twice byte-identical; metadata checks. 20-call limit.

## Round 2 (D1300, primary's native per-class bisect)
Native result of round 1: SignatureLaneRestartTests, ObservationLaneRestartTests and LaneRestartDecisionTests each followed by
tests.test_account_settlement_driver: OK, no leftover thread. BillingLaneRestartTests followed by it: 9 failures, 'signature-fixed-worker'
threads alive (its setUp bootstraps claims and observations with real signature workers and its cleanup ABANDONS the services,
self.abandon). (Round 1's "no leftover thread" pair result on the old long folder name was void: the long TMPDIR made every driver test
fail at setUp before the thread check; the folder was renamed.)
L4: apply the same test-only release-and-join to BillingLaneRestartTests (and any other place in this module that abandons a pool):
every signature worker thread the class started exits at its cleanup, after the test body's assertions; the abandonment it proves stays
as asserted. Extend tests/test_lane_restart_threads.py with the billing class (red first). Production and service_harness unchanged.
Prefer one shared helper in the module over a second copy of the proxy. 20-call limit.

## Round 3 (D1302, primary native one-process run of round 2: 55 tests, 9 failures)
Round 2 stopped the signature workers; the same 9 settlement-driver tests now fail on 'account-observation' threads left by
BillingLaneRestartTests (its observations lane). Close the CLASS, not one more name:
L5: every thread whose name is in service_harness's worker set ('account-observation', 'signature-fixed-worker',
   'codex-agents-collector', 'account-ingress') that ANY test in tests/test_account_lane_restart.py starts must exit at that test's
   cleanup (after its assertions): one shared module helper that releases and joins every such worker the test started, whatever lane
   or pool started it (signature pool, observation jobs, billing jobs, collector, ingress). Test-only; production and service_harness
   unchanged.
L6: tests/test_lane_restart_threads.py checks ALL FOUR names (not only signature-fixed-worker) for EVERY class in the module (derive the
   class list from the module, no hand list), each red first where it leaks.
20-call limit. The primary's native acceptance: tests.test_lane_restart_threads tests.test_account_lane_restart
tests.test_account_settlement_driver in one process: no failure, no leftover worker thread.

## Round 4 (D1303; primary native results of round 3 03a56a240)
One process (tests.test_lane_restart_threads tests.test_account_lane_restart tests.test_account_settlement_driver): 58 tests, the 9
settlement-driver tests now PASS and no worker thread is left over; but round 3 broke one test, deterministically:
tests.test_account_lane_restart.ObservationLaneRestartTests.test_M4_an_observation_in_flight_is_not_proven_gone FAILS alone on this
branch (2/2, 8.9 s: `self.assertTrue(self.obs.doCleanups())` False, line 858) and PASSES alone on the go-live branch (2/2, ~1 s). The
thread test's ObservationLaneRestartTests case fails for the same reason.
L7: find which of the observation fixture's own cleanups now fails (surface the fixture's cleanup errors in the test output while
   diagnosing; do not commit noise) and fix the ORDER or the release so the fixture's cleanups succeed again while every worker still
   exits: M4 in-flight passes alone and in the module, and the thread test passes for every class. Do not weaken the doCleanups
   assertion or any M4 assertion. Test-only. 15-call limit.
