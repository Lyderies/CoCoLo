# H-N20 assertion changes

No existing test assertion was changed or removed. Eight new tests were added
(tests.test_golive_u21_binding.OwnerSignInEntryTests).

Review pin data updated (not an assertion): packages/codex-agents/tests/golive_spawn_inventory.json
`codex_agents/login_store.py` module_ast_sha256
d1df7d1702a0eb0f00bfc31a851bef7193722dac86cf9d356e5eb2901a95a297 -> ab9c54d74704bbfcbfae30283912bab5e0dd97c85bdfb9bccb7ccd6776d9222c
(login_store.py gained the entry; it has no spawn site, the inventory diff touched only this key).

## Fix round 1 (own-branch tests from c3fc53d05, not yet merged; changed as the review required)
- test_entry_refuses_from_a_child_or_container_before_touching_state: old cases env '1', env 'other', temp marker 0,
  temp marker 1 (marker 0 left in place during the marker-1 case; production paths only compared as a set) -> new: same
  refusal assertions (controller not called, 'not from a CoCoLo child or container', 'nothing was changed', no persistence
  call, no state folder) per isolated case for env '1', 'other' and '' and for each production marker alone; each temp
  marker alone (asserted the only one present, removed before the next); the production marker tuple is compared exactly
  and in order; a control case must reach the controller. Reason: review F1.
- test_no_settings_or_container_route_reaches_the_entry: old `count('VMLoginController(') == 1` in login_store source and
  'VMLoginController(' in the entry source -> new: AST walk of every runtime codex_agents .py finds exactly one sign_in(...)
  call, in login_store.py inside owner_vm_sign_in. Signature, container_launch and bad-name assertions unchanged. Reason:
  review F5.
- No existing assertion elsewhere changed. Pin data: golive_spawn_inventory.json codex_agents/login_store.py
  module_ast_sha256 ab9c54d74704bbfcbfae30283912bab5e0dd97c85bdfb9bccb7ccd6776d9222c ->
  79653bc8c85c5cba7b624081d4be2985d381113d2f080ca5c60cd991bda4a7be.

## Fix round 2 (review G1: the old wording was untrue on a fresh store)
- test_store_or_reserve_failure_refuses_plainly_with_nothing_changed (two places): assertIn('nothing was changed') ->
  assertIn('no credential or binding was changed'). Snapshot-unchanged, no-SECRET and no-persistence-call assertions
  unchanged. Reason: G1, the store/reserve refusal no longer claims nothing changed.
- test_busy_login_refuses_with_the_store_files_unchanged and
  test_stale_completion_through_the_entry_neither_binds_nor_releases_the_successor (busy part): assertIn('nothing was
  changed') -> assertIn('no credential or binding was changed'); 'in use', snapshot and holder assertions unchanged.
  Reason: G1, the busy refusal is also a reserve outcome and now uses the exact wording.
- test_writer_cleanup_failure_is_reported_plainly_and_leaves_the_login_usable: unchanged (kept; the new G2 test adds the
  true finish failure).
- Pin data: golive_spawn_inventory.json codex_agents/login_store.py module_ast_sha256
  79653bc8c85c5cba7b624081d4be2985d381113d2f080ca5c60cd991bda4a7be ->
  8db1731c0b32b95f7ecbd2438ceabd768fd1d496ce843488e7a225d436b03f58.

## Acceptance correction (primary, after fix round 2; confirmation reviews/040-n20-confirm2)
- No existing assertion changed. Added test_reused_controller_reports_a_later_reserve_failure_as_not_started (VMLoginController
  resets `reserved` at the start of sign_in) and test_unsettled_writer_busy_text_does_not_promise_a_running_owner (the busy
  text also covers an unsettled writer or one awaiting reconciliation). Both failed on dc0f61384, pass now.
- login_store.py pin 8db1731c.. -> bd8bab2ca8f4259a01e6ee0a2f6aa08385fd101eba0c37d1db168fb49b5ec425.

## Independent-decision correction (reviews/040-n20-decision: Codex verifier asked for two narrow wording fixes)
- Busy text no longer names a holder ("could not be reserved: another writer may hold or have claimed it, or recovery or
  your reconciliation may be needed"). Changed assertions, same requirement N20-3 (wording only, nothing weakened):
  'in use' -> 'could not be reserved' in test_busy_login_refuses_with_the_store_files_unchanged and the busy part of
  test_stale_completion_through_the_entry; assertNotIn 'in use' -> 'could not be reserved' in
  test_unexpected_error_after_reserve_never_claims_no_sign_in_started; 'waits for recovery or your reconciliation (see its
  status)' -> 'recovery or your reconciliation may be needed' in test_unsettled_writer_busy_text_does_not_promise_a_running_owner.
- Unreadable availability gets a cause-neutral refusal; test_unreadable_availability gains two assertions.
- New test_exclusive_create_collision_with_a_released_empty_lock_names_no_holder.
- Red proof: 5 tests failed on efc0936a2's login_store.py; all pass now. Pin bd8bab2c.. -> cf45a31cf2225f0f08bff9ae1d37067ff58d4cb447b69b94dba76acf34e34cb6.
