# Legacy movement fixture ordering

The supplied combined 119-test result reported 11 errors in
`LegacyStateMoveTests.old_state` at `generate_test_owner_key`, before the test
assertions. This builder did not reproduce that run and claims no passing result.

`LegacyStateMoveTests.setUp` now generates the disposable owner key and the
separate oversized-signer test key after `pin_helper_processes` has selected the
real pinned fixture's prepared synthetic home, and before this class patches
HOME and XDG_STATE_HOME to the migration home. The existing
`generate_test_owner_key` still invokes real `ssh-keygen`; its files remain at
the original disposable paths under `self.base`, outside the migration home.
Only the generated public strings are retained for their original uses:
`old_state` installs the owner public key, and the oversized-signer case builds
its original malformed signer content from the separate public key.

The migration destination and its hidden parent chain are not prepared by this
change. The original generated public fixture is preserved; no fixed key bytes,
replacement key generator, competing state root or alternate authority is
introduced. The real pinned fixture, production authority selection,
no-parallel-root contract, process guards and hooks remain in force. Existing
migration, collector, client and service operations are unchanged, as are every
assertion and expected successful or refused outcome. This ordering correction
does not establish that later migration, admission or service operations pass.

Only this document and `packages/codex-agents/tests/test_state_location.py` are
changed. Builder validation was source and diff inspection only. No module or
fixture was executed; no tests, lint, registry work, installs, activation,
staging, commits, agents, services or key generation were run. No real account
data, owner state, credentials or other checkout was changed. The primary owns
tests, lint, registry updates, commit and acceptance.
