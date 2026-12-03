# Red → green evidence (round 1)

Tests were added before the corresponding implementation.

- Initial `tests.test_prompt_stdin`: 5 tests, 0.183 s; **3 failures, 1 error**.
  Both provider launch tests found `OWNER_927_UNIQUE_STDIN_MARKER_8ca57` in argv;
  the UTF-8 partial-write test received empty stdin; the bound test had no
  `stdin_data` API. The existing deadline path already passed.
- After bridge stdin implementation: **5/5 passed, 0.175 s**.
- Additional audited launch paths, before their implementation: 4 tests,
  0.020 s; **3 failure records (including both provider subtests), 2 errors**.
  Both container commands and gated Claude exposed their markers in argv;
  ContainerSpec had no stdin field for the two delivery/gate checks.
- After completing those paths: **9/9 passed, 0.184 s**.
- Expanded checks added UTF-8/framing boundaries, guarded transport stdin file
  lifetime and an offline check of the live probe's exact adapter-built argv and
  real schema. The focused 10-module group passed **151 tests in 4.784 s**.
- Final review added a checked-prompt-mutation assertion to the gated launch
  test: **red, 1 failure in 0.004 s**; binding the checked stdin bytes restored
  the original fence. Final focused group: **83 passed in 4.988 s**.
- The lifetime-cap audit caught four new/increased limit sites. Its expected
  inventory now documents per-call stdin lifetime and past-bound checks; the
  unchanged guard assertion is green. The final metadata proof passed **25 tests
  in 10.5 s**, with `metadata_errors: []` and no failed units.

The native `tests.test_bridge` run completed: **168 tests in 163.641 s**, with
92 failure records and 141 errors. Native process tracking/`ps` and Unix sockets
are denied by the sandbox; see `native-bridge.log`. These checks remain intact
for the primary's native rerun. Live provider probing is reserved for the primary.
