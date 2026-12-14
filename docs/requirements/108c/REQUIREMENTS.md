# D1717: real-container test helpers (branch fix/108-real-tests, from batch/0.8.104 507274070)

Evidence: control repo reviews/040-108-diag4-analysis (runs 040-108-diag4-analysis-run-20261214-210831 and -212417). The
"Cannot connect to Podman" (rc 125) calls were the tests' own raw podman helpers, which ran with the CURRENT os.environ
(a fixture had replaced HOME); the product path used the import-time Podman environment and worked.

- R-REAL-1: every raw podman call in the real tests uses the import-time Podman environment (`real_probe.child_environment()`),
  never the current os.environ.
- R-REAL-2: cleanup and status helpers fail loudly (raise `real_probe.PodmanFailed` with podman's stderr) on a non-zero return
  code instead of treating it as empty or absent. "no such container" (and "no such network") stays a legitimate absent.
- R-REAL-3: a fast unit-layer test (no Podman) proves R-REAL-1 and R-REAL-2 with a fake runner: a helper given a drifted
  os.environ still passes the import snapshot; rc 125 "Cannot connect" raises.
- Shared helpers live in packages/codex-agents/tests/real_probe.py; the six real test classes (test_container_stop,
  test_health_containers, test_container_recovery, test_container_runtime_2, test_run_network, test_container_launch_journal)
  delegate to them.

# D1720: real-test failure diagnostics (run 3b analysis, reviews/040-108-real3b-analysis)

- R-REAL-4: when a real container test fails, its failure message carries the evidence needed to tell a product stop
  defect from a fixture or budget problem: for the watchdog stop tests the watchdog result record, its process state, the
  container's `podman inspect` State and labels, and the time from the service kill versus the product's own worst-case stop
  time; for the orphan sweep test the sweep's findings and each orphan decision (`orphan_outcome`, `deadline_problem`); for the
  deadline test the launch timestamps against the deadline. Cleanup never replaces the failure being reported (the service's
  process group is killed only while it can be, otherwise the reason is recorded). No product change, no accepted assertion
  or timing changed (the 20 s wait stays). Proof: tests/test_real_probe_helpers.py (R_REAL_4 tests, no Podman).

# D1721: real tests give every product process the engine fingerprint (fix round 2, run 4 evidence)

- R-REAL-5: every product process a real test causes (service child, container watchdog, health sweep) sees the same
  recorded engine fingerprint a reviewed install would have, through the accepted D1707 pattern (a LITERAL recorded in the
  launched interpreter, like helper_pins.engine_bootstrap / linux_limits_check), never an environment variable or a product
  bypass. `real_probe.pin_test_engine` (test class) and `patch_in_child` (service child) now replace `subprocess.Popen` with
  `watchdog_pinning_popen`, which rewrites only the container-mode watchdog launch (interpreter + isolation flags +
  `.../codex_agents/process_tree.py` + `--container`) into `-c <literal pins + runpy of that same verified copy>`. Fixtures
  of the other two failures: the orphan test's Guarded client uses the import-time Podman environment (R-REAL-1 gap), and its
  kept container carries `--timeout=300` (inside the 600 s admitted deadline) like every product-created run. The launch
  test gets evidence (R-REAL-5 lines) because its failure is a budget limit, see STATUS.md.
  Proof (no Podman): test_container_stop.WatchdogEngineFingerprintTests (fake podman, product launch shape: RED = a fresh
  interpreter with only the fixed path records exit 2 "no recorded digest"; GREEN = with the literal the watchdog stops the
  container, exit 0), test_real_probe_helpers WatchdogPinningTests and EvidenceRunnerTests.
