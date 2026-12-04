# P-7 assertion changes

No existing assertion was changed, removed or weakened. New tests only:
- codex:tests.test_s1_child_launch RunnerPluginTests (P7-1..P7-4), new class appended.
- codex:tests.test_a4t_custody CustodyTroubleshooting (P7-5), new class appended.

`bridge.CLAUDE_DISABLED_PLUGINS` is now imported from `child_launch` (same four names, same order); the existing
check `codex:tests.test_claude_init_plugins` (set of names) is unchanged and passes.
