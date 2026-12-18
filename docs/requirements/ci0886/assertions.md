# CI0886: existing assertions changed (old -> new, reason)

## CI0886-3: commit IDs from before the 2026-12-04 history rewrite (decision 1018)
The public repository, and so every CI checkout, holds only the rewritten history. Each old ID below is replaced by its
rewritten twin, read from the commit map (`commit-map-old-to-new.txt`) by script, never typed. For every pair the
`packages/` and `scripts/` trees are byte-identical (`git rev-parse <old>:packages` == `<new>:packages`), so each test
extracts exactly the same source as before and proves the same thing.

| Old | New | Files (tests) |
|---|---|---|
| afb6f610 (0.8.66) | 07ed7d14 | test_s37_r8b_close_after_update (x3, incl. `origin == ...`), test_b4t_takeover_store (x3), test_b4t_takeover_owner (x2, incl. `revision == ...`), test_b4t_takeover |
| ce81bd96 (0.8.67) | 6521c40e | test_s37_r8b_close_after_update (x2), test_b4t_takeover_store, test_b4t_takeover (docstring) |
| 8d4a7ce3 (0.8.55) | 252da74a | test_rsf_s2_fence, test_upgrade_handover (x2) |
| 1c293c44 (0.8.58) | e9fba0ac | test_upgrade_handover (x2) |
| 227b0c5e (0.8.59) | 4e18a350 | test_b4t_takeover_owner, test_project_start_ledger |
| f4e8cea8...a7d8da (full) | 947d739c...e975d9 (full) | test_rsf_s6_classify |
| e933d3a6 | dad544c2 | test_rsf_s6_classify |
| dd7e5074 | 074b6a72 | test_rsf_s6_classify |
| 95ebe3a5 | c29c2473 | test_health_holds (`git show <id>:.../lifetime_caps.json`) |
| 782a7eed (0.8.61) | 2a45bdb3 | test_candidate_evidence_lookup:250, the expected failure text `... source commit 782a7eed` -> `... source commit 2a45bdb3` (the record it names changed, below) |

Data, not a test: `packages/claude-agents/previous-releases.json` `source_commit` of the 44 releases 0.8.40-0.8.83 was an
old-history ID (0.8.84 and 0.8.85 were already recorded with new IDs); each now names its rewritten twin. The field is
not part of any digest (`bundle_sha256` covers only `files`) and only test_candidate_evidence_lookup (AP3) reads it.

test_project_start_ledger and test_upgrade_handover did not fail in CI: they `skipTest` when the commit is missing, so
since the rewrite CI silently skipped their real-previous-release proofs (E2c-10, UPG handover). Now they run there.

## CI0886-2: tests/test_s53g_enforce_install.py:64 (EN-3)
old: `self.assertTrue(verified['ready'], verified)`
new: `self.assertEqual('ready' if sys.platform == 'darwin' else 'linux-limited', steps.verify_class(verified), verified)`
plus `self.assertIs(True, verified['enforcement']['ready'], verified)`.
Reason: on Linux `verify` is never `ready` because the operational-check sandbox preflight needs macOS Seatbelt (a known,
documented limit; setup's own `verify_class` names it `linux-limited`). On macOS the assertion is unchanged (ready). On
Linux it still fails on any other error (package, Claude, settings) and now also pins the guard part as ready. Checked
against the exact verify reply in the CI log: `linux-limited`, enforcement ready.

## CI0886-1: tests/test_s53g_enforce_install.py:201 (EN-6) - unchanged
`stable_interpreter('/usr/bin/python3') == '/usr/bin/python3'` is kept as it is; the product was fixed (STATUS.md).
