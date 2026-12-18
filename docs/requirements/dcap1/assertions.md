# D-CAP-1: assertion changes

None so far: no existing assertion was edited or removed.

Round 2 (DCAP1-5..10): none. No existing assertion was edited or removed; the round-1 tests are unchanged (the new
client cause is a separate `client_failure` key, so DCAP1-2's exact `run_failure` check stands).

Round 3 (DCAP1-11..15): no assertion edited or removed. One fixture change: `settling_driver` (test_dcap1_dispatch)
gives its fake run a `key` and its fake owner the dispatch service (`_dispatch`, job ended by default) and the pool's
`holds` (worker held by default), because the settlement step now reads both (DCAP1-12, DCAP1-13). With those
defaults every round-2 test that uses it takes the same path as before and keeps every assertion unchanged.
