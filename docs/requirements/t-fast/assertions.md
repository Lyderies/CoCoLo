# T-FAST: existing assertions changed (old -> new, with the reason)

Requirement: coordinator T-FAST 1(b), owner process 2026-12-03 (PROCESS-0.4.0-builds.md: builders test with
`--affected <base>`; it must not degenerate into a full run). All in tests/test_test_framework_affected.py.

1. `test_new_test_is_run_and_unseen_python_forces_full_run`
   old: a new untracked test module -> `assert_full('changed Python file was never recorded: tests/test_new.py')`
   new: it selects only itself: `{'root:test_new': ['changed or new test module: tests/test_new.py']}`, no full reasons.
2. `test_unseen_python_forces_full_run_including_deleted_files`
   old: `scripts/never_executed.py`, `packages/codex-agents/deleted.py`, `new.py` each -> full run.
   new: each selects the modules that executed a file importing/naming it (static import graph through
   `scripts/unrelated.py`); with no importer, nothing is selected. The requirement (a change cannot hide a
   dependency) stays covered: importers are found transitively, and a test reaching it through them runs.
3. `test_non_python_files_force_full_run`
   old list included `.github/workflows/ci.yml` (full run).
   new: removed from that list; `test_T_FAST_workflow_change_selects_only_the_workflow_and_framework_tests` checks
   that a workflow change selects the modules naming `.github` or the workflow file (test_ci_stages,
   test_test_framework, test_s33d_terminal_release, ...). Every other entry still forces a full run.
4. `test_bad_or_incomplete_map_forces_full_run` (last part)
   old: a module missing from the map -> `assert_full('module missing from coverage map: root:test_other')`.
   new: that module runs itself (`module missing from coverage map (runs itself): ...`) and the mapped modules are
   selected as usual. The malformed-map parts of the test are unchanged (still a full run).

Fixture change (no assertion): `git_fixture` answers `git merge-base BASE HEAD` (the diff is now taken from it).
