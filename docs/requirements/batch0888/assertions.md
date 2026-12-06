# batch/0888 assertion changes

## Affected-run fix (d772b44b, MERGE-BRIEF "Affected-run failures")

F2 codex:tests.test_admission_capture_bytes::test_U2_1_the_tool_equals_the_real_jobs_charge_and_follows_a_product_change
(helper `header_follows_the_metadata`):

- OLD: `self.assertNotEqual(base, fixed("claude"))` (another provider's name and client versions move the fixed bytes).
- NEW:
  - `self.assertNotEqual(0, name)` with `name = 2 * (len("claude") - len("codex"))` (precondition: the variant differs);
  - `self.assertNotEqual(base, fixed("claude", policy=codex))` and `self.assertEqual(base + name, fixed("claude", policy=codex))`
    (the provider's name alone, in both counts, with the codex client versions held fixed);
  - `self.assertEqual(base + name + versions, fixed("claude"))`, `versions` = the length difference of the installed
    claude and codex client-version strings (minimum + maximum exclusive) in the held count.
- WHY: after S47c the claude client versions (2.1.0 / 2.1.333, 12 bytes) are 2 bytes shorter than codex's
  (0.164.0 / 0.175.0, 14 bytes) and the name is 2 bytes longer in the two counts, so `fixed("claude") == base == 640`
  by coincidence. The old check could only ever say "different", which the product no longer is.
- NOT WEAKER: the old not-equal is kept on a variant that provably changes the bytes (asserted non-zero), and is now
  an exact equality to the runtime's formula for both the name and the installed client versions: a sizing function
  that ignored the provider fails the name-only equality; one that ignored the client versions, or charged them by
  any other amount, fails the installed-policy equality. The old check passed any non-equal value (wrong deltas too).

F1 codex:tests.test_lifetime_cap_guard: no assertion and no guard code changed; only the registry
packages/codex-agents/tests/lifetime_caps.json (see STATUS.md for each entry and the code it was checked against).
