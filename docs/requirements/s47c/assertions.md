# S47c changed assertions and fixtures (old -> new, with the requirement that permits each)

1. `tests/test_bridge.py::CodexBridgeTests.test_children_load_no_execpolicy_rules` (S47C-1: add `--ephemeral` to the
   runtime-required options)
   old: `assertEqual(("--ignore-user-config", "--ignore-rules"), bridge.CODEX_REQUIRED_EXEC_OPTIONS)`
   new: `assertEqual(("--ignore-user-config", "--ignore-rules", "--ephemeral"), bridge.CODEX_REQUIRED_EXEC_OPTIONS)`
   The refusal sub-cases of that test are unchanged (a help listing only `--ignore-user-config --json`, and empty help,
   are still refused before launch). New refusals for a help lacking `--ephemeral` (or either other option) are in
   `test_s47c_clients.RuntimeRefusalTests`.
2. `tests/test_claude_init_plugins.py::InitCheckTests.test_CI_2_an_older_client_without_those_keys_still_passes`
   (S47C-6: a missing permissionMode fails closed) renamed
   `test_CI_2_S47C_6_a_client_without_permission_mode_stops_the_child`
   old: frame without permissionMode -> `assertNotIn("permissionMode", frame)`; `assertIsNone(self.check(frame))`
   new: the same frame (from `init_frame`, permissionMode deleted) -> `assertNotIn("additional_directories", frame)`;
   `assertEqual("permission_mode_mismatch", self.check(frame))`. A missing `additional_directories` is still accepted
   (S47c does not require it).
3. `tests/test_routing.py::ProviderRoutingTests.test_policy_validates_admission_settings` (S47C-4/5 fallback: both
   Claude pins exclude 2.1.336)
   old: claude `{"minimum": "2.1.0", "maximum_exclusive": "2.2.0"}`
   new: claude `{"minimum": "2.1.0", "maximum_exclusive": "2.1.336"}` (Codex expectation unchanged)

Fixtures (no assertion text changed; S47C-6 makes an init frame without permissionMode stop the child, so the shared
fakes now report the mode CoCoLo sets, as every real client since 2.1.323 does):
4. `tests/test_bridge.py::init_frame` default gains `"permissionMode": "dontAsk"` (used by every Claude bridge,
   billing-probe and client-check fake, incl. `PROBE_INIT`).
5. `tests/test_s33g_check_client.py` inline init frame of the production-probe fake gains `'permissionMode': 'dontAsk'`.
6. `tests/fixtures/s33g-healthy-stream.json` init frame gains `"permissionMode": "dontAsk"`.

No assertion was removed. Unrelated assertions kept: `test_providers` Claude boundary rows (2.1.0, 2.1.123 admitted;
2.2.0, 2.0.99 refused) still hold under `<2.1.336`; `test_s33g_check_client` uses its own literal `>=2.1.0,<2.2.0`
range; Codex pins and their tests are unchanged (no widening).
