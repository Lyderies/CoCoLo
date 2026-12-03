# T-FAST part 3 lane B: assertions

No assertion in any test was added, changed or removed. Cut 1 moves modules between local and CI runs only
(scripts/test-ci-only.json); cut 2 changes the shared fixture `SetupUpdateSupport.installed()` (tests/setup_update_support.py)
to restore a snapshot, leaving every test body untouched. The old install body is kept unchanged as `real_install()`.
