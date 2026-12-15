# 109v (CRV): Claude-primary learning-review runs again

Authority for tests/requirements/109v.json.

## Defect (D1799, found live on installed 0.8.108)

`learning-review` from a Claude primary stops at its first step (`learning-open-orchestration`) with
`review_step_unreadable`. Since 0.8.94 (commit 7df6cef8d) `review_runner.project_cli` runs every step through the
protected runtime copy (`~/.codex/agent-orchestration/...`). That copy's `cli.py` protected gate calls
`session_guard.find_session`, which refuses a caller without `CODEX_THREAD_ID`. The project's own installed CLI works
for a Claude primary when run by hand. The review tests patched the CLI caller, so they never ran the real gate.

## Requirements

- **CRV-1** A Claude primary's learning-review worker, verify and finish steps run: review_runner's default caller is
  never refused by the Codex-session guard of the protected runtime copy.
- **CRV-2** A Codex primary keeps exactly the 0.8.108 review path: every step runs the verified protected runtime
  copy's CLI, pinned, and its session guard still decides; a review runner running inside a protected copy never
  selects the project CLI.
- **CRV-3** The review caller chooses the project's installed CLI only when the existing host detection
  (`codex_agents.hosts.detect_host_client`) names the Claude host; an unknown, ambiguous or Codex host keeps the
  protected copy. No new environment flag decides it.
- **CRV-4** A CoCoLo child session (`COCOLO_CHILD_SESSION`) is still refused as in 0.8.108, also when it carries
  Claude host markers.

Tests: packages/codex-agents/tests/test_review_claude_host.py (real CLI processes; only the account location is
redirected to the test's home).
