# 0.8.94 release bookkeeping (D126)

- Package VERSION: `0.8.93` -> `0.8.94`. The first merged run reported stale
  runtime release assertions after S26 integration changed the working-tree runtime.
- Runtime identity: `0.8.93` / `2992f9789ef51d782c0cec79927c94d2639c1fc74bd605586ae6b5dcbf9178fe`
  -> `0.8.94` / `4a8599d647a0e2c27910a2e023bfff1dd9dfe2b416133dc7f4ac039a0789dcb7`.
  The new digest was measured directly from all 320 working-tree `RUNTIME_FILES`
  with `runtime_files.runtime_digest`, reading each file's exact bytes from
  `packages/codex-agents/native-package/.codex/orchestration/`.
- Appended the 0.8.94 release record; every previous entry, including 0.8.93,
  remains unchanged. Current-version and latest-two expectations now identify
  0.8.94 and `[0.8.93, 0.8.94]`. Explicit 0.8.93 digest preservation assertions
  were added alongside all existing historical digest pins and assertions.
- Current takeover-floor fixtures: `0.8.93` -> `0.8.94`, because the current build
  writes its package version as the floor. Historical release and predecessor
  expectations remain unchanged.
- Existing staged and unstaged integration edits, including the transport
  regression and upgrade setup, are preserved. No runtime, activation, inventory
  or policy edits are part of this bookkeeping change.
- Containers remain off. No live or install claim is made. No tests were run;
  the primary runs native tests separately. No staging or commits were performed.

## Trusted container home caller alignment

- Acceptance correction is scoped to the integrated red baseline of 337 cases
  (12 reported errors); this builder did not rerun that baseline.
- S1 container observation and negative-control builders:
  `container_command({'prompt': 'fixture', '_codex_home': home})` ->
  `container_command({'prompt': 'fixture'}, container_home=home)` for Codex.
  Claude receives only the prompt request, with no home key or keyword argument.
  The same existing temporary home is selected; all launch-property assertions
  and missing-ignore-flag negative controls remain unchanged.
- S20 expected-command assertion:
  `assertEqual(adapter.container_command({'prompt': 'hello', '_codex_home': str(login.path)}), plans[-1].command)`
  -> `assertEqual(adapter.container_command({'prompt': 'hello'}, **container_options), plans[-1].command)`,
  where `container_options` is `{'container_home': login.path}` for Codex and
  `{}` for Claude. Exact equality with the complete planned command is retained.
  These caller spellings keep trusted home selection outside the request, as
  required by the shared bridge validator's rejection of owner fields; no
  assertion is weakened or removed.
- LoginStore now has one directly bound `adapter.container_command` call site
  for both providers, with the selected Codex home supplied by conditional
  keyword arguments. Login selection, identity validation, guards, lease
  handling, and the child-launch boundary are unchanged. S47d's single-site
  inventory expectation and all S47e assertions are unchanged.
- The probe adapter accepts the keyword-only `container_home` and forwards it
  only to Codex's installed adapter. It does not inspect home contents or handle
  private data; its sign-in refusals and executable substitution are unchanged.
- No tests, lint, provider or container execution, activation, staging, commits,
  or installs were performed. The primary handles validation and release work.

## S47e selected-home acceptance correction

Only `test_reserved_container_preparation_checks_the_mounted_home`,
`test_configured_container_preparation_checks_the_mounted_home` (through their
shared helper), and `test_container_login_mount_wins_over_process_home` change.
Their names and requirement decorators remain intact. The historical names
refer to the selected login home; S26 no longer mounts that home in the child.

| Previous assertion or setup | Replacement and rationale |
| --- | --- |
| Reserved setup called `admit_dispatch` without an account fingerprint and indexed the admission as a tuple. | Use S26's existing `fixture_bind_identity` with its disposable `PLACEHOLDER` account before real admission, assert the stored binding, pass that fingerprint to the unpatched admission method, and read `.selected`. This satisfies the actual account-binding contract rather than substituting admission policy. |
| Reservation was followed by configuring `other`. | Retain that change, create the distinct disposable `other` home, and assert its path differs and configuration names it. The checked home and final `plan.login` must still be exactly `codex` / `reader` / the reader path. |
| Preparation success used `assertIs(result, True)` and `prepare.assert_called_once()`. | Keep the exact `True` assertion and require the one preparation call to contain the exact ticket, adapter, original bridge request and workspace. Snapshot the supplied argv tuple, `b'task'` bytes and workspace before preparation. |
| Dirty selected home named its `AGENTS.md` and made no preparation call. | Retain both assertions and add that the real registry still has no provider plan and the inert boundary has no calls. Keep a clean process home for this case and an unsafe process home for the clean selected-home success case. |
| Prepared request contained `_codex_home == str(selected.path)`. | Require `_codex_home` absence, exactly `{'bridge_argv', 'bridge_stdin', 'workspace'}`, no `prompt`, exact equality to the original request, and an exact `bytes` stdin type. Assert equality again after launch planning and exact planned stdin bytes. No host or login home is inserted into the payload. |
| Prepared launch asserted `boundary.call_args.args[0].mount[0] == str(selected.path)`. | Require one inert boundary call, exact `plan.login` provider/name/path, `plan.mount is None`, and `SETTING` in the final command. A wrapping spy requires the real `adapter.container_command` to receive exactly the unchanged bridge request and `container_home=selected.path` once. Home selection stays on the trusted side of the boundary. |
| Standalone success asserted one boundary call, mount source path, and `SETTING`. | Retain one call and `SETTING`; replace mount indexing with `mount is None` and exact `plan.login` provider/name/path. Wrap the real command method and personal-instruction check in both directions: assert the exact trusted home keyword and `CODEX_HOME` check. Dirty refusal still names the selected `AGENTS.md` and has no boundary call. |
| Standalone supplied only `{'prompt': 'task'}` without a payload snapshot. | Preserve that original prompt and snapshot it before each attempt. Require exactly `{'prompt'}`, `_codex_home` absence, unchanged values after either outcome, and exact prompt-derived stdin on success. Bridge payloads retain argv/stdin/workspace and have no prompt key; standalone payloads remain prompt-only. |
| Successful leases were finished after `start`. | Finish them in `finally` and assert they are inactive afterward, including the reserved writer. Retain launcher cleanup for admissions and the existing zero engine `create` assertion for both bridge tests. |

Limits: these are disposable-home acceptance tests with real tickets, registry,
journal, identity binding, admission, command construction and login leases.
The existing fake launcher remains the bridge fixture; no new policy mocks or
patched admission are introduced. The standalone test uses its original
disposable LoginStore and intercepts its sole run boundary. No provider,
credential transport or container executes, so these assertions do not prove
live proxy authentication, engine mount behavior or activation readiness.
No tests, lint, mutation checks, registry updates, staging, commits, installs or
activation were performed by this builder. The primary owns those checks and
the mutation proof. No production code or other test assertions were changed.
