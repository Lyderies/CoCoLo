# Registration ordering with the old collector initially stopped

`LegacyStateMoveTests.test_registration_with_a_stopped_old_collector_publishes_before_any_subprocess`
is an additional scenario in `tests/test_state_location.py`. Both prior
registration/movement tests, including the already-running collector case,
remain unchanged. This scenario does not replace their proof or resolve the
reported failure in old-collector startup.

The existing `pin_migration_runtime` prepares a genuine protected installed
runtime and disposable project. The existing `old_state` then creates the
legacy ledger, registers its project and installs the disposable owner public
key. These fixture operations complete before observation starts. The new
destination must still be absent; the legacy socket must be absent and a real
health request must fail. No collector is started or stopped to arrange that
initial condition. No owner input is requested.

The observation window surrounds real `run_cli("learning-register", ...,
"--move-legacy-state", approved_digest)` and a real destination collector
health request. Local, scoped wrappers call the original maintenance acquisition,
tree copy, SQLite backup, staged validation, rename, project registration,
shutdown and process operations. They return the original results and do not
supply simulated stop, registration, health or success replies. Process wrappers
delegate to the active fixture wrappers captured after preparation; the existing
protected-helper bootstrap, admission, guards, selection and launch behavior
remain in force. There is no global audit hook and no production change.

The asserted order is old-store maintenance, tree copy, completed real SQLite
backup, successful staged validation, publication, archival of the old folder,
destination maintenance, real ledger registration, process launch and real
collector health. Backup completion is checked against the original project
rows and a fresh database inode. The destination is absent at both ends of the
copy and backup, through validation and immediately before publication. The
publication observer verifies the actual source/destination directory descriptors
and calls the real rename before recording publication. Every observed `Popen`,
`posix_spawn` or `execv` must follow publication; at least one must occur, and
the first must also follow registration. Any shutdown request is recorded and
would violate the expected event sequence; no stop is simulated.

After publication, the real collector must answer health for the registered
project, with the runtime digest reported by registration. The report must name
exactly one timestamped archive. The archived root and original files retain
their identities; original file bytes, ownership, modes and link counts are
preserved. Destination files have fresh identities, owner ownership, one link
and mode 0600, with a 0700 root. Non-database bytes, including the owner signer,
digest key, authorization and large installer record, are unchanged. SQLite
project identity, root digest, status and original timestamps survive backup
and registration. Database byte equality is required for the archive; the live
destination is checked by rows because registration and launch recording can
write it. Staging must be gone. A second real registration must preserve the
project identity and rows, keep the same destination directory and archive,
report no further move and leave a healthy collector.

This is a stopped-collector registration integration scenario using the class's
existing disposable account/runtime location seams. It does not establish a
successful stop of an already-running old collector, resolve its startup
failure, exercise wizard consent or schema upgrade, or prove ordering inside
separate helper interpreters. Process observation covers the calling CLI's
existing launch interfaces; child-interpreter launches are outside its scope.
The fixture's earlier installation/key-generation processes are deliberately
outside the migration observation window.

Builder validation was source and diff inspection only, including
`git diff --check`. No tests, lint, registry commands, installs, key generation,
services, activation, staging, commits or agents were run by this builder.
Only this document and `packages/codex-agents/tests/test_state_location.py`
were changed in the assigned checkout. The primary owns test execution, lint,
registry, commit and acceptance; no passing result is claimed.
