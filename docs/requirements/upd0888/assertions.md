# UPD-0888 changed assertions (old -> new, why)

No assertion was weakened or removed. Only the release-process pins every version bump moves (mirrors A13 of
docs/requirements/batch0887/assertions.md, the 0.8.87 bump):

## U1 (UPD-0888-4, 0.8.88 bump): packages/claude-agents/tests/test_previous_release_catalogue.py
- old: `assertEqual(47, len(released_bundles(self.source)))` (twice; comment ends "0.8.86 (last forty-six: same bundle)").
- new: `48` (twice; comment ends "0.8.86, 0.8.87 (last forty-seven: same bundle)").
- why: previous-releases.json gains the published 0.8.87 Claude bundle (source 10e556ca, compiled from that commit's
  own source: bundle_sha256 eb34209d..., the same files as the 0.8.86 record, so PINNED_RELEASE_DIGESTS is unchanged).

## U2 (UPD-0888-4): packages/codex-agents/tests/test_b4t_native_p69.py
- old: floor `'0.8.87'` (assertEqual on runtime_floor and `check_floor(db, '0.8.87', ...)`).
- new: `'0.8.88'`. 0.8.69 is still refused. Why: IP-G (decision 370): the floor this build writes is its own PACKAGE_VERSION.

## U3 (UPD-0888-4): packages/codex-agents/tests/test_b4t_takeover_store.py FloorTests
- old: `[(1, '0.8.87')]`; refused older versions 0.8.68..0.8.86; name `..._0884_0885_and_0886`.
- new: `[(1, '0.8.88')]`; refused older versions 0.8.68..0.8.87 (gains '0.8.87', stronger); name `..._0884_0885_0886_and_0887`
  (scripts/test-requirements.json check names renamed with it). Why: IP-G, as U2.

## Fix round 1 (FIX-R1.md, security review M1/M2)
No existing assertion changed or removed. The module test_upd0888_older_install_bytecode gains 8 tests (UPD-0888-5/-6);
all 14 earlier tests are unchanged and still pass. Only the module's test-timings.json entry moves (38.5 -> 67.5 s,
measured).

## UPD-0888-7 (FIX-STOP.md)
No existing assertion changed or removed. New module test_upd0888_handover_stop (2 tests). Only release-record data
moved: runtime-releases.json "0.8.88" digest 5f8d9349... -> 2c63c2ed... (a runtime file changed; 0.8.88 unpublished).

## Hand-over stop fix round 1 (FIX-STOP-R1.md; review 040-upd0888-stop-review: M1, T1, L1, L2)
No assertion was weakened or removed; every existing assertion line is unchanged. Fixture changes only (each needed
because the product changed exactly what the fixture leaned on), plus test-timings data:

### F1 (UPD-0888-7 tests, same module): packages/codex-agents/tests/test_upd0888_handover_stop.py `handover_journal`
- old: journal version `'0.8.87'`; no busy mark; built with `TakeoverJournal.create` (already entry_b64/directory_digest).
- new: version = this build's PACKAGE_VERSION (the in-process service IS this build's code, as the review noted);
  `busy: True` added exactly when the planning pass's own census (`takeover_preflight._registry`) counts a child of the
  project, as read_plan now records it. Both UPD-0888-7 tests keep every assertion ("exactly one accepted
  stop_for_update", no failure, stopping_for_update, stops serving). The stuck-run test's comment "(no child, so the plan
  was the idle stop)" was inaccurate (its account slot is counted, so the real plan is busy) and now says so.
- why: under UPD-0888-8 a 0.8.88 service refuses the bare stop while it holds work; the stuck-run service is stopped only
  by the busy plan's `lose_running` stop, which needs the true version and the plan's busy mark.

### F2 (RS-B-B4t-3): packages/codex-agents/tests/test_b4t_takeover.py
- `test_stop_for_update_requires_the_owner_and_the_exact_enrolled_request`: the host built with `__new__` gains
  `_stop_gate` and `_work_seen = False` (a host whose last pass held no work). All assertions unchanged.
- `test_B4t_3_collector_and_new_services_are_never_signalled`: `takeover_preflight.client_paths` is patched to return the
  fixture state (its SimpleNamespace state root `/state` does not exist; enrollment was already mocked). Assertions
  unchanged (still `call.assert_called_once_with('service.stop_for_update','update-stop',{})`).
- why: UPD-0888-8 (the bare stop is the idle-only stop) and UPD-0888-10 (L1: no unenrolled fallback; the review asked to
  "remove it and fix the unit-test fixtures instead").

### F3 (RS-B-B4t-3, RS-B-B4t-10): packages/codex-agents/tests/test_b4t_takeover_owner.py
- `test_a_new_service_that_ignores_its_stop_operation_has_one_thirty_second_bound`: `client_paths` patched as in F2.
  Assertions unchanged (service_stop_failed, no sleep, one `_call`).

### Data
- scripts/test-timings.json: codex:tests.test_upd0888_handover_stop 12.1 -> 31.7 s (measured; 12 tests).
- runtime-releases.json "0.8.88": 2c63c2ed... -> 1412f43c... (runtime files changed; 0.8.88 never installed or published).

## Hand-over stop fix round 2 (FIX-STOP-R2.md; review 040-upd0888-stop-r1-confirm: C1, C2, C3, T, D)
No assertion was weakened or removed. Two existing assertions were made stricter (T, asked by the review); the other
changes are fixtures only (each needed because the product now requires exactly what the fixture leaned on).

### A1 (UPD-0888-10, stricter): test_upd0888_handover_stop `test_UPD_0888_10_a_state_root_with_no_client_paths_...`
- old: `with self.assertRaises(Exception)` + `self.assertNotIsInstance(caught.exception, AssertionError)`.
- new: `with self.assertRaises(StateError)` + `self.assertIsInstance(caught.exception, StateError)`.
- why: review T ("the L1 test asserts the specific error"); `client_paths` raises StateError for a state root with no
  client paths. Same outcome checks after it (no enrollment, no request).

### A2 (UPD-0888-9, stricter): test_upd0888_handover_stop `test_UPD_0888_9_a_journal_bound_to_another_runtime_folder_...`
- old: `self.hand_over(journal)` (withdraw_hint ran first, so its binding could be what refused).
- new: `self.hand_over(journal, withdraw=False)`; every assertion unchanged (predecessor_unverified, no request, not
  stopping, hint kept). Review T: the refusal proven is stop_service's own endpoint binding.

### F4 (UPD-0888-7/-8 tests, fixture): test_upd0888_handover_stop
- `handover_journal` gains `consent=0` (recorded through the product's `takeover_preflight.consented_intent`, as the CLI
  records `--lose-children`) and `successor_version='0.8.89'` (only the UPD-0888-14 resume test passes this build's
  version, which the real store adoption requires).
- `test_UPD_0888_7_a_service_holding_a_stuck_run_is_stopped_by_the_hand_over`: `self.hand_over()` ->
  `self.hand_over(self.handover_journal(consent=1))`; `test_UPD_0888_8_the_busy_plan_stops_the_service_...`:
  `self.handover_journal()` -> `self.handover_journal(consent=1)`. Assertions unchanged (stopped by its own accepted
  stop; the child ends with the service).
- `HandoverStopUnitTests.old(busy=True)` adds `lost_consent: 1`; `test_UPD_0888_8_each_plan_sends_...`'s journal gains
  `root_digest` and a patched stop-time census (`takeover_preflight._registry`: 1 child of the project when busy, none
  otherwise). Expected payloads unchanged ({'lose_running': True} / {} per row).
- why: UPD-0888-11: a busy plan ends a running child only with the owner's recorded consent covering the children the
  stop-time census counts; these tests are the consented busy plan (the owner's D1121 setup showed that 1 child run).

### F5 (RS-B-B4t-4/-8/-10, fixture): test_b4t_takeover_owner
- `test_J6a_excludes_both_old_and_late_settled_entries_after_restart` and
  `test_B4t_A1_journal_stays_bounded_on_a_busy_project`: `takeover_preflight._registry` patched to an empty census
  (`(None, 17, {})`) around `reconcile_runs`. Assertions unchanged.
- why: UPD-0888-11/-12: `reconcile_runs(late=False)` now reads the final child census from the ledger first; these
  fixture state roots have no ledger (sqlite "unable to open database file").

### Data
- scripts/test-timings.json: codex:tests.test_upd0888_handover_stop 31.7 -> 46.6 s (measured, 2 fragments; 29 tests).
- runtime-releases.json "0.8.88": 1412f43c... -> 5666d212... (runtime files changed; 0.8.88 never installed or published).

## Acceptance corrections (CORRECTIONS.md K1-K4; review 040-upd0888-stop-r2-confirm)
No assertion was weakened or removed. Three message/page assertions were replaced because K4 requires the wording
they pinned to change (each replacement checks the new, narrower promise and asserts the old one is gone); the other
changes are fixtures only.

### A3 (UPD-0888-11, replaced by K4): test_upd0888_handover_stop `test_UPD_0888_11_a_child_started_after_an_idle_screen_...`
- old: `self.assertIn('keeps running', str(result))`.
- new: `self.assertIn('The collector starts again on next use (any CoCoLo command starts it); those runs can then
  finish normally', str(result))`.
- why: K4 "make 'that run keeps running' after undo conditional on the collector restarting". The other assertions of
  the test (code, phase, undone, no request, calls, journal removed, hint kept, child running) are unchanged.

### A4 (UPD-0888-15, replaced by K2/K4): `HandoverWordingTests.test_UPD_0888_15_the_failures_say_exactly_what_happened`
- old: undone `assertIn('nothing was stopped and it keeps running')`, `assertIn('When that run has finished, run
  ./setup.sh --update again')`.
- new: undone `assertIn("more child runs than setup's warning showed")`, `assertIn('a run that started after setup
  showed its plan counts too')`, `assertIn('nothing was stopped')`, `assertIn('The collector starts again on next
  use')`, `assertIn('those runs can then finish normally')`, `assertNotIn('keeps running')`, `assertIn('When they have
  finished, run ./setup.sh --update again')`. Kept: `assertNotIn('undone')` unchanged, plus `assertIn('the collector
  stays paused, so those runs wait for it')` and `assertNotIn('keeps running')`.
- added (K2, finishing): `assertIn('The update keeps the collector paused until it finishes')`, `assertIn("may wait
  until its run's deadline")`, `assertNotIn('Nothing else needs doing')`; the four earlier finishing assertions are
  unchanged.
- why: K4 (consent is a number of runs; "keeps running" conditional) and K2 (the held work may wait while the
  hand-over keeps the collector paused).

### A5 (UPD-0888-15, replaced by K4): `HandoverWordingTests.test_UPD_0888_15_the_troubleshooting_page_names_the_consent_rule`
- old: `assertIn('Only the child runs setup warned about', page)`.
- new: `assertIn("Only as many child runs as setup's warning showed may be ended", page)`, `assertIn('a number of runs,
  not particular runs', page)`, and `assertNotIn('Only the child runs setup warned about', page)`. Kept unchanged:
  `child_run_started`, `--lose-children`, `assertNotIn('The old service makes the last check itself')`. Added: the
  next-use and paused-collector sentences, `assertNotIn` of 'that run keeps running' and 'nothing else needs doing', and
  the CHANGELOG no longer says 'A child that starts after setup showed its plan is never ended' and names 'a number of
  runs, not particular runs'.
- why: K4 (the identity promise was broader than the count-only predicate `_loss_accepted`).

### F6 (UPD-0888-7..14 integration tests, fixture; K4): test_upd0888_handover_stop `handover_journal`
- old: the test built the predecessor_service itself (version/digest/entry/endpoint/pid/birth, `stop_op=True`,
  `service_stop='stop_op'`, and `busy` from its own copy of read_plan's rule), `predecessor_collector=None`,
  `prior_authorization=b''`, successor ('0.8.89' or this version, SUCCESSOR).
- new: the real `read_plan` (under `planned_identities`: only which build is which is set: successor digest SUCCESSOR,
  this build's digest a catalogued predecessor, the installed tree this build at `version` with the stop operation, the
  endpoint's peer = this process is the service's process); its intent (busy mark, stop path, pid, birth, endpoint,
  generation, collector, authorization bytes) is journaled through `consented_intent` and `TakeoverJournal.create`.
  The refusal tests still override project_id / digest / directory after planning. A journal an earlier call left is
  removed first (each call plans a fresh update). The `successor_version` parameter is gone (always this version).
- why: K4 "integration tests derive busy/stop_op via read_plan". Every assertion of those tests is unchanged and green.

### F7 (RS-B-B4t-3/-10, fixture; K4): test_b4t_takeover_owner, test_b4t_takeover
- `test_a_new_service_that_ignores_its_stop_operation_has_one_thirty_second_bound` and
  `CollectorStopTests.test_B4t_3_collector_and_new_services_are_never_signalled`: the journal gains `project_id` and
  `root_digest`, and `takeover_preflight._registry` is patched to an empty census. Assertions unchanged (one `_call`
  with `{}`; service_stop_failed, no sleep).
- `test_legacy_exit_does_not_add_another_thirty_second_wait_for_an_inherited_lock`: the 0.8.66 signal-path service
  gains `busy=True, lost_consent=1`, the journal `root_digest`, and the census counts that 1 child. Assertions
  unchanged (predecessor_lock_inherited, one lock check, no extra wait).
- why: K4: a census that cannot be read fails closed (no request that ends runs, no signal); these fixtures had no
  census, and the legacy signal path now ends a counted child only under the owner's consent (UPD-0888-12).

### Data
- scripts/test-timings.json: codex:tests.test_upd0888_handover_stop 46.6 -> 52.0 s (measured, 2 fragments; 35 tests).
- runtime-releases.json "0.8.88": 5666d212... -> 881b6da9... (takeover_owner.py, update_takeover.py, cli.py changed; 0.8.88
  never installed or published).

## Accept corrections (ACCEPT-CORRECTIONS.md 1-5; independent decision reviews/040-upd0888-stop-independent, ACCEPT with corrections)
Wording/reporting only; no behaviour change. Every changed assertion is stricter (the new text asserted, the old text
asserted absent); none was removed.

### C1 (UPD-0888-11, correction 1): `ConsentCarriedTests.test_UPD_0888_11_setup_passes_the_child_count_its_warning_showed`
- old: `assertIn(call('warn', "... is running 1 child run. The update stops it now: that run ends as lost. Finished results
  are kept and can still be recorded."))`.
- new: `assertIn(call('warn', "... is running 1 child run. The update may end up to 1 child run as lost, including runs
  that replace those currently running. Finished results are kept and can still be recorded."))`, plus the same for 2
  child runs (plural).
- why: the consent is a number of runs, not particular runs ('that run' named a particular run).

### C2 (RS-B-B4t, correction 1): `tests/test_setup_update_b4t_2.py` `test_B4t_the_busy_takeover_finishes_before_install_and_completes_after_service_start`
- old: `assertIn('that run ends as lost', flat)`.
- new: `assertIn('The update may end up to 1 child run as lost, including runs that replace those currently running',
  flat)` and `assertNotIn('that run ends as lost', flat)`.
- why: setup's warning text changed (correction 1); same screen, same position.

### C3 (UPD-0888-15, corrections 2 and 5): `HandoverWordingTests.test_UPD_0888_15_the_failures_say_exactly_what_happened`
- old: `assertIn("may wait until its run's deadline", finishing)`.
  new: `assertIn('may wait (each call up to 10 minutes) and then fail', finishing)`, `assertNotIn("until its run's
  deadline", finishing)`.
- added (undone): `assertIn('until it has started, each of their calls to it is retried for up to 10 minutes, after
  which that run fails')`, `assertNotIn('any of their calls to it wait')`.
- old: `assertIn('the collector stays paused, so those runs wait for it', kept)`.
  new: `assertIn('the collector stays paused, so those runs wait for it (each call up to 10 minutes, then the run
  fails)', kept)`, `assertIn('Run ./setup.sh --update again now to retry restoring the previous state', kept)`,
  `assertNotIn('puts everything back', kept)`.
- why: the driver retries each account call for ACCOUNT_RETRY_SECONDS (600 s) and then fails the run; after an
  unsuccessful undo a rerun retries, it does not guarantee a restore.

### C4 (UPD-0888-15, corrections 1, 2 and 5): `HandoverWordingTests.test_UPD_0888_15_the_troubleshooting_page_names_the_consent_rule`
- old: `assertIn("The update keeps the collector paused until it finishes, so that work cannot reach the collector and
  may wait until its run's deadline", page)`.
  new: the same sentence ending "may wait (each call up to 10 minutes) and then fail".
- added (page): the undone 10-minute sentence, 'those runs wait for it (each call up to 10 minutes, then the run
  fails)', 'Run `./setup.sh --update` again now to retry restoring the previous state'; absent: "until its run's
  deadline", 'any of their calls to it wait', 'puts everything back as it was', 'that run ends as lost'.
- added (CHANGELOG): the new warning quote, the 10-minute sentences; absent: 'that run ends as lost', "until its run's
  deadline".

### Renamed (UPD-0888-16, correction 4)
- `test_UPD_0888_16_..._and_the_rerun_completes` -> `test_UPD_0888_16_..._and_the_rerun_reaches_installed`; its comments
  and the UPD-0888-16 statement say "reaches installed" (complete() is not exercised). Assertions unchanged. The stale
  check name was dropped from scripts/test-requirements.json (GEN-1 keeps committed checks), then regenerated twice,
  byte-identical.

### Data
- runtime-releases.json "0.8.88": 881b6da9... -> 37d7f38b... (update_takeover.py, takeover_owner.py,
  takeover_preflight.py changed; 0.8.88 never installed or published).
