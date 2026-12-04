# Phase A2: active requirements without a proof

Owner 977; base `601207c0` (0.8.83), branch `fix/phase-a-evidence`.

**28 active requirements have neither a unittest check nor a lifecycle check:** 18 product requirements from CHALLENGE-claude D5, plus 10 machinery requirements whose unrelated behaviour-test tags were removed. No test method or product assertion was removed.

This is the structural gap list, not a claim that the other requirements were demonstrated in this build. Requirements with registered but unexecuted checks cannot be counted as demonstrated.

## Product gaps (18)

The plan labels below preserve provenance. Those plan documents are outside this checkout; their links open the checked-in lifecycle statements and original source fields in `tests/e2e/requirements.json`. Other links open the authored requirement files.

| ID | Requirement source |
|---|---|
| API-26 | [PLAN-0.4.0-terminal.md section 9](../../../tests/e2e/requirements.json) |
| API-27 | [PLAN-0.4.0-terminal.md section 9](../../../tests/e2e/requirements.json) |
| API-3 | [PLAN-0.4.0-terminal.md section 9](../../../tests/e2e/requirements.json) |
| GL-25 | [tests/requirements/s36a.json#GL-25](../../../tests/requirements/s36a.json) |
| L12.2 | [PLAN-0.4.0.md T7](../../../tests/e2e/requirements.json) |
| L12.6b | [PLAN-0.4.0.md T7](../../../tests/e2e/requirements.json) |
| L17.1 | [PLAN-0.4.0-v2.md SW-15](../../../tests/e2e/requirements.json) |
| L17.2 | [PLAN-0.4.0-v2.md SW-15](../../../tests/e2e/requirements.json) |
| L17.3 | [PLAN-0.4.0-v2.md SW-15](../../../tests/e2e/requirements.json) |
| L17.4 | [PLAN-0.4.0-v2.md SW-15](../../../tests/e2e/requirements.json) |
| L18.1 | [PLAN-0.4.0-v2.md SW-15](../../../tests/e2e/requirements.json) |
| L6.3 | [PLAN-0.4.0-v2.md SW-15](../../../tests/e2e/requirements.json) |
| ONE-9c | [tests/requirements/one-exe-u2.json#ONE-9c](../../../tests/requirements/one-exe-u2.json) |
| P4-REPORT | [docs/requirements/rsd-s3/requirements.md#P4-REPORT](../../../docs/requirements/rsd-s3/requirements.md) |
| PP-3.2 | [tests/requirements/s17c.json#PP-3.2](../../../tests/requirements/s17c.json) |
| RS-B-B6-6 | [docs/requirements/b6.md#RS-B-B6-6](../../../docs/requirements/b6.md) |
| TERM-17 | [PLAN-0.4.0-terminal.md section 4](../../../tests/e2e/requirements.json) |
| TERM-5 | [PLAN-0.4.0-terminal.md section 4](../../../tests/e2e/requirements.json) |

## Machinery gaps (10)

| ID | Why the old tags cannot prove it |
|---|---|
| S13C-1 | Elapsed module time under the specified full-run load was never asserted. |
| S13C-3 | The test asserts product behaviour, not an assertion-preservation ledger. |
| TESTSPEED-1 | Elapsed module time under the specified full-run load was never asserted. |
| TESTSPEED-2 | The test asserts product behaviour, not an assertion-preservation ledger. |
| TESTSPEED-3 | The fixture uses the optimization but the tagged assertions do not check its cost or mechanism. |
| TESTSPEED-4 | The fixture uses the optimization but the tagged assertions do not check its cost or mechanism. |
| TESTSPEED-5 | The fixture uses the optimization but the tagged assertions do not check its cost or mechanism. |
| TESTSPEED-6 | The fixture uses the optimization but the tagged assertions do not check its cost or mechanism. |
| TESTSPEED2-1 | The setup behaviour tests never assert total module runtime under the specified full-run load. |
| TESTSPEED2-3 | The ledger-lock and setup behaviour tests do not assert that an assertion-preservation ledger exists or is complete. The valid TESTSPEED2-2 lock proof remains linked. |

## Evidence that still needs to run

69 further active requirements have lifecycle checks but no unittest checks. They remain `no_evidence` unless the checks actually ran in the same invocation being judged. Merely generating their lifecycle links never makes them demonstrated. The gate accepts those actual reports through `--lifecycle-evidence`; their requirement summary alone is not proof.

S13 B1 remains linked to its measured test, selected with `--stage performance --jobs 1` and by the nightly/manual performance workflow. Without that executed evidence it is `no_evidence`, not demonstrated. Its 5 ms assertions remain enforced. The measured slowdown control runs in that lane too; the cheap threshold control remains in ordinary CI.

A pass+skip proof is `partly_skipped`; an all-skipped proof is `only_skipped`. Unexecuted required checks are `no_evidence`, including ordinary checks. Missing ordinary outcomes in a purportedly complete stage record remain a structural error; failed and incomplete stage evidence still fail the aggregate gate. Normal runs report `no_evidence`, `only_skipped` and `partly_skipped`; release mode rejects them for every active product or machinery requirement, and still rejects planned requirements.

Planned, retired, superseded and deferred states are explicit in the authored Markdown status comments or JSON rows and validated against the catalogue; they are not inferred from statements. Existing independent soak-profile enforcement remains in place.

Reproduce the structural list from `scripts/test-requirements.json`: select rows with `status` absent/`active`, an empty `checks` list, and no `lifecycle_checks`. Separate machinery with `test_framework.META_PREFIXES`. Runtime no-evidence/skip counts and IDs come from judged outcomes in each run record.
