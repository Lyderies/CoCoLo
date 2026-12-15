# Instruction-check fixture isolation

The accepted instruction checks need a usable owner-state directory even when
their process boundary is intercepted. The permanent native session guard must
be able to establish that no runner session exists; a disposable home without
state does not establish that absence.

`isolated_owner_state` in `test_s1_child_launch.py` uses the fixture's real,
resolved temporary directory as its account home. It creates `.local`,
`.local/state` and `.local/state/codex-agents` with mode 0700 and isolates
`host_paths.account_home`. It sets `XDG_STATE_HOME` to an empty value so inherited
state overrides cannot redirect the guard. The production guard resolves and
checks those real directories and the absence of runner-session records. No
guard function, hook or refusal is replaced or suppressed.

The four instruction-check modules share this setup. The launch inventory and
production child-environment inventory also scope it around their existing
temporary-directory fixtures, so direct callers receive the same isolation.
The production environment inventory explicitly sets temporary `HOME` and
`CODEX_HOME`; the Claude runner plugin process-boundary check also has a private
temporary account state. Cleanup belongs to the temporary-directory fixtures.

The instruction-file inputs and every assertion remain unchanged, including
missing and empty files, unsafe homes and explicit refusals. Login policy,
client ranges, client pins and launch digests are unchanged. Distinct contained
bridge cases are outside this change and remain unresolved, as do any existing
pin or version-digest mismatches.

No tests, lint, registry operations, staging or commits were run by this builder.
Only source and diff inspection was performed; primary validation must establish
whether all eight reported `NativeLaunchRefused` fixture issues are resolved.
There is no runtime pass claim and no further builder fix round.
