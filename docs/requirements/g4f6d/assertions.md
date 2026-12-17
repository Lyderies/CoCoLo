# G4 F6d assertion changes

Pre-approved by the builder brief and D1849: re-pin existing assertions when
the accepted authority/shutdown behavior changes. Exact changes and evidence
follow. No requirement weakening is authorized.

All owner tests below are in packages/codex-agents/tests/test_g4f6_owner.py.

| Test | Old -> new | Accepted requirement |
| --- | --- | --- |
| test_released_descriptor_with_competing_holder_refuses_in_run | run raises OSError matching lock -> run returns 1 | H-G4F6-3 controlled stop; factory-not-called/no-create assertions retained |
| test_external_unlock_refuses_without_reacquiring_or_probing | run raises OSError matching lock -> run returns 1 | H-G4F6-3; zero flock-probe/no-create assertions retained |
| test_replaced_inode_refuses_through_real_run | run raises OSError matching lock -> run returns 1 | H-G4F6-3; factory-not-called/zero flock/no-create retained |
| test_wrong_thread_refuses_both_begin_session_factories | ['refused', False] -> [False, False]; run 0 -> 1; started adapter -> no adapter | H-G4F6-3 controlled stop; neither provider factory may run, no lock probing |
| test_shutdown_cannot_clear_owner_during_factory | returned adapter is not None -> OSError matching lock | H-G4F6-4: intent now refuses construction/post-check; store retention, shutdown completion and no-error assertions retained |
| test_registered_runner_busy_before_capacity_releases_project_lock (test_golive_routing.py) | exactly 2 owner calls -> exactly 3 | H-G4F6-4: pre-factory, post-factory, immediate pre-reservation checks; busy/capacity/lock-release assertions retained |

Fixture-only adjustment: ObservedMutex uses getattr for the owner-thread field
before run publishes it, because protected writes now take the mutex during
acquire_lock too. Its assertions are unchanged.

Evidence: final baseline red run reports the old exception/return expectations
and shutdown expectations as distinct from the 15 new regressions (including
clean early refusal).
The two-check routing pin failed after adding the immediate reservation check;
the final 150-test scheduler run passes its new three-check pin and every other
re-pinned assertion. See STATUS.md for exact run evidence.
