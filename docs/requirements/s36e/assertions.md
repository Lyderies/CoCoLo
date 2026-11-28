# S36e assertions

No assertion was changed, added to or removed from any existing test. Each of the nine S36e tests in
`packages/codex-agents/tests/test_orch_16_goal.py` changed only in its decorator: `@unittest.expectedFailure`
became `@requirements(...)`. The header docstring is untouched on purpose, so the line pins of the remaining
pending rows (GL-20, GL-21) in `tests/requirements/s36a.json` stay valid.

Assertions questioned against the design: none. One reading to confirm (design GL-22, lines 227-228):

- `test_GL22_a_coded_refusal_retries_three_times_then_is_a_failure_class` expects exactly three launch attempts
  over five hourly iterations, and `failures[code].count == 3`. The recurring rule (GL-6) fires at a count of 2,
  and its analysis unit would also try to launch (the fake refuses the first ten launches). The engine meets the
  test by (a) counting the failure only when the third refusal ends the retries, three counts at once, and
  (b) holding every launch while any refused unit's wait (`retry_at`) is open, which is 1 h, 2 h, then 4 h after
  the third refusal. A coded refusal is a system-wide condition (billing probe, capacity), so holding all launches
  is consistent with the design; the primary may want it per provider later.

| Test | Old decorator | New decorator |
|---|---|---|
| GL13Handoff x2 | expectedFailure | requirements('GL-13') |
| GL14NoIdleTurns | expectedFailure | requirements('GL-14') |
| GL17Proposals x2 | expectedFailure | requirements('GL-17') |
| GL22Refusals coded refusal | expectedFailure | requirements('GL-6', 'GL-22') |
| GL22Refusals silent refusal | expectedFailure | requirements('GL-22') |
| GL23CrashRecovery x2 | expectedFailure | requirements('GL-23') |
