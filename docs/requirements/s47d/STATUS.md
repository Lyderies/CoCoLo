# S47d status (builder, branch feat/s47d-claude, base batch/0888 d6049246 after F2; was d772b44b) — 2026-12-06

NOTE (fix round 1): the Claude launch is now `75fe7e9b...` (R3 auto-memory off); the `b8035935...` results below were
rerun on it (comparison + live a-e, both builds, all passed); see 'Fix round 1' at the end.

## Outcome
- S47D-1 DONE: every Claude child launches with `--setting-sources ""` (`child_launch.CLAUDE_NO_SETTING_SOURCES`;
  bridge launch and both billing-probe builders; runner/container already). Why `project` was used and why `""` is
  safe: EVIDENCE.md. 2.1.332 under the new launch: comparison passed, live probes a-e all passed (d: no planted
  project or user instruction, setting, hook or MCP server loaded), one identity (sha256 5b8214f8..., launch b8035935...).
- S47D-2 DONE: `cc-plugin-verbs` is the spinner's words (one `ui.verbs` hook, no call); switched off with the other
  built-ins (`CLAUDE_DISABLED_PLUGINS`); allow-list unchanged (`cc-plugin-privacy` only).
- S47D-3 DONE: the exact `system/ui_invalidate` frame is ignored before init (at most 4; any variant or other frame
  still `missing_init_frame`; init checks unchanged), bridge run and billing probe.
- S47D-4 DONE: 2.1.337 (newest release, sha256 75b51a9f..., = publisher manifest) compared with 2.1.332 (passed,
  listed differences only) and live a-e all passed, same identity (launch b8035935...) -> both Claude pins widened to
  `>=2.1.0,<2.2.0` / `2.1.0`..`2.2.0` (S47C-4 pass rule). Gate record `tests/fixtures/s47d/claude-gates.json`.
- Docs: bridge.py Claude comment (S47c history + S47d), child_launch comments, routing.md, security-model.md,
  getting-started.md, CHANGELOG (S47d entry, package 0.8.89 after F2).

- F1 DONE (S47D-F1): managed CLAUDE.md / `.claude/rules` (`bridge.MANAGED_INSTRUCTION_PATHS`, macOS
  `/Library/Application Support/ClaudeCode/`, Linux `/etc/claude-code/`) refuse every Claude launch and probe with
  `managed_instructions_present`; `managed_configuration_present()` includes them, so the gated launch, client check
  and billing worker refuse too. Tests `test_s47d_claude.ManagedInstructionTests` (fake managed root in the test temp
  folder): red first (dispatch and probe not refused, 4 failures + 7 errors), green after.
- F2 DONE (S47D-F2): `git rebase --onto batch/0888 d772b44b feat/s47d-claude` applied with no conflict and nothing
  resolved by hand (base d6049246; CHANGELOG and the catalogue auto-merged). Besides the expected api3 raw files and
  api3/STATUS.md wording, the published base also carries fadcd113, e3dd232e, 1ba5c460 (batch final-review
  corrections), none touching S47d files except CHANGELOG/catalogue. VERSION 0.8.89, runtime-releases 0.8.89 entry
  (0.8.88 unchanged), Claude previous-release 0.8.88 (source d6049246, same bundle eb34209d...), floor tests moved
  (assertions.md A8-A11). Test `test_s47d_claude.VersionRecordTests` red (no 0.8.89 entry) -> green.

## Tests (PY = cocolo-tfvenv, COCOLO_SKIP_REAL_PODMAN=1, fresh TMPDIR)
- Red first: `tests.test_s47d_claude` 9 tests, 9 failing subtests + 1 error (S47D-1/2/3), 3 s. Green after the code:
  9 OK (3 s). S47D-4 tests red before the pin change: 3 of 6 failing (pins x2, comment); green after: 15 OK (3 s).
- Directly affected before the assertion updates: test_bridge, test_claude_init_plugins, test_s1_child_launch,
  test_s17c_installed_catalogue failed on the old launch values, test_s47c_clients on the G1 binding (233 s run);
  changes listed in assertions.md (A1-A6h).
- Catalogue `scripts/test-requirements.json` regenerated twice byte-identical (+39 lines: S47D-1..4).
- `parallel_tests.py --jobs 3 --module ...` over 30 codex modules (test_bridge, test_s47c_clients, test_s47d_claude,
  test_claude_init_plugins, test_s33g_check_client, test_routing, test_providers, test_s17c_installed_catalogue,
  test_billing_probe_worker, test_billing_probe_api, test_claude_structured_output, test_project_driver,
  test_s44a_usage_install, test_diagnostic_delivery, test_b4t_record_after_handover, test_status_write_frequency,
  test_event_shapes, test_claude_activity, test_lifetime_cap_guard, test_s1_child_launch, test_a2a3_followups,
  test_launch_signature_preparation, test_runtime_release, test_s14g_hold_queries, test_b4m_compatibility,
  test_health_ledger_fix, test_s18_security_corrections, test_s15_contract_caps, test_account_lane_restart,
  test_upd0888_handover_stop) + root test_generate_test_metadata, test_test_framework, test_s53g_off,
  test_s53g_enforce, test_download_layout, test_s33d_terminal_release: 94 units, 316 s, `metadata_errors: []`.
  Failed: test_routing (the shipped Claude pin; updated, assertions.md A7, then OK alone), test_runtime_release
  (expected, item 3 below), test_lifetime_cap_guard (pre-existing: its 10 problems are all in launch_journal.py,
  takeover_journal.py, service_restart.py, takeover_owner.py, untouched since the base d772b44b).
- ruff clean; `git diff --check` clean.
- NOT run: `--affected` (bridge.py/child_launch.py are imported almost everywhere; the primary runs it before merge:
  `$PY -B scripts/parallel_tests.py --affected d772b44b`).

## Needs a decision (primary/owner)
1. Range: S47C-4's pass rule gives `<2.2.0` (applied); `<2.1.338` would keep the checked build at the top.
2. (F1 closed, see Outcome.)
3. (runtime digest recorded as 0.8.89 by F2.)
4. (`test_lifetime_cap_guard` passes on the new base: fadcd113 fixed it.)

## F1/F2 run (after the rebase, base d6049246)
- `parallel_tests.py --jobs 3 --module` codex test_s47d_claude, test_s47c_clients, test_bridge, test_routing,
  test_runtime_release, test_lifetime_cap_guard, test_b4t_takeover_store, test_b4t_native_p69,
  test_upd0888_older_install_bytecode, test_s1_child_launch, test_s18_security_corrections, test_billing_probe_worker,
  test_s33g_check_client, test_lost_run_settlement, test_claude_init_plugins + root test_generate_test_metadata +
  claude test_previous_release_catalogue, test_previous_release_recorded: 41 units, 0 failed, 152 s; its only metadata
  error (the renamed floor check, A9) fixed in the catalogue, then 5 units `metadata_errors: []` (28 s).
- Catalogue regenerated twice byte-identical; ruff clean. NOT run: `--affected d6049246` (primary's).

## Resume
Reinstall a build: `HOME=<disposable> npm install --prefix build/s47d/clis/claude-<v> --cache <disposable> @anthropic-ai/claude-code@<v>`
and check its sha256 against EVIDENCE.md. Comparison: export Phase B and overlay as in EVIDENCE.md, then
`python -B docs/requirements/s47d/compare_clients.py <export> build/s47d/clis <out> claude:2.1.332,2.1.337`.
Live: `env -i PATH=/usr/bin:/bin HOME=$HOME TMPDIR=<short> LANG=C.UTF-8 $PY -B -I docs/requirements/s47d/live_checks.py claude <v> <a-e> <out>`.
`build/s47d/` deleted at the end of the unit.

## Fix round 1 (R1-R3; review 040-s47d-review-run-20261206-165701)
- R1 DONE: `passed_on(..., live=)`: a live record needs exactly probes a-e, all passed; only a comparison record may
  omit probes. Test `RecordedGateTests.test_a_live_record_needs_exactly_probes_a_to_e_all_passed`: red (live record
  with probes deleted was admitted: 1 failure + 7 errors), green after (7 OK).
- R2 DONE: `test_s47c_clients` stale-record test also asserts each mutation changes the CURRENT digest (A12); red shown
  with a temporary no-op Claude mutation; A6b text corrected.
- R3 DONE: auto-memory CLOSED (`autoMemoryEnabled: false` in every Claude child's settings; live red on the old launch:
  populated MEMORY.md loaded; green after: comparison + live a-e on 2.1.332 and 2.1.337 under `75fe7e9b...`, all passed,
  memory not loaded); env overrides CANNOT LOAD (tested); remote settings / policy limits OPEN and stated (code comment,
  security-model.md). Tests `RemainingSourceTests` (3): red 7 failures + 1 error, green after; env test held before
  (red by mutation). Gate record re-pointed to the new digest (A16), 0.8.89 runtime digest refreshed (A17), s17c
  transcript (A15). EVIDENCE.md section R3; CHANGELOG line.
- Runs: modules test_s47d_claude, test_s47c_clients, test_bridge, test_s1_child_launch, test_s17c_installed_catalogue,
  test_claude_init_plugins, test_claude_gate_transport, test_s18_security_corrections, test_s53g_health_enforce,
  test_billing_probe_worker, test_routing, test_runtime_release, test_lifetime_cap_guard, test_s33g_check_client,
  test_upd0888_older_install_bytecode, test_b4t_takeover_store, test_b4t_native_p69 + root test_generate_test_metadata
  + claude test_previous_release_catalogue/recorded: 42 units, 143 s, only s17c failed (A15), then s17c/s47d/s47c 3
  units green 18 s, `metadata_errors: []`. Catalogue regenerated twice byte-identical. NOT run: `--affected d6049246`
  (primary's).
- Open for the primary/owner: (1) an init fence on `memory_paths` (stop a child whose init reports auto-memory) would
  hold for unverified 2.1.x builds too; not added (new reason code). (2) Remote managed settings stay an open
  administrator-tier channel.
- build/s47d (private installs, Phase B export, raw live summaries) deleted after the record.

## S47D-R4 (primary decision after fix round 1)
- DONE: an init frame naming any memory source (non-empty `memory_paths`, or any other key naming memory with a
  non-empty value: `child_launch.claude_init_reports_memory`) stops the child with `init_memory_present`: bridge run
  (also the contained bridge, same frame check), billing probe, and the runner session (`ClaudeTransport._read` ends
  the session with `{"type": "_eof", "reason": "init_memory_present"}`, passing nothing of it on). The check runs after
  every existing init check, so their reasons are unchanged. Registered in `codex_worker.CLAUDE_OUTCOMES`,
  `dispatch_api._CLAUDE_OUTCOMES`, `billing_probe_contracts.PROBE_INIT_REASONS` (so PROBE_COMPLETION_REASONS) and
  `refusal_steps.EXACT`. The fixed in-image container command's output is not parsed by CoCoLo (no init check there
  before either); a contained bridge goes through the bridge run check.
- Tests `test_s47d_claude.InitMemoryTests` (5): red 21 failures, green after. A18-A20.
- Run: codex test_s47d_claude, test_s47c_clients, test_bridge, test_refusal_steps, test_reply_shape_compatibility,
  test_billing_probe_worker, test_billing_probe_api, test_claude_init_plugins, test_runtime_release,
  test_s1_child_launch, test_s17c_installed_catalogue, test_contracts, test_b4m_compatibility + root
  test_generate_test_metadata: 33 units, 0 failed, 109 s, `metadata_errors: []` (test_reply_shape_live is a soak
  module, not run). Catalogue regenerated twice byte-identical.

## Fix round 2 (K1-K4, LAST; review 040-s47d-r1-confirm-run-20261206-173806)
- K1 DONE: the fixed in-image container command is EXCLUDED explicitly: launch-site comment
  (`ClaudeAdapter.container_command`), security-model.md, `docs/requirements/s26/GO-LIVE-BLOCKERS.md` item 15 (the
  contained Claude path must run the same init checks, init_memory_present included, before activation). Wording
  narrowed in child_launch (S47D-1 comment, detector docstring) and security-model.md to what runs (bridge run +
  billing probe: every visible control and memory; runner session: memory only; container: none, off until S26);
  "first frame" -> "init frame" (both places). Tests `ContainedPathExclusionTests` (2: unreachable while the
  gates are closed + single call site + launch-site/go-live text; wording).
- K2 DONE: `ClaudeTransport._read` stops the session's process group itself (SIGTERM, SIGKILL; 2 s each) before
  `_eof`/`init_memory_present`. Tests `RunnerProcessStopTests` (real one-line Python child): memory -> group empty and
  released without the runner's close; no memory -> keeps running.
- K3 DONE: both R3 tests strengthened (assertions.md A21/A22). Env test now covers all six Claude model paths through
  their product environment builders and the client's own auto-memory switch (read from both builds): it found a real
  gap, the gate path passed its caller's `CLAUDE_CODE_DISABLE_AUTO_MEMORY=0` (forces memory on) and the other source
  variables through; fixed (`child_launch.CLAUDE_SOURCE_VARIABLES` removed from every Claude model child). Fails with
  the R3 setting reverted (all six paths). Policy test now also drives the checks it names; fails with the R4
  detector reverted.
- K4 DONE: explicit field `child_launch.CLAUDE_INIT_MEMORY_FIELDS = ('memory_paths',)`, recorded from both builds'
  declared init schema and init-frame builder (`tests/fixtures/s47d/claude-init-fields.json`, EVIDENCE.md fix round
  2); the name rule stays only as a fail-closed fallback. Test `InitMemoryFieldTests` (no recorded field false-trips).
- Red first (before any product change): 8 tests, 5 failures + 1 error (K1 x2, K2, K3 x2, K4), the no-memory runner
  control and the auto-memory test passing; 7 s. Green: test_s47d_claude 34 OK (7 s) after refreshing the 0.8.89
  digest (A23).
- Run: parallel_tests --jobs 3, codex test_s47d_claude, test_s47c_clients, test_bridge, test_s1_child_launch,
  test_s17c_installed_catalogue, test_claude_init_plugins, test_audit_a4r_runner, test_s26_container_dispatch,
  test_s20_security, test_s20_logins, test_runtime_release, test_billing_probe_worker, test_billing_probe_api,
  test_s18_security_corrections, test_providers, test_refusal_steps, test_s33g_check_client, test_a2a3_followups,
  test_launch_signature_preparation + root test_generate_test_metadata: 41 units, 677 tests, 0 failed, 116 s,
  `metadata_errors: []`. Catalogue regenerated twice byte-identical (+K1-K4). ruff clean. NOT run: `--affected`
  (primary's: `$PY -B scripts/parallel_tests.py --affected d6049246`).
- build/s47d (private installs) and the scratch homes deleted after the record.

## Acceptance corrections (A1, A2; review 040-s47d-r2-confirm-run-20261206-175844, NOT READY, no HIGH)
- A1 (S47D-A1) GAP CONFIRMED, FIXED: the runner session had no managed-source check (`ClaudeTransport.start` spawned
  with a managed CLAUDE.md, rules folder, empty rules, dangling link or managed settings present). Now `start` asks
  `ClaudeAdapter.managed_configuration_refusal(bridge)` first and raises `ValueError(<reason>)` before any
  `ProcGroup`; `Runner.begin_session` logs `start_failed` with `managed_instructions_present` (or
  `managed_settings_present`), starts nothing, leaves no unretired session and closes the launch interval.
  Tests `RunnerManagedSourceTests` (fake managed root in the test temp folder; a marker-writing fake child; the
  spawn counted at `ProcGroup`): red 4 failures + 2 errors (transport: ValueError not raised, spawned 4 times) and
  1 failure (runner: begin_session True); green after (2 OK). Control case spawns with no managed source.
- A2 (S47D-A2) docs only: docs/security-model.md and the CHANGELOG S47d entry say the remote managed settings /
  policy limits apply only to organisation-managed accounts, a personal subscription receives none (the checked
  account received `{}`), and they are outside CoCoLo's control; security-model and CHANGELOG F1 lines now also name
  the runner session. Test `RemotePolicyResidualTests` red (2 failures) -> green.
- 0.8.89 digest refreshed (A24). Catalogue regenerated twice byte-identical (+S47D-A1/A2). ruff clean.
- Run: parallel_tests --jobs 2, codex tests.test_s47d_claude, test_audit_a4r_runner, test_s32_runner,
  test_s1_child_launch, test_runtime_release, test_s47c_clients, test_b4m_compatibility, test_upd0888_handover_stop +
  root test_generate_test_metadata, test_s53g_off, test_s53g_enforce: 14 units, 0 failed, 57 s, `metadata_errors: []`.
  NOT run: `--affected d6049246` (primary's).
