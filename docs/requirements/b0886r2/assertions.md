# b0886r2: existing assertions and fixtures changed (old -> new, with the reason)

| Where | Old | New | Why |
|---|---|---|---|
| tests/test_s53g_enforce.py `_InstalledBase` (fixture; used by test_s53g_enforce_install, test_s53g_enforce_lifecycle and test_s53g_enforce_r2 installed tests) | installs ran the S53g installer step as shipped | `setUp` patches `installer.ENFORCEMENT_OFFERED = True` for the test, so the same installs still put the guard in; every assertion unchanged | D1067: 0.8.86 ships with S53g switched off; its code stays dormant and these tests keep exercising it directly (brief: keep the S53g code and its tests passing) |

No existing assertion was removed or weakened. Behaviour existing tests see: `operate('verify')['ready']` no longer
requires the guard while S53g is not offered (with the S53g tests' patch it does, as before);
`health_enforce.register_always` registers the check with `offered=False` (quiet, an information summary), and an
`EnforcementCheck` built directly keeps its full behaviour (`offered=True` default). The receipt move-aside now applies
0600 to the kept copy after the source name is gone (a hard link shares the inode; chmod before would change the
store's copy); the existing `0o600` assertions on kept files are unchanged and pass.
