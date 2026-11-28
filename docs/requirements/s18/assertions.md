# Existing assertions changed

`tests.test_s17c_installed_catalogue.InstalledCatalogueTests.test_real_adapters_preserve_read_only_runner_arguments_and_results`
(one source assertion, executed for Claude and Codex):

- Old: `assertFalse(callable(getattr(adapter, 'gate', None)))`.
- New: `assertTrue(callable(getattr(adapter, 'gate', None)))`, plus
  `assertEqual(adapter.gate({}, {}, now_ms=0), {'decision': 'deny'})`.
- Reason: S18 adds the S17c transport interface. The old S17c absence assertion
  conflicts with the accepted S18 requirement; an unbound transport must refuse.
  Existing `adapter.modes == ('read-only',)` and `prepare(contained-write)` refusal
  assertions are retained. This is capability construction, not write activation.
- Evidence: targeted-initial.txt: both provider subtests failed on the old assertion.

No other pre-existing assertion was changed or removed. The existing policy test
module gains S18 tests; its `unittest.main()` guard moves below those new tests so
standalone execution discovers them.


## Round 2 (base a25d5ff1)

No existing assertion changed or removed (old -> new: none). Two fixture setups
were updated: the original Claude tool-list construction test supplies a synthetic
no-sources validator result, never real-client evidence; the S17c fake write adapter
now declares enabled readiness and its request helper supplies run/attempt bindings.
Every original assertion remains byte-identical. The round-1 assertion change above
is historical and was already committed in a25d5ff1.


## Round 3 (base 9fbd45c3, decision 534)

Existing assertions changed (old -> new):

1. `tests.test_claude_gate_transport.ClaudeGateTests.test_hook_entrypoint_isolated_help_and_malformed_input_block`
   - Old: `assertEqual(help_result.returncode, 0, ...)` and `assertIn(b'usage:', help_result.stdout)` for `--help`.
   - New: `assertEqual(help_result.returncode, 2, ...)` and the stdout is the deny answer
     (`json.loads(help_result.stdout)['hookSpecificOutput']['permissionDecision'] == 'deny'`).
   - Reason: S18-R3-N3, the hook has no success exit outside a gate decision; `--help` is now an unknown argument.
   - Evidence: round3-red.txt (that test failed against the old code once the new assertion existed).

Fixture changes only (no assertion changed):

2. `tests.test_claude_gate_transport.payload()` now includes `permission_mode='dontAsk'` (S18-R3-N1: a real Claude
   PreToolUse payload carries it and a missing one now refuses). Every test using it keeps its assertions.
3. `tests.test_s18_security_corrections` `test_claude_launch_rejects_reachable_allow_rules` and
   `test_verified_fixture_emits_explicit_nonempty_source_and_checks_gate_settings` write the exact rendered gate
   settings (`gate_settings_bytes()`) instead of `{"permissions":{"allow":[]}}`, which S18-R3-N2 now refuses as an
   incomplete file. Their assertions are byte-identical.

