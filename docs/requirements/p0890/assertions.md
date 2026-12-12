# Package 0.8.90: version bump changes (old -> new)

0.8.89 is installed, so the runtime change of S46r and usage-last10 ships as a new version, and the 0.8.89 record
stays as published (memory rule "new version after install"; the same pattern as the 0.8.89 bump in 1ace0d015). No
assertion is removed. The floor moves to 0.8.90, and the last released version (0.8.89) joins the refused-older lists.

| Test | Old | New |
|---|---|---|
| packages/codex-agents/tests/test_upd0888_older_install_bytecode.py VersionBumpTests | VERSION `'0.8.89'` | `'0.8.90'` (the published 0.8.87 check and the digest check are unchanged) |
| packages/codex-agents/tests/test_s47d_claude.py VersionRecordTests | VERSION `'0.8.89'`; `releases['0.8.89']` is this build; newest record `'0.8.89'` | VERSION `'0.8.90'`; `releases['0.8.89']` equals the published S47d digest `PUBLISHED_0889` (1d745d6d); `releases['0.8.90']` is this build and differs from both published digests; newest record `'0.8.90'` |
| packages/codex-agents/tests/test_b4t_takeover_store.py (renamed `..._0888_and_0889`) | floor `'0.8.89'`; refused older builds 0.8.68..0.8.88 | floor `'0.8.90'`; refused older builds 0.8.68..0.8.89 |
| packages/codex-agents/tests/test_b4t_native_p69.py | floor `'0.8.89'` (check and `check_floor`) | `'0.8.90'` |
| packages/claude-agents/tests/test_previous_release_catalogue.py (two asserts) | 49 released bundles | 50 (0.8.89 recorded; its bundle is the same eb34209d) |

Release records:
- runtime-releases.json gains `"0.8.90": "4e955290..."`, the COLLECTOR_RUNTIME_DIGEST of this merged tree. 0.8.89 is
  unchanged.
- previous-releases.json gains release 0.8.89, source 2555b3d0. Its bundle was compiled from a clean 2555b3d08 checkout:
  bundle_sha256 eb34209d, files byte-identical to the 0.8.88 record.
- packaging.py PINNED_RELEASE_DIGESTS: the comment notes 0.8.89. The digest set is unchanged, because the digest is the same.
- The test_upd0888_handover_stop journal fixture keeps its synthetic versions (it is not a version pin).
