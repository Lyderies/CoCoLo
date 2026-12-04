# Changed existing assertions (CI 0.8.78)

1. tests/test_setup_w13_starts.py `test_an_older_python_is_refused_plainly_by_the_wizard_before_anything_else_loads` (PY-MIN)
   - old: stderr == "python3 is older than 3.11. Fix: install Python 3.11 or later and put it first on PATH.\n"; the old interpreter was
     searched for as one with version < (3, 11) (skip text "no Python older than 3.11").
   - new: stderr starts with "CoCoLo needs Python 3.14 or newer; this computer has " and ends with ". Install Python 3.14, then run setup again.\n";
     the old interpreter is one with version < (3, 14). Reason: owner decision PY-MIN replaces the minimum and the refusal text. The exact
     text including the version is pinned by the new test `test_an_interpreter_older_than_3_14_is_refused_with_the_minimum_and_its_own_version`.
2. packages/codex-agents/tests/test_s17c_provider_adapters.py tearDown: old: per-test limit 2.0 s ("S17c test exceeded two seconds");
   new: per-test limit `self.time_limit`, 2.0 s for every test except `test_shared_ast_has_no_model_prefix_provider_inference`, which sets 10.0 s.
   Reason: that test parses the whole source tree (0.8 s here; 3.2 s ubuntu and 2.8 s macos CI, run 47034712517); the two-second rule
   exists to keep this unit module free of slow work, and every other test keeps it.
3. packages/codex-agents/tests/test_container_machine_wiring.py `test_with_no_usable_machine_a_launch_refuses_before_any_podman_command`:
   no assertion changed or removed. The `watchdog_config(...) is None` line now runs inside `mock.patch.object(container_launch, 'sys',
   SimpleNamespace(platform='darwin'))` (environment isolation): the answer for a container started on no machine depends on the real
   platform (Mac: refused runtime -> None; Linux: unbound runtime -> a config), and the test pins the Mac rule.
4. tests/wizard_direct_driver.py (test support, not an assertion): when the test process is not the trusted interpreter, the installer, owner tool and
   the bytecode inventory run under the trusted one (see STATUS.md RC1).
5. Round 2: no existing assertion changed. New tests: test_workspace test_S21_5a_directory_sizes_of_the_filesystem_never_count_as_bytes; tests/test_setup_foreign_interpreter.py.
6. Round 3: tests/test_setup_w13_starts.py old-interpreter selector and skip text `< (3, 11)` / "older than 3.11" -> `< (3, 14)` / "older than 3.14" (it really changed only now;
   item 1 above described it earlier than it was done). tests/test_setup_sh.py trusted_interpreter and tests/test_install.py hook_python version floor (3, 11) -> (3, 14), reason PY-MIN.
   test_every_pyproject_and_workflow_names_python_3_14 (new in round 1) now checks each workflow separately.

## Batch 0.8.79 full run 1 (owner decision PY-MIN: Python 3.14 minimum)
7. tests/test_test_framework.py `test_ci_prepares_hashed_dependencies_and_combines_complete_shards`: OLD `assertIn('python-version: "3.11"', sections['unit'])`; NEW `'python-version: "3.14"'` (ci.yml's unit job now uses 3.14). No other 3.11 pin found in tests, scripts or workflows (only timing values).
8. .github/workflows/terminal-release.yml pinned `actions/setup-python@v7.0.0`; now the full commit SHA ci.yml already uses (5fda3b95..., # v7.0.0) as SW-12 requires (workflow fix, test test_s33d_terminal_release unchanged).
9. S14G audit (tests/hold_query_audit.py): env gains `unverified_hold_condition` (project_takeover), like `deadline_sql`, so the HG-6 query in orchestration_store._unattended_block (which imports it inside the function) resolves; docs/requirements/s14g/plans.json gets its 3 new entries (all index searches, no full scans) and loses the one it replaced. lifetime_caps.json: `health_spiral.py::_ledger_runs` 3 -> 4 checks; new sites `client_runtime.py::_restart_is_history` (time) and `orchestration_store.py::_unattended_block` (count) with ends and tests. No assertion weakened.
