# D1745C / D1747 / D1748 STATUS: integration group C (CI run 3 shard time and load-sensitive waits)

## Integration shard time (job timeout 30 -> 45 min)

Derivation per run 3 shard: finished units = the first `done` units of the shard's queue (scripts/parallel_tests.py shard + campaigns_first,
recorded seconds from scripts/test-timings.json); remaining recorded seconds = the rest (running units included); observed CI ratio =
(elapsed x 2 lanes) / recorded seconds of the finished units; projected finish = elapsed + remaining x ratio / 2 lanes. Lanes: ci.yml passes
`--jobs (cores+1)/2` = 2 on a 4-core runner. Where several shards have the same unit count the worst candidate is shown.

| log (units) | done at elapsed | remaining recorded s | CI ratio | projected finish |
|---|---|---|---|---|
| int1 (147) | 120 at 1621 s | 33 | 1.81 | 1651 s (27.5 min) |
| 8724 (151, green) | 133 at 1501 s | 16 | 1.66 | 1514 s (25 min) |
| 8869 (151) | 85 at 1681 s | 270 | 2.16 | 1973 s (33 min) |
| 8894 (151) | 139 at 1621 s | 8 | 1.79 | 1628 s (27 min) |
| 8968 (151) | 68 at 1681 s | 484 | 2.51 | 2289 s (38.2 min) |
| 9175 (149) | 97 at 1681 s | 159 | 2.02 | 1841 s (30.7 min) |

Slowest shard (8968): 38.2 min plus about 2 min runner setup before the first progress line = about 40 min. Conservative bound: its remaining
484 recorded s at the policy's upper factor 3.0 = 1681 + 484 x 3 / 2 = 2407 s = 40.1 min, about 42 min with setup. 45 min fits with 3-5 min of
margin, which is thin: the shard is dominated by a few units at 5-9x recorded (write_merge_sweeps#1 212 s vs 22.8 s). If CI run 4 shows a shard
past 42 min, the honest fix is timeout 60 (no job or matrix change), not more lanes.

## Replay driver module deadline (D1748)
Only the waits' deadline (WORK_END, read by remaining()/wait_for) is 50 s x ci_factor on CI. MODULE_END (50 s) and the thread-completion rule
(join_seconds: MODULE_END + 10 s; on CI a module whose waits ran longer still gives each thread 10 s from the stop signal) keep the original
condition locally exactly. Scaling the readiness wait alone is impossible: wait_for is capped by remaining(), and the same remaining() bounds the
module's other waits, so a scaled readiness wait with an unscaled remaining() fails at the first call after 50 s.

No accepted assertion's meaning changed.
