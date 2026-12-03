# T-FAST part 3, lane A (scripts only)

Base 85aaede2 (batch 0.8.81; its full run: 648 s, 16 jobs, load low).

Changes (scripts/parallel_tests.py, scripts/test-timings.json, tests/test_test_framework_r2.py new tests only):
1. Shared bytecode prefix: PYTHONPYCACHEPREFIX=<run folder>/pyc for every worker whose module (or a helper it imports from tests/)
   does not mention pycache, bytecode, .pyc, dont_write, py_compile, compileall. 205 of 638 modules are excluded. Removed with the run folder.
2. UNIT_CAP_SECONDS=45: a multi-test group planned over the cap is split again. scripts/test-timings.json refreshed from the 0.8.81 run
   (the committed one was stale: module totals 4,548 s vs 8,282 s measured), so project_driver#4 (three ~32 s tests) now plans as single-test units.
3. --jobs 18 vs 16: see results below; default left at cpu_count-2 unless a run shows otherwise.
4. Per-unit setup seconds: skipped (invasive).
5. CI: integration step already derives --jobs from the runner ((nproc+1)/2 = 2 on ubuntu-latest); tests/test_ci_stages.py:65 pins that exact string,
   so changing it needs an assertion edit (not allowed in lane A). Left unchanged.

Results: run 1 (16 jobs, new code) 716 s with load average ~23 from other lanes: not comparable. Failures there: guards#0/#1 (0.3 s timeout tests, load), lost_run_settlement_b#0 and
s17c (load; pass alone); identifiers_parity fails on the base too (not caused by this change). Clean A/B runs: /tmp/claude-501/tf3a/j18.log, j16.log (in flight at hand-off).
