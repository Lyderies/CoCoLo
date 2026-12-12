# Early wizard state wiring (D1413 / D1412)

`Wizard.run_steps` now settles legacy records before `step_checks`, scratch
creation, Git, client sign-in probes, project selection or installer preview.
This covers the ordinary terminal, Configure, answers-file and engine wizard
paths. Missing, failed or malformed legacy reports refuse. Unsafe records and
invalid signer digests refuse before asking; declining or cancelling the move
stops before requesting an effect.

The existing fingerprint/mismatch review supplies the exact signer digest to a
wizard-private in-process owner operation. It is not a new attest command,
helper entry point or orchestration CLI command. The operation preserves the
registration entry's admission context and runtime/session/root checks and
validates the clone's collector runtime. It checks the reviewed signer digest
again, then uses the existing `legacy_ledger_schema_behind` preflight and
`migrate_legacy_state`. That runtime function still owns the maintenance lock,
drained collector stop, writer lock, SQLite backup, staged-copy checks, signer
recheck, publication, retained old copy and failure reconciliation. No copying
or migration algorithm was added to the wizard.

An older ledger returns `ledger_upgrade_required` on the first move request,
before preparing parents, stopping the collector or moving records. The wizard
then asks the existing separate upgrade question. Declining does not retry.
Approval retries once with the identical reviewed digest and `--upgrade-ledger`.
This flag permits moving the older records; actual schema upgrade remains in
the existing update/registration paths, with their existing backup protocol.
No project is registered early. Upgrade consent and the moved-aside path survive
project-attempt resets; collector registration neither repeats the successful
move question nor drops the old-copy report. A failed or interrupted move is
reported conservatively by the engine as possibly changed, rather than as an
untouched project-only failure.

The Install screen now discloses private state preparation and that empty
folders may remain if a later installation check refuses. Ordinary Set up asks
the Install question explicitly instead of auto-accepting it as an implied
pause. Configure already asks it; the engine retains its preview-bound answer.
The existing explicit `--answers` installation and update invocations retain
their scripted choices. No additional folder question was added.

Production preparation remains the installer's existing
`operate("install", apply=True)` call to `_prepare_owner_state`, before its
guarded target checks. The wizard does not prepare state on startup, preview,
verify, status, cancellation or refusal. The helper's existing freshness,
history-witness, competing-root, private-parent and ownership checks are
unchanged. Preparation creates directories only; normal install effects own
their later records. Process, session and Git admission guards were not relaxed.
The pre-install read-only checks still precede the Install choice. If those
guards refuse a fresh home, this change leaves that path closed: initialization
is not moved onto startup or preview to get past the refusal. The fresh-choice
observer cases alone do not establish that a complete fresh-home wizard run can
reach Install under the production guards.

## Separate reviewed installer boundary

Engine `reviewed_run` and the direct `--reviewed-install` entry do not use
`run_steps`. Their adapter contract exposes only authoritative `inspect` and
`install`; it has no signer-review/upgrade question before inspection, nor a
disclosed Install choice before the first project check on a fresh home.
Script approval and reviewed-build approval cannot stand in for those choices.
Both entry points therefore refuse legacy, unknown or missing private state
before calling the adapter's inspector. Existing reviewed-build, owner-script,
control-project and gate checks still run for existing state. No normal-install
fallback was added. Enabling these closed cases requires a trusted adapter
contract that orders the existing owner choices and state preparation before
its first guarded project effect. That prerequisite is outside the named files;
ordinary setup supplies the supported route in the meantime.

## Builder handoff

Only the six assigned files were edited. No tests, lint, registry work, setup,
installation, migration, activation, staging or commits were run. No installed
state, credentials, services or other checkout were touched. Primary owns the
14 `EarlyOwnerStateTests`, existing wizard/installer/migration regression checks,
lint and acceptance. Source review is not a passing test result. The observer
cases do not establish real maintenance, backup or crash-recovery behavior;
those remain responsibilities of the existing runtime migration checks.
