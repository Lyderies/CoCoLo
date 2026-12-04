# b0886r1: existing assertions changed (old -> new, with the reason)

## codex:tests.test_audit_a2 `test_A2_P1_an_unprovable_identity_is_left_alone_and_reported_plainly` (R4, B0886R1-GROUP)
- old: after three ticks past twice the start timeout, with the unprovable child's group STILL ALIVE,
  `ledger.finished == [('failed', 'child_unverified')]` (the claim ended and its slot was freed while the group lived).
- new: while the group lives, `ledger.finished == []` and the attempt stays in `starter._reserved` (custody and slot
  held), still no signal (`kernel.signals == []`, kept); once the group is gone, `ledger.finished ==
  [('failed', 'child_unverified')]` (the same final assertion, kept).
- reason: the old final assertion encoded the defect both reviewers confirmed (A2-P1 freed capacity while group members
  lived, a regression against decision 243 HIGH 3). Every old assertion is kept; one precondition (the group ending) is
  added before the original final assertion, and two new assertions cover the held state.

## codex:tests.test_audit_a3_records `ReceiptPrivacyTests.legacy` fixture and `test_a_0885_receipt_still_reads_and_is_rewritten_redacted` (R6 part, V2)
- old fixture: the legacy receipt took a plain `self.ensure()` receipt (made for COMMAND) and replaced its `command`
  with `COMMAND + ['--token=...']` without re-keying (its binding key no longer matched its command).
- new fixture: `legacy(store, issued, home, command=None)` keeps the command the receipt was made for (the literal
  private command from `private_run()`, or the issued receipt's own command), so the key stays consistent.
- old test assertion: `store.verify(old, verified, COMMAND, IMAGE).reason == 'receipt_not_redacted'`.
- new: the same assertion with the receipt's own literal `command` (the reason is checked before the command, so the
  meaning is unchanged); every other assertion kept; added: the migrated receipt verifies for that command and a later
  `ensure` with it is reused (`reused.ok and reused.reused`), plus the old command still holds the private token.
- reason: both reviewers found the fixture inconsistent, so migrate-then-verify-then-reuse was never shown.
