# 0.8.92 builder status

Review 2 closed D1–D3. Each eligible alternative uses its provider's resolved client version. Both verifier paths require the route's availability audit, including the `not_checked` audit used without a snapshot. Verifier substitutions keep the original effort and provider and must meet the cell's floor.

The acceptance corrections are based on `92674f620`. The simulated bridge dispatch accepts GPT-6.3-Astra with a reviewed 0.177.1 fixture and refuses an unknown client before claiming or launching. Ordinary learning routes and legacy host-result route reconstruction skip an incompatible candidate and record the reason. The canary command reports the refusal and returns status 2. `version_tuple(None)` now returns `None` explicitly. The 0.8.92 changelog documents the GPT-6-Astra fallback for both old and unknown clients. The runtime digest for the uninstalled 0.8.92 release was updated in place.

## Regression evidence

`RED-on-0891.txt` records seven modules and 227 tests against 0.8.91 product code at `21b4a5c26`. Across 11 test methods, unittest reported 22 failures, including 19 failed subtests, and one subtest error. The error was `KeyError: 'client_version'` in the 0.177.1 cached-provider snapshot assertion. The failures covered eligibility, fallback selection and refusal, verifier floor and independence, the retry ladder, registered routes, the bridge and learning candidate application.

The new learning-route and version assertions also reproduced the two rejected ordinary routes and the `version_tuple(None)` error against `92674f620`.

## Verification

The acceptance worktree passed 188 focused Codex tests, covering routing, the bridge, learning candidates and canaries, client diagnostics, package validation and version records. The review-state tests required a short temporary path in the builder sandbox. All eight root metadata tests passed and the regenerated test catalogue matches byte for byte. Ruff, the identifier scan and `git diff --check` pass.

The earlier native logs report OK for 1,893 tests across 74 selected Codex modules, 1,897 tests across 74 selected Codex modules after the first review fixes, and 159 tests in the root suite. Their headers identify earlier revisions. The primary's native rerun on the committed acceptance corrections is pending.
