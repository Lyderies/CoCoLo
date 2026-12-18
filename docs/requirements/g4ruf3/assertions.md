# Incoming assertions and hand-offs

| Incoming ID | Old → new |
| --- | --- |
| RU-1 | A four-field refusal → the same four required fields with optional validated `cause` and discarded `detail`. Other keys, unknown codes and untrustworthy captures remain unreadable. The busy retry still requires the original envelope. |
| RU-2 | The saved unreadable step reply held only readiness and reason code → it also records the step and fixed rejection rule. The outer command adds that rule to its existing refusal reply. |
| RU-F3 (D1901) | Extended dispatch refusals became unreadable → valid envelopes report the dispatch refusal and its allow-listed cause. Rejected replies identify the rule using a fixed name. Covered by RU-F3-1 through RU-F3-3. |
| RU-F1, RU-F2 | Deferred to 0.5.0. |

Existing test assertions and pins required no edits.
