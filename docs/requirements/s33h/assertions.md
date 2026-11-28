# Assertions and fixtures

Original round-1 assertion changes: none; decision 646 changes are listed below.
Authorized exhaustive fixtures, old -> new (S33H-READ, decisions 568/621):
- test_core_api_round4.READS: prior set -> prior set plus `settings.get`.
- CoverageRound4.CALLS: prior mapping -> prior mapping plus `settings.get: ({}, "settings")`.
Every equality, allowed/refused scope expectation and record-effect assertion is preserved.

Micro round 2: zero existing assertions changed/removed. ASSERTIONS-round2.log
proves original test files remain verbatim prefixes and the original capture
assertions remain unchanged. New regressions are appended. The preserved old
reserve/shape expectations fail as listed in STATUS.md; no skips, expected-failure
markers or compatibility behavior hide those conflicts. Current capture adds
settings-mixed/stopped/draft and refreshes settings-populated/empty/unknown/missing
for fixed 80%, goal_state and omission counts; unrelated contracts stay unchanged.

Micro round 3 — decision 646 (supersedes the round-2 preservation instruction).
Only the four named round-1 Python tests have changed expectations; every other
assertion and every original input remains. No production code changes this round.

Old -> new in `packages/codex-agents/tests/test_s33h_settings.py`:
- `test_real_goal_records_round_trip_read_only_without_extra_fields`: exact settings
  shape without goal_state -> same shape plus `goal_state: running`. Record-byte
  equality, read scope, no settings writer and all existing projected values remain.
- `test_empty_and_changed_records_are_not_cached_or_defaulted`: stored reserve 72
  -> 80; missing reserve unknown -> 80. Empty/changed ask-list and ceiling checks remain.
- `test_missing_damaged_oversized_and_unsafe_records_are_unknown`: reserve unknown
  -> 80 in the shared expected result. Owner-ask and goal ceiling stay unknown for
  every missing, damaged, oversized, symlinked or otherwise unreadable record.
- `test_bad_field_shapes_and_sensitive_extras_never_escape`: each invalid stored
  reserve unknown -> 80; exact safe projection's stored reserve 75 -> 80.
  All seven invalid ceiling assertions and exclusion of model/api_key/money/text
  extra fields remain unchanged. Owner-ask fixture expectations change as follows:
  - scalar `install`: unknown -> unknown (unchanged).
  - 21 `install` entries: unknown -> all 21 entries (within the writer's 40 limit).
  - one 81-character entry: unknown -> empty list, dropped count 1.
  - one None entry: unknown -> empty list, dropped count 1.
  - one `sk-abcdefghijk` entry: unknown -> empty list, dropped count 1.
  - one `gpt-6.1-sol` kind: unknown -> that same SAFE_NAME kind (no provider deny-list).
  - one `sonnet` kind: unknown -> that same SAFE_NAME kind (no provider deny-list).
  - one `/private/secret` entry: unknown -> empty list, dropped count 1.
  - one `api_key=hidden` entry: unknown -> empty list, dropped count 1.
  Count expectations are explicit for every fixture; valid/scalar cases have no
  omissions. Model-valued extra fields still cannot escape the exact projection.

The only Go change is `TestS33hReadOnlyCoreSettings`: 75% -> 80%; see
`../../../../cocolo-terminal-s33h/docs/s33h/assertions.md` (decision 646).
All added round-2 tests, deadline/FIFO guards, scope assertions, and unrelated
contracts are preserved. ASSERTIONS-round3.log audits the incremental changes.
