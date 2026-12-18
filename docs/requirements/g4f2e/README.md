# F2e fix round 1 review checklist

Candidate: uncommitted fix/114-f2e changes over `382eb488f`; GL-ID-4, D1896,
D1849, G4 sub-gate 4.6. Runner and containers remain OFF, fixtures are fake.

1. Completion synchronizes a refusal successor before unlinking the intent.
   Record + note + fchmod failure leaves the original durable intent, including
   an empty marker with replacement-create or persistent replacement-fsync
   failure. Restoration after unlink is no longer the sole refusal mechanism.
2. Open/operational flock errors retain independent intent custody when record
   and note publication fail; contended flock remains a live writer.
3. DeathProof keeps its negative note-call proof and exactly one actual note
   write after proven death. This round changes none of those assertions.
4. The original suite had **five red tests and one base-green control**:
   `test_intent_removal_failure_retains_intent` is the control. This round adds
   two tests red on `382eb488f`; all eight F2e tests pass. Both new journeys
   enter real ContainerRecovery/runtime/store, check fresh-store LoginBusy,
   then prove a later real recovery refuses and settles without clearing the
   initially empty marker. Persistent replacement existence alone is not proof
   of durability: without a durable successor, the original intent stays linked.
5. Product/test scope is login_store.py and test_g4_f2e_recovery_intent.py;
   accompanying changes are this unit's docs, one authorized login_store AST
   pin, and two own generated GL-ID-4 catalogue entries. No existing test
   assertion or requirement is weakened.

STATUS.md records exact results and remaining baseline failures. H-G4F2D-1
native proof, component-audit disposition and fresh independent review remain
required before activation; this checklist does not claim unconditional closure.
