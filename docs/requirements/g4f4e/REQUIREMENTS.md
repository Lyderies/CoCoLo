# F4e — activation blockers from D1894 (GL-CON-5)

Authority: D1894 and the F4d independent decision dated 2026-12-18. Runner OFF,
containers OFF, fake inputs only, COCOLO-EXCEPTION via tools/cocolo-builder.sh.
Product scope is codex_agents/result_scrubbing.py. Leave changes uncommitted.

1. D1894-1: refuse a protected raw credential on detection, including a credential
   equal to the replacement marker `[removed]`, in protected values and dictionary
   keys, through both whole and streaming APIs. Refusal must latch.
2. D1894-2: count actual shape-search character operations with a deterministic,
   nonzero budget independent of pattern spelling or an endswith('$') shortcut.
   Demonstrate RED with only 515050d80's suffix regex/search restored temporarily,
   then restore the candidate. Retain exact output assertions.
3. D1894-3: instrument all six added state/context structures (_context_keys,
   _state_keys, _state_families, _blocked_frames, _auth_whitespace,
   _continuation_emitted), including nested containers, construction, iteration
   and cumulative retained shape. Assert bounded work/shape as interleaved active
   identities grow, exact per-identity results and cleanup. Demonstrate that the
   instrumentation detects deliberate repeated copying/scanning.

Each has a deterministic failing test before its correction. Existing GL-CON-5
requirements are refined, not weakened. New tests belong only in
packages/codex-agents/tests/test_g4_f4e_scrub.py. Run all result modules, lifetime,
activation, git-inventory and root metadata checks through tools/run-tests.sh;
also validate the new module's metadata and catalogue determinism.
