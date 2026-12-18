# S35 HM-SPIRAL and S34b — round 2 (decision 641)

**UPDATE 2026-12-03 (int/p8-owner-edits):** round 1 and round 2 are COMMITTED on the integration branch, both proposed patches are
APPLIED under owner decision 670 (requirement-driven test changes need no permission; owner "ok" to 651), and the twelve changed
assertions are listed old -> new in [assertions.md](assertions.md). Review round 1 of that branch added: the ledger check runs without or
with invalid local records, and its reads page with eligibility before the limit (docs/requirements/p8-owner-edits/assertions.md). The text
below is the HISTORICAL state before that (uncommitted, refused by the permission check, awaiting the primary).

**Resume here.** Branch feat/s35-health-spiral, base round 1 c30ac24c. Round 2 fixes every finding of
reviews/040-s35-build/RESULT-review.md (Opus NOT-READY) per decision 641; contracts and the finding ->
sub-ID -> test map are in [requirements.md](requirements.md) (last section).

State: all round-2 code and tests are in the working tree, not committed. The 19 round-2 tests were red on
c30ac24c ([r2-red.txt](r2-red.txt), 15 then; 4 added after for past-limit/summary/history) and are green
([r2-green.txt](r2-green.txt)). Twelve ROUND-1 S35 tests now fail because decision 641 contradicts what they
assert (exact-90 no alarm, project-file settings, `record settings` accepted, unknown clears usage, flat
usage). Changing them was refused by the session permission check, so they are PROPOSED only:
[assertions.md](assertions.md) lists each old -> new; `git apply docs/requirements/s35/r2-proposed-assertions.patch`
(+ `r2-proposed-statements.patch` for the HM-S3/S5/S7/S35-LIMITS wording) makes the module 47/47. After the
primary's OK: apply both, regenerate scripts/test-requirements.json twice, rerun the modules below, commit.

Limits now live in the account state folder's `user-settings.json` (user_settings.UserSettings, closed ranges
SPIRAL_RANGES, docs/configuration.md table); `.orch/records/spiral-settings.json` and `orch record settings` are gone.

Verification ([r2-verification.txt](r2-verification.txt)): 18 non-socket modules + root metadata: only
test_s35_health_spiral (the 12 above) and test_health_ledger_fix (S9-HM4-4, pre-existing on a6d5a41a and
c30ac24c, no site added) fail; metadata_errors [], budget_failures []. Socket modules (learning_store,
collector_first_response, collector_read_scope, collector_stale, s7_owner_load, s32_runner_socket): all
green, 14.2 s. New integration module tests/test_s35_spiral_git.py (real git) registered. Catalogue
regenerated twice byte-identical. Ruff clean. No VERSION bump or digest (primary batch step, decision 555).

---

## Round 1 status (historical)


Authority: PLAN-0.4.0.md HM-SPIRAL; PLAN-0.4.0-v2.md S35/S34;
owner decisions 52, 310, 341, 555–558. Work stays uncommitted in this worktree.
No sockets, network, provider commands, installed services or container commands.

Accepted contracts: HM-S1 third review or severity not falling asks “accept and
merge, or continue?”; S2 fix-round scope growth; S3 1.5-hour no-merge warning
while agents run; S5 70% warning without planned rollover, unchecked launch
warning and 90% launch refusal; S7 11/9-minute and closed-run cases; S8 results
without closure, including refusal. HM-S4 manual rollover/resume refusal is
superseded by SW-4/decision 310; existing automatic rollover remains authoritative.
All applicable thresholds use validated owner-editable per-project settings.
S34b adds interval writers, a durable project/priority source, and shared
per-project monitor registration from the collector.

Implementation and source contracts: [requirements.md](requirements.md).
Existing assertion changes: **none**, see [assertions.md](assertions.md).

## Red → green

[Initial red](red.txt): the signal tests fail on the absent health_spiral module
(28 errors, including inherited duplicate tests subsequently removed). All six
new signal behaviors HM-S1/S2/S3/S5/S7/S8 now pass, including the exact plan
examples and the owner's Q2 threshold. S4 is an existing SW-4 guard, not a new
manual rollover implementation. The final S35 module has **29 passing tests**.

Additional behavioral reds, all now green: byte retention ([bounds-red.txt](bounds-red.txt));
real runner usage projection and excluding the lock from backups ([writer-red.txt](writer-red.txt));
no ledger wait in health ([ledger-red.txt](ledger-red.txt)); review reset after
merge, legacy step compatibility and registration-capacity containment
([followup-red.txt](followup-red.txt)); disappearing directory and numeric bounds
([safety-red.txt](safety-red.txt)); oversized integer setting validation
([numeric-red.txt](numeric-red.txt)). Other cases are coverage guards, not claimed
as regressions. No existing assertion was weakened to obtain green.

## Verification

[Registered regressions](verification.txt): **173 tests, 13 modules, 6.8 s worker
elapsed / 24.748 s combined worker time**; metadata, requirement, budget and unit
failures all empty. Modules (codex:tests prefix unless marked root):
test_s35_health_spiral, test_s34_priority_drift, test_s32_runner,
test_s32_runner_lifetime, test_s32_runner_records, test_s32_runner_usage,
test_s32_round2, test_s32_round3, test_s32_round4, test_lifetime_cap_guard,
test_s17c_installed_catalogue; root:test_generate_test_metadata and
root:test_entrypoint_inventory.

After the final record validation changes, [registered recheck](verification-final.txt):
**102 tests, six modules, 7.0 s worker elapsed / 11.587 s combined worker time**;
`metadata_errors: []`, `requirement_failures: []`, `budget_failures: []`,
`failed_units: []`. These are test_s35_health_spiral (29 tests),
test_s34_priority_drift, test_s32_runner, test_s32_runner_records,
test_lifetime_cap_guard and root:test_generate_test_metadata.

Catalogue generated twice byte-identically, SHA-256
`eba4a87ff2049e337d34c242fe41b3ac90d68e12f7052574dbb65314877f717b`.
Ruff and diff whitespace checks pass. New module/IDs and the new validation
cap site are registered. Runner archive/restore and S32 compatibility passed.

`test_runtime_release`: two inventory/order/uniqueness checks pass; the version
digest check still fails ([runtime-release.txt](runtime-release.txt)), as already
recorded on S34/decision 555. The primary batch must bump VERSION and record its
final runtime digest. That assertion and release identity were left untouched.

## Operational source and handoff

Validated owner-editable limits live in `.orch/records/spiral-settings.json`;
defaults live in `spiral_records.DEFAULTS` (1.5 h / 10 min / 3 rounds / 70% / 90%).
The owner uses `orch record settings` to change them without restart. S34b's
runner launch writer records step IDs, current usage-check status and confirmed
completion intervals. `orch record project` publishes the durable project source
and priority projection; merge/progress/review/result evidence belongs in that
record, never a hardcoded plan path. Normalized runner usage feeds it automatically.
One collector registration per project combines S1–S8 and S6. Active roots are
published by the existing ledger sweep; health consumes them without SQL or waits.

Primary socket reruns (not executed here): codex:tests.test_health_monitor,
codex:tests.test_learning_store, codex:tests.test_collector_first_response,
codex:tests.test_collector_read_scope, codex:tests.test_collector_stale,
codex:tests.test_s7_owner_load, codex:tests.test_s32_runner_socket. Use a short
TMPDIR and clean environment, with COCOLO_SKIP_REAL_PODMAN=1. The inherited
S32 core-wire rerun list remains in ../s32/PRIMARY.md.

No sockets, provider commands, containers, network, install, live-service access,
git metadata writes or commits were used. No test is left in flight. All changes
are in this worktree; primary release identity and socket checks remain explicit.

## Raw evidence removed (decision 1017)

11 raw evidence file(s) were kept in this folder (2026-12-03): bounds-red.txt, followup-red.txt, green-initial.txt, green.txt, ledger-red.txt, numeric-red.txt, r2-green.txt, r2-red.txt, red.txt, safety-red.txt, writer-red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
