# Memory guard — decision 1003 (Phase A1 follow-up)

Requirement: preserve D943 admission against actual memory scarcity without refusing
stale allocated swap. Worktree fix/memory-guard, base 6cbd17b4; no commit authorized.

Red first: root:test_test_framework_integration, 17 tests / 2.737 s,
8 failures and 4 errors on the old implementation. Healthy macOS stale-swap and
Linux MemAvailable cases were rejected by swap usage; low-current-memory cases
received the obsolete swap diagnostic.
Green: same module, 17 tests / 2.750 s.

Implementation: named 20% minimum, memory_pressure -Q on macOS, MemAvailable /
MemTotal on Linux; no swap admission. CI bypass, old override alias, unreadable
probe refusal (skip heavy run, decision 999), default jobs and custody preserved.
Assertion migrations are recorded in assertions.md.
Validation (required run-tests.sh wrapper, one module at a time):
- test_test_framework_integration: 17 / 2.750 s green (red 2.737 s above).
- test_test_framework_guards: 50 / 23.560 s green.
- test_test_framework_affected: 26 / 0.056 s green.
- test_generate_test_metadata: 8 / 7.183 s green.
Total green: 101 tests / 33.549 s. Guards report the existing macOS EpollSelector
not_run control; no failures. Custody fixture leak messages are expected controls.

Catalogue: generate_test_metadata.py --catalogue run twice, cmp identical;
SHA256 bfc5163d01afd3d8a0be688051e1d8f9c1186f3a9100db2b8d26e2f18ce383cf.
Ruff check . and git diff --check clean. No new modules or requirement IDs.
Only named modules run, per this task's instruction; no heavy affected/full run.
Other-provider review remains a primary acceptance step. No commit made.

## 0.8.84 CI fixes (run 47271268858)

Scope: same worktree/branch, starting at memory-guard commit b1615e4d on
6cbd17b4. No commits, full runs, installs, or edits outside this worktree.
Existing TF-1 / E2ELEAK-2 requirements cover custody; no new requirement IDs/modules.

1. Red: injected Linux/macOS sampling failures at the initial and final birth
   reads produced 12 errors in test_test_framework_integration (18 tests, 2.737 s).
   Linux identity tests produced four errors in test_e2e_process_cleanup
   (27 tests, 28.606 s), plus the sandbox ps failure described below.
   Green: sample birth/environment/recheck races skip all three requested exception
   types on both platforms; a complete Linux sweep also witnesses vanishing at
   five identity checks while another marked leak is reported and stopped.
   Linux identity distinguishes gone from alive but unreadable, matching macOS's
   existing UNINSPECTABLE contract. macOS sampling here uses libproc/sysctl rather
   than ps; the common sampler protects its identity and environment reads too.
2. Red: explicit Popen prohibition failed the existing shared-fake test
   (test_e2e_strictness, 24 tests, 0.396 s). Green: generated fake executes
   in-process with import-cache isolation; version and copied strict-schema filename
   remain asserted. Assertion migration is in assertions.md. Unit stage/guard unchanged.
3. Read CI job logs: requirements failed only at `budget history: missing or repeated
   shards`; integration-budget failed only at the same shard-completeness check.
   Five other integration jobs succeeded. Correction to the brief: shard 5 printed
   RUN RECORD and uploaded an interrupted record, rather than leaving no record.
   Its final heartbeat was 36/129 units, zero failures, before the identity exception.
   Code inspection explains the aggregate diagnostic: the interruption handler omits
   `part`, so measurements defaults to [1, 1], not shard [5, 6]. No aggregate logic
   change is needed for this race. Later gates were never evaluated, so their future
   success is not proven. The artifact ZIP could not be fetched in this sandbox;
   conclusions above use job logs and the handler source, not uninspected ZIP contents.

Final named-module checks, each through the prescribed run-tests.sh wrapper:
- test_e2e_strictness: 24 passed / 0.398 s.
- test_test_framework_guards: 50 passed / 23.771 s; existing EpollSelector not_run on macOS.
- test_test_framework_integration: 19 passed / 2.762 s, including memory admission,
  stale swap, threshold, CI bypass, and both override flags from b1615e4d.
- test_e2e_process_cleanup: 26 passed, 1 failed / 29.007 s. The sole failure is the
  unchanged test_tracking_does_not_break_privileged_binaries_or_confined_helpers:
  sandbox launch of /bin/ps raises EPERM before inspection. It also failed on the
  red run. No skips or assertion edits were used to hide it.
- test_generate_test_metadata: 8 passed / 7.036 s.
Total final module checks: 127 passed, 1 sandbox failure / 62.974 s.

Catalogue generated twice, cmp identical; SHA256
54ee9ab286326a47431c1d828db7cc6d4b9ac08b9f5ba33dbc6c75b6eb0655f7.
Read-only parallel_tests.metadata() validation: `"metadata_errors": []`.
Ruff check . and git diff --check clean. runner_resources diff touches only the
sampling exception scope; memory admission, capacity, and override code are unchanged.

Primary follow-up: native rerun of the complete cleanup module, plus other-provider
review before acceptance. Exact native command:
`~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/cocolo-memguard fix/memory-guard root test_e2e_process_cleanup`
Only named module runs were used, as requested; no heavy affected/full run. No commit.
