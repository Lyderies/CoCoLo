# S40 C3 status

## Decision 746 — review correction round 2

- Confirmed MED-A: malformed-request rejection belongs to STD-17. Removed `reject_malformed` from
  STD-19/25/30/32; their accepted assertions, suite codecs and plain-data boundaries are preserved.
- `lenient_decoder` remains mapped to STD-17 in `FAULTS` and is now included in the STD-17 test and
  seed table below. The regression requires its labelled STD-17 FAIL and PASS for STD-19/25/30/32.
  Before the fix, that regression failed for exactly those four unrelated checks.
- Updated the generated test catalogue and native rerun expectations. The round-1 shared-precondition
  claims below are historical and superseded by this correction. No standard/schema or accepted
  assertion changed. No git writes or home paths added to files.
- Verification: clean suite 33/33 PASS; the native lenient probe gives STD-17 FAIL and STD-19/25/30/32
  PASS. All 46 conformance and 34 root tests pass, with no metadata/requirement errors. The isolated
  guarded run still exceeds the 30 s module budget (30.686 s); the earlier concurrent run took 30.818 s.
  Lint, catalogue regeneration comparison, shell syntax and diff checks pass.
- Full `--verify-seeded-faults --whole-suite` audit exits 0: 35/35 seeds fail their own check through
  labelled FAIL, with zero ERRORs across all 35 x 33 runs (`c3-r2-matrix.log`).

## Decision 744 — review correction round 1

- MED-1: STD-19 uses the suite's response codec and `require(False, 'attempt coherence')` for invalid
  attempt data. Reports carry `outcome: PASS/FAIL/ERROR`; only labelled FAIL counts as a detected seed.
  The target exception class is printed for ERROR, never its content. The original 38 tests are unchanged.
- MED-2: `cancel_extends` explicitly tolerates refused replies with null results. Its regression sends
  repeated refused cancels and then runs STD-30. No adapter AttributeError is accepted as a violation.
- MED-3: `scripts/cocolo_conformance_codecs.py` belongs to the suite, reads the published schemas, and
  implements the section 6.6 cross-field/canonical digest rules without target imports. STD-17/19/25/30/32
  use those codecs, plain dictionaries and opaque fixture handles. Only the reference adapter translates
  to CoCoLo classes/private methods. Recovery observations are CLI views plus fake-endpoint send/discard
  counters; privacy stimuli and error/event observation use data-only hooks. CONFORMANCE-RUNNER.md defines
  the complete protocol. No target `rt`, codec, persistence path or private facade enters a check.
- The new `lenient_decoder` seed accepts a malformed extra-field request. Each of those five checks rejects
  it independently. A target-supplied always-successful response decoder also cannot bypass STD-19.
  A separate non-CoCoLo wire target passes STD-17/19 with runtime loading forbidden.
- LOW-1/2/3/4: recording setup now uses a fixed fenced reference result; privacy fixture records are
  restored after observation; plain-data and independent-target probes cover the adapter boundary; the
  documentation labels STD-24/33 self-attestation and the reference generator relationship of STD-12/22/27.
  LOW-5's historical unrelated files were left untouched.
- Red evidence: `c3-r1-RED.log` reproduces the exception/null-result/adapter-decoder regressions.
  `c3-r1-lenient-baseline-RED.log` executes the original head against an accepting decoder: STD-17 detects
  it, while STD-19/25/30/32 miss it. The added checks cover this missing boundary precondition.
- Final verification: 46 conformance + 34 root tests PASS; `metadata_errors`, `failed_units` and
  `budget_failures` all empty (`c3-r1-GREEN.log`, 37.4 s, one worker, conformance fragments 29.7 s).
  Concurrent runs passed every test but exceeded the aggregate module budget (31.53 / 30.93 s);
  the native command now uses `--jobs 1`. Reference-target request generation was optimized without
  changing wire values: 11 forms/scopes match the independent suite codec byte-for-byte
  (`c3-r1-wire-equivalence.log`). The final standalone command has 33/33 PASS (`c3-r1-suite.log`).
- Both full-suite fault matrices passed: all original 34 seeds plus `lenient_decoder` fail their own STD
  via require, and none of the 35 complete 33-check runs has an ERROR (`c3-r1-matrix-1.log`, 162 s;
  `c3-r1-matrix-2.log`, 148 s). The five-check lenient regression and audit ERROR-refusal test are green.
  The matrix used the equivalent pre-optimization request generation; exact wire equivalence above and
  the final guarded own-seed audit verify the optimized path. No verdict source or check was cached.
- Catalogue generation was byte-identical twice; full-repository ruff 0.16.3, shell syntax and diff checks
  passed. The native rerun script includes both matrix halves and all five lenient-decoder CLI probes.
- No accepted assertion, standard or schema changed. No git write, install, provider, real podman or live
  service operation. Native socket/process reruns remain the primary's handoff work.

## Original C3 implementation record

Implementation complete; final guarded verification recorded below. No commit: the primary owns git writes.
All work is in `~/Code/temp/cocolo-s40` on the supplied S40 worktree. No installed project, live service,
real provider, paid usage or podman operation was used. `COCOLO_SKIP_REAL_PODMAN=1` was set for module/suite runs.

## Deliverables

- `scripts/cocolo_conformance.py`: one behaviour check per STD-1..33, reference adapter, one-fault adapter,
  plain per-STD report, nonzero failure exit, repeatable STD filtering and external adapter factory option.
- `scripts/cocolo_conformance_reference.py`: process-free ledger setup seams; real stored bytes,
  admission, recording, verifier lookup and operational QA writers.
- `packages/codex-agents/tests/test_s40_conformance.py`: reference pass / seeded fail per STD,
  all-fault CLI exit audit, full reference suite, model-family regression and external adapter/fail-closed checks.
- `scripts/e2e_checks_conformance.py`: executable `l20_1_cocolo_conformance`, registered under **L20.1**
  in `tests/e2e/requirements.json`, imported by the lifecycle runner. L19 is unchanged.
- New module registered in test-layers (component), test-stages (integration), test-timings and the generated
  requirement catalogue. All STD IDs already existed; no accepted requirement text was changed.
- Commands, target adapter protocol and evidence boundaries: `docs/standard/CONFORMANCE-RUNNER.md`.
- Primary rerun: `docs/requirements/s40/c3-native-rerun.sh` (clean environment, short TMPDIR,
  every new/affected module, the reference fixture socket/process modules, suite, faults and lint).

## Red first and verification

- `c3-RED.log`: all original 35 suite tests red before the runner existed (FileNotFoundError, 0.005 s).
- `c3-e2e-RED.log`: the new L20.1 reciprocal-link assertion red before lifecycle registration (0.111 s).
- `c3-family-RED.log`: model-family field `sol_thread` escaped STD-16 (0.269 s), then failed validation
  after the installed catalogue's family tokens were included (0.269 s green).
- Initial green: 35 suite tests, 27.593 s. Final guarded run: 38 conformance tests and 34 root tests,
  metadata errors / failed units / budget failures all empty; conformance fragments total about 29 s. CLI suite and fault evidence: see the
  adjacent `c3-GREEN.log`, `c3-suite.log`, `c3-faults.log` and `c3-l20.log`. The complete
  seeded `stop_flag` command exits 1 (`c3-seeded-stop_flag.log`).
- `c3-late-RED.log` / `c3-detail-RED.log`: red regressions for late reply validation and a refused
  unit-detail privacy probe; both green after transcript postflight validation and the correct `id` parameter.
- The verifier probe was tightened to attempt a real `open_host_run` with the wrong digest through the
  existing project dependency seam. STD-29 was rerun after this final fixture-only change (`c3-recording-GREEN.log`, 1.951 s),
  followed by the full reference command, all-fault audit and actual L20.1 check.
- Catalogue regeneration was run twice and was byte-identical. Root metadata generator, lifecycle-link and
  strictness modules are included in final guarded verification. Full-repository ruff 0.16.3 passed.
- No full suite was run. Socket/process modules in the native handoff were **not run by this builder**;
  the primary must run them natively before review. No background test run is left in flight at handoff.

## Assertions and evidence limits

**No accepted assertion or spec/schema was changed or removed.** The existing root lifecycle-requirements
module gained a new L20.1 assertion; all earlier assertions remain byte-for-byte. A newly written external
adapter test's mock setup was corrected to patch only the runner's loader; its assertions were unchanged.
STD-24 and STD-33 call the existing accepted test groups rather than copying their assertions. Nested groups
must run all 7 drift tests / all 6 stored-read tests, pass, and have no skips.

The reference ledger fixture substitutes only setup authority: synthetic key/signature verification,
provider observations and git initialization. Subprocesses are forbidden even if a reused fixture grows a
new dependency. The result, host admission/recording, original result matching, verifier binding, stored
readers and operational QA remain shipped code. The recording test uses a cancelled result with a non-null
bridge terminal, so removing that state actually exercises refusal. No native-authority, physical cleanup,
transport/restart or local-routing executor claim is made.

The plan's STD-17 wording asks for status/cancel on attempt/orchestration targets, but the accepted shipped
v1 codec permits orchestration **status only** (`service_protocol._validate_fields`). The suite exercises
all three valid forms and the five specified malformed requests; accepted wire assertions were preserved.
**For the primary:** resolve that wording discrepancy in the plan if desired; this builder did not extend
orchestration cancellation or alter the accepted spec. Native process/socket reruns and commit remain primary work.

## STD -> executable check / seeded fault / mapped scenario

The checks use real target observations. Every named fault below fails its corresponding check, and the CLI
returns 1 for the seeded target. The audit returns 0 only when all 35 faults were detected. Scenario names
come from the accepted plan; SC-03/09/14 remain partial analogues and the other six proposal cases remain deferred.

| STD | Check in `scripts/cocolo_conformance.py` | Seeded fault(s) detected | Scenario(s) |
|---|---|---|---|
| STD-1 | `check_std_1` | `health_word` | SC-11 |
| STD-2 | `check_std_2` | `revive` |  |
| STD-3 | `check_std_3` | `stop_flag` | SC-11 |
| STD-4 | `check_std_4` | `cancel_state` | SC-01 |
| STD-5 | `check_std_5` | `summary_count` |  |
| STD-6 | `check_std_6` | `stopped_success` | SC-04 |
| STD-7 | `check_std_7` | `extra_field` |  |
| STD-8 | `check_std_8` | `lenient_results` |  |
| STD-9 | `check_std_9` | `optimistic_bridge` | SC-09 (partial analogue) |
| STD-10 | `check_std_10` | `parse_closes` |  |
| STD-11 | `check_std_11` | `no_handshake_gate` | SC-15 |
| STD-12 | `check_std_12` | `missing_method` |  |
| STD-13 | `check_std_13` | `no_seq_at` |  |
| STD-14 | `check_std_14` | `event_gap` |  |
| STD-15 | `check_std_15` | `open_wall`, `hierarchical_scopes` |  |
| STD-16 | `check_std_16` | `provider_field` |  |
| STD-17 | `check_std_17` | `accept_v2`, `lenient_decoder` | SC-15 |
| STD-18 | `check_std_18` | `ready_refusal` |  |
| STD-19 | `check_std_19` | `unavailable_without_reason` | SC-11 |
| STD-20 | `check_std_20` | `cancel_extends` | SC-03 (partial analogue), SC-04, SC-05, SC-14 (partial analogue) |
| STD-21 | `check_std_21` | `chatty_refusal` |  |
| STD-22 | `check_std_22` | `extra_state` |  |
| STD-23 | `check_std_23` | `version_ignored` | SC-15 |
| STD-24 | `check_std_24` | `stale_schema` |  |
| STD-25 | `check_std_25` | `resend_early` | SC-09 (partial analogue), SC-14 (partial analogue) |
| STD-26 | `check_std_26` | `grant_ignored` | SC-06 |
| STD-27 | `check_std_27` | `unlisted_command` |  |
| STD-28 | `check_std_28` | `relay_extra_field` |  |
| STD-29 | `check_std_29` | `edited_result_recorded` |  |
| STD-30 | `check_std_30` | `labels_trusted` | SC-03 (partial analogue), SC-12 |
| STD-31 | `check_std_31` | `release_on_deadline` | SC-01, SC-17 |
| STD-32 | `check_std_32` | `money_leak` |  |
| STD-33 | `check_std_33` | `stored_strict` |  |
