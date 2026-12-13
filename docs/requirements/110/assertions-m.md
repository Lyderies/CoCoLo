# Group M (D1685): batch full-run failures, fixture and product notes

No existing assertion was changed or removed by this group. Fixture-only edits (for the primary to read against the original):

- tests/test_engine_session.py `EngineHarness.established_home_tests`: the borrowed `WizardTerminalTests.setUp` reads this set (0.8.9x wizard homes,
  docs/requirements/094/wizard-homes.md). The three engine runs that go through the machine checks are named; the rest stay empty by default.
- packages/codex-agents/tests/test_s18_security_corrections.py `test_codex_layers_rechecked_immediately_before_spawn_with_one_snapshot`: the S47E personal-instructions
  check is patched out (as test_a2a3_followups and test_s17c_installed_catalogue already do); the layer-recheck assertions are unchanged.
- packages/codex-agents/tests/test_health_resources_open.py `test_run_driver_that_cannot_answer_the_check_refuses_before_admission`: the second broken state
  patched `Path.exists` to False for EVERY path, which now also breaks the protected-runtime install the CLI performs before the run driver is reached.
  It now answers False only for the run driver's `run.sock`. Assertions unchanged.
- scripts/test-requirements.json: the stale check name `..._test_unreported_capability_sets_are_allowed_only_before_start` (renamed in D1665) removed; the generator keeps every committed check.

Product fixes (red before, green after): core_api.py (record reads and id scan; core runs as a script), git_admission.py and runner_store.py (RecursionError on deep JSON),
scripts/audit_service_ownership.py (MAX_CALLS 65,536 -> 131,072: 66,823 call sites).

Proposals needing approval (not applied): see the group M report (test_health_holds approved-changes fixture, test_login_start argv tail, previous-release catalogue counts).
