# Review 0883 — fix round 1 validation

Base: `6ccc826c`, branch `fix/install-journal`. No commit or version bump.
All test processes run serially. Environment, from the repository root:

```sh
PYTHONPATH=scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=/tmp/claude-501/instj \
  ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest MODULES
```

| Selection | Tests | Seconds | Result |
|---|---:|---:|---|
| Requested root/wizard modules | 278 | 328.586 | 260 passed; 9 failures and 9 errors reproduced on original head |
| Those same 18 checks, original-head product files | 18 | 243.632 | Same 9 failures and 9 errors |
| Native installer/bytecode/backup/refusal consumers | 68 | 47.369 | 63 passed; 5 baseline failures |
| Those same 5 checks, original-head product files | 5 | 8.513 | Same 5 failures |
| Three deletion crash points through real takeover journal | 1 | 24.826 | OK |
| Final serial install-journal / generator / framework registry proof | 59 | 90.314 worker seconds | OK; metadata_errors: [] |

Root selection: `tests.test_install_journal`, `tests.test_attest`,
`tests.test_setup_wizard_refusals`, `tests.test_setup_wizard_steps`,
`tests.test_setup_wizard_effects`, `tests.test_setup_wizard_git`,
`tests.test_setup_wizard_source`, `tests.test_install_report_validation`.
See [required run](r1-required.log). All 16 install-journal tests and the HIGH's
unchanged `ProjectRuntimeTests.test_the_project_file_list_matches_the_runtime`
passed. All other root/wizard errors/failures are listed in that log and
[the exact original-head control](r1-original-head-controls.log): unavailable
host-private scratch/cache folders, a forbidden Unix socket bind, the macOS
cache lookup and six ssh-keygen terminal prompt timeouts. The 328.586 s run
exceeded the approximate five-minute guidance because those six terminal cases
each waited through their fixed 40-second timeout; no test was left in flight.

Native selection (add `:packages/codex-agents` to `PYTHONPATH`):
`tests.test_installer`, `tests.test_installer_2`, `tests.test_bytecode_update`,
`tests.test_backup_installed_project`, `tests.test_refusal_steps`.
See [consumer run](r1-consumers.log) and [original-head control](r1-consumer-controls.log).
Four failures need native operational-check/collector support; the fifth is the
backup fixture's nested cleanup assertion. Each reproduces unchanged on the
original product files. No assertions were weakened or skipped.

For each original-head control, all six changed product files were temporarily
loaded from `git show 6ccc826c:PATH`, and restored byte-for-byte in a `finally`
block after the selected child exited. Tests and assertions were unchanged.

The catalogue was generated twice to `scripts/test-requirements.json` and
compared byte-for-byte. Both SHA-256 values are
`43138edb23c434670f57a7c61c11dd37df105204228c015f8ff40b3779efb260`;
see [catalogue proof](r1-catalogue.log). Only the nine new checks, linked to the
two existing requirements, were added. No new module or requirement ID exists.

The final serial registry proof is recorded in [the runner log](r1-registered.log)
and [portable machine-readable results](r1-registered-summary.json), using `--jobs 1 --module
root:test_install_journal --module root:test_generate_test_metadata --module
root:test_test_framework`. All four workers passed: journal fragments 16.091 s
and 64.806 s (16 tests / 80.897 s total), generator 8.010 s, framework 1.407 s.
The local scenario budget of 60 s is report-only and was exceeded; no budget
debt or policy was changed. The runner's temporary log paths and unrelated
full-tree timing/requirement inventories were omitted from the portable record;
worker outcomes, stdout tails, metadata and budget results are retained.

The [affected-map preflight](r1-affected-preflight.json), using the shared map,
requires all 639 eligible modules because Python files were never recorded in
that map (including setup_wizard/engine.py and build_download_layout.py). The
full-suite fallback was not executed: builders are forbidden to run full suites,
and this brief specifies named modules. No affected pass is claimed.

The [file declarations](r1-sorted-files.json) were checked by AST: 303 runtime
files and both six-entry project-file declarations are sorted and duplicate-free.
The branch and HEAD remain `fix/install-journal` / `6ccc826c`. Nothing was committed,
installed or pushed, and every launched test/worker/child returned before handoff.

Full repository `ruff check .` is [clean](r1-ruff.log). Existing assertions
changed/removed: **none (old → new: none)**; [assertion audit](assertions.md).
