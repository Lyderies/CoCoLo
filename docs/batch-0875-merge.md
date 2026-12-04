# Batch 0.8.75 merge record

Base: merge/batch-0875 at 0cfa25cd (installed 0.8.74).

## 1. feat/s13h-verified-bytecode (de454554, based on 58968e49)

Conflicts (all five were additive on both sides; both sides kept):

- scripts/e2e_support.py: ours added `_BYTECODE_CACHE` / `shared_bytecode_cache()` (TESTSPEED-2, shared bytecode
  cache for e2e Worlds); S13h added the `INTERPOSE` C source used by `World.real_service`. Both blocks kept.
- scripts/test-layers.json, scripts/test-stages.json, scripts/test-timings.json: ours appended the split rsf_s3,
  b4t, learning_cli entries at the end; S13h appended test_verified_bytecode, test_bytecode_update,
  test_bytecode_takeover_native. Both lists kept (comma fixed), JSON validated.
- scripts/test-requirements.json: generated file. Took our side, regenerated twice (byte-identical); every
  requirement and check S13h added is present in the regenerated catalogue.

## 2. fix/0875-setup-warn (5866a9de)

No conflicts (clean automatic merge). Catalogue regenerated after the merge.

Found after the merge (not a conflict): the new runtime file codex_agents/setup_command.py was not in
runtime_files.RUNTIME_FILES, so codex:tests.test_runtime_release failed; it is registered there (the runtime digest
therefore includes it).

## 3. Bump to 0.8.75

VERSION 0.8.75; runtime-releases 0.8.74 stays 0cfa25cd's digest eda62cec... (installed), 0.8.75 = f12a9b38...;
claude-agents previous-releases gets 0.8.74 (source 0cfa25cd, same bundle eb34209d); takeover floor 0.8.75
(test_b4t_takeover_store); native predecessor proof target 0.8.75 (test_b4t_native_p69, fixtures README);
CHANGELOG entry; catalogue regenerated twice (byte-identical), stale 0.8.74-floor test names replaced.

## 4. Defects the merged build showed in module runs

- codex:tests.test_b4t_takeover_owner (2 tests, OwnerIntegrationTests): the Wizard fixtures built with `Wizard.__new__` did not
  set `install_exists`, which S13h's `prepare_update_takeover` now reads (the S13h branch changed the pre-split
  test_b4t_takeover.py only, so these split-off tests never got the attribute). Fixture now sets
  `wizard.install_exists = False` (bytecode preparation is for an existing install and is not what these tests pin).
- root:test_install_claude_upgrade FreshInstallFailureTests.test_a_real_codex_failure_partway_is_undone_from_the_packages_own_report:
  FIXED (primary decision). Old: `.codex` made read-only, which with S13H-U2 fails before any write (`writes` empty). New: the
  read-only folder is the existing `.codex/agents` (0o555), so the bytecode folder and the `.agents` files are written first and
  the agent files then fail for real. Same assertions (error, non-empty `writes`, one codex restore, inventory equal to before,
  no `.agents`); mirrors the S13h change to test_installer's sibling test (failure moved to after the first writes).
- Install cost (test_setup_*, test_install*, test_installer, test_bytecode_takeover_native over ceiling): one product install
  compiled each of the 220 runtime files ~9 times (prepare compile + verify recompile, twice, plus fd verifies and `verify`).
  Measured on this Mac: one install 0.60 s at 0cfa25cd, 4.5 s at 58d4159f. Fix (product, bytecode_runtime.py): `_compiled_bytes`
  keeps its result per process, keyed by filename, source digest, optimize flag and magic number, so every check still compares
  with a fresh compile of the verified source bytes, each source is just compiled once per process. No check, budget or
  assertion changed. After: one install 1.2 s. 0.8.75 digest refreshed in place to ef28f62c... (never installed).
  Modules (job-seconds, --jobs 4, alone) before -> after: test_install 180 -> 94 (ceiling 114), test_install_claude_upgrade
  338 -> 119 (135), test_installer 96 -> 32 (60), test_bytecode_takeover_native 133 -> 105 (60, STILL OVER: each of its 3
  fragments runs real installs and hosts in separate processes), test_verified_bytecode 6, test_bytecode_update 14.
  Open: takeover_native over its ceiling; install/upgrade within ceiling but above the 60% margin. A further cut needs a
  per-subprocess reuse, which would be a product trust path, so a test-only fixture needs the primary's decision.

## 5. Decision 439 follow-up (no product hook to reuse a compiled folder across processes)

- test_bytecode_takeover_native split by test (decision 423 precedent), tests and assertions moved verbatim: test_bytecode_takeover_native
  (idle update, 46.9 s), test_bytecode_takeover_native_active (active provider child, 53.6 s), test_bytecode_takeover_native_security
  (2 security tests, 3.3 s); shared helper class in tests/bytecode_takeover_native_support.py (no TestCase). Layers, stages, timings and
  catalogue updated (old ids of the moved tests removed from scripts/test-requirements.json, regenerated twice, stable). Each part
  fits 60 s but update/active leave little margin: one real wizard update is 46-54 s on its own.
- Measured alone, --jobs 4 (job-seconds vs ceiling): test_setup_update 343.5 vs 275 (OVER; serial sum 325 s over 33 tests, the 25
  that call installed() each pay a full real setup install plus an update, 6-20 s apiece), test_setup_straight 277.1 vs 293,
  test_setup_wizard_direct 253.0 vs 282. A snapshot of installed() for reuse is not possible test-side: the project, HOME state and
  install records carry the per-test temporary path, so it would need a product-side path rewrite. Stopped here per decision 439.

## 6. Split of test_setup_update and test_setup_straight (primary request after 439)

- test_setup_update (33 tests) is now 8 modules and test_setup_straight (19 tests) 7, split by test (decision 423 precedent), tests and
  assertions verbatim; shared helpers in tests/setup_update_support.py (SetupUpdateSupport) and tests/setup_straight_support.py. Module
  job-seconds, alone, --jobs 4 (each fits the 60 s scenario budget, no debt entry; the two old debt entries are retired):
  update 53.4, update_answers 41.9, update_failures 37.9, update_service 38.1, update_updfix 48.7, update_b4t 40.6, update_suw 46.1,
  update_suw_stopped 35.6; straight 55.8, straight_billing 47.2, straight_billing_menu 30.1, straight_billing_answers 35.8,
  straight_billing_signature 49.3, straight_billing_enter 21.7, straight_billing_without 29.7. Layers, stages, timings and catalogue
  updated (stale ids removed; stable on a second regeneration); root:test_generate_test_metadata passes.
