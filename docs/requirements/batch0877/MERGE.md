# 0.8.77 batch merge notes (worktree cocolo-batch24, branch merge/batch-0877, from 0.8.76 = 15b39b74)

No VERSION bump, no digest refresh. No assertion was changed to make a merge pass.

## 1. feat/s24-test-receipt (65a8025e) -> merge 77508683
- scripts/test-layers.json, test-stages.json, test-timings.json: content conflicts (both sides append at the end).
  Resolved by key-wise union (0.8.76's split-module entries kept, S24's `codex:tests.test_test_receipt` added).
- scripts/test-requirements.json: conflict; resolved by union then regenerated with
  `scripts/generate_test_metadata.py --catalogue` (run twice, byte-identical).
- packages/codex-agents/tests/test_patch_out.py and codex_agents/patch_out.py: the S23 hunk in S24 was identical to
  0.8.76's S23-8b; the merge took 0.8.76's version unchanged (no diff against HEAD).
- runtime_files.py: automatic union (adds `codex_agents/test_receipt.py`).
- lifetime_caps.json: automatic; S24's six `test_receipt.py::*` entries are new keys, no moved/changed entry, so
  s15-cap-shape-updates.json needs no record.
- container_runtime.py: automatic (S24 adds capture/lifecycle methods; no overlap with 0.8.76 edits).
- S24 edits no test of a module that 0.8.76 split, so no test had to be re-homed.

## 2. feat/s18-gate-server (a36896a6)
- scripts/test-layers.json, test-stages.json, test-timings.json: same union resolution (five S18 modules added).
  test-entrypoints.json and test-requirements.json merged automatically; requirements regenerated twice, identical.
- runtime_files.py: automatic union (S18 gate files + `gate_hook.py`).
- S18 edits no module 0.8.76 split. Its edits to `test_s17c_installed_catalogue.py` and
  `test_s17c_provider_adapters.py` merged cleanly (they are S18's own recorded assertion changes in
  docs/requirements/s18/assertions.md: gate now present on the read-only adapter and denies `{}`; write adapter
  fixture gets gate_ready/run binding).
- NON-TRIVIAL (not a textual conflict): `test_lifetime_cap_guard` failed on the merged tree. S18 added 16 count-limit
  sites (gate_server.py, adapters/codex_gate.py, gate_hook.py, gate_policy.py::is_read_command) and did not list them
  in packages/codex-agents/tests/lifetime_caps.json. Added 16 NEW entries (kind/ends/test, per-attempt lifetime
  described for each). No existing entry moved or changed, so s15-cap-shape-updates.json is untouched
  (test_health_holds passes). The past-limit test bound to count/bytes entries is an existing S18 test:
  `test_item_message_and_byte_caps_and_duplicate_requests` (codex_gate) and
  `test_capacity_private_journal_and_lifetime` (gate_server). The primary/S18 owner may want to confirm these ends.
