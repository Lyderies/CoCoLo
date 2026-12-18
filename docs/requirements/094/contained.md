# Trusted Codex home outside the contained request

`CodexAdapter.prepare_container_bridge` checks the selected login's personal
instruction metadata before binding a plan. A reserved admission uses its
`selected` Login and validates its live writer; configured preparation checks
the configured login path in the current runtime. Missing, invalid or unsafe
homes remain refused. The bridge request contains only bridge arguments, stdin
and workspace, with no `_codex_home` owner field.

`LoginStore.start` passes its validated selected path separately through the
Codex command builder's keyword-only `container_home` argument. The builder
checks that home and rejects `_codex_home` supplied in a request. The existing
shared bridge validator is unchanged. The final `child_launch` check still uses
the actual selected login before the transport receives a plan. The host path
is not added to the container argv, stdin or environment. S26 account binding,
the native bridge guard, S47e isolation and activation blockers are unchanged.

The two named S26 fixtures retain their original assertions. The intercepted
bridge fixture now obtains its command through `LoginStore.start` with an inert
boundary. The mapping fixture supplies its disposable trusted home separately
and additionally checks that owner fields are rejected for both providers.

## Remaining contract and fixture limits

Work stops at this bounded integration correction. Existing out-of-scope
fixtures still encode the old owner-field contract and have not been changed:

- `test_s47e_acceptance.AcceptanceTests._selected_container_home` asserts
  `request['_codex_home']`. That assertion conflicts with keeping trusted home
  selection outside the request; it is preserved, with no skip or workaround.
  The reserved and configured preparation cases therefore cannot both pass
  their existing clean-home payload assertion under the corrected boundary.
- `test_s1_child_launch` and `test_s20_logins` also call the command builder
  with `_codex_home` in a request. Their fixtures would need a separately
  supplied disposable selected home, preserving all launch assertions.
- `scripts/probe_s26_container.py` overrides `container_command(request)`.
  Its override and the intercepted dispatch in
  `test_med3_probe_binds_real_bridge_plan_through_owned_dispatch` would need
  to forward the separate trusted `container_home` keyword. Neither is changed
  here; no compatibility path accepts a request-supplied home.

Any wider provider interface or acceptance-contract reconciliation is left to
the primary. No tests, lint, registry checks, installs, staging, commits or
activation were run in this builder checkout. No real accounts, owner state,
credentials, services or other checkouts were used.
