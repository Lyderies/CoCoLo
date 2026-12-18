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

## Fix round 1 (2026-12-18)

Pre-approved by the fix brief: the following four tests now return 1 instead of
0 from Runner.run. Their loaded-state fixture invalidates runner.lock after a
factory refusal; the startup writer now checks that authority before closing
orphan records and converts the loss to the required controlled stop. All
no-start, no-protection, no-create and admission assertions remain unchanged.

| Test in test_g4f6_owner.py | Old -> new | Requirement |
| --- | --- | --- |
| test_external_replacement_between_verification_and_factory_discards_result | run 0 -> 1 | H-G4F6-2/3: refuse the next startup write after authority loss |
| test_external_unlock_between_verification_and_factory_discards_result | run 0 -> 1 | H-G4F6-2/3: refuse the next startup write after authority loss |
| test_external_replacement_during_factory_discards_result | run 0 -> 1 | H-G4F6-2/3: refuse the next startup write after authority loss |
| test_external_unlock_during_factory_discards_result | run 0 -> 1 | H-G4F6-2/3: refuse the next startup write after authority loss |

The two shared helpers each supply the pin for their replacement/unlock pair.
Initial fixed-product owner run exposed all four old pins; the next owner run
passes 44 tests in 12.406 seconds.

Additional fix-round pin in test_golive_routing.py:
`test_registered_runner_busy_before_capacity_releases_project_lock`: exactly
3 owner calls -> exactly 4. H-G4F6-2/4 adds the startup orphan-writer authority
check before the three retained construction/reservation checks. All busy,
no-capacity, no-loop, return-1 and lock-release assertions remain intact.
The required 17-module run exposed the old three-call pin.

## Fix round 2 (2026-12-18)

Pre-approved by the fix-round brief; H-G4F6-2 requires causal proof of retry,
shutdown cancellation and separate deadline expiry. The four existing tests
below share assert_shutdown_cancels_flock in test_g4f6_owner.py.

| Test | Old -> new | Requirement |
| --- | --- | --- |
| test_shutdown_cancels_inbox_folder_flock | event before flock + shutdown elapsed <750 ms -> two observed failed LOCK_NB attempts, worker still pending, frozen deadline, observed shutdown intent, completion within 750 ms while holder retains lock | H-G4F6-2: cancellation cannot be confused with expiry or immediate abandonment |
| test_shutdown_cancels_goal_proposals_flock | event before flock + shutdown elapsed <750 ms -> same failed-acquisition/retry/frozen-deadline and retained-holder checks | H-G4F6-2 |
| test_shutdown_cancels_goal_decisions_folder_flock | event before flock + shutdown elapsed <750 ms -> same failed-acquisition/retry/frozen-deadline and retained-holder checks | H-G4F6-2 |
| test_shutdown_cancels_goal_decisions_append_flock | event before flock + shutdown elapsed <750 ms -> same failed-acquisition/retry/frozen-deadline and retained-holder checks | H-G4F6-2 |

The 750 ms completion wait remains. Its redundant elapsed-time measurement is
replaced by a frozen monotonic clock (100, below deadline 101); the second
failed acquisition cannot resume until shutdown intent is observed. Separate
new deadline coverage advances a fake clock with cancellation always false.
Immediate-abandonment and deadline-only product mutations each fail all four
strengthened tests; the candidate passes all four. STATUS.md records durations.
No existing run-return or routing-count pin changes in this round.

Product receipt contract (covered by new assertions, not a re-pin of an old
test): save_state successful return None -> True after durable atomic_write;
skipped/refused saves still return None. drain_inbox may clear ledger.dirty
and publish acknowledgements only after the True receipt. The new skipped-save
test observes dirty retained and core.ack uncalled.

## 0.8.114 batch fixture corrections

- H-G4F6-2 / G4F6-OWNER, `test_golive_custody.py`: an uninitialized Runner
  calling the unreadable-copy path directly -> a normally constructed Runner
  exercising the same path inside Runner.run on a disposable registered owner
  store with the real runner lock. Copy failure previously allowed any OSError
  (or no exception in the restore case) -> requires the evidence-preservation
  OSError so an authority refusal cannot satisfy the test. Writer-installation,
  original-byte, distinct-name, and temporary-file assertions remain. The
  random-token collision also freezes the timestamp to force the same name prefix.
- H-G4F6-2 / G4F6-OWNER, `test_s35_health_spiral.py` (S35-R2-M2):
  direct orphan close on a legacy .orch Runner with a manually acquired lock ->
  the same close within an admitted Runner.run on its registered owner store.
  The crash history is seeded there before startup. Both the no-merge suppression
  and the durable interval end assertions remain.
