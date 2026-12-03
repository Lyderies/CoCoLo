# ONE-EXE U1a: changed existing assertions (owner rule 2026-12-03: an existing test may change because a requirement changed)

Each row: test, old -> new, requirement. Callable/argument provenance is kept through the test observer (`tests/inproc_shim.py`
for real setup.sh runs, `DirectDriverMixin._ops_hook` for the in-process driver): every in-process call's argument text goes to
`ops.log` and its callable (module, name, source file) to `ops-sources.log`. Nothing logs an environment or a secret.

| Test | Old | New | Req |
|---|---|---|---|
| test_setup_w13_starts `test_a_full_straight_set_up_starts_python_no_more_often_than_the_measured_floor` | `len(starts) <= 17` (stand-in python3 count) | `len(starts) <= 7` (the same counter; 10 of the 17 starts were the owner tools, the clone CLI and the path helper, now in-process). Requirement id moved S37-W13r -> ONE-4 for this test | ONE-3 interim / ONE-4 |
| test_setup_w13_starts `..._at_most_five_times` | expectedFailure, <= 5 | unchanged (U1b brings the count to 2; the replacement tests of the design follow there) | - |
| tests/test_setup_sh.py stand-in python3 (harness, no assertion) | bash branches FAKE_PJ_FAIL, FAKE_UNTRUSTED, FAKE_RULE, FAKE_CLIENT_DIRS, FAKE_SCAN, FAKE_UPGRADE, FAKE_REGISTER/OBSERVE/START, FAKE_STATUS*, scratch.log | same branches, same argv text matches, in `tests/inproc_shim.py` (python, hook on `inproc.hook`); the stand-in starts the wizard through it | ONE-4 |
| tests/wizard_direct_driver.py (harness) | owner tool recognised by `-c OWNER_TOOL attest.py` argv | recognised by `attest.py <tool>` (no `-c`); the driver's `_wrapper` answers the in-process calls through `inproc.hook` and logs ops.log instead of python-full.log | ONE-4 |
| test_s33g_setup `test_both_wizard_harnesses_intercept_ranges_and_guard_resolution` | `assertIn('attest.py client-ranges', <test_setup_sh.py source>)` | the same text asserted in `inproc_shim.py`'s source, plus `assertIn('real provider executable', shim)`; the direct driver's `_wrapper` assertions are unchanged | ONE-4 |
| test_setup_wizard_source `test_every_python_the_wizard_starts_is_isolated` | unchanged assertions (`python_argv(` count >= 8, `self.python_argv(str(CLONE_CLI), *args)` present, no other interpreter list) | all kept (the CLONE_CLI argv is now the one the ONE-6 gate reads); ADDED: `inproc.execute("cli", args` in flow.py and `CLONE_CLI = ORCH_DIR / "cli.py"` + `spec_from_file_location("cocolo_clone_cli", CLONE_CLI)` in inproc.py (callable provenance) | ONE-4 |
| test_setup_sh `test_full_run_leaves_no_bytecode_quotes_commands_and_cleans_up` | clone cli.py host-command / install-codex-rule seen in python-full.log | `launched = python-full.log`; `owner` = clone cli.py lines of it; host-command and install-codex-rule asserted there; no project cli.py in `launched` | host-command / install-codex-rule asserted on `ops.log` lines (same argv text); the no-project-cli.py assert now covers python-full.log + ops.log together (stronger) | ONE-4 |

## U1b (branch one/u1b)
| Test | Old | New | Req |
|---|---|---|---|
| test_setup_wizard_source `test_every_git_call_uses_the_trusted_binary_with_helpers_off` | `assertIn('effects.owner_git_argv(self.py, "commit"', flow.py)` | `assertIn('run_inproc_op("Committing", "git", ["commit", project', flow.py)` + the git tool's argv text and `_git_tool(list(args))` asserted in inproc.py | ONE-4 |
| test_setup_w13_starts `..._at_most_five_times` (expectedFailure), `..._measured_floor` (<= 7), interim `..._follows_every_descendant_launch` (<= 14) | stand-in counts and ratchets | replaced by `test_a_full_straight_set_up_starts_python_at_most_twice` and `test_an_update_adds_at_most_one_python_start` (design table; counted through every descendant via starts.log, unknown starts fail) | ONE-3 |
| test_setup_sh `test_failure_summary_is_an_allowlist_and_never_echoes_output` | installs = python-full.log lines with `install.py install` (2) | ops.log lines with the top-level installer path + ` install` (2) | ONE-4 |
| test_setup_sh `test_changing_the_passphrase_hands_over_...` | hand-offs = python-full.log lines with `attest.py --` | ops.log lines with `attest.py --` (hand-offs are in-process) | ONE-4 |
| test_setup_sh `test_started_from_the_orchestrator...` | no `install.py` in python-full.log | none in python-full.log nor ops.log | ONE-4 |
| test_setup_update_b4t (2 tests) | `py_full.count("--apply")` | `apply_count()` = top-level `--apply` lines in ops.log (installer, prepare-bytecode) | ONE-4 |
| harness | bash stand-in branches FAKE_PLANT, FAKE_FAIL, FAKE_SLOW, FAKE_ATTEST | same branches in inproc_shim.py (FAKE_SLOW starts a real slow child inside the call and kills it on cancellation) | ONE-4 |
| tests/requirements/s37i.json | S37-W13 (<=5) and S37-W13r (<=17) statements | marked superseded by ONE-3 | ONE-3 |
