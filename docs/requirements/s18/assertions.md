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
