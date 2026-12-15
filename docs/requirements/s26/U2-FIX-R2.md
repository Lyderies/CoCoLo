# U2 fix round 2 (LAST; confirm review reviews/040-s26-u2-confirm-run-20261206-201737: Codex worker + Claude verifier NOT READY)
M1 (MEDIUM) _identity_paths takes a BLOCKING LOCK_SH/LOCK_EX on the whole login-identities directory (u2-fix1.diff:378-380), reached
   synchronously from the driver step inside _stops_lock (:559 -> :523 -> :482 -> :551 -> :530 -> :283; :264). A stalled writer
   (exclusive lock held across fsync, u2-original.diff:388-407) stalls the driver and every launcher operation needing _stops_lock.
   Fix: deadline-bounded (non-blocking + short retry within a fixed budget) acquisition; on contention refuse or defer SAFELY with its
   own plain reason (never admit). Test: an independently held exclusive lock -> the driver step returns within the budget with the
   refusal/defer, and later succeeds once the lock is released (progress and recovery).
M2 (MEDIUM, missed by the worker) observe_after now runs store.bound_identity and hold_identity_mismatch (exclusive flock + 2 fsyncs)
   inside _stops_lock (:320-341); before, the hold write ran after the lock was released (u2-original.diff:267-274). Keep the token
   consumption under _stops_lock (H1 needs only that, :335) and do the hold I/O after releasing it. Test that _stops_lock is not held
   during the hold write (spy) and that H1's tests stay green.
L1 (LOW) Red evidence: STATUS-u2.md:80-94 overstates behavioural red (the final tests call new signatures). Record honestly which
   reds were behavioural and which were reconstructed; add a red for RegistrationIdentityTests (assertion FAILURE on the reviewed code).
L2 (LOW, possible) Queued register entries can be dropped on an unexpected exception: show they are kept (or re-queued) and test it.
