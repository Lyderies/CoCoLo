# Terminal source and release builds

`src/` is the tracked tree from local terminal commit `50180c9` (branch
`term/batch-0880`), the Bubble Tea terminal shipped with CoCoLo 0.8.80 and later.
Its Go files, `go.mod` and `go.sum` are imported without changes. There is no
vendored module cache, repository metadata or built executable in this import.

The source now lives in `Lyderies/CoCoLo`, at `packages/terminal/src`.
`catalogue.json` uses `Lyderies/CoCoLo//packages/terminal/src` to identify that
repository and subdirectory. Its `source_commit` is a full **main repository**
commit, not the historical standalone terminal commit.

The initial catalogue remains pending with null digests. Its bootstrap commit is
`601207c0e0ee1e3e07caca9b166a38ced90e8f07`; commit the imported source before the
S50a release build replaces that value with the repository's then-current HEAD.
The script refuses uncommitted terminal source.

With Go **1.27.4** installed, run from the repository root:

```sh
python3 -I -B -S scripts/build_terminal_release.py /tmp/cocolo-terminal-release --repeat
```

This builds darwin/linux × amd64/arm64 using read-only pinned modules,
`CGO_ENABLED=0`, `-trimpath`, `-buildvcs=false`, and fixed `-s -w -buildid=`
linker flags. It fixes the architecture baselines and disables workspace files,
Go environment configuration, experiments and automatic toolchain switching.
`--repeat` forces a second build of every target and requires identical bytes.
It writes the four executables, `SHA256SUMS` and `catalogue.candidate.json` to the
output directory, then updates the package catalogue and the launcher's reviewed
`SOURCE_COMMIT` pin together. The status stays pending owner review. Review and
commit those two files before constructing downloads; no installation, commit,
signing or publication is performed by this script.

Add `--candidate` to leave package files untouched, as both CI workflows do.
`ci.yml` has an optional `terminal-build` job; `terminal-release.yml` also allows
manual candidate builds. Each artifact includes all four binaries, SHA256SUMS
and a candidate catalogue. The download layout still ships only the catalogue
and a binary whose digest it authorizes, rather than this source tree.

The only import changes replace 25 machine temporary-directory prefixes with
`/tmp/cocolo-fixture`, satisfying the identifier guard without changing source
or test assertions. The affected files are:

- `src/testdata/engine-fixture.jsonl` (22 prefixes)
- `src/docs/s33a-r4/RED-3.log` (1 prefix)
- `src/docs/s33a-r4/RED-base-repro.log` (1 prefix)
- `src/docs/s33a-r4/RED-base.log` (1 prefix)

`source-origin.json` records the full origin commit and SHA256 of every original
file, plus the imported SHA256 for these four exceptions. A test verifies the
complete file manifest, all imported hashes, and byte-identical Go/module files.
Ruff's single per-file F401 exception preserves an unused historical `shutil`
import in `src/testdata/prepare_engine_project.py` without altering that helper.
