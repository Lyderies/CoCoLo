# Legacy movement runtime HOME

The supplied 119-test result had one error and one failure after the earlier
fixture ordering correction. The running-collector movement case reached
`protected_helper` with the short migration HOME, while the pinned fixture's
account location still named a different disposable home. The older-ledger
movement case reported `collector_not_started_after_registration`.

The two cases now prepare their real runtime copy with the existing
`ServiceLaunchTests.protected` fixture and `install_package`, using the original
short migration home as that fixture's account home. Its existing `located`
context supplies the account-location seam; `host_paths.account_home` and the
helper pin's runtime root select that same disposable account and genuine copy.
The existing `pin_helper_processes` infrastructure carries that home and bound
project into isolated helper launches. The production selector, full copy
verification, manifests, digests and runtime pins remain in use.

This preparation does not call `pin_helpers` again in the parent: that helper
also initializes the default state, which would populate the migration
destination before the move. The original short `self.base/h` paths, legacy
source, absent destination, generated public fixture material, ledger records,
admission and history behavior are retained. No check, assertion or expected
outcome is changed.

An unresolved limitation remains in the existing helper infrastructure:
`_run_helper_process` calls `pin_helper_processes` with this account's authority,
and its `pin_helpers` calls `LearningState(default_state_root())`. A pre-move
collector launch can therefore populate the destination in the child even
though the parent preparation leaves it absent. If that launch succeeds, the
subsequent move's existing `BOTH_STATES` refusal can remain visible. No cleanup,
alternate state root or selector override is added to conceal it. Resolving that
shared helper behavior is outside the two assigned files and this HOME-only
correction. The original health and movement assertions remain intact.

No independent production contradiction or passing result is established by
this source-only review. In particular, `learning-serve` is outside
`PRIMARY_HOST_COMMANDS`, so `_require_own_roots` does not itself establish a
non-default-state refusal for this launch. Any production admission, history or
parallel-root refusal encountered by the primary remains subject to the
original checks. The supplied older-ledger failure has not been reproduced or
proven fixed by this builder.

Validation was source and diff inspection only. No tests, lint, registry work,
fixture execution, installs, key generation, live services, activation, staging,
commits or agents were run. Only the two assigned files were edited; production,
owner state, credentials and other checkouts were untouched. The primary owns
tests, lint, registry updates and commit.
