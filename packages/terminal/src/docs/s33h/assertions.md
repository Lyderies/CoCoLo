# Assertions and fixture extensions

Original round-1 assertion changes: none; decision 646 changes are listed below.
`testdata/core-replies.json` is re-captured with this S33h core:
- `settings.get / missing`: method_not_found -> successful settings with unknown
  owner-ask/goal values and health settings `not available yet` (S33H-READ).
- Prior case list -> prior list plus settings-populated, settings-empty, settings-unknown.
- Prior fixture metadata -> prior metadata plus `settings_core_sha256` and scoped provenance.
  The fresh capture is also in docs/s33h/core-replies.json. Every earlier non-settings
  case and the report oracles remain byte-for-byte equivalent as JSON values.
- Round2FakeCoreContract fixture setup: no settings reply -> captured `settings_reply`.
  FakeCore clones/returns that supplied reply. All key/type comparisons remain unchanged.
The package base lacks some accepted F2/F3 reporting additions present in the terminal's
earlier core captures. Replacing unrelated cases from this base would downgrade those
contracts. Only settings cases are refreshed in the shared fixture; the complete fresh
capture records the base difference honestly.
The package scope fixtures add settings.get as documented in its s33h/assertions.md;
no scope assertion is weakened or removed.

Micro round 2: zero existing assertions changed/removed. ASSERTIONS-round2.log
proves original test files remain verbatim prefixes and the original capture
assertions remain unchanged. New regressions are appended. The preserved old
reserve/shape expectations fail as listed in STATUS.md; no skips, expected-failure
markers or compatibility behavior hide those conflicts. Current capture adds
settings-mixed/stopped/draft and refreshes settings-populated/empty/unknown/missing
for fixed 80%, goal_state and omission counts; unrelated contracts stay unchanged.

Micro round 3 — decision 646 (supersedes the round-2 preservation instruction).
In `s33h_test.go`, `TestS33hReadOnlyCoreSettings`'s record-budget screen assertion:
`75%` -> `80%`, the engine's fixed reserve regardless of the stored value. Its
`At most 3`, `not available yet`, `Read only`, owner-rule, preference-byte equality,
no edit options and no writer/alternate-record calls assertions remain unchanged.
Every other Go test assertion and all fixtures remain unchanged this round.

The four authorized Python expectation updates (goal_state, fixed reserve and
per-entry omission counts without a provider deny-list) are itemized old -> new
in `../../../cocolo-s33h-pkg/docs/requirements/s33h/assertions.md` (decision 646).
The unreadable-record unknown values, bounds, privacy, no-write and scope checks
remain; model/routing extra fields remain excluded. ASSERTIONS-round3.log records
the sole incremental Go change.
