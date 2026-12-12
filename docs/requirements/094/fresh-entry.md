# Ordinary first-install entry regression tests

`FreshEntryTests` in `tests/test_setup_wizard_steps.py` specifies the ordinary
interactive first-install route. It calls the real `Wizard.run_main` entry with
no update, answers-file, engine, or preselected straight-mode flag. The home has
neither legacy records nor default state. The candidate directory is empty and
is never made into a Git project.

The existing explicit **Set up** action must be offered before the first guarded
project/provider request. Its screen discloses private-folder preparation, that
empty folders can remain after a later refusal, and that preparation creates no
learning records. Choosing that action supplies installation intent: prepare the
private default directory once, without another folder question. At the first
guarded request, the real state readers must see empty, owner-owned 0700
directories. The later real Install step must reach its apply request without
asking for Install consent again or preparing the folder again. The observer
stops before that apply request executes.

Configure is not installation intent. Its positive case requires a separate
explicit Install choice before preparation and the first guarded request. Quit,
cancellation at entry or Install, and declining Install preserve the temporary
home and candidate, including directory identities, permissions, timestamps,
symlinks and file contents. Unexpected menus fail, including an additional
folder-consent question. The existing-home control preserves its state at the
first request and does not require changing the existing entry/menu order.
Symlinked, non-directory and publicly writable private parents, and a symlinked
state root, must refuse without initializing or reaching a guarded request;
symlink destinations are separately inventoried.

The preview, verify and status cases enter Configure and decline Install,
stop on refusal or at the first guarded request, then exercise the corresponding
real wizard helpers with only their external operation replies supplied. Their
observer uses real `OwnerState(create=False)` and checks that no private state was initialized.
These are bounded read-only helper checks, not complete menu-to-verification or
collector-service runs. The later Install check similarly resumes the real
Install step with an empty preview UI plan after the entry boundary; it does not
simulate the intervening project/provider work.

## Isolation and unchanged coverage

Each test has its own temporary home, candidate and scratch directory. Both HOME
and the account-database probe point to that home; XDG overrides and inherited
credentials are absent. State location, legacy reporting, private-directory
preparation and installer state readers remain real. The directory-writer spy
wraps the production helper and checks its call count; it never supplies a fake
successful preparation. Only UI, OS/account/Git executable probes and operations
at or beyond the first guarded boundary are substituted. No guarded source
callable is executed, and unexpected subprocess creation fails immediately.

Existing assertions and product code are unchanged. `EarlyOwnerStateTests`
continues to cover the earlier legacy move, its signer review, retained copy,
refusal behavior and separate ledger-upgrade consent. Fresh-entry consent must
not replace those choices. This addition does not reimplement or claim coverage
of migration locks, backup/recovery, collector activation or real Git admission.

## Expected failures and handoff

Source inspection shows that today's `run_steps` settles legacy state and then
enters `step_checks` before offering Set up in `step_project`. Consequently the
fresh consent-order cases are expected to fail at the first guarded request because no
entry action was offered. Cancellation/refusal cases should fail there too,
rather than accidentally passing because the fixture cancelled an unrelated
menu. After entry ordering is fixed, the later Install case should still expose
any redundant Install question or repeat preparation. The existing-home control
is intended to remain passing. Unsafe-parent controls may already pass through
the real legacy-report refusal; the symlinked-root case also requires refusal
before a guarded request. These expectations have not been executed.

Only the assigned test file and this document were edited. No tests, lint,
registry updates, staging, commits, installation, activation, agents or external
processes were run for validation. No owner state, credentials, services or other
checkout were touched. Primary owns test execution, lint, registry and commit;
source review alone is not passing evidence.
