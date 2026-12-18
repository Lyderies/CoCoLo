# S34 round 2 (Codex review, 5 MEDs and the per-project LOW) - done, see R2-red.txt

Records directory pinned (O_DIRECTORY|O_NOFOLLOW, owner, no group/other write) and records read via dir_fd (S34-9); strict version
(int 1, not true or 1.0) and required `ended_ms`; clipping, exact-10-minute, malformed-row and 2048-byte-row tests that fail under the
mutations; check name per project. Assertion changes: [assertions.md](assertions.md). 41 tests green; the seven registered modules
ran in 10.4 s with empty metadata, requirement and budget failures (only the pre-existing test_runtime_release digest fails).
Follow-up named for a later step ("S34b records writers and wiring"): launch writer with completion semantics, priority.json updates
when a step merges, and the collector registering one check per project.

---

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

## Raw evidence removed (decision 1017)

2 raw evidence file(s) were kept in this folder (2026-11-28): R2-red.txt, red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
