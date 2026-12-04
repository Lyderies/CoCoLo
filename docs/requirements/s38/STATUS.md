# S38 status

BUILT; primary native acceptance and review pending (decision 649). Uncommitted as requested. No VERSION, runtime digest, dependency or installed-state changes.

Authority: S38/Q5 in PLAN-0.4.0-v2.md and OWNER-DECISIONS-0.4.0.md decision 344. Requirements: requirements.md / tests/requirements/s38.json (S38-1..5).

Implemented:
- Refused bridged opens transfer their original request to the project host as `waiting_for_usage`, showing the measured reset. The host sends it after the reset through the current routing row, fresh account snapshot, new assignment identity, normal original-open admission, preparation, claim and dispatch. Recovery has no provider names or alternative provider list; existing per-provider usage classification (90%) remains authoritative.
- A provider cutoff produces the host-owned terminal `usage_exhausted`. Child partial result/artifacts/evidence are fenced out; cleanup and account release precede a fresh resend. Exactly one fresh resend is permitted for a cutoff; a waiting request stops after two reset opportunities with a plain line.
- Owner status/cancel use the existing commands and enrolled host scope. Cancel is checked again at preparation and dispatch authorization, including the race with a completed account open. Children have no resume operation. Child-provided usage-cutoff facts are rejected.
- The host's private bounded `usage-recovery.json` journal preserves waiting/cancelled state and retry counters. A resend reservation is flushed before I/O. An ambiguous in-flight resend stays held after restart, with no blind duplicate. Unknown reset times are displayed as unknown and queried through the account snapshot without starting provider work. This is machine-local control metadata beside the launch directory, not a new learning/account record type or table.
- Existing `provider_rejected` and all validated codes remain accepted. Added `waiting_for_usage` (run state/reason) and `usage_exhausted` (terminal state/reason/outcome); schemas, event/outcome projection, result/dispatch validators, supervision, refusal steps and the client start-reason set include them.

Evidence:
- New `tests.test_s38_usage_recovery`: 18 fake-clock/account/transport tests, each added red then green; refusal/reset/resend, cutoff/discard/one resend, two resets, cancel/authorization/race, routing eligibility, journal round trip, structured adapter cutoff and closed reply validation.
- New native `tests.test_s38_usage_recovery_live`: real CLI/host wait-resend and owner-cancel tests using only the existing fake provider harness. Registered, NOT RUN here.
- Every existing assertion changed is recorded in assertions.md (three changes: bridge terminal/result states; verifier schema excludes the new host-only state).
- Passed named modules: passed-modules.txt. Native/process/deferred record compatibility list and observed worker timeout: NATIVE-RERUNS.md / primary-modules.txt. No full run is in flight.

Sandbox verification complete: requirements catalogue generated twice, byte-identical; root metadata 4 tests passed in 6.173 s; named runner metadata_errors []; root ruff and diff whitespace checks passed. See verification.md/json for exact results. Native acceptance remains pending, including the signature-input worker timeout. No primary/owner permission was requested and no release bookkeeping was changed.

## P6 integration fix step (int/p6-runahead, docs/p6-integration/FIXES.md group A)

Native acceptance on the integration head found S38 defects, fixed there: the usage resend thread used the
process-wide "client" enrollment (its result read was refused when another caller in the process enrolled again:
`client_runtime.thread_enrollment`, `RunDriver._usage_enrolled`); `settle_on_exit`/`close` on a driver built without
`__init__` (`_usage_executor` class default None); the MAX_RUNS bound on recoveries was a lifetime cap (finished
recoveries now end, `RunDriver._room_for_usage`, listed in lifetime_caps.json with past-the-bound tests); the S17c
pinned transcript gained `usage_exhausted`. C4 (test_bridge#5 vs S38-2/S38-4) RESOLVED 2026-12-03 on int/p8-owner-edits under owner decision 670: the test now expects usage_exhausted -> contract_validation_failed (assertions.md, "Decision 669 (C4)").

## Decision 691 fix step (Opus review NOT-READY; int/p6-runahead from be691a83)

Fixed red -> green, no existing assertion changed: H1 (S38-6: a resend never stays resending; restart and failed sends stop
plainly or wait again within the two chances; replacement journalled and stopped), M1 (S38-7: only account resets start a
resend; 10-minute least gap), M2 (S38-8: wake-up dry-routes every eligible provider; cut-off provider held), M3 (S38-9:
resend pool + reset reader), M4 (S38-10), M5 (S38-11), M6 (S38-12), L4, L5, L6. Left: M7/C4 (owner question 670), L1-L3 and
the hold length (docs/p6-integration/FIXES.md "Decision 691 — owner"). Details and runs: FIXES.md "Decision 691".
