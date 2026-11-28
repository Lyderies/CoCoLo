# S36a assertion changes

Source commits: runner 5c3678d, core 73bf0fce, ledger 319c870f.
All 80 source test methods and their assertion/contract calls are retained.
The only two changes of assertion meaning are in
`GoalLedgerStore.test_GL20_goal_records_ingest_into_records_with_links_and_schema_stays_15`:

| Old | New | Reason |
|---|---|---|
| `self.assertEqual(15, LEDGER_SCHEMA_VERSION)` | `self.assertEqual(19, LEDGER_SCHEMA_VERSION)` | The old base used schema 15; a6d5a41a already uses schema 19 (S17c). Goal records must use the existing schema without a new migration. Keeping 15 would fail on unrelated accepted work before reaching missing goal-record ingestion. |
| `self.assertEqual(15, self.rows("PRAGMA user_version")[0][0])` | `self.assertEqual(19, self.rows("PRAGMA user_version")[0][0])` | Same unchanged-schema requirement, checked on the actual database after ingestion. No production schema or records were changed. |

The historical method name ending in `schema_stays_15` is retained for one-to-one
traceability. Its docstring states the rebased baseline of 19. The authority's quoted
GL-20 statement in the requirements registry remains verbatim, with this documented
baseline adjustment.

No other assertion meaning changed. The comprehension variable `l` was renamed to
`row` for ruff E741, including inside assertions; no values, comparisons, lengths,
limits, timeouts, expected errors, or membership checks changed. Unused assignments
and imports were removed and two semicolon lines were split for lint.

`tests/requirements/s36a.json` stores per-method assertion-call counts and SHA-256
fingerprints derived from the source commits, after only the alpha rename and the
two schema substitutions above. The independent registry test verifies all 243
assertion/refusal/contract calls against those fingerprints. The original closed
stop-record contract helper was copied in full; its assertions are unchanged.

Fixture changes (package imports, deferred initialization, in-process core client,
ledger runtime authorization and cleanup) are listed in mapping.md. They do not
replace, skip, mock, or catch the behavior assertions. Each method has an explicit
`unittest.expectedFailure` marker; the separate audit disables it and rejects
unrelated errors or an unexpected pass.
