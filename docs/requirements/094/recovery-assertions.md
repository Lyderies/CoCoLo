# U18 recovery fixture bindings under U21

The nine fixture mutations still bind `codex/reader` through `LoginStore.bind_identity`. Each now uses `fixture_bind_identity` with either its own temporary reservation or the exact login selected by the running dispatch. The production check validates the active lease and current writer marker. The helper releases only reservations it acquired itself.

| Fixture site | Selected writer |
| --- | --- |
| `RealLedgerRecoveryTests.setUp` | Reserve and release a writer to bind `self.admitted` before dispatch admission. |
| `test_restart_between_identity_hold_and_journal_write_refuses_ordinary_loss` | Use the dispatch writer for the rebind after the mismatch journal write fails and before helper cleanup. |
| `test_uncertain_identity_survives_resign_in_and_restart` | Use the dispatch writer for the rebind after the identity-lock timeout and before helper cleanup. |
| `first_pending_write_failure` | Use the retained dispatch writer after the first recovery sweep with helpers gone. The `.pending` fallback still blocks `bound_identity` after the rebind. |
| `test_known_mismatch_is_not_downgraded_when_hold_lock_times_out` | Use the dispatch writer for the rebind while the durable mismatch decision is pending. |
| `test_failed_hold_write_keeps_pending_refusal_through_resign_in` | Use the dispatch writer for the rebind after the hold write fails and before helper cleanup. |
| `both_identity_writes_fail` | Use the retained dispatch writer in the second loop iteration, after the first recovery sweep with helpers gone. The unresolved decision and held settlement are checked in both iterations. |
| `test_D2_upgrade_without_identity_or_fallback_still_holds_settlement` | Use the dispatch writer to clear the ordinary login hold before helper cleanup. The legacy entry still holds settlement after restart. |
| `OwnEndedRunTests.setUp` in `test_container_stop` | Reserve and release a writer to bind `PLACEHOLDER` before constructing any admitted run. |

The recovery fixture records the dispatch's selected login immediately after `start_dispatch` returns because after-observation consumes the launcher's in-memory identity binding while the runtime still owns the writer. The simulated restart reuses that runtime. In the two post-sweep cases, the runner stop checks writer custody before it records container death, and identity reconciliation returns before settlement-side login recovery. The rebind therefore uses the writer still held by the shared runtime. Rebind timing, fingerprints, journal and proof setup, and every assertion stay as before.
