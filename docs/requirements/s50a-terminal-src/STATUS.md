# S50a — owner 955; SW-12 / TERM-39

Builder work complete in `feat/terminal-src`, based on `601207c0` (0.8.83).
No commit, push, installation, signing, publication or real release digest update.

Merge bar: no HIGH findings; MED findings on SW-12 / TERM-39 fixed; required
named checks green, immutable CI actions, identifier scan and Ruff clean.
LOW findings and scope additions belong in follow-up work.

## Implemented

- Imported all 411 tracked files from standalone terminal commit
  `50180c91a93ea7ba27a9079aa28d426633a993a2` into `packages/terminal/src/`.
  All Go/module bytes are exact. Four fixture/log files have 25 identifier-only
  temporary-path redactions; README and source-origin.json record each exception
  and both original/imported hashes. No Go test assertion was edited.
- Catalogue and launcher identity now name `Lyderies/CoCoLo//packages/terminal/src`.
  Bootstrap repository commit is `601207c0e0ee1e3e07caca9b166a38ced90e8f07`;
  catalogue status is pending and all four binary digests remain null.
- `scripts/build_terminal_release.py`: pinned Go 1.27.4, verified read-only
  modules, CGO disabled, fixed architecture baselines, workspace/config/experiments
  disabled, trimpath, buildvcs=false, fixed ldflags. Builds four targets, optionally
  compares forced rebuilds, writes SHA256SUMS and a candidate catalogue. Local
  release mode updates the reviewed catalogue and launcher source pin together;
  candidate mode leaves both untouched. Refuses uncommitted terminal source.
- Optional `terminal-build` CI job, outside the required test gate, uploads
  four binaries/checksums/candidate catalogue. Manual terminal-release workflow
  now uses the same in-repository builder instead of another repository checkout.
- Registered the new named test module in layers/stages/timings and requirements.
  Preserved the imported Python helper using one narrow Ruff F401 exception.

## Verification

SW-12 / TERM-39 red -> green: new tests initially failed for missing import,
script and CI job; all 9 now pass. Deterministic fake-Go builds cover all four
outputs twice, wrong toolchain/non-reproducibility refusal, unchanged candidate
pins, isolated CLI import, source provenance, catalogue parsing, absent-catalogue
binary refusal and identifier cleanliness.

Named Python modules, one worker at a time (`COCOLO_SKIP_REAL_PODMAN=1`):

- `root:test_s50a_terminal_source`
- `root:test_s33d_terminal_release`
- `root:test_download_layout`
- `root:test_ci_stages`
- `root:test_generate_test_metadata`
- `root:test_test_framework`
- `codex:tests.test_s14g_hold_queries`
- `codex:tests.test_lifetime_cap_guard`

Seven audit modules passed in 16.67 s. Final new-module + metadata-module pass
also has `metadata_errors: []`; timings are in verification.json. Metadata was
regenerated twice with byte-identical output. All original assertions unchanged.
Ruff clean; full identifier scan clean with 6 private denylist terms loaded.
Real installed Go 1.27.4 compiled the native binary (4.55 s) and passed named test
`TestEngineFixtureFromTheRealEngineParsesAndAnswersOnce` (7.81 s including build).
Temporary Go outputs/caches removed; all launched processes completed.

Only named modules were run, per this brief. No affected/full/heavy run was
started. Process inventory via `ps` was refused by the sandbox; no retry or
workaround was attempted. The primary owns any broader native load/process audit.

## Primary remaining work

Review the four documented identifier-only redactions and commit the source
import. Then run the S50a real release from that committed repository snapshot:

```sh
python3 -I -B -S scripts/build_terminal_release.py /tmp/cocolo-terminal-release --repeat
```

Review the four binaries and SHA256SUMS, then commit the generated catalogue
and launcher SOURCE_COMMIT pin together. The source_commit identifies the
committed source snapshot preceding that digest/pin update. Construct downloads
only after that review; this builder deliberately leaves the catalogue pending.
