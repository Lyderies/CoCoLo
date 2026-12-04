# Assertion changes (audit A2)

No existing assertion is edited, removed or weakened. All existing tests in the modules run (listed in STATUS.md)
pass unchanged.

## Proposals for the owner (not made)

1. tests/test_core_api_talk_control.py `AuditTests.test_api23_reads_are_not_audited_and_no_secret_is_written`
   sends `context.push` with extra fields `token` and `passphrase` and expects the call to succeed. A2-I1 refuses
   unknown fields on every other state-changing method; context.push is the one exception, kept only because of
   this assertion. Proposal: old "context.push with unknown fields succeeds (and they are not written)" -> new
   "context.push with unknown fields is refused `invalid_params` and writes nothing to commands.jsonl"; then add
   `"context.push": {"text", "kind"}` to core_api.CHANGE_FIELDS.

## Behaviour changes an existing test could see (all existing tests still pass)

- Stranded start claims (E2c-10): a timed-out stranded child now gets SIGTERM first and SIGKILL only after
  STOP_GRACE_SECONDS (5 s) and a fresh identity check; the claim still ends `failed` / `start_timeout` once its
  group is gone. A claim recorded without a birth (a ledger row written by 0.8.85 or older) ends `failed` /
  `child_unverified` at twice the timeout, and its process is left running.
- `LearningLedger.set_start_child(project_id, attempt, pid)` without `birth` now reads the pid's birth at that moment
  (the caller's own child), so existing callers record an identity.
