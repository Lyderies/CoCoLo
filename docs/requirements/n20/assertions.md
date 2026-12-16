# H-N20 assertion changes

No existing test assertion was changed or removed. Eight new tests were added
(tests.test_golive_u21_binding.OwnerSignInEntryTests).

Review pin data updated (not an assertion): packages/codex-agents/tests/golive_spawn_inventory.json
`codex_agents/login_store.py` module_ast_sha256
d1df7d1702a0eb0f00bfc31a851bef7193722dac86cf9d356e5eb2901a95a297 -> ab9c54d74704bbfcbfae30283912bab5e0dd97c85bdfb9bccb7ccd6776d9222c
(login_store.py gained the entry; it has no spawn site, the inventory diff touched only this key).
