# Real early public display and reviewed movement

`RealWizardDisplayMoveTests` in `tests/test_setup_wizard_effects.py` adds seven
macOS-only scenarios above the existing `RealWizardMoveTests` coverage. All four
original scenarios and their fixture remain unchanged. The new class reuses its
no-follow inventory, database inspection, reviewed-command observer and strict
movement/refusal assertions without inheriting duplicate tests.

Each scenario uses the real `effects.legacy_report`,
`attest.legacy_state_report`, public-key parser and fingerprint calculation,
`Wizard.main`, `run_main`, `fresh_entry_choice`, `run_steps`, early settlement,
`owner_tool`, `inproc.execute`, guarded `_owner_main` and runtime migration.
The in-process observer verifies the reviewed command and returns `None`, so
the actual command executes. Reports, consent decisions, launch guard,
admission, maintenance, SQLite backup and migration are not given replacement
results. Only terminal input is supplied to the real consent logic.

The cases cover:

| Display and choice | Required outcome |
| --- | --- |
| Mismatching public keys, decline | No move request; full fixture unchanged |
| Mismatching public keys, cancel | Exit 130; no move request; full fixture unchanged |
| Matching public keys, approve | Real records copied before the first later step |
| Mismatching public keys, explicitly approve | Warning displayed before consent; real records copied |
| Signers replaced after display | Real reviewed-digest refusal; changed-input baseline preserved |
| Older ledger, decline separate upgrade consent | Exact schema-6 refusal; full fixture unchanged |
| Older ledger, approve both questions | Real movement after the second request; schema remains 6 |

The menu boundary renders the real terminal and requires the exact old/current
fingerprints and match or mismatch explanation before returning the owner's
choice. Raw public encodings and fixture comments must not appear. Every
question requires an unchanged disposable home and the entire default `.s`
parent chain to remain absent. The move observer requires that display and
approval already occurred and that the first later wizard step has not run.
The separate upgrade question also requires the home to remain unchanged after
the first, refused command.

Public input is serialized locally from SSH length-prefixed strings containing
`ssh-ed25519` and exactly 32 public bytes. The old record uses `b'x' * 32`; the
mismatch uses `bytes(range(32))`. Canonical base64 encodes the complete wire
blob. The signer file is exactly `codex-agents-owner <type> <blob>\n`; the
current public file adds only a harmless single-line comment. There is no
private half, external generator, signing or enrollment. Fixed expected displays
are independent of the production calculation:

| Public bytes | Expected display |
| --- | --- |
| `b'x' * 32` | `ssh-ed25519 SHA256:lA19YOwnA8sKEBzmWH//YfBfLIamgNX1CzTbbjRJ13M` |
| `bytes(range(32))` | `ssh-ed25519 SHA256:ZkAslGjFiUHdGf/WUL8rQvkib4PTvQatUV0OUQSncCA` |

Before entering the wizard, the real report must return those exact displays,
the SHA-256 of the actual signer bytes, Boolean presence/usability/comparison
values and a formatted creation date. A full fixture snapshot must remain
identical across source preload and reporting. The wizard independently reads
the real report again; no report wrapper or report patch supplies its display.

Each short canonical temporary base contains a private disposable HOME, an
unregistered project and the real macOS legacy path. The environment is cleared;
HOME and all XDG homes point inside the fixture. Both account-database lookup
functions return a constructed disposable account, and attest's account-home
override points there. Resolver assertions establish the account home, old root,
selected owner root and default destination before reporting. No real account
lookup or credential read is needed. Bytecode writes are disabled for source
loading. `digest.key` contains fixed public test bytes. The closed SQLite
fixture has an empty `projects` table and one binary row, as in the original
move scenarios.

The real `inproc.preload()` runs before reporting and `Wizard.main()`.
The imported production `child_launch` guard must be installed; it is neither
patched nor disabled. As in the original migration fixture, a scoped `Popen`
sentinel raises on unexpected subprocess requests and a shutdown sentinel raises
if the stopped fixture tries to stop a collector. They return no fake success.
The fixture never installs `test_worker.Guard("component", ...)`: its sticky
socket prohibition would prevent the real migration's collector check and
contaminate later scenarios. No existing audit hook is bypassed or removed.
The normal integration worker remains responsible for its own layer policy.
The sentinel assertions establish no subprocess or shutdown request, rather
than claiming to exercise the production guard's process-denial branch.

Successful cases retain all original movement checks: the renamed original's
file identities and bytes, fresh copied file identities, complete entry sets,
private modes and effective ownership, the binary record and empty directory,
both databases' real quick checks and dumps, no staging leftovers, no project
rows and no collector sockets. The project and public-only `.ssh` snapshots
must remain identical; that folder must contain only the fixture `.pub` file.
Refusal snapshots include identities, types/modes, ownership, link counts,
sizes, modification/change times, symlink targets and bytes, excluding access
time. Preservation cleanups also run on assertion failure for declined/cancelled
and upgrade-refusal cases. The signer-change case registers its preservation
cleanup immediately after the deliberate edit.

## Entry boundary and limits

This exercises the real preloader and ordinary Python wizard entry body,
including its fresh-state classification and early ordering. A raising boundary
at `step_checks` prevents later provider checks, scratch preparation, installs,
registration or activation. Approved cases must reach that boundary only after
verified movement; refused cases must never reach it. No consent method or
movement method is replaced.

It does not invoke `setup.sh`, `_wizard_main`'s TTY construction and signal
setup, or cleanup. The fixture constructs the terminal and wizard directly;
`Wizard.main`'s real exit-proof wrapper runs with no pending bytecode projects.
The CLI is loaded under isolation during
fixture setup, before the full preload; already imported source modules can be
reused across scenarios. This is not a cold-process launch or an actual terminal
session. The installed launch guard remains real, but its denial branch is
outside these scenarios. No component guard is installed across scenarios.

The platform skip retains real macOS discovery rather than forcing a legacy
resolver elsewhere. The database is a copy fixture, not a complete historical
ledger or evidence of a successful schema upgrade. Live collector shutdown,
writer contention, concurrent-copy mutation, rollback/crash recovery, protected
installed-runtime session admission, authenticated history, registration and
full installation remain outside this coverage.

Builder validation is source/diff review only. No tests, lint, registry commands,
staging, commits, installs, activation, services or credential operations were
run. Only the named test file and this document were changed. Primary owns test
execution, lint, registry and commit; no passing result is claimed.
