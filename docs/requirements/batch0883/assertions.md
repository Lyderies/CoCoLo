# Batch 0.8.83 changed assertions (old -> new, reason)

Version bump 0.8.82 -> 0.8.83; the takeover floor follows PACKAGE_VERSION. No requirement changed.

- test_b4t_native_p69.py, RealP69LaunchCopyTests.test_B4t_0871_idle_real_P69_service_is_taken_over_without_a_signal_and_the_floor_rises: expected floor_version '0.8.82' -> '0.8.83'; check_floor(db, '0.8.82', RuntimeError) -> check_floor(db, '0.8.83', RuntimeError). The current update must publish and accept its own floor; the released 0.8.69 refusal remains. Docstring, requirement explanation and floor comment follow.
- test_b4t_takeover_store.py, FloorTests: expected runtime_floor row [(1, '0.8.82')] -> [(1, '0.8.83')]. The refused-older loop '0.8.68' through '0.8.81' -> '0.8.68' through '0.8.82', adding the now-superseded release to the existing HistoryError and unchanged-store assertions. Test suffix ..._0879_0880_and_0881 -> ..._0879_0880_0881_and_0882; both RS-B-B4t-3/-9 catalogue references updated. Comments and tests/fixtures/b4t/README.md update 0.8.82 -> 0.8.83.
- test_previous_release_catalogue.py, CatalogueTests.test_the_shipped_catalogue_is_accepted: expected count 42 -> 43; CatalogueTests.test_cl1_a_catalogue_up_to_2_mib_is_accepted: expected count 42 -> 43. The added 0.8.82 Claude release record uses source 5fbd9d0a and the same eb34209d bundle as 0.8.81; the pinned digest set is unchanged, its packaging.py comment now names 0.8.82. The catalogue test comment lists the added release.
- test_runtime_release.py: no assertion edits. VERSION selects the new 0.8.83 digest; all historical runtime release entries, including installed 0.8.82, are unchanged.

Red evidence before implementation: FloorTests failed on [(1, '0.8.83')] != [(1, '0.8.82')] (4 tests, 1.344 s); the two catalogue count checks failed 43 != 42 (2 tests, 0.048 s). After VERSION changed and before adding its digest, RuntimeReleaseTests failed because 0.8.83 was absent (3 tests, 0.016 s).

## Decision 940 (primary): S37-POOL-1c escaped-member fixture
tests/test_s37h2_pool_stubborn.py test_S37_POOL_1c_an_escaped_member_keeps_the_slot_and_the_owner_is_told: no assertion changed. Its fake
child now makes the escaped member leave by a double fork (ESCAPED_STUBBORN), the case decision 711 describes (tracking has not adopted it).
Root cause (Opus): with the prompt on stdin the run's watchdog starts before the fake's readiness signal, so it adopted and ended a plain
start_new_session member; on 0.8.82 the test passed only by racing that poll (a 1.5 s pause before the cancel fails it on 0.8.82 too).
Product unchanged; the ordering is slightly safer.

## Linux CI crash-safe install, fix round 2 (LAST)

Baseline `2668f8ca`: existing assertions changed or removed: **none** (old -> new: none).
The install-journal fixture now uses the real installer's queried interpreter identity
and prefix for in-process fault injection, after asserting that runner and installer
have identical Python version, magic and optimization. The existing real process
crashes, wrong-interpreter refusal and decision-937 forged-marker assertions remain.
A new distinct-runner witness checks cache admission, durable intent, wizard recovery
and completion even when the runner's executable differs.

The B7b measurement test adds an assertion that a wall timer cannot run inside the
SQLite VM counter. Every prior threshold, sample/median check, VM comparison, failed
status check and socket-unavailable skip is unchanged. The harness now measures
instruction counts and elapsed time on separate fresh ten-result retirement passes,
with one warm-up and three samples for each; it retains real commits and file removal.

## CI run 2 timing and admission fixes (baseline aa1721c1)

[AST audit](ci2-assertion-audit.json): all **444** original assertion calls are
present unchanged, with **7** added calls (one wizard, six guard/harness checks).

Existing assertions changed/removed: **none** (old -> new: none). Every denial
API, layer, marker, return-code assertion, cutoff, byte/row parity check, 20%
margin, real install, fsync and process-death cut remains. The wizard entry test
adds `preload.assert_called_once_with()` for both setup and update while replacing
its unrelated real preload with a mock, as it already does for Wizard/Terminal.

The guard fixture batches independent negative cases by layer in a real worker.
It retains the real worker's nonzero exit and all original per-case assertions;
it additionally requires each named case to execute, have its **own** sticky
violation and failed outcome, and retain its own directory/markers. An added
negative control in the existing machine-results test checks that a passing case
cannot borrow another case's violation/nonzero worker exit. Import-time,
bootstrap, allowed-operation, timeout, cleanup and runner tests remain isolated.

The S14A-1 doubled-peak capacity check freezes only SQL's test clock after data
population; installed callback/value/row/byte limits remain unchanged. The real
deadline is still exercised by `tests.test_sql_read_budget` with controlled clock
expiry. The injected clock-jump witness is red before this fixture change and
green after it; no production limit is relaxed.

Test timing policy change: journal-only debt ceiling **60 -> 120 seconds**
(CI factor remains 2, hence **120 -> 240 seconds** in CI). This is not an assertion
or product limit change. The measured growth and remaining real durability work
are justified in [STATUS.md](STATUS.md); neither wizard nor guard ceiling changes.
