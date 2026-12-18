# Early owner-state wizard regression (D1413 / D1412)

Added `EarlyOwnerStateTests` in `tests/test_setup_wizard_steps.py`. Production
code and every existing test and assertion are unchanged. These are acceptance
assertions for the next writer, not evidence that the early move is implemented.
No tests, lint, registry commands, installs, activation, staging or commits were
run by this builder. The primary owns execution and acceptance.

## Control flow and effect boundaries

The early-move cases construct the real `flow.Wizard` and call its real
`run_steps`. They do not replace step methods, consent methods, runtime matching,
state validation, admission, process guards, hooks or cancellation handlers.
The terminal is a real `Terminal` writing to a string buffer. Its menu input and
pause are scripted; rendering remains real, including the signer-review text.
The report deliberately names different reviewed and current fingerprints, so
consent must follow the existing mismatch warning rather than silently treating
the records as already trusted.

The established `effects.legacy_report` seam supplies a Mac-style report from
fixture records. This tests the wizard's response to safe/unsafe reports and
invalid digests, not the report producer's filesystem safety checks. No real
public or private owner key is read or generated. The signer bytes are inert
test text. The synthetic report makes the ordering tests platform independent;
it does not change platform or account-home discovery.

The established `inproc.hook(kind, argv, source)` observer supplies effect
replies. The early operation must carry the existing
`--move-legacy-state <reviewed digest>` approval. The observer deliberately does
not pin a new command name: the implementation writer must expose the existing
signer-reviewed move through an owner operation without running a guarded
project/provider subprocess first. It may not silently reinterpret this as an
unreviewed folder creation. `--upgrade-ledger` and `ledger_upgrade_required`
retain the existing two-question protocol. The pending upgrade returns before
the fake move makes any filesystem change; a declined upgrade must not retry.
These tests pin that protocol, including one initial attempt and one approved
retry when an upgrade is required.

The observer checks the approved digest against the fixture's current signer
bytes. Success copies only the disposable legacy fixture into the default
fixture location and renames its old copy aside. This is an effect stand-in,
not a replacement migration implementation. It does not exercise maintenance
locks, collector shutdown, SQLite backup, staged-copy validation, concurrent
mutation during copying, rollback, or crash recovery. Production migration
tests must continue to cover those properties. No observer call falls through
to its `source` callable.

`Terminal.call`, `Terminal.run_cmd`, and in-process requests that could reach
project/provider processes stop at a sentinel. Refusal tests fail immediately
if any such request occurs. Success must reach that boundary after consent and
the completed move. `git_executable` supplies only a program name; no Git is
started. A local `Popen` refusal catches accidental process escapes; it makes no
runtime guard return success and does not remove audit hooks.

The duplicate-consent case first drives real startup to that boundary, then
continues the same wizard through real `step_collector`. It supplies actual
release runtime bytes and the current version manifest inside the disposable
project, so the installed-runtime comparison remains real. It stops at the
registration observer before registering anything or starting a service. The
move question and move operation must each have occurred exactly once across
both phases. The test does not drive the intervening provider/install steps or
prove persistence of consent across a separate wizard process.

## Isolation and preservation

Each case allocates a canonical temporary base with a private home, separate
project and scratch folder. The environment is replaced for the fixture's
lifetime with HOME, an absolute XDG_STATE_HOME inside that home, and a minimal
PATH. Inherited credentials and CoCoLo activation settings are absent. No
account-home override or state resolver override is installed. Every fixture
path, the default destination and the retained old copy lie inside that base.
The real bytecode-record policy sees a HOME different from the account home;
it is not patched to disable a record check.

Refusal snapshots cover the entire fixture home and project, including empty
directories, entry names, modes, ownership, device/inode identities, link counts,
sizes, modification/change times, exact regular-file bytes and link targets.
They do not follow symlinks or compare access times. The whole `.local` chain
must remain absent: a second competing state folder or partial bootstrap cannot
pass simply because the destination leaf is missing. Scratch logs are outside
the snapshotted home/project and are permitted working output. For the signer
change case, the simulated outside edit at the consent prompt becomes the new
snapshot baseline; subsequent wizard effects must preserve those changed bytes.

## Test names

All names below are methods of `EarlyOwnerStateTests`:

- `test_approved_move_precedes_the_first_guarded_project_or_provider_effect`
- `test_declining_early_move_leaves_both_locations_and_project_untouched`
- `test_cancelling_early_move_leaves_both_locations_and_project_untouched`
- `test_unsafe_records_and_invalid_signer_digests_refuse_before_guarded_effects`
- `test_signer_changed_after_consent_refuses_without_a_competing_folder`
- `test_declining_required_upgrade_keeps_the_approved_move_undone`
- `test_required_upgrade_is_approved_before_move_and_before_guarded_effects`
- `test_successful_early_move_is_not_offered_again_at_collector_registration`
- `test_fresh_startup_without_a_setup_choice_creates_no_private_state`
- `test_fresh_explicit_install_choice_can_create_private_state_at_the_installer_effect`
- `test_fresh_install_preview_does_not_create_private_state`
- `test_fresh_verify_does_not_create_private_state`
- `test_fresh_install_cancellation_does_not_create_private_state`
- `test_fresh_plain_status_does_not_create_private_state`

## D1412 scope and handoff

The fresh cases use real wizard `step_install`, `verify_install`,
`run_installer` (the preview dispatch), `wait_collector_ready`, and startup.
At the installer observer, home and project must still match their pre-choice
snapshots. Explicit `Install now` is the only tested path that permits creation.
Its installer effect stand-in invokes the existing real
`effects.installer().OwnerState(create=True)`, closes it, and stops before any
project installation. It requires `.local`, `state`, `codex-agents` and
`installer` to be real owner-owned 0700 directories, with only `installer` in
the new state root. Preview and verify use real `OwnerState(create=False)` at
that same effect seam. Cancellation never reaches the installer effect. Plain
status supplies a ready reply and must leave the home/project unchanged.

This separates the wizard's choice/order contract from full installer behavior:
the positive test proves explicit dispatch can use the existing writer without
an additional consent prompt. It does **not** prove that production installer
application calls that writer at the correct point. Existing
`FreshHomeInstallerTests` and `OwnerStateCreationTests` in `tests/test_install.py`
own that integration and constructor coverage. The preview case dispatches the
wizard's preview operation directly; it does not drive project selection and
Git admission. Verify/status likewise cover the wizard's effect boundaries,
not the production CLI's read-only implementation.

The next writer should implement early review and the approved existing move
before startup requests the first guarded effect, preserve the existing digest
and upgrade checks, carry successful progress into collector registration, and
keep fresh read-only paths free of implicit creation. Do not change these
assertions merely to accept the current late collector-step behavior. On the
inspected source, `run_steps` calls `step_checks` first and the initial Git call
precedes the move review in `step_collector`; the early-move assertions should
expose that ordering when the primary runs them. This expected failure has not
been measured. No passing result or production readiness is claimed.
