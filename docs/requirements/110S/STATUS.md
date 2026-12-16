# 110S status (setup after an interrupted update)

Branch fix/110-ho2, worktree q13, base a21f4a026. Brief: control project reviews/040-110-analysis/brief-ho2.md. No version bump.

## Requirements
- R110S-1: handover._exclude_late_entry judges a `prepared` prior against its OWN runtime, interpreter and snapshot, then fences it.
- R110S-2: a `preparing`, `prepared` (just fenced) or `fenced` prior with a stage from another release, with nothing published
  (no project/protected copy, record or lifetime pin, no publication markers) and (unless preparing) an unchanged snapshot, is
  superseded: the new release starts a new record with a new stage. Same-release behaviour is unchanged.
- R110S-3: real-process rehearsal tests/test_e2e_update_chain.py (World, macOS only): N-2 -> N-1 -> this build; killed after
  `prepared`, then this build; killed while `preparing` with a stage built, then this build.
- R110S-4: release-cut check in packages/codex-agents/tests/test_runtime_release.py (no duplicate digest, no version gap).

## Progress
- Red commit 7d5d0d46d (unit tests in tests/test_install_journal.py, 3 red, 1 refusal control passing).
- Green: handover.py (_exclude_late_entry judges the prior's own release; superseded path; startup_proof takes the incoming
  runtime/interpreter so another release's `preparing` stage no longer stops setup at flow.prove_left_unproven).
- Real rehearsal tests/test_e2e_update_chain.py: red on unfixed handover (kill after prepared: hand-over ValueError; kill while
  preparing: "Setup was interrupted before verification"), green after the fix: 3 tests, 239 s, real macOS World.
  Chain: 0.8.107 (dafacf106) -> 0.8.108 (7587a480) -> this build. Harness step: the stand-in service is replaced as installed
  after each update (E2EREAL-1).
- R110S-4 test in packages/codex-agents/tests/test_runtime_release.py (0.8.39 is the one allowed gap, never released).
- IDs are R110S-n (catalogue ids must start with a letter). Metadata errors: none; catalogue regenerated twice, identical.
- Ran: root test_install_journal, test_e2e_update_safety, test_engine_session, test_setup_w13_starts, test_setup_update(_suw),
  test_generate_test_metadata, test_s1_launch_metadata; codex test_runtime_release, test_lifetime_cap_guard, test_golive_activation,
  test_review_verdict_required; ruff clean.

## Fix round 1 (R2 review, findings 1, 2, 3, 5)
- Red commit 9d35f6d5e (test_install_journal: registered-pin subtests, startup_proof test; unit tests now tagged R110S-1/R110S-2 plus L11.2).
- Fix 1: superseded also requires no registration pin (preparing prior had no registration check). Fix 2: startup_proof `other`
  needs _nothing_published for the prior's own runtime, so the destructive proof never runs for a prior that published anything.
  Limit: a preparing record holds no stage contents to compare, so "changed stage" for preparing is covered by the project,
  protected, record, lifetime and registration checks only.
- Fix 3: tests/test_e2e_update_chain.py reads the on-disk record read-only (hand_over_record): prepared/preparing + stage after
  the kill; prepared prior `fenced` after the good update; preparing prior leaves a different active run.
- Fix 5: release_cut_problems sorts versions and allows a minor bump to patch 0 (test cases added).
- Finding 4 (stage dirs left) stays for 0.5.0.

## Open
- A superseded stage folder (`.cocolo-stage-<run>` in the project and the protected store) is left on disk; cleanup is not part of 110S.
- "fenced" as the ACTIVE record is covered by unit tests only; the real rehearsal reaches it during the later update (prepared prior is fenced by it).
