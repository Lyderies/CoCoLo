# P6 load-only test failures: root causes (owner rule: recurring issue -> stop, analyse, fix)

Worktree ~/Code/temp/cocolo-p6flakes, branch fix/p6-load-flakes, from int/p6-runahead 8f97b7c3. A detached
copy of 8f97b7c3 (~/Code/temp/cocolo-p6flakes-before) gave the "before" runs. PY=~/Code/temp/cocolo-tfvenv/bin/python,
COCOLO_SKIP_REAL_PODMAN=1 for every run (test_hold_lifecycle uses a fake podman, so no real-podman run was needed).

Load: `python3 docs/p6-integration/flake_load.py --cpu 24 --io 6 --seconds <=290` (busy-loop processes plus
fsync/rename/unlink churn in a private temp folder; hard cap 300 s; it removes its folder). Each proof batch stayed
under 5 minutes, and no more than two test processes ran at a time. The reproduction harnesses below lived in the
session scratchpad. Each one is described here in enough detail to rebuild it: a subclass of the real test that
forces the interleaving that load makes likely.

Summary: three of the four had a test defect with a confirmed mechanism (F1, F2, F3), each reproduced on the
before-copy with the exact error from the logs and green 10/10 after the fix. F4 is NOT reproduced yet, and its
cause is still open (see below). No product code changed. No assertion changed meaning. The only edits are
waits, isolation and one READY handshake (listed in "Test edits").

## F1 codex:tests.test_core_api_round6 RotationLock.test_a_refusal_row_in_flight_is_not_lost_to_another_services_rotation

- Reported: FileNotFoundError on records/audit.jsonl in a parallel run; passes alone.
- Root cause (TEST, isolation): the other service (ROTATE_CHILD, audit_max_bytes=1) waits on the records lock
  while the test's row is written. As soon as the test's `_audit_write` releases that lock, the other service
  rotates. That is its legitimate first rotation: audit.jsonl -> audit.jsonl.1, then a new audit.jsonl holds
  "one". The test then read `audit.jsonl.1` and `audit.jsonl` as two separate steps, without the lock. If the
  rotation lands between the two reads, the test sees one of two things. Either the row is in neither file (the
  .1 read came before the rename, the audit.jsonl read after it), or FileNotFoundError: read_jsonl does
  `exists()` then `read_text()`, and the rename lands between them. Load makes the test's process lose the CPU
  between the two reads. A second weakness made this worse: the 2 s probe window started when the other service
  was Popen'ed, so under load the other service's start-up (importing core_api) could use up the window.
- Reproduction: subclass the test so the parent sleeps 50 ms after reading audit.jsonl.1 (what being descheduled
  does). Before: 5/5 red ("'marker' not found in {'other'}"). Under synthetic load the unmodified module was green
  20/20: the window is narrow, and the full-run load is what hit it.
- Fix: (a) both retained files are read as one step under `_records_lock(records, audit=True)`, the lock every
  rotating service takes. (b) The other service prints READY after start-up, and the test waits up to 60 s for it
  before the 2 s window opens. This is waiting on a condition, not a longer sleep.
- Still detects the defect it exists for: with the rotation's records lock removed from core_api.py (temporary
  mutation, reverted), the fixed test fails with "the acknowledged row is in neither retained file".
- 10x evidence under load: module tests.test_core_api_round6 (25 tests) 10/10 green, and the descheduled-read
  reproduction 10/10 green (139 s together). Also green in 3 mixed runs beside test_write_merge,
  test_lost_run_settlement, test_run_provenance and test_s37_r8b (--jobs 10, 65-86 s each).

## F2 root:test_install and root:test_install_c (shutil.Error copying target/.git/objects/XX)

- Reported (module run 06:21 today, /private/tmp/ptzpledqfe/16, 17, 19.log, from the cocolo-s36f worktree): in
  `installed_base`, `shutil.copytree(base, snapshot)` fails with ENOENT on `<base>/target/.git/objects/<xx>`. Four
  first builds failed, in 3 processes, within about 30 s.
- Evidence about the cause: the missing entries are git's loose-object fan-out folders. In copytree's (APFS hash)
  order, only folders below 0x50 were missing (13 14 15 1b 1c 22 25 2b 2c 2e 40 41 46 47 48 49 4f). Folders above
  that range, in the same part of the order (83 77 84 8c 7f 8e), were copied. So something was deleting fan-out
  folders in ascending order while the copy ran. That is the loop of `git prune-packed` and gc (folders 00..ff,
  each removed once emptied). The only git process the fixture leaves running is the detached
  `git maintenance run --auto --quiet --detach` that every `git commit` starts. make_target and build_installed
  both commit with the test's GIT_ENV, which does not turn maintenance off. The installer's own git runs with
  `-c gc.auto=0 -c maintenance.auto=false`. That detached process outlives the commit and can overlap the copy.
- Not established: why auto-maintenance decided a gc was due in that window. With default settings, a fresh
  target (379 loose objects, 2 in objects/17) does not cross gc.auto in either git (Homebrew 2.53, Apple 2.54),
  and the failure did not reproduce under load: install module set 3x at --jobs 16 under 30-CPU load (126 s and
  88 s runs), plus test_install and test_install_c 4x at --jobs 6. It was the environment of that window (the
  primary's S36f checks). The fix does not depend on the trigger: it removes the race.
- Reproduction of the mechanism: build CodexRuleRemovalTests' fixture (setUp only) with `gc.auto=1` written into
  the target's repository config right after `git init`, which makes auto-maintenance decide a gc is due. Before:
  5/5 builds fail with the logged error (`shutil.Error ... target/.git/objects/68 ... No such file or directory`).
  With gc.auto=1 forced through the environment instead: 3/5 fail.
- Fix (TEST, isolation): tests/test_install.py GIT_ENV adds `GIT_CONFIG_COUNT=2`, `gc.auto=0` and
  `maintenance.auto=false`, the same two settings as the installer's own git. Command scope beats repository,
  global and system config, so no git command of the fixture starts maintenance, and no process can change the
  folder while it is copied. test_install_c and test_install_claude_upgrade use the same `git` helper.
- 10x evidence: the forced-gc reproduction after the fix: 10/10 builds green (before: 5/5 red). Module runs under
  load: see "Proof runs" below.

## F3 codex:tests.test_hold_lifecycle ContainerRunHoldTests.test_C3_a_container_that_does_not_stop_keeps_its_slot_until_a_retried_stop_proves_it_gone

- Reported (full run 1, /private/tmp/ptw68jw8pz/96.log): `[failed] = status['container_holds']['stop_failed']`
  raised ValueError: not enough values to unpack (expected 1, got 0). It passes alone. It does not use real
  podman: ContainerRunHoldTests runs over TimeoutPodman, a fake.
- Root cause (TEST, timing): the test waited until one status call showed `counts.stop_failed == 1`, then made a
  SECOND status call and read the listed entry from it. The live service retries the stop on a back-off
  (STOP_RETRY_SECONDS 1 s, doubling), and before each attempt the journal entry goes stop_failed -> stopping
  (launch_journal.stopping). A second status call that lands inside a retry attempt sees `{'stopping': 1}` and an
  empty stop_failed list. Under load both the status call and the attempt take longer, so this happens more often.
- Reproduction: subclass the test so that each fake `podman stop` takes 0.5 s, and the first status read after one
  that showed stop_failed returns only once the retried attempt has started. This is the interleaving that load
  makes likely. Before: 2/2 red with the logged ValueError. The trace shows that status read `{'stopping': 1}`
  with 0 entries listed.
- Fix (TEST): one status snapshot is both waited on and checked. The wait condition keeps the learning-status
  reply it matched on, and the reason/attention assertions read that same reply. Every assertion is unchanged.
- 10x evidence: the forced-interleaving reproduction 10/10 green under load (123 s). Module runs: see "Proof runs".
- Product observation for the primary (not changed here, needs a requirement decision): while a retry attempt
  runs, status shows the container as "1 stopping", and the owner alert "could not be stopped" is missing until
  the attempt fails again. With real podman an attempt can last the stop grace plus the kill timeout. If the
  alert must persist across retries (LEGACY-HOLD-LIFECYCLE says "reports cancel_requested and an attention
  message"), container_holds would have to keep listing an entry that is `stopping` after an earlier stop_failed.

## F4 codex:tests.test_s37_r8b_close_after_update test_R8b_13_pending_then_verified_admission (Claude class)

- Reported (full run 2, /private/tmp/pt100mcy1w/228.log; the 53rd test of a 111-test unit): admit_from_store ->
  read_result -> _read_result_file -> _recover_result_link raised history_unsafe_path at
  `self._result_file_info(left, links=(2,))`. So at admission both `.result-<id>.partial` and `.result-<id>.json`
  existed, and the partial was not the json's two-link twin. That partial was most likely a separate file with
  one link.
- Analysis: normally (traced) only the `.result-*.json` finals exist at that point. In this test the only writer of
  a `.result-*.partial` is `_write_result_file` (publish_result). It runs once, in prepare(), completes link +
  unlink before it returns, and the fixture is single-threaded: OrchestrationService starts no thread. The real
  writer threads of the earlier R8b-8a tests are checked stopped before those tests end. No fixed shared path was
  found: the directories come from TemporaryDirectory, and the fixed socket paths in test_run_provenance are never
  connected (the exchange is mocked).
- Not reproduced: 0 failures in 20 runs of the two Work classes, 6 runner runs of the whole module (--jobs 4,
  30-CPU load), 3 mixed runs beside heavy modules, and 5 whole-module runs (111 tests) with a diagnostic spy.
  The spy is docs/p6-integration/diag_r8b_all.py: on a refusal it prints the folder the descriptor really names
  (F_GETPATH) and every result or context entry with links, inode and mode.
- Open hypothesis to test next: the directory descriptor names a different folder by then (a closed-and-reused
  descriptor number). Run the module through the spy beside the next full run to capture it. No fix was made
  without a cause.

## F5 codex:tests.test_orch_16_goal GL13Handoff.test_GL13_at_205k_the_hand_off_waits_for_the_iteration_end

Merged int/p6-runahead 660eaeb0 into this branch first (fast-forward).

- Reported (/private/tmp/ptkkybjhp7/4.log): `'Fresh orchestrator session, context was 205k; nothing lost' not found
  in '!! The goal loop hit a problem (FileNotFoundError) ...'`. The fixer read it as a goal store race between the
  test thread and the runner thread.
- Goal store race? No. Every GoalStore read and write (`load`, `transaction`, `recover`) runs under
  `runner_records.locked(root)`, an flock on a descriptor of its own per call. That excludes threads of one process
  as well as processes, and nothing writes the store outside that lock. I captured the alert's traceback (spy on
  Runner.alert): the FileNotFoundError is not in the goal store. It is `Runner._goal_decisions` ->
  `os.open(self.core.dir)` on `<proj>/.orch/records`, which does not exist yet in this fixture. The fixture puts its
  GoalStore at `<tmp>/goal`, outside the records folder. In the product the goal folder is `records/goal`
  (core_api `_goal_directory`, and the S36e RunnerGoalBase fixture), so the records folder exists. The error shows
  up as an alert in every run, passing or failing, and the runner retries the step. That alert is not the failure,
  and there is no product defect.
- Root cause of the failure (TEST, timing): `Runner.start_next` calls `begin_session(...)` and only then prints the
  hand-off line (`display.on_status("Fresh orchestrator session ...")`). The fake agent logs its `start` event before
  it logs the new session's first `user` message. The test waited for `len(starts()) == 2` and then immediately read
  `self.shown` and `users()[-1]`. If the runner thread loses the CPU between those steps (load), the line is not
  printed yet, and `users()[-1]` may still be the old session's last message.
- Reproduction: unmodified test, 25 runs under the synthetic load: 6/25 red with the logged assertion. Forced
  interleaving (begin_session returns, then the runner thread sleeps 0.5 s before printing): 3/3 red with the same
  assertion.
- Fix (TEST, waits): after `starts() == 2`, wait until the fake has logged a message after its second start AND the
  hand-off line is shown. Then the unchanged checks run on the new session's first message (new helper
  `new_session_users()`: messages logged after the second start) and on `self.shown`.
- 10x evidence under load: GL13Handoff (2 tests) 10/10 and the forced-interleaving reproduction 10/10 (33 s). The
  205k test 25/25 under load (before: 6/25 red). Module runs: see the proof table.

## F6 codex:tests.test_s37h_project_pool and codex:tests.test_s37h2_pool_proof POOL-1b (5 and 6 submissions): `dispatch_unavailable` instead of `preparation_full`

- Reported: about 1 in 4 under load; also with the S37h2 product change reverted, so it predates it. Worktree
  ~/Code/temp/cocolo-poolflake (fix/pool-load-flake from 2e9a3425).
- Root cause (PRODUCT, writer-lane queue): `project_driver._start_preparation` takes the run's preparation through
  `DriverMemory.prepare` -> `ResultPersistenceLane.memory_hold('take_preparation')`. That lane queue is bounded
  (EARLIER_SLOTS = 4, shared by every memory request) and raises `HistoryError('history_writer_busy')` when full. The
  call was not guarded: from the client's `run.prepare` the error went to `_answer`, which refused the prepare with
  `{'state': 'refused', 'reason_code': 'history_writer_busy'}`; from the driver's own step it was caught by the generic
  `except Exception` and the run failed `run_failed`. The client (`dispatch_codex_client`) only reports reason
  codes in START_REASONS, and `history_writer_busy` is not one, so `DispatchError(..., known=START_REASONS)` collapses
  it to `dispatch_unavailable`. Six submissions ask at once; with a fast writer the queue drains between asks, so
  the 4th+ reach `preparation.submit` and get `preparation_full`. With a slow writer (fsync-heavy load) the later
  asks find the 4 slots full. A busy queue says nothing about the run, so it must be asked again, as the registration
  already is (`_submit_registration`, R6-15).
- Captured decision path (wrapper that logs every `DispatchError` with its stack, run under the load below, test
  `test_S37_POOL_1_six_children` + 1b five): `cli.py:3478 dispatch_codex_client` -> `client_runtime.py:2025
  raise DispatchError(prepared.get('reason_code'), known=START_REASONS)` with reason `history_writer_busy ->
  dispatch_unavailable`; test output `'preparation_full' != 'dispatch_unavailable'`, 1 red in 11 runs (4 copies
  at once, `flake_load.py --cpu 12 --io 24`). A CPU-only load (18 to 60 busy loops, about 70 runs) never produced
  it: the writer thread was not slow enough. Other CPU-load failures seen are NOT this defect: a 90 s
  `communicate` timeout for running children after the gate was released (60-CPU load only), logged but not
  analysed here.
- Fix (PRODUCT): in `_start_preparation`, a `history_writer_busy` from `DriverMemory.prepare` leaves the run in
  `recording_registration`, so the driver's next step repeats `_after_registration` -> `_begin` ->
  `_start_preparation`; the client's prepare keeps waiting (state reads `preparing`). Any other `HistoryError`
  still propagates as before, so a service that is really unavailable still answers `dispatch_unavailable`.
- Round 2 (review f6): the retry is bounded by the run's own registered-idle deadline (REGISTERED_IDLE_SECONDS from
  `opened_at`); on expiry the run ends `run_unavailable` (existing plain reason), withdrawn as `registered_idle` and
  released. Test `..._a_lane_that_stays_busy_ends_the_run_plainly_and_releases_it` (red: client hangs; green 8 s). The
  first test now asserts at least 3 asks per run, not an exact count.
- Round 3 (confirm f6): the registered-idle deadline (3,600 s) was later than the client's 600 s wait. Both now come
  from `preparation_reasons` (PREPARE_WAIT_SECONDS, BUSY_RETRY_MARGIN_SECONDS = 60); `project_driver.busy_retry_seconds()`
  is the earlier of registered-idle and wait minus margin (540 s). Tests: the relationship, and a simulated-clock
  always-busy run that must deliver `run_unavailable` (red before: no such deadline).
- New requirement S37-POOL-1d, test `BusyLaneTests.test_S37_POOL_1d_...` (test_s37h2_pool_proof.py): the lane's
  `memory_hold` raises `history_writer_busy` for the first two `take_preparation` asks of each run (once while the
  client's prepare is answered, once from the driver's step); four submissions must still end 3 running and 1
  `preparation_full`, and every run was asked 3 times. Red before the fix (the four clients end
  `dispatch_unavailable`, no third child starts, `wait_for` fails after 90 s); green after (9 s).
- Proof under load (`flake_load.py --cpu 12 --io 32 --seconds 290`, 4 copies at once, each run =
  test_s37h_project_pool (3 tests) + POOL-1b five and six): 16/16 green in two rounds; the pool modules via
  `parallel_tests.py --module codex:tests.test_s37h2_pool_proof --module codex:tests.test_s37h_project_pool`:
  `failed_units: []`, `metadata_errors: []`. test_memory_holds, _lane, _crash and test_s15_memory_matrix: 36 OK.

## Runner check (scripts/parallel_tests.py)

- Every unit gets its own TMPDIR (`<base>/<counter>`), HYPOTHESIS_STORAGE_DIRECTORY and COCOLO_E2E_REGISTRY, and its
  own session. No cross-worker file name comes from the runner.
- Tests that leave TMPDIR on purpose: tests/support.py SHORT_TMP=/private/tmp (short socket paths), and
  `outside_temporary_folders()` (DARWIN_USER_CACHE_DIR, used by test_install*, test_attest, test_setup_sh). All of
  them use mkdtemp or TemporaryDirectory names. No fixed shared name was found that a test writes or binds.
- No shared runner cause for F1-F3: each is a race inside one test process (F1, F3), or inside one test folder
  with a process the fixture itself started (F2).
- Seen during the proof runs (most likely my own harness: `timeout N` around the runner; the same record shape came
  back with exit 124 in the F5 runs, where pre-test overhead plus slowed fragments passed the limit under load): 2 runner invocations ended with `metadata_errors ['runner interrupted:
  SystemExit']` (the runner got SIGTERM about 26 s in). No test result was recorded and nothing failed. It did
  not recur in 12 later runs, including 2 runs beside the install fixture, which was running at the time. The
  sender was not identified, so those two runs are excluded from the counts.

## Test edits (waits and isolation; no assertion's meaning changed)

1. packages/codex-agents/tests/test_core_api_round6.py RotationLock: old `kept = read_jsonl(.1) + read_jsonl(audit)`
   -> new: the same two reads inside `with self.mod._records_lock(self.records, audit=True):`. Also new:
   ROTATE_CHILD prints READY after start-up, and the hook asserts `"READY" == line(60.0)` ("the other service did
   not start") before the unchanged 2 s window. The assertion "the acknowledged row is in neither retained file"
   is unchanged.
2. packages/codex-agents/tests/test_hold_lifecycle.py C3: old `wait_for(container_holds()...stop_failed == 1)` then
   `status = self.cli('learning-status')` -> new: the wait condition stores the learning-status reply it matched
   on, and `status` is that reply. The checks are unchanged: one stop_failed entry, reason cancel_requested,
   attention line, slot held, released after the retried stop.
3. tests/test_install.py GIT_ENV: adds GIT_CONFIG_COUNT/KEY/VALUE for gc.auto=0 and maintenance.auto=false.
4. packages/codex-agents/tests/test_orch_16_goal.py GL13 205k: old `first_of_new = users()[-1]` read right after
   `starts() == 2` -> new: `wait_for(new_session_users() and line in shown)`, then `first_of_new =
   new_session_users()[0]`, the first message the new session received, which is what "the resume message" names.
   The assertIn checks (G-1, One, the hand-off line), the request count, the running child and the empty questions
   are unchanged.

## Proof runs (after the fix)

All under the synthetic load above. Every runner run reported `metadata_errors: []` and `requirement_failures: []`.

| Fix | 10 consecutive runs under load | Result |
|---|---|---|
| F1 | `$PY -B -m unittest tests.test_core_api_round6` (25 tests) + the descheduled-read reproduction, 10 rounds | 10/10 + 10/10 green (139 s) |
| F2 | `parallel_tests.py --jobs 8 --module root:test_install --module root:test_install_c --module root:test_install_claude_upgrade` (31 tests, 5 units) | 10/10 `failed_units: []` (41-47 s each). Exit code 1 in all 10 only from load budget overruns: test_install 72-81 s and test_install_c 73-80 s against their budget (alone 17.7 s per run, 4 extra runs without load, exit 0) |
| F2 | forced-gc fixture reproduction (repository gc.auto=1), 10 builds | 10/10 green (before: 5/5 red) |
| F3 | `parallel_tests.py --jobs 2 --module codex:tests.test_hold_lifecycle` | 10/10 green, exit 0 (23-36 s each) |
| F3 | forced-interleaving reproduction | 10/10 green (123 s) (before: 2/2 red) |
| F4 | `diag_r8b_all` whole module (111 tests) | 5/5 green: not reproduced, no fix |
| F5 | `$PY -B -m unittest tests.test_orch_16_goal.GL13Handoff` + the forced-interleaving reproduction, 10 rounds | 10/10 + 10/10 green (33 s); the 205k test alone 25/25 (before: 6/25 red) |
| F5 | `parallel_tests.py --jobs 4 --module codex:tests.test_orch_16_goal` | 4 runs under load (12- and 24-CPU loads): all `failed_units: []`; exit 1 only from the module's 60 s budget (68-123 s under load); 6 more runs green after the load ended (37-41 s, exit 0); 4 runs killed by my own `timeout 120` while a slow, still-running fragment was in progress (exit 124, no result) |

`~/Code/temp/cocolo-lintvenv/bin/ruff check .`: all checks passed. No test module, requirement ID or registry row was
added, so no registry change was needed.

## F7: test_e2e_process_cleanup reads an empty child.pid (2026-11-29, decision 781)

Seen once in the fifth Phase 7 integration full run (int/p7-runahead 48ca3c2f): `ValueError: invalid literal for int() with base 10: ''` at
`tests/test_e2e_process_cleanup.py` flow(). Cause: a TEST FIXTURE race — the fixture service wrote `child.pid` (and its child wrote `service.pid`)
with a plain `write_text`, so the file exists before its content is written; the test waits for `exists()` and then reads it. Under full-run load the
read can land between create and write. Fix (fixture only, no assertion changed): both pid files are written to `<name>.tmp` and moved into place with
`os.replace`, so they appear only complete. Evidence: alone 5/5 before and 3/3 after; under load (6 parallel copies x 2 rounds) 12/12 green after.
