# Batch 0.8.83 status

- Base d222df7e, branch merge/batch-0883: installed 0.8.82 (5fbd9d0a) plus fix/install-journal, fix/publish-hygiene and fix/prompt-stdin. No commit or install authorized.
- Bump: VERSION 0.8.83; runtime digest 44fa69b96c73eefee062c80a2a2e7bb62637f2e8cca4fd3910fca7caba53925e, computed from RUNTIME_FILES with runtime_digest exactly as test_runtime_release does. All historical entries preserved, especially 0.8.82 / 0.8.81 / 0.8.80.
- Added superseded 0.8.82 Claude bundle record, source 5fbd9d0a. Its bundle inputs match 0.8.81 (only the packaging pin comment changed between those releases); existing eb34209d digest remains pinned.
- Updated takeover floor pins and fixture README, renamed floor test references in scripts/test-requirements.json. See assertions.md for every changed assertion and red evidence.
- CHANGELOG includes crash-safe install, publishing hygiene, stdin task text (owner decision 927), and the missing 0.8.82 stale-binding note.

## Verification

- Requested Codex command, from packages/codex-agents: `PYTHONPATH=../../scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_runtime_release tests.test_b4t_native_p69 tests.test_b4t_takeover_store`: 58 tests, 15.696 s, 55 passed / 3 failed. Runtime release and takeover store passed, including the new floor and older-release refusal. The three RealP69LaunchCopyTests failed in setUp before reaching assertions: collector did not start, transport_unavailable, empty collector.err. Sandbox process inspection also reported sysmond unavailable / pgrep cannot get process list. Native verification remains required: rerun this exact command outside the sandbox. No production code or assertions were changed to suppress these failures.
- Requested Claude command with PYTHONPATH=../../scripts:tests could not import claude_agents. With its local src added (`PYTHONPATH=../../scripts:tests:src`, same other environment and Python), `-B -m unittest tests.test_previous_release_catalogue` passed all 14 tests, 0.315 s.
- Requirement catalogue regenerated twice byte-identical, SHA256 2bdae3ecf300735db4a617f0e41d81bd61b5728e9474195ce1261e818df0a3a6. Root `PYTHONPATH=scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest test_generate_test_metadata`: 5 tests passed, 7.952 s.
- `~/Code/temp/cocolo-lintvenv/bin/ruff check .`: clean. `git diff --check`: clean. No affected/full run: the brief explicitly scopes tests to the named modules. No commits, installs or pushes.
- All launched test commands finished; test cleanup returned without error. Native collectors exited during startup; no test command or worker remains in flight. System-wide process enumeration is unavailable in this sandbox.

## PROMPT-STDIN-927 full-run fixes, round 2 of 2 (LAST)

- Baseline `01898881`, branch `merge/batch-0883`; uncommitted as requested. Test/fixture/evidence changes only; no product change. Runtime digest and the 0.8.83 release entry remain `44fa69b96c73eefee062c80a2a2e7bb62637f2e8cca4fd3910fca7caba53925e`; older entries untouched.
- Verifier helper's exact worker-result path assertion moved from `argv[-1]` to recorded stdin; all six affected checks are individually mapped with reason **owner 927** in `../prompt-stdin/assertions.md`. New real-pipe coverage verifies both adapters include the worker-result path on stdin and exclude it from argv.
- Watchdog selector double corrected from `(None, None)` to a stdout `SelectorKey`/read-event mask, as required by Python's selectors contract; no production or watchdog/fence assertion change. Exact owner-927 cap-shape records added for `bridge.py::run_child` and `container_runtime.py::_spec_problems`; health-holds test and live cap registry unchanged.
- Red: 3 checks / 0.361 s reproduced both watchdog errors and the cap failure; host check blocked by socket denial. Requested six modules: 158 / 23.071 s, 75 passed / 83 sandbox failures (81 collector-socket setup failures, 2 process-tracking refusals). Native rerun of the brief's exact command remains required; no product/test relaxation to hide these limits.
- Focused green: watchdog ownership + health holds + prompt stdin + lifetime cap guard + runtime release: 72 passed / 3.881 s. Root metadata proof: 5 passed / 8.094 s worker time, `metadata_errors: []`, `failed_units: []`.
- Catalogue twice byte-identical / 7.402 s, SHA256 `2f9fafd783de5cc82de53731945e7eee3dae317cdc86b820c14165ef45fa4c29`. Root Ruff and diff checks clean. No full/affected or unrelated failure-module run. Evidence and exact remaining native command are in `../prompt-stdin/STATUS.md` and `fix-r2-*` files beside it.
- All task-owned test commands/workers finished; fake providers reaped. Global `ps` remains sandbox-denied. No commit, install or push.

