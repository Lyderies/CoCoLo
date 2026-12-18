# F7a assertion register

Incoming IDs: H-N21; H-U21-B-1 / H-N20 (F8b prerequisite, D1895).
One existing assertion changed by the primary (D1849, requirement-driven): test_golive_recovery.py:1016, below. No requirements weakened.
New tests live only in packages/codex-agents/tests/test_g4_f7a_observe_after.py.

## Permitted inventory pin (D1849)

packages/codex-agents/tests/golive_spawn_inventory.json,
codex_agents/project_driver.py.module_ast_sha256:
`83548e075c0d1628c41b6c6661886a9831b2d73c28680b03009365c7d5f7940e`
-> `637b514afbf7b524c5ff1f345013315c24686ada3a3e7a49facce69880010387`.
Reason: G4F7A-UNCERTAIN persists unavailable recovery comparisons as uncertain.
No process site added, removed or modified; only this runtime module's AST changes.

## Applied existing assertion (18 Dec, D1849)

packages/codex-agents/tests/test_golive_recovery.py:1016,
RealLedgerRecoveryTests.both_identity_writes_fail (used by both
test_C1_both_writes_fail_mismatch_stays_held_through_restart_and_signin and
test_C1_both_writes_fail_uncertain_stays_held_through_restart_and_signin):
old `self.assertEqual('unresolved', self.journal.entry(self.token).get('identity_pending'))`
-> new `self.assertEqual('uncertain', self.journal.entry(self.token).get('identity_pending'))`.
The missing/consumed before comparison is now explicitly persisted as uncertain
on recovery; all refusal, retained-workspace and zero-usage assertions remain.
This is a state-name correction for G4F7A-UNCERTAIN, not permission to settle.
Applied by the primary in green commit 657f30ce3, after red commit 34706195e.
Line 1026 (initial custody before observation) remains 'unresolved'.
Fix round 1 changes documentation only; no additional assertions or pins changed.
