# qa1 status (CAND1-QA-1)

Verdict 2026-11-30: NO DEFECT. A close of a pre-update orchestration already carries the `qa` field.

Why: `history.orchestration_report` runs under the CURRENT runtime digest; `project_orchestration_report` finds the
orchestration by project + keyed external id (not per runtime) and reads QA rows by run id; the digest only feeds
`recording_status`. So `_orchestration_qa` (current scope) sees the QA of an orchestration opened under an older digest.
A status of a pre-update orchestration is refused `history_orchestration_other_scope` by design (only close reads an
earlier scope, S37-R8b-4; also pinned by test_s37g_native_close_after_update), so no qa gap exists there.

Pin: tests/test_qa1_preupdate_close.py (real HistoryService over a unix socket at runtime B, real HistoryClient, real
OrchestrationOwner transactions; only native enrollment is substituted). Green on first run. Registered in
test-layers/stages/timings; requirement CAND1-QA-1 in tests/requirements/cand1.json. No code or assertion changed.
