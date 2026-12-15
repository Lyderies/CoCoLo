# Direct installer fresh-home regressions

`tests/test_install.py:FreshHomeInstallerTests` exercises `scripts/install.py`
as a real child of the test runner, using `HOOK_PYTHON -I -B -S -X
pycache_prefix=/dev/null`. The class skips when the existing trusted-interpreter
probe finds no usable Python. No tests or installer children were run while
writing these cases; the primary owns red and green execution.

Each test allocates a canonical temporary base and an empty 0700 home `B`,
sets `HOME=B` and `XDG_STATE_HOME=B/.local/state`, and passes a minimal child
environment with isolated Git configuration and temporary storage. The tests
reuse `make_target` and `inventory`; they deliberately do not use `isolate_home`,
`installed_base`, guard mocks, or owner-state preparation for fresh cases.
Target creation and the R3 fixture commit run in fresh isolated interpreters
using the same minimal environment. They import the existing helpers but run no
tests. This keeps a permanent native-spawn audit hook left by an earlier test
from blocking parent-process fixture Git; no hook is disabled or suppressed.
Fixture preparation leaves the child home empty and the whole state chain
missing. No parent environment patch or in-process guard substitution can make
the installer child pass. Processes start only when the primary later runs the
tests. Each fixture and installer child has a 120-second timeout; no provider,
collector, or runner is launched by the test code.

| Case | Observable contract |
| --- | --- |
| R1 | Apply with the whole state chain missing exits 0 with `ok: true`; `.local`, `state`, and `codex-agents` are real 0700 directories owned by the effective uid; the installer ownership record exists. No runner-sessions directory, admission primary, or witness is created. |
| R2 | Preview with the chain missing exits 0 with `ok: true`, leaves `.local` absent, and preserves target inventory. |
| R3 | After committing the first apply's installed files in the temporary target, a second apply succeeds, preserves the state directory modes and inodes and target inventory, and creates no launch history. The ownership record inode is deliberately not pinned: atomic replacement is permitted. |
| R4 | Both preview and apply refuse a 0755 state root or symlinked `.local`, preserving the home and target trees. |
| R5 | Any existing runner-session record blocks both operations and is retained. The synthetic record does not claim a live process; existing guard behavior treats every entry as blocking. |
| R6 | Corrupt primary history with a valid empty witness refuses mutating apply without repair or history loss. With the state root missing, either a valid empty witness or a corrupt witness also refuses apply, preserves the witness, and leaves the state root absent. Separate preview tests retain the refusal and preservation contract for each fixture. |
| R7 | On Darwin, with isolated XDG configuration, a real runtime probe must resolve the default root inside `B` and select the existing legacy-only root. Preview and apply must succeed; apply must write its ownership record at legacy, preserve unrelated contents, and leave the whole default `.local` chain absent. Preview leaves the ownership record absent. |

Negative cases explicitly create private directory components and 0600 records
inside `B`. Preservation snapshots include directory entries, modes, ownership,
device/inode identities, symlink destinations and exact file bytes; they do not
pin access times changed by reads. R6's two-file case checks both files through
that snapshot. Witness-only R6 fixtures deliberately omit the state root so an
apply cannot mistake missing primary history for a fresh provisional bootstrap.
R7 does not manufacture a legacy ledger or owner authorization; its unrelated
subtree is checked for unchanged bytes, entries and metadata.

Changes to the new assertions and fixtures (old → new):

| Area | Old | New and rationale |
| --- | --- | --- |
| Setup | `make_target` ran in the parent. | It runs in a fresh interpreter with isolated HOME/XDG and Git configuration, avoiding a preceding test's permanent hook without changing that hook. Fresh installer state stays missing. |
| R3 | Repeat apply ran against uncommitted installed files. | Commit those files in the temporary fixture first, as the existing adoption test does; all success, inventory, mode, inode and no-history assertions remain. |
| R6 corrupt primary | Preview and apply shared a loop. | Apply refusal and unchanged home/target evidence are asserted directly; a separate preview test retains the original assertions. |
| R6 witness only | The state directory existed; only its primary file was absent. | The entire state root is absent and must remain absent after refusal. Valid and corrupt witnesses each have independent apply and preview tests, covering the provisional missing-state boundary. |
| R7 | Accepted exit 0 or 2 and checked only legacy existence and default-root absence. | Require exit 0 and `ok: true`, prove actual legacy selection with a real runtime probe while checking the XDG default stays inside `B`, require the legacy ownership record after apply, and preserve unrelated contents. Check absence of `.local`, not just its state leaf. |

Existing tests outside `FreshHomeInstallerTests` and production code are unchanged.

The supplied baseline expectation for R1 on `7df6cef8d` is exit 2 with
`the project repository is unavailable`; this has not been verified here. The
tests assert the required successful result rather than accepting that failure.
R2 independently exposes the missing-chain preview boundary. No expected-failure
decorators or existing assertion changes hide either regression.

The existing `isolate_home` fixture is unchanged. In this checkout the installer
does not define `_prepare_owner_state`; adding a call to that future runtime
helper would make unrelated fixture setup fail before the primary's correction.
These direct children remain independent of any later fixture preparation.

The primary owns execution of both root modules and any package checks. No pass
counts or post-fix success are claimed by this fixture correction. The existing
ownership record selection assertion outside this class remains intact for
conflict A to be resolved by the primary.
