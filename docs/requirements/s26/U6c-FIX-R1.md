# U6c fix round 1 (first review reviews/040-s26-u6c-review-run-20261206-220700: Codex worker + Claude verifier NOT READY).
# U6c will be rebased again onto U6a after U6a's acceptance corrections; do not edit U6a's scanner internals here.
H1 (HIGH) Per-run input isolation not enforced (u6c.diff:368-373, :390-391): bridge_input may be any folder under the share root, so
   R/bridge-inputs holding run-one and run-two is bound at /run/cocolo/input. Bind bridge_input to a trusted current-run staging
   identity (derived from the run's own record, not a caller path): refuse its parent and any other run's leaf. Tests: the parent folder
   refused; another run's leaf refused; the current run's leaf planned.
M1 (MEDIUM) Owner home never excluded (u6c.diff:318-331, :369-372): add the owner's home (from the password database, not $HOME) to the
   private locations, refusing it, any ancestor of it and inode aliases as the share root or a planned source. Test with state and
   scratch OUTSIDE home (so the existing checks cannot hide the gap).
M2 (MEDIUM, verifier) Workspace not tied to the store's project (u6c.diff:370, :390): derive or check /workspace against the project
   registered in the store; refuse another project's workspace and the parent of all workspaces. Tests for both.
M3 (MEDIUM) Reds prove only a missing API (u6c.diff:508-510; STATUS-u6c.md:63-64): keep the planner callable and show a behavioural red
   for each safeguard (remove the check -> its test fails), including fixtures where state, store or scratch sits under or contains the
   share root while workspace and inputs stay valid (u6c.diff:578-585 cannot go red today). Record each red and green in STATUS.
L1 (LOW) private_scratch comes from the caller (u6c.diff:359-360): check it is the bridge's real control parent, or derive it.
