# S52 install journal — review 0883, fix round 1

Fix base: `fix/install-journal`, `6ccc826c`. Work stays in this checkout;
no version bump, commit, install, push or running owner service.

All five section-A findings are implemented:

- HIGH: attest's sorted `PROJECT_FILES` now includes `install-pending.json`.
- MED forged marker: the completion-manifest digest is recomputed from the
  actual bundle and freshly bound bytecode; project configuration never receives
  an uncommitted-change exemption. Null entries must name predecessor-owned
  obsolete paths. After manifest publication, the committed predecessor manifest
  supplies that ownership proof. A forged uncommitted manifest cannot claim an
  owner's committed edit, and the edit's bytes are retained.
- MED text: `codex_install_pending` is emitted by native and umbrella CLIs,
  carried through the wizard's Git effect, and checked against both installer
  vocabularies plus the wizard's recognized refusals. The wizard names the
  unfinished version and original Python rather than blaming Git. Hooks and
  compiled manifests bind the Python, so a different trusted Python requires the
  explicit recovery in [troubleshooting](../../troubleshooting.md#interrupted-package-update).
  That recovery also covers a missing download or Python and retains account
  takeover authority. The refusal and recovery instructions are tested.
- LOW hint: both hints say to commit your own files and restore installed
  package files, preserving the remedy for new project files under `.claude`.
- LOW coverage: process-death cuts now include obsolete source unlink, stale
  bytecode unlink and stale bytecode rmdir. They exposed a recovery defect after
  publication changed the runtime digest. The marker now retains a checked,
  cache-only cleanup inventory until all obsolete artifacts/directories are
  removed. Foreign cache edits and source paths in that inventory still refuse.
  The scenario reads the real takeover journal at J12 and J13 and completes both
  journals; only the registry read and final service-effects port are injected.

Red evidence: [HIGH](r1-high-red.log), [MEDs and hint](r1-medium-low-red.log),
[CLI codes](r1-code-red.log), [missing crash hooks](r1-cleanup-red.log),
[runtime cleanup refusal](r1-cleanup-runtime-red.log).
The three deletion cuts are [green](r1-cleanup-green.log), 1 test / 24.826 s.
The requested combined run completed **278 tests / 328.586 s**, with **9 failures
and 9 errors** in sandbox-dependent attest/commit checks; all 16 install-journal
tests and the HIGH's existing equality test passed. See [required run](r1-required.log).
All 18 root failures/errors reproduce on the exact original-head product files
([control](r1-original-head-controls.log), 18 tests / 243.632 s). Native installer,
bytecode, backup and refusal consumers ran 68 tests / 47.369 s; their five
remaining failures also reproduce unchanged ([control](r1-consumer-controls.log),
5 tests / 8.513 s). They require a native rerun or pre-existing fixture repair;
they are outside these five findings.

Final serial registry proof: **59 tests passed**, `metadata_errors: []`, no failed
workers; 90.314 worker seconds (`--jobs 1`). The install-journal module accounts
for 80.897 s across two fragments; generation and framework checks take 8.010 s
and 1.407 s. Its 60 s local scenario budget is exceeded and reported only;
no budget policy/debt was changed. The [portable record](r1-registered-summary.json)
retains worker outcomes and the identical baseline failure names/types.

The catalogue regenerates twice byte-identically ([SHA-256 proof](r1-catalogue.log)).
The [affected-selection preflight](r1-affected-preflight.json) requests all 639
eligible modules: the shared map has unrecorded Python files, including engine.py
and build_download_layout.py. No full-suite fallback was run, per the build rules
and this brief's named-module scope. [Validation details](r1-validation.md)
record commands, module selections and native limitations. Every launched test
and child has returned; nothing is left running.

No baseline assertion changed or was removed (old → new: none); see
[assertions.md](assertions.md). The source-only RUNTIME_FILES and PROJECT_FILES
declarations remain [sorted and duplicate-free](r1-sorted-files.json). Full
repository ruff is [clean](r1-ruff.log).

## Initial implementation record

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

## Raw evidence removed (decision 1017)

30 raw evidence file(s) were kept in this folder (2026-12-04): bytecode-green.log, codex-final.log, codex-green.log, codex-native-baseline.log, green.log, native-baseline.log, r1-catalogue.log, r1-cleanup-green.log, r1-cleanup-red.log, r1-cleanup-runtime-red.log, r1-code-red.log, r1-consumer-controls.log, r1-consumers.log, r1-focused-initial.log, r1-high-red.log, r1-journal-pre-cleanup.log, r1-medium-low-red.log, r1-original-head-controls.log, r1-registered.log, r1-required.log, r1-ruff.log, red-baseline.log, red.log, registered.log, root-green.log, ruff.log, staging-red.log, umbrella-upgrade-green.log, wizard-consumers.log, wizard-effects.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
