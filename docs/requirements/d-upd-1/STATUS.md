# D-UPD-1 status (branch fix/d-upd-1, base 7ef0adf5 = installed 0.8.85)

Done (all four requirements green; see REQUIREMENTS.md):
- U1 `codex_agents/project_host_client.py` `_service_entry`: `ensure_project_host` starts the protected runtime copy
  (verified, pinned while it starts) or the installed copy; never the calling tree for an installed project; a
  different installed runtime starts nothing; a tree with no install manifest keeps the given entry.
- U2 `takeover_process.same_project_service` + `takeover_preflight.read_plan`: an idle, stop-op-capable service on the
  private endpoint whose launch line names this state and project is planned as `service_stop='stop_op'` with its peer
  pid and birth; `takeover_owner.stop_service` then uses its authenticated stop (no signal). Busy keeps the refusal.
- U3 `tests/test_e2e_dupd1_upgrade_journey.py` (idle) and `tests/test_e2e_dupd1_upgrade_journey_busy.py` (busy) (root, stage e2e, macOS only, one World each: about 50 s and 55 s): 0.8.84 (`git archive 270680d1`) set up from
  clone A with its service on clone A's source entry, then `setup.sh --update` from this checkout, idle and busy.
- U4 `docs/troubleshooting.md` 'Update hand-over'.

Red evidence (before the fix): U1 3 tests failed (spawned the clone's entry; started a different runtime); U2 3 tests
raised predecessor_unproven; U3 idle journey: "Update stopped at step 2 (Project): The update stopped
(predecessor_unproven) ... has no child run in progress" (25 s), the exact owner case of decision 1025; U4 text missing.

For the batch (not done here, not a builder step): the runtime files changed, so 0.8.85's digest in
packages/codex-agents/runtime-releases.json no longer matches this tree; the 0.8.86 version bump records the new digest.
The journey's FROM ref 270680d1 is in the rewritten history; tests/test_e2e_version_jump.py still names 46ee2492, which
is not an ancestor of the rewritten history (it would not archive in a fresh clone) - a follow-up for its owner.

Tests run (native, tools/run-tests.sh / parallel_tests.py --module): the 4 new modules (metadata_errors [], about 70 s);
codex affected: test_b4t_takeover, test_b4t_takeover_owner, test_b4t_native, test_b4t_native_p68, test_b4t_native_p69,
test_project_service_startup, test_host_slots, test_history_service_upgrade (165 OK, 94 s); test_runtime_release,
test_b4m_compatibility, test_b4t_takeover_store, test_project_start, test_s37_r8b_close_after_update, test_refusal_steps,
test_project_driver, test_s39b_project_lifecycle, test_host_commands (350, 330 s): 1 expected failure
(test_runtime_release current digest, fixed by the 0.8.86 bump) and test_R8b_10_portable_formats x2, which fails the
same way on the untouched base 7ef0adf5 (version floor in store_fence; pre-existing, not this unit).
