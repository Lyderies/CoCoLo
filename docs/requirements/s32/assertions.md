# Assertion changes

No pre-existing test assertion was changed or removed. Existing tests and fixture
assertions remain intact. All S32 tests are additive.

Early new-fixture corrections: use the core's actual `confirm` forwarding scope;
query with `mode=forward`; fake transports return concrete `metered`/`unsent`
values; read orchestration status through its sealed snapshot/report rather than
assuming a SQL `status` column. Lost-reply injection targets the session rollover,
not its preceding capacity check. These correct fixture setup; no product
expectation was weakened.
