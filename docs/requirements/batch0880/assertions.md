# Batch 0.8.80 changed assertions (old -> new, reason)

All are the version bump 0.8.79 -> 0.8.80 (floor moves with PACKAGE_VERSION); no requirement changed.

- test_b4t_native_p69.py: floor_version `'0.8.79'` -> `'0.8.80'`; check_floor(db, `'0.8.79'`) -> `'0.8.80'` (the store floor is this build's version).
- test_b4t_takeover_store.py FloorTests: runtime_floor row `(1, '0.8.79')` -> `(1, '0.8.80')`; the refused-older list gains `'0.8.79'` (released 0.8.79 must refuse a store this build wrote); test renamed `..._0878_and_0879`.
- test_previous_release_catalogue.py: shipped catalogue size 39 -> 40 (twice; the 0.8.79 Claude bundle entry was added to previous-releases.json).
