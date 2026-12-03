# T-FAST: existing assertions changed (old -> new, with the reason)

Requirement: coordinator T-FAST 1(b), owner process 2026-12-03 (PROCESS-0.4.0-builds.md: builders test with
`--affected <base>`; it must not degenerate into a full run). All in tests/test_test_framework_affected.py.

1. `test_new_test_is_run_and_unseen_python_forces_full_run`
   old: a new untracked test module -> `assert_full('changed Python file was never recorded: tests/test_new.py')`
   new: it selects itself (`changed or new test module: tests/test_new.py`). Review r2: only a brand-new test
   module that no Python file imports runs alone; if anything imports it, or for any other never-recorded file
   (tests folders included), the full set runs (test_T_FAST_unrecorded_files_force_the_full_set_except_an_
   unimported_new_test_module). Nothing else can be affected by a test module nobody imports: discovery and
   metadata validation of every module run in each run's preflight.
2. `test_unseen_python_forces_full_run_including_deleted_files`: changed in 0e40431f, RESTORED to the original
   in review round 1 (finding 4): an unrecorded product or script file again forces a full run; folder scans
   of product/script code (installers copying the package, hash manifests, source guards) cannot be proved
   from imports.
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

## Follow-up (after the 66449721 merge)
5. `test_T_FAST_test_metadata_change_selects_only_modules_that_read_it` (last lines, added on this branch in Part 1)
   old: `self.changed = ['scripts/test-layers.json']; self.assert_full('changed non-Python file: scripts/test-layers.json')`
   new: removed there; `test_T_FAST_layer_and_stage_changes_select_the_modules_whose_entries_changed` checks that a
   layers/stages change selects exactly the modules whose entries changed, and that an unreadable registry is a full run.
