# Disabled package 0.8.96

Require the recorded CLI identity to match the exact combined source, retaining every previous runtime record. The CLI was reconstructed from 33 non-overlapping edits relative to the common ancestor of the container branch and the published routing update. The result matched the assembled file byte for byte. The earlier helper entry matches the container-only source. The initial ordered selection had one failed helper check in 215 cases. Keep independent source confirmation, batch testing, installation and live gates open.

The test-first selection had six failures across 47 checks. After the helper and version change, the expanded 51-case selection had only two expected inventory failures. Regeneration changed just the installed helper module syntax hash from `07a1f9a4afa3247be5cc6cde633076290986cf8f2bf7c08bee2e3e700700010c` to `4aeb41bc804aba6e1304275b577ceb47ff6f47379e402ad7ad83ae1d7fc47a1e`. A repeated dry check reported no changes. No launch site or engine record changed.

All 51 focused checks passed after regeneration. Eight metadata checks passed, both catalogue generations matched and lint passed. Ordered integration rerun and independent review remain separate. No installation or activation.

## GL-STORE-12 test installation isolation

The U14 batch follow-ups require that caller overrides survive fixture cleanup, a nested test cannot replace a still-owned working copy and the next use of a released slot restores all disposable content. A first-use test with two different surrounding mocks exposed restoration to the first caller. A second test lost the outer home marker while the nested case ran. The original cleanup behavior also affected later activation tests in that same process. The new sequential contents check passed before the change and is a regression guard. In addition to the existing CLI and pin checks it changes the disposable project manifest and writes markers in the fixture project, home and state directory.

Use the first free fixed slot per nested test scope, retain the verified per-slot template and release only that slot on case cleanup. Normal sequential cases keep the original fixed path. The patch contexts restore the selections they replaced. No global first-use restoration. This covers nested unittest scopes with reverse-order cleanup. It does not support simultaneous process-wide mock changes from different threads. No runtime modifications and no existing assertions changed.

The ordered red selection ran 25 tests with three failure and two error reports including downstream activation failures. All 25 passed after the fixture correction. Lint passed. Two generated catalogues matched. Additional caller checks and independent review remain pending.

### Nested upgrade callers

A same-process sequence of two existing upgrade methods, the source selection check and the release guards exposed incomplete cleanup. Both callers ran the nested CLI teardown but left ten callbacks and a working slot registered. A focused diagnostic confirmed this separately for each setup. Register the nested cleanup before setup so it runs even on a setup exception, and after the existing teardown on success. No assertions changed. The focused diagnostic and guards now pass all 23 methods. Broader acceptance and the independent decision remain open.

## U14 batch acceptance checks for GL-ID-3 and GL-STORE-11

Keep an existing accounting record unchanged and show a plain refusal when the owner-state check fails before loading or before closing orphan launches. Keep a selected busy writer in place and return the registered runner lock without taking capacity. Preserve a plain retry from the protected review caller on an explicit busy refusal from host open. Continue to reject ambiguous, cut, timed out or unrelated failed replies.

The first diagnostic used an incomplete hand-written record and missed the second path. Replaced that fixture before committing with a record created via Runner.save_state carrying today's cost of 5. In the repeated 25-method run, the busy runner check and 21 guards passed. The review lost its busy code, a pre-load error replaced the 5 with 0 and both state errors escaped the command. The second lookup retained 5 but replaced the original bytes. Added a separate check of ten negative review reply cases. These are tests with a disposable store, simulated service refusal and fake engine. No existing assertions changed. No production changes. All switches stay off.
