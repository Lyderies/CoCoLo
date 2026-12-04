# R2 primary reruns

Changes remain uncommitted on c64317c4. No install, release identity update,
provider CLI, Podman, network, listener or socket connection was used. Fake-only
Phase 6 run-ahead is implemented; installed lifecycle execution remains primary work.

Run these socket-dependent modules with the approved Python, clean environment,
COCOLO_SKIP_REAL_PODMAN=1 and a short private TMPDIR. The ten package modules plus
root e2e module are the eleven core-API modules in this checkout:

- codex:tests.test_core_api_transport
- codex:tests.test_core_api_reads
- codex:tests.test_core_api_events
- codex:tests.test_core_api_talk_control
- codex:tests.test_core_api_terminal
- codex:tests.test_core_api_hardening
- codex:tests.test_core_api_round3
- codex:tests.test_core_api_round4
- codex:tests.test_core_api_round5
- codex:tests.test_core_api_round6
- root:test_e2e_core_api

Also run codex:tests.test_s32_runner_socket. The two specifically named round3 /
round4 regression bodies and assertions have already passed via the in-process
transport (R2-lock-regressions.py); neither full socket module was run here.

One inherited static root failure remains: test_e2e_core_api.DeclaredTests.
test_ids_left_unchecked_are_not_declared requires API-1, API-16, API-17, TERM-6,
and TERM-7 to be deferred, while c64317c4 already activates their S32 checks.
No assertion or DEFERRED expectation was changed. Resolving that stale test
expectation requires primary handling under the no-existing-assertion-change rule.
The other six DeclaredTests pass; the duplicated event fault target was corrected
by distinguishing catch-up's record variable from emit's event variable.

After primary-owned release identity/catalogue work, run the installed rows:
api1_runner_survives_core_death_and_file_commands,
api16_api17_runner_delivers_queries_and_untrusted_pushes,
term6_runner_counts_match_orchestration_report,
term7_runner_usage_matches_window_report_and_unknown.
Each subprocess must now prove the exact named test started and passed, with zero
skips, as well as exiting successfully. Builder's evidence checks inject missing,
skipped, wrong-name and successful results without installing or opening sockets.

Policy migration: files accept command=['claude'], codex_command=['codex'],
permission_mode in auto/default/acceptEdits/plan, and codex_sandbox in
read-only/workspace-write. Programmatic fake adapters may inject fixture argv.
Legacy {orch} helper policies are rejected explicitly because rt19's helper is not
installed; configure an installed helper (the {runtime} placeholder is the installed
orchestration directory) or children_check=null. No rt19 path is consulted at runtime.

API-23 remains unchanged: commands.jsonl is append-only. Intake compacts only its
in-memory logical id windows and durable cursor. Large audit files may exceed the
existing archive per-file bound and must be handled by the existing refusal/owner
backup path; R2 never silently discards them. Database-restore cursor recovery and
real provider/day measurements remain the owner decisions already listed in round 1.
