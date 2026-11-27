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
