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

## Final-review corrections (MERGE-BRIEF "Final-review corrections")

No existing test assertion was changed or removed: R1-R3 added 8 new test methods (9 cases: R2 has 2 subtests); the module has 15 methods. Two pinned values in a test fixture changed
(both from the earlier affected-run fix 37975755, found by codex:tests.test_health_holds::
test_unrelated_lifetime_caps_bytes_are_preserved, which pins every baseline registry entry exactly through the approved
changes in packages/codex-agents/tests/s15-cap-shape-updates.json):

1. `takeover_journal.py::validate` approved `new`:
   - OLD: checks 7, ends "A1: fixed integer, version, path, authorization and at-most-64 listed-run widths; one journal
     ends at completion or pre-stop undo."
   - NEW: checks 8, the same ends text plus the UPD-0888-11 `lost_consent` sentence (kind bytes and test unchanged).
   - WHY / NOT WEAKER: UPD-0888-11 added one bounded check (`lost_consent` in 1..MAX_INTEGER) with its own past-limit test
     (test_reaudited_takeover_validator_bounds_the_owner_loss_consent_to_its_integer_width); the pin stays an exact
     equality of the whole entry, one more check is pinned.
2. `launch_journal.py::_write`: new approved relocation `{old: <the entry>, new: null, moved_to:
   launch_journal.py::_write_locked}`.
   - WHY / NOT WEAKER: the size check moved with the body into `_write_locked`; the test then asserts the old key is gone
     AND the entry at the new key equals the old one exactly (`moved_entry` defaults to `old`), so nothing is unpinned.

Registry (not a test): tests/lifetime_caps.json key `service_restart.py::_superseded` -> `service_restart.py::_stop_record`
(the one bytes check moved into the shared reader of both records; same check count, kind and test).
