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
