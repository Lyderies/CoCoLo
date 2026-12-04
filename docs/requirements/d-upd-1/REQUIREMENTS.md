# D-UPD-1: an update from any clone hands over an idle service (owner decisions 1025, 1026)

Defect (live, 2026-12-04): setup of 0.8.84 started the project service from the SOURCE clone
(`<clone>/packages/codex-agents/native-package/.codex/orchestration/project_host.py`). The update's takeover
(`takeover_preflight.read_plan`) trusts a running service only when its launch line names the project's installed entry
or its protected runtime copy, and it refused an IDLE service whenever that service supports `service.stop_for_update`.
Every later update, from another clone or the same one, ended `predecessor_unproven`; the owner had to stop the idle
service by hand.

## Requirements (each has a test that was red before the fix)

- **DUPD1-U1** Setup and update start the project service only from the project's protected runtime copy
  (`~/.codex/agent-orchestration/<project>/<runtime>/`, verified as the launch target) or the project's installed copy,
  never from a source clone. A clone-run start of an installed project whose installed runtime is not this clone's
  runtime starts nothing (it reports no service rather than running clone code). A project with no install manifest at
  all (a development tree, never one setup made) keeps the given runtime: there is no installed copy to run.
  Tests: `codex:tests.test_dupd1_service_launch`.
- **DUPD1-U2** An IDLE predecessor service (no child run counted for the project in the account's own capacity records)
  whose endpoint lies in the project's private owner-only (0700, this uid) runtime directory, whose peer is this uid, and
  whose launch line names a `.codex/orchestration/project_host.py` entry with exactly this state root and project root, is
  stopped through its own `service.stop_for_update` even when its entry path cannot be proven to be the installed or
  protected copy. No signal is sent to it. With a child run counted, the strict proof stays: `predecessor_unproven`,
  nothing changed. A launch line for another project or state root, another uid, or a non-private endpoint directory still
  refuses. Tests: `codex:tests.test_dupd1_idle_handover`.
- **DUPD1-U3** End-to-end upgrade journey (real World, real setup): the 0.8.84 build (`git archive 270680d1`, the build of
  the defect, catalogue digest dd7fe221) is installed by its own setup from clone A and its service runs from clone A's
  source entry; this checkout (clone B) then updates the project. Idle: one `setup.sh --update` succeeds, the old service
  is gone, the collector is this build's, and the new service does not run from either clone. Busy (a child really
  running): the update is refused `predecessor_unproven`, the old service and its child keep running, nothing changed;
  once the child has ended the next update succeeds without a hand stop. Registered as an `e2e` stage module so it is in
  the lifecycle journey set run before every install request (LIFECYCLE-0.4.0.md 2, 4) and in S48.
  Tests: `root:test_e2e_dupd1_upgrade_journey` (idle), `root:test_e2e_dupd1_upgrade_journey_busy` (busy).
- **DUPD1-U4** `docs/troubleshooting.md`, "Update hand-over", says what the update now does: an idle service is stopped
  through its own endpoint from any clone; `predecessor_unproven` is only a busy service (or a service that is not this
  project's) and the wait-then-update guidance applies; no "run from the recorded clone" advice for an idle service.
  Test: `codex:tests.test_dupd1_service_launch.TroubleshootingTests`.

## Not changed
- Busy refusal wording and all existing assertions (see assertions.md: none changed).
- Stored records: no new journal key or reason code (the journal's `service_stop` vocabulary `none|hint|signal|stop_op`
  is unchanged; the U2 service is journaled as `stop_op` with the peer's pid and birth).
