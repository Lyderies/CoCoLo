# UNFREEZE: existing assertions changed or removed

None. No existing test or assertion was edited, weakened or removed. New tests only:
packages/codex-agents/tests/test_unfreeze_restart.py and packages/codex-agents/tests/test_unfreeze_refusals.py.

Known existing failure caused by this unit (not edited): `codex:tests.test_runtime_release`
`test_current_runtime_is_recorded_for_the_current_version` pins the 0.8.87 runtime digest. This unit adds a runtime
file and changes runtime files, so the digest changes. 0.8.87 is installed, so its digest is NOT refreshed in place,
and UNF-6 forbids a version bump here: the primary sets the version (and its runtime-releases.json digest) at merge.
