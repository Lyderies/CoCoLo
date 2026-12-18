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

## Fix round 2 (confirm review a4rtc1 + verifier; branch fix/a4t-r2 from batch/0887)
No existing test or assertion was edited, weakened or removed; new checks are tests/test_a4t_custody.py
FixRound2Custody (8 tests). Registry data changed (old -> new), required by test_lifetime_cap_guard:
- tests/lifetime_caps.json `runner_proc.py::release_check`: checks 2 -> 3 (the uncertainty list length check), `ends`
  extended with the same rule. New site `runner_proc.py::_uncertain_list` (kind count, test
  test_uncertainty_past_the_cap_is_marked_and_blocks).
- packages/codex-agents/runtime-releases.json "0.8.87" digest refreshed in place (682f2f7e... -> acb44c44...), as the
  brief directs for a runtime change in the unreleased batch.
Behaviour changes an existing test could observe (none asserted; all 28 earlier custody tests green):
- _adopt (both classes) reports a change, so the caller journals, whenever owned identities or uncertainty change.
- RecordedGroup replaces an obsolete descendant birth when the parent chain verifies a new process under that pid.
- Scan uncertainty (`_SESSION_UNREAD`, `_LED_UNREAD`) clears only by a complete scan covering that id or by proof;
  per-pid uncertainty only when that pid's record is verified (not merely kept) or proven gone.
- Records carry `uncertain_truncated` past the cap and `malformed` once malformed; both are unknown for good and
  release-custody refuses them (and `descendants_truncated`) whatever the leader record is.
- outstanding() retries a failed custody write before reporting it.
- atomic_write accepts bytes (written unchanged); the runner keeps an unreadable custody.json as
  .orch/custody.unreadable-<time>.json (0600, anchored) before its own record replaces it.

## Runner off (D1078, branch fix/runner-off from batch/0887)
No existing test or assertion was edited, weakened or removed. No existing test starts a runner session through the
public entry (`main(['run', ...])`); all call Runner.run directly (the internal start), so none needed moving. New:
test_audit_a4r_runner RunnerOff (RUNNER-OFF-1, 2 tests). Data: runtime-releases.json "0.8.87" digest refreshed in place
(acb44c44... -> c10af604...); RUNNER-OFF-1 added to tests/requirements/a4t-custody.json.
