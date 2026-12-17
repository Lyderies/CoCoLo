# G4 A0 status — AB1 / AB11, sub-gate 4.2

Builder complete, uncommitted by explicit instruction. Branch `fix/113-a0`, base
`731b59aab`. Runner remains OFF. No install, push, container enablement or real
engine run. Primary owns red then green commits and acceptance/native review.

## Requirement → red → green

Requirements were written in REQUIREMENTS.md before tests or product edits.
`G4A0-AB1` and `G4A0-AB11` are registered in tests/requirements/g4a0.json.

- AB1: `tests.test_container_machine.StoredMachineResolutionTests` covers Darwin
  missing/stopped/running stored machines, unreadable settings, and unchanged
  Linux resolution. Missing/stopped returned a MachineSpec on base; running did
  not inspect. All five now pass. Refusal tests reach production runtime launch
  and prove only the named machine inspect occurs, with no default/direct run.
- AB11: `ContainedPreparationTests.test_name_only_machine_checks_resolved_root_instead_of_workspace_base`
  failed on base (an unrelated aliased Linux base incorrectly refused a safe Mac
  root); now passes. Companion
  `test_name_only_machine_resolved_protected_alias_refuses_before_allocation`
  proves a resolved state alias refuses before allocating anything in state.
- Final pre-code red run: 7 tests / 2.715 s, 4 failures, no errors. The protected
  alias, unreadable-settings and Linux companion checks already passed on base.
- Product edits: only `machine_for` in container_launch.py; contained_export's
  raw alias-check input now uses the resolved root for a name-only machine.
  Every contained-custody entry guard is preserved; structural audit passes.
- Existing assertions changed: **none**. Machine-wiring fixture now supplies a
  fake inspection for the resolver's default runner, retaining runtime engine
  injection and real SubprocessPodman type checks. No new modules or module moves.

## Validation

All named runs used the control checkout's tools/run-tests.sh, this worktree,
branch fix/113-a0 and COCOLO_SKIP_REAL_PODMAN=1. No test remains running.

- Final affected wrapper: **294 tests / 42.057 s**, 14 failures + 21 errors;
  `metadata_errors: []`. Included all five requested modules, machine wiring,
  lifetime-cap, activation and review-verdict. Contained preparation **40/40
  PASS**; launch **49 tests PASS (1 platform skip)**; all seven A0 checks PASS.
- Paired baseline with the same tests/fixtures and base production files:
  **294 tests / 39.063 s**, 18 failures + 21 errors. Final adds **no failing test
  identities** and removes exactly the four A0 regression failures. Base source
  was temporarily restored only for that run, then final source restored before
  final validation. Remaining failures include unavailable native host scratch,
  guest mount refusal mismatches, machine launch/recovery consequences, and the
  sandbox activation boot-identity assertion. This is not full native green proof.
- Required parallel run covers all three touched test modules plus lifetime-cap
  and activation. `metadata_errors: []`; **G4A0-AB1 and G4A0-AB11 demonstrated**.
  Overall run is red on the same native scratch/mount/activation dependencies.
- Root wrapper: tests.test_generate_test_metadata + tests.test_s1_launch_metadata:
  **9 PASS / 17.861 s**, `metadata_errors: []`. Review-verdict metadata gate passes
  in the final affected run. Full repository ruff 0.16.3 and diff --check PASS.
- Catalogue regenerated twice identically: SHA256
  `72a284805776fd9941426972dde457c29bff9461fcfaa48b2961a957b11a2632`.

## Primary commit order

First commit REQUIREMENTS.md, requirement registration, new tests and regenerated
catalogue (red against base production). Then commit the two product fixes and
machine-wiring fixture adjustment (green for A0). No existing assertions need
owner disposition. Raw temporary transcripts are retained under
`/private/tmp/g4a0-*` and wrapper directories for owner cleanup; this status is
the durable scrubbed evidence summary.

## Outgoing hand-offs

**H-G4A0-1** — source: container_launch.py:367 and contained_custody.py:129;
receiver: primary / N lane at G4 sub-gate 4.2; proof class: **native**.
Replay the complete affected module set before acceptance:
`tests.test_contained_preparation tests.test_container_launch tests.test_container_machine tests.test_golive_mounts tests.test_host_paths tests.test_container_machine_wiring tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required`.
Include **tests.test_golive_mounts_socket** for the separate native socket fixture;
test_container_launch contains real fork/policy and platform socket/process
proofs, test_host_paths includes the native host-scratch subprocess proof, and
activation includes boot/process identity. Keep real Podman skipped. Require
`metadata_errors: []`, resolve/disposition the baseline mount/scratch failures,
and run the normal primary affected/review gates. No acceptance or activation is
claimed by the sandbox results; the runner stays OFF.
