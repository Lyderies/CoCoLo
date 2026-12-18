# Phase A1 — owner 977

Implemented, uncommitted on fix/phase-a-runner, HEAD unchanged at 601207c0.
Test-mechanics changes only. No product code, workflow, version pin or SQL changes.

- X1 red -> green: parent CI translation, S13 consumes only COCOLO_TEST_CI, static
  environment-read guard and real discovery/worker propagation controls.
- Single debt authority red -> green: test-budget-debt-0850.json contains the union,
  minimum on overlaps; removed test-budget-debt.json and fallback/affected metadata path.
- X3 red -> green: both inventory and discovery stop a hanging import within their
  explicit subprocess deadline, with suite-specific plain failure.
- Custody/admission red -> green: memory-bounded default jobs (recorded 1024 MiB
  per-worker reservation, measured peaks documented); swap >50% blocks heavy runs;
  explicit CI override; per-unit/end/interrupt cleanup by exact random run marker,
  unit token and kernel birth identity. Existing group/registered-World cleanup stays.
  Real setsid and double-fork children stopped; unrelated child untouched; reused PID
  refused; actual runner reports/stops a detached child. Workers record peak RSS.
- X4 red -> green: mixed attempt records fail at gate entry with 'rerun the whole
  workflow (Re-run all jobs)'; full reruns still start. Cross-attempt acceptance is
  deferred because current records lack trusted workflow-run/commit provenance.

Final runner: 139 tests, 35.114 s workers, jobs=1, metadata_errors=[], no failed units,
process_leaks=[] (runner-summary.json, runner-final.log). Covers root framework,
guards, integration, affected and codex S13. Additional direct checks: framework review
3 / 0.002 s, r2 15 / 0.010 s, r3 7 / 5.289 s, generator 5 / 6.999 s. The required direct
modules also passed (individual logs; validation.md lists times and commands).

Catalogue generated twice byte-identically, and verified unchanged after final tests:
SHA256 0376db901a678e19800fde69cccb3bcaa348ecf074ac35c0f093970a8145e659.
Ruff check . clean; git diff --check clean. Existing assertions changed/removed: ZERO;
assertion-diff.json records 37 additions, zero changes/removals/deleted methods.
Final native environment scan: no marked or pa1 processes remain (process-audit.json).

Verification limits requiring native follow-up:
- test_e2e_process_cleanup: 25/26 pass, 28.066 s; existing privileged-binary check is
  blocked by this sandbox denying /bin/ps. No assertion changed or disabled.
- --affected 601207c0 --jobs 4 refused before launching workers because the sandbox
  denies swap telemetry. No heavy run/full suite was started; CI override not used.
  Native command: TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1 \
    ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --jobs 4 --affected 601207c0
  Run this only after the owner's memory/load admission checks, with no other test run.

Changed implementation: scripts/parallel_tests.py, runner_resources.py,
test_environment_guard.py, test_worker.py, test_framework.py, test_affected.py,
test-budget-debt-0850.json; deleted test-budget-debt.json.
Tests: tests/test_test_framework_{guards,integration,affected}.py and
packages/codex-agents/tests/test_s13_budgets.py; generated test-requirements.json;
documentation: TESTING-framework.md and this directory.

## Raw evidence removed (decision 1017)

16 raw evidence file(s) were kept in this folder (2026-12-04): affected-admission.log, codex-s13.log, red.md, root-framework.log, root-guards.log, root-integration.log, runner-final.log, runner-named.log, test_e2e_process_cleanup.log, test_generate_test_metadata-final.log, test_generate_test_metadata.log, test_test_framework.log, test_test_framework_affected.log, test_test_framework_r2.log, test_test_framework_r3.log, test_test_framework_review.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
