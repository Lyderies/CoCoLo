# 0.8.76 full-run triage fixes (batch23, merge/batch-0876 @8a116b77)

Triage table: ~/Code/temp/orchestrator-child-liveness/reviews/040-full0876/TRIAGE.md. No product file changed.

## Existing assertions changed (old -> new, with the decided requirement)

1. tests/test_rsf_s2_fence.py `test_epoch_is_inside_the_schema_step_before_each_legacy_adoption_and_rolls_back_with_it`:
   final ledger user_version `18` -> `collector_contracts.LEDGER_SCHEMA_VERSION` (19). S17c PP-8.7 raised the ledger schema 18 -> 19
   (589322ff); the history value 23 is unchanged. Same shape as test_account_store_recovery (it already compares the constant).
2. tests/test_gate_policy.py `K03DenyClasses.ROWS` case `.agents`: rule `write_conditional_ungranted` -> `write_agent_config`
   (outcome stays refuse). S23-6a (67f8bf1f): `.agents` and other protected client settings are always denied.
3. tests/test_container_runtime.py RealPodmanTests (two places): processes carrying the marker `== 2` -> `== 3`
   (init, main, grandchild). S20-3: every child runs under --init, whose command line carries the marker too (shown with
   `ps` on the podman host: /run/podman-init, main python3, grandchild python3). The later "ends with the container" and
   "0 processes left" assertions are unchanged.
4. tests/test_setup_wizard_source.py `launch_problems`: one launch that is not Python or Git is accepted, exactly
   `self.run(..., [podman, *plan.argv])` inside `Wizard.vm_step`, and only while that function assigns `podman` from
   `effects.podman_path()` (Darwin) and `plan` from `steps.vm_plan(question, index, root, base)`, once each (S19b-4). Four
   new negative fixtures in `test_the_checks_reject_every_reviewed_bypass`: the same list outside the machine step, another
   podman list inside it, a plan from elsewhere, a reassigned plan. Nothing else relaxed.

## Fixture / setup changes (no assertion touched)

- tests/test_learning_analysis.py, tests/test_owner_record_payload.py: the fresh-import children now call
  `bind_fixed_provider_view(<orchestration>/config)` before their import guard / I/O guard, exactly as the sandboxed
  signature helper does (signature_process._bind_provider_view, S17c PP-1). Their allowed-import sets and I/O guards are unchanged.
- scripts/e2e_checks_learning_guard.py: the three fault rewrites name `codex_agents.adapters.session_guard` (S17c moved the
  code; `codex_agents.session_guard` is a one-line alias). tests/test_e2e_learning_guard.py resolves the module's file from
  the dotted path instead of its last name. The "each rewrite matches exactly once" assertion is unchanged.
- tests/real_probe.py (new, not a test module) and the five real-podman classes (test_container_runtime RealPodmanTests,
  test_run_network RealNetworkTests, test_container_launch_journal RealContainerLaunchTests, test_container_stop
  RealContainerStopTests, test_container_recovery RealRecoveryTests, with the three child-service scripts): a test-only
  reviewed recipe that pins the local probe image by its real digest and lists the environment podman reports
  (image ENV, container=podman, HOME=/, HOSTNAME pinned by `--hostname`), an explicit workspace_base and a private state root.
  S20's refusals, exact environment comparison and bundled seccomp check are NOT touched.

## Still red (product, class A; not fixed here)

- The five real-podman modules fail at the start: the bundled child-seccomp.json (S20) lacks `signalfd`/`signalfd4`, so
  podman's --init (catatonit) exits 1 ("failed to create signalfd: Operation not permitted") and every start check says
  "the container is exited, not running". With a test copy of the profile that only adds those two syscalls, all five modules
  pass (runtime 27 s, launch_journal 14 s, stop 55.7 s, run_network 19 s, recovery 15 s). Fix is the bundled profile (+ its
  digest and the review source), an S20 / Choice 6 decision.
- test_health_ledger_fix S9-HM4-4: container_runtime.py:1649 `json.loads(result.stdout)` (S20 tmpfs probe read-back) sits in
  `except (ValueError, TypeError)` without RecursionError.

## Full run 2 (decision 517)
- test_account_host (RS: collector stop leaves no account endpoint): failed once in full run 2 (`assertFalse(Path(endpoint).exists())`
  after the collector process was gone), 25.3 s for the module under 16-job load. Not reproduced: 3 runs alone (16.0 s each) on
  0.8.76, 1 on 0.8.75 (8ce8968e), and 68 runs of the module / this test in parallel (8, 14 and 20 at once, with 8 CPU spinners).
  No product change. Assertion unchanged in effect: `self.assertFalse(Path(endpoint).exists())` became
  `if Path(endpoint).exists(): self.fail({...})`, same condition, but the failure now names the endpoint, the pids that were
  signalled and the collector's exit record (cause, stop_ms, stalled_in) so a recurrence shows whether the shutdown watchdog
  forced the exit (15 s bound), the signal missed, or the pid listing was empty.
- Moved verbatim, no assertion touched (decision 490 precedent): test_billing_gate_named 84 tests -> + test_billing_gate_service
  (ServiceMatrix, 35 tests incl. the generated matrix; 49 + 35, 12 skips unchanged); test_result_lifetime 17 -> + test_result_lifetime_b
  (10 + 7); test_lost_run_settlement 27 -> + _b and _c (11 + 8 + 8; LostRunAfterStopTests split by test, its non-test helpers stay in
  `LostRunAfterStopTestsBase`, `ResultLifetimeTestsBase`). Alone: 20.0 / 17.9 s, 26.2 / 17.1 s, 27.9 / 23.8 / 23.4 s.
  Only change inside the moved methods: none (ast dump of every test method equal before and after).
- test_open_withdrawal_successor: SuccessorWithdrawalTests inherits the lost-run settlement tests on purpose (RS-B-5 re-runs them
  there). Its bases now also name the two part classes (`lost_run_part_b.LostRunAfterStopTests`, `lost_run_part_c...`), so it still
  loads 19 tests, the same as 0.8.75; without that the split would have dropped 13 of them (found by `metadata_errors`).
- Registry: scripts/test-budget-debt-0850.json retired `codex:tests.test_lost_run_settlement` (119.75; every part is now held to 60 s)
  and added `root:test_setup_straight_billing_signature` 68.2 (one test, 61.57 s in full run 2, rule 238 A: 62 x 1.10; alone 38.6 s).
  New modules in test-layers (scenario), test-stages (integration), test-timings (alone seconds, per-test keys renamed);
  test-requirements.json: 2 moved check names renamed, 3751 links before and after, regenerated twice byte-identical.
