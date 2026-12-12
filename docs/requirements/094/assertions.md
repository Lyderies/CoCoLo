# 0.8.94 release bookkeeping (D126)

- Package VERSION: `0.8.93` -> `0.8.94`. The first merged run reported stale
  runtime release assertions after S26 integration changed the working-tree runtime.
- Runtime identity: `0.8.93` / `2992f9789ef51d782c0cec79927c94d2639c1fc74bd605586ae6b5dcbf9178fe`
  -> `0.8.94` / `4a8599d647a0e2c27910a2e023bfff1dd9dfe2b416133dc7f4ac039a0789dcb7`.
  The new digest was measured directly from all 320 working-tree `RUNTIME_FILES`
  with `runtime_files.runtime_digest`, reading each file's exact bytes from
  `packages/codex-agents/native-package/.codex/orchestration/`.
- Appended the 0.8.94 release record; every previous entry, including 0.8.93,
  remains unchanged. Current-version and latest-two expectations now identify
  0.8.94 and `[0.8.93, 0.8.94]`. Explicit 0.8.93 digest preservation assertions
  were added alongside all existing historical digest pins and assertions.
- Current takeover-floor fixtures: `0.8.93` -> `0.8.94`, because the current build
  writes its package version as the floor. Historical release and predecessor
  expectations remain unchanged.
- Existing staged and unstaged integration edits, including the transport
  regression and upgrade setup, are preserved. No runtime, activation, inventory
  or policy edits are part of this bookkeeping change.
- Containers remain off. No live or install claim is made. No tests were run;
  the primary runs native tests separately. No staging or commits were performed.

## Trusted container home caller alignment

- Acceptance correction is scoped to the integrated red baseline of 337 cases
  (12 reported errors); this builder did not rerun that baseline.
- S1 container observation and negative-control builders:
  `container_command({'prompt': 'fixture', '_codex_home': home})` ->
  `container_command({'prompt': 'fixture'}, container_home=home)` for Codex.
  Claude receives only the prompt request, with no home key or keyword argument.
  The same existing temporary home is selected; all launch-property assertions
  and missing-ignore-flag negative controls remain unchanged.
- S20 expected-command assertion:
  `assertEqual(adapter.container_command({'prompt': 'hello', '_codex_home': str(login.path)}), plans[-1].command)`
  -> `assertEqual(adapter.container_command({'prompt': 'hello'}, **container_options), plans[-1].command)`,
  where `container_options` is `{'container_home': login.path}` for Codex and
  `{}` for Claude. Exact equality with the complete planned command is retained.
  These caller spellings keep trusted home selection outside the request, as
  required by the shared bridge validator's rejection of owner fields; no
  assertion is weakened or removed.
- LoginStore now has one directly bound `adapter.container_command` call site
  for both providers, with the selected Codex home supplied by conditional
  keyword arguments. Login selection, identity validation, guards, lease
  handling, and the child-launch boundary are unchanged. S47d's single-site
  inventory expectation and all S47e assertions are unchanged.
- The probe adapter accepts the keyword-only `container_home` and forwards it
  only to Codex's installed adapter. It does not inspect home contents or handle
  private data; its sign-in refusals and executable substitution are unchanged.
- No tests, lint, provider or container execution, activation, staging, commits,
  or installs were performed. The primary handles validation and release work.

## S47e selected-home acceptance correction

Only `test_reserved_container_preparation_checks_the_mounted_home`,
`test_configured_container_preparation_checks_the_mounted_home` (through their
shared helper), and `test_container_login_mount_wins_over_process_home` change.
Their names and requirement decorators remain intact. The historical names
refer to the selected login home; S26 no longer mounts that home in the child.

| Previous assertion or setup | Replacement and rationale |
| --- | --- |
| Reserved setup called `admit_dispatch` without an account fingerprint and indexed the admission as a tuple. | Use S26's existing `fixture_bind_identity` with its disposable `PLACEHOLDER` account before real admission, assert the stored binding, pass that fingerprint to the unpatched admission method, and read `.selected`. This satisfies the actual account-binding contract rather than substituting admission policy. |
| Reservation was followed by configuring `other`. | Retain that change, create the distinct disposable `other` home, and assert its path differs and configuration names it. The checked home and final `plan.login` must still be exactly `codex` / `reader` / the reader path. |
| Preparation success used `assertIs(result, True)` and `prepare.assert_called_once()`. | Keep the exact `True` assertion and require the one preparation call to contain the exact ticket, adapter, original bridge request and workspace. Snapshot the supplied argv tuple, `b'task'` bytes and workspace before preparation. |
| Dirty selected home named its `AGENTS.md` and made no preparation call. | Retain both assertions and add that the real registry still has no provider plan and the inert boundary has no calls. Keep a clean process home for this case and an unsafe process home for the clean selected-home success case. |
| Prepared request contained `_codex_home == str(selected.path)`. | Require `_codex_home` absence, exactly `{'bridge_argv', 'bridge_stdin', 'workspace'}`, no `prompt`, exact equality to the original request, and an exact `bytes` stdin type. Assert equality again after launch planning and exact planned stdin bytes. No host or login home is inserted into the payload. |
| Prepared launch asserted `boundary.call_args.args[0].mount[0] == str(selected.path)`. | Require one inert boundary call, exact `plan.login` provider/name/path, `plan.mount is None`, and `SETTING` in the final command. A wrapping spy requires the real `adapter.container_command` to receive exactly the unchanged bridge request and `container_home=selected.path` once. Home selection stays on the trusted side of the boundary. |
| Standalone success asserted one boundary call, mount source path, and `SETTING`. | Retain one call and `SETTING`; replace mount indexing with `mount is None` and exact `plan.login` provider/name/path. Wrap the real command method and personal-instruction check in both directions: assert the exact trusted home keyword and `CODEX_HOME` check. Dirty refusal still names the selected `AGENTS.md` and has no boundary call. |
| Standalone supplied only `{'prompt': 'task'}` without a payload snapshot. | Preserve that original prompt and snapshot it before each attempt. Require exactly `{'prompt'}`, `_codex_home` absence, unchanged values after either outcome, and exact prompt-derived stdin on success. Bridge payloads retain argv/stdin/workspace and have no prompt key; standalone payloads remain prompt-only. |
| Successful leases were finished after `start`. | Finish them in `finally` and assert they are inactive afterward, including the reserved writer. Retain launcher cleanup for admissions and the existing zero engine `create` assertion for both bridge tests. |

Limits: these are disposable-home acceptance tests with real tickets, registry,
journal, identity binding, admission, command construction and login leases.
The existing fake launcher remains the bridge fixture; no new policy mocks or
patched admission are introduced. The standalone test uses its original
disposable LoginStore and intercepts its sole run boundary. No provider,
credential transport or container executes, so these assertions do not prove
live proxy authentication, engine mount behavior or activation readiness.
No tests, lint, mutation checks, registry updates, staging, commits, installs or
activation were performed by this builder. The primary owns those checks and
the mutation proof. No production code or other test assertions were changed.

## First-entry test fixtures

Retain the full-tree equality assertions in the fresh Set up continuation and
the manually invoked status path. Exercise them with HOME distinct from the
synthetic account root. Check both trees. Previously the two locations were
identical, so the required per-project bytecode safety marker contradicted the
whole-home comparison. Matching-home coverage is retained in two additional
cases. Require the exact marker and all ancestor modes before status and apply,
unchanged unrelated files, no project changes and no learning state creation by
status. The installer observer stops before applying changes.

## Legacy display test and terminal proof

In StateRootTests the old assertTrue and assertFalse on a direct
legacy_state_report()["match"] call now check report["match"] on the same
call, saved once per fixture so the two exact display values can also be
checked. Both outcomes remain required. The generator availability skip is
gone because both fixtures use fixed public data. The real terminal test
retains every existing assertion and its independent disposable verifier.
Only this case prepares its own empty private default directory chain,
matching the existing disposable HOME and XDG_STATE_HOME used by drive.
No production selection or verification change.

## Fresh wizard terminal entry

Previously the first-screen quit test waited for supported client names and
signed-in plan and login before pressing q. Those same two expectations now
run in the adjacent real terminal case immediately after explicit Set up.
This follows the approved early preparation order. They passed before the
quit case changed. Both cases require the setup identity, confirmed quit,
status 130 and working-file cleanup. The quit case still requires an empty
home after exit and now checks it before quit too. The positive case also
checks a pristine home before consent and a private empty directory chain
after checks. Both methods are in the real terminal inventory.

## New stopped-collector observation

The initial additional test expected every non-database file, including
collector.lock, to retain its original bytes in the active destination.
The state-copy contract explicitly excludes this lock and recreates it on use.
Now require all three transient locks absent before backup and distinct
collector.lock bytes after startup. Keep the archived bytes and inode checks,
fresh destination inode and private mode checks, and exact comparison for
every durable non-database file. The older running-collector test is unchanged.

## D1425 two approvals before movement

The old terminal flow expected two registration calls after committing the
project, first without upgrade and then with both upgrade and move digest.
Now require both real early move attempts with the original reviewed digest,
the first without upgrade and the second with it, unchanged source before
approval, no registration before movement, exactly one preserved archive,
and one later registration with upgrade and without another move. Keep the
existing upgrade-copy, move-once and collector-ready messages. Refusing the
upgrade or changing the displayed signer file must stop without movement.
The terminal still uses the original registration stand-in, now without a
synthetic move result. This covers the visible path and forwarded consent.
The state-location registration test remains required for an actual upgraded
ledger with a checked backup. The PTY fixture alone cannot establish that.

## D1425 straight setup refusal

1. Keep the macOS condition, planted legacy records, disposable project and
   original `FAKE_REGISTER` / `FAKE_ATTEST` inputs. Keep the inherited straight
   driver and its real wizard, legacy report, terminal, operation observer and
   guards. No helper or driver changes, answers file, automatic consent,
   report replacement or guard override are introduced.
2. Replace the old pre-move walkthrough (`Everything looks good`, Continue,
   project choice, operational-checks path, Set up, provider choice, review,
   Commit now and commit consent) with expectations for the exact mismatch
   warning, the existing move question and `No, leave them where they are`.
   Only then send Down + Enter, the existing explicit refusal. There is no
   earlier key input. D1413 requires this decision before checks and guarded
   project/provider effects, so continuing through that former walkthrough
   would violate the case's refusal contract.
3. Keep the move-question expectation. Strengthen the unchecked
   `finish(timeout=90)` to require exit status 1 with the same timeout, after
   explicitly observing `Setup stopped: old records were not moved.`. Replace
   the obsolete late-summary substring `old records not moved` with both full
   early-refusal messages: `The old records were not moved, so the collector
   was not registered.` and `Setup stopped: old records were not moved.`.
   Require the mismatch warning to occur before the refusal message in the
   transcript. Warning and question must both be observed before answering;
   their relative rendering order is not changed or assumed.
4. Retain all former substantive screen checkpoints as negative assertions
   after refusal: `Everything looks good`, `Project path`,
   `Path to operational-checks.json`, `Set up (recommended)`, `Codex children`,
   `Looks right` and `Commit now` must not appear. Project selection is now
   checked for absence through its prompt rather than performed. The checks
   file is still created by the existing project fixture but is never sent.
5. Add a local no-follow snapshot of the whole disposable HOME and project
   after fixture preparation. Require equality at the unanswered prompt and
   after exit. This includes legacy source records and their exact bytes,
   empty directories, entry names, link targets, device/inode identity, modes,
   owner/group, link counts, sizes and modification/change times. Access times
   are excluded because reading the report and snapshot can update them.
   Project snapshots include `.git`, so installation, persistent project
   writes and commits cannot silently pass. Whole-home equality also detects
   renamed source records or a moved-aside copy.
6. Require `.local` to be absent using `lexists` before start, before the
   refusal and after exit. This rejects a destination, partial parent chain
   or dangling link at that location. Require the existing operation log to
   contain neither `move-reviewed-state` nor `learning-register`, so even an
   attempted operation without durable changes fails.
7. Preserve the original registration-log loop and its exact anchored regex
   unchanged: the sole allowed entry remains the isolated clone CLI's
   `provider-observe --provider claude --project-root <this project>` current
   signature check (decision 37). Empty logs remain allowed; no new entry,
   registration, service start or move allowance is added. This allowance
   does not require a provider check on the early-refusal path.

## D1425 delegated wizard cases

The two real direct-driver methods previously navigated to register before
the move question. They now assert no writes or registration at that early
question and on decline. Approval still requires owner display, project and
commit steps, registration and ready status. Check the exact reviewed
--move-legacy-state digest at the single real move instead of the later
registration, verify the archive and published signer, and forbid another
move or upgrade flag on registration. The later test reply no longer claims
a simulated move. The fixture signer is private to the disposable home.

## Existing state with both history files

The provisional preview test expected refusal even on a file plan. The
installer checks admission on apply. With one malformed history and its
counterpart present, preview must return a successful plan for both packages
without applying it. Apply must refuse explicitly with status 2. Exercise
both directions and compare both history files and both complete trees even
if an outcome assertion fails. Separate orphan-witness, admission and
session refusals remain required. No production change.

## Driver previews with an active project service

The CLI preview and the serving project host must be different processes,
as they are in an installation. Keep the same project, owner state, bundle,
fake tools and assignment. Preserve the prohibition on opening the ledger
inside the preview and retain the service's strict admission policy. Do
not reset process-wide authority, stub validation, or change production.
The existing LifecycleBoundaryTests preview and both inherited L6.2
uncommitted-path cases fail before reaching their checks on the joined
candidate. Acceptance requires all three, the Git admission and release
guards, and a complete project driver run with no omitted errors. Full
reply replay is a separate gate.

## RS-B-B4m-2 service replay prototype

The existing three driver groups still exercise the same 42 modules. The
outcomes group has two independent parts so the long project driver can run
alongside its peers. At most three interpreters run driver suites at once.
Each has separate temporary state and fake tools. The original recorder
still classifies each observed reply, including the billing override and
the synthetic exclusion. The coordinator retains every observed field set
and every failed group. An incomplete replay invalidates every selector.

The release requires a complete capped run, comparison of attribution and
test identities against bounded controls, and independent confirmation of
process cleanup. A successful coordinator test alone cannot establish these.
