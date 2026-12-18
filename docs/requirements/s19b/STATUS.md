# S19b status (production wiring of the S19 VM checks)

Worktree ~/Code/temp/cocolo-s19b, branch feat/s19b-vm-wiring from accepted S19 83f844b3 (decision 462).
Requirements docs/requirements/s19b.md (S19b-1..S19b-5), tests/requirements/s19b.json. Red evidence: red.txt
(the new tests on 83f844b3's product files). Assertions changed: assertions.md (three check-name lists gain `vm`).

Done:
- user_settings: `machine` key (MachineSetting, strict shape, whole-file fallback), `store_machine` (keeps other keys,
  0600, atomic, no link, refuses an invalid file). lifetime_caps.json: `load` entry moved to `_read`; `_folder`,
  `machine_setting`, `store_machine` listed.
- container_launch: `machine_for` (the one resolver: spec / `machine_not_set` on a Mac / `machine_setting_unreadable`
  / None off a Mac), `journal_state_root`, `runtime_for`, `launcher_for(..., machine=)` (bound runtime and watchdog, or
  a runtime that refuses every launch before podman), `vm_spec` / `vm_disk` (only while SETTINGS is on).
- container_runtime: `ContainerRuntime(unavailable=Refusal)`; init plan adds `--update-connection=false` (S19b-5).
- health_containers: `machine=` may be a callable resolved per pass; a Refusal reports `container_machine_unavailable`
  and calls no podman. health_resources: `vm=` may be a callable.
- learning_store CollectorServer: HM-1 sweep given `machine_for`, resources given `vm_disk`, health_vm registered
  (`vm`, after `resources`) with `vm_spec`. project_driver: both new-run checks pass `vm=vm_disk(state)`.
- setup: steps.vm_plan argv matches; effects VM reads/store; flow.vm_step in step 5 after login start (switch on, not
  an update; explicit "Yes, create it" before `podman machine init`; stores the setting on success).

Round 2 (decision 473, Codex review HIGH: machine resolved once per service): S19b-2c. ContainerLauncher(resolve=)
re-resolves at every intent (records `machine` on the launch entry) and again at start (refusal or `machine_changed`
before any podman command); started containers keep their machine (StartedContainer.machine, per-token runtime,
`runtime_on(machine)` for restarts; unbound on a Mac refuses); recovery lists each entry's recorded machine, orphans on
the machine set now; the driver's close stop passes the entry's machine. TransitionTests (7).

Round 3 (decision 478, Codex confirm r2 HIGH: one unlistable machine blocked all recovery): S19b-2d.
ContainerRecovery lists each machine on its own (per-machine back-off and reason, `_machine_later` /
`_machine_problem`); a machine-less record on a Mac is reported held, never sent to the default machine; every
machine that listed is recovered in the same pass. RecoveryIsolationTests (2). Orphan sweep on the current machine only
is documented as an S26 remainder in docs/requirements/s19b.md.

Round 4 FINAL (decision 479, Codex confirm r3 HIGH: a malformed listing on B raised TypeError and held A): S19b-2e.
container_runtime._listing checks every row strictly (`_row_problem`: object, labels text->text, names list of
text, id text; else `podman_failed`), so HM-1 and recovery never decide from a part of a listing; container_recovery
wraps each machine's listing, recovery and orphan sweep, so an unexpected error is that machine's refusal and back-off
reported by its type only. RecoveryFaultTests (4); recovery helpers moved into RecoveryCase.

Not done / for the primary or owner:
- Containers stay off (SETTINGS None): setup asks nothing and the collector issues no machine command until S26.
- RunNetworks has no production constructor yet (S26): it takes `machine_for(state).name`.
- Orphans (no journal entry) are swept on the machine set now only; orphans left on an earlier machine are not
  listed after the setting changes (the HM-1 sweep also follows the current setting).
- Owner-run checks on a real machine (none run here): after a real `init` the machine has no `/etc/containers`
  share (S19-1b refuses it otherwise); `--update-connection=false` leaves the default connection; `--connection`
  beats CONTAINER_HOST; whether `machine init` accepts a workspace root that does not exist yet (setup makes it first).
- codex:tests.test_project_driver (577 s, over the 5-min single-run budget) was not run; the driver change only adds
  `vm=vm_disk(...)`, which is None without a file read while the switch is off. The primary's --affected run covers it.

Rerun: PY=~/Code/temp/cocolo-tfvenv/bin/python; COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> $PY -B
scripts/parallel_tests.py --module codex:tests.test_container_machine_wiring --module root:test_setup_vm_flow ...
(the module lists in reviews/040-s19b/RESULT.md of the primary repo).

## Raw evidence removed (decision 1017)

1 raw evidence file(s) were kept in this folder (2026-11-28): red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
