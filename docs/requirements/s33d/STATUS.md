# S33d package round 2 — uncommitted
Authority: full 040-s33d-build/RESULT-review.md and round 2 brief; TERM-1 text in
s33d.json restored verbatim from PLAN-0.4.0-terminal.md section 2.

Requirements preceded tests and implementation. Sub-IDs: TERM-39.MED-1 (trusted
catalogue), TERM-39.MED-2 (same checked executable and release-folder checks),
SW-12.MED-3 (immutable workflow), TERM-1.MED-4 (streaming/non-TTY). RED-round2.log
records the original swapped-binary/recomputed-catalogue acceptance, missing folder
checks, floating workflow pins and missing stream. RED-envelope.log fixes the actual
core events.event envelope. RED-installer-reader.log precedes moving catalogue reads
inside the public installer. No original assertions changed; see assertions.md.

Entry and installer read only packages/terminal/catalogue.json relative to their
reviewed installed tree. No catalogue path flag. --release-dir selects bytes only.
Source repository, full commit and exact Go version must match constants in the
reviewed installer, analogous to packaging.py's code-pinned previous release trust.
Both a swapped binary with a recomputed release-directory catalogue and altered
source metadata are refused. A positive trusted install is followed by that attack
in test_installer_uses_reviewed_catalogue_after_release_catalogue_is_recomputed.

The release folder is opened O_DIRECTORY|O_NOFOLLOW, fstat checks uid and mode 022,
and its binary is opened once relative to that descriptor with O_NOFOLLOW. The
checked bytes are copied into a private user-owned 0700 directory; the copy is
hashed through its descriptor, and only that protected copy is exec'd (portable
macOS fallback). Tests swap both the source pathname and parent directory, trapping
exec so no real executable runs. Install fsyncs its directory after atomic replace.
A successful exec leaves the private temporary copy behind; a later cleanup can
remove stale cocolo-terminal-* directories in the user's temporary directory.

Plain/no-TTY reads the local core API with stdlib JSON-RPC, private socket and peer
uid checks, initialization/token and events.subscribe. It flushes one sanitized
line per ordered event until interrupted, dropping duplicate sequence numbers.
No Go, binary, catalogue or provider CLI is needed. Isolated -I -B -S fake-core
entry test with PATH pointing to an empty directory proves two streamed lines,
continued process lifetime, and clean SIGINT exit. No socket is opened by tests.

Workflow uses full SHAs for every action, exact Go 1.27.4, cache:false,
GOTOOLCHAIN=local, GOFLAGS=-mod=readonly, go mod verify, CGO_ENABLED=0,
-trimpath/-buildvcs=false and a second -a build compared with cmp. Source comes
only from reviewed package pins, with no free-form repository/commit dispatch
inputs. It produces candidate artifacts; generated catalogues never confer trust.
No network/CI/push/install/signing/provider or native terminal tool was used.

RELEASE HANDOFF STILL REQUIRED: the terminal git repo has no configured remote.
SOURCE_REPOSITORY is explicitly UNCONFIGURED; workflow refuses it. The checked-in
catalogue file has all four target names with null (unapproved) digests, so entry
and installer refuse every binary. Do not fabricate digests for uncommitted source.
After committing/reviewing the terminal changes, the owner must set its repository
and final full commit, build/sign/notarize as needed, independently verify the
candidate digests, and commit the final catalogue beside the matching package pins.
This implements the trust boundary but is not a usable published terminal release.
Cryptographic provenance attestation and native macOS signing remain release-owner
steps; candidate metadata and repeat-build checks are not signed attestations.

Verification: GREEN-round2.log: 17 tests, 0.124 s. Final named runner/metadata,
two identical regenerations, ruff and workflow dry-parse evidence are beside this
file. All tests fake execution/native tools. No existing assertions changed.

Final verification: named runner 21 tests in 6.8 s, metadata_errors: [], failed_units: [].
Full repository ruff passes; two registry generations byte-identical (SHA-256 in
GENERATE-round2.log). YAML and 3 bash blocks parsed without execution.

## Raw evidence removed (decision 1017)

14 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): ASSERTION-AUDIT.log, GENERATE-round2.log, GREEN-round2.log, GREEN.log, INTERMEDIATE-round2.log, RED-digest-mutation.log, RED-envelope.log, RED-installer-reader.log, RED-round2.log, RED.log, RUFF-round2.log, RUNNER-round2.log, RUNNER.log, WORKFLOW-round2.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
