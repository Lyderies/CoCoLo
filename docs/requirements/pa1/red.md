# Red evidence before implementation

Initial PhaseA1RunnerDefects: 9 tests, 30.098 s, 4 failures and 5 errors.
X1: expected worker COCOLO_TEST_CI='1', got None; environment guard absent.
Debt: obsolete test-budget-debt.json still existed.
X3: hanging fake discovery returned after 30 s instead of raising a bounded failure.
Custody/admission: runner_resources APIs absent; detached/identity tests errored.
X4: later-attempt invocation proceeded into run instead of refusing.
Codex WorkerCIPolicyTests: 1 test, 0.000 s, failure 2.0 != 1.0.
Follow-up X4 regression: 2 tests, 0.002 s, both failed: gate tried budget processing
before detecting mixed identities; blanket attempt refusal also blocked a full rerun.
RSS telemetry control: 1 test, 0.725 s, failure 0 not greater than 0.

The short codex red probe accidentally overlapped the initial hanging-import red probe;
all subsequent test module runs were sequential, with no heavy run started.
