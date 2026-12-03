# P8 owner-approved edits (branch int/p8-owner-edits, base int/p7-runahead b7deafd9)

Authority: owner decision 670 (2026-12-03): requirement-driven test changes need no permission; "ok" to 651.
Runtime digest/VERSION bump is a primary batch step (decision 555): test_runtime_release fails until the primary bumps.

| # | Item | State |
|---|------|-------|
| 1 | 651 S35 round 1+2 brought over (cherry-pick c30ac24c + uncommitted round 2 from cocolo-s35) and both patches applied; assertions in docs/requirements/s35/assertions.md | DONE, test_s35_health_spiral 47/47 |
| 2 | C4 test_bridge (usage_exhausted), s38/assertions.md | DONE test_bridge 9 units green |
| 3 | C6 core fixed unavailable answers; assertions.md in this folder | DONE core_api terminal/round4/5/6 green |
| 4 | S39a/S39c op-set pin | DONE test_b2_service_outcome green |
| 5 | CR-1 readers bound to boot | DONE 3 new tests red->green, 19 related modules green |
| 6 | cand1 CAND1-CANCEL-1 | DONE new test red->green, test_project_driver 4 variants edited, S37h2 modules green |
| 7 | result_capacity_busy wording | DONE proof test + 2 new wording tests red->green; refusal_steps, reply_shape_compatibility, result_lifetime(_b) green |
