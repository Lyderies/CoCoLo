# S52 install journal — decision 925, batch 0.8.83, round 1

Base: `fix/install-journal`, `5fbd9d0a` (0.8.82). No version bump or commit.

Merge bar: no HIGH findings; MED findings on SW-3 / RS-B-B4t-0 and
RS-B-B4t-10 fixed; LOW/new ideas go to follow-up. The takeover journal is
outside this change.

Authority: PLAN-0.4.0-v2.md:233, SW-3 / B4t-0, “No file is ever half-installed”;
DESIGN-0.4.0-B4-takeover.md:191, B4t-10, “A crash at any step leaves a named
state. Running ./setup.sh --update again finishes it with one effect.”
The control-folder S52-PRE-VERIFY.md first bullet and decision 925 adopt this fix.

Implementation: Codex writes `.codex/orchestration/install-pending.json`
atomically, fsyncing its bytes and parent directory before bytecode/source writes.
The marker records target version and desired SHA-256 digests (including local
hooks, configuration and completion manifest), plus obsolete-path tombstones.
It remains until the manifest and old-cache cleanup finish. Plans recognize only
the recorded candidate bytes; wizard step 2 and the umbrella mutating precheck
skip only listed paths already at their intended digest/deletion, and the marker.
Normal Git change reporting remains available for commit/status steps. A corrupt
marker or a different source bundle refuses; foreign edits still refuse, with or
without a pending marker. Interrupted private bytecode staging is cleaned during
resume, including staging from `prepare-bytecode` before package publication has
created a pending marker. Preview permits only private staging for the candidate
digest; cleanup runs in the mutating bytecode writer. Both refusal hints now
recommend restoring installed package bytes.
Handled bytecode failures that removed their staging and attempted no source write
also remove their newly created marker, preserving S13H-U's unchanged no-output
assertion. An earlier crash's marker is retained. Directory creation/removal is
fsynced before completion can clear recovery intent.

Acceptance is green: `test_install_journal`, **7 tests / 49.172 s**. The initial
pre-implementation witness was red for missing durable intent and the wrong hint;
`red-baseline.log` reproduces the revised witnesses on exact original HEAD and
`staging-red.log` captures the separate pre-publication staging failure before its
fix. The safety control without a marker passes on the original implementation.
No baseline test assertion changed. See [assertions.md](assertions.md).

The 42 upgrade/rollback tests pass (129.412 s); the bytecode failure control passes
unchanged (21 tests / 18.086 s). The final Codex group ran 124 tests / 50.889 s,
with only four native-dependent failures that reproduce on original HEAD. Root
and wizard module selections, timings, ten original native failures, and ten
cache-fixture permission errors are documented in [VALIDATION.md](VALIDATION.md)
and [validation.json](validation.json). No runtime count/size limit was introduced;
no lifetime-cap registry entry needs changing. RUNTIME_FILES and PROJECT_FILES are
sorted, the cap guard passes, and the catalogue regenerates twice byte-identically
([catalogue.txt](catalogue.txt)).

No full/affected run: the build brief explicitly requests named modules, one test
process at a time. Native operational-check and socket tests may need the primary's
owner-shell run; no sandbox refusal is bypassed.

Final serial registry proof: **50 tests passed**, `metadata_errors: []`, no budget failures. Worker execution totaled 64.304 s. The selection was `root:test_install_journal`, `root:test_generate_test_metadata`, and `root:test_test_framework`, `parallel_tests.py --jobs 1`. See [registered.json](registered.json) for portable worker outcomes and log tails. Only this final serial registry run is evidence; the two overlapping preliminary attempts were discarded.

Final checks: full-repository ruff and `git diff --check` pass. No baseline assertion was edited, no version bump, commit, live install, push, takeover-journal edit, or other-worktree write. Every launched test session has exited.
