# fix/m11-race (base 4814d198): intermittent M11 recording failure. Status: FIXED (two causes: one product defect, one harness race)

## Cause (proven)
- The cancelled dispatch sends the CAND1-CANCEL-1 hint `run.recorded` with an empty value
  (client_runtime.py:2193, dispatch_codex_client). The driver's `_recorded` sets `result_admitted`, so the cancelled run
  skips its PUBLISHED_VIEW_SECONDS hold and retires at once (project_driver.py `releasing` -> `retiring` -> `released`).
- With both dispatch slots used and nothing busy, `RunDriver.exhausted()` is true. The serve loop checks it each second
  and stops the host (project_service.py:346).
- The test (and a real primary) then records the cancelled run's result. `learning-record-host-result` never starts a
  host, so:
  - with the hint already gone it fails with `dispatch_unavailable` (read_runtime_hint, client_runtime.py:180,
    via RuntimeResultError, cli.py:4991). This is the local failure.
  - when the host stops mid-reply it fails with `history_invalid_response`. This is the CI failure (run 47064779940).
- This breaks M11-2: "result recording [...] still work[s]; cancelling and recording that child then drains the host."
- Deterministic repro: let the host thread join(5) before recording the cancelled run. The original M11 test then fails
  every time with exactly the local reply (dispatch_unavailable, terminal=cancelled, result_bytes=419, no
  history_invalid_response raise site).

## Why project_driver.py is touched although a harness race was also found
- There are TWO independent causes. The product cause above is the one behind BOTH observed failures (CI
  history_invalid_response, local dispatch_unavailable/terminal=cancelled): with the base project_driver.py the
  recording of a cancelled run on an exhausted host finds no service. Re-proved 2026-12-03 on this branch: base
  project_driver.py + the M11-2 test without its alive check -> the record fails with `dispatch_unavailable`. That is a
  real-primary defect (recording never starts a host, so the cancelled child's result could not be recorded; M11-2), not
  a test artifact, so the product change stays.
- The harness race (below) was found afterwards, in a loaded 10x run WITH the product fix (9/10; the one failure was
  `IndexError` at `host = self.hosts[-1]`, test_host_slots_2.py:141). It is not a recording defect.

## Harness race (test_host_slots.py)
- `ProjectServiceHost.__init__` publishes the runtime hint (service_host.py:451, `self._publish()`) before it returns;
  the harness's `Recorded` subclass appends the host only after `super().__init__()` returns, and
  `start_project_host` returned as soon as the hint file existed. Under load a test read `self.hosts[-1]` from an
  empty list.
- Fix: HostSlotHarness.start_project_host also waits until the host is listed.
- Deterministic proof: test_host_slots_2 `HostSlotHarnessListingTests.test_the_harness_lists_the_started_host_before_a_test_reads_it`
  holds the constructor 1 s after `_publish`. Base harness: FAIL (`1 != 0 : start_project_host returned before the
  host was listed`); fixed harness: OK.

## Fix (project_driver.py)
- An empty-value `run.recorded` (the cancel hint) marks the run `record_due`. A real record's hint (with
  host_outcome_digest) clears it.
- When such a run retires, its key goes into `_record_due` (host class, inputs digest, released_at +
  PUBLISHED_VIEW_SECONDS).
- `exhausted()` is false while `records_due()` > 0. The real record's hint clears the entry even after the run left
  `_runs`, and its reply is unchanged.
- Result: an exhausted host serves the cancelled run's recording, then stops promptly. If nobody records, it stops
  after at most the 120 s hold.
- CAND1-CANCEL-1 is unchanged: the slot is still freed at once. Only the exhausted host's stop waits.
- The map holds one entry per dispatched run, so a host's lifetime DISPATCH_SLOTS bounds it. No new count check is
  added, and the lifetime-cap registry is unchanged.

## Tests
- New: test_host_slots_2 `test_M11_2_an_exhausted_host_waits_for_the_cancelled_runs_result_to_be_recorded` (M11-2).
  It was red on 4814d198 ("the exhausted host stopped before the cancelled run was recorded") and is green after the fix.
- Fixture only: test_run_driver_retries `driver()` sets `_record_due = {}` (see assertions.md).

## Verification (2026-12-03)
- M11-2 test red on base project_driver.py ("the exhausted host stopped before the cancelled run was recorded"),
  green with the fix. Harness test red/green as above.
- M11 test 10x under two `yes` CPU loads (started and killed by PID): 10/10 pass, 14-19 s each.
- tests.test_host_slots_2 tests.test_host_slots tests.test_run_driver_retries: 43 tests OK (2 skipped), 96 s.
  parallel_tests --module codex:tests.test_host_slots_2: metadata_errors []. ruff check: clean.
  test-requirements.json regenerated twice, byte-identical.

## Follow-up for the primary (not fixed here)
- The same window exists if a cancelled run's cleanup is unconfirmed (`cleanup_unconfirmed`, a stuck slot) on an
  exhausted host. The host stops at once and the record can race it. That path was not observed in either failure.
