# F7a status — FINAL (fix round 2 of 2; docs only)

Incoming IDs: H-N21 implemented; H-U21-B-1 / H-N20 (F8b, D1895)
prerequisite is present, with its native/owner-live acceptance separate. H-N25
belongs to F7b. Requirements and behavior are unchanged by this final documentation round.
Runner OFF; containers OFF; fakes only; COCOLO_SKIP_REAL_PODMAN=1 on every run.
No real credentials, sign-in files or containers accessed.

## Final implementation and assertion state

Base 5f96502b8; red commit 34706195e, green commit 657f30ce3, and fix1
commit 022e40a02 (HEAD on fix/114-f7a). The implementation and prior docs are
committed through 022e40a02; only this final STATUS.md update is uncommitted.
This Codex round makes no commits and no production/test edits. Red-test file:
packages/codex-agents/tests/test_g4_f7a_observe_after.py.
The sole product change is project_driver.py: missing/failed restoration persists
uncertain, retaining settlement holds while permitting death-proof capacity release.
The primary applied test_golive_recovery.py:1016 'unresolved' -> 'uncertain' in
657f30ce3 (D1849, G4F7A-UNCERTAIN); one assertion supports two tests. Line 1026
remains 'unresolved'. The driver AST pin old -> new is recorded in assertions.md.

## Verification and acceptance limits

Historical baseline: 33 tests / 13.547s, two new behavioral failures (restart and
lost child without before evidence expected uncertain, saw unresolved), plus
activation's sandbox boot-identity failure. Both regressions pass after the fix;
the other six new tests were already passing controls. No baseline mischarge found.
Historical new module: 8 tests / 18.154s, pass. Guarded metadata job: 8 pass /
16.565s; metadata_errors [], requirement_failures [], budget_failures []. Root:
9 tests / 26.967s, then 9 / 22.247s, pass; metadata_errors []. Catalogue regenerated
twice byte-identically; only own requirement entries changed.
Historical sandbox broader runs were not native passes: 149 / 137.815s (4 failures),
386 / 104.655s (180 failures, 9 errors, 4 skips), and 147 / 355.031s (45 failures).
They encountered socket/process/boot-identity restrictions and consequent refusals;
the two stale recovery expectations in those runs were subsequently corrected by
the primary. Final focused sandbox run: 37 / 15.823s, one activation boot-identity
failure; new module, inventory and lifetime guard passed. Historical Ruff/diff checks passed.
Review result.json / vresult.json at control review
040-g4-f7a-review-run-20261218-140939 found no confirmed product defect.
Final confirmation reviews: reviews/040-g4-f7a-confirm-run-* are Codex
not-ready, evidence only; they do not grant native/live acceptance.
The primary reports a matched native comparison: four lanes, verbose output,
the same 38-module set on F7a, with base excluding F7a's own module.
F7a: 610 tests; base: 602 tests. Both have the IDENTICAL failure set:

- tests.test_golive_activation: u1k2_each_control_route (FAIL + ERROR).
- tests.test_golive_activation: removing_the_last_gate (FAIL).
- Loader error for tests.test_s1_launch_metadata, a root module the primary
  listed in the codex set.

Neither run has an s32 or watchdog failure. The earlier s32/watchdog failures
were lane interference, not reproduced under matched lanes; the earlier
candidate-only watchdog concern is superseded by this comparison.
Root native evidence: 9 passing tests. Independent security review and post-G3
live evidence remain open. These are primary-reported results, not new runs
performed in this final documentation round.

Fix-round verification (18 Dec; control tools/run-tests.sh, worktree g4f7a,
branch fix/114-f7a, codex suite, COCOLO_SKIP_REAL_PODMAN=1):
- tests.test_g4_f7a_observe_after: 8 / 13.421s, OK; two temporary-directory
  ResourceWarnings, no failures/errors.
- tests.test_lifetime_cap_guard + tests.test_golive_activation: 25 / 8.763s,
  one failure, zero errors. Lifetime guard's 7 pass; activation's 18 retain
  test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing
  (boot=None at test_golive_activation.py:747), the known sandbox restriction.
- Automatic approval review rejected the native rerun of those two modules with
  "approval request failed". The primary-reported native results above supersede
  that historical rejection for the matched comparison; remaining acceptance is tracked below.
No new/retagged tests or metadata edits; git diff --check passes. No run remains
in flight. Product/test files, including container_launch.py, remain untouched.

## restore_observation failure inventory (source inspection only)

Paths below are under packages/codex-agents/native-package/.codex/orchestration/codex_agents/.
container_launch.py:1292-1309 has no direct raise; its dependencies can propagate.
Source grep of raise/except sites in launch_journal.py and login_store.py was
checked against the reachable entry/custody_closed and LoginStore constructor paths;
unrelated journal writes, login reservations and identity locks are excluded.
Every ordinary Exception below is caught by project_driver.py:3043-3046 and maps
to the guarded uncertain write at project_driver.py:3047-3051,3055-3065. That write
requires an available same-instance entry, closed custody, no identity outcome,
and pending None/unresolved. If its read/write fails, uncertainty is not guaranteed
to persist; the existing unresolved guard still prevents settlement.

| Exception | Source and condition | Transient? |
|---|---|---|
| ContainerLaunchRefused ('invalid_spec') | container_launch.py:1127 (_admission_for), container_launch.py:1706-1725 (_creation_for): same-token admission lock exceeds its bounded wait. | Yes; contention can end. |
| JournalError | launch_journal.py:401 rejects an invalid token; launch_journal.py:1443 raises when an entry is replaced on every read attempt. Both entry() and custody_closed() read it. | Invalid token: no; repeated replacement: yes, once writes stop. |
| OSError and subclasses (e.g. PermissionError, FileNotFoundError, NotADirectoryError) | LoginStore construction (login_store.py:781-787), path resolution (login_store.py:173,182) and mkdir/lstat (login_store.py:620,623,628); journal descriptor close (launch_journal.py:1435) can also propagate. Journal open/fstat/read OSError is instead converted to None. | Depends on errno/cause; temporary I/O/resource failure or a directory race can clear; unsafe layout/permissions require repair. |
| ValueError | Explicit validation raises at login_store.py:175,216,218,221,224,630; path resolution at login_store.py:173,182,628 can also reject invalid paths. | No automatic retry remedy for an unchanged unsafe configuration. |
| KeyError | OS uid absent from pwd.getpwuid (login_store.py:181); missing entry/binding keys at container_launch.py:1297,1304,1307-1309 if invariants are broken. | Normally configuration/data defect; OS account lookup can become available after external repair. Validated journal entries supply required keys. |
| TypeError / AttributeError | Invalid path at login_store.py:172-173 or invalid runtime/journal/binding at container_launch.py:1296-1309; not expected with production types and checked records. | Programming/input defect, no automatic retry remedy. |
| RuntimeError | Path resolution at login_store.py:173,182,628 on Python versions exposing RuntimeError for symlink loops; invalid lock state at container_launch.py:1720-1721. | Unsafe path or internal invariant defect, not normal contention. |
| ImportError (including ModuleNotFoundError) | Local LoginStore import at container_launch.py:1294 if installation/import resolution is broken. | Installation defect, no normal retry remedy. |

As with other Python calls, allocation failures (MemoryError), interpreter shutdown
and asynchronous BaseException interruptions are possible. MemoryError maps through
the same guarded uncertain write; KeyboardInterrupt and SystemExit are not caught by the driver's except Exception. No identity-file read,
provider observation, writer reservation or identity lock acquisition occurs in
restore_observation: IdentityLockBusy and LoginBusy are not its normal failure modes.
Missing/unreadable/unsafe journal evidence, absent/consumed binding, wrong instance,
open custody or an existing decision returns None rather than raising.

A transient admission timeout or changing-journal error can occur while a trustworthy
before binding still exists. If the driver's subsequent guarded write succeeds,
project_driver.py:3043-3051,3055-3065 persists uncertain; restore_observation then
requires unresolved (:1300), and the after observer rejects uncertain
(project_driver.py:3077-3078). Thus later automatic retries cannot decide that run,
even when the transient cause clears and a retry could otherwise have compared it.
This is a confirmed reachable retry limitation from source, not a reproduced
failure-then-success execution or a charging defect. REQUIREMENTS.md requires
uncertainty when restoration fails; behavior is unchanged here.

## Outgoing hand-offs

| ID | Source | Obligation | Proof class | Receiver / stage |
|---|---|---|---|---|
| H-G4F7A-LIVE | H-N21; REQUIREMENTS.md:22-28 production callers | After G3, prove missing-before restart/lost-child uncertainty without admitted charge, mismatch never admitted, matching control settles through production driver/ledger on the candidate. | live | U18 Stage F / G4 4.6 |
| H-G4F7A-NATIVE | Review result.json / vresult.json; REQUIREMENTS.md merge bar | Primary matched native comparison recorded above (610/602, identical activation/loader failures, no s32/watchdog failure); retain exact invocations, named results and tracebacks in control evidence and disposition the shared failures/module placement. Obtain independent/security review; confirmation remains not-ready, evidence only. Assertion correction is already applied. | native + review | Primary before U18 Stage F / G4 4.6 acceptance |
| H-G4F7A-RESTORE-RETRY | container_launch.py:1127,1292-1309; launch_journal.py:1443; project_driver.py:3043-3051,3077-3078 | Assess the permanent uncertainty after transient restoration failure; collect synthetic failure-then-clear evidence through RunDriver._settle_lost (production callback registered project_driver.py:3621, invoked container_recovery.py:323), and decide any future retry policy against the existing failure=>uncertainty requirement before changing behavior. | unit + review | Primary, G4 4.6 acceptance disposition |

## Native module inventory for the primary

Original Codex inventory: 36 existing modules below PLUS
tests.test_g4_f7a_observe_after = 37. The primary matched comparison used these
plus the root module tests.test_s1_launch_metadata in the codex set = 38; base
excluded only tests.test_g4_f7a_observe_after (37 modules). Its loader error is
recorded above. Keep COCOLO_SKIP_REAL_PODMAN=1; use tools/run-tests.sh on the
frozen candidate.
tests.test_golive_identity, tests.test_golive_recovery,
tests.test_project_driver, tests.test_container_recovery,
tests.test_account_observation, tests.test_account_observation_backup,
tests.test_account_observation_failure, tests.test_account_observation_jobs,
tests.test_account_observation_runs, tests.test_account_observation_schema,
tests.test_cli_observation_runtime, tests.test_cli_observation_runtime_2,
tests.test_account_settlement, tests.test_account_settlement_driver,
tests.test_account_settlement_lifecycle, tests.test_account_settlement_recovery,
tests.test_account_settlement_wire, tests.test_crashed_settlement,
tests.test_crashed_settlement_socket, tests.test_s15_settlement_matrix,
tests.test_lost_run_settlement, tests.test_lost_run_settlement_b,
tests.test_lost_run_settlement_c, tests.test_host_slots, tests.test_host_slots_2,
tests.test_lifetime_cap_guard, tests.test_golive_activation,
tests.test_golive_git_inventory, tests.test_review_verdict_required,
tests.test_cleanup_receipt_lifetime, tests.test_open_request_lifetime,
tests.test_result_lifetime, tests.test_result_lifetime_b,
tests.test_s32_runner_lifetime, tests.test_u1_orchestration_lifetime,
tests.test_watchdog_lifetime. Root (2 modules): test_generate_test_metadata and
tests.test_s1_launch_metadata.

No native/live acceptance claimed. No raw logs/evidence are written to this tree.
