# Batch 0.8.88 merge (code-writing; careful semantic merge)
Branch batch/0888 (~/Code/temp/cocolo-0888b) = batch/0887 10e556ca + test/api3-peer-uid (accepted D1127) + feat/0889-self-unfreeze (accepted
D1133). Now merge fix/0888-update-bytecode (head 276967be; accepted D1125 + D1135). Conflicts: service_host.py (BOTH branches changed the
service's stop path: UNFREEZE adds service.stop_for_restart with a launch gate, proof digest and decision deadline; UPD-0888-7 adds the
idle-only stop_for_update with update_stop_due() re-checking held work and consent-bound lose_running), and the registry files
test-layers.json, test-stages.json, test-timings.json, test-requirements.json.
Requirements for the merge:
- Keep BOTH behaviours exactly as accepted; the two stop kinds must not weaken each other: a restart stop and an update stop each keep
  their own checks; an in-progress restart gate and an idle-only update grant interact safely (document how; add a test if they can
  meet in one serve loop: e.g. a restart closing the gate while an idle-only update grant is pending, and the reverse).
- Registry files: union of both sides' entries; then regenerate scripts/test-requirements.json twice (byte-identical).
- Version: 0.8.88 (from fix/0888); refresh the 0.8.88 runtime digest record for the merged runtime files (0.8.88 never installed); the
  release catalogues as the release process requires.
- Then run: every unfreeze module, test_upd0888_handover_stop, test_upd0888_older_install_bytecode, test_b4t_takeover*, test_dupd1_*,
  test_core_api_peer_uid, test_runtime_release, root test_generate_test_metadata and the two root e2e dupd1 journeys (COCOLO_SKIP_REAL_PODMAN=1).
  failed_units [] and metadata_errors [].
- Commit the merge (a merge commit) on batch/0888. Do NOT merge feat/s47c-clients (its live checks are still running).
BUILDER-RULES apply; no assertion weakened; ruff; identifier scan; report <8 lines.

## Corrections after the merge review (reviews/040-batch0888-merge-review-run-20261206-150124, Codex + Claude READY WITH CORRECTIONS)
C1 (MEDIUM) Add interaction tests with the REAL journal (no boolean stand-ins): (a) the reverse success case: a restart pending, then an
   idle-only update grant that is given and committed (no work) -> exactly one stop, the restart withdrawn/reported correctly; (b) a
   deterministic competing request against the real journal _gate: expired restart window -> no commit, launches work; after a restart
   commit -> a launch is refused; (c) serve_once held-work recheck next to a pending restart.
C2 (LOW) CHANGELOG: "the restart's stop is acted on only if no update stop is due (the update wins)".
C3 (LOW) fix the misleading 'read only' docstring; when the update stop wins, the restart reports that it did not stop the service
   itself (not 'stopped'); note the inherited flag race in STATUS.md.
Show C1 tests red on a deliberately broken variant (e.g. restart acted before the update decision) and green on the merge; no assertion
weakened; commit on batch/0888; report <6 lines.

## Affected-run failures on batch/0888 d772b44b (848 units, 2 failed; heavy-run log summary in the control repo hand-off)
F1 codex:tests.test_lifetime_cap_guard::test_every_count_based_limit_in_the_runtime_is_listed_with_its_end: 10 problems, first
   "launch_journal.py::_write: 0 limit checks, 1 listed; describe the change" (UNFREEZE moved/added count limits in launch_journal and
   friends). Update the registry (packages/codex-agents/tests/lifetime_caps.json or wherever the guard reads it) so every count-based
   limit in the runtime is listed with its real end, after checking each one in the code (a removed check must really be gone, a new one
   must really bound something). Do NOT relax the guard itself.
F2 codex:tests.test_admission_capture_bytes::test_U2_1...follows_a_product_change: assertNotEqual(base, fixed("claude")) fails 640 == 640:
   after S47c the Claude client-version text happens to have the same length, so the fixed charge coincides. Keep the test's intent (the
   tool follows a product change): make the variant provably change the bytes (e.g. a different version string length or another
   changed field), never drop the check; list the assertion change old -> new in assertions.md and justify that it is not weaker.
Also run root/codex audits named in BUILDER-RULES for SQL/count-limit changes (test_s14g_hold_queries, test_lifetime_cap_guard,
test_test_framework, test_s33d_terminal_release, test_generate_test_metadata). Commit on batch/0888; report <6 lines.

## Final-review corrections (reviews/040-batch0888-final-run-20261206-155448: Codex + Claude NOT READY)
R1 (MEDIUM) Truthful stop attribution: a failed marker write, a None request or a failed cleanup of a valid marker must not turn an update
   stop into "stopped" (by the restart). Distinguish: restart-completed (positively established), superseded-by-update (valid marker),
   and stop-cause-unknown (no proof either way); validation of the marker is separate from best-effort cleanup. Tests for each path.
R2 (MEDIUM) "superseded" must not claim the service stopped while the lock is still held or unknown: report "the update took over the
   stop; shutdown not yet confirmed" until the old service has actually left (lock released), with a test for the held-lock deadline.
R3 (LOW-MEDIUM) The race between close_for_restart and setting the flag (verifier): close it or document why it cannot mislead, with a test.
R4 CHANGELOG (owner-facing, plain): drop the unconditional "reports service_stopped_for_update" promise (describe the three outcomes);
   fix "neither request decides the other"; name the CLAUDE.md probe plainly; say the CLAUDE.md gap applies to every admitted Claude
   build launched this way (incl. 2.1.323 and the installed 0.8.87), that real exports never copy CLAUDE.md, and that the fix is a
   condition for the 0.4.0 RELEASE and the S44 trial (decision D1139), not for interim installs. Update STATUS.md (s47c merged).
Red first where code changes; no assertion weakened; refresh the 0.8.88 digest if runtime files change (never installed); commit; report <6 lines.
