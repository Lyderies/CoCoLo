# S37g R8b — implemented; native verification handed to primary

Base: `9451a734e9e2476bb4ad7f5c1e5b668fa979145a` (0.8.77). The build is committed as `355fc070` (the primary's commit of the Codex build); fix round 2 is committed on top (see below). VERSION and runtime digests are unchanged.

## Fix round 2 (Opus review NOT-READY, `reviews/040-s37g-build/RESULT-review.md`)

State: DONE (committed; see the commit after 355fc070).

- HIGH-1 (S37-R8b-8a): `ProjectServiceHost._publish` runs on the host's owner (constructor) thread; it asked `_stored(lambda lane: lane.earlier_runtimes())`, whose store read is writer-only (`result_persistence.py` `_writer_store` -> `history_wrong_owner`), and `_stored` turned that into None. A real host therefore never published `earlier_runtime_digests` and a real close after an update was refused with other_scope.
- Native red first, no substituted lane, `_stored`, store or transport: `tests.test_s37g_native_close_after_update` (the real 0.8.69 launch-copy world of `test_b4t_native_p69`; the archived 0.8.69 CLI opens; the real update; this build's real CLI starts this build's real service and closes). Red on 355fc070: `red-native-8a.txt` (close refused `history_orchestration_other_scope`; hint key missing). Socket-free real-runtime red: `red-real-lane-8a.txt`.
- Fix: `ResultPersistenceLane.read_on_writer(read)`: on the writer it reads directly (every service authorizer, unchanged); from the lane's owner thread (`_check_owner`) it queues one counted `_EarlierLeases('read')` writer request (EARLIER_SLOTS) and waits at most `WRITER_READ_SECONDS` = 5 (`history_writer_busy`); any other thread gets `history_wrong_owner`. `ProjectServiceHost._stored` uses it for a real lane, so `_publish` is unchanged and the chain (`earlier_runtime_chain`: bounded 64 rows / 16 digests, `predecessor_custody`-verified) is computed on the writer. The hint is still never authority; forged digests stay refused by the server.
- Other owner-only calls off the owner thread in the R8b paths: none. Every other `_stored` / `_own_lineage` caller is `_authorize_orchestration`, `_authorize_result` or `_authorize_history`, which run on the writer inside `ProjectRequestQueue.execute`; `OrchestrationService._authorize` reads `adopted_orchestration_scope(self._history(), ...)` on the writer; `before_commit` reruns there; the client reads only the private hint file.
- LOW-1: this file's commit line corrected (above).
- LOW-2: new exact-cell test for authorizer refusals (clock floor included); the decision-640 `records()` helper stays for store refusals.
- Verification (`green-fix2.txt`): 35 units / 665 tests, 0 failed, 150.3 s elapsed (448 s job time), `metadata_errors: []`, no budget failures; new native module 7.2 s, S37g module 11.4 s. Requirements catalogue generated twice byte-identical; ruff and `git diff --check` pass. Existing assertions changed: none (`assertions.md`). Live proof at install stays owner-gated.


Verified predecessor hints, close-only candidate retry, both service authorizers' adopted operation set `{close,status,rollover}`, and plain terminal success/refusal wording are implemented. The store, strict decoder, sealed records and database schema are unchanged. The hint never confers authority. All 105 acceptance checks pass for both host classes (including real 0.8.32/0.8.66 stores upgraded by archived 0.8.67 code).

## Design notes

Paths below are relative to `packages/codex-agents/native-package/.codex/orchestration/codex_agents/`; design lines refer to the accepted primary-worktree `DESIGN-0.4.0-R8b-close-after-update.md`.

- Design 126–128 is superseded by its correction at 213–215 (decision 643). Portable format 3/source image/format 2 export learning-ledger partitions, omitting sealed project lifecycle rows and takeover authority: `project_backup.py:176–211`, `learning_source_image.py:219–223`, `learning_store.py:745–815`. Follow the stricter existing missing-row refusal at `orchestration_store.py:139–147`: `history_orchestration_unavailable`. Actual portable exports and missing-handle refusal are tested separately from retained-history refusal/B6 closure and local before-copy re-adoption. A handle created by the restoring runtime closes normally.
- Design 84's unchanged-`total_changes` clause is superseded by 206–207 (decision 640). `project_history.py:1392–1415` persists trusted time even on a refused mutation. Tests compare every other persistent cell; only `result_identity.last_observed_at_ms` is normalized, and an advanced-clock pending close explicitly verifies that allowed write.
- Design 119–124's texts are superseded by 208–212 (decision 640). The general state wording covers usage as well as terminal state; the existing 241-character limit stays unchanged.
- Design 48 and 100–104 give other_scope for adopted disabled operations. The existing adapter operation denial (`orchestration_service.py:70–84`; base line 74) is stricter when that adapter independently grants a smaller operation set. Under decision 643 it stays `history_not_authorized`, before opening history; only the explicit new adopted host grant gets the other_scope diagnosis for its disabled operations. The matrix tests additionally pin an empty adapter grant; `red-narrow-adapter.txt` shows this audit failure before correction.
- No further discrepancy required a new stored record/reason code or a relaxation of existing authority. The existing supervisor-generation gap remains pinned by its unchanged test.

## Red to green evidence

`red-baseline.txt` is the initial pre-implementation run. The final fixture was also run against an isolated archive of **unmodified 9451a734 product bytes** by `check-baseline.py`: 105 tests, 78 failures + 4 archived subtest errors (missing new hint helper), 26 existing security/portable-format checks already passing. Every sub-ID has a red; those existing green invariants were retained. See `red-final-baseline.txt` and `baseline-summary.json`. Additional boundary fixtures were developed after the initial implementation; the final baseline is a base comparison, not a claim that every later test was authored before product changes.

Each row below names a failing base check that is now green, in `tests.test_s37_r8b_close_after_update` (both host-class variants unless noted):

| ID | Test name (prefix `test_R8b_`) | Evidence |
|---|---|---|
| S37-R8b-1 | `1_close_after_update_active`, `1_close_after_update_paused`, `1_close_after_update_two_updates` | other_scope → completed, one event/request, primary hold release |
| S37-R8b-2 | `2_unfinished_reserved_and_claim_pending`; work fixture's reservation/consumption/admission/release cases | retry reaches the full original-scope check; pending/conflict/incompatible or verified close |
| S37-R8b-3 | `3_provenance_and_revocation` | refuses altered provenance/revocation, then verified close succeeds |
| S37-R8b-4 | `4_only_close_retries`, `4_candidate_budget_and_other_reasons` | no retry for other operations; ordered fresh enrollment; 16-candidate bound; other reasons stop |
| S37-R8b-5 | `5_exact_replay_after_another_update`, `5_idle_close_and_new_request` | known receipt after C; changed status/usage/sequence conflict; terminal state retained |
| S37-R8b-6 | `6_adopted_matrix_{checkpoint,pause,resume,packet}_{fresh,replay}` | formerly admitted → other_scope through real host and independently broad adapter; allowed/open cases pinned |
| S37-R8b-7 | `7_strict_decoder_on_candidate_status` | retry reaches strict invalid-response refusal; standalone crafted close/status decoder checks remain green |
| S37-R8b-8 | `8_hint_chain`, `8_publish_and_reader`, `8_bounds_ambiguous_and_cycles`, `8_ambiguous_predecessors_both_close_and_row_bound` | field, bounds, both branches, 64-row input, 16-digest output, invalid hints/omission |
| S37-R8b-9 | `9_plain_terminal`, `9_plain_words` | actual CLI parser/report output with substituted transport; fixed plain texts and success flag/message |
| S37-R8b-10 | `10_restore_retained_history_and_before_copy` | local re-adoption enables close; portable exclusions/missing rows and B6 tested separately |
| S37-R8b-11 | `11_missing_pre_B4t_link`; `ArchivedCloseAfterUpdateTests.test_R8b_11_real_archived_builds` | only B listed/closable; A lacks authority even when forged into hint; archived B opens created by old business methods |
| S37-R8b-12 | `15_other_host_and_foreign_handle` (also tagged 12) | identity refusals retained, valid close succeeds; real Q handle/project/digest and unenrolled process separately pinned |
| S37-R8b-13 | `13_serialized_close_and_dispatch`; real work fixture's `13_pending_then_verified_admission`, `13_nested_admission_cannot_slip_into_close` | original scope in close transaction; admission ordering/rollback; no dispatch after close |
| S37-R8b-14 | `14_usage_and_limits`, `14_event_ceiling`, `14_adopted_active_at_ceiling` | usage preserved, open count reduced, close at max−1 admitted, active ceiling refused |
| S37-R8b-15 | `15_status_and_rollover`, `15_other_host_and_foreign_handle` | metadata status, fresh/replayed old-scope rollover, successor close, other host denied |

## Verification and handoff

- Final registered run: **105 acceptance tests passed**, 9.764 s worker time; root metadata generation and lifetime-cap guard also passed. Five modules took 29.008 s (including lifecycle and B4t store reruns after the narrower-adapter audit fix); `metadata_errors: []`, no budget failures. `green-final.txt` records the run.
- Core run: 12 named modules / 420 tests, 45.502 s; all passed. Includes B4t-2.1 store coverage and B4t rollover, B6, U1, lifecycle, refusal_steps, reply-shape compatibility, protocol/control operations and metadata checks (`green-core.txt`).
- Record/backup/upgrade audit: 23 modules / 459 tests, 145.419 s. **21 modules passed; two modules had seven unresolved service-dependent failures** in three workers. Those indirect CLI-service dependencies need the primary's socket-enabled rerun; no existing test was changed. See `primary-socket-checks.md` and `green-records.txt`.
- Thus 33 distinct named modules passed; 35 were attempted. `verification.json` lists every module/count/time/exit status. No full suite run or unfinished test process remains.
- Requirements generated twice byte-identically after final registration; `root:test_generate_test_metadata` confirms consistency. The new module is registered in layers/stages/timings; all 15 IDs have catalogue sources/checks. Lifetime-cap guard passes. Full-repository ruff and `git diff --check` pass.
- Existing assertions changed: **none**; `assertions.md` records the comment-only existing-test edit. No validated code/vocabulary removed.
- Native/socket modules and live installation proof remain for primary/owner as the brief requires; full named list and failure handoff are in `primary-socket-checks.md`. No provider CLI, real podman, network, live install or real project store was used. The two indirect native-service attempts above are explicitly disclosed; no socket-enabled validation is claimed.

## Raw evidence removed (decision 1017)

9 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): green-core.txt, green-final.txt, green-fix2.txt, green-records.txt, red-baseline.txt, red-final-baseline.txt, red-narrow-adapter.txt, red-native-8a.txt, red-real-lane-8a.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
