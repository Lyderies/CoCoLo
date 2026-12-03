# Health hygiene status (branch fix/health-hygiene, worktree ~/Code/temp/cocolo-hg)

- HG-U1 (HG-1, HG-2, HG-5): DONE. client_runtime.py: `_restart_is_history`, `INFO_ONLY_CHECKS`, `_summarize_health`
  (new `account_health.info` and `.summary`).
- HG-U3 (HG-4): DONE. Root cause in requirements.md. health_spiral.py run_unclosed text names the full id and working commands.
- HG-U2 (HG-3, prep-folder command): NOT started (separate unit).
- Tests: packages/codex-agents/tests/test_health_hygiene.py (6 tests, registered; ids in tests/requirements/hg.json).
  Affected modules re-run green: s35_health_spiral, health_monitor, health_holds, cli_status_client_boundary,
  health_ledger, health_contention, reply_shape_live/compatibility, refusal_steps, account_lane_restart,
  collector_exit, s12_account_lanes, account_restart. Changed assertions: assertions.md.

## Fix round 1 (Codex review: 3 HIGH, 2 MED), all fixed with red tests first
- HG-4 text now two findings (run_unclosed, run_unclosed_close) with complete commands (--project-root, --status); tests parse them with the real cli parser; ids not matching `orc:[0-9a-f]{64}` are never printed (generic warning).
- HG-1 history needs wall age > 24 h, lane known and not faulted, and (same boot) monotonic agreement; malformed record -> generic attention line; no silent vanish.
- HG-5 ok -> degraded whenever attention is non-empty (after all lines are assembled).
- HG-2 tests use the real HoldsCheck on a real store. No new assertion changes beyond assertions.md.

## HG-U4 (HG-6) part A: project store (committed separately)
- orchestration_store `_unattended_block`: a reservation left `releasing` + unverified by an old update's takeover, whose run has a terminal record and no held lease, no longer blocks the idle close; anything else open blocks (fail closed).
- end_idle records the refusal reason in the register row evidence (`refused`); HoldsCheck shows `orchestration_close_blocked` in plain words.
- NOT done: closing the account ledger's (legacy) orchestration record. The ledger `open_orchestration` is never called in 0.8.x, so only old records remain there, and the project service has no account operation to close one (needs a new `account.*` op: decision).
- Pinned behaviour changed: none (tests/test_b6 "recorded result whose reservation is still HELD blocks" unchanged; only unverified releasing is new).

## Fix round 2 (Codex confirm): boot-aware restart age from the OS boot time (no counter-order guess), sentinel
'unreadable' kept through collector_host, honest generic text, invalid id named only when letters/digits (never an orc_
handle), no command in the fallback, rotation by whole entity groups with entity counts, real holds tests (harmless and
actionable, via status classification, holds report and capacity report).

## HG-6 account half (amended, no new account op)
The collector already reads each project's store read-only. SpiralCheck asks it (`open_orchestration_ids`): a ledger
orchestration its project reports closed or does not know as open is shown once as `run_unclosed_legacy` (info:
"Nothing to do"), not attention. Unreadable store: attention (fail closed).

## Final review fixes
- HG-6: every reservation the unattended close bypasses needs `_settled` or `_account_released` inside the close transaction (else `reservation_open`). The positive tests stand the account's signed ack in with the B2 precedent patch of `_account_released`; the negative test runs the real predicate.
- HG-1: the restart record now carries the OS boot-session identity (`boot`, macOS kern.bootsessionuuid / Linux boot_id; older records still read). Counters compare only within one boot; another boot is bounded by uptime (monotonic); no identity is proven another boot only by a counter ahead of this boot; wall clock is never evidence.

## HG-U2 fix round 1 (done)
cleanup-leftover-folders is a dry run; `--apply` takes the exclusive collector runtime lock (state-root `collector-runtime.lock`, the
one the update takeover takes) for the primary state root and every other root a marker names, holds it until deletion ends, refuses
on contention. Tri-state lock probe, complete discovery before deletion, strict scratch/ancestor ownership check, identity re-check
in the final rmdir. `holding_runtime_lock=True` lets setup/update call the same apply while they hold the lock (not wired in).

## HG-U2 fix round 2 (done, LAST round): dry run only in 0.4.0
Scope freeze: `cleanup-leftover-folders` only lists (looks unused / in use / unknown; unreadable -> "incomplete: N could not be read",
never listed unused). `--apply` refuses with a plain message. No deletion code in the command; `_take_owner_lock`, `_open_scratch` removed.
0.5.0 FOLLOW-UP: automatic removal needs a machine-wide service gate (every service, healthy collector, project starters and
project_service must take it), plus rename-race-proof removal; then `--apply` and the update-time cleanup can return.
