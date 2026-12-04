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
