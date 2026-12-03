# Named validation — S52 install journal, round 1

All commands ran from the repository root with `COCOLO_SKIP_REAL_PODMAN=1`, `TMPDIR=/tmp/claude-501/instj`, and the read-only `~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest`. Root modules used `PYTHONPATH=scripts:tests`; Codex modules added `:packages/codex-agents` so their `tests` package resolves from the root.

| Log | Tests | Seconds | Result |
|---|---:|---:|---|
| [green.log](green.log) | 7 | 49.172 | OK |
| [root-green.log](root-green.log) | 149 | 129.913 | FAILED (failures=4, errors=2) |
| [codex-green.log](codex-green.log) | 123 | 100.179 | FAILED (failures=5) |
| [bytecode-green.log](bytecode-green.log) | 21 | 18.086 | OK |
| [umbrella-upgrade-green.log](umbrella-upgrade-green.log) | 42 | 129.412 | OK |
| [wizard-consumers.log](wizard-consumers.log) | 148 | 15.247 | FAILED (errors=8) |
| [wizard-effects.log](wizard-effects.log) | 113 | 33.806 | FAILED (errors=2) |
| [codex-final.log](codex-final.log) | 124 | 50.889 | FAILED (failures=4) |

The initial Codex run caught one real regression: a handled bytecode staging failure left a new pending marker. The existing before/after tree equality stayed unchanged; the implementation was fixed. `bytecode-green.log` and `codex-final.log` show that control green.

## Module selections

- `green.log`: `root:test_install_journal`.
- `root-green.log`: `root:test_install`, `root:test_install_b`, `root:test_install_c`, `root:test_install_d`, `root:test_install_report_validation`, `root:test_setup_wizard_git`, `root:test_setup_wizard_steps`, `root:test_setup_wizard_refusals`, `root:test_setup_wizard_source`.
- `codex-green.log`: `codex:tests.test_installer`, `codex:tests.test_installer_2`, `codex:tests.test_bytecode_update`, `codex:tests.test_setup_bytecode_exit_proof`, `codex:tests.test_setup_bytecode_exit_proof_2`, `codex:tests.test_verified_bytecode`, `codex:tests.test_lifetime_cap_guard`.
- `bytecode-green.log`: `codex:tests.test_bytecode_update`.
- `umbrella-upgrade-green.log`: `root:test_install_claude_upgrade`, `root:test_install_claude_upgrade_b`, `root:test_install_claude_upgrade_b_2`, `root:test_install_claude_upgrade_c`, `root:test_install_claude_upgrade_c_2`, `root:test_install_claude_upgrade_d`, `root:test_install_claude_upgrade_d_2`, `root:test_install_claude_upgrade_e`.
- `wizard-consumers.log`: `root:test_engine_session`, `root:test_login_start`, `root:test_setup_vm_flow`, `root:test_setup_w13_starts`, `root:test_s33g_setup`, `root:test_download_layout`, `root:test_entrypoint_inventory`, `root:test_measure_test_behaviour`.
- `wizard-effects.log`: `root:test_setup_wizard_effects`, `root:test_setup_wizard_progress`, `root:test_setup_wizard_terminal`, `root:test_setup_vm_step`, `root:test_cancel_effects`, `root:test_s33e_wizard`, `root:test_setup_update_suw_stopped_2`.
- `codex-final.log`: `codex:tests.test_installer`, `codex:tests.test_installer_2`, `codex:tests.test_bytecode_update`, `codex:tests.test_b4t_takeover_owner`, `codex:tests.test_lifetime_cap_guard`.

## Native handoff

The six failing/erroring cases in `root-green.log` reproduce on exact original HEAD product bytes (`native-baseline.log`: 6 tests, 7.190 s, 4 failures + 2 errors). Five need a private working folder unavailable in this sandbox; the owner-key case fails the state-root location policy.

The four remaining Codex failures reproduce on original HEAD (`codex-native-baseline.log`: 4 tests, 8.705 s, 4 failures): three require native operational-check verification; the partition-backup case needs a healthy collector. Final product files were restored byte-for-byte after each baseline probe.

The eight errors in `wizard-consumers.log` and two in `wizard-effects.log` occur in the unchanged `test_setup_sh.account_home_folder` fixture before application execution: sandbox permission denied creating `~/.cache/agent-orch-tests/run-*`. No refusal was worked around. Native reruns are needed for `test_engine_session`, `test_setup_w13_starts`, and `test_setup_update_suw_stopped_2` as well as the root/Codex failure cases named in the JSON/logs.

Unrun relevant native compositions: `root:test_setup_sh`, its `test_setup_wizard_direct*` pty modules, `root:test_session_core`, `root:test_test_framework_integration`, and `codex:tests.test_host_commands_cli`. The known cache/socket/private-folder prerequisites are unavailable here. All modules outside the explicit selections are unrun. No full/affected run was made, as directed by the brief.

Two initial registry attempts were discarded: the checker reports metadata errors but still runs tests, and its restart overlapped the first attempt. Both exited before the final serial registry pass. The rationale was moved into the class requirements decorator, which otherwise overwrites the class attribute. Only the final serial result is validation evidence.

The sandbox also denied `ps`; external process enumeration was unavailable and was not bypassed. Every launched test/worker session is awaited before handoff; no full run is in flight.

## Final serial registry proof

`PYTHONPATH=scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=/tmp/claude-501/instj ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --jobs 1 --module root:test_install_journal --module root:test_generate_test_metadata --module root:test_test_framework` passed all 50 tests. The four sequential workers took 64.304 s total; `metadata_errors: []`, no budget failures. [registered.json](registered.json) retains outcomes/log tails without depending on temporary files.
