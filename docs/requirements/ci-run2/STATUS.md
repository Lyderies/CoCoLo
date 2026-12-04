# CI run 2 (0.8.79, run 47046178488) - branch fix/ci-run2 from 3810ca84

- N1/N2 (old builds' installers on Linux): NOT proven by reading. The archived builds (v0.3.4, 0.8.66, 0.8.74) carry the SAME trust rules as the
  current build: host_paths.TRUSTED_INSTALL_ROOTS includes /usr/local (setup.sh of 0.8.66 too), _component_problem is byte-identical (0.3.4 and 0.8.74),
  and interpreter_path in 0.8.74 is identical to the current one. So /usr/local/cocolo-python is accepted by them in principle; what differs on
  Linux is unknown from the code. No skip was added. Diagnostics added so the next CI run shows the cause: the e2e harness errors now carry the last 700
  characters of the installer / setup output (home path scrubbed) and the interpreter path (scripts/e2e_support.diagnostic_tail). Open question for the
  primary: whether an old build also needs an interpreter older than 3.14 (not visible from the code; v0.3.4 predates the 3.14 move).
- N3 (test_s17c_stored_records `older` empty): hypothesis, applied: the test selected older copies with `content LIKE '%stubprov%'` on a BLOB column.
  SQLite builds compiled with SQLITE_LIKE_DOESNT_MATCH_BLOBS (some distro/CI builds) make LIKE on a BLOB match nothing; the macOS build matches. The
  query now uses CAST(content AS TEXT) (same rows selected, assertions unchanged) and the assertion message prints the store state (counts, typeof,
  LIKE option, sqlite version) so a different cause shows up. Not reproducible on this Mac.
- N4 (test_s37h2_pool_busy run_unavailable vs run_abandoned): hypothesis only: project_driver abandons a registered run once REGISTERED_IDLE_SECONDS (patched to
  1.0 in the test) has passed since opened_at ('registered_idle' -> run_abandoned), which races the busy-retry bound that answers run_unavailable; on a slow
  runner the separate-process dispatch takes longer than that second. Not changed (it is product timing semantics, and any fix changes the test's
  premise); the assertion message now prints the reply, the dispatch seconds, the idle and busy-retry bounds.
- N5 budgets: the budget has ONE debt file (scripts/test-budget-debt-0850.json) for local and CI; there is no CI factor. test_collector_exit (81.6 s CI, 20.5 s
  local) was split by test into test_collector_exit and test_collector_exit_b (shared body in tests/collector_exit_support.py; part a 33 tests, part b the 6
  self-restart/stuck-account/signal tests; registered in layers/stages/timings). test_s36b_goal_log_bounds and test_host_commands_own_root_b are one test each, so
  they get rule 238 A ceilings from the CI seconds x 1.10: 33.7 (30.62 s) and 85.4 (77.63 s), recorded in the debt note.
- Tests run (named, --jobs 1): test_collector_exit, test_collector_exit_b, test_s17c_stored_records, test_s37h2_pool_busy, test_generate_test_metadata, test_ci_stages; metadata_errors [], ruff clean.
