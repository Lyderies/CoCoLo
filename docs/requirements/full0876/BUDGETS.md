# 0.8.76 budget flaps: re-base and splits (decision 528)

Source: four 0.8.76 full runs (c, d, e, f; every test passing except root:test_identifiers_parity, environment). Seconds are the module budget measure (sum of the module's fragments, as the run reports). Alone = `parallel_tests.py --module`, one module at a time, COCOLO_SKIP_REAL_PODMAN=1 (real-podman classes skipped), job seconds including per-fragment start-up.

Finding: every module split in 0.8.75/0.8.76 to <= 36 s alone still ran 55-66 s in full runs. Full-run time is 1.5x to 2.3x the alone time (contention plus about 8 s start-up per fragment), and run f was 1.15x run c. A 60 s budget therefore needs parts of <= ~27 s alone, not <= 35 s; the new parts are 8 to 27 s alone (largest: test_project_start_backoff_2 27.0, test_setup_update_suw 26.1, test_setup_update_answers_2 25.4, test_synchronized_races_2 25.4, test_setup_straight_billing_answers_2 25.1 (one test, not splittable)).

## Debt modules (rule 238 A: ceiling = max of the four runs x 1.10, never lowered)

| module | c | d | e | f | max | alone | max/alone | old ceiling | new ceiling | action |
|---|---|---|---|---|---|---|---|---|---|---|
| codex:tests.test_project_driver | 485.7 | 482.5 | 498.6 | 557.3 | 557.3 | 470.3 | 1.18 | 520.37 | 613.02 | raised |
| codex:tests.test_bridge | 304.0 | 302.4 | 308.3 | 312.9 | 312.9 | 245.0 | 1.28 | 368.25 | 368.25 | kept (max x 1.10 below current) |
| root:test_setup_sh | 201.1 | 200.3 | 206.3 | 221.0 | 221.0 | 145.5 | 1.52 **>1.5x** | 203.64 | 243.09 | raised |
| codex:tests.test_write_merge | 174.0 | 172.7 | 179.9 | 202.3 | 202.3 | 126.8 | 1.59 **>1.5x** | 247.71 | 247.71 | kept (max x 1.10 below current) |
| codex:tests.test_trial_run_driver_bugs | 87.4 | 87.2 | 87.1 | 88.0 | 88.0 | 60.8 | 1.45 | 103.34 | 103.34 | kept (max x 1.10 below current) |
| codex:tests.test_bytecode_takeover_native_active | 73.1 | 73.2 | 73.8 | 74.7 | 74.7 | 49.7 | 1.50 **>1.5x** | 79.2 | 82.13 | raised |
| root:test_setup_straight_billing | 72.8 | 72.1 | 73.6 | 74.1 | 74.1 | 45.3 | 1.63 **>1.5x** | 75.9 | 81.5 | raised |
| codex:tests.test_container_stop | 62.6 | 63.1 | 63.3 | 66.7 | 66.7 | 33.1 | 2.02 **>1.5x** | 72.23 | 73.36 | raised |
| codex:tests.test_bytecode_takeover_native | 64.1 | 63.9 | 64.0 | 64.7 | 64.7 | 43.9 | 1.47 | 69.3 | 71.18 | raised |
| root:test_setup_straight_billing_signature | 61.2 | 60.9 | 61.5 | 61.5 | 61.5 | 37.6 | 1.64 **>1.5x** | 68.2 | 68.2 | kept (max x 1.10 below current) |
| codex:tests.test_b2_service_outcome_paths | 6.8 | 6.6 | 6.6 | 6.5 | 6.8 | n/a | n/a | 69.16 | 69.16 | kept (max x 1.10 below current) |
| codex:tests.test_session_guard | 1.5 | 1.7 | 1.6 | 1.6 | 1.7 | n/a | n/a | 7.23 | 7.23 | kept (max x 1.10 below current) |

Notes on debt modules: test_b2_service_outcome_paths (6.5-6.8 s) and test_session_guard (1.5-1.7 s) are far under their budget (retirable; left as is, not part of this unit). test_container_stop alone is understated (real-podman tests are skipped in unit runs), so its ratio is not a contention finding. test_project_driver alone is 470 s against 482-557 s in full runs (1.03-1.19x): the module is large, not contended; run f was the whole machine 10-15% slower. Over 1.5x alone: test_write_merge 1.60 (runs c-e 1.4x; run f 202 s), test_setup_straight_billing 1.64, test_setup_straight_billing_signature 1.64, test_setup_sh 1.52, test_bytecode_takeover_native_active 1.50 (all one-test or process-heavy scenario modules; contention rather than size is possible for write_merge; its ceiling was already 247.71 so nothing was raised).

## Non-debt modules over ~54 s in any of the four runs

| module | c | d | e | f | max | alone before | alone after: home; parts | action |
|---|---|---|---|---|---|---|---|---|
| root:test_setup_update_b4t | 56.8 | 56.5 | 58.3 | 66.0 | 66.0 | 37.2 | test_setup_update_b4t 18.8; test_setup_update_b4t_2 18.7 | split by test or class |
| codex:tests.test_installer | 56.5 | 56.5 | 58.9 | 65.9 | 65.9 | 33.6 | test_installer 20.3; test_installer_2 13.6 | split by test or class |
| codex:tests.test_admission_history_growth | 52.5 | 52.3 | 55.9 | 65.0 | 65.0 | 28.0 | test_admission_history_growth 16.1; test_admission_history_growth_2 12.8 | split by test or class |
| codex:tests.test_host_slots | 59.6 | 60.3 | 61.1 | 64.7 | 64.7 | 42.5 | test_host_slots 20.0; test_host_slots_2 21.9 | split by test or class |
| codex:tests.test_synchronized_races | 55.5 | 55.9 | 59.5 | 63.9 | 63.9 | 33.2 | test_synchronized_races 8.3; test_synchronized_races_2 25.4 | split by test or class |
| codex:tests.test_container_runtime | 59.3 | 58.1 | 60.3 | 63.4 | 63.4 | 11.2 | test_container_runtime 11.1; test_container_runtime_2 0.2; test_container_runtime_3 0.2 | split by test or class |
| root:test_install_claude_upgrade_b | 54.1 | 54.6 | 57.3 | 63.3 | 63.3 | 34.4 | test_install_claude_upgrade_b 15.6; test_install_claude_upgrade_b_2 20.6 | split by test or class |
| root:test_install_claude_upgrade_c | 55.0 | 55.2 | 58.0 | 63.1 | 63.1 | 35.0 | test_install_claude_upgrade_c 18.8; test_install_claude_upgrade_c_2 17.9 | split by test or class |
| root:test_setup_update_failures | 53.7 | 53.8 | 55.7 | 63.1 | 63.1 | 34.7 | test_setup_update_failures 19.0; test_setup_update_failures_2 14.9 | split by test or class |
| root:test_setup_update_answers | 56.3 | 56.5 | 57.8 | 62.9 | 62.9 | 37.3 | test_setup_update_answers 10.8; test_setup_update_answers_2 25.4 | split by test or class |
| root:test_setup_straight_billing_answers | 53.9 | 53.5 | 55.1 | 62.9 | 62.9 | 33.3 | test_setup_straight_billing_answers 8.0; test_setup_straight_billing_answers_2 25.1 | split by test or class |
| codex:tests.test_setup_bytecode_exit_proof | 54.2 | 54.6 | 59.3 | 62.9 | 62.9 | 32.0 | test_setup_bytecode_exit_proof 20.9; test_setup_bytecode_exit_proof_2 11.3 | split by test or class |
| root:test_install_claude_upgrade_d | 53.9 | 53.5 | 57.3 | 62.1 | 62.1 | 33.0 | test_install_claude_upgrade_d 19.4; test_install_claude_upgrade_d_2 15.4 | split by test or class |
| codex:tests.test_project_start_backoff | 54.9 | 55.5 | 56.5 | 62.0 | 62.0 | 41.5 | test_project_start_backoff 16.2; test_project_start_backoff_2 27.0 | split by test or class |
| codex:tests.test_host_commands_cli | 54.1 | 54.5 | 58.3 | 61.2 | 61.2 | 33.7 | test_host_commands_cli 14.7; test_host_commands_cli_2 19.7 | split by test or class |
| codex:tests.test_account_billing_jobs | 51.3 | 51.2 | 53.3 | 59.1 | 59.1 | 32.8 | test_account_billing_jobs 14.4; test_account_billing_jobs_2 18.3 | split by test or class |
| root:test_setup_update_suw | 55.6 | 55.3 | 56.5 | 58.7 | 58.7 | 37.5 | test_setup_update_suw 26.1; test_setup_update_suw_2 12.0 | split by test or class |
| codex:tests.test_project_start_drain | 56.8 | 56.9 | 57.1 | 58.4 | 58.4 | 40.2 | test_project_start_drain 21.7; test_project_start_drain_2 21.1 | split by test or class |
| root:test_setup_update_suw_stopped | 48.9 | 49.2 | 50.9 | 58.2 | 58.2 | 31.3 | test_setup_update_suw_stopped 19.6; test_setup_update_suw_stopped_2 12.2 | split by test or class |
| root:test_setup_wizard_direct_f | 51.2 | 51.4 | 54.7 | 57.2 | 57.2 | 33.6 | test_setup_wizard_direct_f 22.6; test_setup_wizard_direct_l 10.7 | split by test or class |
| codex:tests.test_merge_library_adversarial | 55.7 | 56.1 | 56.1 | 56.5 | 56.5 | 55.7 | test_merge_library_adversarial n/a | no change: exclusive module, runs 55.7-56.5 s (spread 1.4%), 6% under its 60 s budget; Adversarial is inherited by 7 other modules, not split |
| root:test_setup_wizard_direct_g | 51.1 | 51.3 | 54.3 | 56.4 | 56.4 | 33.4 | test_setup_wizard_direct_g 22.8; test_setup_wizard_direct_m 11.3 | split by test or class |
| root:test_setup_wizard_direct_b | 49.7 | 50.4 | 53.2 | 55.9 | 55.9 | 32.6 | test_setup_wizard_direct_b 21.7; test_setup_wizard_direct_h 10.6 | split by test or class |
| root:test_setup_wizard_direct_d | 49.3 | 49.1 | 52.8 | 55.9 | 55.9 | 32.0 | test_setup_wizard_direct_d 16.4; test_setup_wizard_direct_j 15.4 | split by test or class |
| codex:tests.test_open_withdrawal_successor | 54.7 | 54.6 | 54.5 | 55.1 | 55.1 | 52.6 | test_open_withdrawal_successor 4.2; test_open_withdrawal_successor_b 24.6; test_open_withdrawal_successor_c 24.1 | split by test or class |
| root:test_setup_wizard_direct_e | 48.6 | 48.6 | 51.6 | 54.3 | 54.3 | 33.2 | test_setup_wizard_direct_e 23.1; test_setup_wizard_direct_k 10.4 | split by test or class |
| root:test_setup_update_service | 51.1 | 51.2 | 52.5 | 54.2 | 54.2 | 34.2 | test_setup_update_service 21.4; test_setup_update_service_2 13.1 | split by test or class |

## Notes

- How the splits were made: test methods or whole test classes moved verbatim by a script (/tmp scratch tool, not kept) into a new `<module>_2` module; a method move creates `class C(<home class>)` in the part (helpers stay in the home module) and sets every other inherited test to None so each test runs once; a class move copies the class verbatim and imports its base classes and helpers from the home module. Imports unused after the move were removed (ruff F401). Tests that other modules reference by name (`AdmissionHistoryGrowthTests("test_coverage_finds_...")`) and the classes other modules inherit helpers from (InstallerTests, AdmissionHistoryGrowthTests, AdmissionCaptureLimitTests, AccountBillingJobTests, DuplicateHostResultRaceTests) stay in the home module.
- Counts: 9072 tests discovered before and after (multiset of Class.method identical); 562 test modules after (533 before, +29); requirement links 3758 before and after; scripts/test-requirements.json regenerated twice byte-identical, 58 stale old-location check keys of moved tests pruned (the generator keeps committed keys, as in 0.8.75).
- container_runtime: RealPodmanTests (9 tests, the 40+ s of the full run) moved to test_container_runtime_2 and half of it on to test_container_runtime_3; unit runs set COCOLO_SKIP_REAL_PODMAN=1 (0.2 s each), so only the next full run (normal podman behaviour) measures them. _3 has a setUpClass that copies the pinned REAL_IMAGE into its own module globals (the inherited set-up pins it in test_container_runtime_2's).
- test_open_withdrawal_successor ran W5 plus the three lost-run settlement sets (52.6 s alone) in one class; now one module per set (home: W5 and the base set; _b; _c), each with the same class decorator.
- test_setup_wizard_direct_{h..m}: tests moved between the PARTS lists of tests/wizard_direct_parts.py (b->h, c->i, d->j, e->k, f->l, g->m); module text copied from the lettered part; nothing else changed.
- test_host_commands_cli and test_project_start_drain: one heavy test each (19 s alone) now sit alone in the _2 module; the first split by estimated time (a share of fragment time) was wrong for these two and was redone from `unittest --durations`.
- test_merge_library_adversarial: exclusive module (runs alone in a full run, ratio 1.0), four runs 55.7/56.1/56.1/56.5 s; its Adversarial class (tests added by setattr) is inherited by seven other modules; left unchanged.
- Next full run should show: no module over ~55 s except the debt modules; container_runtime_2/_3 are the unmeasured ones.
