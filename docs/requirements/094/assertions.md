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
