# Terminal source and release builds

`src/` is the tracked tree from local terminal commit `50180c9` (branch
`term/batch-0880`), the Bubble Tea terminal shipped with CoCoLo 0.8.80 and later.
Its Go implementation and test assertions, `go.mod` and `go.sum` are unchanged.
Working notes are omitted; test fixture files remain, and comments citing
unpublished working notes point to the CoCoLo decisions history. There is no
vendored module cache, repository metadata or built executable in this import.

The source now lives in `Lyderies/CoCoLo`, at `packages/terminal/src`.
`catalogue.json` uses `Lyderies/CoCoLo//packages/terminal/src` to identify that
repository and subdirectory. Its `source_commit` is a full **main repository**
commit, not the historical standalone terminal commit.

The initial catalogue remains pending with null digests. Its `source_commit` and
`source_repository` are placeholders until the S50a release build. Its bootstrap commit is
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

The retained `src/testdata/engine-fixture.jsonl` replaces 22 machine temporary-directory
prefixes with `/tmp/cocolo-fixture`, satisfying the identifier guard without
changing test assertions. Under `src/docs/`, only the files opened by Go tests
remain: the five S33b screen snapshots, the S33f round-two core contract, the
S36g reply fixture and its nine screen snapshots.

`source-origin.json` records the full origin commit and SHA256 of every retained
file, the fixture's original/imported hashes, original hashes for comment-only
citation edits, and a list of dropped working notes with their reason. A test
requires exact equality between the retained tree and the manifest, verifies all
imported hashes, and checks that only the required docs fixtures remain.
Ruff's single per-file F401 exception preserves an unused historical `shutil`
import in `src/testdata/prepare_engine_project.py` without altering that helper.
