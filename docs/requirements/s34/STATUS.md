# S34 HM-S6 priority drift - built, committed on feat/s34-priority-drift

Base a74238da (S32 runner, 0.8.77). Requirements: [../s34.md](../s34.md), IDs S34-1..S34-8 (tests/requirements/s34.json).
Red first: [red.txt](red.txt) (module absent, every test erroring) then green: `tests.test_s34_priority_drift`, 26 tests, 0.2 s.

Registered run (`parallel_tests.py --module ...`: s34, health_monitor, runtime_release, s17c_installed_catalogue, lifetime_cap_guard,
s32_runner, root:test_generate_test_metadata): 10.5 s elapsed, `metadata_errors: []`, `requirement_failures: []`, `budget_failures: []`.
Only failure: pre-existing `test_runtime_release` digest (see [assertions.md](assertions.md)). Ruff clean. Catalogue regenerated twice, identical.

Chosen inputs (no hardcoded plan path): `launches.jsonl` and `priority.json` under a records directory the caller passes to
`health_spiral_drift.register(monitor, records_dir, project_id=None)`.

Open for the primary:
1. Nothing writes `launches.jsonl` or `priority.json` yet. The S32 runner records no step ID or launch interval (its activity
   records have a unit and a time only). A writer (the runner at each launch, and the primary updating priority.json when a step
   merges) and the collector wiring (it must know each project's records directory; same site as S35's HM-S1..S5) are follow-ups.
2. VERSION bump and runtime digest record (test_runtime_release) at the batch.
