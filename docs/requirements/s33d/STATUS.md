# S33d package — requirements first
TERM-1: stdlib --plain entry without Go. TERM-39/SW-12: static macOS/Linux binaries from exact source revision and pinned Go modules; release catalogue digests checked before installing or running. Refuse absent/mismatched digests before any destination mutation. Local-only workflow validation; CI/signing are owner steps.

Implemented (uncommitted): scripts/cocolo-terminal.py is the Python stdlib entry; --plain gives an
installation snapshot before touching any catalogue/binary; normal entry checks the release
catalogue before exec. --install-binary exposes the setup_wizard.terminal_release installer,
which validates target, source pin and SHA-256, refuses symlinks/nonregular source files, copies
exactly the checked bytes and atomically replaces a 0755 destination. No Go command is used by users.

Release workflow: .github/workflows/terminal-release.yml is manual, read-only and artifact-only.
It validates a full source commit, checks out that exact reviewed terminal source, uses Go 1.27.4,
verifies pinned modules, and builds all four darwin/linux x arm64/amd64 targets with CGO_ENABLED=0,
-mod=readonly and -trimpath. A deterministic catalogue records all four binary digests and source pin.
YAML parsed locally with Ruby/Psych; all three run blocks pass bash -n without execution. No workflow was pushed or run. Local cross-build succeeded for all four targets in 8.95 s (terminal
repo docs/s33d/BUILD.json); file identifies Linux binaries as statically linked and macOS as Mach-O.
The scratch catalogue used the base revision solely to exercise formatting; it is not a release
catalogue and must not be published for the modified tree.

Evidence: 4 new offline tests pass (GREEN.log, 0.081 s). The digest-omission mutation is red at
"ValueError not raised". Named runner including root:test_generate_test_metadata passes with
metadata_errors: []; module registered in layers/stages/timings; TERM-1/39 and SW-12 registered.
Registry regenerated twice, byte-identical (cmp exit 0). Full ruff check passes. Runner timings in
TEST-RESULTS.json and RUNNER.log (6.68 s workers elapsed). No full Python suite run. Existing assertions: none.

Owner/primary steps: review and commit both trees; native Go socket rerun and macOS window smoke
check. Dispatch terminal-release with the actual committed terminal repository/full SHA; check
artifact Go build metadata. If macOS signing/notarization is required, sign before the final
catalogue is generated (signing changes bytes), regenerate all four digests, then publish binaries
and catalogue together through the trusted release channel. No signing keys, CI, downloads or
publishing were used in this unit. Ordinary filesystem users must trust the release catalogue
source; SHA-256 establishes byte identity, not publisher identity.
