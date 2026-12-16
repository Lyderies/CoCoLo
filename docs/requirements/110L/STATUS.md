# 110L status

Branch fix/110-rl, worktree q12, base a21f4a026. Builder brief: control project reviews/040-110-analysis/brief-rl.md.
No version bump (the primary bumps 0.8.110).

## Plan / progress
- [ ] requirements (REQUIREMENTS.md, tests/requirements/110L.json)
- [ ] red: packages/codex-agents/tests/test_review_step_limits.py (110L-1..3)
- [ ] green: review_runner.step_limits table; project_cli uses it; probe socket timeout derives from the probe deadline
- [ ] red/green e2e: tests/test_e2e_review_limits.py (110L-4)
- [ ] registry: test-layers/stages/timings, test-requirements.json, golive_spawn_inventory pin

## Outgoing hand-offs
none yet
