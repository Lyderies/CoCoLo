# Native runner fixture home

The Codex runner driver in `tests/golive_native_paths.py` uses its existing,
resolved private temporary folder for both `HOME` and `CODEX_HOME`, passed through
`CodexTransport.start`'s normal `extra_env` argument. The folder is an existing
real directory owned by the test user, with neither personal instruction file
present. Cleanup remains owned by the existing temporary-directory fixture.

Previously, `start()` inherited the Codex home and ran the personal-instructions
check while preparing the runner arguments. An invalid home or personal
instructions could therefore stop setup before `_launch()` reached the active
runner-session refusal. The corrected setup uses the real home validation and
then calls the same `_launch('x')` method. Guards, expected reasons, assertions,
counters and process boundaries are unchanged. No owner state or credentials are
needed by this setup.

The duplicate runner in the native probe also gets its disposable home. Both gate fixtures create the named private test directory before the guard checks it. All 61 focused checks passed, including both scenario paths, session refusal coverage and activation checks.
