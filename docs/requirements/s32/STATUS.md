# S32 build round 1 — implementation built, primary/owner gates pending

Branch `feat/s32-runner-package`, base 9451a734 / 0.8.77. Changes are deliberately
uncommitted. No git metadata write, install, merge, VERSION bump or runtime
catalogue refresh. Phase 6 remains behind its gate. Only this worktree was edited.

Source confirmed read-only: `orch-rt19` HEAD **a92d479**; cocolo-tools does not
contain that commit. Ten runner modules and four adapter transport/helper modules
are now in the installed `codex_agents` runtime and `RUNTIME_FILES`.

## Implemented

- Installed adapter registry owns stream transport selection; generic model
  ownership and effort validation, including a third installed fixture adapter.
  Handoffs infer provider ownership from installed model configuration, including
  an explicit CLI model override. No provider-name routing branch was introduced.
- `cli.py orch ...` controls an independent runner. Safe-point query/push delivery
  uses core file records and acknowledges only accepted blocks. Runner replies
  emit query.answered; a separate core tails those events for active subscribers.
- Exact persisted S3 identities precede session/capacity exchanges. Provider
  replacement follows committed atomic rollover. Lost replies replay exactly.
  Successor packets include sealed state and the current handle/sequence.
- Fake Claude and fake Codex each complete two automatic hard-point rollovers;
  fake phase markers prove two soft-point rollovers without owner handoff steps.
  A real SIGKILL of a fixture process after a runner checkpoint is recovered from
  the sealed records. Unknown usage remains null/unknown, not invented zero.
- Counts project the actual orchestration report; usage uses the same since/until
  read-only report as the CLI. Failed/unreadable projections become unknown.
- Versioned runner files, legacy intake upgrade, pre-upgrade backup, checked
  no-replace restore, bounded packets/full+summary retention, automatic consumed
  inbox/command retirement. Export numbering remains monotonic after retention.
  Archive raw-data and serialized-envelope bounds are checked independently so
  every successfully published archive remains readable at its data boundary.
- Import guards show no filesystem/database/process/socket effects from new
  runner/transport imports. Existing test assertions were not changed.

## Red → green evidence

Initial package contracts: 6 failures on missing runner; lifetime/record modules
were absent. Subsequent behavior reds: hard trigger incorrectly waited for minimum
session life; queries stayed delivered instead of answered; separate subscribers
saw zero runner reply events; consumed inbox stayed 315 bytes past a reduced
64-byte threshold; exports stalled at 4 instead of 6 handoffs after retention;
an accepted exact-size archive could not be restored; a next-model selection
inherited the wrong default provider instead of using installed ownership. Each
now has a passing
regression. API-1's socket/process check is written and registered but **unrun**
here, as required by the no-socket builder constraint. The installed lifecycle
checks are also reserved for primary after release identity work.

## Verification

Final registered run: **51 tests, 8 modules, 6.4s worker elapsed**, zero
metadata, budget, requirement or unit failures (`"metadata_errors": []`).
Modules: `test_s32_runner`, `test_s32_runner_lifetime`, `test_s32_runner_records`,
`test_s32_runner_usage`, `test_lifetime_cap_guard`, root `test_e2e_requirements`,
`test_entrypoint_inventory`, and `test_generate_test_metadata`. The generator
ran twice byte-identically. Complete result: `verification.txt`.
Selected pre-existing project/U1/usage/history-upgrade/backup-reader regressions
plus exact runtime inventory: 120 tests in 10.407s, passed. Ruff and diff whitespace
checks passed. The existing missing-endpoint regression attempted a local Unix
socket connection; no listener was started. No real provider or Podman ran.

See [requirement mapping](../s32.md), [record rules](records-upgrade.md),
[assertion accounting](assertions.md), [primary reruns](PRIMARY.md), and
[OWNER live proof](OWNER.md). No full suite or background run is left in flight
at handoff. RT-18's live two-rollover/day metrics remain OWNER evidence.
