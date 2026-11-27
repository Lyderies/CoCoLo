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
