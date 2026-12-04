# Assertion changes (audit A4-T custody part)

No existing test or assertion was edited, weakened or removed. All new checks are in
packages/codex-agents/tests/test_a4t_custody.py.

Behaviour changes that existing tests could observe (none of them asserted by an existing test, checked by grep):
- runner_proc.ProcGroup.members() now returns None (not [] ) when the group cannot be listed and the kernel probe is
  denied (PermissionError): A4T-3, unknown is never empty.
- runner_proc._linux_group() returns None (incomplete) for an unreadable /proc entry other than one that vanished.
- A leader reaped behind the group's back no longer sets `released`; it sets `lost` (custody unknown), so end() is False.
- The runner's cleanup_failed alert from _replacement_allowed now names the pids and reasons in brackets.
- runner_archive SKIP gains custody.json (live custody is never archived or restored from an archive).
- A4T-4: the earlier-session cleanup_failed alert now names `orch_runner.py release-custody` instead of deleting
  .orch/custody.json by hand (no existing test asserts that text); the runner CLI gains the release-custody command.
- The new SETSID_FIXTURE (this unit's own test) waits until its child has called setsid before printing the pid
  (a race seen once in a parallel run); no assertion was changed.

## Fix round 1 (review a4t-custody-review-run-20261205-093049 + verifier; branch fix/a4r-r1)
No existing test or assertion was edited, weakened or removed; the new checks are tests/test_a4t_custody.py
FixRound1Custody (9 tests). Behaviour changes an existing test could observe (none asserted, all 19 earlier tests green):
- macOS boot id is kern.bootsessionuuid ("darwin-boot:<uuid>"), not kern.boottime; an older "darwin:" record is never
  taken as proof of a restart (`boot_changed`), and a changed boot is proof only while no recorded identity is still
  that same live process (custody and release-custody's `restarted` proof).
- A record without identity (legacy numeric pid or `unverified`) is empty only when the pid is gone AND its group AND
  its session are empty (`_id_absent`).
- ProcGroup `_incomplete` is now a read-only view of `uncertain` (pid -> reason), journalled as `uncertain` and
  restored; an entry clears only by adoption, a later complete scan, or proof (gone with group and session empty).
- A failed (non-strict) custody write is reported by outstanding() as unknown (pid 0) until a write succeeds.
- RecordedGroup refuses a malformed or oversized descendant/uncertain list as unknown (never cut), keeps descendants
  under an unverified leader, and adopts (journals) descendants by parent chain before signalling; the tracker adopts
  for restored groups too. release_check checks every descendant whatever the leader record is, refuses malformed or
  oversized lists, checks `uncertain`, and releases a pid-0 (unreadable) entry only by a trusted boot change.
