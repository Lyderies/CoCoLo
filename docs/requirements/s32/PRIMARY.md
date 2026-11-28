# Primary reruns and phase gate

All code remains uncommitted on `feat/s32-runner-package`, base 9451a734
(0.8.77). Builder did not write git metadata, bump VERSION, refresh a digest,
install, merge, use provider CLIs, run Podman or call the network. The regression
pass included the existing missing-endpoint test's local AF_UNIX connection
attempt; it opened no listener. Builder did not run listener/socket scenarios.

After reviewing/staging these files, run the new socket proof with a short,
private TMPDIR and a clean environment. Use the standard fake test Python:

```
cd packages/codex-agents
PYTHONPATH=../../scripts COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=/private/tmp/s32-primary ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_s32_runner_socket
```

Create that TMPDIR privately first. Rerun the affected socket modules unchanged:
`tests.test_core_api_transport`, `tests.test_core_api_reads`,
`tests.test_core_api_events`, `tests.test_core_api_talk_control`,
`tests.test_core_api_terminal`, `tests.test_core_api_hardening`, and
`tests.test_core_api_round3` through `tests.test_core_api_round6`.
The core now acknowledges safe-point delivery only after a session accepts it,
serializes event sequence allocation and command retirement across processes, and tails runner-written events for active subscribers (a stat check avoids rereading unchanged files).

The five lifecycle requirement rows API-1/16/17 and TERM-6/7 now name actual
checks in `scripts/e2e_checks_s32_runner.py`. After primary-owned release identity
work, run the installed lifecycle checks by those names (see the e2e runner's
`--help` selectors), then the usual release/installer checks. They install through
the existing lifecycle World and assert the runner imports from the installed
runtime, while only explicit fake providers and fixture authorization run.
`test_runtime_release.test_current_runtime_is_recorded_for_the_current_version`
is intentionally reserved for primary's VERSION/catalogue work; the exact runtime
file-set/digest-coverage check already passed without refreshing the catalogue.

New file records and upgrade/backup/restore rules are in `records-upgrade.md`.
No project/ledger schema or existing table inventory changed. Existing project
orchestration, U1, usage, history-upgrade and owner-backup-reader regressions
passed (120 tests, 10.407s). At the phase gate, the primary also runs the standard
record-copy/restore families and broad affected/full validation; no full suite
was started here. Include `test_owner_backup_streamed`,
`test_owner_backup_streamed_b`, `test_large_project_backups`,
`test_account_observation_backup`, `test_learning_migration` and
`test_s17c_stored_records` when validating the combined release.

Owner evidence remains pending in `OWNER.md`. This build is not acceptance of
Phase 6 or a claim that fake agents proved real-day usage/context measurements.
