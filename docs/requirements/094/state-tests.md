# Owner-state refusal regression coverage

Added `OwnerStateRefusalTests` in
`packages/codex-agents/tests/test_golive_git_admission.py`. Existing tests and
production code are unchanged. These are test-only acceptance assertions for
fresh-install compatibility work, not evidence of an installer fix or activation.

## Isolation and production boundaries

Each test uses the existing `golive_native_paths.private_folder` convention: a
private temporary directory with its real path resolved. The fixture creates a
0700 temporary home, binds both `HOME` and `host_paths.account_home` to it, and
removes inherited `XDG_STATE_HOME` for the fixture lifetime. Each unsafe-path
matrix case gets a separate home. Environment and account-home patches are
restored by unittest cleanup.

State discovery, `git_admission.check_private_cwd`,
`git_admission.checked_repository`, `child_launch.runner_session_active`, and
`child_launch.refuse_native` are real production calls. The fixture does not
patch state discovery, runner-session roots, authority resolution, history
loading, refusal functions, process guards, or hooks. Explicit-authority cases
bind the same temporary default state path, with the production context manager;
they never select another authority to obtain a successful result.

The scratch repository has ordinary minimal metadata so an unrelated missing
Git directory cannot supply the expected refusal. A control with an existing
private state directory verifies both admission reads and absent-runner checks
without spawning Git or a provider. This control does not cover a missing root.

## Added cases

| Case | Required behavior |
| --- | --- |
| Group-writable `~/.local` (0720) | Both admission checks refuse; runner checks remain blocking. |
| World-writable `~/.local/state` (0702) | Both admission checks refuse; runner checks remain blocking. |
| Non-directory ancestor or state root | Both admission checks refuse; runner checks remain blocking. |
| Symlink ancestor or state root | Both admission checks refuse; runner checks remain blocking. Targets stay inside the fixture. |
| Public state root (0755) | Both admission checks refuse; runner checks remain blocking. |
| Unreadable state root (0000) | A real permission failure is established, then both admission checks refuse and runner checks remain blocking. |
| Unreadable runner-record directory (0000) containing a record | A real permission failure is established; runner checks remain blocking. |
| Active record created by real `register_runner_session` | The record remains present and named in diagnostics; Codex and Claude native runner checks refuse. No runner workload is started. |
| Missing primary admission file with surviving history witness | Both admission checks refuse under explicit authority, with both default and preview missing-state policies. The file is not recreated. |
| Missing primary state directory with surviving history witness | Both admission checks refuse under both policies. The directory is not recreated. |
| Missing explicit authority directory, without history | Default explicit-authority checks still refuse and create nothing. |

Native refusal assertions preserve the provider, runner path, stable refusal
identifier, and `counts_as_failed_start=False`, as well as the message that the
child was not started on this computer.

## Read-only invariants

Snapshots surround the checks after fixture construction or deliberate damage.
They compare directory entries, device/inode identities, modes, uid/gid, link
counts, sizes, modification/change timestamps, regular-file bytes, and symlink
targets throughout the temporary tree. Admission checks are compared separately;
runner checks are compared as a group. This covers primary history, its sibling
witness, lock files, records, saved fixture directories, and scratch metadata.
It detects observable creation, removal, replacement, permission changes and
content changes by those checks. Access times are excluded because reading can
update them. Permission-denied nodes are compared by their available metadata
and the permission-denied observation; their inaccessible contents cannot be
snapshotted while unreadable. Permissions are restored only during cleanup.

## Validation and limits

No tests, lint, registry commands, installs, staging, or commits were run by this
builder. Execution and validation remain with the primary. The cases above
describe added assertions, not passing results.

Unreadability tests explicitly skip uid 0, which can bypass mode-000 permissions;
they require a non-root POSIX test process. They use real permissions rather than
mocked I/O failures. Foreign ownership, ACL-specific denial, concurrent mutation,
and cross-process authority isolation are not covered by these additions.
The tests follow the existing module's convention of running outside an already
bound host admission-authority context.

No successful missing-root behavior is asserted, including preview behavior with
neither primary nor witness. That policy awaits the independent decision. The
tests do not exercise installer application, recovery/re-trust, live providers,
containers, services, credentials, or activation. Fixture setup writes only its
own temporary files; the real owner's state is never selected.
