# F2 round 1 — suppressed note-write failure remains visible

Base: `731b59aabe8e4608e44fc329d55dedd4838b6f2b`, branch `fix/113-f2`.
Runner remains OFF. All changes remain uncommitted (Codex builder instruction).
No production code changed; one GL-ID-4 regression test and its catalogue entry
were added. Existing assertions are unchanged.

Review authority: control repository
`reviews/040-g4-f2-confirm-run-20261217-222719/vresult.json` (`not-ready`)
supersedes `result.json` (`ready-with-corrections`). This round supplies its
missing note-write-failure test, implementation/helper citations and exact red.

## Requirement and complete source chain

GL-ID-4 / BLK-13 requires learning-status to explain the skipped marker and the
owner step while preserving refusal, including when its reconciliation note
cannot be written. A missing note cannot justify inventing the stopped container.

Runtime paths below are relative to
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/`:

- `container_recovery.py:316` defines `_settle_gone`; line 346 calls the selected
  runtime's `recover_login`; lines 347–348 suppress its exception so settlement
  can continue. `container_runtime.py:2651` defines `recover_login`; lines
  2654–2657 delegate to `LoginStore.recover_container` when recovery is enabled,
  a state root exists and `login-locks` is a directory.
- `login_store.py:1003` defines `recover_container`; lines 1016–1017 document
  `ReconcileNoteError`. Line 1053 calls `_note_skipped`, defined at line 1056.
  `_note_skipped` preserves skipped locks, attempts the private note write at
  line 1089 and raises the accumulated note failure at line 1100.
- `login_store.py:1505` defines `reconciliation_steps`; lines 1523–1537 scan
  unnoted lock metadata and supply `_unnoted_step` for unsafe files. That helper
  at line 1557 names the refused login, unsafe lock and possible note-write
  failure; `_RECONCILE_HOW` at line 1541 gives the no-run check and exact deletion
  step. The missing note therefore loses container attribution, not owner guidance.
- `client_runtime.py:611` loads `reconciliation_steps` into the report;
  `client_runtime.py:694` calls `_login_attention`, whose definition at line 732
  adds steps to attention and degrades otherwise healthy status. `../cli.py:3424`
  selects learning-status and line 3426 calls `status_client`.
- Runtime enablement: `project_driver.py:653` obtains `launcher_for`;
  `container_launch.py:827` defines it, lines 832–838 return None with the switch
  off and refuse activation blockers, lines 851–855 pass the journal state root
  through `runtime_for` (line 749) into `TrustedContainerRuntime` (line 391).
  `ContainerRuntime.__init__`, `container_runtime.py:1759`, defaults
  `login_recovery=True`; line 1773 stores it. `project_driver.py:3604–3614`
  creates recovery only when that launcher exists. This is source evidence of
  the gated path; this unit never enables the runner or invokes an engine.

Test paths are relative to `packages/codex-agents/tests/`:
`test_golive_identity_markers.py:32` defines MarkerCase; lines 49–55 create the
synthetic state root, lines 57–59 plant the actual lock, lines 61–65 show
`status()` calls production `client_runtime.status_client` (only account/collector
availability is replaced). Lines 67–73 snapshot bytes/modes; lines 75–78 merely
extract the report's reconciliation list.

## Note-write failure through production settlement

New test at `test_golive_identity_markers.py:84`:
`SkippedMarkerTests.test_settle_gone_note_write_failure_keeps_owner_step_in_status`.
It enters production `_settle_gone` with the caller's death-proof precondition,
a real default-enabled ContainerRuntime and actual unsafe lock. Only settlement
collaborators are synthetic; `recover_login`, `recover_container`, `_note_skipped`
and status rendering are real. `_write_note` raises ENOSPC and is asserted called
once. Settlement completes as fenced despite the suppressed ReconcileNoteError.
No note exists; status still names the login, unsafe lock, possible write failure,
no-run check and exact owner deletion step, and puts the step in health attention.
The marker bytes remain unchanged, reservation refuses, repeated status agrees,
and status changes no bytes or permissions. Initial run: 1 pass, 0.246 s.
No production gap was found, so no red product change was required.

## Mutation red and byte-exact restoration

Existing test: `SkippedMarkerTests.test_skipped_marker_shows_owner_reconciliation_step`
at `test_golive_identity_markers.py:123`. Temporarily omitted only the call to
`_note_skipped` at `login_store.py:1053`, ran it through `tools/run-tests.sh`, then
restored the original bytes in a finally block. Mutation: 1 failure in 0.231 s.
The assertion at test line 133 compares
`('claude', 'other', CONTAINER, 'unsafe', str(self.lock))` against report fields.
Exact failing assertion text (synthetic temporary paths):

```text
AssertionError: Tuples differ: ('claude', 'other', 'cocolo-run-aaaaaaaaaaaa', 'unsafe', '/pr[82 chars]ock') != ('claude', 'other', None, 'unsafe', '/private/tmp/claude-501/[61 chars]ock')

First differing element 2:
'cocolo-run-aaaaaaaaaaaa'
None
```

Thus the fallback still supplies a step; the mutation loses recorded container
attribution. It does not produce an empty reconciliation list. Original and
restored source SHA-256 (also compared byte-for-byte):
`9180b113876984d4884cda07e65f2149da56db812ce16cb34fb3f59a9cd1cca9`.
Restored existing test plus new note-failure test: 2 passed, max lane 0.273 s.
Raw mutation output retained privately at `/private/tmp/g4f2-fix1-mutation.log`.

## Validation

All named runs use the control repository's `tools/run-tests.sh`, with its test
environment, short temporary sockets and `COCOLO_SKIP_REAL_PODMAN=1`.

Current round full F2 list plus review-verdict module: 274 tests, max lane
123.316 s, 30 failure reports, 4 skips. Failures match the previously recorded
base symptoms: 22 collector-endpoint creation failures, six mount-inspection
failure reports in DeathProofTests, activation boot identity None, and go-live
recovery process identity uncertain rather than live. The new note-write-failure
test and the existing skipped-marker test pass; no failure names the new test.
The review-verdict module reported `"metadata_errors": []`.
Raw output: `/private/tmp/g4f2-fix1-modules.log` (wrapper folder
`/private/tmp/claude-501/rt-g4f2-24102`). A requested rerun outside the sandbox
was rejected by the approval system with `approval request failed`; no native
rerun occurred. Primary native validation of this delta remains pending.
Root metadata + S1 launch metadata: 9 tests passed, max lane 21.323 s;
S1 reported `"metadata_errors": []`. Ruff check of the entire tree passed.
Catalogue regenerated twice byte-identically with the prescribed test Python;
SHA-256 `1ef6e8283bab985005c90c7f64bf832e0e097ca6a26431c1dd4c959d53c2c88d`.
Only the new test's GL-ID-4 check was added to `scripts/test-requirements.json`.
The existing module already has layer/stage/timing registrations; no new module,
requirement ID or stored shape was added.

Required `parallel_tests.py --module codex:tests.test_golive_identity_markers`
reported `"metadata_errors": []`, 37 tests in 2.232 s, six errors in existing
DeathProofTests: the component-layer audit prohibits their subprocess.Popen.
No metadata/layer policy was weakened to hide those failures. Raw output:
`/private/tmp/g4f2-fix1-metadata.log` (worker `/private/tmp/ptw46stmas/1.log`).

Earlier primary native proof is recorded in the control repository's
`reviews/040-g4-f2-confirm/native-tests.txt`: 262 codex tests and 8 root metadata
tests passed on the original docs-only base. This supersedes the old statement
that baseline native validation was pending, but does not validate the new test.

## Outgoing hand-offs

H-G4F2-1 — source: this file, Validation; primary / G4 sub-gate 4.6 must confirm
the changed test and complete module list natively (proof class: native), and
resolve or record the pre-existing component audit failures before acceptance.
Original base proof is recorded above; current delta proof remains pending.

```text
tools/run-tests.sh ~/Code/temp/g4f2 fix/113-f2 codex tests.test_golive_identity_markers tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_account_settlement_recovery tests.test_account_settlement_driver tests.test_s26_container_dispatch tests.test_container_recovery tests.test_golive_recovery tests.test_review_verdict_required
tools/run-tests.sh ~/Code/temp/g4f2 fix/113-f2 root test_generate_test_metadata tests.test_s1_launch_metadata
```

Private run evidence retained for owner cleanup:
`/private/tmp/g4f2-fix1-{modules,root,metadata,mutation}.log`,
`/private/tmp/g4f2-fix1-timings.json`, and the wrapper's named temporary folders.
