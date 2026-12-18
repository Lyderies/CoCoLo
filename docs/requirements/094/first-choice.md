# Ordinary fresh setup choice

Ordinary interactive `Wizard.run_main` now classifies private state before its
first guarded request. Only an absent default root with no legacy root or
surviving Git admission history receives the early Set up / Configure / Quit
choice. The read-only classification walks existing components with directory
descriptors and no-follow opens. Unsafe parents, links, unreadable paths,
non-directory parents, a non-private default root and competing roots refuse.
Classification does not initialize state or run a guarded project operation.

The screen discloses that installation intent also prepares private directories,
empty directories may remain after later refusal, and preparation creates no
learning records. Set up supplies that intent directly. Configure supplies no
intent until the separate Install now choice. Quit, cancellation and Skip the
install stop before preparation; Skip does not try guarded checks on missing
state. There is no separate folder-consent question.

After explicit intent, a wizard-private trusted function checks loaded code
origins, loads from source, rechecks freshness and invokes the existing installer
`_prepare_owner_state` helper once. No owner-tool command, admission exception,
project registration or activation was added. That existing helper retains its
history, ownership and private-parent checks and creates only the empty default
directory chain. Normal installation still runs its own preparation preflight;
with existing state it does not repeat directory creation. It retains all target,
session, admission, installation and upgrade checks.

The entry intent survives the initial project-attempt reset only. Set up keeps
its ordinary straight flow; Configure keeps the step-by-step flow. The later
Install step shows its ordinary summary, opens the full file plan when there
are changes, and offers Continue / Quit instead of requesting Install consent
again. Consent is consumed before that review. An installed project, a rejected
candidate, choosing another path, an install retry or a later project attempt
uses the normal existing menus and Install consent. Preparation is never called
from startup/import, status, preview or verify.

## Remaining routes

- Existing private state receives no early setup choice or preparation. Its
  ordinary project menus and checks remain in place.
- Legacy-only state retains the earlier signer review and approved move before
  guarded effects, retained-copy reporting and separate ledger-upgrade consent.
  Competing default and legacy roots refuse rather than selecting one.
- Direct `run_steps`, preselected straight mode, answers-file, update and engine
  flows do not opt into ordinary fresh entry. Their existing preparation and
  preview-consent behavior is unchanged; this correction does not establish that
  they can traverse fresh-state guarded checks.
- Direct and engine reviewed-install adapters still require existing private
  state before inspection. They have no early owner-choice contract and remain
  closed for fresh/legacy/unknown state.
- Declining early installation exits without a read-only fresh wizard route.
  Preview, verify and status helpers remain read only and may refuse when their
  existing guards require private state.

## Handoff and evidence limits

Only the five assigned files were edited. No tests, lint, registry changes,
staging, commits, installs, activation or agents were run. No owner state,
services, credentials or other checkout were changed. Primary owns execution of
the 16 FreshEntryTests, preservation of the 14 EarlyOwnerStateTests, broader
regressions, lint, registry and commit. Source inspection is not a passing test
result; the entry-boundary fixtures do not establish a complete live installation,
real Git admission, service activation or migration recovery.

## Validation checkpoint

Twelve of 16 first-entry tests failed at the first guarded check before this
change. After moving the choice, two comparisons found a required bytecode
safety marker in a matching account home. Preserve the complete-tree comparison
for a separate temporary HOME, including a separate unchanged-tree check on
that folder. Two new cases use the matching account home, require the exact
project-specific marker and its contents and modes, and check the remaining
files, state and project. No production bytecode behavior changed.

The first-entry and early migration selection passed all 32 cases. The two
mandatory guard modules passed 21 tests. The wider wizard selection ran 391
tests with 27 failures and two errors. Several drivers still expect the old
check before the choice. No broader compatibility or activation claim.
