# U2 fix round 1 (review reviews/040-s26-u2-review-run-20261206-193758: Codex worker NOT READY; Claude verifier confirms with
# corrections. The verifier's severities win.)
H1 (HIGH) observe_after is not final (u2.diff:267-275): after a mismatch the same run can later be reported admitted, and the reverse
   (admitted then mismatch) also works (test u2.diff:943-951); D-U0 logins requires no double settlement. Keep ONE decision per run token
   under _stops_lock; identity_mismatch is final; any second observation for a decided token is refused (or returns the first decision
   unchanged) and never promotes. Consult the store's hold state too. Tests: mismatch-then-admitted, admitted-then-mismatch, repeat calls.
M1 (MEDIUM) A login bound to account A but observed as B passes registration (admit_dispatch only checks "has some identity",
   u2.diff:224-239) and is refused later at `observing` (u2.diff:549-557). GL-ID-1: "refused before registration, with no slot or
   capacity taken". Primary decision: (a) PREFERRED: obtain the admitted account's identity (the provider_identity record the account
   service already holds for the selected account) before registration and compare there; (b) ONLY if (a) is impossible with the data
   available before registration: refuse at the earliest point and PROVE with tests that no run slot, reservation, lease, claim or charge
   remains (capacity counters unchanged), and record it as a requirement deviation in STATUS-u2.md with the reason, for the confirm review
   to judge. Test with two distinct valid identities.
L1 (LOW) The fixture stand-in (tests/login_identity_support.py, u2.diff:623-629) rebinds every login to each incoming observation and
   clears holds: bind ONE fixed fake identity and have the fake provider report it, without rebinding on observation. The observe_on_admit
   wrapper replaces admit_dispatch (u2.diff:631-635) so DispatchTests' before-create check always passes: make it call the real check.
L2 (LOW) test ...refused_before_registration only covers unbound/held (u2.diff:827-830): add the bound-but-different case (M1).
L3 (LOW) hold and bind are not locked against each other (u2.diff:470-507); bound_identity creates a folder on read (u2.diff:463-466);
   _bound is never cleared (u2.diff:213-215): lock them together, make reads side-effect free, clear decided tokens (keeping H1 final).
