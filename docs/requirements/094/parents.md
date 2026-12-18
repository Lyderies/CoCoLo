# Private parents for installer owner state

R1 requires every newly created state folder to be 0700. Python's
`Path.mkdir(mode=0o700, parents=True)` applies that mode to the leaf, while
missing parents use the default mode subject to the process umask. A fresh
installation could therefore create `.local` and `state` with broader access.

In `OwnerState.__init__`, only `create=True` with the selected default state
base calls the existing trusted `attest.host_paths.prepare_default_state_root`
before creating the leaf. That helper creates missing parents with mode 0700
and checks their ownership, type and writability. The default leaf is then
created with mode 0700 without recursive parent creation. `HostPathError` is
translated to `InstallRefused` at the existing state-opening refusal boundary.

The selected base still comes from `attest.default_state_root`, preserving
legacy-only selection. A selected legacy base keeps its existing creation and
verification path and does not prepare the default tree. Existing permissions
are not changed; descriptor verification and private-child checks remain in
place. Read-only construction, preview/verify, target checks, migration and
session/admission guards are unchanged. Independently held missing-root checks
are outside this correction.

This is rationale only. Tests and lint are reserved for the primary; no runtime
validation or post-fix success is claimed here.
