# Result handling verification

Stage E native run: no test fails on U17f alone (the list was empty).

### D5 actual fix-2 commit stat

14 files changed, 535 insertions(+), 71 deletions(-)

- `docs/requirements/s26/assertions-u17f.md`
- `packages/codex-agents/native-package/.codex/orchestration/codex_agents/adapters/contained_transport.py`
- `packages/codex-agents/native-package/.codex/orchestration/codex_agents/bridge.py`
- `packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_launch.py`
- `packages/codex-agents/native-package/.codex/orchestration/codex_agents/owned_execution.py`
- `packages/codex-agents/native-package/.codex/orchestration/codex_agents/result_scrubbing.py`
- `packages/codex-agents/tests/lifetime_caps.json`
- `packages/codex-agents/tests/test_golive_results_fix1.py`
- `packages/codex-agents/tests/test_golive_results_fix2.py`
- `scripts/test-layers.json`
- `scripts/test-requirements.json`
- `scripts/test-stages.json`
- `scripts/test-timings.json`
- `tests/requirements/s26-golive-u17f.json`
