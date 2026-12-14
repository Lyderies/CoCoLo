# 109 assertions

No existing assertion was removed. Three were changed with owner approval (P1-P3 below, D1681); all other changes are fixture-only. Fixture-only changes ("fixture, assertions unchanged"):

- tests/test_a2a3_followups.py: fixture, assertions unchanged. A helper patch (`fixture_codex_home_accepted`) sets aside the
  personal-instructions check for the three placeholder-home tests; the container path of the marker test and the exec loop
  names a private empty `container_home` (S20 requires one).
- tests/test_prompt_stdin.py test_other_adapter_task_commands_do_not_contain_task_text: fixture, assertions unchanged. The
  Codex adapter call names a private empty `container_home`.
- tests/test_s17c_installed_catalogue.py launch_transcript: fixture, assertions unchanged. The personal-instructions check
  is patched out in the two places that import it (child_launch, adapters.codex) because the faked home does not exist.
- tests/test_stale_pending_binding.py setUp: fixture, assertions unchanged. The shared fixture slots 0 to 2 are built before
  the 0.8.78 patch.
- tests/test_host_slots.py: fixture, assertions unchanged. `Refused` subclasses `REAL_POPEN` (taken at import).
- tests/test_golive_results_fix1.py, tests/test_golive_results_fix2.py: fixture, assertions unchanged. The init frame is
  built with `model=route['model']`.

Owner-approved assertion updates (approved by owner, D1681; applied):

- P1 [approved by owner, D1681] tests/test_a2a3_followups.py test_the_observation_path_builds_only_the_fixed_read_only_listener (line with
  `assertEqual(['/fake/codex', 'app-server', '--listen', 'stdio://'], fixed.argv)`):
  old: ['/fake/codex', 'app-server', '--listen', 'stdio://']
  new: ['/fake/codex', 'app-server', '-c', 'project_doc_max_bytes=0', '--listen', 'stdio://']
  why: S47e makes child_launch add CODEX_PROJECT_DOCS_SETTING to the observation path (child_launch.py, the
  observation/billing block), so the product intentionally returns the extra pair.
- P2 [approved by owner, D1681] tests/test_golive_exchange.py test_contained_orchestrator_carries_child_marker_and_primary_commands_refuse:
  old: `self.assertIsNone(cli._require_protected_runtime(argparse.Namespace(command='orch')))` (inside the container)
  new: assert HostCommandError for 'orch' there, and use a command outside PRIMARY_HOST_COMMANDS plus {'learning-update-check','orch'} for the "not refused" case.
  why: commit 7df6cef8d (0.8.94) made the project's own CLI refuse 'orch' and 'learning-update-check' inside a container.
- P3 [approved by owner, D1681] tests/test_golive_transport.py assert_lifetime_registry_preserved pinned sha256:
  old: 9dbdc1ab45a7de46e37802c38ed714c9b3a34f212d9db98e00aa9fb0235dae6b
  new: 0ea85c8f40d5a4f0cbf5c2f18e700087a6d2afd803cc141363ee77e10830e6d2 (or list the two entries as allowed changes)
  why: two registry entries before the pinned boundary were legitimately edited after the pin:
  attestation_capture.py::sweep (D1657 round 2, b4e018f22, checks 2->3) and update_takeover.py::installed (RS-B-B4t-10,
  4d1edc074, checks 1->0).

109-F (D1682): no assertion changed or removed. tests/test_golive_recovery.py gains a restore of the test_bridge project
template cache in setUp (fixture only) and a tearDownModule guard (new check).

Coverage note (0.8.108 confirmation review, LOW): 109-B/109-C set aside check_codex_personal_instructions in a few integration-style tests whose placeholder homes cannot exist; the check itself keeps its dedicated S47E-R2 tests.

109-Q (D1768, owner-approved expected-model change; no assertion removed):
- packages/codex-agents/tests/test_review_task_routing.py test_per_provider_cell_first_choices_for_every_review_type_and_risk,
  expected['bounded_research']: old ('claude-haiku-5-5', 'high', 'gpt-6-luna', 'high'), new ('claude-sonnet-5-5', 'high',
  'gpt-6-luna', 'high'). Every other row unchanged.
- packages/codex-agents/tests/test_learning_engine.py test_claude_route_binds_claude_agent_definition (the installed research
  task routes through the bounded_research cell): old ('claude', 'claude-haiku-5-5', 'claude_agents_researcher'), new
  ('claude', 'claude-sonnet-5-5', 'claude_agents_researcher').
