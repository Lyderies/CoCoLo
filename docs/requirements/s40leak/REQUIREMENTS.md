# s40leak: the s40 source-mutation helper leaves nothing behind (test cleanup, branch test/112-s40leak)

S40-LEAK-1. After any Round2DriftTests test, the copy's spawn audit hook (which cannot be removed) is inert and no
`cocolo_mutant_N` module stays in sys.modules (the hook's module dict stays referenced by the hook): a later module in the same lane (for example test_s47d_claude) gives the same results with and without
test_s40_standard before it.

Cause: the renamed runtime copy imports child_launch, which installs `_native_spawn_guard` with `sys.addaudithook`
(native-package/.codex/orchestration/codex_agents/child_launch.py:878-879). An audit hook can never be removed, so the
copy's guard stays alive after its module is deleted from sys.modules; on the next spawn it resolves a relative import
(`from .host_paths import ...`, line 436) against the gone package and raises ModuleNotFoundError.
Fix (test-only): the helper's cleanup makes that copy's guard inert (its `_SPAWN_EVENTS` set to empty) before the copy is removed.
