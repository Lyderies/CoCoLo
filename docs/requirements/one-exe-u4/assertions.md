# ONE-EXE U4 fix round 1: changed assertions

Package (tests/test_download_layout.py, fixture and one assertion path; ONE-A):
- Fixture file `scripts/tool.py` -> `scripts/install.py`; `docs/guide.md` -> `docs/getting-started.md` (and the assertion that the download has it).
  Reason: the download is now an explicit distribution manifest (exact runtime files, the installer's RUNTIME_FILES, a short public-docs list); the
  invented names were never in a real distribution. The assertion "setup.sh and a doc ship" is unchanged in meaning.
- Fixture is now a Git checkout (`git init`, `git add`); the Git-less fallback (which admitted untracked files) is removed and refused instead.
- Added: manifest exclusions for the real offenders (packages/*/tests, docs/ci5-full-run.txt, docs/standard/REVIEW-r1-RESPONSE.md, extra
  terminal binaries, untracked files), Git-less refusal, source/destination symlink refusals (parent directory, source root, empty symlinked
  destination, symlinked ancestor of the destination).

Terminal (e2e_test.go): `TestE2ERealEngineNormalStartReachesAuthenticatedHomeWithOnePythonLaunch` (gated; PATH wrapper counter, normal start == 1)
-> `TestE2ERealEngineFirstStartAtMostTwoLaunchesSecondStartExactlyOne` (gated; interpreter-path-independent counter; clean account first start <= 2,
second start == 1; both reach Health). `TestE2EOnlyTheEngineClientNamesBashAndSetupSh` is kept unchanged; the syntax-based
`TestE2ENoShellInterpreterOrScriptIsNamedOrLaunchedOutsideTheEngineClient` is added beside it. install.go's legacy `exec.Command("/bin/bash", ...)`
moved into engine_client.go (legacyWizardCommand) so that file alone names bash.
