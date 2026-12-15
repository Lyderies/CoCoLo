# Real early legacy display regression (094)

`LegacyDisplayTests` in `tests/test_setup_wizard_steps.py` adds eight macOS-only
regression cases. They retain the actual platform and production path resolvers,
`effects.legacy_report`, `attest.legacy_state_report`, key description and
fingerprint implementations. The three ordinary entry cases call
`Wizard.run_steps`: approve, decline and cancel the early move question. They
require the exact old and current fingerprints and the mismatch warning to be
rendered at that question, before any move request or first guarded step.

## Isolation and public input

Each case creates a disposable, canonical macOS temporary directory containing
a home and an unregistered project. HOME and XDG state, config, cache and data
homes point inside it, with the inherited environment cleared. Both account
database lookup functions return a constructed public fixture account without
consulting the real account database. The attest account-home override also
points there. Assertions establish the account home, legacy root and default
root before reporting. Source imports run with bytecode writes disabled; no
entry-point activation is invoked.

The only key files are public serialization fixtures. The old signer uses the
existing `ssh-ed25519` encoding of `b'x' * 32` from
`scripts/cocolo_conformance_reference.py`. The mismatch uses the existing
`bytes(range(32))` public encoding from
`packages/codex-agents/tests/test_owner_key_contracts.py`. Neither has a private
half in this fixture. No generation, signing, enrollment, Git, account request,
installation, collector or service is needed. The fixed expected displays are:

| Public fixture | Exact expected display |
| --- | --- |
| `b'x' * 32` | `ssh-ed25519 SHA256:lA19YOwnA8sKEBzmWH//YfBfLIamgNX1CzTbbjRJ13M` |
| `bytes(range(32))` | `ssh-ed25519 SHA256:ZkAslGjFiUHdGf/WUL8rQvkib4PTvQatUV0OUQSncCA` |

These expectations were calculated from SHA-256 of the SSH length-prefixed
public wire blobs, base64 encoded without padding, without executing any report
or test. Tests compare production output to the fixed literals. They also
require the exact SHA-256 of the signer file and Boolean match/mismatch values.

A no-follow snapshot of the entire fixture is registered after deliberate
input preparation and checked even when an assertion fails. It covers home,
legacy records, absent default state and project: names, empty directories,
device/inode identity, modes, owners, link counts, size, modification/change
timestamps, symlink targets and regular-file bytes. Access time is excluded
because reading may update it. No report or wizard action may change either
directory or create the default root.

## Real guard and reproduction mechanism

Before loading attest or calling a report, the class installs the unmodified
`test_worker.Guard` with component restrictions. Its sticky audit hook forbids
all process and socket launches, including direct unittest invocation outside
the normal worker. There is no guard patch, exception, violation clearing or
layer change. The hook deliberately remains installed; the primary should run
this class in its disposable guarded worker. Its restrictions are also already
required by the file's normal unit worker.

A forwarding observer records calls to the real `attest.ssh` and then invokes
it unchanged. It supplies no subprocess reply or fingerprint and does not mock
`subprocess.run` or `Popen`. The explicit no-spawn case begins with that real
guard installed, calls the real report, and requires no helper requests or new
guard violations. Any attempted launch is blocked before a child runs. Under
the normal worker, its earlier audit hook may raise before this class's hook
records a violation; the worker retains that violation and the forwarding
observer independently retains the helper-request event. The
ordinary entry cases also require no report process request and assert that
`step_checks` was never reached. Their report observer forwards to production.
The approved case stops at a checked `owner_tool` boundary immediately after
consent, before any move implementation; decline and cancellation never reach
that boundary. No migration is executed.

Source inspection identifies the current failure path:

1. `run_steps` calls `settle_legacy_state` before `step_checks`.
2. `review_legacy_state` calls the real `effects.legacy_report` before asking.
3. A valid public key reaches `_shown_key`, `describe_key`, `fingerprint`, then
   `ssh`, which requests `/usr/bin/ssh-keygen -l -f -` through `subprocess.run`.
4. The audit guard rejects `subprocess.Popen` with `RuntimeError`. `_shown_key`
   catches only `AttestError`; `effects.legacy_report` catches the runtime error
   and returns `None`. The wizard refuses before consent.

Thus the valid match/mismatch and three consent regressions are expected to
fail on the current product under the guard. The explicit no-spawn assertion
should expose the attempted launch directly. These tests have no expected-
failure or skip annotation for that defect and do not accept `None` as success.
The only skip is for non-macOS hosts, where the real legacy resolver is absent.

Two malformed-input cases distinguish an escape-bearing invalid type, which
should yield absent key displays without any process request, from an invalid
blob with a syntactically valid `ssh-ed25519` type. Both require safe absent
fingerprints, an unchanged signer digest and no launch. Source inspection
predicts the latter currently reaches the same forbidden fingerprint process;
it is not treated as a successful malformed-input result. Malformed bytes must
not become terminal output.

## Handoff and remaining unknowns

Only the named test file and this document were changed. Existing tests and
assertions and all product code are unchanged. No tests, lint, registry checks,
staging, commits, installs or activation were run by this builder. The mechanism
above is a source finding, not an executed reproduction or passing result.
Primary owns execution, test registration, lint and commit, including checking
the recorded audit violation and all preservation cleanups on macOS.

Exact production fingerprints, comparison results, actual rendered consent
and malformed-input behavior remain unverified until those cases run; the
current guarded source is expected to prevent reaching valid-key display.
This scope does not establish an unguarded SSH subprocess result, live owner
data behavior, exhaustive hostile filesystem handling, real Git/session
admission, move/upgrade correctness, database backup, crash recovery or a
complete installation. No guard or product fix is included.
