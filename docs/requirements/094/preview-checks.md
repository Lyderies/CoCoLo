# Independent installer preview and history checks

`tests/test_install.py:ReadOnlyPreviewTests` adds independent child-process
coverage. No existing test or assertion, including the original fresh-home
requirements, is replaced or relaxed. Production code is unchanged.

Each test has a new canonical temporary base, a disposable `HOME=B`, and an
explicit absolute `XDG_STATE_HOME=B/.local/state`. The child environment follows
`FreshHomeInstallerTests`: system PATH, isolated Git configuration and fixture
identity, fixture TMPDIR, and no inherited CODEX_HOME or provider/session markers.
Fixture Git preparation runs in its own isolated interpreter. Installer checks
invoke the actual `scripts/install.py` CLI in another isolated interpreter with
`-I -B -S -X pycache_prefix=/dev/null`. No hook is removed or mocked. The class
skips if the existing trusted hook-interpreter selection finds no usable Python.

Before each CLI operation, the tests snapshot the entire disposable home and
project, including `.git`, empty directories, symlink text, and exact file bytes.
The snapshot also includes type/mode, uid/gid, device/inode, link count, size,
mtime and ctime. It does not follow symlinks; paths and resolved destinations must
remain inside the temporary fixture. An unrelated hidden home subtree contains
retained bytes, an empty directory and a link. Atime is excluded because reading
can update it. Snapshots are compared even if starting the child fails, and home
and project preservation have separate subtests.

| Fixture | Independent requirement |
| --- | --- |
| Whole default state chain missing | Preview preserves the complete home and project, leaving `.local` absent. |
| Corrupt primary, valid empty witness | Preview preserves both trees and both exact history files. Separate apply coverage requires exit 2 and structured refusal, with the same preservation checks. |
| Corrupt witness, valid empty primary | The reverse corruption direction gets its own preview and apply tests, preserving both exact history files. |
| macOS legacy-only root | Actual installer preview preserves both trees and leaves the default `.local` chain absent. |
| macOS legacy and default roots both present | Actual installer preview preserves both roots and the entire home/project. |
| Invalid absolute XDG under a public home folder | On a disposable non-repository target, the installer must exit 2 with structured `ok: false`, `applied: false`, the exact fixed XDG refusal diagnostic, and empty stderr. Both trees remain unchanged. |
| macOS production owner lookup | A separate child invokes production `attest.owner_tool(['projects-file'])`, requires exit 0 and the exact legacy installer lookup path, preserves both trees, and leaves `.local` absent. |

Preservation checks run before output parsing and exact outcome assertions.
Preview exit status and error categories are observations only in this new
class: a read-only refusal or traceback cannot be mistaken for a successful
preview, but does not invalidate independent no-write evidence. The existing
fresh-home tests retain their exact preview success/refusal requirements. Apply
corruption tests retain an exact exit-2 refusal requirement; an unexpected exit
or malformed output fails that requirement after preservation has been checked.

Each completed child emits its test method name and a scrubbed diagnostic containing only numeric status,
whether stdout was a JSON object, boolean/null `ok` and `applied`, and matched
fixed error categories. Categories come from actual error/refusal fields and
stderr, not from the fixture's intended failure. In particular, an authority
error is not reported as corruption just because the input history is corrupt.
Unrecognized error text is withheld. Raw reports, stderr, absolute paths and
history bytes are not printed by the new diagnostic/assertion helpers. Exact
history comparisons use fixed failure messages rather than byte diffs.

The invalid-XDG test uses a target with no `.git`: receiving the exact structured
location error instead of a Git/admission error or traceback proves the tested
CLI's diagnostic precedence before its ordinary guarded Git target check. This
is a black-box precedence check, not an instrumented count of Git subprocesses.
The report's ordinary target field is not required to be redacted; the tested
error string is fixed and contains neither the temporary base nor home. The
emitted test diagnostic omits the target field entirely.

The legacy selection proof uses the production non-installing owner command
through a small Python CLI shim, not an installer apply and not the interactive
attestation entry point. A private legacy `installer` folder is supplied as
fixture data; no ownership record, learning ledger, admission authorization or
signer is manufactured. Exact lookup output proves that command selected legacy
over the absent default root. It does not prove that installation, migration,
registration, client access or service startup would succeed there. macOS cases
skip on other platforms.

These checks detect persistent filesystem changes within the two snapshotted
trees. They do not detect a transient write fully restored before the snapshot,
extended attributes/ACL changes, or effects outside the fixture; isolation and
the selected command paths are the boundary for those effects. The valid history
fixtures are empty schema-valid files, not signed or populated histories. No
recovery, re-trust, activation, service, client or signer workflow is exercised.
An exit-2 refusal in a corrupt-history fixture proves refusal and preservation
for that input; it does not prove the history parser was reached if an earlier
authority or admission check refused first. The observed categories expose that
distinction without requiring or inventing an owner authorization fixture.

Builder validation on 2026-12-12 was source review only. No tests, lint, installer
commands, owner lookup, staging or commits were run. Consequently no runtime
status, error category or passing result is claimed here; the primary owns test
execution, lint, registry updates and commit. In particular, original strict
preview failures, if any, remain outstanding rather than being changed to pass.
