# s40leak status
- Red reproduced (ordered lane test_s40_standard then test_s47d_claude: 83 tests, 14 errors, ModuleNotFoundError cocolo_mutant_N).
- Holder: child_launch.py:878-879 audit hook of the mutant copy (see REQUIREMENTS.md).
- Guard test: Round2DriftTests.test_a_mutated_copy_leaves_no_live_guard_behind (S40-LEAK-1).
- No assertion changed.
