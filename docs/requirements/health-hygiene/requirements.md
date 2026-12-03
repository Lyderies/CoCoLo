# Health hygiene requirements (HG-U1, HG-U3)

Source: DESIGN-0.4.0-health-hygiene.md (decision 799). Machine-readable rows: tests/requirements/hg.json.

- HG-1 Old (over 24 h) self-restart with a non-faulted lane: history (`account_health.info`), not attention.
- HG-2 `hold_unverified_takeover` (its text says nothing needs doing): info, not attention; still in the monitor findings.
- HG-4 Unclosed-orchestration warning: full id plus working commands. Root cause of `history_invalid_request` below.
- HG-5 `account_health.summary`: "ok, N things to look at" when only info items; "degraded" only if action is needed.
- HG-3 (preparation-folder command) is unit HG-U2, not built here.

## Root cause of history_invalid_request (HG-4)
The warning printed an orchestration ID (`orc:` + 64 hex, a keyed one-way digest of the handle, kept in the account ledger).
`learning-orchestration-status`, `learning-close-orchestration` and the other lifecycle commands need the orchestration
HANDLE (`orc_` + 48 hex, a secret the project's store holds; the account ledger keeps only its digest). The request encoder
(`orchestration_api.encode_orchestration_request`) refuses a handle that does not match `orc_[0-9a-f]{48}`, so the id
answers `history_invalid_request`. The handle cannot be derived from the id, so the health check cannot print it. Fix: the
text names the full id, `learning-orchestration-report --orchestration-id <id>` (takes the id) and
`learning-close-orchestration --orchestration-handle <orc_ handle>` (the handle the agent got when it opened it).
