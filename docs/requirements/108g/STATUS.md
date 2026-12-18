# 108g STATUS (fix/108-hs)
- Step 1 measurement done: see REQUIREMENTS.md. Supports the 8 s deadline as the CI cause (spawn -> serving 9.6 s at 3x CPU load).
- Step 2: requirement written; RED tests in tests/test_project_cold_start_r4.py (HostStartWaitTests); then START_TIMEOUT_SECONDS 60.
- 0.8.108 was never installed: its runtime digest is re-pinned in place in packages/codex-agents/runtime-releases.json.
- No existing assertion changed or removed.
