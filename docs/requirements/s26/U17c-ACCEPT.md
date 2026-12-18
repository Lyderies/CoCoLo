# U17c acceptance corrections (after both fix rounds; confirm 2 reviews/040-s26-u17c-confirm2-run-20261206-215611: Codex worker NOT READY
# (one MEDIUM), Claude verifier READY WITH CORRECTIONS (rates it LOW: required by M2, pre-existing, fails closed)). No further fix round:
# small corrections, then an independent CoCoLo decision. Primary decision: take the worker's fail-closed option, it is small.
C1 Upgrade replacement interrupts a live run (u17c-fix2.diff:303-305, :294-295; u17c-fix1.diff:609-611): before replacing a proven-owned
   stale proxy, check for live consumers (run networks still attached to the proxy, or live run records for this project). If any exist,
   or liveness cannot be established, do NOT remove it: refuse with a plain reason ("the proxy is in use by a running task; the update
   finishes when that task ends") and leave everything unchanged; replace it once none remain. Tests: a live consumer -> proxy identity
   unchanged, no rm/stop, plain refusal; uncertain liveness -> same; no consumers -> replaced as now.
C2 (LOW) A proxy CoCoLo created itself whose create-time read-back failed stays 'created' with no record and blocks the name for good
   (u17c-fix2.diff:313-315, :187-192). The refusal message names the container and the exact owner step to clear it; STATUS records that
   real-engine read-back compatibility is U19 work.
C3 (LOW) The upgrade alert text suggests tampering: say plainly it is a routine replacement after a CoCoLo update.
