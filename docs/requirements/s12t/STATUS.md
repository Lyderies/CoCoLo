# s12t: D1657 test_s12_account_lanes setUp errors (test-only)

Symptom: 5 setUp errors in tests.test_s12_account_lanes, reported only when run with tests.test_account_lane_restart.
Verbatim: `AttributeError: 'BillingLaneRestartTests' object has no attribute 'workers'` (x3) and
`AttributeError: 'SignatureLaneRestartTests' object has no attribute 'workers'` (x2). Ran 52 tests, errors=5.

Cause (two layers; not a leaked thread or hook, and it also failed alone at 26af149f8, 20 tests, errors=5):
1. RestartTestCase installs worker custody (`self.workers`) in `_callSetUp`, which only `run()` calls. test_s12_account_lanes
   builds those cases by hand and called `case.setUp()` directly, so `workers` never existed.
2. Behind that, S12CollectorLoopTests.run_loop passes its already-open fixture ledger (which holds collector.lock) into the
   real collector_host.main. Since 0.8.102 (8669ad00e) collector_startup refuses with "collector writer is busy".
   4 collector-loop tests failed with that once layer 1 was fixed.

Fix (test code only, no assertion changed): in test_s12_account_lanes.py the two hand-built fixtures use `case._callSetUp()`;
run_loop patches `collector_host.collector_startup` with a context manager yielding a /dev/null descriptor (the fixture
already owns the writer lock). Cleanups still run through `case.doCleanups()`.

Evidence: red 52 tests errors=5 (pair), 20 tests errors=5 (alone). Green after: pair 52 tests OK (57 s, 2 lanes);
RT_LANES=1 single process with test_lifetime_cap_guard and test_golive_activation 73 tests OK (75 s);
root test_generate_test_metadata 8 tests OK (10 s); ruff check . passes.

## Round 2 (review hold: no test checked the product collector_startup refusals directly)
Added packages/codex-agents/tests/test_collector_startup_guard.py (7 tests, S12T-STARTUP-1, registered in tests/requirements/s12t.json,
test-layers/stages/timings, regenerated scripts/test-requirements.json twice byte-identical). Nothing patched: real LearningState,
real LearningLedger (owns the writer), real flock descriptors, real endpoint file, authorize_collector_runtime for the success path.
Regression proof (product guard broken locally, one break at a time, reverted, not committed): writer check disabled -> the writer-busy
test FAILS; in-progress raise removed -> in-progress test FAILS; endpoint raise removed -> endpoint test FAILS; released raise removed ->
released test FAILS; inherited<3 check disabled -> invalid-lock test ERRORS; final os.close removed -> 3 tests (free state, inherited held,
writer busy) fail/error. Green: module 7 tests OK; with test_s12_account_lanes, test_account_lane_restart, test_lifetime_cap_guard,
test_golive_activation 80 tests OK (50 s, 5 lanes); root test_generate_test_metadata 8 tests OK (10 s); ruff check . passes.
