# Assertion changes — decision 1003, D943 intent

Existing assertions remain at equal strength except the explicitly superseded swap
criterion below. Existing test method names are retained for catalogue continuity.

- `PhaseA1RunnerDefects.test_memory_caps_jobs_and_swap_blocks_only_heavy_runs`:
  `ValueError /swap.*half/` at swap (100, 51) -> `ValueError /19%.*20%/`
  at macOS 19% current free memory. Admission at swap (100, 50) -> admission at
  exactly 20% current free memory (new boundary/stale-swap test). Non-heavy and
  explicit-override calls still succeed under the refusal condition. All three
  default_jobs assertions are unchanged. Reason: stale swap is not current scarcity.
- `PhaseA1RunnerDefects.test_cli_refuses_heavy_run_before_discovery_and_accepts_swap_override`:
  stderr contains `swap is over half used` -> contains `19% free; minimum 20%`.
  Exit 1 and no discovery/run before refusal stay unchanged; exit 0 and exactly one
  run with `--ignore-swap` stay unchanged and now also cover `--ignore-memory-check`
  and GitHub Actions. Fixture supplies low current memory instead of high swap.
- `test_test_framework_affected` CLI routing and `test_test_framework_guards` runner
  fixtures: healthy swap mocks -> healthy current-memory mocks. No assertions changed.

Added evidence: 84% free with 99% swap used succeeds; 20% boundary succeeds;
Linux MemAvailable (not MemFree or swap) decides admission, including 19.9% refusal;
missing/malformed/out-of-range/unreadable probes refuse; bypasses do not probe.
