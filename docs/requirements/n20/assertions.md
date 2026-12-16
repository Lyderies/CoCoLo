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
