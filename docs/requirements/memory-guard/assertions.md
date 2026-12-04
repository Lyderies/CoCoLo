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

## 0.8.84 CI follow-up

Authorized by the CI-fix brief: keep the fake's copy-under-test proof in-process.
`FakeChildSourceTests.test_the_shared_fake_imports_the_strict_rule_from_the_copy_under_test`:
- `assertEqual(0, done.returncode, done.stderr)` -> execute the generated source directly;
  any exception fails the test. There is no child return code in an in-process test.
- `assertEqual(["codex-cli 0.164.0", str(root / rule)], done.stdout.splitlines())` ->
  the identical expected list compared with `output.getvalue().splitlines()`.
  It still executes the shared fake and checks the imported function's actual code filename.
- Added an explicit Popen prohibition; isolated and restored argv, path, bytecode policy,
  and cached codex_agents modules so an earlier import cannot satisfy the proof.

No other existing assertions changed; no stage metadata or runner guards weakened.
