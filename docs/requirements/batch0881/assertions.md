# Batch 0.8.81 changed assertions (old -> new, reason)

Version bump 0.8.80 -> 0.8.81 (floor moves with PACKAGE_VERSION); no requirement changed. The merged branches' own
lists are in docs/requirements/{m11b,cancel-effects,ml-powerloss}/assertions.md (ml-powerloss corrects one shared-oracle
undo target, documented there).

- test_b4t_native_p69.py: floor_version `'0.8.80'` -> `'0.8.81'`; check_floor(db, `'0.8.80'`) -> `'0.8.81'` (the store floor is this build's version); docstring and comments follow.
- test_b4t_takeover_store.py FloorTests: runtime_floor row `(1, '0.8.80')` -> `(1, '0.8.81')`; the refused-older list gains `'0.8.80'` (released 0.8.80 must refuse a store this build wrote); test renamed `..._0878_0879_and_0880`.
- test_previous_release_catalogue.py: shipped catalogue size 40 -> 41 (twice; the 0.8.80 Claude bundle entry was added to previous-releases.json, source f44e3f1c, same bundle digest as 0.8.79; packaging.PINNED_RELEASE_DIGESTS comment names it).

## New test (decision 843 LOW)
- tests/test_engine_session.py `EngineUnitTests.test_the_control_project_refusal_does_not_say_to_try_again_when_none_is_running` (ONE-15): red (no `flow.refused_update_hint`), green after flow.py shows "nothing was changed" only for the control-project refusal; the busy refusals keep "try again when none is running". No existing assertion changed.
