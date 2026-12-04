# Assertion preservation

No assertion present at 601207c0 was changed or removed. The existing CPU-cap assertion
in test_runner_counts_structured_results_and_saves_only_current_job_seconds is unchanged;
its fixture now supplies ample RAM so it continues testing the CPU cap deterministically.
The fixture writes the runner's single debt authority instead of its removed fallback.
S13 keeps every timing and behavioural assertion; ci_factor now consumes COCOLO_TEST_CI.
New tests cover each accepted item without removing existing requirement evidence.
The existing CLI-routing test in test_test_framework_affected also receives mocked healthy
RAM/swap readings. Its assertions and component resource restrictions remain unchanged.
