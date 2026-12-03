# CI run 3
- test_s37h2_pool_busy: setup value REGISTERED_IDLE_SECONDS patched 1.0 -> 10.0 (the busy-retry bound follows it); expectation unchanged ('run_unavailable'). Reason: on slow runners the 1 s idle expiry fired first (run_abandoned, 1.96 s).
- test_lane_health test_H1a_5: `reader.join(2)` -> the reader sets an Event, the test waits up to 60 s for it, then joins; assertions unchanged.
- ci.yml (3 steps): the /usr/local/cocolo-python copy is chowned to root, go-w, and /usr/local is checked root-owned and not group/other-writable (old builds' installers refused runner-owned, writable components). Budgets untouched (T-FAST).
