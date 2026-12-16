# s40leak status
- Red reproduced (ordered lane test_s40_standard then test_s47d_claude: 83 tests, 14 errors, ModuleNotFoundError cocolo_mutant_N).
- Holder: child_launch.py:878-879 audit hook of the mutant copy (see REQUIREMENTS.md).
- Guard test: Round2DriftTests.test_a_mutated_copy_leaves_no_live_spawn_guard_behind (S40-LEAK-1; fix round 1: the test calls the copy's own _native_spawn_guard directly, no broad except, and requires _SPAWN_EVENTS empty).
- No assertion changed.
- Fix: Round2DriftTests.mutated_check finally block empties the copy's `_SPAWN_EVENTS` before deleting it.
- Green: ordered lane s40+s47d 84 tests OK; s47d alone 42 OK; lifetime_cap_guard+golive_activation OK; root metadata, s1_launch_metadata, review_verdict_required OK; metadata_errors empty; ruff clean; catalogue regenerated twice byte-identical.
