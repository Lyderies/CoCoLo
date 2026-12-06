# S47d status (builder, branch feat/s47d-claude, base d772b44b) — 2026-12-06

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
  getting-started.md, CHANGELOG (S47d entry under 0.8.88; no version bump).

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
2. F1 managed CLAUDE.md / `.claude/rules` under `/Library/Application Support/ClaudeCode` load regardless of sources
   and are not refused (EVIDENCE.md, Findings).
3. `test_runtime_release` fails as expected until the primary refreshes the runtime digest for 0.8.88 at merge.
4. `test_lifetime_cap_guard` fails on the base already (batch 0.8.88 files; not this unit's).

## Resume
Reinstall a build: `HOME=<disposable> npm install --prefix build/s47d/clis/claude-<v> --cache <disposable> @anthropic-ai/claude-code@<v>`
and check its sha256 against EVIDENCE.md. Comparison: export Phase B and overlay as in EVIDENCE.md, then
`python -B docs/requirements/s47d/compare_clients.py <export> build/s47d/clis <out> claude:2.1.332,2.1.337`.
Live: `env -i PATH=/usr/bin:/bin HOME=$HOME TMPDIR=<short> LANG=C.UTF-8 $PY -B -I docs/requirements/s47d/live_checks.py claude <v> <a-e> <out>`.
`build/s47d/` deleted at the end of the unit.
