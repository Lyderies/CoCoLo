# P6 integration assertions

All assertion ASTs in the 46 existing core goal tests equal HEAD. No assertion was changed or removed. Decision 577 permits changing the new S36c archive test fixture/expectation: old -> new is hand-seeded JSON bytes -> runner-canonical bytes produced by GoalStore.upgrade() before the snapshot. Exact restored byte equality and proposal ID non-reuse remain enforced unchanged.

See [integration report](../p6-goal-int.md) for the exact method and every requirement tag migration; [S36c assertions](../s36c/assertions.md) also records this change.
