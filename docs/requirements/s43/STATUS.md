# S43 T7 completion, local part (L12.2, L12.6b, L12.7)

Branch feat/s43-t7-local (from 361cd993). Test python: cocolo-tfvenv, TMPDIR short, COCOLO_SKIP_REAL_PODMAN=1.
Result: L12.7 is GREEN on HEAD and registered. L12.2 and L12.6b stay deferred (reasons below). No accepted assertion changed.

FOLLOW-UP (decision 764): the earlier `service_still_finishing` was a HARNESS artifact. The v0.3.2 service ran through the harness interpreter
(SHIM -> boot.py), so the update's I3 launch proof rejected it. Now the service is replaced, BEFORE the refused claim, by the same entry started as
the installer starts it (`replace_service_as_released`: isolation flags, two arguments, the project's installed project_host.py, since v0.3.2 has no
launch copy). Then the update proves and stops the old service, the next service fences the lease (C3/C3f) and the run is `already_closed`.
Green: 129 s (`--execute`, one scene).

ROUND 2 (decision 766, review NOT READY): (1) a second L12.7 check on THIS build, `l12_7_..._closes_by_itself_on_this_build` (group claim_head): a project
set up by HEAD, 2,032 copies of each admission kind (2,030 let the run through, 2,033 refuse the probe) and 120,000 events; the first dispatch is refused at
its claim and the service closed the run before any command asked (binding abandoned when first read). 83 s. (2) both checks now judge the run's own id:
exactly one binding, abandoned; no row in launch_claims / active_run_capacity / capacity_completions / capacity_executions; after every World process is
stopped and the service started again (8 s sweep room) the whole per-run footprint is equal and the fake client's invocation count is unchanged.
(3) History bisected on v0.3.2: 85,000 events settle the run by itself (green stimulus, not red), 100,000 are red; 120,000 used (about 260 MiB, smaller than
L12.6a's 200,000). Budget: the 60 s `scenario` budget is for unit-test modules (scripts/test_framework.py BUDGETS, test-layers.json); lifecycle checks run
through scripts/e2e_lifecycle.py scene groups (L12.1 about 70 s, L12.6a 100-130 s, upd_all 340 s guess) and the groups upd_claim 130 / claim_head 100 are
registered in GROUP_SECONDS (e2e_core.py); each is one World building an earlier-release project and the post-update full L5 run, so no exception row exists or is needed.
The abandonment command answers `host run orchestration is unavailable` after a full process restart (it does not start the service), so the replay is judged on the
ledger and the client log, not on that command. The judge's final binding assertion counts abandoned bindings (+1) because a finished run's binding stays pending.
The section below describes the superseded first result.

## L12.7 (built; stays deferred until the product is fixed)
Check `l12_7_a_dispatch_refused_at_its_claim_on_a_long_history_is_closed_by_the_next_service` in
`scripts/e2e_checks_update_history.py`. It is declared ONLY with `COCOLO_E2E_PENDING=l12_7` (otherwise the registry would list a
check that fails; metadata check `L12.7 does not list its check`). Run:
`COCOLO_E2E_PENDING=l12_7 python -I -B scripts/e2e_lifecycle.py --execute l12_7_... --results out.json` (about 76 s).
- Stimulus on the OLD tag v0.3.2 (RED = the bug is there), proven by the judge `claim_refused_on_earlier_release`:
  history grown with 145 headroom + 145 billing copies (capture window: 140 passes everything, 145 is admitted at the open and
  refused at the claim `admission_capture_limit`, 148 refuses at the probe) and 200,000 events (so the earlier fence cannot settle,
  0.3.3 C2). Then the run stays `pending` and `learning-classify-host-run-abandoned` answers `history_conflict`
  ("only a run that never took a lease can be abandoned here"). With only 20,000 events v0.3.2 settles the run itself
  (`already_closed`), so the long event history is what makes the old tag red. About 21 s for the build, 76 s whole check.
- HEAD: the update (HEAD `setup.sh --answers`, upgrade_records) from that project is RED, exit 1, step 4:
  `service_still_finishing` ("this project's old service was told to stop and is finishing its work first (0 child runs)");
  a second `--update` fails the same way (the message `installed bytecode was not proven` that setup then prints is a follow-on).
  Cause: `takeover_owner.py` stops a hint-withdrawn service by signal only when `idle_proven`; a v0.3.2 service holding the lease job
  of the refused claim is never proven idle, so it never stops (0.3.3 C4: dropped, "a safe version goes into 0.4.0's one-step update").
  So the next service never starts, and C3/C3f (the next service fences the lease) cannot show green.
- NEEDS (primary/owner decision): a product fix so the hand-over stops (or proves idle) a service whose only held thing is a
  lease armed for a claim that no job of its own holds; then register the check (remove `declared_when_pending`, set `checks` and drop
  `deferred` of L12.7 in tests/e2e/requirements.json) and run it green. Same finding blocks the "admitted-never-launched" half of L12.2.
- `grow_old_history` gained keyword arguments `copies` and `events` (defaults unchanged, L12.6a untouched).

## L12.2 (deferred, reason kept)
"Admitted-never-launched run and 0.2.x leftovers present needs no manual stop." Two halves: the admitted-never-launched run
is the L12.7 state above (stuck lease), which today NEEDS a manual stop on HEAD; the 0.2.x half needs a 0.2.x ledger (S4 L12.6).
Not built; the same product fix is the first step.

## L12.6b (deferred, not changed)
The three cases need: (a) an aged 0.2.x run record (no clock control in the harness), (b) the account slot held while the billing
probe runs, (c) services running from the owner's protected copy. `tests/test_e2e_update_history.py::RequirementTests` asserts the
requirement is deferred with exactly those three cases, so it was not edited.

## Left for the owner (not done on purpose)
- API-3 in the Linux container (SW-13): runs on the owner's shared podman machine.
- SW-16: a CI job (lifecycle on both systems, blocking).

## Tests run
`root:test_e2e_update_history` + `test_e2e_requirements` (unit, 33 tests, 4 s), metadata_errors [] , ruff clean,
scripts/test-requirements.json regenerated twice byte-identical (unchanged). Lifecycle runs: L12.7 x6 (prototype and final, 75-78 s each),
L12.1 v0.3.2 baseline green 68 s.
