# Batch 0.8.82 changed assertions (old -> new, reason)

Version bump 0.8.81 -> 0.8.82 (floor moves with PACKAGE_VERSION); no requirement changed. The merged branch's own list
is in docs/requirements/admission-reset/assertions.md.

- test_b4t_native_p69.py: floor_version `'0.8.81'` -> `'0.8.82'`; check_floor(db, `'0.8.81'`) -> `'0.8.82'`; docstring and comments follow.
- test_b4t_takeover_store.py FloorTests: runtime_floor row `(1, '0.8.81')` -> `(1, '0.8.82')`; the refused-older list gains `'0.8.81'`; test renamed `..._0878_0879_0880_and_0881`.
- test_previous_release_catalogue.py: shipped catalogue size 41 -> 42 (twice; the 0.8.81 Claude bundle entry was added to previous-releases.json, source 85aaede2, same bundle digest as 0.8.80; packaging.PINNED_RELEASE_DIGESTS comment names it).
