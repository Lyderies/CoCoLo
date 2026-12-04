# Assertions (owner 993)

No existing assertion changed or removed. Old -> new: none.
New regression assertions strengthen live evidence matching and enforce the
owner's two-round automatic review-fix cap.

Fix round 1: all 46 existing test/helper method ASTs in test_s36d_goal_engine.py
match 63b9138c. Seven new regressions cover non-review fixes (including legacy
and new compacted units), DONE ready-review handling, and durable owner holds
when block slots are full or an old block has lost its reason. Old -> new: none.
