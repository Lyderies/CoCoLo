# Incoming assertions and hand-offs

| Incoming ID | Old → new |
| --- | --- |
| RU-1 | A four-field refusal → the same four required fields with optional validated `cause` and discarded `detail`. Other keys, unknown codes and untrustworthy captures remain unreadable. The busy retry still requires the original envelope. |
| RU-2 | The saved unreadable step reply held only readiness and reason code → it also records the step and fixed rejection rule. The outer command adds that rule to its existing refusal reply. |
| RU-F3 (D1901) | Extended dispatch refusals became unreadable → valid envelopes report the dispatch refusal and its allow-listed cause. Rejected replies identify the rule using a fixed name. Covered by RU-F3-1 through RU-F3-3. |
| RU-F1 | Exit-zero classification before duplicate-key checking → deferred to 0.5.0. |
| RU-F2 | Exit-zero `ready: true` reply with an arbitrary reason code → deferred to 0.5.0. |

The red commit added RU-F3-1 through RU-F3-3 tests. Existing test assertions were preserved in both fix rounds. Round 2 added cases for the bare refusal and login retry envelope (RU-1, RU-F3-1), missing and mistyped fields and exit-zero classification (RU-1, RU-F3-2), and fixed diagnostics in the saved and command replies (RU-2, RU-F3-3). The exit-zero cases preserve the classification pending RU-F1 and RU-F2.

## Pin applied by the primary (D1849)

Commit `0f477f81c` updated the `review_runner.py` entry in `golive_spawn_inventory.json` for RU-F3. The `module_ast_sha256` changed from `cbddd367f5fafa79e708beb27654730237f70bf40fc9a8314e5245e861c6c48a` to `9b790b56a50f9d8602b67d9f42e30cc990442ca1eff5278eb01757d2ad07fc3f`.
