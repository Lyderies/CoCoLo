# G4 F6 status — Fix round 2

2026-12-18, fix/113-f6, base 54fb0d9569f0e67a0dddfb08be54d6826232cf38.
Last authorized fix round; scope is the three findings in the latest confirmation
040-g4-f6-confirm-run-20261217-235439/vresult.json. Changes remain uncommitted
under the Codex sandbox rule. Runner remains OFF; no installed service changed.

## Implementation and protocol

- G4F6-OWNER / finding 1: `_open_runner_session` checks before invocation and
  after return. Factories allocate inert memory only. A failed post-check discards
  the result without calling any adapter method, reservation, start or send.
  ContainedTransport.__init__, Adapter.__init__ and the shipped Codex/Claude
  transport factories initialize memory; constructor-effects coverage snapshots
  persistent files and rejects writer reservation, result protection, launch,
  process creation and thread starts. No advisory-lock atomicity is claimed.
  See REQUIREMENTS.md for the explicit external-change protocol and its boundary.
- G4F6-OWNER / finding 2: begin_session holds `_check_mutex` through publication,
  reservation, start and initial dispatch. Shutdown announces its intent before
  waiting for that same mutex, then runs session cleanup and authority retirement
  together. The startup stop flag is checked under the mutex after construction,
  before reservation/start. `_gate` refuses both shutdown intent and retired
  authority. The new real-cleanup race test forces the original sequence:
  cleanup misses Session.adapter during the factory, reservation follows, shutdown
  releases authority, and only then startup reaches adapter.start. On the fix,
  startup refuses and real cleanup retires the published inert adapter.
- G4F6-OWNER / finding 3: a successfully started contained predecessor retains
  actual fake-engine writer custody. The successor exercises the real
  reserve_successor_writer -> reserve_runner_successor path; another attempt
  unlocks during construction and refuses before successor reservation.
- G4F6-RELEASE: existing concurrent production runner.main release-custody test
  remains intact and passes in the owner runs. Verification never probes/relocks.

## Red -> green proof

Red-test file: `packages/codex-agents/tests/test_g4f6_owner.py`.
Five deterministic failures on exact base runner.py, 21 tests / 6.883 seconds;
the per-test red evidence is kept in the private control packet (raw evidence stays off product branches). All 21 pass with the
fix. Factory-effects and live-predecessor coverage already pass on the base;
they supply missing proof and are not represented as newly fixed regressions.
Raw red log: /private/tmp/g4f6-fix2-final-red.log.
No existing assertion expression changed. The old isolated shutdown test's event
now marks shutdown entry, because cleanup itself takes the construction mutex.
All its assertions remain. See assertions.md. The routing two-check assertion is
unchanged: the post-factory check moved into `_open_runner_session`; pending
adapters still recheck immediately before reuse.

## Validation

- Named owner + routing: 89 passed, 23.134 seconds.
  /private/tmp/g4f6-fix2-final-green.log.
- Owner scheduler: 21 passed, 8.147 seconds elapsed; metadata_errors: [].
  /private/tmp/g4f6-fix2-metadata-final.json.run.json.
- Root test_generate_test_metadata + tests.test_s1_launch_metadata: 9 passed,
  20.713 seconds; metadata_errors: []. /private/tmp/g4f6-fix2-root.log.
- Ruff 0.16.3 and git diff --check pass. Catalogue regenerated for all seven
  added test identities. Final repeat/hash and full-list outcome recorded below.
- Full required 17-module wrapper run ENDED. Completed lanes: 363 tests,
  30 failures, 0 errors, maximum lane duration 860.712 seconds. Audit lane 1
  reached the 900-second limit without a test summary. Custody/process identity,
  lifetime rollovers and boot identity failed under the sandbox; this is NOT a
  green native result. Both native execution and subsequent native process
  inspection were rejected with `approval request failed`; no bypass attempted.
  /private/tmp/g4f6-fix2-f6-sandbox.log and
  /private/tmp/claude-501/rt-g4f6-37341/ retain raw evidence for primary diagnosis
  and native inspection/cleanup of possible test descendants. No run remains
  in flight at handoff. The final owner test rerun removes even the forwarding
  observer around _shutdown_sessions: that method is entirely unpatched in the
  new race test. Product code is identical to the full-list candidate.
- Catalogue generated twice with byte-identical output, matching the tracked
  catalogue: SHA256 9b748019f13d01a9b5c4f04ee7202c0194359018f7a53d96207a522481ff674f.

## Outgoing hand-offs

- H-G4F6-NATIVE-1 — source: BUILDER-RULES-0.4.0.md native-run rule and this
  Validation section. Proof: native. Receiver: primary, G4 sub-gate 4.8 acceptance.
  Require the entire list below green on the final candidate, inspect sandbox
  process/custody cleanup evidence, and execute the owner tests on Linux for the
  fdinfo observer. Darwin is the kernel exercised by this builder's owner tests.
- H-G4F6-LIVE-1 — source: docs/requirements/s26/U21-CHECKLIST.md:27 (H-N19).
  Proof: live. Receiver: U21 entry re-check before activation. Confirm construction
  and release behavior on the installed owner-store runner. This unit supplies
  disposable-thread/OS-lock and fake-engine proof; activation stays OFF.

Required affected command (control checkout's wrapper):

```text
tools/run-tests.sh ~/Code/temp/g4f6 fix/113-f6 codex tests.test_g4f6_owner tests.test_golive_routing tests.test_golive_transport tests.test_golive_scope tests.test_golive_scope_process tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_s32_runner tests.test_s32_runner_lifetime tests.test_audit_a4r_runner tests.test_a4t_custody tests.test_golive_usage_acceptance tests.test_golive_accounting tests.test_runner_check_authority tests.test_golive_helpers tests.test_golive_spawn_guard tests.test_review_verdict_required
```

For the primary's red commit: stage the red-test file and catalogue against
54fb0d956. Green contains runner.py and requirement/status/assertion/evidence docs.
No git commit, full/heavy run, push or installation was performed by this builder.

## Accepted dark (D1879, 18 Dec): independent decision A (Claude and Codex ready-with-corrections)
`orch run` returns RUNNER_OFF before Runner construction while the container gate is closed; no regression in available commands.
ACTIVATION BLOCKERS (follow-up unit F6d, failing tests first):
- H-G4F6-1 (HIGH) current runner.lock check before launch (after _start_launch_record) and before each later send (pre-existing gap).
- H-G4F6-2 (MED) shutdown intent visible to stopping(); no failed_start retries and no save_state after authority release.
- H-G4F6-3 (HIGH) owner-check OSError on fresh Codex construction (retries, later starts) escapes the personal-instructions handler:
  authority loss is a controlled stop before further writes.
- H-G4F6-4 (MED) shutdown during _prepare_runner_writer must not reserve a writer (verification ignores shutdown intent).
- Keep the registered-store authority refusal before provider construction (G4F6-OWNER, D1048); test a clean early refusal.
