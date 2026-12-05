# CI0886: 0.8.86 Linux CI failures (run 47441549265, draft PR #10)

Branch fix/ci0886 from batch/0886 (0f80f0d8). Assertion changes: assertions.md. Not in scope: publish-hygiene, linux-limits (D477).

| Module (CI) | Cause | Product or test | Fix | Evidence |
|---|---|---|---|---|
| root:test_s53g_enforce_install#1 | `enforce.stable_interpreter` resolved `/usr/bin/python3` to `/usr/bin/python3.14`, a file a distribution upgrade removes (every guarded call would then refuse) | PRODUCT (scripts/enforce.py; not a runtime file, digest unchanged) | CI0886-1: a `python3.N` real file whose same-folder `python3` resolves to it is named by that `python3` | new R2InterpreterTests.test_a_linux_distribution_minor_version_file_is_named_by_its_python3_alias red (python3.14 returned) -> green; test_s53g_enforce_install 10/10 |
| root:test_s53g_enforce_install#0 | asserted `verify` ready; on Linux the macOS-only sandbox preflight always fails (linux-limited) | TEST | CI0886-2 (assertions.md) | module 10/10 macOS; CI reply classifies `linux-limited`, enforcement ready |
| codex:test_s37_r8b_close_after_update#0, test_rsf_s6_classify, test_rsf_s2_fence, test_health_hygiene (imports b4t_takeover_store setup), test_health_holds, test_b4t_takeover_store #0/#1, test_b4t_takeover_owner, test_b4t_takeover | `git archive`/`git show` of commit IDs from before the 2026-12-04 history rewrite; CI has only the rewritten history | TEST | CI0886-3: old IDs -> rewritten twins (identical trees) | all green locally; clone-proof below |
| codex:test_candidate_evidence_lookup (AP3) | previous-releases.json `source_commit` 782a7eed (0.8.61) is old history | DATA record + TEST message | CI0886-3: 44 source_commit records remapped; expected text updated | green locally; clone-proof below |
| (silent) test_project_start_ledger, test_upgrade_handover | same old IDs; they skip when missing, so CI skipped them | TEST | CI0886-3 | green locally, no skips |
| codex:test_app_cli_client_boundary | `learning-ingest-app` got `collector is unavailable` (transport: deadline or connect error; the reason code is not shown) | UNRESOLVED | none | not reproduced: 3/3 pass, 3/3 at background CPU priority (10x slower); server handles each request in 5-33 ms against the client's 0.25 s deadline; same socket path both sides; no Linux-only code on this path found; it PASSED on Linux in CI run 47277316193 (0.8.85 era). Ran beside test_learning_cli_records#1 (heavy). Most likely a CI-load deadline; primary: rerun the shard, and if it recurs consider showing the transport reason code |

Not changed, follow-ups for the primary:
- scripts/setup_wizard/terminal_release.py `SOURCE_COMMIT = 601207c0...` (product) is an old-history ID; it must match the
  published terminal catalogue, so changing it needs a catalogue rebuild (owner/primary decision).
- Comments in packages/claude-agents/src/claude_agents/packaging.py name old source IDs (comment only; that file is bundled,
  so editing it would change the Claude bundle digest).
- Labels only (no git object needed): scripts/e2e_checks_update_safety.py PREDECESSOR_REVISION (pinned by test_e2e_update_safety),
  measure_* script defaults, docstrings citing old commits.
- The public v0.3.4 tag still points at the old commit d3c46e84 (that is why `v0.3.4` archives work in CI).

## Clone proof (CI-like objects: rewritten history only)
`git clone --no-local --single-branch --branch fix/ci0886 --no-tags` plus the public v0.3.4 tag (old commit d3c46e84, as on
GitHub); afb6f610/782a7eed/95ebe3a5 absent, their twins present. Modules run one at a time through tools/run-tests.sh.
- base 0f80f0d8 (red, same as CI): s37_r8b errors=1, rsf_s6 errors=1 (0 ran), rsf_s2 errors=2, health_hygiene errors=1,
  health_holds errors=1, candidate_evidence_lookup failures=1, b4t_takeover_store errors=6, b4t_takeover_owner errors=1,
  b4t_takeover errors=1, project_start_ledger OK skipped=2, upgrade_handover OK skipped=2.
- fix 6b4b1b84 (green): 111, 11, 12, 18, 36, 8, 52, 66, 35, 8, 12 tests OK, no skips (~72 s in all).
Also run in the worktree: test_s53g_enforce_install 10 OK (38 s), test_s53g_enforce_r2.R2InterpreterTests 3 OK, claude
test_previous_release / _catalogue / _recorded OK, root test_generate_test_metadata 8 OK (catalogue regenerated twice,
byte-identical), test_app_cli_client_boundary 3/3 OK (+3 at background priority); ruff clean.
