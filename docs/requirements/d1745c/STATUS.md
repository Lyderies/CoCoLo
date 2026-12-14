# D1745C / D1747 / D1748 STATUS: integration group C (CI run 3 shard time and load-sensitive waits)

## Integration shard time (job timeout 30 -> 60 min)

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

Slowest shard (8968): 1681 + 484 x 2.51 / 2 = 2289 s = 38.2 min, about 40 min with about 2 min runner setup. Sensitivity of the remaining
484 recorded s (2 balanced lanes, 2 min setup): 3x = 42 min, 4x = 46 min, 6x = 54 min; only about 7.4x passes 60 min, and lane imbalance
lowers that. The 3.0 in `ci_factor` bounds the scaling of waits; it is not a limit on how slow a shard can run (write_merge_sweeps#1 ran 212 s vs
22.8 s recorded, 9x). 45 min would fail at about 4x, so the timeout is 60 (a hung shard is cancelled 15 min later; no job, matrix or check name
changes). If CI run 4 shows a shard past 50 min, look at the slow units, not at the lanes.

## Replay driver module deadline (D1751)
tests/test_publication_replay_driver.py is exactly the df3f65ac9 version: its 50 s work deadline and 60 s completion condition are unchanged.
CI run 3 failed StoppedInstanceOrderTests there with 'service did not become ready' at 50.17 s of a 50 s deadline; CI run 4 decides whether that is
load or real slowness (the module recorded 36 s; a local run on a loaded machine took 47-50 s). No scaling was kept.

No accepted assertion's meaning changed.
