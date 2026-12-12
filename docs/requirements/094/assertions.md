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
