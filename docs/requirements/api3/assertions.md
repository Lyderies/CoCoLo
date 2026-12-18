# API-3: existing assertions changed (fix round 1)

None removed. Each change below is in codex:tests.test_core_api_peer_uid (TwoUsersTests), made for FIX-R1 R2
(review 040-api3-test-review-run-20261206-120535), and none is weaker than before.

| # | Old | New | Why |
|---|-----|-----|-----|
| A1 | Cleanup `run_root(["userdel", user])`, registered AFTER useradd; asserted userdel exit 0. | `remove_user`, registered BEFORE useradd; asserts userdel exit 0 or 6 ("no such user") AND that the account no longer exists. | R2: a failed, partial or timed-out useradd left no cleanup. Exit 6 is the case where nothing was made; the new "account gone" check is stricter than exit 0 alone (a userdel that exits 0 but leaves the account now fails). |
| A2 | `self.uid = pwd.getpwnam(user).pw_uid` (KeyError if useradd made nothing). | `assertIsNotNone(account_uid(user), "useradd reported success but ... does not exist")`. | Same check, failing as an assertion with a plain message instead of a KeyError. |
| A3 | (none) useradd ran on whatever name was drawn. | `assertIsNone(account_uid(user), "... already exists")` before useradd. | R2: an existing account with the name is never used or deleted by this test. Added, not changed. |
| A4 | `run_root` asserted exit 0 of `sudo -n <tool>`. | Same assertion on `sudo -n timeout -k 5 50 <tool>`. | R2: `timeout` (as root) ends a slow useradd/userdel itself, so no creation is left running. |

Gate condition (not an assertion): `two_user_skip_reason` no longer reads GITHUB_ACTIONS (workers never see it; it
failed root:test_test_framework_integration's dropped-environment check) and is no longer cached per process.
Test helper: tests/test_test_framework_guards.py `run_fixture` gains an optional `catalogue_extra` (default: none),
so existing callers are unchanged.

## Fix round 2 (FIX-R2.md, review 040-api3-r1-confirm-run-20261206-122148)

No existing test assertion changed or removed. Two tests added (API3-R3, API3-R4).
Gate rule changed in scripts/test_framework.py combine_run_records (product of the test framework, not a test):

| # | Old | New | Why |
|---|-----|-----|-----|
| G1 | Platform gate ran only when `profile != 'soak'`, over ALL of a marked requirement's non-performance checks. | Runs in every profile (soak too), over the non-performance checks whose layer the profile selects (`(check_layer == 'soak') == (profile == 'soak')`, the missing-outcome gate's rule). | M1: a marked soak check was a false red in every ci gate and was never platform-checked in the soak gate. Not weaker for API-3: its two checks are scenario-layer, so the ci gate judges both exactly as before. |
