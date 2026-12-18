# U6c acceptance corrections (after confirm review 2, reviews/040-s26-u6c-confirm2-run-20261207-003346: worker NOT READY, verifier READY
# WITH CORRECTIONS; one MEDIUM, "small and localized"). D1195. Both fix rounds are used: small corrections only, then an independent
# CoCoLo decision. File:line references are to reviews/040-s26-u6c-confirm2/src/ (control repository, read-only). Everything stays
# SWITCHED OFF. Every test run includes tests.test_golive_activation and tests.test_lifetime_cap_guard.
D1 (MEDIUM) Home containment is lexical and case-sensitive (u6c-fix2.diff:367) since the home identities left the protected inventory
   (:347-348), so a share root spelled in a different case that CONTAINS the home passes. Add the pinned home DIRECTORY identity itself
   (not its contents; no home scan) to the protected identities of every shared and effective tree, so _scan_bound refuses a tree that
   contains the home (:288-289, :297-298). Test: a different-case ancestor of the home as share root with otherwise valid workspace and
   input authority -> refused; it must fail before the correction (show the red).
D2 (LOW) Malformed journal records: catch AttributeError too, and test a top-level non-object JSON value (list, string, null) -> plain
   refusal (:311; original build_plan catch).
D3 (LOW, docs) Correct the new-test count (eleven test methods plus one helper) in assertions-u6c.md and STATUS-u6c.md; in STATUS, state
   plainly the decided layout rule and its known limit: every multi-linked regular file inside a shared tree is refused, including hard
   links wholly inside the project (e.g. `git clone --local` objects, hard-linked package stores); the owner sees this at layout approval.
